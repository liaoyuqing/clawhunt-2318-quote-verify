"""验收用例：AC1（改写/拼接全部丢弃）、AC2（时间戳误差 ≤ 1 秒）、AC3（重复只留一条）。

夹具里 30 条候选按 kind 分为逐字、跨段、标点差异、全角半角、口语填充词、改写、
拼接、同音、越窗、重复、边界。期望值在生成夹具时随真值时间轴一起算好；被测实现
拿不到真值时间轴，只能拿到奇数段的逐字时间戳和其余段的段级时间戳，因此 AC2 的
时间戳误差是真实测出来的。
"""

from __future__ import annotations

import pytest

from quote_verify import (
    ExistingQuote,
    QuoteCandidate,
    Segment,
    Transcript,
    VerifiedQuote,
    char_jaccard,
    verify_candidates,
    verify_quote,
)
from quote_verify.verify import WINDOW_RADIUS

VERBATIM_KINDS = {
    "verbatim",
    "cross_segment",
    "punctuation_removed",
    "punctuation_swapped",
    "fullwidth_halfwidth",
    "filler_removed",
}
DROP_KINDS = {"rewrite", "splice", "homophone", "out_of_window", "punct_only", "empty"}


def by_id(verdicts: list) -> dict:
    """stats["verdicts"] 是 JSON 安全的结构（供评测脚本直接读），这里转成按 id 索引的字典。"""
    return {item["candidate_id"]: item for item in verdicts}


def run_all(transcript: Transcript, candidates: list[QuoteCandidate]):
    kept, stats = verify_candidates(transcript, candidates)
    return kept, stats, by_id(stats["verdicts"])

def test_fixture_has_more_than_twenty_candidates(fixture_data: dict) -> None:
    assert len(fixture_data["candidates"]) == 30
    kinds = {item["kind"] for item in fixture_data["candidates"]}
    # 需求点名的四类必须都在
    assert {"verbatim", "rewrite", "splice", "cross_segment"} <= kinds


def test_ac1_rewrites_and_splices_all_discarded(transcript: Transcript, candidates, fixture_data: dict) -> None:
    kept, stats, verdicts = run_all(transcript, candidates)
    dropped_kinds = {item["kind"] for item in fixture_data["candidates"] if not item["expect_keep"]}
    assert {"rewrite", "splice"} <= dropped_kinds
    for item in fixture_data["candidates"]:
        if item["kind"] in {"rewrite", "splice"}:
            verdict = verdicts[item["candidate_id"]]
            assert verdict["kept"] is False, item["candidate_id"]
            assert verdict["discard_reason"] == "not_verbatim", item["candidate_id"]
    # 改写 6 条 + 拼接 3 条，全部计入 not_verbatim
    assert stats["discarded"]["not_verbatim"] >= 9


def test_ac1_verbatim_and_cross_segment_kept(transcript: Transcript, candidates, fixture_data: dict) -> None:
    kept, stats, verdicts = run_all(transcript, candidates)
    checked = 0
    for item in fixture_data["candidates"]:
        if item["kind"] in VERBATIM_KINDS and item["expect_keep"]:
            verdict = verdicts[item["candidate_id"]]
            assert verdict["kept"] is True, (item["candidate_id"], verdict["discard_reason"])
            checked += 1
    assert checked >= 10


def test_ac1_cross_segment_reports_seq_span(transcript: Transcript, candidates) -> None:
    kept, stats, _v = run_all(transcript, candidates)
    span = [q for q in kept if q.candidate_id == "c10_span_3_4"][0]
    assert (span.start_seq, span.end_seq) == (3, 4)
    third = [s for s in transcript.segments if s.seq == 3][0]
    assert 0 <= span.start_offset < len(third.text)
    assert span.end_offset >= 0


def test_ac1_homophone_is_not_verbatim(transcript: Transcript, candidates) -> None:
    verdicts = run_all(transcript, candidates)[2]
    for cid in ("c22_homophone", "c23_homophone_2"):
        assert verdicts[cid]["kept"] is False
        assert verdicts[cid]["discard_reason"] == "not_verbatim"


