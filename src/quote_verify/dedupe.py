"""字符级相似度。主判据是字符多重集 Jaccard，与需求一致；bigram 版本只用于报告。"""

from __future__ import annotations

from collections import Counter


def _multiset_jaccard(left: Counter[str], right: Counter[str]) -> float:
    intersection = sum((left & right).values())
    union = sum((left | right).values())
    if union == 0:
        return 0.0
    return intersection / union


def char_jaccard(a: str, b: str) -> float:
    """字符级 Jaccard（多重集口径）：交集取每个字符出现次数的较小值。"""
    if not a or not b:
        return 0.0
    return _multiset_jaccard(Counter(a), Counter(b))


def _bigrams(text: str) -> Counter[str]:
    return Counter(text[i : i + 2] for i in range(len(text) - 1))


def bigram_jaccard(a: str, b: str) -> float:
    """字符二元组 Jaccard，仅作报告，不参与去重判定。"""
    if len(a) < 2 or len(b) < 2:
        return 0.0
    return _multiset_jaccard(_bigrams(a), _bigrams(b))
