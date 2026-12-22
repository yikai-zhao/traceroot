"""Disk-backed trace comparison for contiguous JSONL trace groups.

Uses the original span validation and attribution implementation. Exact medians
are calculated on disk. Rejects interleaved/repeated trace groups and duplicate
evidence IDs, rather than silently dropping late spans. Not a live collector.
"""
from __future__ import annotations
import hashlib
import json
import sqlite3
import tempfile
from pathlib import Path
from .core import Event
from .traces import summarize_traces

def ingest(path: Path, db: sqlite3.Connection, cohort: int, max_spans=4096):
    digest = hashlib.sha256()
    db.execute("CREATE TABLE IF NOT EXISTS seen (id TEXT PRIMARY KEY) WITHOUT ROWID")
    db.execute("DELETE FROM seen")
    db.execute("CREATE TABLE IF NOT EXISTS traces (cohort INTEGER, id TEXT, wall REAL, PRIMARY KEY(cohort,id)) WITHOUT ROWID")
    db.execute("CREATE TABLE IF NOT EXISTS samples (cohort INTEGER, service TEXT, value REAL)")
    current = None
    events = []
    meta = None
    hosts = set()
    comparable = True
    count = spans = 0
    def flush():
        nonlocal meta, comparable, count, spans
        if not events:
            return
        report, = summarize_traces(events)
        signature = (report['clock_identity_status'], report['operation'], report['topology_signature'])
        if meta is None:
            meta = signature
        comparable &= signature == meta and report['root_count'] == 1 and report['operation'] is not None and report['parallel_sibling_pairs'] == 0
        hosts.add(report['clock_host_id'])
        if len(hosts) > 2:
            # A bounded set is enough to establish host heterogeneity.
            hosts.pop()
        totals = {}
        for s in report['spans']:
            totals[s['service']] = totals.get(s['service'], 0) + s['exclusive_ms']
        try:
            db.execute("INSERT INTO traces VALUES (?,?,?)", (cohort, report['trace_id'], report['wall_ms']))
            db.executemany("INSERT INTO samples VALUES (?,?,?)", ((cohort, k, v) for k,v in totals.items()))
            db.executemany("INSERT INTO seen VALUES (?)", ((e.id,) for e in events))
        except sqlite3.IntegrityError as exc:
            raise ValueError("duplicate trace group or evidence ID") from exc
        count += 1
        spans += len(events)
    with path.open('rb') as stream:
        while line := stream.readline(16385):
            if len(line) > 16384:
                raise ValueError("oversized event")
            digest.update(line)
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict) or set(obj) != {'id','time_ns','kind','source','fields'} or obj['kind'] != 'service_span' or not isinstance(obj['fields'],dict) or type(obj['time_ns']) is not int or obj['time_ns'] < 0 or not isinstance(obj['id'],str) or not obj['id'] or not isinstance(obj['source'],str) or not obj['source']:
                raise ValueError("invalid span event")
            tid = obj['fields'].get('trace_id')
            if not isinstance(tid,str) or not tid:
                raise ValueError("invalid trace ID")
            if tid != current:
                flush()
                current, events = tid, []
            events.append(Event(**obj))
            if len(events) > max_spans:
                raise ValueError("trace exceeds configured span bound")
        flush()
    db.commit()
    return dict(traces=count, spans=spans, sha256=digest.hexdigest(), metadata=meta, comparable=comparable, hosts=sorted(str(h) for h in hosts))

def compare_streams(baseline: Path, candidate: Path, min_runs=3, temp_dir=None):
    with tempfile.TemporaryDirectory(dir=temp_dir) as tmp, sqlite3.connect(str(Path(tmp)/'samples.db')) as db:
        db.execute("PRAGMA cache_size=-8192")
        db.execute("PRAGMA temp_store=FILE")
        a,b = (ingest(p,db,i) for i,p in enumerate((baseline,candidate)))
        result = dict(decision='insufficient_comparable_evidence', hypothesis=None, baseline_runs=a['traces'],candidate_runs=b['traces'],source_sha256={'baseline':a['sha256'],'candidate':b['sha256']},spans=a['spans']+b['spans'])
        if min(a['traces'],b['traces']) < min_runs or not a['comparable'] or not b['comparable'] or a['metadata'] != b['metadata']:
            return result
        result['clock_identity_status'] = a['metadata'][0]
        if result['clock_identity_status']=='consistent_reported_clock_host_id' and len(set(a['hosts']+b['hosts']))>1:
            result['cohort_host_warning']='distinct_reported_hosts_confound_attribution'
        db.execute("CREATE INDEX sample_sort ON samples(cohort,service,value)")
        db.execute("CREATE INDEX wall_sort ON traces(cohort,wall)")
        def median(table,col,where,params,n):
            values=db.execute(f"SELECT {col} FROM {table} WHERE {where} ORDER BY {col} LIMIT ? OFFSET ?",(*params, 1 if n%2 else 2,(n-1)//2)).fetchall()
            return sum(v[0] for v in values)/len(values)
        walls=[median('traces','wall','cohort=?',(i,),q['traces']) for i,q in enumerate((a,b))]
        contributors=[]
        for (service,) in db.execute("SELECT DISTINCT service FROM samples"):
            n=[db.execute("SELECT count(*) FROM samples WHERE cohort=? AND service=?",(i,service)).fetchone()[0] for i in (0,1)]
            if n != [a['traces'],b['traces']]:
                return result
            x,y=[median('samples','value','cohort=? AND service=?',(i,service),n[i]) for i in (0,1)]
            contributors.append(dict(service=service,baseline_median_exclusive_ms=round(x,3),candidate_median_exclusive_ms=round(y,3),delta_ms=round(y-x,3)))
        contributors.sort(key=lambda r:(-r['delta_ms'],r['service']))
        result.update(baseline_median_wall_ms=walls[0],candidate_median_wall_ms=walls[1],operation=a['metadata'][1],contributors=contributors)
        regression=walls[1]>=walls[0]*1.25 and walls[1]-walls[0]>=20
        result['decision']='regression_observed' if regression else 'no_threshold_regression_observed'
        if regression:
            result['hypothesis']=dict(label='largest_exclusive_time_increase',service=contributors[0]['service'],status='measured_contributor_not_proven_cause')
        return result
