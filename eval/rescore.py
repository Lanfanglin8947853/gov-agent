import json, sys, pathlib
sys.path.insert(0, "eval")
from run_eval import judge
src = pathlib.Path("eval/results/v2_t0"); dst = pathlib.Path("eval/results/v2_t0_rescored"); dst.mkdir(exist_ok=True)
gold = {}
for s in ("s1", "s3"):
    for l in open(f"eval/datasets/{s}.jsonl", encoding="utf-8"):
        d = json.loads(l); gold[d["qid"]] = d
for f in sorted(src.glob("C*.jsonl")):
    rows = [json.loads(l) for l in open(f, encoding="utf-8")]
    b = {"hall": 0, "fab": 0, "corr": 0}; a = {"hall": 0, "fab": 0, "corr": 0, "echo": 0}
    with open(dst / f.name, "w", encoding="utf-8") as fo:
        for r in rows:
            b["hall"] += bool(r.get("hallucinated")); b["fab"] += (r.get("fabricated") or 0) > 0; b["corr"] += bool(r.get("correct"))
            keep = {k: r[k] for k in ("recall", "mrr") if k in r}
            h = r["hits"] if all(isinstance(x, dict) for x in r["hits"]) else []
            r.update(judge(gold[r["qid"]], r["answer"], r["verify"], h)); r.update(keep)
            a["hall"] += bool(r["hallucinated"]); a["fab"] += r["fabricated"] > 0; a["corr"] += bool(r["correct"]); a["echo"] += r["echo_cite"] > 0
            fo.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f.stem, len(rows), "before", b, "after", a)
