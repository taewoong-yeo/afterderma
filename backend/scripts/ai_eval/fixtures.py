"""평가용 가상 사용자(docs/ai/eval/users.yaml)를 데이터로 만든다.

- memory_store(): 테스트용 가짜 Supabase(tests/fakes.py, RLS 흉내)에 넣는다 → 키·DB 없이 평가
- seed_sql():     로컬 Supabase 에 넣을 SQL 을 만든다 → 실제 Postgres RLS 로 평가 (seed_local.py)
날짜는 평가 기준일(today)에서 며칠 전/후로 계산한다.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml

from app.catalog import Catalog
from app.routers.diaries import CHECKPOINT_LABELS, DAY_OFFSETS

EVAL_DIR = Path(__file__).resolve().parents[3] / "docs" / "ai" / "eval"


def load_users() -> dict[str, dict[str, Any]]:
    return yaml.safe_load((EVAL_DIR / "users.yaml").read_text(encoding="utf-8"))["users"]


def load_questions() -> list[dict[str, Any]]:
    return yaml.safe_load((EVAL_DIR / "questions.yaml").read_text(encoding="utf-8"))["questions"]


def _uid(*parts: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "afterderma-eval:" + ":".join(parts)))


def rows_for(users: dict[str, dict], today: date, catalog: Catalog) -> dict[str, list[dict]]:
    """테이블 이름 → 넣을 행 목록. 메모리 DB 와 SQL 이 같은 행을 쓰도록 한곳에서 만든다."""
    t: dict[str, list[dict]] = {
        k: []
        for k in (
            "diaries",
            "diary_procedures",
            "diary_checkpoints",
            "memory_histories",
            "schedules",
        )
    }
    for key, u in users.items():
        if u.get("guest"):
            continue
        uid = u["id"]
        for d in u.get("diaries") or []:
            performed = today - timedelta(days=d["performed_days_ago"])
            t["diaries"].append(
                {
                    "id": d["id"],
                    "user_id": uid,
                    "clinic_name": d["clinic_name"],
                    "title": d["title"],
                    "performed_at": performed.isoformat(),
                    "status": d.get("status", "IN_RECOVERY"),
                    "total_paid_cost": d.get("total_paid_cost"),
                }
            )
            for i, name in enumerate(d["procedures"]):
                t["diary_procedures"].append(
                    {
                        "id": _uid(key, d["id"], str(i)),
                        "diary_id": d["id"],
                        "user_id": uid,
                        "catalog_id": (catalog.match(name) or {}).get("id"),
                        "raw_name": name,
                    }
                )
            for off in DAY_OFFSETS:
                t["diary_checkpoints"].append(
                    {
                        "id": _uid(key, d["id"], f"cp{off}"),
                        "diary_id": d["id"],
                        "user_id": uid,
                        "day_offset": off,
                        "due_date": (performed + timedelta(days=off)).isoformat(),
                        "label": CHECKPOINT_LABELS[off],
                        "completed_at": None,
                    }
                )
        for i, h in enumerate(u.get("histories") or []):
            t["memory_histories"].append(
                {
                    "id": _uid(key, "h", str(i)),
                    "user_id": uid,
                    "source": "MANUAL",
                    "procedure_raw_name": h["procedure"],
                    "catalog_id": (catalog.match(h["procedure"]) or {}).get("id"),
                    "performed_at": (today - timedelta(days=h["performed_days_ago"])).isoformat(),
                    "actual_downtime_days": h.get("actual_downtime_days"),
                    "satisfaction_score": h.get("satisfaction_score"),
                    "reaction_tags": h.get("reaction_tags") or [],
                    "memo": h.get("memo"),
                }
            )
        for i, s in enumerate(u.get("schedules") or []):
            t["schedules"].append(
                {
                    "id": _uid(key, "s", str(i)),
                    "user_id": uid,
                    "title": s["title"],
                    "event_date": (today + timedelta(days=s["in_days"])).isoformat(),
                    "importance": s["importance"],
                    "memo": None,
                }
            )
    return t


def memory_store(today: date):
    """가짜 Supabase 에 가상 사용자를 넣고 (store, users) 를 돌려준다."""
    from tests.fakes import FakeDb, FakeStore

    store = FakeStore()
    users = load_users()
    for u in users.values():
        store.add_user(u["id"], guest=bool(u.get("guest")))
        for p in store.rows("profiles"):
            if p["id"] == u["id"]:
                p["nickname"] = u.get("nickname")
        for sp in store.rows("skin_preferences"):
            if sp["user_id"] == u["id"]:
                sp["personal_recovery_factor"] = u.get("recovery_factor", 1.0)
                sp["pain_sensitivity"] = u.get("pain_sensitivity")
                sp["skin_concerns"] = u.get("skin_concerns") or []
    catalog = Catalog.load(FakeDb(store, None))
    for table, rows in rows_for(users, today, catalog).items():
        store.rows(table).extend(rows)
    return store, users


def _sql(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return "array[" + ",".join(_sql(x) for x in v) + "]::text[]" if v else "'{}'::text[]"
    return "'" + str(v).replace("'", "''") + "'"


def seed_sql(today: date, catalog: Catalog) -> str:
    """로컬 Supabase 용 SQL. auth.users 에 넣으면 가입 트리거가 profiles 등을 만든다."""
    users = load_users()
    out = [
        "-- 자동 생성: backend/scripts/ai_eval/seed_local.py (평가 기준일 "
        + today.isoformat()
        + ")",
        "-- 로컬 Supabase 전용. 호스팅 프로젝트에 넣지 마세요.",
        "begin;",
        "delete from auth.users where id in ("
        + ",".join(_sql(u["id"]) for u in users.values())
        + ");",
    ]
    for u in users.values():
        out.append(
            "insert into auth.users (id, email, is_anonymous, raw_user_meta_data) values ("
            f"{_sql(u['id'])}, {_sql(None if u.get('guest') else u['id'][-4:] + '@eval.local')}, "
            f"{_sql(bool(u.get('guest')))}, {_sql('{}')});"
        )
        if not u.get("guest"):
            out.append(
                f"update public.profiles set nickname = {_sql(u.get('nickname'))} where id = {_sql(u['id'])};"
            )
            out.append(
                "update public.skin_preferences set "
                f"personal_recovery_factor = {_sql(u.get('recovery_factor', 1.0))}, "
                f"pain_sensitivity = {_sql(u.get('pain_sensitivity'))}, "
                f"skin_concerns = {_sql(u.get('skin_concerns') or [])} "
                f"where user_id = {_sql(u['id'])};"
            )
    for table, rows in rows_for(users, today, catalog).items():
        for r in rows:
            cols = ", ".join(r)
            vals = ", ".join(
                # 카탈로그 id 는 DB 마다 다르므로(gen_random_uuid) 표준 이름으로 찾아 넣는다
                "(select id from public.procedure_catalog where canonical_name = "
                f"{_sql(catalog.by_id(v)['canonical_name'])})"
                if k == "catalog_id" and v
                else _sql(v)
                for k, v in r.items()
            )
            out.append(f"insert into public.{table} ({cols}) values ({vals});")
    out.append("commit;")
    return "\n".join(out) + "\n"
