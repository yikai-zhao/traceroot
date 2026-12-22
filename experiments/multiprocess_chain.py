"""Real TCP HTTP chain in eight distinct processes on one monotonic-clock host."""
import argparse,asyncio,json,multiprocessing as mp,os,random,resource,socket,sqlite3,tempfile,time
from pathlib import Path
from collections import defaultdict
from http_chain import N,RESPONSE,request,receive
from traceroot.core import Event
from traceroot.traces import compare_runs,summarize_traces

def service(idx,downstream,plan,out,ready,stop):
    async def main():
        count=0;host=socket.gethostname()
        with (out/f'service-{idx}.jsonl').open('w',buffering=1024*1024) as file:
            async def handler(reader,writer):
                nonlocal count
                conn=None
                try:
                    while True:
                        head=await reader.readuntil(b'\r\n\r\n')
                        if not head.startswith(b'GET / HTTP/1.1\r\n'):raise ValueError('request format')
                        tid=int(head.split(b'X-Trace-ID: ')[1].split(b'\r\n')[0])
                        start=time.monotonic_ns()
                        target,kind=plan[tid]
                        if idx==target:
                            if kind=='delay':await asyncio.sleep(.05)
                            elif kind=='cpu':
                                deadline=time.thread_time_ns()+40_000_000
                                x=1
                                while time.thread_time_ns()<deadline:x=(x*1664525+1013904223)&0xffffffff
                        if downstream:
                            if conn is None:conn=await asyncio.open_connection('127.0.0.1',downstream)
                            r,w=conn;w.write(request(tid));await w.drain();await receive(r)
                        end=time.monotonic_ns()
                        row=dict(id=f'{tid}/{idx}',time_ns=start,kind='service_span',source='http-handler',fields=dict(trace_id=str(tid),span_id=str(idx),parent_span_id=str(idx-1) if idx else None,service=f'service-{idx}',operation='GET /',duration_ms=(end-start)/1e6,clock_domain='local_monotonic',clock_host_id=host))
                        file.write(json.dumps(row,separators=(',',':'))+'\n');count+=1
                        writer.write(RESPONSE);await writer.drain()
                except (asyncio.IncompleteReadError,ConnectionResetError,BrokenPipeError):pass
                finally:
                    if conn:conn[1].close()
                    writer.close()
            server=await asyncio.start_server(handler,'127.0.0.1',0)
            ready.send((server.sockets[0].getsockname()[1],os.getpid()));ready.close()
            while not stop.is_set():await asyncio.sleep(.01)
            server.close();await server.wait_closed()
        (out/f'service-{idx}.report.json').write_text(json.dumps(dict(service=idx,pid=os.getpid(),requests=count,peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss))+'\n')
    asyncio.run(main())

def group_files(out,n):
    # SQLite external grouping tolerates service-log interleaving; uniqueness
    # and full topology are verified before downstream analysis.
    with tempfile.TemporaryDirectory() as tmp,sqlite3.connect(Path(tmp)/'merge.db') as db:
        db.execute('PRAGMA cache_size=-8192')
        db.execute('CREATE TABLE spans(tid INTEGER,stage INTEGER,event TEXT,PRIMARY KEY(tid,stage)) WITHOUT ROWID')
        for stage in range(N):
            with (out/f'service-{stage}.jsonl').open() as f:
                for line in f:
                    e=json.loads(line);tid=int(e['fields']['trace_id'])
                    if not 0<=tid<n or e['id']!=f'{tid}/{stage}' or e['fields']['span_id']!=str(stage):raise ValueError('invalid trace identity')
                    db.execute('INSERT INTO spans VALUES (?,?,?)',(tid,stage,line))
        bad=db.execute('SELECT count(*) FROM (SELECT tid FROM spans GROUP BY tid HAVING count(*)!=?)',(N,)).fetchone()[0]
        if bad or db.execute('SELECT count(*) FROM spans').fetchone()[0]!=n*N:raise ValueError('missing/partial traces')
        with (out/'grouped.jsonl').open('w') as f:
            for (line,) in db.execute('SELECT event FROM spans ORDER BY tid,stage'):f.write(line)

