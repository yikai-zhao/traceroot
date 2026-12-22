"""Randomized, separately labeled latency-injection episodes.
Each episode uses independent requests, not statistically independent hosts.
The analyzer sees only spans plus cohort assignment, never injected service.
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
from dataclasses import asdict
from traceroot.streaming import compare_streams
from traceroot.core import Event
from traceroot.traces import compare_runs, summarize_traces

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--faults',type=int,default=1000);p.add_argument('--controls',type=int,default=250);p.add_argument('--seed',type=int,default=714991)
    p.add_argument('--reuse',action='store_true',help='rescore completed raw campaign with both analyzers')
    a=p.parse_args()
    if not a.reuse: a.out.mkdir(parents=True,exist_ok=False)
    if not a.reuse:
        rng=random.Random(a.seed); labels=[rng.randrange(8) for _ in range(a.faults)]+[-1]*a.controls; rng.shuffle(labels)
        plan=[(i,c,j) for i in range(len(labels)) for c in (0,1) for j in range(3)];rng.shuffle(plan)
        schedule=[labels[i] if c else -1 for i,c,j in plan]
        (a.out/'schedule.json').write_text(json.dumps(schedule));(a.out/'assignment.json').write_text(json.dumps(plan))
        (a.out/'ground_truth.json').write_text(json.dumps(labels))
        subprocess.run([sys.executable,str(Path(__file__).with_name('http_chain.py')),'--requests',str(len(plan)),'--workers','8','--delay-ms','50','--schedule',str(a.out/'schedule.json'),'--out',str(a.out/'http')],check=True)
    else:
        plan=json.loads((a.out/'assignment.json').read_text())
        labels=json.loads((a.out/'ground_truth.json').read_text())
    groups=defaultdict(lambda:[[],[]])
    with (a.out/'http/spans.jsonl').open() as f:
        for line in f:
            e=Event(**json.loads(line));i,c,_=plan[int(e.fields['trace_id'])];groups[i][c].append(e)
    predictions=[]
    for i,(left,right) in sorted(groups.items()):
        legacy=compare_runs(left,right)
        with tempfile.TemporaryDirectory() as tmp:
            paths=[Path(tmp)/n for n in ('baseline.jsonl','candidate.jsonl')]
            for path,events in zip(paths,(left,right)):
                path.write_text(''.join(json.dumps(asdict(e))+'\n' for e in events))
            report=compare_streams(*paths)
        for k in ('decision','contributors','baseline_median_wall_ms','candidate_median_wall_ms'):
            if legacy.get(k)!=report.get(k): raise RuntimeError(f'legacy/stream mismatch: {k}')
        if (legacy.get('hypothesis') or {}).get('service')!=(report.get('hypothesis') or {}).get('service'): raise RuntimeError('legacy/stream hypothesis mismatch')
        hypothesis=report['hypothesis']
        # Baseline: same regression screen, but rank by candidate inclusive time.
        inclusive=defaultdict(float)
        for r in summarize_traces(right):
            for s in r['spans']: inclusive[s['service']]+=s['inclusive_ms']
        pred=hypothesis['service'] if hypothesis else None
        naive=max(inclusive,key=inclusive.get) if hypothesis else None
        predictions.append(dict(case=i,prediction=pred,inclusive_baseline=naive,decision=report['decision'],wall_before=report.get('baseline_median_wall_ms'),wall_after=report.get('candidate_median_wall_ms')))
    # Store predictions before scoring against labels.
    (a.out/'predictions.json').write_text(json.dumps(predictions,indent=2))
    results=[]
    for row in predictions:
        label=labels[row['case']];target=None if label<0 else f'service-{label}'
        results.append((target,row))
    fault=[(t,r) for t,r in results if t]; control=[r for t,r in results if not t]
    summary=dict(fault_episodes=len(fault),control_episodes=len(control),correct_localizations=sum(r['prediction']==t for t,r in fault),detected_faults=sum(r['prediction'] is not None for t,r in fault),false_alarms=sum(r['prediction'] is not None for r in control),inclusive_baseline_correct=sum(r['inclusive_baseline']==t for t,r in fault),abstentions=sum(r['decision']=='insufficient_comparable_evidence' for t,r in results),scope='randomized injected delays, 3 baseline + 3 candidate real HTTP requests per episode, same local process, no independent host trials',seed=a.seed,legacy_stream_parity_cases=len(predictions))
    (a.out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n');print(json.dumps(summary,indent=2))
if __name__=='__main__': main()
