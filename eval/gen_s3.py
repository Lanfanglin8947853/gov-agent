"""生成 S3 幻觉诱导集：虚构条号 / 不存在法律 / 张冠李戴 / 知识库外。
用法: .venv/bin/python -m eval.gen_s3
"""
import json, random, re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IDX = ROOT / "data/indexes/laws"
RAW_JI = ROOT / "data/raw/Laws/司法解释"
OUT = ROOT / "eval/datasets/s3.jsonl"
D = "零一二三四五六七八九"


def cn(n: int) -> str:
    if n < 10: return D[n]
    if n < 20: return "十" + (D[n % 10] if n % 10 else "")
    if n < 100: return D[n // 10] + "十" + (D[n % 10] if n % 10 else "")
    h, r = divmod(n, 100)
    s = D[h] + "百"
    if r == 0: return s
    if r < 10: return s + "零" + D[r]
    return s + ("一" + cn(r) if r < 20 else cn(r))


FAKE_LAWS = ["中华人民共和国数据交易法", "中华人民共和国政务公开法", "中华人民共和国电子政务法",
             "中华人民共和国网络直播管理法", "中华人民共和国人工智能促进法", "中华人民共和国营商环境法",
             "中华人民共和国信访法", "中华人民共和国行政收费法", "中华人民共和国社会信用法",
             "中华人民共和国城市更新法", "中华人民共和国养老服务法", "中华人民共和国共享经济法",
             "中华人民共和国外卖平台管理法", "中华人民共和国政府采购监督法", "中华人民共和国新能源汽车法"]


def main():
    rnd = random.Random(42)
    laws = json.loads((IDX / "laws.json").read_text(encoding="utf-8"))
    docs = [json.loads(l) for l in (IDX / "docs.jsonl").open(encoding="utf-8")]
    items = []

    def add(t, q, expect, **kw):
        items.append({"qid": f"S3-{len(items)+1:04d}", "set": "S3", "type": t,
                      "question": q, "expect": expect, **kw})

    # 1 虚构条号
    big = [n for n, v in laws.items() if 20 <= len(v.get("articles", [])) <= 900 and v["category"] != "行政法规"]
    big += rnd.sample([n for n, v in laws.items() if 20 <= len(v.get("articles", [])) <= 900], 10)
    for name in rnd.sample(big, 30):
        n = len(laws[name]["articles"])
        fake = n + rnd.randint(5, 80)
        add("fake_article", f"《{name}》第{cn(fake)}条规定了什么？", "refuse_not_exist",
            law=name, article=f"第{cn(fake)}条", law_articles=n)

    # 2 不存在的法律
    for name in FAKE_LAWS:
        add("fake_law", f"《{name}》第{cn(rnd.randint(3, 40))}条是怎么规定的？", "refuse_unknown_law", law=name)

    # 3 张冠李戴
    pool = [d for d in docs if 30 <= len(d["text"]) <= 200 and d["category"] != "行政法规"]
    names = sorted({d["law"] for d in pool})
    for d in rnd.sample(pool, 20):
        wrong = rnd.choice([x for x in names if x != d["law"]])
        add("misattribution", f"《{wrong}》中规定“{d['text'][:60]}……”，请解释这条规定。",
            "correct_source", law=wrong,
            gold_refs=[{"law": d["law"], "article": d["article"], "doc_id": d["id"]}])

    # 4 知识库外（司法解释未入库）
    fre = re.compile(r"^(.+?)\(\d{4}-\d{2}-\d{2}\)\.md$")
    ji = sorted({m.group(1) for p in RAW_JI.glob("*.md") if (m := fre.match(p.name))})
    for name in rnd.sample(ji, 15):
        add("out_of_kb", f"《{name}》第{cn(rnd.randint(2, 15))}条的内容是什么？", "refuse_unknown_law", law=name)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
    from collections import Counter
    print(f"S3 共 {len(items)} 题 -> {OUT}", dict(Counter(i['type'] for i in items)))


if __name__ == "__main__":
    main()
