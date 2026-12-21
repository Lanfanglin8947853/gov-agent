"""生成 S2 政务办事与跨法规综合场景问答集（100 题）。

特点：
1. 问题全部为自然语言政务咨询/执法办事场景，严格禁止出现任何条号（如“第X条”），无法触发条号直查；
2. 约一半题目（medium）可提及法规领域名称，另一半（hard）纯描述现实办事场景、不出现法规名，需在全库 5.8 万条中跨法检索；
3. 每题绑定权威来源条文（gold_refs / doc_id）与原文关键要点（key_points），可客观评测检索 Recall@K、MRR 与回答要点命中率。

用法:
    PYTHONPATH=. .venv/bin/python -m eval.gen_s2 --n 100
"""
import argparse
import asyncio
import json
import random
import re
from collections import defaultdict
from pathlib import Path

import httpx

from backend.rag.numerals import ARTICLE_RE

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "data/indexes/laws/docs.jsonl"
OUT = ROOT / "eval/datasets/s2.jsonl"

CORE_KEYWORDS = [
    "行政处罚法", "行政许可法", "行政强制法", "行政复议法", "行政诉讼法",
    "国家赔偿法", "政府信息公开条例", "优化营商环境条例", "重大行政决策程序暂行条例",
    "劳动合同法", "工伤保险条例", "住房公积金管理条例", "不动产登记暂行条例",
    "社会救助暂行办法", "市场主体登记管理条例", "政府采购法", "招标投标法",
    "生产安全事故报告和调查处理条例", "突发公共卫生事件应急条例", "个人信息保护法",
    "消费者权益保护法实施条例", "治安管理处罚法", "食品安全法", "民法典",
]
OP_RE = re.compile(r"工作日|日内|期限|听证|申请|复议|许可|不得|赔偿|补偿|公开|登记|处罚|罚款|告知|公示")
BAD_RE = re.compile(r"^[（(]?(删除|删去|已废止)|本法自.+起施行")

PROMPT_TPL = """你是一名政务服务评测集构建专家。请根据下面这条真实法律法规条文，设计一道办事群众、企业或基层公务员在实际政务咨询中会提出的**自然语言场景问题**。

【来源法规】《{law}》（{chapter} {section}）
【条文原文】{text}

严格要求：
1. 问题（question）必须贴近实际办事、维权或行政执法场景，**绝对禁止出现条文编号**（不得出现“第X条”“该条”等字样）。
2. {law_constraint}
3. 提取 2~4 个判断回答是否正确的核心原文短语或数字期限（key_points），每个短语 2~10 个字，必须直接出自条文原文核心结论（如“二十个工作日”“一次性告知”“不予行政处罚”“双倍工资”等）。
4. 给出 1~2 句话的标准参考答案（reference_answer）。
5. 只输出合法的 JSON 对象，不要输出任何额外说明或代码块标记，格式如下：
{{"question": "...", "key_points": ["...", "..."], "reference_answer": "..."}}"""


def clean_json(raw: str) -> dict | None:
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw).strip()
    m = re.search(r"\{[\s\S]*\}", raw)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def fallback_keypoints(text: str) -> list[str]:
    pts = []
    for m in re.finditer(r"[零一二三四五六七八九十百\d]+个?(?:工作日|日|个月|年|倍|元)|一次性告知|听证|不予行政处罚|书面|登记|行政复议", text):
        w = m.group(0)
        if w not in pts:
            pts.append(w)
        if len(pts) >= 3:
            break
    return pts or [text[:10]]


