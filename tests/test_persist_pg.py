"""写库层：在真实 PostgreSQL 16 上验证 persist_quotes。

需要环境变量 QV_PG_DSN（postgresql+psycopg://...），未设置时整组 skip，不伪装成通过。
每个用例在自己的事务里跑完再回滚，共用 dazi_test16 库时不留脏数据。
"""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from quote_verify import ExistingQuote, QuoteCandidate, Segment, Transcript, verify_candidates, verify_quote
from quote_verify.db import IpOutputVersion, load_existing_quotes, persist_quotes

pytestmark = pytest.mark.pg

DSN = os.environ.get("QV_PG_DSN")
if not DSN:
    pytestmark = [pytest.mark.pg, pytest.mark.skip(reason="QV_PG_DSN 未设置，跳过真实 PG16 用例")]

SCHEMA = "qv2318"


@pytest.fixture()
def session():
    engine = create_engine(DSN, future=True)
    with engine.connect() as connection:
        connection.exec_driver_sql(f"set search_path to {SCHEMA}")
        connection.commit()
        trans = connection.begin()
        sess = Session(bind=connection, join_transaction_mode="create_savepoint")
        try:
            yield sess
        finally:
            sess.close()
            trans.rollback()
    engine.dispose()


def _ids() -> dict:
    return {
        "org_id": uuid.uuid4(),
        "site_id": uuid.uuid4(),
        "project_id": uuid.uuid4(),
        "created_by": uuid.uuid4(),
    }


def _transcript() -> Transcript:
    segments = (
        Segment(seq=1, text="我们做会员空间，本质上不是租场地，而是把人和资源放到同一张桌子上。", start_ms=0, end_ms=6000),
        Segment(seq=2, text="过去三年，我们服务了大概一百家会员企业，主要是本地的制造和贸易公司。", start_ms=7000, end_ms=14000),
        Segment(seq=3, text="当图谱跑起来以后，招商就不再是个人能力，而是平台能力。", start_ms=15000, end_ms=20000),
    )
    return Transcript(transcript_id="tr_pg_001", segments=segments)


def test_inserts_only_verified_quotes_into_ip_output_versions(session: Session) -> None:
    ids = _ids()
    transcript = _transcript()
    candidates = [
        QuoteCandidate(candidate_id="ok1", text="我们做会员空间", declared_seq=1, rank=0.9),
        QuoteCandidate(candidate_id="ok2", text="而是平台能力", declared_seq=3, rank=0.7),
        QuoteCandidate(candidate_id="bad1", text="我们把招商拆成七个动作", declared_seq=2, rank=0.95),
    ]
    kept, stats = verify_candidates(transcript, candidates)
    assert stats["kept"] == 2
    assert stats["discarded"]["not_verbatim"] == 1

    report = persist_quotes(
        session,
        org_id=ids["org_id"],
        site_id=ids["site_id"],
        project_id=ids["project_id"],
        transcript_id=transcript.transcript_id,
        quotes=kept,
        created_by=ids["created_by"],
    )
    session.flush()
    assert report.received == 2
    assert report.inserted == 2
    assert report.skipped_duplicate == 0

    rows = session.scalars(select(IpOutputVersion)).all()
    assert len(rows) == 2
    assert {row.candidate_id for row in rows} == {"ok1", "ok2"}
    assert {row.output_type for row in rows} == {"quote_card"}
    for row in rows:
        assert row.org_id == ids["org_id"]
        assert row.site_id == ids["site_id"]
        assert row.project_id == ids["project_id"]
        assert row.created_at is not None
        assert row.deleted_at is None
        assert row.start_ms < row.end_ms
        assert row.payload["time_source"] == row.time_source


def test_second_batch_duplicate_skipped_against_database(session: Session) -> None:
    ids = _ids()
    transcript = _transcript()
    first = [QuoteCandidate(candidate_id="a", text="我们做会员空间，本质上不是租场地，而", declared_seq=1, rank=0.9)]
    kept_first, _ = verify_candidates(transcript, first)
    persist_quotes(
        session,
        org_id=ids["org_id"],
        site_id=ids["site_id"],
        project_id=ids["project_id"],
        transcript_id=transcript.transcript_id,
        quotes=kept_first,
    )
    session.flush()

    # 第二批：同一句剪短（字符 Jaccard 约 0.88），写库层应识别为重复并不覆盖第一行
    second = [QuoteCandidate(candidate_id="b", text="我们做会员空间，本质上不是租场地", declared_seq=1, rank=0.5)]
    kept_second, stats = verify_candidates(transcript, second, existing=[])
    assert stats["kept"] == 1
    report = persist_quotes(
        session,
        org_id=ids["org_id"],
        site_id=ids["site_id"],
        project_id=ids["project_id"],
        transcript_id=transcript.transcript_id,
        quotes=kept_second,
    )
    session.flush()
    assert report.inserted == 0
    assert report.skipped_duplicate == 1
    rows = session.scalars(select(IpOutputVersion)).all()
    assert len(rows) == 1
    assert rows[0].candidate_id == "a"


def test_load_existing_quotes_excludes_soft_deleted(session: Session) -> None:
    ids = _ids()
    transcript = _transcript()
    kept, _ = verify_candidates(transcript, [QuoteCandidate(candidate_id="x", text="而是平台能力", declared_seq=3, rank=0.9)])
    persist_quotes(
        session,
        org_id=ids["org_id"],
        site_id=ids["site_id"],
        project_id=ids["project_id"],
        transcript_id=transcript.transcript_id,
        quotes=kept,
    )
    session.flush()
    loaded = load_existing_quotes(session, ids["project_id"])
    assert len(loaded) == 1
    assert loaded[0].normalized_text == "而是平台能力"

    row = session.scalars(select(IpOutputVersion)).one()
    row.deleted_at = row.created_at
    session.flush()
    assert load_existing_quotes(session, ids["project_id"]) == []


def test_unique_constraint_blocks_same_candidate_twice(session: Session) -> None:
    ids = _ids()
    transcript = _transcript()
    kept, _ = verify_candidates(transcript, [QuoteCandidate(candidate_id="dup_pk", text="我们做会员空间", declared_seq=1, rank=0.9)])
    base = dict(
        org_id=ids["org_id"],
        site_id=ids["site_id"],
        project_id=ids["project_id"],
        transcript_id=transcript.transcript_id,
    )
    persist_quotes(session, quotes=kept, **base)
    session.flush()
    # 第二次用同一 candidate_id 写一句不同的话：避开相似度去重，只撞唯一键，
    # 应按 conflict 跳过且不炸整批
    other, _ = verify_candidates(transcript, [QuoteCandidate(candidate_id="dup_pk", text="而是平台能力", declared_seq=3, rank=0.5)])
    report = persist_quotes(session, quotes=other, **base)
    session.flush()
    assert report.inserted == 0
    assert report.skipped_conflict == 1
    assert session.scalar(select(func.count()).select_from(IpOutputVersion)) == 1
