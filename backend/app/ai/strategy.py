"""AI 답변 구조(컨텍스트 전략) 한곳에서 고르기.

    A  full           : 사용자 기록 전부를 시스템 프롬프트에 JSON 으로 넣는다
    B  tools          : 아무것도 안 넣고, 필요한 기록은 모델이 도구로 꺼내 본다
    C  rag            : 질문으로 지식 베이스를 먼저 검색해 결과를 넣는다 (사용자 기록은 없음)
    A-small + B       : summary+tools      짧은 요약 + 도구
    A-small + B + C   : summary+tools+rag  짧은 요약 + 도구 + 지식 검색 (기본값, 추천)

설정: 환경 변수 AI_CONTEXT_STRATEGY (예: "summary+tools+rag"). 비교 결과: docs/ai/README.md
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.ai.knowledge import Hit, KnowledgeSearch
from app.ai.ontology import Ontology
from app.ai.prompts import STATIC_SYSTEM, knowledge_block, user_context_block
from app.ai.tools import ToolExecutor, tool_definitions
from app.ai.user_data import full_dump, load_user_data, summary
from app.supa import Db

ALLOWED_PARTS = {"full", "summary", "tools", "rag"}
PRESETS = ["full", "tools", "rag", "summary+tools", "summary+tools+rag"]
DEFAULT_STRATEGY = "summary+tools+rag"


@dataclass(frozen=True)
class Strategy:
    full: bool = False
    summary: bool = False
    tools: bool = False
    rag: bool = False

    @classmethod
    def parse(cls, text: str) -> Strategy:
        parts = {p.strip().lower() for p in text.split("+") if p.strip()}
        unknown = parts - ALLOWED_PARTS
        if unknown or not parts:
            raise ValueError(
                f"AI_CONTEXT_STRATEGY 값이 이상합니다: {text!r} (가능: {', '.join(PRESETS)})"
            )
        if {"full", "summary"} <= parts:
            raise ValueError("full 과 summary 는 함께 쓸 수 없습니다")
        return cls(**{p: True for p in parts})

    @property
    def name(self) -> str:
        return "+".join(p for p in ("full", "summary", "tools", "rag") if getattr(self, p))


@dataclass
class PreparedTurn:
    system: list[dict[str, Any]]
    tools: list[dict[str, Any]]
    executor: ToolExecutor
    rag_hits: list[Hit] = field(default_factory=list)
    context_text: str = ""  # 평가용: 모델이 처음 받는 동적 컨텍스트 전체
    user_context_text: str = ""  # 평가용: 그중 사용자 기록 부분


def prepare(
    strategy: Strategy,
    *,
    db: Db | None,
    user_id: str,
    is_guest: bool,
    ontology: Ontology,
    today: date,
    message: str,
    knowledge: KnowledgeSearch | None,
    extra_context: str | None = None,
) -> PreparedTurn:
    # 고정 프롬프트에 캐시를 건다. 렌더 순서가 tools → system → messages 라서 도구 목록까지 함께 캐시된다.
    system: list[dict[str, Any]] = [
        {"type": "text", "text": STATIC_SYSTEM, "cache_control": {"type": "ephemeral"}}
    ]
    dynamic: list[str] = []

    member = db is not None and not is_guest
    recovering: list[str] = []  # 회복 중인 시술 이름 (질문에 시술 이름이 없을 때 지식 검색에 쓴다)
    if member and (strategy.full or strategy.summary):
        ud = load_user_data(db, user_id, today)
        recovering = [p["raw_name"] for d in ud.active_diaries for p in d.get("procedures") or []]
        body = full_dump(ud, today) if strategy.full else summary(ud, ontology, today)
        dynamic.append(user_context_block(body))
    elif not member:
        dynamic.append(
            user_context_block(
                f"오늘: {today.isoformat()}\n게스트 사용자라 저장된 기록이 없습니다."
            )
        )
    elif strategy.tools:
        dynamic.append(user_context_block(f"오늘: {today.isoformat()}\n(기록은 도구로 조회하세요)"))
    else:
        dynamic.append(
            user_context_block(
                f"오늘: {today.isoformat()}\n(이 설정에서는 사용자 기록을 볼 수 없어요)"
            )
        )
    user_context_text = dynamic[0]

    hits: list[Hit] = []
    if strategy.rag and knowledge is not None:
        expanded, principles = ontology.expand_query(message, recovering)
        hits = knowledge.search(expanded, principles or None, 4)
        dynamic.append(knowledge_block([h.to_dict() for h in hits]))

    if extra_context:
        dynamic.append(extra_context)

    system.append({"type": "text", "text": "\n\n".join(dynamic)})
    executor = ToolExecutor(
        db=db,
        user_id=user_id,
        is_guest=is_guest,
        ontology=ontology,
        today=today,
        knowledge=knowledge if strategy.rag else None,
    )
    tools = (
        tool_definitions(with_knowledge=strategy.rag, with_user_tools=member)
        if strategy.tools
        else []
    )
    return PreparedTurn(system, tools, executor, hits, "\n\n".join(dynamic), user_context_text)
