"""ClaudeProvider: AIProvider 인터페이스를 Claude API 로 구현한다 (AI_PROVIDER=claude 일 때만).

한 턴의 흐름
1. 진단·처방·병원 추천 요청이면 코드 가드레일이 바로 안내 문구로 답한다 (LLM 을 부르지 않음).
2. 견적 흐름(견적서 사진, 가격이 있는 문장, 역질문에 답하는 중)이면 기존 규칙 엔진(quote_mock)으로
   슬롯·리포트를 만든다. 숫자(층 분포, 쿨타임, 다운타임 충돌)는 결정적인 규칙이 계산하고,
   Claude 는 그 결과를 사용자 기록·지식과 엮어 "설명 문장" 만 쓴다. 역질문 단계는 LLM 없이 끝낸다(비용 0).
3. 그 밖의 질문(회복 경과, 쿨타임, 기록 남기기 …)은 Claude 가 컨텍스트 전략(AI_CONTEXT_STRATEGY)대로 답한다.
4. 답은 글자 조각으로 흘려보내되, 문장 단위로 가드레일(sanitize)을 거치고 끝에 고지 문구를 붙인다.

견적서 OCR·경과 사진 판독(Vision)은 이번 범위가 아니라 mock 을 그대로 쓴다.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from app.ai.embeddings import VoyageEmbedder
from app.ai.guardrail import DISCLAIMER, GUARD_REPLY, is_forbidden_ask, sanitize_stream
from app.ai.knowledge import (
    KNOWLEDGE_DIR,
    DbKeywordSearch,
    DbSemanticSearch,
    HybridSearch,
    KnowledgeSearch,
    LocalKeywordSearch,
    load_chunks,
)
from app.ai.llm import AnthropicLlm, LlmClient, run_agent
from app.ai.ontology import Ontology
from app.ai.quote_mock import ChatTurn, QuoteContext, mock_ocr, parse_price, plan_turn
from app.ai.strategy import Strategy, prepare
from app.config import Settings

HISTORY_TURNS = 6  # 지난 대화는 최근 6개 메시지만 (길어질수록 비용이 늘어난다)


@dataclass
class FallbackSearch:
    """DB 검색이 실패하면(마이그레이션 적용 전 등) 저장소의 md 파일을 메모리에서 검색한다."""

    primary: KnowledgeSearch
    fallback: KnowledgeSearch | None
    name: str = "fallback"

    def search(self, query, principles=None, limit=5):
        try:
            return self.primary.search(query, principles, limit)
        except Exception:
            if self.fallback is None:
                raise
            return self.fallback.search(query, principles, limit)


_local_cache: LocalKeywordSearch | None = None


def local_knowledge() -> LocalKeywordSearch | None:
    global _local_cache
    if _local_cache is None and KNOWLEDGE_DIR.exists():
        _local_cache = LocalKeywordSearch(load_chunks())
    return _local_cache


def build_knowledge(settings: Settings, db: Any) -> KnowledgeSearch | None:
    local = local_knowledge()
    if db is None or not hasattr(db, "rpc"):
        return local
    keyword = FallbackSearch(DbKeywordSearch(db), local)
    if settings.ai_rag_mode == "keyword" or not settings.voyage_api_key:
        return keyword
    semantic = DbSemanticSearch(
        db, VoyageEmbedder(settings.voyage_api_key, settings.ai_embedding_model)
    )
    if settings.ai_rag_mode == "semantic":
        return FallbackSearch(semantic, keyword)
    return HybridSearch([keyword, semantic])


def is_quote_turn(ctx: QuoteContext, has_attachment: bool) -> bool:
    return bool(
        has_attachment
        or ctx.asked_slot
        or ctx.slots.procedures
        or parse_price(ctx.message)
        or "견적" in ctx.message
    )


def report_context(report: dict, draft_text: str) -> str:
    """규칙 엔진이 만든 리포트의 핵심만 모델에게 건넨다 (숫자는 여기 값만 쓰게)."""
    keep = {
        k: report.get(k)
        for k in ("clinic_env", "price_analysis", "layer_distribution", "memory_alerts",
                  "cooltime_alerts", "schedule_conflicts")
        if k in report
    }  # fmt: skip
    return (
        "<quote_report>\n"
        "아래는 규칙 엔진이 계산한 견적 리포트입니다. 숫자·날짜는 이 값만 쓰고, "
        "리포트 카드가 화면에 따로 보이므로 표를 다시 쓰지 말고 핵심 2~4가지를 설명하세요.\n"
        f"{json.dumps(keep, ensure_ascii=False, default=str)}\n"
        f"규칙 엔진 초안: {draft_text}\n"
        "</quote_report>"
    )


class ClaudeProvider:
    name = "claude"

    def __init__(self, settings: Settings, llm: LlmClient | None = None):
        self.settings = settings
        self.strategy = Strategy.parse(settings.ai_context_strategy)
        self.llm = llm or AnthropicLlm(settings.anthropic_api_key)

    # Vision 은 이번 범위 밖: mock 과 같게 둔다
    def read_attachment(self, attachment: dict[str, Any]) -> dict[str, Any]:
        return mock_ocr(attachment["storage_path"], int(attachment.get("size_bytes") or 0))

    def judge_checkup(self, inp):
        from app.ai.provider import MockProvider

        return MockProvider().judge_checkup(inp)

    def chat_turn(self, ctx: QuoteContext, has_attachment: bool) -> ChatTurn:
        if is_forbidden_ask(ctx.message):
            return ChatTurn(steps=[], text=f"{GUARD_REPLY}\n\n{DISCLAIMER}", slots=ctx.slots)

        extra = None
        if is_quote_turn(ctx, has_attachment):
            planned = plan_turn(ctx, has_attachment)
            if planned.slot_elicitation or planned.report is None:
                return planned  # 역질문: 규칙 엔진 문장 그대로 (LLM 비용 없음)
            turn = planned
            extra = report_context(planned.report, planned.text)
        else:
            turn = ChatTurn(
                steps=[("THINKING", "기록과 자료를 확인하는 중...")], text="", slots=ctx.slots
            )

        prepared = prepare(
            self.strategy,
            db=ctx.db,
            user_id=ctx.user_id or "",
            is_guest=ctx.is_guest,
            ontology=Ontology(ctx.catalog),
            today=ctx.today,
            message=ctx.message,
            knowledge=build_knowledge(self.settings, ctx.db) if self.strategy.rag else None,
            extra_context=extra,
        )
        messages = [*ctx.history[-HISTORY_TURNS:], {"role": "user", "content": ctx.message}]
        model = self.settings.ai_model

        def stream() -> Iterator[str]:
            parts: list[str] = []
            result_box: dict[str, Any] = {}

            def texts() -> Iterator[str]:
                for kind, value in run_agent(
                    self.llm,
                    model=model,
                    system=prepared.system,
                    messages=messages,
                    tools=prepared.tools,
                    executor=prepared.executor,
                    effort=self.settings.ai_effort,
                ):
                    if kind == "text":
                        yield value
                    elif kind == "done":
                        result_box["r"] = value

            for piece in sanitize_stream(texts()):
                parts.append(piece)
                yield piece
            if DISCLAIMER not in "".join(parts):
                tail = f"\n\n{DISCLAIMER}"
                parts.append(tail)
                yield tail
            turn.text = "".join(parts)
            turn.pending_actions = prepared.executor.pending_actions
            r = result_box.get("r")
            if r is not None:
                turn.ai_meta = {
                    "provider": self.name,
                    "model": model,
                    "strategy": self.strategy.name,
                    "input_tokens": r.usage.input_tokens,
                    "output_tokens": r.usage.output_tokens,
                    "cache_read_tokens": r.usage.cache_read,
                    "cache_write_tokens": r.usage.cache_write,
                    "cost_usd": round(r.usage.cost_usd(model), 6),
                    "ttft_ms": round(r.ttft_ms) if r.ttft_ms is not None else None,
                    "total_ms": round(r.total_ms),
                    "tools": [c["name"] for c in r.tool_calls],
                }

        turn.text_stream = stream()
        return turn
