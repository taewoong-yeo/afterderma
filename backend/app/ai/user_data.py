"""회원 기록 읽기 (모두 사용자 토큰 = RLS 적용). 방식 A(전부/요약 넣기)와 방식 B(도구)가 같이 쓴다.

읽는 테이블: profiles, skin_preferences, diaries(+diary_procedures, diary_checkpoints),
memory_histories, schedules. 게스트는 이 테이블들을 RLS 가 막으므로 빈 값을 돌려준다.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

from app.ai.ontology import Ontology, past_events
from app.supa import Db
from app.timeutil import parse_date


@dataclass
class UserData:
    nickname: str | None = None
    skin_concerns: list[str] = field(default_factory=list)
    pain_sensitivity: str | None = None
    recovery_factor: float = 1.0
    active_diaries: list[dict[str, Any]] = field(default_factory=list)
    histories: list[dict[str, Any]] = field(default_factory=list)
    schedules: list[dict[str, Any]] = field(default_factory=list)


def _first(rows: list[dict]) -> dict:
    return rows[0] if rows else {}


def load_diaries(db: Db, user_id: str, status: str | None = None, limit: int = 20) -> list[dict]:
    filters: list = [("user_id", "eq", user_id)]
    if status:
        filters.append(("status", "eq", status))
    diaries = db.select(
        "diaries",
        filters,
        columns="id,title,clinic_name,performed_at,status,total_paid_cost,satisfaction_score,"
        "actual_downtime_days,reaction_tags",
        order=[("performed_at", True)],
        limit=limit,
    )
    if diaries:
        ids = [d["id"] for d in diaries]
        procs = db.select(
            "diary_procedures",
            [("diary_id", "in", ids)],
            columns="diary_id,raw_name,catalog_id,shot_or_volume",
        )
        cps = db.select(
            "diary_checkpoints",
            [("diary_id", "in", ids)],
            columns="diary_id,day_offset,due_date,completed_at",
        )
        for d in diaries:
            d["procedures"] = [p for p in procs if p["diary_id"] == d["id"]]
            d["checkpoints"] = sorted(
                (c for c in cps if c["diary_id"] == d["id"]), key=lambda c: c["day_offset"]
            )
    return diaries


def load_user_data(db: Db, user_id: str, today: date, is_guest: bool = False) -> UserData:
    if is_guest:
        return UserData()
    prof = _first(db.select("profiles", [("id", "eq", user_id)], columns="nickname"))
    prefs = _first(
        db.select(
            "skin_preferences",
            [("user_id", "eq", user_id)],
            columns="skin_concerns,pain_sensitivity,personal_recovery_factor",
        )
    )
    histories = db.select(
        "memory_histories",
        [("user_id", "eq", user_id)],
        columns="id,procedure_raw_name,catalog_id,performed_at,actual_downtime_days,"
        "satisfaction_score,reaction_tags,memo",
        order=[("performed_at", True)],
        limit=50,
    )
    schedules = db.select(
        "schedules",
        [("user_id", "eq", user_id), ("event_date", "gte", str(today))],
        columns="title,event_date,importance,memo",
        order=[("event_date", False)],
        limit=50,
    )
    return UserData(
        nickname=prof.get("nickname"),
        skin_concerns=list(prefs.get("skin_concerns") or []),
        pain_sensitivity=prefs.get("pain_sensitivity"),
        recovery_factor=float(prefs.get("personal_recovery_factor") or 1.0),
        active_diaries=load_diaries(db, user_id, "IN_RECOVERY"),
        histories=histories,
        schedules=schedules,
    )


# ------------------------------------------------------------------ 방식 A: 전부 넣기


def full_dump(ud: UserData, today: date) -> str:
    """DB 에서 읽은 그대로(JSON). 빠뜨리는 정보는 없지만 길고, 모델이 D+n 같은 계산을 직접 해야 한다."""
    data = asdict(ud)
    data["today"] = today.isoformat()
    return json.dumps(data, ensure_ascii=False, default=str, sort_keys=True)


# ------------------------------------------------------------------ 방식 A-small: 요약


def summary(ud: UserData, ont: Ontology, today: date) -> str:
    """계산을 코드가 미리 해 둔 짧은 요약. D+n, 원리, 쿨타임이 풀려 있어 모델이 틀릴 여지가 줄어든다.
    자세한 내용(메모, 지난 반응 태그 등)은 도구(방식 B)로 필요할 때만 꺼내 보게 한다."""
    lines = [f"오늘: {today.isoformat()}"]
    if ud.nickname:
        lines.append(f"닉네임: {ud.nickname}")
    lines.append(
        f"개인 회복 계수: {ud.recovery_factor:.2f} (1.00 = 평균, 높을수록 회복이 느린 편)"
        + (f", 통증 민감도 {ud.pain_sensitivity}" if ud.pain_sensitivity else "")
    )
    if ud.active_diaries:
        lines.append("회복 중 다이어리:")
        for d in ud.active_diaries[:5]:
            n = (today - parse_date(d["performed_at"])).days
            names = []
            for p in d.get("procedures") or []:
                norm = ont.normalize(p["raw_name"])
                names.append(f"{p['raw_name']}({norm.principle_code})" if norm else p["raw_name"])
            lines.append(
                f"- [{d['id']}] {d['title']} @ {d['clinic_name']}, 시술일 {d['performed_at']} "
                f"(오늘 D+{n}), 시술: {', '.join(names) or '-'}"
            )
    else:
        lines.append("회복 중 다이어리: 없음")
    events = past_events(ont.catalog, ud.histories, ud.active_diaries)
    if ud.histories:
        lines.append(f"지난 시술 이력 {len(ud.histories)}건 (최근 5건):")
        for h in ud.histories[:5]:
            norm = ont.normalize(h["procedure_raw_name"])
            code = f"({norm.principle_code})" if norm else ""
            tags = ",".join(h.get("reaction_tags") or [])
            lines.append(
                f"- {h['performed_at']} {h['procedure_raw_name']}{code}"
                + (
                    f" 실제 다운타임 {h['actual_downtime_days']}일"
                    if h.get("actual_downtime_days") is not None
                    else ""
                )
                + (f" 반응:{tags}" if tags else "")
            )
    # 지금 걸려 있는 쿨타임 (같은 원리 반복 간격 기준, 오늘 기준 아직 안 지난 것만)
    active = []
    for ev in events:
        days = ont.catalog.min_interval(ev["principle"], ev["principle"])
        if days is not None and (today - ev["date"]).days < days:
            ready = ev["date"].toordinal() + days
            active.append(
                f"{ev['principle']}({ev['name']}) {date.fromordinal(ready).isoformat()}부터"
            )
    if active:
        lines.append("같은 원리 재시술 가능일: " + "; ".join(dict.fromkeys(active)))
    if ud.schedules:
        lines.append("다가오는 일정:")
        for s in ud.schedules[:5]:
            lines.append(f"- {s['event_date']} {s['title']} (중요도 {s['importance']})")
    return "\n".join(lines)
