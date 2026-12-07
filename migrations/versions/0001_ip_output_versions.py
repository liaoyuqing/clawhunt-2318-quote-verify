"""建 ip_output_versions 表（output_type=quote_card 的金句落库表）。

Revision ID: 0001_ip_output_versions
Revises:
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_ip_output_versions"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ip_output_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("transcript_id", sa.String(64), nullable=False),
        sa.Column("output_type", sa.String(32), nullable=False),
        sa.Column("candidate_id", sa.String(64), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("normalized_text", sa.Text(), nullable=False),
        sa.Column("start_seq", sa.Integer(), nullable=False),
        sa.Column("end_seq", sa.Integer(), nullable=False),
        sa.Column("start_offset", sa.Integer(), nullable=False),
        sa.Column("end_offset", sa.Integer(), nullable=False),
        sa.Column("start_ms", sa.Integer(), nullable=False),
        sa.Column("end_ms", sa.Integer(), nullable=False),
        sa.Column("time_source", sa.String(16), nullable=False),
        sa.Column("rank", sa.Float(), nullable=False, server_default="0"),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "project_id",
            "output_type",
            "candidate_id",
            name="uq_ip_output_versions_project_type_candidate",
        ),
    )
    op.create_index("ix_ip_output_versions_project_id", "ip_output_versions", ["project_id"])
    op.create_index("ix_ip_output_versions_output_type", "ip_output_versions", ["output_type"])
    op.create_index(
        "ix_ip_output_versions_project_live",
        "ip_output_versions",
        ["project_id", "output_type", "deleted_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_ip_output_versions_project_live", table_name="ip_output_versions")
    op.drop_index("ix_ip_output_versions_output_type", table_name="ip_output_versions")
    op.drop_index("ix_ip_output_versions_project_id", table_name="ip_output_versions")
    op.drop_table("ip_output_versions")
