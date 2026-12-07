"""Alembic 运行环境。连接串只从环境变量 QV_PG_DSN 读取，口令不落仓库。"""

from __future__ import annotations

import os
import sys

from alembic import context
from sqlalchemy import create_engine

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "src"))

from quote_verify.db import Base  # noqa: E402

config = context.config
target_metadata = Base.metadata


def _dsn() -> str:
    dsn = os.environ.get("QV_PG_DSN")
    if not dsn:
        raise SystemExit("QV_PG_DSN 未设置：形如 postgresql+psycopg://<user>:<password>@<host>:<port>/<db>")
    return dsn


def run_migrations_offline() -> None:
    context.configure(url=_dsn(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_dsn(), future=True)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
