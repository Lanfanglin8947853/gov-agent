"""构建法律法规知识库索引。

数据来源：LawRefBook/Laws（整理自国家法律法规数据库 flk.npc.gov.cn、国家规章库等）。
切分策略：按"条"切分，每条记录所属法律、章节、条号、版本日期。

用法（在服务器项目目录下）:
    .venv/bin/python -m backend.rag.ingest --scope laws          # 只入库法律
    .venv/bin/python -m backend.rag.ingest --scope laws+regs     # 法律 + 行政法规
"""
import argparse
import hashlib
import json
import pickle
import re
import subprocess
import time
from collections import defaultdict
from pathlib import Path

import httpx
import numpy as np

from ..settings import DATA_DIR, EMBED_CFG, INDEX_DIR
from .numerals import ARTICLE_RE, norm_article
from .text import tokenize

RAW = DATA_DIR / "raw" / "Laws"
LAW_DIRS = ["宪法", "宪法相关法", "民法典", "民法商法", "行政法", "经济法", "社会法",
            "刑法", "诉讼与非诉讼程序法", "生态环境法"]
REG_DIRS = ["行政法规"]
FNAME_RE = re.compile(r"^(.+?)\((\d{4}-\d{2}-\d{2})\)\.md$")
ART_LINE_RE = re.compile(r"^(第[零〇一二两三四五六七八九十百千\d]+条(?:之[一二三四五六七八九十]+)?)[\s　]*(.*)$")


CIVIL_CODE_ORDER = ["总则", "物权编", "合同编", "人格权编", "婚姻家庭编", "继承编", "侵权责任编", "附则"]


def pick_latest(dirs):
    """同名法律保留最新版本；民法典分编文件（文件名无日期）按编序纳入。"""
    best = {}
    for d in dirs:
        for p in (RAW / d).rglob("*.md"):
            m = FNAME_RE.match(p.name)
            if not m:
                continue
            name, date = m.groups()
            key = (d, name)
            if key not in best or date > best[key][1]:
                best[key] = (p, date)
    items = [(d, name, p, date) for (d, name), (p, date) in sorted(best.items())]
    if "民法典" in dirs:
        for stem in CIVIL_CODE_ORDER:
            p = RAW / "民法典" / f"{stem}.md"
            if p.exists():
                items.append(("民法典", stem, p, "2020-05-28"))
    return items


def parse_law(path: Path):
    lines = path.read_text(encoding="utf-8").splitlines()
    title, book, header, body_start = "", "", [], 0
    for i, ln in enumerate(lines):
        if ln.startswith("# "):
            if not title:
                title = ln[2:].strip()
            elif not book:
                book = ln[2:].strip()
            continue
        if "<!-- INFO END -->" in ln:
            body_start = i + 1
            break
        if title and ln.strip() and not ln.startswith("#"):
            header.append(ln.strip())
    h2, h3, h4 = "", "", ""
    arts, cur = [], None
    for ln in lines[body_start:]:
        s = ln.strip()
        if not s:
            continue
        if s.startswith("## "):
            h2, h3, h4 = s[3:].strip(), "", ""
            continue
        if s.startswith("### "):
            h3, h4 = s[4:].strip(), ""
            continue
        if s.startswith("#### "):
            h4 = s[5:].strip()
            continue
        if s.startswith("#"):
            continue
        m = ART_LINE_RE.match(s)
        if m:
            chapter = " ".join(x for x in (book, h2) if x)
            section = " ".join(x for x in (h3, h4) if x)
            cur = {"article": norm_article(m.group(1)) or m.group(1), "chapter": chapter,
                   "section": section, "paras": [m.group(2).strip()] if m.group(2).strip() else []}
            arts.append(cur)
        elif cur is not None:
            cur["paras"].append(s)
    return title, header, arts


def short_name(title: str) -> str:
    return re.sub(r"^中华人民共和国", "", title)


def build(scope: str, batch: int = 128):
    dirs = LAW_DIRS + (REG_DIRS if "regs" in scope else [])
    out = INDEX_DIR / "laws"
    out.mkdir(parents=True, exist_ok=True)
    try:
        commit = subprocess.check_output(["git", "-C", str(RAW), "rev-parse", "HEAD"], text=True).strip()
    except Exception:
        commit = "unknown"

    docs, manifest, laws_meta = [], [], {}
    for cat, name, path, date in pick_latest(dirs):
        title, header, arts = parse_law(path)
        if not arts:
            continue
        title = title or name
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        rel = path.relative_to(RAW).as_posix()
        manifest.append({"law": title, "category": cat, "version_date": date, "file": rel,
                         "sha256": sha, "articles": len(arts)})
        if title in laws_meta:
            laws_meta[title]["articles"].extend(a["article"] for a in arts)
        else:
            laws_meta[title] = {"short": short_name(title), "category": cat, "version_date": date,
                                "header": header, "articles": [a["article"] for a in arts]}
        for a in arts:
            text = "\n".join(a["paras"])
            docs.append({
                "id": len(docs), "law": title, "short": short_name(title), "category": cat,
                "version_date": date, "chapter": a["chapter"], "section": a["section"],
                "article": a["article"], "text": text, "file": rel,
            })
    print(f"法律/法规 {len(laws_meta)} 部，条文 {len(docs)} 条")

    with open(out / "docs.jsonl", "w", encoding="utf-8") as f:
        for d in docs:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    with open(out / "laws.json", "w", encoding="utf-8") as f:
        json.dump(laws_meta, f, ensure_ascii=False)
    with open(out / "manifest.json", "w", encoding="utf-8") as f:
        json.dump({"source": "https://github.com/LawRefBook/Laws", "commit": commit,
                   "built_at": time.strftime("%Y-%m-%d %H:%M:%S"), "scope": scope,
                   "laws": len(laws_meta), "articles": len(docs), "files": manifest},
                  f, ensure_ascii=False, indent=1)

    # BM25 分词语料
    t0 = time.time()
    tokens = [tokenize(f"{d['short']} {d['chapter']} {d['article']} {d['text']}") for d in docs]
    with open(out / "bm25_tokens.pkl", "wb") as f:
        pickle.dump(tokens, f)
    print(f"BM25 分词完成 {time.time() - t0:.1f}s")

    # 向量：调用 vLLM 上的 bge-m3
    t0 = time.time()
    vecs = []
    with httpx.Client(timeout=300, trust_env=False) as cli:
        for i in range(0, len(docs), batch):
            chunk = [f"{d['short']} {d['chapter']} {d['article']}\n{d['text']}"[:2000] for d in docs[i:i + batch]]
            r = cli.post(f"{EMBED_CFG['base_url']}/embeddings", json={"model": EMBED_CFG["model"], "input": chunk})
            r.raise_for_status()
            vecs.extend(e["embedding"] for e in sorted(r.json()["data"], key=lambda x: x["index"]))
            if (i // batch) % 50 == 0:
                print(f"  向量化 {i + len(chunk)}/{len(docs)}")
    arr = np.asarray(vecs, dtype="float32")
    arr /= np.linalg.norm(arr, axis=1, keepdims=True) + 1e-12
    np.save(out / "vectors.npy", arr)
    print(f"向量化完成 {arr.shape} {time.time() - t0:.1f}s")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", default="laws+regs")
    build(ap.parse_args().scope)
