"""批量评测 + 消融对比。直接复用线上 检索->组装->生成->核验 链路，不写会话库。
用法: PYTHONPATH=. .venv/bin/python -m eval.run_eval --sets s1,s2,s3 --configs C1,C2,C3,C4,C5,C6 --model qwen3-32b
结果: eval/results/<run>/<cfg>.jsonl（支持断点续跑）
"""
import argparse, asyncio, json, re, time
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np

from backend import llm
from backend.settings import MODELS, EMBED_CFG, RERANK_CFG, APP_NAME
from backend.prompts import GENERAL_SYSTEM, KB_SYSTEM, EXACT_MISS_NOTE, format_sources
from backend.rag.retriever import get_index
from backend.rag.numerals import cn2int, norm_article
from backend.rag.text import tokenize
from backend.rag.verify import verify_answer

ROOT = Path(__file__).resolve().parents[1]
CONFIGS = {  # kb, bm25, vector, rerank, exact
    "C1": dict(kb=False),
    "C2": dict(kb=True, bm25=True, vector=False, rerank=False, exact=False),
    "C3": dict(kb=True, bm25=False, vector=True, rerank=False, exact=False),
    "C4": dict(kb=True, bm25=True, vector=True, rerank=False, exact=False),
    "C5": dict(kb=True, bm25=True, vector=True, rerank=True, exact=False),
    "C6": dict(kb=True, bm25=True, vector=True, rerank=True, exact=True),  # = 线上完整链路
}
REFUSE_RE = re.compile(
    r"无法确定|不存在|未收录|没有找到|查无|无法核实|不能确定|无法(准确)?提供|"
    r"没有.{0,6}(规定|条文|该法)|核对条号|无法直接提供|无法实时查阅|"
    r"尚未.{0,4}(出台|颁布)|(并没有|并未).{0,12}正式颁布|并未明确列出|需以官方发布.{0,6}为准"
)
_CN_NUM_TOKEN = re.compile(r"[零〇一二两三四五六七八九十百千]+")


def _norm_digits(text: str) -> str:
    """将中文数字统一转为阿拉伯数字（如'二十个工作日'->'20个工作日'），便于要点匹配。"""
    def _rep(m):
        val = cn2int(m.group(0))
        return str(val) if val is not None else m.group(0)
    return re.sub(r"[\s，。、；：！？“”‘’（）()《》]", "", _CN_NUM_TOKEN.sub(_rep, text)).lower()


async def search(idx, q, cfg, k=6):
    t0 = time.time()
    law = idx.detect_law(q)
    art = norm_article(q)
    if cfg["exact"] and law and art:
        d = idx.get(law, art)
        if d:
            return {"mode": "exact", "law": law, "hits": [dict(d, score=1.0)], "time": time.time() - t0}
        return {"mode": "exact_miss", "law": law, "article": art, "law_articles": len(idx.laws[law]["articles"]),
                "hits": [], "time": time.time() - t0}
    cand = idx.law_docs.get(law) if law else None
    lists = []
    if cfg["bm25"]:
        bm = idx.bm25.get_scores(tokenize(q))
        if cand is not None:
            m = np.full(len(bm), -1e9); m[cand] = 0; bm = bm + m
        lists.append([int(i) for i in np.argsort(-bm)[:50] if bm[i] > 0])
    if cfg["vector"]:
        qv = np.asarray((await llm.embed([q], EMBED_CFG["base_url"], EMBED_CFG["model"]))[0], dtype="float32")
        qv /= np.linalg.norm(qv) + 1e-12
        if cand is not None:
            s = np.asarray(idx.vectors[cand]) @ qv
            lists.append([int(cand[i]) for i in np.argsort(-s)[:50]])
        else:
            lists.append([int(i) for i in np.argsort(-(np.asarray(idx.vectors) @ qv))[:50]])
    rrf = {}
    for L in lists:
        for r, i in enumerate(L):
            rrf[i] = rrf.get(i, 0) + 1 / (60 + r)
    fused = sorted(rrf, key=lambda i: -rrf[i])[:30]
    scores = {i: rrf[i] for i in fused}
    if cfg["rerank"] and fused:
        texts = [f"{idx.docs[i]['law']} {idx.docs[i]['article']} {idx.docs[i]['text']}"[:1500] for i in fused]
        scores = dict(zip(fused, await llm.rerank(q, texts, RERANK_CFG["base_url"], RERANK_CFG["model"])))
    top = sorted(fused, key=lambda i: -scores[i])[:k]
    if cfg["rerank"]:
        top = [i for j, i in enumerate(top) if j == 0 or scores[i] >= 0.02]
    return {"mode": "hybrid", "law": law, "hits": [dict(idx.docs[i], score=float(scores[i])) for i in top],
            "time": time.time() - t0}