def test_window_radius_covers_two_segments_only(transcript: Transcript, candidates) -> None:
    verdicts = run_all(transcript, candidates)[2]
    # c24 的字面完全逐字，但出处 seq=7 与声明 seq=2 相距 5 段，超出 ±2
    assert WINDOW_RADIUS == 2
    assert verdicts["c24_out_of_window"]["kept"] is False
    assert verdicts["c24_out_of_window"]["discard_reason"] == "not_verbatim"


def test_ac2_timestamps_within_one_second(transcript: Transcript, candidates, fixture_data: dict) -> None:
    kept, stats, _verdicts = run_all(transcript, candidates)
    expect = {item["candidate_id"]: item["expect"] for item in fixture_data["candidates"] if "expect" in item}
    checked = 0
    errors: list[int] = []
    for quote in kept:
        target = expect[quote.candidate_id]
        start_error = abs(quote.start_ms - target["start_ms"])
        end_error = abs(quote.end_ms - target["end_ms"])
        errors.extend([start_error, end_error])
        assert start_error <= 1000, (quote.candidate_id, "start", start_error)
        assert end_error <= 1000, (quote.candidate_id, "end", end_error)
        checked += 1
    assert checked >= 10
    assert max(errors) <= 1000
    # 中位误差在百毫秒级：估算分支不是靠运气过关
    assert sorted(errors)[len(errors) // 2] <= 150


def test_ac2_time_source_reports_ratio_branch(transcript: Transcript, candidates) -> None:
    kept, _stats, _v = run_all(transcript, candidates)
    sources = {quote.time_source for quote in kept}
    assert "char" in sources or "mixed" in sources
    ratio_quotes = [q for q in kept if q.time_source in {"segment_ratio", "mixed"}]
    assert ratio_quotes, "必须有用例真的走到比例估算分支"
    assert "segment_ratio" in sources


def test_ac2_offsets_point_at_original_characters(transcript: Transcript, candidates) -> None:
    kept, _stats, _v = run_all(transcript, candidates)
    from quote_verify import normalize

    segments = {segment.seq: segment for segment in transcript.segments}
    for quote in kept:
        normalized = normalize(quote.text)
        # 偏移必须落在原文里，且那一个字归一化后与金句首/末字一致
        assert normalize(segments[quote.start_seq].text[quote.start_offset]) == normalized[0], quote.candidate_id
        assert normalize(segments[quote.end_seq].text[quote.end_offset]) == normalized[-1], quote.candidate_id


def test_ac3_duplicate_keeps_only_highest_rank(transcript: Transcript, candidates, fixture_data: dict) -> None:
    kept, stats, verdicts = run_all(transcript, candidates)
    kept_ids = {quote.candidate_id for quote in kept}
    assert "c25_dup_long" in kept_ids
    assert "c26_dup_short" not in kept_ids
    assert "c27_dup_similar" not in kept_ids
    for cid in ("c26_dup_short", "c27_dup_similar"):
        assert verdicts[cid]["discard_reason"] == "duplicate"
        assert verdicts[cid]["similarity"] >= 0.8
        assert verdicts[cid]["duplicate_of"] == "c25_dup_long"


def test_ac3_duplicate_against_existing_rows(transcript: Transcript) -> None:
    candidate = QuoteCandidate(
        candidate_id="c_batch2", text="当图谱跑起来以后，招商就不再是个人能力，而是", declared_seq=9, rank=0.4
    )
    existing = [
        ExistingQuote(
            quote_id="row_old",
            text="当图谱跑起来以后，招商就不再是个人能力而是平台能力",
            rank=0.9,
        )
    ]
    verdict = verify_quote(transcript, candidate, existing=existing)
    assert verdict.kept is False
    assert verdict.discard_reason == "duplicate"
    assert verdict.duplicate_of == "row_old"
    assert verdict.similarity >= 0.8


def test_ac3_below_threshold_is_not_duplicate(transcript: Transcript) -> None:
    candidate = QuoteCandidate(candidate_id="c_low", text="如果没有数据中台，销售走了", declared_seq=4, rank=0.4)
    existing = [ExistingQuote(quote_id="row_x", text="我们做会员空间，本质上不是租场地", rank=0.9)]
    verdict = verify_quote(transcript, candidate, existing=existing)
    assert verdict.kept is True


def test_stats_shape_for_evaluation_script(transcript: Transcript, candidates, fixture_data: dict) -> None:
    kept, stats, _v = run_all(transcript, candidates)
    assert set(stats) >= {"total", "kept", "discarded_total", "discarded", "verdicts"}
    assert stats["total"] == 30
    assert stats["kept"] == len(kept)
    assert stats["discarded_total"] == stats["total"] - stats["kept"]
    expected_keep = sum(1 for item in fixture_data["candidates"] if item["expect_keep"])
    assert stats["kept"] == expected_keep
    assert sum(stats["discarded"].values()) == stats["discarded_total"]
    assert stats["discarded"]["not_verbatim"] >= 1
    assert stats["discarded"]["duplicate"] >= 1


def test_rank_order_decides_which_duplicate_survives(transcript: Transcript) -> None:
    low = QuoteCandidate(candidate_id="low", text="当图谱跑起来以后，招商就不再是个人能力", declared_seq=9, rank=0.1)
    high = QuoteCandidate(candidate_id="high", text="当图谱跑起来以后，招商就不再是个人能力", declared_seq=9, rank=0.9)
    kept, stats = verify_candidates(transcript, [low, high])
    assert [quote.candidate_id for quote in kept] == ["high"]
    assert stats["discarded"]["duplicate"] == 1


def test_empty_candidate_list_returns_zero_stats(transcript: Transcript) -> None:
    kept, stats = verify_candidates(transcript, [])
    assert kept == []
    assert stats["total"] == 0
    assert stats["kept"] == 0
    assert stats["discarded_total"] == 0


def test_repeated_match_takes_nearest_declared_seq() -> None:
    segment_a = Segment(seq=1, text="平台能力是把个人经验变成组织能力", start_ms=0, end_ms=4000)
    segment_c = Segment(seq=3, text="平台能力", start_ms=9000, end_ms=10000)
    transcript = Transcript(transcript_id="t_small", segments=(segment_a, segment_c))
    candidate = QuoteCandidate(candidate_id="near3", text="平台能力", declared_seq=3, rank=0.5)
    verdict = verify_quote(transcript, candidate)
    assert verdict.kept is True
    assert verdict.quote.start_seq == 3
    assert verdict.quote.start_ms == 9000


def test_segments_must_be_contiguous_to_match_across_boundary() -> None:
    first = Segment(seq=1, text="会员空间不是租场地", start_ms=0, end_ms=2000)
    gap = Segment(seq=3, text="而是把人和资源放到一张桌子上", start_ms=5000, end_ms=9000)
    transcript = Transcript(transcript_id="t_gap", segments=(first, gap))
    spliced = QuoteCandidate(
        candidate_id="spliced", text="会员空间不是租场地而是把人和资源", declared_seq=2, rank=0.5
    )
    assert verify_quote(transcript, spliced).kept is False
    single = QuoteCandidate(candidate_id="single", text="而是把人和资源放到一张桌子上", declared_seq=3, rank=0.5)
    assert verify_quote(transcript, single).kept is True


def test_duplicate_check_uses_normalized_text(transcript: Transcript) -> None:
    a = QuoteCandidate(candidate_id="a", text="当图谱跑起来以后，招商就不再是个人能力", declared_seq=9, rank=0.9)
    b = QuoteCandidate(candidate_id="b", text="当图谱跑起来以后，招商就不再是个人能力！", declared_seq=9, rank=0.3)
    kept, stats = verify_candidates(transcript, [a, b])
    assert len(kept) == 1
    assert stats["discarded"]["duplicate"] == 1