async def drive(port,n,workers,out):
    ids=iter(range(n));lat=[];start=time.monotonic()
    async def worker():
        r,w=await asyncio.open_connection('127.0.0.1',port)
        try:
            for tid in ids:
                s=time.monotonic_ns();w.write(request(tid));await w.drain();await asyncio.wait_for(receive(r),20);lat.append((tid,time.monotonic_ns()-s))
        finally:w.close();await w.wait_closed()
    await asyncio.gather(*(worker() for _ in range(workers)))
    seconds=time.monotonic()-start
    if len(lat)!=n:raise ValueError('incomplete root requests')
    (out/'latencies.json').write_text(json.dumps(lat))
    times=sorted(t for _,t in lat)
    return dict(root_requests=n,seconds=seconds,requests_per_second=n/seconds,p99_ms=times[int(.99*(n-1))]/1e6)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True);p.add_argument('--faults-per-kind',type=int,default=500);p.add_argument('--controls',type=int,default=250);p.add_argument('--workers',type=int,default=4);a=p.parse_args();a.out.mkdir(parents=True,exist_ok=False)
    rng=random.Random(20261221)
    labels=[(rng.randrange(N),k) for k in ('delay','cpu') for _ in range(a.faults_per_kind)]+[(-1,'control')]*a.controls;rng.shuffle(labels)
    # Cohorts are randomized independently and ground truth is stored separately.
    assignments=[(i,c,j) for i in range(len(labels)) for c in (0,1) for j in range(3)];rng.shuffle(assignments)
    plan=[labels[i] if c else (-1,'control') for i,c,j in assignments]
    (a.out/'assignment.json').write_text(json.dumps(assignments));(a.out/'ground_truth.json').write_text(json.dumps(labels))
    ctx=mp.get_context('spawn');stop=ctx.Event();procs=[];ports=[];pids=[];port=None
    try:
        for idx in reversed(range(N)):
            parent,child=ctx.Pipe(False);proc=ctx.Process(target=service,args=(idx,port,plan,a.out,child,stop));proc.start();child.close();procs.append(proc)
            if not parent.poll(15):raise RuntimeError('service startup timeout')
            port,pid=parent.recv();parent.close();ports.append(port);pids.append(pid)
        report=asyncio.run(drive(port,len(plan),a.workers,a.out))
    finally:
        stop.set()
        for proc in procs:
            proc.join(10)
            if proc.is_alive():proc.terminate();proc.join()
    if len(set(pids))!=N or any(proc.exitcode!=0 for proc in procs):raise RuntimeError('incomplete service processes')
    group_files(a.out,len(plan))
    groups=defaultdict(lambda:[[],[]])
    with (a.out/'grouped.jsonl').open() as f:
        for line in f:
            e=Event(**json.loads(line));i,c,_=assignments[int(e.fields['trace_id'])];groups[i][c].append(e)
    predictions=[]
    for i,(l,r) in sorted(groups.items()):
        d=compare_runs(l,r);pred=(d['hypothesis'] or {}).get('service')
        predictions.append(dict(case=i,prediction=pred,decision=d['decision'],wall_before=d.get('baseline_median_wall_ms'),wall_after=d.get('candidate_median_wall_ms')))
    (a.out/'predictions.json').write_text(json.dumps(predictions,indent=2))
    scores={}
    for kind in ('delay','cpu','control'):
        subset=[(labels[x['case']][0],x) for x in predictions if labels[x['case']][1]==kind]
        scores[kind]=dict(episodes=len(subset),correct=sum(x['prediction']==(None if target<0 else f'service-{target}') for target,x in subset),flagged=sum(x['prediction'] is not None for _,x in subset))
    report.update(scope='eight distinct local service processes, shared host monotonic clock, not cross-host; randomized sleep and synchronous CPU injections',service_pids=pids,spans=len(plan)*N,results=scores)
    (a.out/'summary.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
if __name__=='__main__':main()
