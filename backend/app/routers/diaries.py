"""예후 다이어리 (openapi 5-1 ~ 5-5). 회원 전용.

흐름: 다이어리 생성(체크포인트 4개) → 체크포인트마다 사진 촬영/업로드(+mock 판독) → D+28 정산(ROI) → 장기 기억 반영.
"""

import json
import logging
import uuid
from datetime import date, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, File, Form, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.ai.provider import AIProvider, VisionInput, get_provider
from app.auth import CurrentUser, Member
from app.catalog import Catalog
from app.common import SIGNED_URL_TTL, decode_cursor, div_round, encode_cursor, won_short
from app.errors import ApiError, bad_request, not_found, validate
from app.images import clean_image, read_upload
from app.ratelimit import enforce
from app.supa import Db
from app.timeutil import iso, iso_ts, now_kst, parse_date, today_kst

log = logging.getLogger("afterderma")
router = APIRouter(tags=["Diary"])

FACE_BUCKET = "face-photos"
DAY_OFFSETS = (0, 1, 4, 28)
CHECKPOINT_LABELS = {
    0: "D-0 시술 전 기준 촬영",
    1: "D+1 붓기·붉은기 확인 촬영",
    4: "D+4 엠보싱 소실 확인 촬영일",
    28: "D+28 최종 경과 촬영 · 정산",
}
CHECKUP_LIMIT_PER_HOUR = 30
REACTION_TAG = r"^#.{1,20}$"
CONSENT_MESSAGE = "얼굴 사진을 저장하려면 민감정보·얼굴 사진 별도 동의가 필요합니다."

# ------------------------------------------------------------------ 요청 모양


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DiaryProcedureInput(Strict):
    name: str = Field(min_length=1, max_length=50)
    shot_or_volume: str | None = Field(default=None, max_length=30)
    shot_count: int | None = Field(default=None, ge=1)
    price: int | None = Field(default=None, ge=0)


class DiaryFromReport(Strict):
    draft_report_id: uuid.UUID
    performed_at: date
    total_paid_cost: int | None = Field(default=None, ge=0)


class DiaryManual(Strict):
    clinic_name: str = Field(min_length=1, max_length=60)
    title: str | None = Field(default=None, max_length=80)
    performed_at: date
    total_paid_cost: int | None = Field(default=None, ge=0)
    procedures: list[DiaryProcedureInput] = Field(min_length=1, max_length=10)


class AlignmentMeta(BaseModel):
    ghost_guide_on: bool
    landmark_match_score: float = Field(ge=0, le=1)
    yaw_diff_deg: float = Field(ge=-90, le=90)


class SettleRequest(Strict):
    satisfaction_score: int = Field(ge=1, le=5)
    expected_duration_months: int = Field(ge=1, le=24)
    actual_downtime_days: int | None = Field(default=None, ge=0, le=60)
    reaction_tags: list[Annotated[str, Field(pattern=REACTION_TAG)]] = Field(max_length=10)


# ------------------------------------------------------------------ 공용 계산


def day_offset_of(performed_at: date) -> int:
    return max(0, (today_kst() - performed_at).days)


def checkpoint_summary(cp: dict) -> dict:
    return {
        "checkpoint_id": cp["id"],
        "day_offset": cp["day_offset"],
        "due_date": str(cp["due_date"])[:10],
        "label": cp["label"],
        "completed": cp.get("completed_at") is not None,
    }


def get_diary(db: Db, user: CurrentUser, diary_id: uuid.UUID | str) -> dict:
    rows = db.select("diaries", [("id", "eq", str(diary_id)), ("user_id", "eq", user.id)])
    if not rows:
        raise not_found("다이어리를 찾을 수 없습니다.")
    return rows[0]


