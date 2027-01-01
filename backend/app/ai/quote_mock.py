"""견적 검증 채팅의 mock 두뇌 (LLM 없이 규칙으로).

한 턴의 일:
1. 사용자 문장(+ 견적서 OCR)에서 슬롯을 뽑는다: 시술 항목, 병원 이름, 견적가, 시술 예정일
2. 빠진 슬롯이 있으면 역질문(slot_elicitation)으로 끝낸다
3. 다 모이면 리포트를 만든다
   - 층 분포: procedure_catalog → procedure_principles.skin_layer / typical_depth_mm
   - 장기 기억 경고: 사용자의 실제 memory_histories 와 같은 원리인지
   - 쿨타임 위반: cooltime_rules 와 지난 시술일(이력 + 회복 중 다이어리)
   - 다운타임 충돌: 실제 schedules 와 원리별 다운타임
   - 가격 비교는 MVP 에서 제거 (verdict UNKNOWN), 병원 환경 태그도 제거 (빈 배열)

같은 입력이면 항상 같은 결과다 (테스트, 화면 확인이 쉬움).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from app.ai.guardrail import DISCLAIMER, GUARD_REPLY, is_forbidden_ask, sanitize
from app.catalog import Catalog
from app.common import won_short
from app.timeutil import parse_date

SKIP = "__SKIP__"
LAYER_KEYS = {"EPIDERMIS": "epidermis", "DERMIS": "dermis", "SMAS": "smas"}
LAYER_NAMES = {"epidermis": "표피", "dermis": "진피", "smas": "SMAS(근막)"}
HIGH_BUFFER_DAYS = 2  # decisions.md D-7: 중요한 일정은 회복 종료일 + 2일까지 주의

# 견적서 OCR mock: 실제 글자 인식 없이, 사진마다 정해진 예시 견적 중 하나를 "읽은" 것으로 한다.
SAMPLE_QUOTES = [
    "강남 A의원 견적서\n울쎄라 300샷 1,200,000원\n쥬베룩 볼륨 2바이알 600,000원\n합계 1,800,000원",
    "청담 B클리닉 견적서\n올리지오 300샷 450,000원\n리쥬란 힐러 2cc 300,000원\n합계 750,000원",
    "신사 C피부과 견적서\n슈링크 유니버스 400샷 250,000원\n스킨보톡스 100유닛 200,000원\n합계 450,000원",
]

_UNIT = r"(샷|shot|cc|CC|씨씨|유닛|unit|U|바이알|vial|회|줄)"
_CLINIC_SUFFIX = r"(?:의원|클리닉|피부과|병원|성형외과|센터)"
# "강남 A의원" 처럼 지역 + 영문 이니셜인 이름은 지역까지, 나머지는 한 단어로 잡는다
_CLINIC = re.compile(
    rf"((?:[가-힣]{{2,3}}\s)?[A-Z][A-Za-z0-9]{{0,10}}\s?{_CLINIC_SUFFIX}|[가-힣A-Za-z0-9]{{1,20}}\s?{_CLINIC_SUFFIX})"
)
_MAN = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*만\s*원?")
_WON = re.compile(r"(\d{1,3}(?:,\d{3})+|\d{4,})\s*원")
_ISO_DATE = re.compile(r"(20\d\d)-(\d{1,2})-(\d{1,2})")
_MD_DATE = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일")


@dataclass
class Slots:
    procedures: list[dict[str, Any]] = field(default_factory=list)
    clinic_name: str | None = None
    quoted_price: int | None = None
    planned_date: str | None = None
    skipped: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict | None) -> Slots:
        d = d or {}
        return cls(
            procedures=list(d.get("procedures") or []),
            clinic_name=d.get("clinic_name"),
            quoted_price=d.get("quoted_price"),
            planned_date=d.get("planned_date"),
            skipped=list(d.get("skipped") or []),
        )

    def to_dict(self) -> dict:
        return {
            "procedures": self.procedures,
            "clinic_name": self.clinic_name,
            "quoted_price": self.quoted_price,
            "planned_date": self.planned_date,
            "skipped": self.skipped,
        }


@dataclass
class QuoteContext:
    message: str
    quick_reply_value: str | None
    asked_slot: str | None  # 직전 턴에 물어본 슬롯 (답을 해석할 때 씀)
    slots: Slots
    ocr_text: str | None
    planned_date: date | None  # 요청의 planned_procedure_date
    today: date
    catalog: Catalog
    is_guest: bool
    # 회원만 채운다 (게스트는 장기 기억/일정이 없음)
    histories: list[dict] = field(default_factory=list)  # memory_histories 행
    recent_diaries: list[dict] = field(default_factory=list)  # 회복 중 다이어리 + procedures
    schedules: list[dict] = field(default_factory=list)
    recovery_factor: float = 1.0
    # LLM 공급자(ClaudeProvider)용: 사용자 토큰 DB(도구 실행, RLS 적용), 같은 세션의 지난 대화
    db: Any = None
    user_id: str | None = None
    history: list[dict] = field(
        default_factory=list
    )  # [{"role": "user"|"assistant", "content": str}]


@dataclass
class ChatTurn:
    steps: list[tuple[str, str]]
    text: str
    slots: Slots
    slot_elicitation: dict | None = None
    report: dict | None = None  # report_id/session_id/created_at 를 뺀 QuoteReport + _meta
    summary: str | None = None
    # LLM 공급자만 채운다. text_stream 이 있으면 라우터가 이것을 흘려보내고, 다 읽은 뒤 text 가 채워진다.
    text_stream: Iterator[str] | None = None
    # 확인 카드(행동 도구의 초안). 사용자가 확인해야 저장된다.
    pending_actions: list[dict] = field(default_factory=list)
    ai_meta: dict | None = None  # 모델, 전략, 토큰 사용량 (비용 추적)


# ------------------------------------------------------------------ 슬롯 뽑기


def parse_price(text: str) -> int | None:
    total_match = re.search(
        r"(합계|총액|총|전체)\s*:?\s*(\d[\d,.]*\s*만\s*원?|\d[\d,]*\s*원)", text
    )
    if total_match:
        return parse_price(total_match.group(2))
    values = [int(float(m.group(1).replace(",", "")) * 10000) for m in _MAN.finditer(text)]
    stripped = _MAN.sub(" ", text)
    values += [int(m.group(1).replace(",", "")) for m in _WON.finditer(stripped)]
    return sum(values) if values else None


def _price_mentions(text: str) -> int:
    return len(_MAN.findall(text)) + len(_WON.findall(_MAN.sub(" ", text)))


def parse_procedures(text: str, catalog: Catalog) -> list[dict[str, Any]]:
    found = catalog.find_all(text)
    # 금액이 하나뿐이면(보통 합계) 시술마다 나눠 붙이지 않는다. 시술이 하나면 그 금액이 곧 그 시술 가격.
    per_item_price = _price_mentions(text) >= 2 or len(found) == 1
    out = []
    for i, (pos, item) in enumerate(found):
        end = found[i + 1][0] if i + 1 < len(found) else len(text)
        segment = text[pos:end]
        qty = re.search(r"(\d[\d,]*)\s*" + _UNIT, segment)
        shot_or_volume = f"{qty.group(1)}{qty.group(2)}" if qty else None
        shot_count = (
            int(qty.group(1).replace(",", "")) if qty and qty.group(2) in ("샷", "shot") else None
        )
        line = segment.split("\n")[0]
        has_price = per_item_price and "원" in line and not re.search(r"합계|총", line)
        price = parse_price(line) if has_price else None
        name = item["canonical_name"] + (f" {shot_or_volume}" if shot_or_volume else "")
        out.append(
            {
                "name": name[:50],
                "catalog_id": item["id"],
                "principle_code": item["principle_code"],
                "shot_or_volume": shot_or_volume,
                "shot_count": shot_count,
                "price": price,
            }
        )
    return out


def parse_date_text(text: str, today: date) -> date | None:
    m = _ISO_DATE.search(text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = _MD_DATE.search(text)
    if m:
        try:
            d = date(today.year, int(m.group(1)), int(m.group(2)))
        except ValueError:
            return None
        return d if d >= today else date(today.year + 1, d.month, d.day)
    if "모레" in text:
        return today + timedelta(days=2)
    if "내일" in text:
        return today + timedelta(days=1)
    if "오늘" in text:
        return today
    return None


def date_options(today: date) -> list[dict[str, str]]:
    sat = today + timedelta(days=(5 - today.weekday()) % 7 or 7)
    return [
        {"label": "이번 주 토요일", "value": str(sat)},
        {"label": "다음 주 토요일", "value": str(sat + timedelta(days=7))},
        {"label": "2주 뒤", "value": str(today + timedelta(days=14))},
        {"label": "아직 미정 (오늘 기준)", "value": str(today)},
    ]


def update_slots(ctx: QuoteContext) -> Slots:
    s = Slots.from_dict(ctx.slots.to_dict())
    text = "\n".join(t for t in (ctx.ocr_text, ctx.message) if t)
    answer = ctx.quick_reply_value

    if answer == SKIP and ctx.asked_slot:
        s.skipped.append(ctx.asked_slot)

    procs = parse_procedures(text, ctx.catalog)
    if answer and ctx.asked_slot == "PROCEDURE_ITEMS" and answer != SKIP:
        procs = procs or parse_procedures(answer, ctx.catalog)
    known = {p["catalog_id"] for p in s.procedures}
    s.procedures += [p for p in procs if p["catalog_id"] not in known]

    clinic = _CLINIC.search(text)
    if clinic:
        s.clinic_name = clinic.group(1).strip()[:60]
    elif ctx.asked_slot == "CLINIC_NAME" and answer != SKIP and ctx.message.strip():
        s.clinic_name = ctx.message.strip()[:60]

    price = parse_price(text)
    bare = ctx.message.strip().replace(",", "")
    if price is None and ctx.asked_slot == "QUOTED_PRICE" and answer != SKIP and bare.isdigit():
        # 단위 없이 숫자만 적으면: 1만 미만은 "만원" 단위로 본다 (예: 180 → 180만원)
        price = int(bare) * (10000 if int(bare) < 10000 else 1)
    if price is not None:
        s.quoted_price = price
    elif (
        s.quoted_price is None
        and s.procedures
        and all(p.get("price") is not None for p in s.procedures)
    ):
        s.quoted_price = sum(p["price"] for p in s.procedures)

    if ctx.planned_date:
        s.planned_date = str(ctx.planned_date)
    elif ctx.asked_slot == "PLANNED_DATE":
        d = parse_date_text(answer if answer and answer != SKIP else ctx.message, ctx.today)
        # 알아들을 수 없거나 "미정" 이면 오늘 기준으로 시뮬레이션한다
        s.planned_date = str(d or ctx.today)
    elif _ISO_DATE.search(ctx.message) or _MD_DATE.search(ctx.message):
        d = parse_date_text(ctx.message, ctx.today)
        if d:
            s.planned_date = str(d)
    return s


def next_question(s: Slots, today: date) -> dict | None:
    if not s.procedures:
        return {
            "slot": "PROCEDURE_ITEMS",
            "question": "어떤 시술 견적인가요? 견적서 사진을 올리거나 시술명을 적어 주세요.",
            "options": [
                {"label": n, "value": n}
                for n in ("울쎄라", "슈링크", "써마지", "리쥬란", "쥬베룩", "스킨보톡스")
            ],
            "allow_free_text": True,
        }
    if s.clinic_name is None and "CLINIC_NAME" not in s.skipped:
        return {
            "slot": "CLINIC_NAME",
            "question": "어느 병원 견적인가요? 병원 이름은 기록용으로만 써요.",
            "options": [{"label": "병원 이름은 건너뛸게요", "value": SKIP}],
            "allow_free_text": True,
        }
    if s.quoted_price is None and "QUOTED_PRICE" not in s.skipped:
        return {
            "slot": "QUOTED_PRICE",
            "question": "견적 금액은 얼마였나요? (예: 180만원)",
            "options": [{"label": "금액은 모르겠어요", "value": SKIP}],
            "allow_free_text": True,
        }
    if s.planned_date is None:
        return {
            "slot": "PLANNED_DATE",
            "question": "언제 시술받을 예정인가요? 그날 기준으로 다운타임과 일정 겹침을 계산해요.",
            "options": date_options(today),
            "allow_free_text": True,
        }
    return None


# ------------------------------------------------------------------ 리포트


def _past_events(ctx: QuoteContext) -> list[dict]:
    """지난 시술 목록: (이름, 날짜, 원리, 태그, history_id). 이력 + 아직 정산 전인 다이어리."""
    events = []
    for h in ctx.histories:
        item = ctx.catalog.by_id(h.get("catalog_id"))
        if not item:
            continue
        events.append(
            {
                "history_id": h["id"],
                "name": h["procedure_raw_name"],
                "date": parse_date(h["performed_at"]),
                "principle": item["principle_code"],
                "tags": list(h.get("reaction_tags") or []),
            }
        )
    for d in ctx.recent_diaries:
        for p in d.get("procedures", []):
            item = ctx.catalog.by_id(p.get("catalog_id"))
            if item:
                events.append(
                    {
                        "history_id": None,
                        "name": p["raw_name"],
                        "date": parse_date(d["performed_at"]),
                        "principle": item["principle_code"],
                        "tags": [],
                    }
                )
    return events


def build_report(ctx: QuoteContext, s: Slots) -> tuple[dict, str, str]:
    cat = ctx.catalog
    planned = parse_date(s.planned_date) if s.planned_date else ctx.today
    layers: dict[str, list[dict]] = {"epidermis": [], "dermis": [], "smas": []}
    principle_count: dict[str, int] = {}
    for p in s.procedures:
        pr = cat.principle(p["principle_code"])
        if not pr:
            continue
        layers[LAYER_KEYS[pr["skin_layer"]]].append(
            {
                "name": p["name"],
                "depth_mm": float(pr["typical_depth_mm"] or 0),
                "principle": pr["name_ko"],
            }
        )
        principle_count[p["principle_code"]] = principle_count.get(p["principle_code"], 0) + 1
    overlap = [code for code, n in principle_count.items() if n > 1]

    events = _past_events(ctx)
    warnings = []
    for p in s.procedures:
        for e in events:
            if e["history_id"] and e["principle"] == p["principle_code"]:
                warnings.append(
                    {
                        "target_item": p["name"],
                        "matched_history_id": e["history_id"],
                        "matched_past_item": f"{e['name']} ({e['date'].isoformat()[:7]})",
                        "shared_principle": cat.principle(e["principle"])["name_ko"],
                        "past_tags": e["tags"],
                    }
                )

    violations: dict[str, dict] = {}
    for p in s.procedures:
        for e in events:
            min_days = cat.min_interval(e["principle"], p["principle_code"])
            if min_days is None:
                continue
            elapsed = (planned - e["date"]).days
            if elapsed < min_days:
                available = e["date"] + timedelta(days=min_days)
                prev = violations.get(p["name"])
                if prev is None or available.isoformat() > prev["available_from"]:
                    violations[p["name"]] = {
                        "target_item": p["name"],
                        "elapsed_days": max(0, elapsed),
                        "recommended_min_days": min_days,
                        "available_from": available.isoformat(),
                    }

    conflicts = []
    worst = max(
        (p for p in s.procedures if cat.principle(p["principle_code"])),
        key=lambda p: cat.principle(p["principle_code"])["downtime_days_max"],
        default=None,
    )
    if worst:
        pr = cat.principle(worst["principle_code"])
        down_max = round(int(pr["downtime_days_max"]) * ctx.recovery_factor)
        for sch in ctx.schedules:
            day = parse_date(sch["event_date"])
            gap = (day - planned).days
            buffer = HIGH_BUFFER_DAYS if sch["importance"] == "HIGH" else 0
            if gap < 0 or gap > down_max + buffer:
                continue
            if gap <= down_max:
                risk = "HIGH_RISK" if sch["importance"] == "HIGH" else "CAUTION"
            else:
                risk = "CAUTION"
            conflicts.append(
                {
                    "schedule_id": sch["id"],
                    "schedule_title": sch["title"],
                    "schedule_date": day.isoformat(),
                    "causing_item": worst["name"],
                    "expected_downtime": f"평균 {pr['downtime_days_min']}~{pr['downtime_days_max']}일 ({pr['downtime_label']})",
                    "risk_level": risk,
                }
            )

    names = [p["name"] for p in s.procedures]
    price_text = (
        f"견적 {won_short(s.quoted_price)}" if s.quoted_price is not None else "견적가 미입력"
    )
    summary = f"{' + '.join(names)} · {price_text}"[:200]

    report = {
        "clinic_env": {
            "clinic_name": s.clinic_name,
            "tags": [],
            "price_verdict_label": "시세 비교 미제공",
        },
        "layer_distribution": {"has_redundant_overlap": bool(overlap), **layers},
        "price_analysis": {
            "quoted_price": s.quoted_price,
            "regional_avg_sum": None,
            "diff_rate_percent": None,
            "verdict": "UNKNOWN",
        },
        "memory_warnings": warnings,
        "schedule_and_cooltime": {
            "downtime_conflicts": conflicts,
            "cooltime_violations": list(violations.values()),
        },
        "disclaimer": DISCLAIMER,
        "_meta": {
            "procedures": [
                {k: p.get(k) for k in ("name", "shot_or_volume", "shot_count", "price")}
                for p in s.procedures
            ],
            "planned_date": planned.isoformat(),
        },
    }

    lines = [f"{s.clinic_name or '이 견적'}의 시술 구성을 피부 층별로 정리했어요."]
    for key in ("smas", "dermis", "epidermis"):
        if layers[key]:
            lines.append(f"- {LAYER_NAMES[key]}: " + ", ".join(i["name"] for i in layers[key]))
    for code in overlap:
        lines.append(
            f"같은 원리({cat.principle(code)['name_ko']})의 시술이 두 가지 들어 있어요. "
            "같은 층을 반복해서 자극하는 구성인지 상담 때 확인해 보세요."
        )
    for w in warnings:
        tags = f" 그때 남긴 반응: {' '.join(w['past_tags'])}" if w["past_tags"] else ""
        lines.append(
            f"{w['target_item']}은(는) 예전에 받은 {w['matched_past_item']}와 같은 원리예요.{tags}"
        )
    for v in violations.values():
        lines.append(
            f"{v['target_item']}: 지난 시술 후 {v['elapsed_days']}일째라 권장 간격({v['recommended_min_days']}일)보다 짧아요. "
            f"간격 기준으로는 {v['available_from']} 부터예요."
        )
    for c in conflicts:
        lines.append(
            f"{c['schedule_date']} '{c['schedule_title']}' 일정이 {c['causing_item']} 다운타임({c['expected_downtime']})과 겹칠 수 있어요."
        )
    if ctx.is_guest:
        lines.append("로그인하면 내 지난 시술 이력과 일정까지 함께 비교해 드려요.")
    elif not warnings and not violations and not conflicts:
        lines.append("기록된 지난 시술·일정과 겹치는 부분은 없었어요.")
    lines.append(
        f"가격은 지역 평균 자료가 없어 비교하지 않고 {price_text.replace('견적 ', '견적가 ')}으로 기록만 했어요."
        if s.quoted_price is not None
        else "가격은 비교하지 않았어요."
    )
    lines.append(DISCLAIMER)
    return report, sanitize("\n".join(lines)), summary


# ------------------------------------------------------------------ 한 턴


def plan_turn(ctx: QuoteContext, has_attachment: bool) -> ChatTurn:
    steps: list[tuple[str, str]] = []
    if has_attachment:
        steps.append(
            ("READING_ATTACHMENT", "견적서 사진에서 시술명과 금액을 읽는 중... (모의 판독)")
        )

    if is_forbidden_ask(ctx.message):
        return ChatTurn(steps=steps, text=GUARD_REPLY, slots=ctx.slots)

    steps.append(("MAPPING_PROCEDURES", "시술명을 표준 카탈로그와 맞춰 보는 중..."))
    s = update_slots(ctx)
    question = next_question(s, ctx.today)
    if question:
        return ChatTurn(steps=steps, text=question["question"], slots=s, slot_elicitation=question)

    steps += [
        ("CHECKING_MEMORY", "지난 시술 이력과 같은 원리인지 대조하는 중..."),
        ("CHECKING_SCHEDULE", "일정과 다운타임, 시술 간격을 확인하는 중..."),
        ("WRITING_REPORT", "리포트를 정리하는 중..."),
    ]
    report, text, summary = build_report(ctx, s)
    # 리포트를 만들면 슬롯을 비워서, 다음 질문은 새 견적으로 시작한다.
    return ChatTurn(steps=steps, text=text, slots=Slots(), report=report, summary=summary)


def mock_ocr(storage_path: str, size_bytes: int) -> dict:
    digest = hashlib.sha256(f"{storage_path}:{size_bytes}".encode()).digest()
    text = SAMPLE_QUOTES[digest[0] % len(SAMPLE_QUOTES)]
    return {"model_version": "mock-ocr-v0", "text": text}
