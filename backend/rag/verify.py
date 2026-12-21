"""引用核验：检查回答中出现的"《某法》第X条"是否真实存在、是否来自检索到的依据。

状态说明：
  verified     —— 条文存在，且在本次提供给模型的依据中
  unretrieved  —— 条文在知识库中存在，但不在本次依据中（模型凭记忆引用，需人工确认内容）
  not_found    —— 知识库中该法律不存在此条（疑似编造）
  unknown_law  —— 知识库未收录该法律，无法核验
"""
import re

from .numerals import ARTICLE_RE, norm_article

# 《法律名》第X条（可连续：第X条、第Y条）
CITE_RE = re.compile(r"《([^》]{2,40})》((?:第[零〇一二两三四五六七八九十百千\d]+条(?:之[一二三四五六七八九十]+)?[、和及与,，至]*)+)")
BARE_RE = re.compile(r"(?<![》\w])((?:本法|该法)?第[零〇一二两三四五六七八九十百千\d]+条)")


# 回答中的 [1]、[2] 角标引用
BRACKET_CITE_RE = re.compile(r"\[(\d{1,2})\]")


def verify_answer(answer: str, sources: list[dict], index) -> list[dict]:
    if not index or not index.ready:
        return []
    src_keys = {(s["law"], s["article"]) for s in sources}
    src_laws = [s["law"] for s in sources]
    results, seen = [], set()

    def check(law_full, law_text, art):
        key = (law_full or law_text, art)
        if key in seen:
            return
        seen.add(key)
        item = {"law": law_full or law_text, "article": art}
        if not law_full:
            item.update(status="unknown_law", note="知识库未收录该法律")
        elif (law_full, art) in src_keys:
            item.update(status="verified", note="与检索依据一致")
        elif index.get(law_full, art):
            d = index.get(law_full, art)
            item.update(status="unretrieved", note="条文存在，但不在本次检索依据中", text=d["text"][:300])
        else:
            n = len(index.laws[law_full]["articles"])
            item.update(status="not_found", note=f"该法共 {n} 条，不存在此条，疑似编造")
        results.append(item)

    for m in CITE_RE.finditer(answer):
        name = m.group(1).strip()
        law_full = index.detect_law(f"《{name}》")
        for a in ARTICLE_RE.finditer(m.group(2)):
            art = norm_article(a.group(0))
            if art:
                check(law_full, name, art)

    # 核验 [1]、[2] 角标引用是否对应真实检索条文或越界
    if sources:
        for m in BRACKET_CITE_RE.finditer(answer):
            idx = int(m.group(1))
            if 1 <= idx <= len(sources):
                s = sources[idx - 1]
                check(s["law"], s["law"], s["article"])
            else:
                key = ("引用角标", f"[{idx}]")
                if key not in seen:
                    seen.add(key)
                    results.append({
                        "law": "引用角标",
                        "article": f"[{idx}]",
                        "status": "not_found",
                        "note": f"超出本次检索条文范围（共 {len(sources)} 条）",
                    })

    # 法律名未加书名号，如"中华人民共和国刑法第X条"
    covered0 = [m.span() for m in CITE_RE.finditer(answer)]
    for name, full in getattr(index, "names", []):
        if len(name) < 2 or name not in answer:
            continue
        pat = re.compile(re.escape(name) + r"[^《》。\n]{0,15}?(第[零〇一二两三四五六七八九十百千\d]+条(?:之[一二三四五六七八九十]+)?)")
        for m in pat.finditer(answer):
            if any(s <= m.start() < e for s, e in covered0):
                continue
            art = norm_article(m.group(1))
            if art:
                check(full, full, art)

    # 没写法律名的"第X条"：如果依据只涉及一部法律，就按这部法律核验
    covered = {m.span() for m in CITE_RE.finditer(answer)}
    uniq_laws = list(dict.fromkeys(src_laws))
    if len(uniq_laws) == 1:
        for m in BARE_RE.finditer(answer):
            if any(s <= m.start() < e for s, e in covered):
                continue
            art = norm_article(m.group(1))
            if art:
                check(uniq_laws[0], uniq_laws[0], art)
    return results