def has_face_consent(db: Db, user_id: str) -> bool:
    """FACE_PHOTO 와 SENSITIVE_HEALTH 의 "가장 최근" 기록이 둘 다 동의(granted)여야 한다."""
    rows = db.select(
        "user_consents",
        [("user_id", "eq", user_id), ("consent_type", "in", ["FACE_PHOTO", "SENSITIVE_HEALTH"])],
        columns="consent_type,granted,created_at",
        order=[("created_at", True)],
        limit=50,
    )
    latest: dict[str, bool] = {}
    for r in rows:
        latest.setdefault(r["consent_type"], bool(r["granted"]))
    return latest.get("FACE_PHOTO") is True and latest.get("SENSITIVE_HEALTH") is True


def value_summary(diary: dict) -> str | None:
    if diary["status"] != "SETTLED":
        return None
    if diary.get("monthly_cost") is not None:
        return f"월 {won_short(int(diary['monthly_cost']))}"
    return "정산 완료"


def cost_per_shot(diary: dict, procedures: list[dict]) -> int | None:
    """샷 수를 아는 경우만 계산한다.

    1) 모든 시술에 샷 수가 있고 총 결제액이 있으면: 총 결제액 ÷ 총 샷 수
    2) 아니면 샷 수와 가격이 둘 다 있는 시술만 모아서: 그 가격 합 ÷ 그 샷 수 합
    """
    shots = [p for p in procedures if p.get("shot_count")]
    if not shots:
        return None
    total_paid = diary.get("total_paid_cost")
    if total_paid is not None and len(shots) == len(procedures):
        return div_round(int(total_paid), sum(int(p["shot_count"]) for p in shots))
    priced = [p for p in shots if p.get("price") is not None]
    if not priced:
        return None
    return div_round(
        sum(int(p["price"]) for p in priced), sum(int(p["shot_count"]) for p in priced)
    )


def monthly_cost(total_paid_cost: int | None, months: int) -> int | None:
    if total_paid_cost is None:
        return None
    return div_round(int(total_paid_cost), months)


def _principles_of(procs: list[dict], catalog: Catalog) -> set[str]:
    codes = set()
    for p in procs:
        item = catalog.by_id(p.get("catalog_id"))
        if item:
            codes.add(item["principle_code"])
    return codes


def efficiency_summary(
    db: Db, user: CurrentUser, diary: dict, procs: list[dict], catalog: Catalog
) -> str:
    """같은 원리의 지난 정산 다이어리와 월 비용을 비교한 한 줄."""
    current = diary.get("monthly_cost")
    if current is None:
        return "결제 금액을 입력하면 월 비용을 계산해 드려요."
    mine = _principles_of(procs, catalog)
    previous = db.select(
        "diaries",
        [
            ("user_id", "eq", user.id),
            ("status", "eq", "SETTLED"),
            ("id", "neq", diary["id"]),
            ("monthly_cost", "not.is", None),
            ("performed_at", "lte", str(diary["performed_at"])[:10]),
        ],
        columns="id,title,monthly_cost,performed_at",
        order=[("performed_at", True)],
        limit=20,
    )
    if previous and mine:
        prev_procs = db.select(
            "diary_procedures",
            [("diary_id", "in", [d["id"] for d in previous])],
            columns="diary_id,catalog_id",
        )
        for prev in previous:
            ps = [p for p in prev_procs if p["diary_id"] == prev["id"]]
            if mine & _principles_of(ps, catalog) and prev["monthly_cost"]:
                diff = (int(current) - int(prev["monthly_cost"])) * 100 / int(prev["monthly_cost"])
                pct = abs(round(diff))
                if pct == 0:
                    return f"지난 {prev['title']} 와 월 비용이 비슷해요"
                word = "낮음" if diff < 0 else "높음"
                return f"지난 {prev['title']} 대비 월 비용 {pct}% {word}"
    months = diary.get("expected_duration_months")
    return f"월 {won_short(int(current))} 꼴 (기대 유지 {months}개월 기준)"


