"""로그인 상태(1-3)와 동의 기록 API."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.auth import CurrentUser, User
from app.common import SIGNED_URL_TTL
from app.routers.diaries import day_offset_of
from app.timeutil import iso_ts, parse_date, today_kst

router = APIRouter()

ConsentType = Literal[
    "TERMS", "PRIVACY", "SENSITIVE_HEALTH", "FACE_PHOTO", "AICC_CONTACT", "MARKETING"
]


# ------------------------------------------------------------------ 1-3 GET /auth/me


def _active_diary_banner(user: CurrentUser) -> dict | None:
    db = user.db
    diaries = db.select(
        "diaries",
        [("user_id", "eq", user.id), ("status", "eq", "IN_RECOVERY")],
        columns="id,clinic_name,title,performed_at",
        order=[("performed_at", True), ("created_at", True)],
        limit=1,
    )
    if not diaries:
        return None
    d = diaries[0]
    checkpoints = db.select(
        "diary_checkpoints",
        [("diary_id", "eq", d["id"])],
        columns="day_offset,due_date,label,completed_at",
        order=[("day_offset", False)],
    )
    today = today_kst()
    pending = [c for c in checkpoints if c.get("completed_at") is None]
    due = [c for c in pending if parse_date(c["due_date"]) <= today]
    upcoming = [c for c in pending if parse_date(c["due_date"]) > today]
    # 밀린 촬영이 있으면 그것을, 없으면 다음 촬영 예정을 보여 준다.
    target = due[-1] if due else (upcoming[0] if upcoming else None)
    return {
        "diary_id": d["id"],
        "clinic_name": d["clinic_name"],
        "title": d["title"],
        "day_offset": day_offset_of(parse_date(d["performed_at"])),
        "today_checkpoint_due": bool(due),
        "checkpoint_label": target["label"] if target else None,
    }


def _recent_quote_summary(user: CurrentUser) -> dict | None:
    rows = user.db.select(
        "quote_reports",
        [("user_id", "eq", user.id)],
        columns="id,clinic_name,summary",
        order=[("created_at", True)],
        limit=1,
    )
    if not rows:
        return None
    r = rows[0]
    return {
        "report_id": r["id"],
        "clinic_name": r.get("clinic_name"),
        "summary": r.get("summary") or "",
    }


@router.get("/auth/me", tags=["Auth"])
def get_me(user: User):
    if user.is_guest:
        # 게스트는 개인화 필드가 없다 (openapi Me 예시 guest).
        return {
            "user_id": user.id,
            "user_type": "GUEST",
            "nickname": None,
            "profile_image_url": None,
            "is_onboarded": False,
            "unread_notification_count": 0,
            "active_diary_banner": None,
            "recent_quote_summary": None,
        }

    db = user.db
    profile = db.select(
        "profiles", [("id", "eq", user.id)], columns="nickname,profile_image_path,onboarded_at"
    )
    profile = profile[0] if profile else {}
    image_path = profile.get("profile_image_path")
    image_url = (
        user.storage.sign("profile-images", [image_path], SIGNED_URL_TTL).get(image_path)
        if image_path
        else None
    )
    meta = user.claims.get("user_metadata") or {}
    nickname = (
        profile.get("nickname") or meta.get("name") or meta.get("full_name") or meta.get("nickname")
    )
    return {
        "user_id": user.id,
        "user_type": "MEMBER",
        "nickname": (nickname or None) and str(nickname)[:20],
        "profile_image_url": image_url,
        "is_onboarded": profile.get("onboarded_at") is not None,
        "unread_notification_count": db.count(
            "notifications", [("user_id", "eq", user.id), ("read_at", "is", None)]
        ),
        "active_diary_banner": _active_diary_banner(user),
        "recent_quote_summary": _recent_quote_summary(user),
    }


# ------------------------------------------------------------------ 동의 GET/POST /users/me/consents


class ConsentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    consent_type: ConsentType
    policy_version: str = Field(min_length=1, max_length=20)
    granted: bool


def _consent_view(row: dict) -> dict:
    return {
        "consent_type": row["consent_type"],
        "policy_version": row["policy_version"],
        "granted": bool(row["granted"]),
        "recorded_at": iso_ts(row["created_at"]),
    }


@router.get("/users/me/consents", tags=["MyPage"])
def list_consents(user: User):
    rows = user.db.select(
        "user_consents",
        [("user_id", "eq", user.id)],
        order=[("created_at", True)],
        limit=200,
    )
    latest: dict[str, dict] = {}
    for r in rows:  # 최신순이므로 유형별 첫 행이 현재 상태
        latest.setdefault(r["consent_type"], r)
    return {"items": [_consent_view(r) for r in latest.values()]}


@router.post("/users/me/consents", tags=["MyPage"], status_code=201)
def record_consent(user: User, body: ConsentInput):
    # 기록은 고치거나 지우지 않고 쌓기만 한다. 철회도 granted=false 행을 새로 추가한다.
    row = user.db.insert(
        "user_consents",
        {
            "user_id": user.id,
            "consent_type": body.consent_type,
            "policy_version": body.policy_version,
            "granted": body.granted,
        },
    )[0]
    return _consent_view(row)
