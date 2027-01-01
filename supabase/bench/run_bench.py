"""자주 쓰는 쿼리 성능 비교 (인덱스 추가 전/후). 로컬 Postgres 전용!

하는 일
  1) 새 데이터베이스를 만들고 가짜 Supabase(supabase/tests/supabase_stub.sql) + 초기 마이그레이션을 깐다
  2) seed.sql 로 가짜 데이터를 넣는다 (--users 명 규모)
  3) 앱이 실제로 날리는 쿼리(queries.md)를 RLS 역할(authenticated + JWT 클레임)로
     EXPLAIN (ANALYZE, BUFFERS) 해서 여러 번 재고 중앙값을 기록한다  → "전"
  4) 새 마이그레이션(20270101000000_query_indexes.sql)을 적용하고 다시 잰다  → "후"
  5) "인덱스가 도움이 안 되는 예" 와 "인덱스의 쓰기 비용" 도 잰다
  6) 결과를 supabase/bench/results/<users>.json 과 .md 로 저장한다

사용법 (superuser 로 접속 가능한 Postgres 15+ 필요, Docker 필요 없음):
    uv run --no-project --with "psycopg[binary]" python supabase/bench/run_bench.py \
        --dsn "host=127.0.0.1 port=5432 user=postgres dbname=postgres" --users 1000

    # supabase start 로 띄운 로컬 Supabase 에서 돌리고 싶으면 --supabase 를 붙인다
    # (가짜 Supabase 를 깔지 않고, 이미 적용된 마이그레이션 위에서 데이터만 넣는다. 끝나면 데이터는 남는다)
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

import psycopg

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
INIT_MIGRATION = ROOT / "migrations" / "20261229000000_init.sql"
NEW_MIGRATION = ROOT / "migrations" / "20270101000000_query_indexes.sql"
STUB = ROOT / "tests" / "supabase_stub.sql"

HEAVY = "00000000-0000-0000-0000-00000000beef"
RUNS = 7  # 측정 횟수 (워밍업 1번은 따로)

# ---------------------------------------------------------------------------
# 앱이 실제로 날리는 쿼리 (backend/app 의 db.select / db.count 를 SQL 로 옮긴 것)
# {uid} {sid} {did} {now} 같은 자리는 측정 직전에 실제 값으로 바뀐다.
# PostgREST 는 값을 파라미터로 보내지만, 여기서는 읽기 쉽게 값을 그대로 넣었다.
# ---------------------------------------------------------------------------
QUERIES: list[dict[str, str]] = [
    # --- 홈 GET /auth/me (회원이 앱을 열 때마다)
    dict(
        id="H1",
        name="프로필",
        sql="select nickname, profile_image_path, onboarded_at from public.profiles where id = '{uid}'",
    ),
    dict(
        id="H2",
        name="안 읽은 알림 수",
        sql="select count(*) from public.notifications where user_id = '{uid}' and read_at is null",
    ),
    dict(
        id="H3",
        name="회복 중 다이어리 배너",
        sql="select id, clinic_name, title, performed_at from public.diaries where user_id = '{uid}' and status = 'IN_RECOVERY' order by performed_at desc, created_at desc limit 1",
    ),
    dict(
        id="H4",
        name="배너 체크포인트",
        sql="select day_offset, due_date, label, completed_at from public.diary_checkpoints where diary_id = '{did}' order by day_offset",
    ),
    dict(
        id="H5",
        name="최근 견적 리포트",
        sql="select id, clinic_name, summary from public.quote_reports where user_id = '{uid}' order by created_at desc limit 1",
    ),
    # --- 채팅 한 턴 POST /chat/stream
    dict(
        id="C1",
        name="채팅 하루 한도 검사",
        sql="select created_at from public.chat_messages where user_id = '{uid}' and created_at >= '{now}'::timestamptz - interval '24 hours' and role = 'USER' order by created_at limit 100",
    ),
    dict(
        id="C2",
        name="세션 확인",
        sql="select * from public.chat_sessions where id = '{sid}' and user_id = '{uid}'",
    ),
    dict(
        id="C3",
        name="직전 AI 답변(슬롯)",
        sql="select metadata from public.chat_messages where session_id = '{sid}' and role = 'ASSISTANT' order by turn_index desc limit 1",
    ),
    dict(
        id="C4",
        name="시술 카탈로그 전체",
        sql="select id, canonical_name, principle_code, aliases, unit from public.procedure_catalog",
    ),
    dict(
        id="C5",
        name="회원 시술 이력",
        sql="select id, procedure_raw_name, catalog_id, performed_at, reaction_tags from public.memory_histories where user_id = '{uid}' order by performed_at desc limit 50",
    ),
    dict(
        id="C6",
        name="회원 회복 중 다이어리",
        sql="select id, performed_at from public.diaries where user_id = '{uid}' and status = 'IN_RECOVERY' limit 20",
    ),
    dict(
        id="C7",
        name="다이어리 시술 목록(in)",
        sql="select diary_id, raw_name, catalog_id from public.diary_procedures where diary_id in ({did_list})",
    ),
    dict(
        id="C8",
        name="다가오는 일정",
        sql="select id, title, event_date, importance from public.schedules where user_id = '{uid}' and event_date >= '{today}' order by event_date limit 50",
    ),
    dict(
        id="C9",
        name="회복 계수",
        sql="select personal_recovery_factor from public.skin_preferences where user_id = '{uid}'",
    ),
    # --- 채팅 목록 / 메시지
    dict(
        id="L1",
        name="채팅 목록",
        sql="select * from public.chat_sessions where user_id = '{uid}' order by last_message_at desc limit 21",
    ),
    dict(
        id="L2",
        name="목록의 최신 리포트",
        sql="select id, session_id, created_at from public.quote_reports where session_id in ({sid_list}) order by created_at desc",
    ),
    dict(
        id="L3",
        name="세션 메시지 전체",
        sql="select * from public.chat_messages where session_id = '{sid}' order by turn_index",
    ),
    # --- 견적서 첨부 POST /chat/attachments
    dict(
        id="A1",
        name="첨부 시간당 한도 검사",
        sql="select created_at from public.chat_attachments where user_id = '{uid}' and created_at >= '{now}'::timestamptz - interval '1 hour' order by created_at limit 30",
    ),
    # --- 다이어리 목록 GET /diaries
    dict(
        id="D1", name="상태별 개수", sql="select status from public.diaries where user_id = '{uid}'"
    ),
    dict(
        id="D2",
        name="다이어리 한 페이지",
        sql="select * from public.diaries where user_id = '{uid}' order by performed_at desc, created_at desc limit 21",
    ),
    dict(
        id="D3",
        name="목록 썸네일 촬영",
        sql="select id, diary_id, day_offset, image_path, captured_at from public.diary_checkups where diary_id in ({did_list}) and image_path is not null order by captured_at desc",
    ),
    # --- 다이어리 상세 GET /diaries/{id}
    dict(
        id="D5",
        name="다이어리 1개",
        sql="select * from public.diaries where id = '{did}' and user_id = '{uid}'",
    ),
    dict(
        id="D7",
        name="상세 촬영 목록",
        sql="select * from public.diary_checkups where diary_id = '{did}' order by captured_at desc",
    ),
    dict(
        id="D8",
        name="지난 정산과 비교",
        sql="select id, title, monthly_cost, performed_at from public.diaries where user_id = '{uid}' and status = 'SETTLED' and id <> '{did}' and monthly_cost is not null and performed_at <= '{today}' order by performed_at desc limit 20",
    ),
    # --- 경과 사진 업로드 POST /diaries/{id}/checkups
    dict(
        id="U1",
        name="얼굴 사진 동의 확인",
        sql="select consent_type, granted, created_at from public.user_consents where user_id = '{uid}' and consent_type in ('FACE_PHOTO', 'SENSITIVE_HEALTH') order by created_at desc limit 50",
    ),
    dict(
        id="U2",
        name="사진 시간당 한도 검사",
        sql="select created_at from public.diary_checkups where user_id = '{uid}' and created_at >= '{now}'::timestamptz - interval '1 hour' order by created_at limit 30",
    ),
    dict(
        id="U3",
        name="D-0 기준 사진",
        sql="select image_path from public.diary_checkups where diary_id = '{did}' and day_offset = 0 and image_path is not null order by captured_at desc limit 1",
    ),
]


def connect(dsn: str) -> psycopg.Connection:
    return psycopg.connect(dsn, autocommit=True)


def walk(plan: dict[str, Any], out: list[str]) -> None:
    """실행 계획 트리에서 테이블을 읽는 노드만 뽑는다. 예: 'Index Scan (chat_messages_user_idx)'."""
    node = plan["Node Type"]
    if "Scan" in node and node not in ("Subquery Scan", "Function Scan", "Result"):
        target = plan.get("Index Name") or plan.get("Relation Name") or ""
        out.append(f"{node} ({target})" if target else node)
    for child in plan.get("Plans", []):
        walk(child, out)


def explain(
    conn: psycopg.Connection, sql: str, uid: str | None, runs: int = RUNS
) -> dict[str, Any]:
    """RLS 역할로 EXPLAIN (ANALYZE, BUFFERS) 를 여러 번 돌려 중앙값을 낸다. uid=None 이면 superuser."""
    times: list[float] = []
    plan: dict[str, Any] = {}
    for i in range(runs + 1):  # 첫 번째는 캐시를 데우는 워밍업이라 버린다
        with conn.transaction(force_rollback=True):
            if uid:
                conn.execute("set local role authenticated")
                claims = json.dumps({"sub": uid, "role": "authenticated", "is_anonymous": False})
                conn.execute("select set_config('request.jwt.claims', %s, true)", (claims,))
            row = conn.execute(f"explain (analyze, buffers, format json) {sql}").fetchone()
        plan = row[0][0]
        if i > 0:
            times.append(plan["Execution Time"] + plan["Planning Time"])
    scans: list[str] = []
    walk(plan["Plan"], scans)
    top = plan["Plan"]
    return {
        "median_ms": round(statistics.median(times), 3),
        "min_ms": round(min(times), 3),
        "rows": top.get("Actual Rows"),
        "scans": scans,
        "buffers_hit": top.get("Shared Hit Blocks", 0),
        "buffers_read": top.get("Shared Read Blocks", 0),
    }


def params_for(conn: psycopg.Connection, uid: str) -> dict[str, str]:
    one = lambda q: conn.execute(q, (uid,)).fetchone()[0]  # noqa: E731
    ids = lambda q: ",".join(f"'{r[0]}'" for r in conn.execute(q, (uid,)).fetchall()) or "null"  # noqa: E731
    return {
        "uid": uid,
        "now": str(conn.execute("select now()").fetchone()[0]),
        "today": str(conn.execute("select current_date").fetchone()[0]),
        "sid": one(
            "select id from public.chat_sessions where user_id = %s order by last_message_at desc limit 1"
        ),
        "did": one(
            "select id from public.diaries where user_id = %s and status = 'IN_RECOVERY' order by performed_at desc limit 1"
        ),
        "did_list": ids(
            "select id from public.diaries where user_id = %s order by performed_at desc limit 20"
        ),
        "sid_list": ids(
            "select id from public.chat_sessions where user_id = %s order by last_message_at desc limit 20"
        ),
    }


def run_queries(conn: psycopg.Connection, users: dict[str, dict[str, str]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for q in QUERIES:
        out[q["id"]] = {
            who: explain(conn, q["sql"].format(**p), p["uid"]) for who, p in users.items()
        }
        brief = ", ".join(f"{w}={r['median_ms']}ms" for w, r in out[q["id"]].items())
        print(f"   {q['id']:<3} {q['name']:<16} {brief}  {out[q['id']]['heavy']['scans']}")
    return out


def delete_user_cost(conn: psycopg.Connection, uid: str) -> dict[str, Any]:
    """회원 탈퇴: auth.users 한 행 삭제 → 20여 개 테이블로 cascade. 롤백하므로 실제로 지워지지 않는다.
    외래 키 컬럼에 인덱스가 없으면 cascade 가 그 테이블 전체를 훑는다."""
    times, triggers = [], {}
    for i in range(4):
        with conn.transaction(force_rollback=True):
            plan = conn.execute(
                "explain (analyze, format json) delete from auth.users where id = %s", (uid,)
            ).fetchone()[0][0]
        if i > 0:
            times.append(plan["Execution Time"])
            triggers = {
                t["Constraint Name"] if "Constraint Name" in t else t["Trigger Name"]: round(
                    t["Time"], 2
                )
                for t in plan.get("Triggers", [])
            }
    slow = dict(sorted(triggers.items(), key=lambda kv: -kv[1])[:3])
    return {"median_ms": round(statistics.median(times), 2), "slowest_fk_triggers_ms": slow}


def lessons(conn: psycopg.Connection, heavy: dict[str, str]) -> dict[str, Any]:
    """인덱스가 도움이 안 되는 예 + 쓰기 비용. 만든 인덱스는 끝나면 지운다."""
    res: dict[str, Any] = {}

    # (1) 작은 테이블: 13행짜리 카탈로그. 인덱스를 강제로 쓰게 해도 빨라지지 않는다.
    sql = "select * from public.procedure_catalog where principle_code = 'HIFU'"
    res["small_table_seq"] = explain(conn, sql, heavy["uid"])
    conn.execute("set enable_seqscan = off")
    res["small_table_forced_index"] = explain(conn, sql, heavy["uid"])
    conn.execute("reset enable_seqscan")

    # (2) 고르는 힘(선택도)이 약한 컬럼: status 는 값이 2개뿐. 전체의 약 90% 가 SETTLED.
    sql = "select id, title from public.diaries where status = 'SETTLED'"
    res["low_selectivity_before"] = explain(conn, sql, None)
    conn.execute("create index bench_diaries_status_idx on public.diaries (status)")
    conn.execute("analyze public.diaries")
    res["low_selectivity_after"] = explain(conn, sql, None)
    # 사용자 쿼리(H3)도 그대로 기존 (user_id, status, performed_at) 인덱스를 쓴다
    h3 = next(q for q in QUERIES if q["id"] == "H3")["sql"].format(**heavy)
    res["low_selectivity_h3"] = explain(conn, h3, heavy["uid"])
    conn.execute("drop index public.bench_diaries_status_idx")

    # (3) RLS 만 믿고 where user_id 를 빼도 인덱스를 탈까? (정책이 (select auth.uid()) 로 감싸져 있어서 탄다)
    sql = "select count(*) from public.chat_messages"
    res["rls_only_as_user"] = explain(conn, sql, heavy["uid"])
    res["rls_bypass_superuser"] = explain(conn, sql, None, runs=3)

    # (4) 쓰기 비용: chat_messages 와 같은 모양의 빈 테이블에 100,000 행을 넣는 시간.
    #     외래 키 검사·트리거가 섞이면 인덱스 비용이 잘 안 보이므로, 인덱스만 바꿔 가며 잰다.
    conn.execute("drop table if exists public.bench_write")
    conn.execute("create table public.bench_write (like public.chat_messages including defaults)")
    fill = """
        insert into public.bench_write (session_id, user_id, turn_index, role, content, created_at)
        select md5('s' || (g / 8))::uuid, md5('u' || (g % 100000))::uuid, g,
               case when g % 2 = 0 then 'USER' else 'ASSISTANT' end, '견적 문의 메시지',
               now() - g * interval '1 second'
        from generate_series(1, 100000) g
    """
    index_sets = {
        "pk_only": ["alter table public.bench_write add primary key (id)"],
        "init_schema": [  # 초기 마이그레이션의 chat_messages 인덱스 4개
            "create unique index on public.bench_write (session_id, turn_index, role)",
            "create index on public.bench_write (user_id)",
            "create index on public.bench_write (attachment_id)",
        ],
    }

    def time_fill() -> float:
        times = []
        for _ in range(6):
            conn.execute("truncate public.bench_write")
            t0 = time.perf_counter()
            conn.execute(fill)
            times.append((time.perf_counter() - t0) * 1000)
        return round(statistics.median(times[1:]), 1)

    writes: dict[str, float] = {"no_index": time_fill()}
    for name, ddls in index_sets.items():
        for ddl in ddls:
            conn.execute(ddl)
        writes[name] = time_fill()
    # 새 마이그레이션과 같은 구성: (user_id) 대신 (user_id, role, created_at)
    conn.execute("drop index public.bench_write_user_id_idx")
    conn.execute("create index on public.bench_write (user_id, role, created_at)")
    writes["after_migration"] = time_fill()
    for ddl in [
        "create index on public.bench_write (role)",
        "create index on public.bench_write (created_at)",
        "create index on public.bench_write (session_id, created_at)",
    ]:
        conn.execute(ddl)
    writes["after_plus_3_extra"] = time_fill()
    conn.execute("drop table public.bench_write")
    res["write_100k_rows_ms"] = writes

    # (5) 같은 문제를 푸는 다른 인덱스: USER 행만 담는 부분 인덱스 (user_id, created_at) where role = 'USER'
    conn.execute(
        "create index bench_c1_partial on public.chat_messages (user_id, created_at) where role = 'USER'"
    )
    conn.execute("analyze public.chat_messages")
    c1 = next(q for q in QUERIES if q["id"] == "C1")["sql"].format(**heavy)
    with conn.transaction(force_rollback=True):
        # 트랜잭션 안에서 3컬럼 인덱스를 잠깐 지워(롤백되면 되살아남) 부분 인덱스만 쓰게 한다
        conn.execute("drop index public.chat_messages_user_role_created_idx")
        res["alt_partial_c1"] = explain(conn, c1, heavy["uid"])
    res["alt_partial_size"] = conn.execute(
        "select pg_size_pretty(pg_relation_size('public.bench_c1_partial'))"
    ).fetchone()[0]
    conn.execute("drop index public.bench_c1_partial")
    return res


def index_sizes(conn: psycopg.Connection) -> dict[str, str]:
    rows = conn.execute(
        """select indexrelname, pg_size_pretty(pg_relation_size(indexrelid))
           from pg_stat_user_indexes
           where indexrelname in ('chat_messages_user_idx', 'chat_messages_user_role_created_idx',
                                  'diary_checkups_user_photos_idx', 'diary_checkups_user_created_idx')"""
    ).fetchall()
    return dict(rows)


def table_counts(conn: psycopg.Connection) -> dict[str, int]:
    rows = conn.execute(
        """select c.relname, c.reltuples::bigint from pg_class c join pg_namespace n on n.oid = c.relnamespace
           where n.nspname in ('public', 'auth') and c.relkind = 'r' order by c.reltuples desc"""
    ).fetchall()
    return {name: int(n) for name, n in rows if n > 0}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", required=True)
    ap.add_argument("--users", type=int, default=1000)
    ap.add_argument(
        "--supabase", action="store_true", help="supabase start 로 띄운 DB 에 직접 넣는다"
    )
    args = ap.parse_args()

    db = f"afterderma_bench_{args.users}"
    if args.supabase:
        dsn = args.dsn
    else:
        with connect(args.dsn) as admin:
            admin.execute(f"drop database if exists {db} with (force)")
            admin.execute(f"create database {db}")
        dsn = f"{args.dsn} dbname={db}"

    with connect(dsn) as conn:
        server = conn.execute("show server_version").fetchone()[0]
        print(f"server {server}, users={args.users}")
        if not args.supabase:
            conn.execute(STUB.read_text(encoding="utf-8"))
            conn.execute(INIT_MIGRATION.read_text(encoding="utf-8"))
        t0 = time.perf_counter()
        conn.execute(f"set bench.users = '{args.users}'")
        conn.execute((HERE / "seed.sql").read_text(encoding="utf-8"))
        conn.execute("vacuum analyze")
        seed_s = round(time.perf_counter() - t0, 1)
        counts = table_counts(conn)
        print(f"-> seeded in {seed_s}s: {counts}")

        typical = conn.execute("select md5('u13')::uuid::text").fetchone()[0]
        users = {"typical": params_for(conn, typical), "heavy": params_for(conn, HEAVY)}

        print("-> BEFORE (초기 마이그레이션 인덱스만)")
        before = run_queries(conn, users)
        delete_before = delete_user_cost(conn, typical)
        sizes_before = index_sizes(conn)

        print(f"-> apply {NEW_MIGRATION.name}")
        t0 = time.perf_counter()
        conn.execute(NEW_MIGRATION.read_text(encoding="utf-8"))
        migrate_ms = round((time.perf_counter() - t0) * 1000)
        conn.execute("analyze")

        print("-> AFTER")
        after = run_queries(conn, users)
        delete_after = delete_user_cost(conn, typical)
        sizes_after = index_sizes(conn)

        print("-> lessons (인덱스가 도움이 안 되는 예, 쓰기 비용)")
        extra = lessons(conn, users["heavy"])
        print(json.dumps(extra, ensure_ascii=False, indent=1))

    result = {
        "server_version": server,
        "users": args.users,
        "seed_seconds": seed_s,
        "migration_ms": migrate_ms,
        "row_counts": counts,
        "runs_per_query": RUNS,
        "queries": {q["id"]: {"name": q["name"], "sql": q["sql"]} for q in QUERIES},
        "before": before,
        "after": after,
        "delete_user": {"before": delete_before, "after": delete_after},
        "index_sizes": {"before": sizes_before, "after": sizes_after},
        "lessons": extra,
    }
    out_dir = HERE / "results"
    out_dir.mkdir(exist_ok=True)
    (out_dir / f"{args.users}.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (out_dir / f"{args.users}.md").write_text(to_markdown(result), encoding="utf-8")
    print(f"-> wrote {out_dir / f'{args.users}.md'}")

    if not args.supabase:
        with connect(args.dsn) as admin:
            admin.execute(f"drop database if exists {db} with (force)")
    return 0


def to_markdown(r: dict[str, Any]) -> str:
    lines = [
        f"# 벤치마크 결과: 사용자 {r['users']:,}명 규모",
        "",
        f"- Postgres {r['server_version']}, 쿼리마다 워밍업 1번 + {r['runs_per_query']}번 측정한 중앙값 (계획+실행 ms)",
        f"- 데이터 생성 {r['seed_seconds']}s, 새 마이그레이션 적용 {r['migration_ms']}ms",
        "",
        "| 쿼리 | 사용자 | 전 ms | 후 ms | 전 계획 | 후 계획 |",
        "|---|---|---:|---:|---|---|",
    ]
    for qid, meta in r["queries"].items():
        for who in ("typical", "heavy"):
            b, a = r["before"][qid][who], r["after"][qid][who]
            lines.append(
                f"| {qid} {meta['name']} | {who} | {b['median_ms']} | {a['median_ms']} "
                f"| {'<br>'.join(b['scans'])} | {'<br>'.join(a['scans'])} |"
            )
    d = r["delete_user"]
    lines += [
        "",
        f"회원 탈퇴(cascade) 전 {d['before']['median_ms']}ms → 후 {d['after']['median_ms']}ms",
        f"- 전 가장 느린 FK: {d['before']['slowest_fk_triggers_ms']}",
        f"- 후 가장 느린 FK: {d['after']['slowest_fk_triggers_ms']}",
        "",
        f"인덱스 크기 전 {r['index_sizes']['before']} / 후 {r['index_sizes']['after']}",
        "",
        "## 행 수",
        "",
        "| 테이블 | 행 |",
        "|---|---:|",
        *[f"| {t} | {n:,} |" for t, n in r["row_counts"].items()],
        "",
        "## lessons (raw)",
        "",
        "```json",
        json.dumps(r["lessons"], ensure_ascii=False, indent=1),
        "```",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