def recovery_factor(db: Db, user: CurrentUser, catalog: Catalog) -> float | None:
    """개인 회복 계수 = 평균(실제 다운타임 ÷ 원리별 평균 다운타임). 1.00 = 평균, 클수록 느림."""
    rows = db.select(
        "memory_histories",
        [("user_id", "eq", user.id), ("actual_downtime_days", "not.is", None)],
        columns="catalog_id,actual_downtime_days",
    )
    ratios = []
    for r in rows:
        item = catalog.by_id(r.get("catalog_id"))
        p = catalog.principle(item["principle_code"]) if item else None
        if not p:
            continue
        avg = (int(p["downtime_days_min"]) + int(p["downtime_days_max"])) / 2
        if avg > 0:
            ratios.append(int(r["actual_downtime_days"]) / avg)
    if not ratios:
        return None
    return round(min(3.0, max(0.3, sum(ratios) / len(ratios))), 2)


def stored_recovery_factor(db: Db, user: CurrentUser) -> float:
    rows = db.select(
        "skin_preferences", [("user_id", "eq", user.id)], columns="personal_recovery_factor"
    )
    return float(rows[0]["personal_recovery_factor"]) if rows else 1.0


def settlement_of(
    db: Db, user: CurrentUser, diary: dict, procs: list[dict], catalog: Catalog
) -> dict | None:
    if diary["status"] != "SETTLED":
        return None
    history = db.select("memory_histories", [("diary_id", "eq", diary["id"])], columns="id")
    return {
        "diary_id": diary["id"],
        "settled_at": iso_ts(diary["settled_at"]),
        "monthly_cost": diary.get("monthly_cost"),
        "cost_per_shot": cost_per_shot(diary, procs),
        "efficiency_summary": efficiency_summary(db, user, diary, procs, catalog),
        "memory_synced": bool(history),
        "history_id": history[0]["id"] if history else None,
        "personal_recovery_factor": stored_recovery_factor(db, user),
    }


def _latest_by(rows: list[dict], key: str) -> dict[Any, dict]:
    """captured_at 내림차순으로 정렬된 rows 에서 key 별 첫 행(=최신)만."""
    out: dict[Any, dict] = {}
    for r in rows:
        out.setdefault(r[key], r)
    return out


def checkup_view(
    checkup: dict,
    verdict: dict | None,
    urls: dict[str, str],
    d0_path: str | None,
) -> dict:
    return {
        "checkup_id": checkup["id"],
        "checkpoint_id": checkup["checkpoint_id"],
        "day_offset": checkup["day_offset"],
        "captured_at": iso_ts(checkup["captured_at"]),
        "photo_purged": checkup.get("photo_purged_at") is not None,
        "images": {
            "d0_base_url": urls.get(d0_path) if d0_path else None,
            "current_url": urls.get(checkup["image_path"]) if checkup.get("image_path") else None,
            "ghost_contour_svg_url": urls.get(checkup["contour_svg_path"])
            if checkup.get("contour_svg_path")
            else None,
        },
        "vision_verdict": _verdict_view(verdict),
    }


def _verdict_view(v: dict | None) -> dict | None:
    if not v:
        return None
    keys = (
        "confidence",
        "match_rate_percent",
        "redness_relief_percent",
        "embossing_status",
        "care_precaution",
        "model_version",
    )
    return {k: v.get(k) for k in keys}


def _verdicts(db: Db, checkup_ids: list[str]) -> dict[str, dict]:
    if not checkup_ids:
        return {}
    rows = db.select("vision_verdicts", [("checkup_id", "in", checkup_ids)])
    return {r["checkup_id"]: r for r in rows}


# ------------------------------------------------------------------ 5-1 목록


