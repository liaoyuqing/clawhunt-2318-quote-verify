"""归一化：全角半角统一、去标点空白、去口语填充词，并保留到原文字符的位置映射。

位置映射是硬要求：匹配只能落在归一化后的串上，但 start_offset / end_offset 必须回到
原文下标，否则时间戳会算到别的字上。

实现顺序很关键：
1) 逐字符做 NFKC（单字符 NFKC 与整串 NFKC 在全角数字/字母/标点上结果一致，且能 1:1
   保留原文下标），空白先留成 " " 占位，不当场删；
2) 在「还带空白与标点」的串上做填充词最长匹配——英文填充词（like / um）必须要求词边界，
   若先把空格删掉，like 会把 likely 拆开，we 与 like 的边界也会消失；
3) 最后统一丢掉空白、标点与控制字符并转小写。
"""

from __future__ import annotations

import unicodedata

# 口语填充词表。删除对原文与候选是对称的，逐字金句不受影响；
# 改写候选也不会因为删词而变成命中，因为这些词在原文里同样被删掉了。
# 顺序无关：匹配时按桶内长度降序，天然最长优先。
FILLER_WORDS: tuple[str, ...] = (
    "怎么说呢",
    "你知道",
    "对吧",
    "这个",
    "那个",
    "然后",
    "就是",
    "其实",
    "的话",
    "嗯",
    "呃",
    "啊",
    "唉",
    "哎",
    "哦",
    "呀",
    "呢",
    "吧",
    "嘛",
    "you know",
    "i mean",
    "um",
    "uh",
    "erm",
    "like",
)

_DROPPED_CATEGORIES = frozenset({"P", "Z", "C"})


def _is_ascii_alpha(ch: str) -> bool:
    return ch.isascii() and ch.isalpha()


class _FillerIndex:
    """按首字符分桶的填充词索引，桶内按长度降序，实现最长匹配。"""

    def __init__(self, words: tuple[str, ...]) -> None:
        table: dict[str, list[str]] = {}
        for word in words:
            table.setdefault(word[0], []).append(word)
        for bucket in table.values():
            bucket.sort(key=len, reverse=True)
        self._table = {key: tuple(value) for key, value in table.items()}

    def match_at(self, text: str, pos: int) -> str | None:
        for word in self._table.get(text[pos], ()):
            if not text.startswith(word, pos):
                continue
            end = pos + len(word)
            # 英文词要求词边界，避免把 like 从 likely 里删掉、把 um 从 umbrella 里删掉
            if _is_ascii_alpha(word[0]) and pos > 0 and _is_ascii_alpha(text[pos - 1]):
                continue
            if _is_ascii_alpha(word[-1]) and end < len(text) and _is_ascii_alpha(text[end]):
                continue
            return word
        return None


_FILLERS = _FillerIndex(FILLER_WORDS)


class Normalized:
    """归一化结果：text 与 origin_index 等长，origin_index[i] 是 text[i] 在原文中的下标。"""

    __slots__ = ("text", "origin_index")

    def __init__(self, text: str, origin_index: tuple[int, ...]) -> None:
        self.text = text
        self.origin_index = origin_index

    def __len__(self) -> int:
        return len(self.text)

    def origin_of(self, pos: int) -> int:
        return self.origin_index[pos]

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Normalized):
            return NotImplemented
        return self.text == other.text and self.origin_index == other.origin_index

    def __repr__(self) -> str:
        return f"Normalized({self.text!r}, {len(self.origin_index)} chars)"


def _buffer(raw: str) -> tuple[list[str], list[int]]:
    """NFKC + 小写，空白保留为占位符。返回 (逐字符列表, 对应原文下标)。"""
    chars: list[str] = []
    origins: list[int] = []
    for idx, ch in enumerate(raw):
        for piece in unicodedata.normalize("NFKC", ch):
            chars.append(piece.lower())
            origins.append(idx)
    return chars, origins


def normalize_with_map(raw: str) -> Normalized:
    """归一化并保留位置映射。空串或纯标点会得到空结果。"""
    chars, origins = _buffer(raw)
    joined = "".join(chars)
    kept_chars: list[str] = []
    kept_origins: list[int] = []
    pos = 0
    size = len(joined)
    while pos < size:
        word = _FILLERS.match_at(joined, pos)
        if word is None:
            kept_chars.append(joined[pos])
            kept_origins.append(origins[pos])
            pos += 1
            continue
        pos += len(word)
    out: list[str] = []
    out_origins: list[int] = []
    for ch, origin in zip(kept_chars, kept_origins):
        if ch.isspace():
            continue
        if unicodedata.category(ch)[0] in _DROPPED_CATEGORIES:
            continue
        out.append(ch)
        out_origins.append(origin)
    return Normalized("".join(out), tuple(out_origins))


def normalize(raw: str) -> str:
    """只取归一化文本。"""
    return normalize_with_map(raw).text
