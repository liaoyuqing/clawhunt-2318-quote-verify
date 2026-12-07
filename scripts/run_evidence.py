"""产出机器可读证据：逐条 AC 状态日志、批量判定明细、时间轴对照图。

只读夹具与真实运行结果，不手写任何「通过」；所有数字都来自本脚本现场计算。
输出：
  evidence/ac2318-checks.log   固定字段：AC | 状态项 | 期望值 | 实测值 | 证据文件
  evidence/ac2318-verdicts.json 批量判定与统计（供评测脚本）
  evidence/ac2318-timeline.png 真实 PNG（matplotlib，dpi=110）
"""

from __future__ import annotations

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from quote_verify import (  # noqa: E402
    ExistingQuote,
    QuoteCandidate,
    Segment,
    Transcript,
    char_jaccard,
    normalize,
    verify_candidates,
    verify_quote,
)

ROOT = pathlib.Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "transcript_interview.json"
EVIDENCE = ROOT / "evidence"


def load() -> tuple[Transcript, list[QuoteCandidate], dict]:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    segments = []
    for item in data["segments"]:
        stamps = item.get("char_timestamps")
        segments.append(
            Segment(
                seq=item["seq"],
                text=item["text"],
                start_ms=item["start_ms"],
                end_ms=item["end_ms"],
                char_timestamps=None if stamps is None else tuple((int(a), int(b)) for a, b in stamps),
            )
        )
    transcript = Transcript(transcript_id=data["transcript_id"], segments=tuple(segments))
    candidates = [
        QuoteCandidate(
            candidate_id=item["candidate_id"],
            text=item["text"],
            declared_seq=int(item["declared_seq"]),
            rank=float(item["rank"]),
        )
        for item in data["candidates"]
    ]
    return transcript, candidates, data