@router.get("/diaries")
def list_diaries(
    user: Member,
    status: Literal["ALL", "IN_RECOVERY", "SETTLED"] = "ALL",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: str | None = None,
):
    db = user.db
    offset = decode_cursor(cursor)
    statuses = db.select("diaries", [("user_id", "eq", user.id)], columns="status")
    counts = {
        "ALL": len(statuses),
        "IN_RECOVERY": sum(1 for s in statuses if s["status"] == "IN_RECOVERY"),
        "SETTLED": sum(1 for s in statuses if s["status"] == "SETTLED"),
    }

    filters = [("user_id", "eq", user.id)]
    if status != "ALL":
        filters.append(("status", "eq", status))
    rows = db.select(
        "diaries",
        filters,
        order=[("performed_at", True), ("created_at", True)],
        limit=limit + 1,
        offset=offset,
    )
    has_more = len(rows) > limit
    rows = rows[:limit]

    ids = [d["id"] for d in rows]
    checkups = (
        db.select(
            "diary_checkups",
            [("diary_id", "in", ids), ("image_path", "not.is", None)],
            columns="id,diary_id,day_offset,image_path,captured_at",
            order=[("captured_at", True)],
        )
        if ids
        else []
    )
    latest = _latest_by(checkups, "diary_id")
    d0 = _latest_by([c for c in checkups if c["day_offset"] == 0], "diary_id")
    verdicts = _verdicts(db, [c["id"] for c in latest.values()])
    urls = user.storage.sign(
        FACE_BUCKET,
        [c["image_path"] for c in [*latest.values(), *d0.values()]],
        SIGNED_URL_TTL,
    )

    items = []
    for d in rows:
        lc, dc = latest.get(d["id"]), d0.get(d["id"])
        verdict = verdicts.get(lc["id"]) if lc else None
        items.append(
            {
                "diary_id": d["id"],
                "title": d["title"],
                "clinic_name": d["clinic_name"],
                "performed_at": str(d["performed_at"])[:10],
                "status": d["status"],
                "day_offset": day_offset_of(parse_date(d["performed_at"])),
                "thumbnails": {
                    "d0_url": urls.get(dc["image_path"]) if dc else None,
                    "latest_url": urls.get(lc["image_path"]) if lc else None,
                },
                "latest_redness_relief_percent": verdict.get("redness_relief_percent")
                if verdict
                else None,
                "value_summary": value_summary(d),
            }
        )
    return {
        "counts": counts,
        "items": items,
        "next_cursor": encode_cursor(offset + limit) if has_more else None,
    }


# ------------------------------------------------------------------ 5-2 생성


def _procedures_from_report(report: dict) -> list[dict]:
    payload = report.get("payload") or {}
    meta = payload.get("_meta") or {}
    if meta.get("procedures"):
        return [
            {k: p.get(k) for k in ("name", "shot_or_volume", "shot_count", "price")}
            for p in meta["procedures"]
        ]
    layers = payload.get("layer_distribution") or {}
    names = [i["name"] for key in ("epidermis", "dermis", "smas") for i in layers.get(key) or []]
    return [{"name": n[:50]} for n in names]