async def gen_one(cli: httpx.AsyncClient, sem: asyncio.Semaphore, doc: dict, idx_num: int, hide_law: bool) -> dict | None:
    constraint = (
        f"问题中**不要出现**“{doc['law']}”或“{doc['short']}”这部法规的名称，直接描述具体当事人的办事/执法情境。"
        if hide_law
        else f"问题可以自然提及业务领域（或简称为{doc['short']}相关事项），但绝不能提第几条。"
    )
    prompt = PROMPT_TPL.format(
        law=doc["law"],
        chapter=doc.get("chapter", ""),
        section=doc.get("section", ""),
        text=doc["text"],
        law_constraint=constraint,
    )
    async with sem:
        for attempt in range(2):
            r = await cli.post(
                "http://127.0.0.1:8010/v1/chat/completions",
                json={
                    "model": "qwen3-32b",
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2 + attempt * 0.2,
                    "max_tokens": 512,
                    "chat_template_kwargs": {"enable_thinking": False},
                },
            )
            r.raise_for_status()
            txt = r.json()["choices"][0]["message"]["content"]
            obj = clean_json(txt)
            if not obj or not obj.get("question"):
                continue
            q = obj["question"].strip()
            # 强制移除可能残留的条号
            if ARTICLE_RE.search(q):
                continue
            if hide_law and (doc["law"] in q or (len(doc["short"]) >= 4 and doc["short"] in q)):
                if attempt == 0:
                    continue
            kps = [str(x).strip() for x in (obj.get("key_points") or []) if 2 <= len(str(x).strip()) <= 16]
            # 优先保留原文真实包含或核心匹配的短语
            valid_kps = [k for k in kps if k in doc["text"]] or kps[:3] or fallback_keypoints(doc["text"])
            return {
                "qid": f"S2-{idx_num:04d}",
                "set": "S2",
                "type": "scenario_qa",
                "category": doc["category"],
                "difficulty": "hard" if hide_law else "medium",
                "question": q,
                "key_points": valid_kps[:4],
                "gold_refs": [{"law": doc["law"], "article": doc["article"], "doc_id": doc["id"]}],
                "gold_answer": doc["text"],
                "reference_answer": (obj.get("reference_answer") or doc["text"]).strip(),
                "expect": "scenario",
            }
    return None


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    rnd = random.Random(args.seed)

    by_law = defaultdict(list)
    for ln in DOCS.open(encoding="utf-8"):
        d = json.loads(ln)
        t = d["text"].strip()
        if not (50 <= len(t) <= 420) or BAD_RE.search(t) or not OP_RE.search(t):
            continue
        if any(k in d["law"] for k in CORE_KEYWORDS):
            by_law[d["law"]].append(d)

    print(f"匹配核心政务法规 {len(by_law)} 部，候选实务条文 {sum(len(v) for v in by_law.values())} 条", flush=True)
    laws = sorted(by_law.keys())
    picked = []
    per_law = max(4, (args.n + len(laws) - 1) // max(len(laws), 1) + 1)
    for law in laws:
        cands = by_law[law]
        picked.extend(rnd.sample(cands, min(per_law, len(cands))))
    rnd.shuffle(picked)
    picked = picked[: args.n + 15]  # 预留少量余量防止个别解析重试剔除

    sem = asyncio.Semaphore(8)
    async with httpx.AsyncClient(timeout=120, trust_env=False) as cli:
        tasks = [gen_one(cli, sem, d, i + 1, hide_law=(i % 2 == 1)) for i, d in enumerate(picked)]
        raw_res = await asyncio.gather(*tasks)

    items = [x for x in raw_res if x is not None][: args.n]
    for i, it in enumerate(items, 1):
        it["qid"] = f"S2-{i:04d}"

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")

    hard_n = sum(1 for x in items if x["difficulty"] == "hard")
    law_cnt = len({x["gold_refs"][0]["law"] for x in items})
    print(f"S2 生成完成：共 {len(items)} 题（hard={hard_n}, medium={len(items)-hard_n}），覆盖 {law_cnt} 部法规 -> {OUT}")
    for sample in items[:4]:
        print(" ", sample["qid"], f"[{sample['difficulty']}]", sample["question"], "->", sample["gold_refs"][0]["law"], sample["gold_refs"][0]["article"], sample["key_points"])


if __name__ == "__main__":
    asyncio.run(main())
