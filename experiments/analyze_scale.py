"""Run full disk-backed comparisons over completed HTTP benchmark shards."""
import argparse
import json
from pathlib import Path
import resource
import time
from traceroot.streaming import compare_streams

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('baseline',type=Path);p.add_argument('candidate',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args()
    left,right=[json.loads((p/'report.json').read_text()) for p in (a.baseline,a.candidate)]
    start=time.monotonic()
    result=compare_streams(a.baseline/'spans.jsonl',a.candidate/'spans.jsonl')
    elapsed=time.monotonic()-start
    if result['source_sha256']!={'baseline':left['span_sha256'],'candidate':right['span_sha256']} or result['spans']!=left['recorded_spans']+right['recorded_spans'] or result['baseline_runs']!=left['root_successes'] or result['candidate_runs']!=right['root_successes']: raise RuntimeError('input count/hash mismatch')
    result.update(seconds=elapsed,spans_per_second=result['spans']/elapsed,peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    a.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
if __name__=='__main__':main()