@router.post("/diaries", status_code=201)
def create_diary(user: Member, payload: Annotated[dict[str, Any], Body()]):
    # 요청은 두 모양 중 하나(oneOf). draft_report_id 가 있으면 리포트 연동, 없으면 직접 입력으로 본다.
    # pydantic Union 에 맡기면 오류 위치에 모델 이름이 섞여 나와서, 직접 골라 검증한다.
    body = validate(DiaryFromReport if "draft_report_id" in payload else DiaryManual, payload)
    db = user.db
    today = today_kst()
    if body.performed_at > today + timedelta(days=90) or body.performed_at < today - timedelta(
        days=3650
    ):
        raise bad_request("시술일은 10년 전부터 90일 뒤까지만 입력할 수 있어요.", "performed_at")

    if isinstance(body, DiaryFromReport):
        reports = db.select(
            "quote_reports", [("id", "eq", str(body.draft_report_id)), ("user_id", "eq", user.id)]
        )
        if not reports:
            raise not_found("견적 리포트를 찾을 수 없습니다.")
        report = reports[0]
        procedures = _procedures_from_report(report)
        if not procedures:
            raise bad_request(
                "리포트에 시술 항목이 없어 다이어리를 만들 수 없습니다.", "draft_report_id"
            )
        clinic_name = (report.get("payload") or {}).get("clinic_env", {}).get("clinic_name")
        clinic_name = (clinic_name or report.get("clinic_name") or "병원 미입력")[:60]
        title = " + ".join(p["name"] for p in procedures)
        total_paid = (
            body.total_paid_cost if body.total_paid_cost is not None else report.get("quoted_price")
        )
        source_report_id = report["id"]
    else:
        procedures = [p.model_dump() for p in body.procedures]
        clinic_name = body.clinic_name.strip()
        title = (body.title or "").strip() or " + ".join(p["name"] for p in procedures)
        total_paid = body.total_paid_cost
        source_report_id = None
    title = title[:80]

    catalog = Catalog.load(db)
    diary = db.insert(
        "diaries",
        {
            "user_id": user.id,
            "source_report_id": source_report_id,
            "clinic_name": clinic_name,
            "title": title,
            "performed_at": body.performed_at,
            "total_paid_cost": total_paid,
        },
    )[0]
    try:
        db.insert(
            "diary_procedures",
            [
                {
                    "diary_id": diary["id"],
                    "user_id": user.id,
                    "catalog_id": (catalog.match(p["name"]) or {}).get("id"),
                    "raw_name": p["name"],
                    "shot_or_volume": p.get("shot_or_volume"),
                    "shot_count": p.get("shot_count"),
                    "price": p.get("price"),
                }
                for p in procedures
            ],
        )
        checkpoints = db.insert(
            "diary_checkpoints",
            [
                {
                    "diary_id": diary["id"],
                    "user_id": user.id,
                    "day_offset": off,
                    "due_date": body.performed_at + timedelta(days=off),
                    "label": CHECKPOINT_LABELS[off],
                }
                for off in DAY_OFFSETS
            ],
        )
    except Exception:
        # PostgREST 는 여러 테이블을 한 트랜잭션으로 묶지 못한다. 중간에 실패하면 만든 다이어리를 지워
        # (자식 행은 on delete cascade) 반쪽짜리 다이어리가 남지 않게 한다.
        db.delete("diaries", [("id", "eq", diary["id"])])
        raise
    checkpoints.sort(key=lambda c: c["day_offset"])
    return {"diary_id": diary["id"], "checkpoints": [checkpoint_summary(c) for c in checkpoints]}


# ------------------------------------------------------------------ 5-3 상세


@router.get("/diaries/{diary_id}")
def get_diary_detail(diary_id: uuid.UUID, user: Member):
    db = user.db
    diary = get_diary(db, user, diary_id)
    did = diary["id"]
    procs = db.select("diary_procedures", [("diary_id", "eq", did)], order=[("created_at", False)])
    checkpoints = db.select(
        "diary_checkpoints", [("diary_id", "eq", did)], order=[("day_offset", False)]
    )
    checkups = db.select("diary_checkups", [("diary_id", "eq", did)], order=[("captured_at", True)])
    latest = _latest_by(checkups, "checkpoint_id")
    verdicts = _verdicts(db, [c["id"] for c in latest.values()])
    d0 = next((c for c in checkups if c["day_offset"] == 0 and c.get("image_path")), None)
    d0_path = d0["image_path"] if d0 else None
    urls = user.storage.sign(
        FACE_BUCKET,
        [c["image_path"] for c in latest.values() if c.get("image_path")]
        + ([d0_path] if d0_path else []),
        SIGNED_URL_TTL,
    )
    catalog = Catalog.load(db)

    procedures = []
    for p in procs:
        item = catalog.by_id(p.get("catalog_id"))
        procedures.append(
            {
                "name": p["raw_name"],
                "catalog_name": item["canonical_name"] if item else None,
                "principle_code": item["principle_code"] if item else None,
                "shot_or_volume": p.get("shot_or_volume"),
                "price": p.get("price"),
            }
        )

    cps = []
    for cp in checkpoints:
        c = latest.get(cp["id"])
        cps.append(
            {
                **checkpoint_summary(cp),
                "latest_checkup": checkup_view(c, verdicts.get(c["id"]), urls, d0_path)
                if c
                else None,
            }
        )

    return {
        "diary_id": did,
        "title": diary["title"],
        "clinic_name": diary["clinic_name"],
        "performed_at": str(diary["performed_at"])[:10],
        "status": diary["status"],
        "day_offset": day_offset_of(parse_date(diary["performed_at"])),
        "total_paid_cost": diary.get("total_paid_cost"),
        "source_report_id": diary.get("source_report_id"),
        "procedures": procedures,
        "checkpoints": cps,
        "settlement": settlement_of(db, user, diary, procs, catalog),
    }