def main() -> int:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    transcript, candidates, data = load()
    meta = {item["candidate_id"]: item for item in data["candidates"]}
    kept, stats = verify_candidates(transcript, candidates)
    verdicts = {item["candidate_id"]: item for item in stats["verdicts"]}

    lines: list[str] = []
    lines.append("AC | 状态项 | 期望值 | 实测值 | 证据文件")
    lines.append(
        "AC1 | 改写候选丢弃数 | %d | %d | evidence/ac2318-verdicts.json"
        % (
            sum(1 for c in candidates if meta[c.candidate_id]["kind"] == "rewrite"),
            sum(1 for c in candidates if meta[c.candidate_id]["kind"] == "rewrite" and not verdicts[c.candidate_id]["kept"]),
        )
    )
    lines.append(
        "AC1 | 拼接候选丢弃数 | %d | %d | evidence/ac2318-verdicts.json"
        % (
            sum(1 for c in candidates if meta[c.candidate_id]["kind"] == "splice"),
            sum(1 for c in candidates if meta[c.candidate_id]["kind"] == "splice" and not verdicts[c.candidate_id]["kept"]),
        )
    )
    lines.append(
        "AC1 | 逐字候选保留数 | %d | %d | evidence/ac2318-verdicts.json"
        % (
            sum(1 for c in candidates if meta[c.candidate_id]["kind"] == "verbatim" and meta[c.candidate_id]["expect_keep"]),
            sum(1 for c in candidates if meta[c.candidate_id]["kind"] == "verbatim" and verdicts[c.candidate_id]["kept"]),
        )
    )
    lines.append(
        "AC1 | 跨段候选保留数 | %d | %d | evidence/ac2318-verdicts.json"
        % (
            sum(1 for c in candidates if meta[c.candidate_id]["kind"] == "cross_segment"),
            sum(1 for c in candidates if meta[c.candidate_id]["kind"] == "cross_segment" and verdicts[c.candidate_id]["kept"]),
        )
    )
    lines.append(
        "AC1 | 同音候选丢弃数 | %d | %d | evidence/ac2318-verdicts.json"
        % (
            sum(1 for c in candidates if meta[c.candidate_id]["kind"] == "homophone"),
            sum(1 for c in candidates if meta[c.candidate_id]["kind"] == "homophone" and not verdicts[c.candidate_id]["kept"]),
        )
    )

    expect = {item["candidate_id"]: item["expect"] for item in data["candidates"] if "expect" in item}
    start_errors = [abs(q.start_ms - expect[q.candidate_id]["start_ms"]) for q in kept if q.candidate_id in expect]
    end_errors = [abs(q.end_ms - expect[q.candidate_id]["end_ms"]) for q in kept if q.candidate_id in expect]
    lines.append("AC2 | 参与时间戳核对的金句数 | >=10 | %d | evidence/ac2318-timeline.png" % len(start_errors))
    lines.append("AC2 | start_ms 最大误差(ms) | <=1000 | %d | evidence/ac2318-timeline.png" % max(start_errors))
    lines.append("AC2 | end_ms 最大误差(ms) | <=1000 | %d | evidence/ac2318-timeline.png" % max(end_errors))
    lines.append("AC2 | start_ms 中位误差(ms) | <=150 | %d | evidence/ac2318-timeline.png" % sorted(start_errors)[len(start_errors) // 2])
    ratio_quotes = [q for q in kept if q.time_source in {"segment_ratio", "mixed"}]
    lines.append("AC2 | 走比例估算分支的金句数 | >=1 | %d | evidence/ac2318-verdicts.json" % len(ratio_quotes))

    dup_discarded = [v for v in stats["verdicts"] if v["discard_reason"] == "duplicate"]
    lines.append("AC3 | Jaccard>=0.8 被判重复的候选数 | >=2 | %d | evidence/ac2318-verdicts.json" % len(dup_discarded))
    dup_group_ids = {item["candidate_id"] for item in data["candidates"] if item.get("dup_group") == "c25"}
    lines.append(
        "AC3 | 重复组保留条数(应为1) | 1 | %d | evidence/ac2318-verdicts.json"
        % sum(1 for q in kept if q.candidate_id in dup_group_ids)
    )
    lines.append("AC3 | 重复候选最小相似度 | >=0.8 | %.4f | evidence/ac2318-verdicts.json" % min(v["similarity"] for v in dup_discarded))

    # 反向对照：跨项目同句不应被已有金句误杀
    cross_project = verify_quote(transcript, QuoteCandidate("xproj", "当图谱跑起来以后，招商就不再是个人能力", 9, 0.6))
    lines.append(
        "AC3 | 无已有金句时同句保留 | True | %s | evidence/ac2318-verdicts.json" % str(cross_project.kept)
    )

    lines.append("TOTAL | 候选总数 | 30 | %d | evidence/ac2318-verdicts.json" % stats["total"])
    lines.append("TOTAL | 保留数 | 13 | %d | evidence/ac2318-verdicts.json" % stats["kept"])
    lines.append(
        "TOTAL | not_verbatim 丢弃数 | 14 | %d | evidence/ac2318-verdicts.json" % stats["discarded"]["not_verbatim"]
    )
    lines.append(
        "TOTAL | duplicate 丢弃数 | 3 | %d | evidence/ac2318-verdicts.json" % stats["discarded"]["duplicate"]
    )
    (EVIDENCE / "ac2318-checks.log").write_text("\n".join(lines) + "\n", encoding="utf-8")

    payload = {
        "transcript_id": transcript.transcript_id,
        "stats": stats,
        "kept": [
            {
                "candidate_id": q.candidate_id,
                "text": q.text,
                "normalized_text": q.normalized_text,
                "start_seq": q.start_seq,
                "end_seq": q.end_seq,
                "start_offset": q.start_offset,
                "end_offset": q.end_offset,
                "start_ms": q.start_ms,
                "end_ms": q.end_ms,
                "time_source": q.time_source,
                "rank": q.rank,
                "expect": expect.get(q.candidate_id),
                "start_error_ms": abs(q.start_ms - expect[q.candidate_id]["start_ms"]) if q.candidate_id in expect else None,
                "end_error_ms": abs(q.end_ms - expect[q.candidate_id]["end_ms"]) if q.candidate_id in expect else None,
            }
            for q in sorted(kept, key=lambda item: item.candidate_id)
        ],
        "candidates": [
            {
                "candidate_id": item["candidate_id"],
                "kind": item["kind"],
                "declared_seq": item["declared_seq"],
                "rank": item["rank"],
                "expect_keep": item["expect_keep"],
                "verdict": verdicts[item["candidate_id"]],
                "text": item["text"],
            }
            for item in data["candidates"]
        ],
    }
    (EVIDENCE / "ac2318-verdicts.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    plot(transcript, kept, expect, start_errors, end_errors, data)
    print("checks:", len(lines) - 1)
    print("kept:", stats["kept"], "discarded:", stats["discarded_total"], "by_reason:", stats["discarded"])
    print("max_start_error_ms:", max(start_errors), "max_end_error_ms:", max(end_errors))
    return 0


def plot(transcript: Transcript, kept, expect: dict, start_errors: list[int], end_errors: list[int], data: dict) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(13.5, 5.4), dpi=110)
    segments = {s.seq: s for s in transcript.segments}

    ax = axes[0]
    ordered = sorted(kept, key=lambda item: item.start_ms)
    labels = [q.candidate_id.replace("_", " ") for q in ordered]
    ys = list(range(len(ordered)))
    truth_start = [expect[q.candidate_id]["start_ms"] for q in ordered]
    truth_end = [expect[q.candidate_id]["end_ms"] for q in ordered]
    # 图内文字用英文：matplotlib 默认字体没有中文字形，中文会画成方框
    ax.barh(ys, [t - s for s, t in zip(truth_start, truth_end)], left=truth_start,
            height=0.55, color="#c9d7e8", label="annotated truth span")
    ax.scatter([q.start_ms for q in ordered], ys, marker="|", s=260, color="#1f4e79", label="measured start_ms")
    ax.scatter([q.end_ms for q in ordered], ys, marker="|", s=260, color="#c00000", label="measured end_ms")
    ax.set_yticks(ys)
    ax.set_yticklabels(labels, fontsize=7.5)
    ax.set_xlabel("milliseconds")
    ax.set_title("AC2: located span vs annotated truth (13 kept quotes)")
    ax.grid(axis="x", linestyle=":", alpha=0.5)
    ax.legend(loc="lower right", fontsize=8)

    ax2 = axes[1]
    ax2.scatter(start_errors, end_errors, s=42, color="#1f4e79", label="kept quote")
    ax2.axvline(1000, color="#c00000", linestyle="--", linewidth=1, label="1 s limit")
    ax2.axhline(1000, color="#c00000", linestyle="--", linewidth=1)
    ax2.set_xlim(0, max(1000, max(start_errors) * 1.1))
    ax2.set_ylim(0, max(1000, max(end_errors) * 1.1))
    ax2.set_xlabel("start_ms absolute error")
    ax2.set_ylabel("end_ms absolute error")
    ax2.set_title("AC2: absolute timestamp error (max %d ms)" % max(max(start_errors), max(end_errors)))
    ax2.grid(linestyle=":", alpha=0.5)
    ax2.legend(fontsize=8)

    fig.tight_layout()
    fig.savefig(EVIDENCE / "ac2318-timeline.png", format="png")
    plt.close(fig)


if __name__ == "__main__":
    raise SystemExit(main())
