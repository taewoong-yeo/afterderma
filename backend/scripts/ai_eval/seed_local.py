"""로컬 Supabase 에 평가용 가상 사용자를 넣는 SQL 을 만든다 (호스팅 프로젝트에는 쓰지 않는다).

    uv run python -m scripts.ai_eval.seed_local > ../supabase/.temp/ai_eval_seed.sql
    psql "postgresql://postgres:postgres@127.0.0.1:54322/postgres" -f ../supabase/.temp/ai_eval_seed.sql

넣은 뒤에는 실제 Postgres RLS 가 적용된 상태로 도구(B)를 시험할 수 있다. 사용자 토큰은 로컬 JWT 비밀
(supabase status 의 JWT secret)로 직접 서명해 만든다: 평가 러너의 메모리 DB 와 같은 데이터가 들어간다.
"""

from __future__ import annotations

import argparse
import sys

from app.catalog import Catalog
from scripts.ai_eval.fixtures import seed_sql
from scripts.ai_eval.run_eval import EVAL_TODAY


def main(argv: list[str] | None = None) -> int:
    from tests.fakes import FakeDb, FakeStore

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--today", default=EVAL_TODAY.isoformat())
    args = ap.parse_args(argv)
    from datetime import date

    catalog = Catalog.load(FakeDb(FakeStore(), None))  # 카탈로그 시드는 마이그레이션과 같다
    sys.stdout.write(seed_sql(date.fromisoformat(args.today), catalog))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