# ------------------------------------------------------------------ 5-4 경과 사진


def _parse_alignment(raw: str | None, day_offset: int) -> dict | None:
    if raw is None or raw == "":
        if day_offset > 0:
            raise bad_request("D+1 이후 촬영에는 alignment_meta 가 필요합니다.", "alignment_meta")
        return None
    try:
        return AlignmentMeta.model_validate(json.loads(raw)).model_dump()
    except (ValueError, ValidationError) as exc:
        raise bad_request("alignment_meta 는 올바른 JSON 이어야 합니다.", "alignment_meta") from exc


@router.post("/diaries/{diary_id}/checkups", status_code=201)
def create_checkup(
    diary_id: uuid.UUID,
    user: Member,
    image: Annotated[UploadFile, File()],
    day_offset: Annotated[int, Form()],
    provider: Annotated[AIProvider, Depends(get_provider)],
    alignment_meta: Annotated[str | None, Form()] = None,
):
    if day_offset not in DAY_OFFSETS:
        raise bad_request("day_offset 은 0, 1, 4, 28 중 하나여야 합니다.", "day_offset")
    db = user.db
    # 순서: 동의 → 다이어리 존재 → 정산 여부 → 한도 → 파일 검사 (싼 검사부터, 파일은 마지막에 읽는다)
    if not has_face_consent(db, user.id):
        raise ApiError(403, "CONSENT_REQUIRED", CONSENT_MESSAGE)
    diary = get_diary(db, user, diary_id)
    if diary["status"] == "SETTLED":
        raise ApiError(
            409, "DIARY_ALREADY_SETTLED", "이미 정산된 다이어리에는 사진을 추가할 수 없어요."
        )
    enforce(
        db,
        "diary_checkups",
        user_id=user.id,
        limit=CHECKUP_LIMIT_PER_HOUR,
        window=timedelta(hours=1),
        message="사진은 1시간에 30장까지 올릴 수 있어요. 잠시 후 다시 시도해 주세요.",
    )
    alignment = _parse_alignment(alignment_meta, day_offset)
    raw = read_upload(image, "image")
    clean = clean_image(raw, "image")

    checkpoint = db.select(
        "diary_checkpoints", [("diary_id", "eq", diary["id"]), ("day_offset", "eq", day_offset)]
    )
    if not checkpoint:
        raise not_found("체크포인트를 찾을 수 없습니다.")
    checkpoint = checkpoint[0]

    checkup_id = str(uuid.uuid4())
    # 경로 첫 폴더 = 본인 user id. Storage 정책이 이 폴더 이름으로 소유자를 확인한다.
    path = f"{user.id}/{diary['id']}/{checkup_id}.webp"
    admin_db, admin_storage = user.admin_db(), user.admin_storage()
    admin_storage.upload(FACE_BUCKET, path, clean.data, clean.content_type)

    captured_at = now_kst()
    try:
        checkup = db.insert(
            "diary_checkups",
            {
                "id": checkup_id,
                "checkpoint_id": checkpoint["id"],
                "diary_id": diary["id"],
                "user_id": user.id,
                "day_offset": day_offset,
                "image_path": path,
                "alignment_meta": alignment,
                "captured_at": captured_at,
            },
        )[0]
    except Exception:
        admin_storage.remove(FACE_BUCKET, [path])  # DB 저장이 실패하면 고아 파일을 지운다
        raise

    procs = db.select("diary_procedures", [("diary_id", "eq", diary["id"])], columns="catalog_id")
    catalog = Catalog.load(db)
    principles = [
        catalog.principle(item["principle_code"])
        for item in (catalog.by_id(p.get("catalog_id")) for p in procs)
        if item
    ]
    verdict = provider.judge_checkup(
        VisionInput(
            day_offset=day_offset,
            alignment=alignment,
            principles=[p for p in principles if p],
            image_width=clean.width,
            image_height=clean.height,
        )
    )
    # 판독 결과는 "AI 가 쓴 값" 이라 사용자가 고칠 수 없게 서버 키로만 저장한다 (RLS 에 사용자 쓰기 정책 없음).
    admin_db.insert("vision_verdicts", {"checkup_id": checkup_id, "user_id": user.id, **verdict})
    if checkpoint.get("completed_at") is None:
        db.update(
            "diary_checkpoints", {"completed_at": captured_at}, [("id", "eq", checkpoint["id"])]
        )

    d0 = db.select(
        "diary_checkups",
        [("diary_id", "eq", diary["id"]), ("day_offset", "eq", 0), ("image_path", "not.is", None)],
        columns="image_path",
        order=[("captured_at", True)],
        limit=1,
    )
    d0_path = d0[0]["image_path"] if d0 else None
    urls = user.storage.sign(FACE_BUCKET, [path] + ([d0_path] if d0_path else []), SIGNED_URL_TTL)
    return checkup_view(checkup, verdict, urls, d0_path)


