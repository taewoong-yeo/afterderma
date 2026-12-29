"""테스트용 가짜 Supabase (DB + Storage).

실제 PostgREST 를 띄우지 않고도 라우터를 끝까지 시험하려고 만든 메모리 구현이다.
중요한 점: **RLS 를 흉내 낸다.** 사용자 토큰으로 만든 FakeDb 는
- 남의 행은 보이지 않고 (select 결과에서 빠짐)
- 남의 user_id 로 쓰거나, 게스트가 회원 전용 테이블에 쓰면 오류(42501)
- 서버 전용 테이블(vision_verdicts 등)에 쓰면 오류
를 낸다. 그래서 라우터가 실수로 서버 키 대신 사용자 토큰을 쓰거나 그 반대면 테스트가 잡아낸다.
규칙은 supabase/migrations/20261229000000_init.sql 의 정책을 그대로 옮겼다.
"""

from __future__ import annotations

import copy
import uuid
from datetime import UTC, date, datetime
from typing import Any

import jwt

from app.supa import DbError, _jsonable

REFERENCE = {
    "procedure_principles",
    "procedure_catalog",
    "cooltime_rules",
    "clinics",
    "clinic_env_caches",
}
OWNER_FULL = {
    "chat_sessions", "chat_attachments", "chat_messages", "quote_reports", "schedules", "diaries",
    "diary_procedures", "diary_checkpoints", "diary_checkups", "memory_histories",
}  # fmt: skip
MEMBERS_ONLY = {
    "profiles", "skin_preferences", "notification_settings", "schedules", "diaries", "diary_procedures",
    "diary_checkpoints", "diary_checkups", "vision_verdicts", "memory_histories", "notifications",
    "aicc_logs", "escalation_tickets",
}  # fmt: skip
# 사용자가 update 할 수 있는 컬럼 (컬럼 단위 grant)
UPDATE_COLUMNS = {
    "profiles": {"nickname", "profile_image_path"},
    "skin_preferences": {"skin_concerns", "pain_sensitivity"},
    "notification_settings": None,  # 전체
    "notifications": {"read_at"},
}
INSERT_ONLY = {"user_consents"}
UNIQUE = {
    "memory_histories": [("diary_id",)],
    "diary_checkpoints": [("diary_id", "day_offset")],
    "chat_messages": [("session_id", "turn_index", "role")],
    "chat_attachments": [("storage_path",)],
}
DEFAULTS: dict[str, dict[str, Any]] = {
    "diaries": {
        "status": "IN_RECOVERY",
        "reaction_tags": [],
        "settled_at": None,
        "monthly_cost": None,
    },
    "memory_histories": {"source": "MANUAL", "reaction_tags": []},
    "chat_sessions": {"last_turn_index": 0, "title": None},
    "chat_messages": {"metadata": {}, "content": "", "attachment_id": None},
    "diary_checkpoints": {"completed_at": None},
    "diary_checkups": {
        "photo_purged_at": None,
        "contour_svg_path": None,
        "normalized_image_path": None,
    },
    "skin_preferences": {
        "skin_concerns": [],
        "pain_sensitivity": None,
        "personal_recovery_factor": 1.0,
    },
    "notifications": {"read_at": None},
    "quote_reports": {"clinic_id": None},
}
NO_ID = {"procedure_principles", "cooltime_rules", "skin_preferences", "notification_settings",
         "vision_verdicts", "profiles"}  # fmt: skip


def _forbidden(msg: str) -> DbError:
    return DbError(403, msg, "42501")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _coerce(v: Any) -> Any:
    if isinstance(v, str):
        if len(v) >= 19 and v[10] == "T":
            try:
                dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
                return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
            except ValueError:
                return v
        if len(v) == 10 and v[4] == "-":
            try:
                return date.fromisoformat(v)
            except ValueError:
                return v
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=UTC)
    return v


