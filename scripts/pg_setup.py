"""在 PG16 上准备一个隔离 schema 并跑 Alembic 迁移。

连接串只从环境变量 QV_PG_DSN 读取。为免与其他工单的表名冲突，本单用独立 schema
qv2318：测试库是共用的，用 schema 隔离比删表安全。
"""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys

import psycopg

SCHEMA = "qv2318"


def main() -> int:
    dsn = os.environ.get("QV_PG_DSN")
    if not dsn:
        print("QV_PG_DSN 未设置")
        return 2
    # Alembic 用 SQLAlchemy URL（postgresql+psycopg://），psycopg 只认裸 postgresql://
    raw_dsn = dsn.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(raw_dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(f"create schema if not exists {SCHEMA}")
            cur.execute("select current_database(), version()")
            dbname, version = cur.fetchone()
    print("database:", dbname)
    print("server:", version.split(" on ")[0])
    print("schema:", SCHEMA)
    here = pathlib.Path(__file__).resolve().parent.parent
    env = dict(os.environ)
    env["QV_PG_DSN"] = dsn
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(here / "alembic.ini"), "upgrade", "head"],
        cwd=here,
        env=env,
        capture_output=True,
        text=True,
    )
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    if result.returncode != 0:
        print("alembic FAILED rc=", result.returncode)
        return 1
    with psycopg.connect(raw_dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "select column_name, data_type from information_schema.columns "
                "where table_schema = %s and table_name = 'ip_output_versions' order by ordinal_position",
                (SCHEMA,),
            )
            rows = cur.fetchall()
    print("columns:", len(rows))
    for name, dtype in rows:
        print(f"  {name:16s} {dtype}")
    cli = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(here / "alembic.ini"), "current"],
        cwd=here,
        env=env,
        capture_output=True,
        text=True,
    )
    print("alembic current:", cli.stdout.strip() or cli.stderr.strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