# ------------------------------------------------------------------ 5-5 정산


@router.post("/diaries/{diary_id}/settle")
def settle_diary(diary_id: uuid.UUID, user: Member, body: SettleRequest):
    db = user.db
    diary = get_diary(db, user, diary_id)
    if diary["status"] == "SETTLED":
        raise ApiError(409, "DIARY_ALREADY_SETTLED", "이미 정산된 다이어리입니다.")
    procs = db.select(
        "diary_procedures", [("diary_id", "eq", diary["id"])], order=[("created_at", False)]
    )
    settled_at = now_kst()
    monthly = monthly_cost(diary.get("total_paid_cost"), body.expected_duration_months)
    updated = db.update(
        "diaries",
        {
            "status": "SETTLED",
            "settled_at": settled_at,
            "satisfaction_score": body.satisfaction_score,
            "expected_duration_months": body.expected_duration_months,
            "actual_downtime_days": body.actual_downtime_days,
            "reaction_tags": body.reaction_tags,
            "monthly_cost": monthly,
        },
        # status 조건을 함께 걸어 두 번 동시에 눌러도 한 번만 정산된다.
        [("id", "eq", diary["id"]), ("status", "eq", "IN_RECOVERY")],
    )
    if not updated:
        raise ApiError(409, "DIARY_ALREADY_SETTLED", "이미 정산된 다이어리입니다.")
    diary = updated[0]

    catalog = Catalog.load(db)
    first = procs[0] if procs else {}
    history = db.insert(
        "memory_histories",
        {
            "user_id": user.id,
            "source": "DIARY",
            "diary_id": diary["id"],
            "procedure_raw_name": (first.get("raw_name") or diary["title"])[:50],
            "catalog_id": first.get("catalog_id"),
            "performed_at": str(diary["performed_at"])[:10],
            "shot_or_volume": first.get("shot_or_volume"),
            "cost": diary.get("total_paid_cost"),
            "actual_downtime_days": body.actual_downtime_days,
            "satisfaction_score": body.satisfaction_score,
            "reaction_tags": body.reaction_tags,
        },
        upsert_on="diary_id",
    )[0]

    factor = recovery_factor(db, user, catalog)
    if factor is not None:
        admin = user.backend.admin_db()
        if admin is not None:
            # personal_recovery_factor 는 사용자에게 update 권한이 없는 컬럼이라 서버 키로 갱신한다.
            admin.update(
                "skin_preferences",
                {"personal_recovery_factor": factor},
                [("user_id", "eq", user.id)],
            )
        else:
            log.warning("SUPABASE_SECRET_KEY 가 없어 회복 계수를 저장하지 못했습니다.")
    else:
        factor = stored_recovery_factor(db, user)

    return {
        "diary_id": diary["id"],
        "settled_at": iso(settled_at),
        "monthly_cost": monthly,
        "cost_per_shot": cost_per_shot(diary, procs),
        "efficiency_summary": efficiency_summary(db, user, diary, procs, catalog),
        "memory_synced": True,
        "history_id": history["id"],
        "personal_recovery_factor": factor,
    }