def _cmp_ok(row_val: Any, op: str, val: Any) -> bool:
    if op == "is":
        return row_val is None if val is None else row_val is val
    if op == "not.is":
        return row_val is not None if val is None else row_val is not val
    if op == "in":
        return str(row_val) in {str(x) for x in val}
    if row_val is None:
        return False
    a, b = _coerce(row_val), _coerce(val)
    if isinstance(a, (int, float)) and isinstance(b, str):
        b = type(a)(b)
    if isinstance(a, datetime) and isinstance(b, date) and not isinstance(b, datetime):
        a = a.date()
    if isinstance(a, date) and not isinstance(a, datetime) and isinstance(b, datetime):
        b = b.date()
    if op == "eq":
        return str(a) == str(b) if isinstance(a, str) or isinstance(b, str) else a == b
    if op == "neq":
        return not _cmp_ok(row_val, "eq", val)
    return {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[op]


class FakeStore:
    def __init__(self):
        self.tables: dict[str, list[dict]] = {}
        self.files: dict[tuple[str, str], bytes] = {}
        self.users: dict[str, bool] = {}  # user_id -> is_guest
        self.seed_reference()

    def rows(self, table: str) -> list[dict]:
        return self.tables.setdefault(table, [])

    def add_user(self, user_id: str, *, guest: bool = False) -> None:
        """auth.users 행 추가 = handle_new_user 트리거가 만드는 1:1 행까지 함께."""
        self.users[user_id] = guest
        now = _now()
        self.rows("profiles").append(
            {
                "id": user_id,
                "nickname": None,
                "profile_image_path": None,
                "onboarded_at": None,
                "created_at": now,
            }
        )
        self.rows("skin_preferences").append(
            {"user_id": user_id, **DEFAULTS["skin_preferences"], "created_at": now}
        )
        self.rows("notification_settings").append({"user_id": user_id, "created_at": now})

    def seed_reference(self) -> None:
        principles = [
            ("HIFU", "고강도 집속 초음파(HIFU)", "SMAS", 4.5, 0, 3, "붓기·뻐근함"),
            ("MONOPOLAR_RF", "고주파(모노폴라 RF)", "DERMIS", 2.0, 0, 2, "홍조·열감"),
            ("MICRONEEDLE_RF", "마이크로니들 고주파", "DERMIS", 2.0, 2, 5, "점상 딱지·붉음"),
            ("BOTULINUM_TOXIN", "보툴리눔 톡신", "EPIDERMIS", 0.5, 0, 1, "주사 자국"),
            ("PN_BOOSTER", "폴리뉴클레오타이드(PN) 스킨부스터", "DERMIS", 1.0, 1, 3, "엠보싱"),
            ("PDLLA_BOOSTER", "PDLLA 콜라겐 부스터", "DERMIS", 2.0, 3, 4, "엠보싱"),
            ("HA_FILLER", "히알루론산 필러", "DERMIS", 2.5, 1, 7, "붓기·멍"),
            ("PICO_LASER", "피코 레이저 토닝", "EPIDERMIS", 0.3, 0, 1, "미세 붉음"),
        ]
        self.tables["procedure_principles"] = [
            {"code": c, "name_ko": n, "skin_layer": layer, "typical_depth_mm": d,
             "downtime_days_min": lo, "downtime_days_max": hi, "downtime_label": label}
            for c, n, layer, d, lo, hi, label in principles
        ]  # fmt: skip
        catalog = [
            ("울쎄라", "HIFU", ["울쎄라피", "ulthera", "울쎄라 프라임"], "SHOT"),
            ("슈링크", "HIFU", ["슈링크 유니버스", "shurink"], "SHOT"),
            ("리니어지", "HIFU", ["linearz"], "SHOT"),
            ("브이로", "HIFU", ["v-ro", "vro"], "SHOT"),
            ("써마지", "MONOPOLAR_RF", ["써마지 FLX", "thermage"], "SHOT"),
            ("올리지오", "MONOPOLAR_RF", ["oligio"], "SHOT"),
            ("인모드", "MICRONEEDLE_RF", ["인모드 FX", "인모드 포마", "inmode"], "SESSION"),
            ("스킨보톡스", "BOTULINUM_TOXIN", ["더모톡신", "스킨 보톡스"], "UNIT"),
            ("보톡스", "BOTULINUM_TOXIN", ["보톡스 주름", "사각턱 보톡스"], "UNIT"),
            ("리쥬란", "PN_BOOSTER", ["리쥬란 힐러", "rejuran"], "CC"),
            ("쥬베룩", "PDLLA_BOOSTER", ["쥬베룩 볼륨", "juvelook"], "VIAL"),
            ("히알루론산 필러", "HA_FILLER", ["필러", "볼 필러", "이마 필러"], "CC"),
            ("피코토닝", "PICO_LASER", ["피코 토닝", "pico toning"], "SESSION"),
        ]
        self.tables["procedure_catalog"] = [
            {"id": str(uuid.uuid5(uuid.NAMESPACE_DNS, n)), "canonical_name": n, "principle_code": p,
             "aliases": a, "unit": u}
            for n, p, a, u in catalog
        ]  # fmt: skip
        rules = [
            ("HIFU", "HIFU", 180), ("MONOPOLAR_RF", "MONOPOLAR_RF", 180),
            ("MICRONEEDLE_RF", "MICRONEEDLE_RF", 28), ("BOTULINUM_TOXIN", "BOTULINUM_TOXIN", 90),
            ("PN_BOOSTER", "PN_BOOSTER", 14), ("PDLLA_BOOSTER", "PDLLA_BOOSTER", 28),
            ("HA_FILLER", "HA_FILLER", 180), ("PICO_LASER", "PICO_LASER", 7),
            ("HA_FILLER", "HIFU", 14), ("HA_FILLER", "MONOPOLAR_RF", 14), ("BOTULINUM_TOXIN", "HIFU", 7),
        ]  # fmt: skip
        self.tables["cooltime_rules"] = [
            {"from_principle_code": f, "to_principle_code": t, "min_interval_days": m}
            for f, t, m in rules
        ]

    def catalog_id(self, name: str) -> str:
        return next(r["id"] for r in self.rows("procedure_catalog") if r["canonical_name"] == name)


class FakeDb:
    def __init__(self, store: FakeStore, user_id: str | None, is_guest: bool = False):
        self.store = store
        self.uid = user_id  # None = 서버 키(RLS 우회)
        self.guest = is_guest
        self.calls: list[tuple[str, str]] = []

    # ---------------------------------------------------------------- RLS 흉내
    def _owner_col(self, table: str) -> str:
        return "id" if table == "profiles" else "user_id"

    def _visible(self, table: str, row: dict) -> bool:
        if self.uid is None or table in REFERENCE:
            return True
        if self.guest and table in MEMBERS_ONLY:
            return False
        return str(row.get(self._owner_col(table))) == self.uid

    def _check_write(self, table: str, row: dict | None, kind: str) -> None:
        if self.uid is None:
            return
        if table in REFERENCE:
            raise _forbidden(f"{table}: 참조 데이터는 사용자가 쓸 수 없음")
        if self.guest and table in MEMBERS_ONLY:
            raise _forbidden(f"{table}: members only")
        allowed = table in OWNER_FULL or (table in INSERT_ONLY and kind == "insert")
        allowed = allowed or (table in UPDATE_COLUMNS and kind == "update")
        if not allowed:
            raise _forbidden(f"{table}: 사용자 {kind} 정책 없음")
        if row is not None and str(row.get(self._owner_col(table))) != self.uid:
            raise _forbidden(f"{table}: with check 위반 (남의 user_id)")

    # ---------------------------------------------------------------- 조회
    def _match(self, table, filters):
        out = []
        for row in self.store.rows(table):
            if not self._visible(table, row):
                continue
            if all(_cmp_ok(row.get(c), op, v) for c, op, v in filters):
                out.append(row)
        return out

    def select(self, table, filters=(), *, columns="*", order=(), limit=None, offset=None):
        self.calls.append(("select", table))
        rows = self._match(table, filters)
        for col, desc in reversed(list(order)):
            rows.sort(key=lambda r, c=col: (r.get(c) is None, _coerce(r.get(c)) or 0), reverse=desc)
        rows = rows[offset or 0 :]
        if limit is not None:
            rows = rows[:limit]
        if columns != "*":
            cols = [c.strip() for c in columns.split(",")]
            rows = [{c: r.get(c) for c in cols} for r in rows]
        return copy.deepcopy(rows)

    def count(self, table, filters=()):
        return len(self._match(table, filters))

    # ---------------------------------------------------------------- 쓰기
    def insert(self, table, rows, *, upsert_on=None):
        self.calls.append(("insert", table))
        rows = rows if isinstance(rows, list) else [rows]
        out = []
        for raw in rows:
            row = {**copy.deepcopy(DEFAULTS.get(table, {})), **_jsonable(raw)}
            if table not in NO_ID:
                row.setdefault("id", str(uuid.uuid4()))
            row.setdefault("created_at", _now())
            row.setdefault("updated_at", row["created_at"])
            if table == "chat_sessions":
                row.setdefault("last_message_at", row["created_at"])
            if table == "diary_checkups":
                row.setdefault("captured_at", row["created_at"])
            self._check_write(table, row, "insert")
            existing = self._find_conflict(table, row)
            if existing is not None:
                if upsert_on:
                    if self.uid is not None and not self._visible(table, existing):
                        raise _forbidden("upsert 대상이 남의 행")
                    existing.update({k: v for k, v in row.items() if k not in ("id", "created_at")})
                    out.append(copy.deepcopy(existing))
                    continue
                raise DbError(409, f"duplicate key on {table}", "23505")
            self.store.rows(table).append(row)
            out.append(copy.deepcopy(row))
        return out

    def _find_conflict(self, table, row):
        for cols in UNIQUE.get(table, []):
            if any(row.get(c) is None for c in cols):
                continue
            for other in self.store.rows(table):
                if all(str(other.get(c)) == str(row.get(c)) for c in cols):
                    return other
        return None

    def update(self, table, values, filters):
        self.calls.append(("update", table))
        values = _jsonable(values)
        targets = self._match(table, filters)
        if self.uid is not None:
            allowed_cols = UPDATE_COLUMNS.get(table, "ALL" if table in OWNER_FULL else set())
            if table in INSERT_ONLY or (allowed_cols != "ALL" and allowed_cols is not None
                                         and not set(values) <= allowed_cols):  # fmt: skip
                raise _forbidden(f"{table}: 컬럼 update 권한 없음 {set(values)}")
            for t in targets:
                self._check_write(table, {**t, **values}, "update")
        for t in targets:
            t.update(values)
            t["updated_at"] = _now()
        return copy.deepcopy(targets)

    def delete(self, table, filters):
        self.calls.append(("delete", table))
        targets = self._match(table, filters)
        if self.uid is not None:
            for t in targets:
                self._check_write(table, t, "delete")
        ids = {id(t) for t in targets}
        self.store.tables[table] = [r for r in self.store.rows(table) if id(r) not in ids]
        # on delete cascade (테스트에 필요한 만큼)
        if table == "diaries":
            gone = {t["id"] for t in targets}
            for child in (
                "diary_procedures",
                "diary_checkpoints",
                "diary_checkups",
                "memory_histories",
            ):
                self.store.tables[child] = [
                    r for r in self.store.rows(child) if r.get("diary_id") not in gone
                ]
        return copy.deepcopy(targets)


class FakeStorage:
    PRIVATE_MEMBER_BUCKETS = {"face-photos", "profile-images"}

    def __init__(self, store: FakeStore, user_id: str | None, is_guest: bool = False):
        self.store = store
        self.uid = user_id
        self.guest = is_guest

    def upload(self, bucket, path, data, content_type):
        if self.uid is not None:
            # 마이그레이션에 사용자 업로드 정책이 없다 → 서버 키로만 업로드 가능
            raise _forbidden("storage: 사용자 업로드 정책 없음")
        if (bucket, path) in self.store.files:
            raise DbError(409, "The resource already exists", "Duplicate")
        self.store.files[(bucket, path)] = data

    def sign(self, bucket, paths, expires_in):
        out = {}
        for p in paths:
            if not p or (bucket, p) not in self.store.files:
                continue
            if self.uid is not None:
                if p.split("/", 1)[0] != self.uid:
                    continue
                if self.guest and bucket in self.PRIVATE_MEMBER_BUCKETS:
                    continue
            out[p] = f"https://storage.test/{bucket}/{p}?token=signed&expires={expires_in}"
        return out

    def remove(self, bucket, paths):
        if self.uid is not None:
            raise _forbidden("storage: 사용자 삭제 정책 없음")
        for p in paths:
            self.store.files.pop((bucket, p), None)


class FakeBackend:
    def __init__(self, store: FakeStore, *, with_admin: bool = True):
        self.store = store
        self.with_admin = with_admin

    def _who(self, token: str) -> tuple[str, bool]:
        claims = jwt.decode(token, options={"verify_signature": False})
        return claims["sub"], bool(claims.get("is_anonymous"))

    def user_db(self, token):
        uid, guest = self._who(token)
        return FakeDb(self.store, uid, guest)

    def user_storage(self, token):
        uid, guest = self._who(token)
        return FakeStorage(self.store, uid, guest)

    def admin_db(self):
        return FakeDb(self.store, None) if self.with_admin else None

    def admin_storage(self):
        return FakeStorage(self.store, None) if self.with_admin else None
