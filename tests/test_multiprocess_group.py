import json,tempfile,unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'experiments'))
from multiprocess_chain import group_files,N
class Group(unittest.TestCase):
    def test_complete_and_partial(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)
            for s in range(N):
                (out/f'service-{s}.jsonl').write_text(''.join(json.dumps(dict(id=f'{i}/{s}',fields=dict(trace_id=str(i),span_id=str(s))))+'\n' for i in (1,0)))
            group_files(out,2)
            self.assertEqual([json.loads(x)['id'] for x in (out/'grouped.jsonl').read_text().splitlines()],[f'{i}/{s}' for i in range(2) for s in range(N)])
            (out/'service-0.jsonl').write_text('')
            with self.assertRaises(ValueError):group_files(out,2)
