"""Docker 없이 '맨 Postgres' 에서 마이그레이션을 시험하는 스크립트.

1) 새 데이터베이스를 만들고  2) 가짜 Supabase(supabase_stub.sql)를 깔고
3) supabase/migrations/*.sql 을 순서대로 적용한 뒤  4) rls_smoke.sql 을 실행한다.

사용법 (superuser 로 접속 가능한 Postgres 15+ 필요):
    uv run --no-project --with "psycopg[binary]" python supabase/tests/run_local_pg.py \
        --dsn "host=127.0.0.1 port=5432 user=postgres dbname=postgres"
"""

import argparse
import sys
from pathlib import Path

import psycopg

HERE = Path(__file__).resolve().parent
MIGRATIONS = HERE.parent / "migrations"
TEST_DB = "afterderma_migration_test"


def run_file(conn: psycopg.Connection, path: Path) -> None:
    print(f"-> {path.relative_to(HERE.parent.parent)}")
    conn.execute(path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    args = parser.parse_args()

    with psycopg.connect(args.dsn, autocommit=True) as admin:
        admin.execute(f"drop database if exists {TEST_DB}")
        admin.execute(f"create database {TEST_DB}")

    try:
        with psycopg.connect(f"{args.dsn} dbname={TEST_DB}", autocommit=True) as conn:
            conn.add_notice_handler(lambda d: print(f"   NOTICE: {d.message_primary}"))
            print("server:", conn.execute("show server_version").fetchone()[0])
            run_file(conn, HERE / "supabase_stub.sql")
            for migration in sorted(MIGRATIONS.glob("*.sql")):
                run_file(conn, migration)
            tables = conn.execute(
                "select count(*), count(*) filter (where c.relrowsecurity) "
                "from pg_class c join pg_namespace n on n.oid = c.relnamespace "
                "where n.nspname = 'public' and c.relkind = 'r'"
            ).fetchone()
            print(f"public tables: {tables[0]}, RLS enabled: {tables[1]}")
            if tables[0] != tables[1]:
                print("FAIL: RLS 가 꺼진 테이블이 있습니다")
                return 1
            run_file(conn, HERE / "rls_smoke.sql")
        print("OK")
        return 0
    finally:
        with psycopg.connect(args.dsn, autocommit=True) as admin:
            admin.execute(f"drop database if exists {TEST_DB} with (force)")


if __name__ == "__main__":
    sys.exit(main())
