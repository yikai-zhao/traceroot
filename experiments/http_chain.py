"""Eight actual HTTP/1.1 listeners on loopback; one asyncio process/clock.
A request is successful only after all eight handlers emit measured spans.
"""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import resource
import socket
import time

N=8
RESPONSE=b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok'
def request(i):
    return f'GET / HTTP/1.1\r\nHost: localhost\r\nX-Trace-ID: {i}\r\n\r\n'.encode()

async def receive(reader):
    head=await reader.readuntil(b'\r\n\r\n')
    if not head.startswith(b'HTTP/1.1 200 OK\r\n'):
        raise RuntimeError('HTTP failure')
    if await reader.readexactly(2)!=b'ok': raise RuntimeError('bad payload')

async def run(args):
    args.out.mkdir(parents=True,exist_ok=False)
    ports=[]; servers=[]; traces={}; hits=[0]*N; latencies=[]; ids=iter(range(args.requests))
    host=socket.gethostname()
    faults={}
    schedule=json.loads(args.schedule.read_text()) if args.schedule else None
    if schedule is not None and (len(schedule)!=args.requests or any(type(v) is not int or not -1<=v<N for v in schedule)): raise ValueError('invalid fault schedule')
    async def handler(idx,reader,writer):
        downstream=None
        try:
            while True:
                head=await reader.readuntil(b'\r\n\r\n')
                start=time.monotonic_ns()
                if not head.startswith(b'GET / HTTP/1.1\r\n'): raise ValueError('invalid request')
                tid=int(head.split(b'X-Trace-ID: ')[1].split(b'\r\n')[0])
                hits[idx]+=1
                if idx==faults[tid]: await asyncio.sleep(args.delay_ms/1000)
                if idx+1<N:
                    if downstream is None: downstream=await asyncio.open_connection('127.0.0.1',ports[idx+1])
                    r,w=downstream;w.write(request(tid));await w.drain();await receive(r)
                end=time.monotonic_ns()
                traces[tid][idx]=(start,end)
                writer.write(RESPONSE);await writer.drain()
        except (asyncio.IncompleteReadError,ConnectionResetError,BrokenPipeError): pass
        finally:
            if downstream: downstream[1].close()
            writer.close()
    for i in range(N):
        s=await asyncio.start_server(lambda r,w,i=i:handler(i,r,w),'127.0.0.1',0)
        servers.append(s);ports.append(s.sockets[0].getsockname()[1])
    digest=hashlib.sha256()
    started=time.monotonic()
    with (args.out/'spans.jsonl').open('wb', buffering=1024*1024) as raw, (args.out/'latency_ns.txt').open('w',buffering=1024*1024) as latency:
        async def worker():
            r,w=await asyncio.open_connection('127.0.0.1',ports[0])
            try:
                for tid in ids:
                    traces[tid]=[None]*N;faults[tid]=schedule[tid] if schedule is not None else args.fault
                    start=time.monotonic_ns();w.write(request(tid));await w.drain()
                    await asyncio.wait_for(receive(r),20)
                    elapsed=time.monotonic_ns()-start
                    spans=traces.pop(tid);faults.pop(tid)
                    rows=[]
                    for idx,span in enumerate(spans):
                        if span is None: raise RuntimeError('missing span')
                        a,b=span
                        rows.append(json.dumps(dict(id=f'{tid}/{idx}',time_ns=a,kind='service_span',source='http-handler',fields=dict(trace_id=str(tid),span_id=str(idx),parent_span_id=str(idx-1) if idx else None,service=f'service-{idx}',operation='GET /',duration_ms=(b-a)/1e6,clock_domain='local_monotonic',clock_host_id=host)),separators=(',',':')))
                    data=('\n'.join(rows)+'\n').encode();raw.write(data);digest.update(data)
                    latency.write(str(elapsed)+'\n');latencies.append(elapsed)
            finally: w.close()
        await asyncio.gather(*(worker() for _ in range(args.workers)))
    seconds=time.monotonic()-started
    for s in servers: s.close();await s.wait_closed()
    latencies.sort()
    if len(latencies)!=args.requests or hits!=[args.requests]*N: raise RuntimeError('request count mismatch')
    q=lambda f:latencies[int(f*(len(latencies)-1))]/1e6
    report=dict(root_attempts=args.requests,root_successes=len(latencies),root_failures=0,service_http_calls=hits,recorded_spans=len(latencies)*N,seconds=seconds,root_success_per_second=len(latencies)/seconds,p50_ms=q(.5),p95_ms=q(.95),p99_ms=q(.99),p999_ms=q(.999),workers=args.workers,fault=args.fault if schedule is None else 'scheduled',delay_ms=args.delay_ms,peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,span_sha256=digest.hexdigest(),scope='one process, eight loopback TCP HTTP listeners')
    (args.out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--requests',type=int,default=1000);p.add_argument('--workers',type=int,default=32);p.add_argument('--out',type=Path,required=True);p.add_argument('--fault',type=int,default=-1);p.add_argument('--delay-ms',type=float,default=30);p.add_argument('--schedule',type=Path)
    a=p.parse_args()
    if a.requests<1 or a.workers<1 or not -1<=a.fault<N or a.delay_ms<0:p.error('invalid bounds')
    asyncio.run(run(a))
