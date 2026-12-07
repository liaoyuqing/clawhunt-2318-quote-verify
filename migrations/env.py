"""Alembic 运行环境。连接串只从环境变量 QV_PG_DSN 读取，口令不落仓库。

目标 schema 由 QV_PG_SCHEMA 指定（默认 qv2318）。迁移必须真正落在该 schema 里：
只 create schema 而不改 search_path 时，alembic 会把表和 version 表悄悄建到 public，
测试切到 qv2318 的 search_path 后就会 UndefinedTable。
"""

from __future__ import annotations

import os
import sys

from alembic import context
from sqlalchemy import create_engine

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src"))

from quote_verify.db import Base  # noqa: E402

config = context.config
target_metadata = Base.metadata

SCHEMA = os.environ.get("QV_PG_SCHEMA", "qv2318")


def _dsn() -> str:
    dsn = os.environ.get("QV_PG_DSN")
    if not dsn:
        raise SystemExit("QV_PG_DSN 未设置：形如 postgresql+psycopg://<user>:<password>@<host>:<port>/<db>")
    return dsn


def _configure_kwargs() -> dict:
    """两个参数缺一不可：version_table_schema 决定 alembic_version 落点，
    include_schemas 让版本表在目标 schema 内被识别。"""
    return {
        "target_metadata": target_metadata,
        "include_schemas": True,
        "version_table_schema": SCHEMA,
    }


def run_migrations_offline() -> None:
    context.configure(url=_dsn(), literal_binds=True, **_configure_kwargs())
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_dsn(), future=True)
    with engine.connect() as connection:
        connection.exec_driver_sql(f'create schema if not exists "{SCHEMA}"')
        connection.commit()
        # 未限定表名（op.create_table 里的 "ip_output_versions"）按 search_path 落点，
        # 所以先把它切到目标 schema，否则表和索引都会建到 public。
        connection.exec_driver_sql(f'set search_path to "{SCHEMA}"')
        connection.commit()
        context.configure(connection=connection, **_configure_kwargs())
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
