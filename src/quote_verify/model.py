"""数据模型：转写稿、金句候选、校验结论。全部为纯数据结构，不依赖数据库。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Segment:
    """转写稿的一段。

    seq 是该段在整篇里的序号（同一篇内唯一）；char_timestamps 为逐字时间戳，
    形如 ((start_ms, end_ms), ...)，长度必须等于 text 长度；缺省表示引擎只给了
    段级时间戳，此时按字数比例估算。
    """

    seq: int
    text: str
    start_ms: int
    end_ms: int
    char_timestamps: tuple[tuple[int, int], ...] | None = None

    def __post_init__(self) -> None:
        if self.end_ms < self.start_ms:
            raise ValueError(f"segment {self.seq}: end_ms 早于 start_ms")
        if self.char_timestamps is not None and len(self.char_timestamps) != len(self.text):
            raise ValueError(f"segment {self.seq}: 逐字时间戳长度与文本长度不一致")

    @property
    def has_char_timestamps(self) -> bool:
        return self.char_timestamps is not None


@dataclass(frozen=True)
class Transcript:
    transcript_id: str
    segments: tuple[Segment, ...]

    def by_seq(self) -> dict[int, Segment]:
        mapping: dict[int, Segment] = {}
        for segment in self.segments:
            if segment.seq in mapping:
                raise ValueError(f"seq 重复：{segment.seq}")
            mapping[segment.seq] = segment
        return mapping


@dataclass(frozen=True)
class QuoteCandidate:
    candidate_id: str
    text: str
    declared_seq: int
    rank: float = 0.0


@dataclass(frozen=True)
class ExistingQuote:
    """同项目已入库的金句。normalized_text 为空时按 text 现算。"""

    quote_id: str
    text: str
    rank: float = 0.0
    normalized_text: str | None = None


@dataclass(frozen=True)
class VerifiedQuote:
    """通过逐字校验并定位到原文的一条金句。"""

    candidate_id: str
    text: str
    normalized_text: str
    start_seq: int
    end_seq: int
    start_offset: int
    end_offset: int
    start_ms: int
    end_ms: int
    time_source: str
    rank: float


@dataclass(frozen=True)
class Verdict:
    candidate_id: str
    rank: float
    kept: bool
    discard_reason: str | None = None
    detail: str | None = None
    similarity: float | None = None
    duplicate_of: str | None = None
    quote: VerifiedQuote | None = None
