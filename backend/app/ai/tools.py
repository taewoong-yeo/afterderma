"""방식 B: 도구 호출 (Gemini function calling).

모델에게 "이런 함수가 있다" 는 목록(이름·설명·입력 모양)만 주고, 필요할 때 모델이 골라 부르게 한다.
실제 실행은 우리 서버가 **사용자 토큰(db = user.db)** 으로 한다 → RLS 때문에 남의 기록은 절대 못 읽는다.

두 종류
- 읽기 도구: get_profile, list_diaries, get_diary, search_memory, list_schedules, check_cooltime,
  normalize_procedure, search_knowledge
- 행동 도구: create_diary_draft, add_history_note
  → **바로 저장하지 않는다.** "저장할까요?" 확인 카드(pending action)를 만들어 돌려주고,
    사용자가 화면에서 [저장] 을 눌러야 POST /chat/sessions/{id}/actions/{action_id} 가 실제로 쓴다.
    (AI 가 사용자 모르게 건강 기록을 바꾸면 안 되기 때문)

도구 입력 모양은 JSON Schema 로 적고(Gemini 의 parameters_json_schema), 호출 모드 VALIDATED 로
스키마에 맞는 호출만 나오게 한다. 모든 속성을 required 로 두고 선택 값은 ["string", "null"] 처럼 null 을 허용해서,
모델이 "빠뜨린 값" 과 "없음(null)" 을 구분해 보내게 한다. 실행기는 그래도 날짜 형식 등을 다시 검사한다.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from app.ai.knowledge import KnowledgeSearch
from app.ai.ontology import Ontology, past_events
from app.ai.user_data import load_diaries, load_user_data
from app.supa import Db
from app.timeutil import parse_date


def _obj(props: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": list(props),
        "additionalProperties": False,
    }


_STR = {"type": "string"}
_NSTR = {"type": ["string", "null"]}
_DATE = {"type": "string", "description": "YYYY-MM-DD"}
_NDATE = {"type": ["string", "null"], "description": "YYYY-MM-DD 또는 null"}

READ_TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_profile",
        "description": "내 닉네임, 피부 고민, 통증 민감도, 개인 회복 계수(1.00=평균)를 읽는다.",
        "input_schema": _obj({}),
    },
    {
        "name": "list_diaries",
        "description": "내 시술 다이어리 목록(시술일, 병원, 시술 항목, 촬영 체크포인트). 회복 중이면 IN_RECOVERY.",
        "input_schema": _obj(
            {"status": {"type": "string", "enum": ["IN_RECOVERY", "SETTLED", "ALL"]}}
        ),
    },
    {
        "name": "get_diary",
        "description": "다이어리 1개의 자세한 내용. 오늘이 시술 후 D+며칠인지도 계산해 준다.",
        "input_schema": _obj({"diary_id": _STR}),
    },
    {
        "name": "search_memory",
        "description": "지난 시술 이력(memory_histories)을 찾는다. query 에 시술 이름을 주면 "
        "같은 원리의 다른 제품 이력까지 함께 찾는다(예: 슈링크 → 울쎄라 이력도). null 이면 전체.",
        "input_schema": _obj({"query": _NSTR}),
    },
    {
        "name": "list_schedules",
        "description": "내 캘린더 일정(결혼식 등). 날짜를 주지 않으면 오늘부터 90일.",
        "input_schema": _obj({"from_date": _NDATE, "to_date": _NDATE}),
    },
    {
        "name": "check_cooltime",
        "description": "시술 예정일에 내 지난 시술과의 최소 간격(쿨타임) 규칙을 어기는지 확인한다.",
        "input_schema": _obj({"procedure_name": _STR, "planned_date": _DATE}),
    },
    {
        "name": "normalize_procedure",
        "description": "시술/제품 이름을 표준 이름, 원리(HIFU 등), 피부층, 다운타임, 같은 원리 제품으로 바꾼다.",
        "input_schema": _obj({"name": _STR}),
    },
]

KNOWLEDGE_TOOL = {
    "name": "search_knowledge",
    "description": "공개 자료를 요약한 시술 지식(원리, 작용 깊이, 흔한 부작용, 회복 경과 D+1/D+4/D+28, "
    "주의사항, 시술 간 간격)을 검색한다. 결과마다 source_url 이 있다.",
    "input_schema": _obj({"query": _STR}),
}

ACTION_TOOLS: list[dict[str, Any]] = [
    {
        "name": "create_diary_draft",
        "description": "대화에서 들은 시술을 새 다이어리로 기록할 **초안**을 만든다. 바로 저장되지 않고 "
        "사용자에게 확인 카드가 뜬다. 사용자가 기록을 원할 때만 부른다.",
        "input_schema": _obj(
            {
                "procedure_names": {"type": "array", "items": _STR},
                "clinic_name": _NSTR,
                "performed_at": _DATE,
                "total_paid_cost": {"type": ["integer", "null"]},
            }
        ),
    },
    {
        "name": "add_history_note",
        "description": "예전에 받은 시술을 지난 이력(메모 포함)으로 추가하는 **초안**. 사용자 확인 후 저장된다.",
        "input_schema": _obj(
            {
                "procedure_name": _STR,
                "performed_at": _DATE,
                "memo": _NSTR,
                "actual_downtime_days": {"type": ["integer", "null"]},
            }
        ),
    },
]


def tool_definitions(*, with_knowledge: bool, with_user_tools: bool = True) -> list[dict]:
    tools = [*READ_TOOLS, *ACTION_TOOLS] if with_user_tools else []
    if with_knowledge:
        tools.append(KNOWLEDGE_TOOL)
    return tools


class ToolInputError(ValueError):
    pass


def _date(value: Any, name: str) -> date:
    try:
        return parse_date(str(value))
    except ValueError as exc:
        raise ToolInputError(f"{name} 는 YYYY-MM-DD 형식이어야 합니다") from exc


@dataclass
class ToolExecutor:
    """도구 실행기. db 는 반드시 사용자 토큰 DB 여야 한다 (서버 키를 넘기지 말 것)."""

    db: Db | None
    user_id: str
    is_guest: bool
    ontology: Ontology
    today: date
    knowledge: KnowledgeSearch | None = None
    pending_actions: list[dict[str, Any]] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def run(self, name: str, args: dict[str, Any]) -> tuple[str, bool]:
        """(결과 JSON 문자열, 오류 여부). 오류도 모델에게 돌려줘서 스스로 고치게 한다."""
        self.calls.append({"name": name, "input": args})
        try:
            fn = getattr(self, f"_t_{name}", None)
            if fn is None:
                raise ToolInputError(f"모르는 도구: {name}")
            if name != "search_knowledge" and name != "normalize_procedure" and self.is_guest:
                return json.dumps(
                    {"error": "게스트는 개인 기록이 없습니다. 로그인하면 기록을 쓸 수 있어요."},
                    ensure_ascii=False,
                ), True
            out = fn(**args)
            return json.dumps(out, ensure_ascii=False, default=str), False
        except (ToolInputError, TypeError) as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False), True

    # ---------------------------------------------------------------- 읽기
    def _t_get_profile(self):
        ud = load_user_data(self.db, self.user_id, self.today)
        return {
            "nickname": ud.nickname,
            "skin_concerns": ud.skin_concerns,
            "pain_sensitivity": ud.pain_sensitivity,
            "personal_recovery_factor": ud.recovery_factor,
        }

    def _t_list_diaries(self, status: str):
        rows = load_diaries(self.db, self.user_id, None if status == "ALL" else status)
        for d in rows:
            d["day_offset_today"] = (self.today - parse_date(d["performed_at"])).days
        return {"today": self.today.isoformat(), "diaries": rows}

    def _t_get_diary(self, diary_id: str):
        try:
            uuid.UUID(diary_id)
        except ValueError as exc:
            raise ToolInputError("diary_id 는 list_diaries 가 준 id 여야 합니다") from exc
        rows = [d for d in load_diaries(self.db, self.user_id, None, 50) if d["id"] == diary_id]
        if not rows:
            raise ToolInputError("그 다이어리를 찾을 수 없습니다")
        d = rows[0]
        d["day_offset_today"] = (self.today - parse_date(d["performed_at"])).days
        d["principles"] = [
            n.to_dict()
            for p in d.get("procedures") or []
            if (n := self.ontology.normalize(p["raw_name"]))
        ]
        return d

    def _t_search_memory(self, query: str | None):
        ud = load_user_data(self.db, self.user_id, self.today)
        # 지난 이력 + 아직 정산 전(회복 중) 다이어리의 시술을 한 목록으로 본다
        rows = [{**h, "source": "HISTORY"} for h in ud.histories]
        for d in ud.active_diaries:
            for p in d.get("procedures") or []:
                rows.append(
                    {
                        "source": "DIARY_IN_RECOVERY",
                        "diary_id": d["id"],
                        "procedure_raw_name": p["raw_name"],
                        "performed_at": d["performed_at"],
                        "clinic_name": d["clinic_name"],
                    }
                )
        norm_q = self.ontology.normalize(query) if query else None
        out = []
        for r in rows:
            n = self.ontology.normalize(r["procedure_raw_name"])
            r["principle_code"] = n.principle_code if n else None
            if norm_q is not None:
                # 온톨로지: 이름이 달라도 같은 원리면 같이 보여 준다 (울쎄라 ↔ 슈링크)
                if r["principle_code"] != norm_q.principle_code:
                    continue
            elif query and query.replace(" ", "") not in r["procedure_raw_name"].replace(" ", ""):
                continue
            r["days_ago"] = (self.today - parse_date(r["performed_at"])).days
            out.append(r)
        out.sort(key=lambda r: r["days_ago"])
        return {"today": self.today.isoformat(), "procedures": out}

    def _t_list_schedules(self, from_date: str | None, to_date: str | None):
        start = _date(from_date, "from_date") if from_date else self.today
        end = _date(to_date, "to_date") if to_date else self.today + timedelta(days=90)
        rows = self.db.select(
            "schedules",
            [("user_id", "eq", self.user_id), ("event_date", "gte", str(start)),
             ("event_date", "lte", str(end))],
            columns="title,event_date,importance,memo",
            order=[("event_date", False)],
            limit=50,
        )  # fmt: skip
        return {"from": str(start), "to": str(end), "schedules": rows}

    def _t_check_cooltime(self, procedure_name: str, planned_date: str):
        planned = _date(planned_date, "planned_date")
        norm = self.ontology.normalize(procedure_name)
        if not norm:
            return {
                "matched": False,
                "message": "카탈로그에 없는 시술이라 규칙을 확인할 수 없어요.",
            }
        ud = load_user_data(self.db, self.user_id, self.today)
        events = past_events(self.ontology.catalog, ud.histories, ud.active_diaries)
        checks = self.ontology.check_cooltime(events, norm.principle_code, planned)
        return {
            "procedure": norm.to_dict(),
            "planned_date": planned.isoformat(),
            "violations": [c for c in checks if not c["ok"]],
            "checked_rules": checks,
            "same_principle_history": self.ontology.same_principle(events, norm.principle_code),
            "note": "간격 숫자는 서비스 예시값이며 의료진 판단이 우선입니다.",
        }

    def _t_normalize_procedure(self, name: str):
        norm = self.ontology.normalize(name)
        return norm.to_dict() if norm else {"input": name, "matched": False}

    def _t_search_knowledge(self, query: str):
        if self.knowledge is None:
            raise ToolInputError("지식 검색을 쓸 수 없는 설정입니다")
        expanded, principles = self.ontology.expand_query(query)
        hits = self.knowledge.search(expanded, principles or None, 4)
        return {"results": [h.to_dict() for h in hits]}

    # ---------------------------------------------------------------- 행동 (확인 카드만 만든다)
    def _pending(self, kind: str, title: str, payload: dict[str, Any]) -> dict[str, Any]:
        action = {
            "action_id": str(uuid.uuid4()),
            "type": kind,
            "title": title,
            "payload": payload,
            "status": "PENDING",
        }
        self.pending_actions.append(action)
        return {
            "status": "PENDING_USER_CONFIRMATION",
            "action_id": action["action_id"],
            "message": "아직 저장하지 않았습니다. 사용자에게 확인 카드가 보입니다. 저장됐다고 말하지 마세요.",
        }

    def _t_create_diary_draft(
        self,
        procedure_names: list[str],
        clinic_name: str | None,
        performed_at: str,
        total_paid_cost: int | None,
    ):
        names = [n.strip()[:50] for n in procedure_names if n and n.strip()]
        if not names:
            raise ToolInputError("procedure_names 가 비었습니다")
        day = _date(performed_at, "performed_at")
        if total_paid_cost is not None and total_paid_cost < 0:
            raise ToolInputError("total_paid_cost 는 0 이상이어야 합니다")
        payload = {
            "clinic_name": (clinic_name or "병원 미입력").strip()[:60],
            "performed_at": day.isoformat(),
            "procedures": [{"name": n} for n in names],
            "total_paid_cost": total_paid_cost,
        }
        return self._pending("CREATE_DIARY", f"다이어리 만들기: {' + '.join(names)}", payload)

    def _t_add_history_note(
        self,
        procedure_name: str,
        performed_at: str,
        memo: str | None,
        actual_downtime_days: int | None,
    ):
        day = _date(performed_at, "performed_at")
        if day > self.today:
            raise ToolInputError("지난 이력은 오늘 이전 날짜여야 합니다")
        if actual_downtime_days is not None and not 0 <= actual_downtime_days <= 60:
            raise ToolInputError("actual_downtime_days 는 0~60")
        norm = self.ontology.normalize(procedure_name)
        payload = {
            "procedure_raw_name": procedure_name.strip()[:50],
            "catalog_id": norm.catalog_id if norm else None,
            "performed_at": day.isoformat(),
            "memo": (memo or "").strip()[:300] or None,
            "actual_downtime_days": actual_downtime_days,
        }
        return self._pending("ADD_MEMORY_HISTORY", f"지난 시술 기록: {procedure_name}", payload)
