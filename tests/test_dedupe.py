"""字符级 Jaccard 相似度与 0.8 阈值方向。"""

from __future__ import annotations

import pytest

from quote_verify import char_jaccard
from quote_verify.dedupe import bigram_jaccard


def test_identical_is_one() -> None:
    assert char_jaccard("平台能力", "平台能力") == 1.0


def test_disjoint_is_zero() -> None:
    assert char_jaccard("会员空间", "招商线索") == 0.0
    assert char_jaccard("", "平台") == 0.0
    assert char_jaccard("平台", "") == 0.0


def test_multiset_semantics() -> None:
    # 多重集口径：交集按每字出现次数取小
    assert char_jaccard("我们", "我们我们") == pytest.approx(2 / 4)
    assert char_jaccard("abbc", "abcc") == pytest.approx(3 / 5)


def test_threshold_boundary_below() -> None:
    long = "当图谱跑起来以后招商就不再是个人能力而是平台能力"
    short = "当图谱跑起来以后招商就不再是个人能力"
    score = char_jaccard(long[:24], short)
    assert score < 0.8
    assert char_jaccard(long, long[:22]) >= 0.8


def test_bigram_is_report_only() -> None:
    # bigram 只用于报告：同字异序时字符多重集 Jaccard 仍为 1.0，bigram 会掉到 0.5
    assert char_jaccard("会员空间", "空间会员") == 1.0
    assert bigram_jaccard("会员空间", "空间会员") <= 0.5
    assert bigram_jaccard("会员空间", "空间会员") < char_jaccard("会员空间", "空间会员")
