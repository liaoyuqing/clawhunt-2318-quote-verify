"""归一化：标点、空白、全角半角、口语填充词，以及位置映射。"""

from __future__ import annotations

import pytest

from quote_verify import FILLER_WORDS, normalize, normalize_with_map


def test_strips_punctuation_and_whitespace() -> None:
    assert normalize("我们，做会员空间。 本质上\t不是租场地！") == "我们做会员空间本质上不是租场地"


def test_fullwidth_to_halfwidth() -> None:
    assert normalize("ＡＢＣ１２３") == "abc123"
    assert normalize("ａｂｃ") == "abc"


def test_fullwidth_and_halfwidth_are_equal() -> None:
    assert normalize("把招商拆成７个动作") == normalize("把招商拆成7个动作")


def test_removes_filler_words() -> None:
    raw = "这个，我们服务了大概一百家会员企业，嗯，主要是本地的制造和贸易公司"
    assert normalize(raw) == "我们服务了大概一百家会员企业主要是本地的制造和贸易公司"
    for word in ("这个", "嗯", "对吧", "就是", "然后"):
        assert word in FILLER_WORDS
        assert word not in normalize(f"就是测试{word}文本")


def test_filler_longest_match_wins() -> None:
    # 「怎么说呢」优先于「呢」；若按单字贪心会残留「怎么说」
    assert normalize("怎么说呢，我们做会员空间") == "我们做会员空间"


def test_english_filler_requires_word_boundary() -> None:
    # like 作为独立词删除，但 likely / umbrella 里的字母组合不能被拆开
    assert normalize("like we build) likely") == "webuildlikely"
    assert normalize("um, umbrella") == "umbrella"
    assert normalize("I mean the platform") == "theplatform"


def test_empty_and_punctuation_only() -> None:
    assert normalize("，。！？……") == ""
    assert normalize("   ") == ""
    assert normalize("") == ""


def test_position_map_points_back_to_original() -> None:
    raw = "我们，做会员空间！"
    mapped = normalize_with_map(raw)
    assert mapped.text == "我们做会员空间"
    assert len(mapped.origin_index) == len(mapped.text)
    assert mapped.origin_of(0) == 0
    # 「做」在原文下标 3（0 我 1 们 2 ，3 做）
    assert mapped.text.index("做") == 2
    assert mapped.origin_of(2) == 3
    assert raw[mapped.origin_of(2)] == "做"


def test_position_map_with_fullwidth_char() -> None:
    raw = "第７个动作"
    mapped = normalize_with_map(raw)
    assert mapped.text == "第7个动作"
    assert raw[mapped.origin_of(1)] == "７"


def test_normalize_with_map_empty() -> None:
    mapped = normalize_with_map("，。")
    assert mapped.text == ""
    assert mapped.origin_index == ()
