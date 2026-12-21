# -*- coding: utf-8 -*-
# Run on server from ~/gov_agent
import json, glob, sys
run = sys.argv[1] if len(sys.argv) > 1 else 'patchcheck'
for f in sorted(glob.glob(f'eval/results/{run}/*.jsonl')):
    rs = [json.loads(l) for l in open(f, encoding='utf-8') if l.strip()]
    n = len(rs)
    avg = lambda k: round(sum((r.get(k) or 0) for r in rs) / max(n, 1), 2)
    tps = [r.get('tokens_per_s') for r in rs if r.get('tokens_per_s') is not None]
    print(f, 'n=', n,
          'halluc=', sum(bool(r.get('hallucinated')) for r in rs),
          'mismatch=', sum(r.get('content_mismatch', 0) for r in rs),
          'fabricated=', sum(1 for r in rs if (r.get('fabricated') or 0) > 0),
          'gen=', avg('gen_time'), 'verify=', avg('verify_time'), 'total=', avg('total_time'),
          'tps_valid=', len(tps), 'tps_max=', max(tps) if tps else None)
    for r in rs:
        if r.get('qid') == 'S1-0005':
            print('  S1-0005:', json.dumps({k: r.get(k) for k in ('hallucinated','fabricated','content_mismatch','coverage','verify','gen_time','verify_time','total_time')}, ensure_ascii=False)[:1200])
