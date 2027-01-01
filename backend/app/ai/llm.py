"""Claude 호출과 도구 반복(agent loop).

구조
    LlmClient.stream()  : 모델 한 번 호출. 글자 조각을 흘려보내고 마지막에 ModelTurn 을 준다.
    run_agent()         : 모델이 도구를 부르면 실행해서 결과를 돌려주고 다시 부른다. 도구를 안 부르면 끝.

LlmClient 를 인터페이스로 둔 이유: 테스트와 평가(키 없이)에서는 ScriptedLlm(미리 적어 둔 응답)으로
갈아 끼운다. CI 는 실제 API 키 없이 돈 한 푼 안 쓰고 같은 코드 경로를 시험한다.

Claude API 사용 메모 (2027-01 공식 문서 확인)
- 모델: 기본 claude-opus-5-5 ($4/$20 per 1M), 비교용 claude-sonnet-5-5 ($2/$10), claude-haiku-5-5 ($0.10/$0.50)
- Opus 5.5 는 thinking 을 끌 수 없다(disabled 는 400). 대신 output_config.effort 로 깊이를 정한다.
  채팅은 짧은 답이 중요해서 기본 "low". (Opus 5.5 의 기본값은 medium)
- tool_choice 는 auto 만 (Opus/Sonnet 5.5 에서 any/tool 강제는 400). 도구 입력은 strict: true 로 스키마 보장.
- 도구 입력이 짧아서(날짜, 이름) eager_input_streaming 은 켜지 않는다. 켜면 API 가 입력 검증을 안 해 주는데,
  우리는 strict 의 검증 보장이 더 중요하다.
- 거절(stop_reason == "refusal") 대비: Opus/Sonnet 5.5 는 서버 측 fallbacks="default" 를 켠다
  (beta server-side-fallback-2026-07-01). Haiku 5.5 는 서버 fallback 이 없어 그대로 둔다.
- 프롬프트 캐시: 도구 목록 + 고정 시스템 프롬프트 뒤에 cache_control 을 건다.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.ai.tools import ToolExecutor

DEFAULT_MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5"}

# 100만 토큰당 달러 (platform.claude.com/docs/en/about-claude/pricing, 2027-01-01 확인)
# 캐시 쓰기(5분)는 입력의 1.25배, 캐시 읽기는 Opus/Sonnet 5.5 가 0.05배, Haiku 5.5 가 0.1배.
PRICES = {
    "claude-opus-5-5": {"in": 4.0, "out": 20.0, "cache_write": 5.0, "cache_read": 0.20},
    "claude-sonnet-5-5": {"in": 2.0, "out": 10.0, "cache_write": 2.5, "cache_read": 0.10},
    "claude-haiku-5-5": {"in": 0.10, "out": 0.50, "cache_write": 0.125, "cache_read": 0.01},
}


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cache_write: int = 0

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_read += other.cache_read
        self.cache_write += other.cache_write

    def cost_usd(self, model: str) -> float:
        p = PRICES.get(model)
        if not p:
            return 0.0
        return (
            self.input_tokens * p["in"]
            + self.output_tokens * p["out"]
            + self.cache_write * p["cache_write"]
            + self.cache_read * p["cache_read"]
        ) / 1_000_000


@dataclass
class ModelTurn:
    content: list[dict[str, Any]]  # assistant 메시지로 그대로 돌려줄 블록들 (thinking 포함)
    text: str
    tool_uses: list[dict[str, Any]]  # [{"id", "name", "input"}]
    stop_reason: str
    usage: Usage


class LlmClient(Protocol):
    def stream(
        self,
        *,
        model: str,
        system: list[dict[str, Any]],
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        effort: str,
    ) -> Iterator[tuple[str, Any]]:
        """("text", 글자조각)* 다음 마지막에 ("turn", ModelTurn) 하나."""
        ...


def _usage_of(u: Any) -> Usage:
    return Usage(
        input_tokens=getattr(u, "input_tokens", 0) or 0,
        output_tokens=getattr(u, "output_tokens", 0) or 0,
        cache_read=getattr(u, "cache_read_input_tokens", 0) or 0,
        cache_write=getattr(u, "cache_creation_input_tokens", 0) or 0,
    )


@dataclass
class AnthropicLlm:
    """실제 Claude API (공식 Python SDK `anthropic`)."""

    api_key: str
    max_tokens: int = 16000
    _client: Any = None

    @property
    def client(self):
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic(api_key=self.api_key, max_retries=2, timeout=60.0)
        return self._client

    def stream(self, *, model, system, messages, tools, effort):
        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": messages,
            "output_config": {"effort": effort},
        }
        if tools:
            kwargs["tools"] = tools
        if model in FALLBACK_MODELS:
            ctx = self.client.beta.messages.stream(
                **kwargs, betas=[FALLBACK_BETA], fallbacks="default"
            )
        else:
            ctx = self.client.messages.stream(**kwargs)
        with ctx as stream:
            for event in stream:
                if event.type == "text":
                    yield "text", event.text
            final = stream.get_final_message()
        content = final.to_dict()["content"]
        yield (
            "turn",
            ModelTurn(
                content=content,
                text="".join(b.get("text", "") for b in content if b.get("type") == "text"),
                tool_uses=[
                    {"id": b["id"], "name": b["name"], "input": b["input"]}
                    for b in content
                    if b.get("type") == "tool_use"
                ],
                stop_reason=final.stop_reason or "end_turn",
                usage=_usage_of(final.usage),
            ),
        )


@dataclass
class ScriptedLlm:
    """미리 적어 둔 응답을 차례로 돌려주는 가짜 모델 (테스트, 키 없는 평가 리허설용).

    script 의 한 항목 = 모델 호출 1번:
        {"text": "...", "tool_uses": [{"name": "...", "input": {...}}], "usage": {...}}
    """

    script: list[dict[str, Any]]
    requests: list[dict[str, Any]] = field(default_factory=list)

    def stream(self, *, model, system, messages, tools, effort):
        self.requests.append(
            {"model": model, "system": system, "messages": list(messages), "tools": tools}
        )
        step = self.script[min(len(self.requests) - 1, len(self.script) - 1)]
        text = step.get("text", "")
        for i in range(0, len(text), 12):
            yield "text", text[i : i + 12]
        uses = [
            {"id": f"toolu_{len(self.requests)}_{i}", "name": u["name"], "input": u["input"]}
            for i, u in enumerate(step.get("tool_uses") or [])
        ]
        content = ([{"type": "text", "text": text}] if text else []) + [
            {"type": "tool_use", **u} for u in uses
        ]
        yield (
            "turn",
            ModelTurn(
                content=content,
                text=text,
                tool_uses=uses,
                stop_reason=step.get("stop_reason") or ("tool_use" if uses else "end_turn"),
                usage=Usage(**(step.get("usage") or {})),
            ),
        )


@dataclass
class AgentResult:
    text: str = ""
    usage: Usage = field(default_factory=Usage)
    ttft_ms: float | None = None  # 첫 글자가 나온 시각 (요청 시작부터)
    total_ms: float = 0.0
    rounds: int = 0
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    stop_reason: str = ""


REFUSAL_TEXT = (
    "이 질문에는 답을 드리기 어려워요. 걱정되는 증상이 있으면 시술 병원이나 의료진과 상담해 주세요."
)


def run_agent(
    llm: LlmClient,
    *,
    model: str,
    system: list[dict[str, Any]],
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    executor: ToolExecutor | None,
    effort: str = "low",
    max_rounds: int = 5,
) -> Iterator[tuple[str, Any]]:
    """("text", 조각) / ("tool", 도구이름) 을 흘려보내고, 마지막에 ("done", AgentResult)."""
    started = time.perf_counter()
    result = AgentResult()
    messages = list(messages)
    for _ in range(max_rounds):
        result.rounds += 1
        turn: ModelTurn | None = None
        for kind, value in llm.stream(
            model=model, system=system, messages=messages, tools=tools, effort=effort
        ):
            if kind == "text":
                if result.ttft_ms is None:
                    result.ttft_ms = (time.perf_counter() - started) * 1000
                result.text += value
                yield "text", value
            elif kind == "turn":
                turn = value
        assert turn is not None
        result.usage.add(turn.usage)
        result.stop_reason = turn.stop_reason
        if turn.stop_reason == "refusal":
            yield "text", REFUSAL_TEXT
            result.text += REFUSAL_TEXT
            break
        if not turn.tool_uses or executor is None or not tools:
            break
        if turn.stop_reason == "max_tokens":
            break  # 잘린 도구 입력은 실행하지 않는다
        messages.append({"role": "assistant", "content": turn.content})
        results = []
        for use in turn.tool_uses:
            yield "tool", use["name"]
            out, is_error = executor.run(use["name"], dict(use["input"] or {}))
            result.tool_calls.append(
                {"name": use["name"], "input": use["input"], "error": is_error}
            )
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": use["id"],
                    "content": out,
                    "is_error": is_error,
                }
            )
        # 여러 도구 결과는 한 user 메시지에 모아서 돌려준다 (나눠 보내면 병렬 호출이 줄어든다)
        messages.append({"role": "user", "content": results})
        if result.text and not result.text.endswith("\n"):
            result.text += "\n"
            yield "text", "\n"
    result.total_ms = (time.perf_counter() - started) * 1000
    yield "done", result


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
