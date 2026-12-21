"""混合检索：条号直查 + BM25 + bge-m3 向量 + RRF 融合 + bge-reranker 重排。"""
import json
import pickle
import re
import time

import numpy as np
from rank_bm25 import BM25Okapi

from .. import llm
from ..settings import EMBED_CFG, INDEX_DIR, RERANK_CFG
from .numerals import norm_article
from .text import tokenize


class LawIndex:
    def __init__(self, name: str = "laws"):
        d = INDEX_DIR / name
        self.ready = (d / "docs.jsonl").exists()
        if not self.ready:
            return
        t0 = time.time()
        self.docs = [json.loads(l) for l in open(d / "docs.jsonl", encoding="utf-8")]
        self.laws = json.load(open(d / "laws.json", encoding="utf-8"))
        self.manifest = json.load(open(d / "manifest.json", encoding="utf-8"))
        with open(d / "bm25_tokens.pkl", "rb") as f:
            tokens = pickle.load(f)
        self.bm25 = BM25Okapi(tokens)
        self.vectors = np.load(d / "vectors.npy", mmap_mode="r") if (d / "vectors.npy").exists() else None
        # (法律全称, 条号) -> doc id
        self.by_article = {(x["law"], x["article"]): x["id"] for x in self.docs}
        self.law_docs: dict[str, list[int]] = {}
        for x in self.docs:
            self.law_docs.setdefault(x["law"], []).append(x["id"])
        # 名称匹配表：全称、去掉"中华人民共和国"的简称，按长度倒序，优先匹配最长名称
        names = {}
        for full, meta in self.laws.items():
            names[full] = full
            names.setdefault(meta["short"], full)
        self.names = sorted(names.items(), key=lambda kv: -len(kv[0]))
        self.load_time = time.time() - t0

    # ---------- 解析 ----------
    def detect_law(self, q: str) -> str | None:
        for m in re.findall(r"《([^》]+)》", q):
            m = m.strip()
            for name, full in self.names:
                if m == name:
                    return full
        for name, full in self.names:
            if len(name) >= 3 and name in q:
                return full
        return None

    def get(self, law: str, article: str):
        i = self.by_article.get((law, article))
        return self.docs[i] if i is not None else None

    # ---------- 检索 ----------
    async def search(self, query: str, k: int = 6, use_vector: bool = True, use_rerank: bool = True) -> dict:
        steps, t0 = [], time.time()
        law = self.detect_law(query)
        art = norm_article(query)
        if law:
            steps.append(f"识别到法律名称：{law}")
        if law and art:
            d = self.get(law, art)
            if d:
                steps.append(f"条号直查命中：{art}")
                return {"mode": "exact", "law": law, "article": art, "hits": [dict(d, score=1.0)],
                        "steps": steps, "time": round(time.time() - t0, 3)}
            n = len(self.laws[law]["articles"])
            steps.append(f"条号直查未命中：{law} 共 {n} 条，不存在 {art}")
            return {"mode": "exact_miss", "law": law, "article": art, "law_articles": n, "hits": [],
                    "steps": steps, "time": round(time.time() - t0, 3)}

        cand_ids = self.law_docs.get(law) if law else None
        # BM25
        q_tokens = tokenize(query)
        bm = self.bm25.get_scores(q_tokens)
        if cand_ids is not None:
            mask = np.full(len(bm), -1e9)
            mask[cand_ids] = 0
            bm = bm + mask
        bm_top = np.argsort(-bm)[:50]
        bm_top = [int(i) for i in bm_top if bm[i] > 0]
        steps.append(f"BM25 召回 {len(bm_top)} 条" + ("（限定在该法律内）" if law else ""))

        # 向量
        vec_top = []
        if use_vector and self.vectors is not None:
            try:
                qv = np.asarray((await llm.embed([query], EMBED_CFG["base_url"], EMBED_CFG["model"]))[0], dtype="float32")
                qv /= np.linalg.norm(qv) + 1e-12
                if cand_ids is not None:
                    sims = np.asarray(self.vectors[cand_ids]) @ qv
                    order = np.argsort(-sims)[:50]
                    vec_top = [int(cand_ids[i]) for i in order]
                else:
                    sims = np.asarray(self.vectors) @ qv
                    vec_top = [int(i) for i in np.argsort(-sims)[:50]]
                steps.append(f"向量召回 {len(vec_top)} 条")
            except Exception as e:
                steps.append(f"向量服务不可用，仅用 BM25（{type(e).__name__}）")

        # RRF 融合
        rrf: dict[int, float] = {}
        for rank_list in (bm_top, vec_top):
            for r, i in enumerate(rank_list):
                rrf[i] = rrf.get(i, 0) + 1 / (60 + r)
        fused = sorted(rrf, key=lambda i: -rrf[i])[:30]
        if not fused:
            return {"mode": "hybrid", "law": law, "hits": [], "steps": steps + ["没有找到相关条文"],
                    "time": round(time.time() - t0, 3)}

        scores = {i: rrf[i] for i in fused}
        reranked = False
        if use_rerank:
            try:
                texts = [f"{self.docs[i]['law']} {self.docs[i]['article']} {self.docs[i]['text']}"[:1500] for i in fused]
                rs = await llm.rerank(query, texts, RERANK_CFG["base_url"], RERANK_CFG["model"])
                scores = dict(zip(fused, rs))
                reranked = True
                steps.append(f"重排序 {len(fused)} 条候选")
            except Exception as e:
                steps.append(f"重排服务不可用，使用融合排序（{type(e).__name__}）")
        top = sorted(fused, key=lambda i: -scores[i])[:k]
        if reranked:
            # 过滤明显无关的候选（保留至少 1 条供模型判断）
            top = [i for j, i in enumerate(top) if j == 0 or scores[i] >= 0.02]
        hits = [dict(self.docs[i], score=round(float(scores[i]), 4)) for i in top]
        steps.append(f"最终返回 {len(hits)} 条")
        return {"mode": "hybrid", "law": law, "hits": hits, "steps": steps, "reranked": reranked,
                "time": round(time.time() - t0, 3)}


_index: LawIndex | None = None


def get_index() -> LawIndex:
    global _index
    if _index is None:
        _index = LawIndex()
    return _index


def reload_index():
    global _index
    _index = LawIndex()
    return _index
