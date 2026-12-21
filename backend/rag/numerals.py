"""中文数字与阿拉伯数字互转（用于条号规范化，支持 0-9999）。"""
import re

_DIGITS = "零一二三四五六七八九"
_CN2D = {c: i for i, c in enumerate(_DIGITS)}
_CN2D.update({"〇": 0, "两": 2})
_UNITS = {"十": 10, "百": 100, "千": 1000}


def cn2int(s: str) -> int | None:
    s = s.strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    total, num = 0, 0
    for ch in s:
        if ch in _CN2D:
            num = _CN2D[ch]
        elif ch in _UNITS:
            total += (num or 1) * _UNITS[ch]
            num = 0
        else:
            return None
    return total + num


def int2cn(n: int) -> str:
    if n == 0:
        return "零"
    parts = []
    units = [(1000, "千"), (100, "百"), (10, "十")]
    zero = False
    for val, u in units:
        d = n // val
        n %= val
        if d:
            if zero:
                parts.append("零")
                zero = False
            parts.append(_DIGITS[d] + u)
        elif parts:
            zero = True
    if n:
        if zero:
            parts.append("零")
        parts.append(_DIGITS[n])
    s = "".join(parts)
    return s[1:] if s.startswith("一十") else s


ARTICLE_RE = re.compile(r"第([零〇一二两三四五六七八九十百千\d]+)条(?:之([一二三四五六七八九十]+))?")


def norm_article(raw: str) -> str | None:
    """'第36条' / '第三十六条' -> '第三十六条'"""
    m = ARTICLE_RE.search(raw)
    if not m:
        return None
    n = cn2int(m.group(1))
    if n is None:
        return None
    return f"第{int2cn(n)}条" + (f"之{m.group(2)}" if m.group(2) else "")
