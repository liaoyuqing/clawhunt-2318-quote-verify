"""写库层：把校验通过的金句写入 ip_output_versions（output_type=quote_card）。

刻意与纯函数分离：verify / verify_candidates 不碰数据库，只有本模块依赖 SQLAlchemy。
数据库只从环境变量取连接串（QV_PG_DSN），口令不落仓库。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Sequence

from sqlalchemy import (
    DateTime,
    Float,
    Integer,
    String,
    Text,
    UniqueConstraint,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PgUUID
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from .dedupe import char_jaccard
from .model import ExistingQuote, VerifiedQuote
from .normalize import normalize
from .verify import DUP_THRESHOLD

OUTPUT_TYPE_QUOTE_CARD = "quote_card"
REASON_DUPLICATE = "duplicate"


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


class Base(DeclarativeBase):
    pass


class IpOutputVersion(Base):
    """个人 IP 内容助手的产出物版本表。

    业务表统一含 id(UUID)、org_id、site_id、created_at、created_by、updated_at、deleted_at。
    本单只写 output_type=quote_card 的行，其余产出类型由其他工单复用同表。
    """

    __tablename__ = "ip_output_versions"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "output_type",
            "candidate_id",
            name="uq_ip_output_versions_project_type_candidate",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(PgUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(PgUUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(PgUUID(as_uuid=True), nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(PgUUID(as_uuid=True), nullable=False, index=True)
    transcript_id: Mapped[str] = mapped_column(String(64), nullable=False)
    output_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    candidate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_text: Mapped[str] = mapped_column(Text, nullable=False)
    start_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    end_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    start_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    end_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    start_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    end_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    time_source: Mapped[str] = mapped_column(String(16), nullable=False)
    rank: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    created_by: Mapped[uuid.UUID | None] = mapped_column(PgUUID(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


@dataclass(frozen=True)
class PersistReport:
    """写库结果。kept=校验层交来的条数，inserted=真正写入的行数，其余按原因跳过。"""

    received: int
    inserted: int
    skipped_duplicate: int
    skipped_conflict: int
    inserted_ids: tuple[str, ...]
    details: tuple[dict[str, Any], ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "received": self.received,
            "inserted": self.inserted,
            "skipped_duplicate": self.skipped_duplicate,
            "skipped_conflict": self.skipped_conflict,
            "discarded": {
                "not_verbatim": 0,  # 校验层已丢弃，不进写库层
                "duplicate": self.skipped_duplicate,
                "conflict": self.skipped_conflict,
            },
            "inserted_ids": list(self.inserted_ids),
            "details": list(self.details),
        }


def load_existing_quotes(
    session: Session, project_id: uuid.UUID, limit: int = 5000
) -> list[ExistingQuote]:
    """读取同项目已入库的金句，用于跨批去重。软删除的行不计入。"""
    stmt = (
        select(IpOutputVersion)
        .where(
            IpOutputVersion.project_id == project_id,
            IpOutputVersion.output_type == OUTPUT_TYPE_QUOTE_CARD,
            IpOutputVersion.deleted_at.is_(None),
        )
        .order_by(IpOutputVersion.created_at.desc())
        .limit(limit)
    )
    rows = session.scalars(stmt).all()
    return [
        ExistingQuote(
            quote_id=str(row.id),
            text=row.text,
            rank=float(row.rank),
            normalized_text=row.normalized_text,
        )
        for row in rows
    ]


def persist_quotes(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    project_id: uuid.UUID,
    transcript_id: str,
    quotes: Sequence[VerifiedQuote],
    created_by: uuid.UUID | None = None,
    existing: Iterable[ExistingQuote] | None = None,
) -> PersistReport:
    """把已通过逐字校验的金句写入 ip_output_versions。

    写库前再做一次同项目去重（数据库里可能已有其他批次写入的金句），
    命中 Jaccard >= 0.8 的记录为 duplicate 并跳过，不覆盖已有行。
    只 flush，不 commit：事务边界交给调用方，便于与上传转写稿等操作同事务。
    """
    prior = list(existing) if existing is not None else load_existing_quotes(session, project_id)
    accepted: list[tuple[str, str]] = [(item.quote_id, item.normalized_text or normalize(item.text)) for item in prior]
    taken: set[str] = set(
        session.scalars(
            select(IpOutputVersion.candidate_id).where(
                IpOutputVersion.project_id == project_id,
                IpOutputVersion.output_type == OUTPUT_TYPE_QUOTE_CARD,
                IpOutputVersion.candidate_id.in_([q.candidate_id for q in quotes]),
            )
        ).all()
    )
    inserted_ids: list[str] = []
    details: list[dict[str, Any]] = []
    skipped_duplicate = 0
    skipped_conflict = 0
    ordered = sorted(enumerate(quotes), key=lambda pair: (-pair[1].rank, pair[0]))
    for _index, quote in ordered:
        hit_id: str | None = None
        hit_score = 0.0
        for other_id, other_text in accepted:
            score = char_jaccard(quote.normalized_text, other_text)
            if score >= DUP_THRESHOLD and score > hit_score:
                hit_id, hit_score = other_id, score
        if hit_id is not None:
            skipped_duplicate += 1
            details.append(
                {
                    "candidate_id": quote.candidate_id,
                    "action": "skip",
                    "reason": REASON_DUPLICATE,
                    "duplicate_of": hit_id,
                    "similarity": round(hit_score, 4),
                }
            )
            continue
        row = IpOutputVersion(
            org_id=org_id,
            site_id=site_id,
            project_id=project_id,
            transcript_id=transcript_id,
            output_type=OUTPUT_TYPE_QUOTE_CARD,
            candidate_id=quote.candidate_id,
            text=quote.text,
            normalized_text=quote.normalized_text,
            start_seq=quote.start_seq,
            end_seq=quote.end_seq,
            start_offset=quote.start_offset,
            end_offset=quote.end_offset,
            start_ms=quote.start_ms,
            end_ms=quote.end_ms,
            time_source=quote.time_source,
            rank=quote.rank,
            payload={
                "time_source": quote.time_source,
                "declared_seq": quote.start_seq,
                "char_jaccard_checked": True,
            },
            created_by=created_by,
        )
        if quote.candidate_id in taken:
            # 同 project + output_type + candidate_id 已存在：唯一键层面也拦得住，
            # 这里先查一次是为了让整批不因一条冲突回滚，并如实计入 skipped_conflict。
            skipped_conflict += 1
            details.append(
                {
                    "candidate_id": quote.candidate_id,
                    "action": "skip",
                    "reason": "conflict",
                }
            )
            continue
        session.add(row)
        try:
            session.flush()
        except IntegrityError:
            # 并发写入撞在同一 candidate 上的兜底：整批回滚后原样抛出，不静默吞掉。
            session.rollback()
            raise
        taken.add(quote.candidate_id)
        inserted_ids.append(str(row.id))
        accepted.append((quote.candidate_id, quote.normalized_text))
        details.append({"candidate_id": quote.candidate_id, "action": "insert", "row_id": str(row.id)})
    return PersistReport(
        received=len(quotes),
        inserted=len(inserted_ids),
        skipped_duplicate=skipped_duplicate,
        skipped_conflict=skipped_conflict,
        inserted_ids=tuple(inserted_ids),
        details=tuple(details),
    )
