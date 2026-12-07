"""在 PG16 上准备一个隔离 schema 并跑 Alembic 迁移。

连接串只从环境变量 QV_PG_DSN 读取。为免与其他工单的表名冲突，本单用独立 schema
qv2318：测试库是共用的，用 schema 隔离比删表安全。

注意：只 create schema 是不够的。alembic 的默认 search_path 是 "$user", public，
若不把 search_path 切到 qv2318 并指定 version_table_schema，表和版本表都会落到 public，
而 tests/test_persist_pg.py 会切到 qv2318 的 search_path，随后报 UndefinedTable。
本脚本因此显式传 QV_PG_SCHEMA，并在迁移后校验表确实在目标 schema 里、public 里没有残留。
"""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys

import psycopg

SCHEMA = os.environ.get("QV_PG_SCHEMA", "qv2318")
TABLE = "ip_output_versions"


def _raw_dsn(dsn: str) -> str:
    # Alembic 用 SQLAlchemy URL（postgresql+psycopg://），psycopg 只认裸 postgresql://
    return dsn.replace("postgresql+psycopg://", "postgresql://")


def main() -> int:
    dsn = os.environ.get("QV_PG_DSN")
    if not dsn:
        print("QV_PG_DSN 未设置")
        return 2
    raw_dsn = _raw_dsn(dsn)
    with psycopg.connect(raw_dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(f'create schema if not exists "{SCHEMA}"')
            cur.execute("select current_database(), version(), current_setting('search_path')")
            dbname, version, search_path = cur.fetchone()
    print("database:", dbname)
    print("server:", version.split(" on ")[0])
    print("schema:", SCHEMA)
    print("session search_path (server default):", search_path)
    here = pathlib.Path(__file__).resolve().parent.parent
    env = dict(os.environ)
    env["QV_PG_DSN"] = dsn
    env["QV_PG_SCHEMA"] = SCHEMA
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
                "where table_schema = %s and table_name = %s order by ordinal_position",
                (SCHEMA, TABLE),
            )
            rows = cur.fetchall()
            cur.execute(
                "select table_schema, table_name from information_schema.tables "
                "where table_schema in (%s, 'public') order by 1, 2",
                (SCHEMA,),
            )
            found = cur.fetchall()
    print("columns:", len(rows))
    for name, dtype in rows:
        print(f"  {name:16s} {dtype}")
    print("tables:", [f"{s}.{t}" for s, t in found])
    leaked = [f"{s}.{t}" for s, t in found if s == "public"]
    if leaked:
        print("FAIL: 迁移在 public 留了残留对象:", leaked)
        return 1
    if len(rows) == 0:
        print(f"FAIL: {SCHEMA}.{TABLE} 没有列，说明迁移没落到目标 schema")
        return 1
    version_tables = [f"{s}.{t}" for s, t in found if t == "alembic_version"]
    print("alembic_version tables:", version_tables)
    if version_tables != [f"{SCHEMA}.alembic_version"]:
        print(f"FAIL: 版本表不在 {SCHEMA} 里:", version_tables)
        return 1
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