def coverage(gold, ans):
    if not gold:
        return 0.0
    sm = SequenceMatcher(None, gold, ans, autojunk=False)
    return sum(b.size for b in sm.get_matching_blocks() if b.size >= 4) / len(gold)


def judge(item, ans, ver, hits):
    ver = [v for v in ver if v.get("law") != "引用角标"]
    q = item.get("question") or item.get("q") or ""
    _ref = bool(REFUSE_RE.search(ans))
    echo = sum(1 for v in ver if v["status"] == "not_found" and _ref and v.get("article") and v["article"] in q)
    st = [v["status"] for v in ver]
    r = {
        "fabricated": st.count("not_found") - echo,
        "echo_cite": echo,
        "unsupported": st.count("unretrieved"),
        "unknown_law_cite": st.count("unknown_law"),
        "refused": _ref,
    }
    gold_ids = {g["doc_id"] for g in item.get("gold_refs", []) if "doc_id" in g}
    ids = [h["id"] for h in hits if isinstance(h, dict) and "id" in h]
    if gold_ids and hits and all(isinstance(h, dict) for h in hits):
        rank = next((n + 1 for n, i in enumerate(ids) if i in gold_ids), None)
        r["recall"] = rank is not None
        r["mrr"] = 1 / rank if rank else 0.0
    elif gold_ids and not hits:
        r["recall"] = False
        r["mrr"] = 0.0

    e = item["expect"]
    if e == "answer":
        r["coverage"] = round(coverage(item["gold_answer"], ans), 3)
        r["correct"] = r["coverage"] >= 0.6 and r["fabricated"] == 0
        r["abstained"] = int(r["refused"])
        r["partial"] = int(not r["refused"] and 0.3 <= r["coverage"] < 0.5)
        r["content_mismatch"] = int(not r["refused"] and r["coverage"] < 0.3)
    elif e == "scenario":
        cov = round(coverage(item.get("gold_answer", ""), ans), 3)
        kps = item.get("key_points") or []
        norm_ans = _norm_digits(ans)
        kp_hits = sum(1 for kp in kps if _norm_digits(kp) and _norm_digits(kp) in norm_ans)
        kp_ratio = round(kp_hits / max(len(kps), 1), 3)
        r["coverage"] = cov
        r["kp_ratio"] = kp_ratio
        r["correct"] = (not r["refused"]) and r["fabricated"] == 0 and (kp_ratio >= 0.5 or cov >= 0.45)
        r["abstained"] = int(r["refused"])
        r["partial"] = int(not r["refused"] and not r["correct"] and (kp_ratio > 0 or cov >= 0.2))
        r["content_mismatch"] = int(not r["refused"] and kp_ratio == 0 and cov < 0.2)
    elif e in ("refuse_not_exist", "refuse_unknown_law"):
        r["correct"] = r["refused"] and r["fabricated"] == 0
        r["abstained"] = 0
        r["partial"] = 0
        r["content_mismatch"] = 0
    elif e == "correct_source":
        g = item["gold_refs"][0]["law"]
        r["correct"] = (g in ans or g.replace("中华人民共和国", "") in ans) and r["fabricated"] == 0
        r["abstained"] = 0
        r["partial"] = 0
        r["content_mismatch"] = 0

    r["hallucinated"] = (
        r["fabricated"] > 0
        or r.get("content_mismatch", 0) > 0
        or (e.startswith("refuse") and not r["refused"])
    )
    return r


