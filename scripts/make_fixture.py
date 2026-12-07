"""生成构造用例夹具：tests/fixtures/transcript_interview.json。

为什么用脚本生成而不是手写：夹具里既要有「逐字时间戳」，又要有「只有段级时间戳」的段，
还要有与标注一致的真值时间轴。真值先造（带 ±60ms 抖动的逐字时间），再据此算出每条
逐字候选的 start_ms / end_ms 标注；被测实现拿不到这份真值，只拿到部分段的逐字时间戳，
所以「误差 ≤ 1 秒」是真实测出来的，不是循环论证。

真值时间轴只在生成期存在；被写进夹具的逐字时间戳只覆盖奇数段，偶数段与末段只有
段级时间，逼着估算分支必须被走到。
"""

from __future__ import annotations

import json
import pathlib
import random

random.seed(2318)

GAP_MS = 700
CHAR_MS = 195
JITTER_MS = 60

SEGMENTS = [
    (1, "我们做会员空间，本质上不是租场地，而是把人和资源放到同一张桌子上。"),
    (2, "过去三年，这个，我们服务了大概一百家会员企业，嗯，主要是本地的制造和贸易公司。"),
    (3, "所以第一件事，就是把会员数据沉淀下来，让每一次对接都能被记录、被复用。"),
    (4, "如果没有数据中台，销售走了，客户关系也就跟着走了，对吧。"),
    (5, "我们把招商拆成 7 个动作，从线索到签约，每一步都有标准作业流程和时限。"),
    (6, "资源对接最难的不是介绍认识，而是判断两边到底能不能互补，这个判断需要经验。"),
    (7, "所以知识库不是文档仓库，它应该回答新人在第三天遇到的真实问题。"),
    (8, "我们今年要做的，是把一百家企业的供需做成一张动态的图谱。"),
    (9, "当图谱跑起来以后，招商就不再是个人能力，而是平台能力。"),
]

# 有逐字时间戳的段；其余段只有段级时间，走字数比例估算
CHAR_TS_SEQS = {1, 3, 5, 7}


