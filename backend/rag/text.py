"""中文分词（BM25 用）。"""
import re

import jieba

jieba.setLogLevel(60)

_STOP = set("的 了 是 在 和 与 或 及 等 对 由 为 以 于 其 之 者 应当 可以 本法 规定 有关 依照 按照 "
            "什么 怎么 如何 哪些 吗 呢 请问 是否 多少 一下".split())
_PUNCT = re.compile(r"^[\W_]+$")


def tokenize(text: str) -> list[str]:
    return [w for w in jieba.cut_for_search(text) if w.strip() and w not in _STOP and not _PUNCT.match(w)]