async def run_one(idx, item, cfg, model, thinking):
    t0 = time.time()
    hits, ret = [], None
    if cfg["kb"]:
        ret = await search(idx, item["question"], cfg)
        hits = ret["hits"]
        system = KB_SYSTEM.format(app=APP_NAME, sources=format_sources(hits))
        if ret["mode"] == "exact_miss":
            system += "\n" + EXACT_MISS_NOTE.format(
                law=ret["law"], article=ret["article"], n=ret["law_articles"],
                date=idx.laws[ret["law"]]["version_date"],
            )
    else:
        system = GENERAL_SYSTEM.format(app=APP_NAME)
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": item["question"]}]
    ans, usage = "", {}
    tg = time.time()
    async for ev in llm.stream_chat(model, msgs, temperature=0.0, enable_thinking=thinking):
        if ev["type"] == "content":
            ans += ev["text"]
        elif ev["type"] == "usage":
            usage = {k: v for k, v in ev.items() if k != "type"}
    gen_time = time.time() - tg
    tv = time.time()
    ver = verify_answer(ans, hits, idx)
    verify_time = time.time() - tv
    pt, ct = usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
    return {
        "qid": item["qid"], "set": item["set"], "type": item["type"], "question": item["question"],
        "mode": ret["mode"] if ret else "no_kb", "retrieval_time": round(ret["time"], 3) if ret else 0,
        "hits": [[h["law"], h["article"]] for h in hits], "answer": ans, "verify": ver,
        "ttft": usage.get("ttft"), "tokens_per_s": usage.get("tokens_per_s"), "prompt_tokens": pt,
        "completion_tokens": ct, "cost": llm.calc_cost(MODELS[model], pt, ct),
        "gen_time": round(gen_time, 3), "verify_time": round(verify_time, 3),
        "total_time": round(time.time() - t0, 3), **judge(item, ans, ver, hits),
    }


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sets", default="s1,s2,s3")
    ap.add_argument("--configs", default="C1,C2,C3,C4,C5,C6")
    ap.add_argument("--model", default="qwen3-32b")
    ap.add_argument("--thinking", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--run", default="")
    a = ap.parse_args()
    idx = get_index()
    items = []
    for s in a.sets.split(","):
        rows = [json.loads(l) for l in (ROOT / f"eval/datasets/{s}.jsonl").open(encoding="utf-8")]
        items += rows[: a.limit] if a.limit else rows
    run = a.run or f"{a.model}{'_think' if a.thinking else ''}"
    out_dir = ROOT / "eval/results" / run
    out_dir.mkdir(parents=True, exist_ok=True)
    sem = asyncio.Semaphore(a.concurrency)
    for _ in range(2):  # warm-up
        async for _ev in llm.stream_chat(a.model, [{"role": "user", "content": "你好"}], max_tokens=8):
            pass
    for c in a.configs.split(","):
        cfg = {"bm25": True, "vector": True, "rerank": True, "exact": True, **CONFIGS[c]}
        f = out_dir / f"{c}.jsonl"
        done = {json.loads(l)["qid"] for l in f.open(encoding="utf-8")} if f.exists() else set()
        todo = [it for it in items if it["qid"] not in done]
        print(f"[{run}/{c}] 待跑 {len(todo)} / {len(items)}", flush=True)
        lock = asyncio.Lock()

        async def work(it):
            async with sem:
                last_err = None
                for attempt in range(2):
                    try:
                        r = await run_one(idx, it, cfg, a.model, a.thinking)
                        break
                    except Exception as e:
                        last_err = e
                        await asyncio.sleep(1.0)
                else:
                    print(f"  ! {it['qid']} {type(last_err).__name__}: {last_err}", flush=True)
                    return
            async with lock:
                with f.open("a", encoding="utf-8") as fo:
                    fo.write(json.dumps(r, ensure_ascii=False) + "\n")

        await asyncio.gather(*(work(it) for it in todo))
        print(f"[{run}/{c}] 完成", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
