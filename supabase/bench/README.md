# 쿼리 성능 벤치마크 (로컬 전용)

인덱스 추가 전/후로 앱의 자주 쓰는 쿼리가 얼마나 빨라지는지 직접 재 보는 스크립트다.
결과 해설은 [docs/db/performance.md](../../docs/db/performance.md).

> ⚠️ **호스팅 Supabase 에 절대 실행하지 말 것.** 데이터베이스를 새로 만들고 지우고, 가짜 데이터를 수백만 행 넣는다.

## 파일

| 파일 | 하는 일 |
| --- | --- |
| `seed.sql` | 가짜 데이터 생성. `set bench.users = '1000'` 처럼 사용자 수를 정하면 나머지 테이블 행 수가 비율대로 정해진다 |
| `run_bench.py` | DB 생성 → 스키마 → 데이터 → 쿼리 측정(전) → 새 마이그레이션 적용 → 측정(후) → 교훈 실험 → 결과 저장 |
| `results/<users>.json`, `.md` | 측정 결과 원본. 문서의 표는 여기서 옮겼다 |

## 실행

Docker 없이 **맨 Postgres 15+** 만 있으면 된다 (CI 와 같은 가짜 Supabase `supabase/tests/supabase_stub.sql` 를 쓴다).

```bash
# 1천 명 규모 (몇 초)
uv run --no-project --with "psycopg[binary]" python supabase/bench/run_bench.py \
  --dsn "host=127.0.0.1 port=5432 user=postgres dbname=postgres" --users 1000

# 10만 명 규모 (데이터 생성에 수 분, 디스크 약 3GB)
uv run --no-project --with "psycopg[binary]" python supabase/bench/run_bench.py \
  --dsn "host=127.0.0.1 port=5432 user=postgres dbname=postgres" --users 100000
```

Windows 에서 Postgres 를 설치하지 않고 돌린 방법 (이번 측정에 쓴 방법):

```bash
# EDB 의 zip 바이너리를 ASCII 경로(예: D:\pgbench)에 풀고
initdb -D D:/pgbench/data -U postgres -A trust -E UTF8 --locale=C
# postgresql.conf 에 port = 55432, shared_buffers = 512MB 추가 (측정에 쓴 전체 설정은 performance.md)
pg_ctl -D D:/pgbench/data -l D:/pgbench/pg.log start
```

`supabase start` (Docker) 가 되는 환경이라면 `--dsn "postgresql://postgres:postgres@127.0.0.1:54322/postgres" --supabase`
로 실제 Supabase 이미지에서도 돌릴 수 있다. 이때는 DB 를 새로 만들지 않고 기존 DB 에 데이터를 넣으며,
새 마이그레이션이 이미 적용돼 있으면 "전" 측정이 의미가 없으니 `supabase db reset` 전에 새 마이그레이션 파일을 잠시 빼 두자.

## 측정 방식

- 각 쿼리를 **RLS 가 켜진 상태 그대로** 잰다: `set local role authenticated` + `request.jwt.claims` 에 사용자 id.
  PostgREST 가 사용자 토큰으로 들어온 요청을 처리하는 방식과 같다.
- `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` 을 워밍업 1번 + 7번 돌려 **(계획 + 실행) 시간의 중앙값**을 기록한다.
  캐시가 데워진 상태(메모리에 있는 상태)의 시간이다. 네트워크, PostgREST, 백엔드 시간은 포함하지 않는다.
- 사용자 두 명으로 잰다: **보통 유저**(메시지 약 40개) 와 **헤비 유저**(메시지 3,000개, 다이어리 40개).
  사용자별 쿼리는 "그 사람의 행이 몇 개냐" 에 따라 속도가 달라지기 때문이다.
