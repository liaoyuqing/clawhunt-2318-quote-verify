"""逐字校验与定位。纯函数，不触碰数据库。"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from .dedupe import char_jaccard
from .model import ExistingQuote, QuoteCandidate, Segment, Transcript, Verdict, VerifiedQuote
from .normalize import normalize, normalize_with_map

# 需求：声明的 seq 及其前后各 2 段
WINDOW_RADIUS = 2
# 需求：字符级 Jaccard ≥ 0.8 视为重复
DUP_THRESHOLD = 0.8

REASON_NOT_VERBATIM = "not_verbatim"
REASON_DUPLICATE = "duplicate"


@dataclass(frozen=True)
class _Run:
    """一段连续 seq 拼成的检索流。断号处不连读，避免把不相邻的段落拼成假命中。"""

    text: str
    seqs: tuple[int, ...]
    offsets: tuple[int, ...]


def _build_run(segments: Sequence[Segment]) -> _Run:
    chars: list[str] = []
    seqs: list[int] = []
    offsets: list[int] = []
    for segment in segments:
        normalized = normalize_with_map(segment.text)
        chars.append(normalized.text)
        seqs.extend([segment.seq] * len(normalized.text))
        offsets.extend(normalized.origin_index)
    return _Run("".join(chars), tuple(seqs), tuple(offsets))


def _runs_in_window(transcript: Transcript, declared_seq: int, radius: int = WINDOW_RADIUS) -> list[_Run]:
    ordered = sorted(transcript.segments, key=lambda item: item.seq)
    window = [s for s in ordered if abs(s.seq - declared_seq) <= radius]
    runs: list[_Run] = []
    current: list[Segment] = []
    for segment in window:
        if current and segment.seq != current[-1].seq + 1:
            runs.append(_build_run(current))
            current = []
        current.append(segment)
    if current:
        runs.append(_build_run(current))
    return [run for run in runs if run.text]


def _occurrences(haystack: str, needle: str) -> Iterable[int]:
    pos = haystack.find(needle)
    while pos != -1:
        yield pos
        pos = haystack.find(needle, pos + 1)


def _locate_time(
    segments: dict[int, Segment],
    start_seq: int,
    start_offset: int,
    end_seq: int,
    end_offset: int,
) -> tuple[int, int, str]:
    """返回 (start_ms, end_ms, time_source)。逐字时间戳直接取，缺失时按字数比例估算。"""
    start_segment = segments[start_seq]
    end_segment = segments[end_seq]
    used_char = False
    used_ratio = False
    start_ts = start_segment.char_timestamps
    end_ts = end_segment.char_timestamps
    if start_ts is not None:
        start_ms = start_ts[start_offset][0]
        used_char = True
    else:
        start_ms = _ratio_ms(start_segment, start_offset, "start")
        used_ratio = True
    if end_ts is not None:
        end_ms = end_ts[end_offset][1]
        used_char = True
    else:
        end_ms = _ratio_ms(end_segment, end_offset, "end")
        used_ratio = True
    if used_char and used_ratio:
        source = "mixed"
    elif used_char:
        source = "char"
    else:
        source = "segment_ratio"
    return start_ms, end_ms, source


def _ratio_ms(segment: Segment, offset: int, edge: str) -> int:
    """按字数比例估算单字的时间边界。第 i 个字占 [start + span*i/n, start + span*(i+1)/n)。"""
    length = len(segment.text)
    if length == 0:
        return segment.start_ms if edge == "start" else segment.end_ms
    span = segment.end_ms - segment.start_ms
    if edge == "start":
        return round(segment.start_ms + span * (offset / length))
    return round(segment.start_ms + span * ((offset + 1) / length))


def _match(transcript: Transcript, candidate: QuoteCandidate):
    needle = normalize(candidate.text)
    if not needle:
        return None
    segments = transcript.by_seq()
    best_key: tuple[int, int] | None = None
    best = None
    for run in _runs_in_window(transcript, candidate.declared_seq):
        for pos in _occurrences(run.text, needle):
            key = (abs(run.seqs[pos] - candidate.declared_seq), pos)
            if best_key is not None and key >= best_key:
                continue
            tail = pos + len(needle) - 1
            start_seq, start_offset = run.seqs[pos], run.offsets[pos]
            end_seq, end_offset = run.seqs[tail], run.offsets[tail]
            start_ms, end_ms, source = _locate_time(segments, start_seq, start_offset, end_seq, end_offset)
            best_key = key
            best = VerifiedQuote(
                candidate_id=candidate.candidate_id,
                text=candidate.text,
                normalized_text=needle,
                start_seq=start_seq,
                end_seq=end_seq,
                start_offset=start_offset,
                end_offset=end_offset,
                start_ms=start_ms,
                end_ms=end_ms,
                time_source=source,
                rank=candidate.rank,
            )
    return best


def verify_quote(
    transcript: Transcript,
    candidate: QuoteCandidate,
    existing: Sequence[ExistingQuote] = (),
    kept_so_far: Sequence[VerifiedQuote] = (),
) -> Verdict:
    """单条候选的判定：先逐字校验，再对同项目已有金句与同批已保留金句做相似度去重。

    重复判定用字符级 Jaccard >= 0.8；命中时只保留排名靠前的一条，排名相同时保留先到的。
    """
    quote = _match(transcript, candidate)
    if quote is None:
        return Verdict(
            candidate_id=candidate.candidate_id,
            rank=candidate.rank,
            kept=False,
            discard_reason=REASON_NOT_VERBATIM,
            detail="归一化后未能在声明 seq 前后各 %d 段内找到连续子串" % WINDOW_RADIUS,
        )
    for other in kept_so_far:
        score = char_jaccard(quote.normalized_text, other.normalized_text)
        if score >= DUP_THRESHOLD:
            return Verdict(
                candidate_id=candidate.candidate_id,
                rank=candidate.rank,
                kept=False,
                discard_reason=REASON_DUPLICATE,
                similarity=score,
                duplicate_of=other.candidate_id,
                quote=quote,
            )
    for item in existing:
        other_text = item.normalized_text or normalize(item.text)
        score = char_jaccard(quote.normalized_text, other_text)
        if score >= DUP_THRESHOLD:
            return Verdict(
                candidate_id=candidate.candidate_id,
                rank=candidate.rank,
                kept=False,
                discard_reason=REASON_DUPLICATE,
                similarity=score,
                duplicate_of=item.quote_id,
                quote=quote,
            )
    return Verdict(candidate_id=candidate.candidate_id, rank=candidate.rank, kept=True, quote=quote)


def verify_candidates(
    transcript: Transcript,
    candidates: Sequence[QuoteCandidate],
    existing: Sequence[ExistingQuote] = (),
) -> tuple[list[VerifiedQuote], dict[str, object]]:
    """批量校验。按 rank 降序处理（同 rank 保持输入顺序），排名靠前的先占位。

    返回 (保留的 VerifiedQuote 列表, 统计字典)，统计字典供评测脚本直接读取：
    {"total", "kept", "discarded_total", "discarded": {"not_verbatim", "duplicate"}, "verdicts": [...]}
    """
    ordered = sorted(enumerate(candidates), key=lambda pair: (-pair[1].rank, pair[0]))
    kept: list[VerifiedQuote] = []
    verdicts: list[Verdict] = []
    for _index, candidate in ordered:
        verdict = verify_quote(transcript, candidate, existing=existing, kept_so_far=kept)
        verdicts.append(verdict)
        if verdict.kept and verdict.quote is not None:
            kept.append(verdict.quote)
    discarded = {REASON_NOT_VERBATIM: 0, REASON_DUPLICATE: 0}
    for verdict in verdicts:
        if not verdict.kept and verdict.discard_reason is not None:
            discarded[verdict.discard_reason] = discarded.get(verdict.discard_reason, 0) + 1
    stats: dict[str, object] = {
        "total": len(candidates),
        "kept": len(kept),
        "discarded_total": len(candidates) - len(kept),
        "discarded": discarded,
        "verdicts": [
            {
                "candidate_id": v.candidate_id,
                "kept": v.kept,
                "discard_reason": v.discard_reason,
                "similarity": None if v.similarity is None else round(v.similarity, 4),
                "duplicate_of": v.duplicate_of,
            }
            for v in verdicts
        ],
    }
    return kept, stats
