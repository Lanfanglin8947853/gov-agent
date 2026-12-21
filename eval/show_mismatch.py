# -*- coding: utf-8 -*-
# Run on server from ~/gov_agent: python eval/show_mismatch.py [run] [config]
import json, sys
run = sys.argv[1] if len(sys.argv) > 1 else 'patchcheck'
cfg = sys.argv[2] if len(sys.argv) > 2 else 'C1'
rs = [json.loads(l) for l in open(f'eval/results/{run}/{cfg}.jsonl', encoding='utf-8') if l.strip()]
for r in rs:
    if not r.get('content_mismatch'):
        continue
    q = (r.get('question') or r.get('query') or '')[:80].replace('\n', ' ')
    a = (r.get('answer') or '')[:220].replace('\n', ' ')
    print(f"{r.get('qid')} cov={r.get('coverage')}")
    print('  Q:', q)
    print('  A:', a)
    print('  keys:', ','.join(sorted(r.keys())) if r is rs[0] else '')