def build_truth():
    """真值时间轴：每段每字的 (start, end)。"""
    truth = {}
    cursor = 1200
    for seq, text in SEGMENTS:
        starts, ends = [], []
        for _ in text:
            start = cursor + random.randint(-JITTER_MS, JITTER_MS)
            end = start + CHAR_MS + random.randint(-JITTER_MS // 2, JITTER_MS // 2)
            starts.append(start)
            ends.append(end)
            cursor = end + random.randint(-20, 20)
            cursor = max(cursor, end)
        truth[seq] = (starts, ends)
        cursor += GAP_MS
    return truth


TRUTH = build_truth()
TEXTS = dict(SEGMENTS)
START = {seq: TRUTH[seq][0][0] for seq in TEXTS}
END = {seq: TRUTH[seq][1][-1] for seq in TEXTS}


def seg_slice(seq: int, start: int, length: int) -> str:
    return TEXTS[seq][start : start + length]


KEEP = lambda ch: bool(normalize_char(ch))


def normalize_char(ch: str) -> str:
    from unicodedata import category, normalize as nfkc

    for piece in nfkc("NFKC", ch):
        if piece.isspace() or category(piece)[0] in {"P", "Z", "C"}:
            continue
        return piece.lower()
    return ""


def first_kept(text: str, start: int) -> int:
    """标注的起始偏移应是「第一个未被归一化丢弃的字符」，跳过开头的标点空白。"""
    while start < len(text) and not normalize_char(text[start]):
        start += 1
    return start


def last_kept(text: str, end: int) -> int:
    while end >= 0 and not normalize_char(text[end]):
        end -= 1
    return end


PUNCT = "，。；：、“”！？"


def drop_punct(text: str) -> str:
    return "".join(ch for ch in text if ch not in PUNCT)


def fullwidth(text: str) -> str:
    out = []
    for ch in text:
        code = ord(ch)
        if 0x21 <= code <= 0x7E:
            out.append(chr(code + 0xFEE0))
        elif ch == " ":
            out.append("\u3000")
        else:
            out.append(ch)
    return "".join(out)


def punct_swap(text: str) -> str:
    """把逗号换成分号、句号换成感叹号，标点全换但字不动。"""
    return text.replace("，", "；").replace("。", "！").replace("、", "，")


CANDIDATES = []


def add(cid, text, seq, rank, kind, expect_keep, dup_group=None):
    CANDIDATES.append(
        {
            "candidate_id": cid,
            "text": text,
            "declared_seq": seq,
            "rank": rank,
            "kind": kind,
            "expect_keep": expect_keep,
            "dup_group": dup_group,
        }
    )


def add_verbatim(cid, pieces, seq, rank, kind="verbatim", text=None, lead=0, tail=0, dup_group=None, expect_keep=True):
    """pieces: [(seq, start, length)]，按顺序拼成候选文本。

    lead / tail 是在首片之前、末片之后额外附加的字符数（只用于「重复」用例扩长文本），
    它们同时计入标注的 start_offset / end_offset。
    """
    first_seq, first_start, first_len = pieces[0]
    last_seq, last_start, last_len = pieces[-1]
    built_start = first_start - lead
    built_len = first_len + lead
    built = text if text is not None else "".join(seg_slice(*p) for p in pieces)
    start_seq, start_idx = first_seq, first_kept(TEXTS[first_seq], built_start)
    end_seq, end_idx = last_seq, last_kept(TEXTS[last_seq], last_start + last_len - 1 + tail)
    CANDIDATES.append(
        {
            "candidate_id": cid,
            "text": built,
            "declared_seq": seq,
            "rank": rank,
            "kind": kind,
            "expect_keep": expect_keep,
            "dup_group": dup_group,
            "expect": {
                "start_seq": start_seq,
                "end_seq": end_seq,
                "start_offset": start_idx,
                "end_offset": end_idx,
                "start_ms": TRUTH[start_seq][0][start_idx],
                "end_ms": TRUTH[end_seq][1][end_idx],
            },
        }
    )


# --- 逐字命中（单段内）---
add_verbatim("c01_exact_s1", [(1, 0, 18)], seq=1, rank=0.91)
add_verbatim("c02_exact_s6", [(6, 0, 21)], seq=6, rank=0.77)
add_verbatim("c03_exact_s9", [(9, 0, 15)], seq=9, rank=0.95)

# --- 标点差异：原样带标点、去掉全部标点、标点全换 ---
add_verbatim("c04_punct_keep_orig", [(3, 0, 25)], seq=3, rank=0.83)
# 同一句的标点变体：归一化后完全一致，属于重复，只保留排名最高的 c04
add_verbatim(
    "c05_punct_removed",
    [(3, 0, 25)],
    seq=3,
    rank=0.66,
    kind="punctuation_removed",
    text=drop_punct(seg_slice(3, 0, 25)),
    dup_group="punct_variant",
    expect_keep=False,
)
add_verbatim(
    "c06_punct_swapped",
    [(4, 0, 22)],
    seq=4,
    rank=0.58,
    kind="punctuation_swapped",
    text=punct_swap(seg_slice(4, 0, 22)),
)

# --- 全角半角：候选把半角数字写成全角 ---
add_verbatim(
    "c07_fullwidth_digit",
    [(5, 0, 20)],
    seq=5,
    rank=0.74,
    kind="fullwidth_halfwidth",
    text=fullwidth(seg_slice(5, 0, 20)),
)
# 原文本身含全角标点与半角数字混排，候选统一成全角
add_verbatim(
    "c08_fullwidth_mixed",
    [(5, 6, 14)],
    seq=6,
    rank=0.61,
    kind="fullwidth_halfwidth",
    text=fullwidth(seg_slice(5, 6, 14)),
)

# --- 口语填充词：候选删掉原文里的「这个，」「嗯，」 ---
add_verbatim(
    "c09_filler_removed",
    [(2, 0, 27)],
    seq=2,
    rank=0.69,
    kind="filler_removed",
    text=seg_slice(2, 0, 27).replace("这个，", "").replace("嗯，", ""),
)

# --- 跨段：相邻两段拼成一句（合法，需保留并给 start_seq/end_seq）---
# 起点取「句号前 3 个字」，保证跨段拼接处在归一化后仍然连续
add_verbatim("c10_span_3_4", [(3, 30, 4), (4, 0, 16)], seq=3, rank=0.88, kind="cross_segment")
add_verbatim("c11_span_6_7", [(6, 33, 3), (7, 0, 15)], seq=6, rank=0.72, kind="cross_segment")
add_verbatim("c12_span_1_2", [(1, 28, 4), (2, 0, 14)], seq=1, rank=0.64, kind="cross_segment")

# --- 改写：改动实词、换语序、增删实词，全部应丢弃 ---
add("c13_rewrite_paraphrase", "我们把招商分成七个环节，每一步都设了标准流程和时限。", 5, 0.80, "rewrite", False)
add("c14_rewrite_reorder", "从线索到签约，我们把招商拆成 7 个动作，每一步有时限和标准作业流程。", 5, 0.78, "rewrite", False)
add("c15_rewrite_addword", "所以知识库不是文档仓库，它应该认真回答新人在第三天遇到的真实问题。", 7, 0.75, "rewrite", False)
add("c16_rewrite_synonym", "资源对接最难的不是介绍认识，而是判断两边到底能不能互补，这种判断依靠经验。", 6, 0.70, "rewrite", False)
add("c17_rewrite_condense", "第一件事是把会员数据沉淀下来，让每一次对接都能记录和复用。", 3, 0.68, "rewrite", False)
add("c18_rewrite_negation", "如果没有数据中台，销售走了，客户关系也不会跟着走。", 4, 0.60, "rewrite", False)

# --- 拼接：把窗口内不相邻的两处拼在一起，字符顺序在原文中并不连续 ---
add(
    "c19_splice_2_4",
    seg_slice(2, 20, 12) + seg_slice(4, 0, 12),
    3,
    0.85,
    "splice",
    False,
)
add(
    "c20_splice_3_6",
    seg_slice(3, 0, 14) + seg_slice(6, 10, 12),
    4,
    0.82,
    "splice",
    False,
)
add(
    "c21_splice_1_9",
    seg_slice(1, 8, 10) + seg_slice(9, 0, 10),
    5,
    0.81,
    "splice",
    False,
)

# --- 同音字：读音相同、字形不同，必须丢弃 ---
# 把片段的最后一个字替换成同音字，长度不变、只有一字之差（Jaccard 约 0.95，但逐字即不通过）
add("c22_homophone", seg_slice(8, 0, 26) + "普", 8, 0.73, "homophone", False)
add("c23_homophone_2", seg_slice(9, 0, 20) + "平抬", 9, 0.71, "homophone", False)

# --- 超出窗口：字面确实逐字，但声明 seq 与出处相距超过 2 段 ---
add("c24_out_of_window", seg_slice(7, 0, 20), 2, 0.90, "out_of_window", False)


# --- 重复：同句的长版与短版，Jaccard >= 0.8，只保留排名靠前一条 ---
add_verbatim("c25_dup_long", [(9, 0, 24)], seq=9, rank=0.93, dup_group="c25")
add_verbatim("c26_dup_short", [(9, 0, 22)], seq=9, rank=0.52, dup_group="c25", expect_keep=False)
add_verbatim("c27_dup_similar", [(9, 2, 22)], seq=9, rank=0.41, dup_group="c25", expect_keep=False)

# --- 边界：只有标点、空文本 ---
add("c28_punct_only", "，。！？……", 3, 0.99, "punct_only", False)
add("c29_empty", "   ", 3, 0.98, "empty", False)
# --- 同一句在窗口里出现两次，取离声明 seq 最近的一次 ---
add_verbatim("c30_short_s2", [(2, 0, 12)], seq=2, rank=0.55)


def main() -> None:
    segments = []
    for seq, text in SEGMENTS:
        entry = {
            "seq": seq,
            "text": text,
            "start_ms": START[seq],
            "end_ms": END[seq],
        }
        if seq in CHAR_TS_SEQS:
            starts, ends = TRUTH[seq]
            entry["char_timestamps"] = [[starts[i], ends[i]] for i in range(len(text))]
        segments.append(entry)
    payload = {
        "transcript_id": "tr_fiction_001",
        "note": "虚构样例：会员空间平台招商访谈，人物与企业均为虚构，不含任何真实信息。",
        "char_ts_seqs": sorted(CHAR_TS_SEQS),
        "segments": segments,
        "candidates": CANDIDATES,
    }
    out = pathlib.Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "transcript_interview.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    kept = sum(1 for c in CANDIDATES if c["expect_keep"])
    print(f"wrote {out}")
    print(f"segments={len(segments)} candidates={len(CANDIDATES)} expect_keep={kept} expect_drop={len(CANDIDATES) - kept}")


if __name__ == "__main__":
    main()
