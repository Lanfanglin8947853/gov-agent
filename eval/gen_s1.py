"""生成 S1 条文精确查询集（约 200 题），按门类分层抽样，标准答案直接取自知识库。
用法: .venv/bin/python -m eval.gen_s1 --n 200
"""
import argparse, json, random, re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "data/indexes/laws/docs.jsonl"
OUT = ROOT / "eval/datasets/s1.jsonl"

TEMPLATES = [
    "《{law}》{art}规定了什么？",
    "{law}{art}的内容是什么？",
    "请给出《{law}》{art}的原文。",
    "《{law}》{art}是怎么规定的？",
]
BAD = re.compile(r"^[（(]?(删除|删去|已废止)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    rnd = random.Random(a.seed)

    by_cat = defaultdict(list)
    for ln in DOCS.open(encoding="utf-8"):
        d = json.loads(ln)
        t = d["text"].strip()
        if 15 <= len(t) <= 500 and not BAD.match(t):
            by_cat[d["category"]].append(d)

    total = sum(len(v) for v in by_cat.values())
    quota = {c: max(8, round(a.n * len(v) / total)) for c, v in by_cat.items()}
    items = []
    for c, docs in sorted(by_cat.items()):
        for d in rnd.sample(docs, min(quota[c], len(docs))):
            use_short = rnd.random() < 0.3 and d.get("short") and d["short"] != d["law"]
            law = d["short"] if use_short else d["law"]
            items.append({
                "qid": f"S1-{len(items)+1:04d}",
                "set": "S1", "type": "exact_article", "category": c,
                "difficulty": "medium" if use_short else "easy",
                "question": rnd.choice(TEMPLATES).format(law=law, art=d["article"]),
                "gold_refs": [{"law": d["law"], "article": d["article"], "doc_id": d["id"]}],
                "gold_answer": d["text"],
                "expect": "answer",
            })
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
    cnt = defaultdict(int)
    for it in items:
        cnt[it["category"]] += 1
    print(f"S1 共 {len(items)} 题 -> {OUT}")
    print(dict(cnt))


if __name__ == "__main__":
    main()
