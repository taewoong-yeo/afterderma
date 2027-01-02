"""Gemini 호출과 도구 반복(agent loop).

구조
    LlmClient.stream()  : 모델 한 번 호출. 글자 조각을 흘려보내고 마지막에 ModelTurn 을 준다.
    run_agent()         : 모델이 도구를 부르면 실행해서 결과를 돌려주고 다시 부른다. 도구를 안 부르면 끝.

LlmClient 를 인터페이스로 둔 이유: 테스트와 평가(키 없이)에서는 ScriptedLlm(미리 적어 둔 응답)으로
갈아 끼운다. CI 는 실제 API 키 없이 돈 한 푼 안 쓰고 같은 코드 경로를 시험한다.
대화 기록(messages)은 공급자와 상관없는 모양으로 들고 다니고, GeminiLlm 이 Gemini 의 contents 로 바꾼다.

    {"role": "user", "content": "질문"}                  사용자 말
    {"role": "assistant", "content": "답"}               지난 턴의 답 (텍스트만)
    {"role": "model_turn", "raw": <공급자 원본>, ...}    이번 턴에 모델이 도구를 부른 응답 (원본 그대로 보관)
    {"role": "tool_results", "results": [...]}           도구 실행 결과

Gemini API 사용 메모 (2027-01-02 ai.google.dev 확인, 공식 SDK google-genai)
- 모델: 기본 gemini-3.5-flash-lite (안정판, $0.30/$2.50 per 1M; 전체 평가에서 helium 과 품질이 같고 10배 싸고 빠름),
  비교용 gemini-helium (안정판, Gemini 4 세대, $1.50/$7.50). 출력 가격에는 생각(thinking) 토큰이 포함된다.
- 생각 깊이: Gemini 4 는 thinking_level 이 필수 (thinking_budget 은 폐기). 채팅은 짧은 답이 중요해서 "low".
- 함수 호출 모드: VALIDATED — 모델이 도구를 부를지 말지 스스로 정하되(AUTO 처럼), 부를 때는 선언한 스키마에
  맞는 호출만 나오게 한다. ANY(강제)는 매 턴 도구를 부르게 해서 대화가 끝나지 않으므로 쓰지 않는다.
  SDK 의 자동 함수 실행(automatic_function_calling)은 끈다: 도구는 우리 코드가 사용자 토큰으로 실행해야 한다.
- 생각 서명(thought signature): 도구를 부른 모델 응답은 **원본 Content 그대로** 다음 요청에 붙여야 한다
  (부품을 다시 만들면 서명이 빠져 400). 그래서 model_turn 에 raw 를 보관한다.
- 캐시: Gemini 4 는 암시적(implicit) 캐시만 있고 최소 4,096 토큰부터 걸린다. 우리 고정 앞부분(시스템 프롬프트
  + 도구 설명)은 약 2,300 토큰이라 캐시가 안 걸릴 가능성이 크다 → 비용 추정은 캐시 없이 한다.
  그래도 바뀌지 않는 내용을 앞에 두는 순서는 지켜 둔다(나중에 길어지면 바로 캐시된다).
- 거절: finish_reason 이 SAFETY / PROHIBITED_CONTENT 등이면 안내 문구로 바꾼다.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.ai.tools import ToolExecutor

DEFAULT_MODEL = "gemini-3.5-flash-lite"  # 전체 평가 후 기본값 (docs/ai/README.md 3장)
COMPARE_MODEL = "gemini-helium"  # 비교용 (더 비싸고 느림)

# 100만 토큰당 달러, 유료(Standard) 등급 (ai.google.dev/gemini-api/docs/pricing, 2027-01-02 확인)
# cache_read = 암시적 캐시 적중 가격. 2027-01-12 부터 Gemini 4 의 캐시 쓰기는 입력의 1.25배.
PRICES = {
    "gemini-helium": {"in": 1.50, "out": 7.50, "cache_read": 0.075, "cache_write": 1.875},
    "gemini-3.5-flash-lite": {"in": 0.30, "out": 2.50, "cache_read": 0.03, "cache_write": 0.30},
    "gemini-4-neon": {"in": 3.00, "out": 15.00, "cache_read": 0.15, "cache_write": 3.75},
}

RETRIES = 5  # 일시 오류 재시도 횟수 (503/500: 2, 4, 8, 16, 32초 / 429: 서버가 알려 준 대기 시간)
MAX_RETRY_DELAY_S = (
    90  # 429 가 이보다 길게 기다리라고 하면(하루 한도 소진 등) 기다리지 않고 실패시킨다
)


class QuotaExhausted(RuntimeError):
    """하루 한도처럼 오래 기다려야 풀리는 429. 평가 러너는 여기서 멈추고 나중에 --resume 으로 잇는다."""


def _retry_delay_s(exc: Any) -> float | None:
    """429 응답의 RetryInfo.retryDelay ("37s") 를 초로."""
    try:
        for d in (exc.details or {}).get("error", {}).get("details", []):
            if str(d.get("@type", "")).endswith("RetryInfo"):
                return float(str(d.get("retryDelay", "0s")).rstrip("s"))
    except (AttributeError, ValueError, TypeError):
        return None
    return None


REFUSAL_REASONS = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION", "MODEL_ARMOR"}


@dataclass
class Usage:
    input_tokens: int = 0  # 캐시되지 않은 입력
    output_tokens: int = 0  # 답 + 생각 토큰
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
    raw: Any  # 다음 요청에 그대로 돌려줄 모델 응답 원본 (Gemini: types.Content)
    text: str
    tool_uses: list[dict[str, Any]]  # [{"id", "name", "input"}]
    stop_reason: str  # end_turn | tool_use | max_tokens | refusal
    usage: Usage


class LlmClient(Protocol):
    def stream(
        self,
        *,
        model: str,
        system: list[str],
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        effort: str,
    ) -> Iterator[tuple[str, Any]]:
        """("text", 글자조각)* 다음 마지막에 ("turn", ModelTurn) 하나."""
        ...


# ------------------------------------------------------------------ Gemini


def _gemini_contents(messages: list[dict[str, Any]]) -> list[Any]:
    from google.genai import types

    out = []
    for m in messages:
        role = m["role"]
        if role == "user":
            out.append(types.Content(role="user", parts=[types.Part(text=m["content"])]))
        elif role == "assistant":
            out.append(types.Content(role="model", parts=[types.Part(text=m["content"])]))
        elif role == "model_turn":
            out.append(m["raw"])  # 생각 서명을 지키려고 원본 그대로
        elif role == "tool_results":
            out.append(
                types.Content(
                    role="user",
                    parts=[
                        types.Part.from_function_response(
                            name=r["name"],
                            response={"error" if r["is_error"] else "result": _json(r["output"])},
                            id=r["id"],
                        )
                        for r in m["results"]
                    ],
                )
            )
    return out


def _json(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return text


def gemini_tools(tools: list[dict[str, Any]]) -> list[Any]:
    from google.genai import types

    if not tools:
        return []
    return [
        types.Tool(
            function_declarations=[
                types.FunctionDeclaration(
                    name=t["name"],
                    description=t["description"],
                    parameters_json_schema=t["input_schema"],
                )
                for t in tools
            ]
        )
    ]


def _usage_of(u: Any) -> Usage:
    if u is None:
        return Usage()
    prompt = u.prompt_token_count or 0
    cached = u.cached_content_token_count or 0
    return Usage(
        input_tokens=max(prompt - cached, 0) + (u.tool_use_prompt_token_count or 0),
        output_tokens=(u.candidates_token_count or 0) + (u.thoughts_token_count or 0),
        cache_read=cached,
    )


@dataclass
class GeminiLlm:
    """실제 Gemini API (공식 Python SDK `google-genai`, generateContent 스트리밍)."""

    api_key: str
    max_output_tokens: int = 8192
    _client: Any = None

    @property
    def client(self):
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def stream(self, *, model, system, messages, tools, effort):
        from google.genai import errors as genai_errors
        from google.genai import types

        config = types.GenerateContentConfig(
            system_instruction="\n\n".join(system),
            max_output_tokens=self.max_output_tokens,
            thinking_config=types.ThinkingConfig(thinking_level=effort.upper()),
        )
        if tools:
            config.tools = gemini_tools(tools)
            config.tool_config = types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(mode="VALIDATED")
            )
            config.automatic_function_calling = types.AutomaticFunctionCallingConfig(disable=True)

        parts: list[Any] = []
        usage_meta = None
        finish = None
        for attempt in range(RETRIES + 1):
            tried = time.perf_counter()
            try:
                for chunk in self.client.models.generate_content_stream(
                    model=model, contents=_gemini_contents(messages), config=config
                ):
                    usage_meta = chunk.usage_metadata or usage_meta
                    if chunk.prompt_feedback and chunk.prompt_feedback.block_reason:
                        finish = "refusal"
                    for cand in chunk.candidates or []:
                        if cand.finish_reason:
                            finish = cand.finish_reason.name
                        for part in (cand.content.parts if cand.content else None) or []:
                            parts.append(part)  # 생각 서명이 붙은 부품을 합치지 않고 그대로 모은다
                            if part.text and not part.thought:
                                yield "text", part.text
                break
            except genai_errors.APIError as exc:
                # 첫 글자가 나가기 전의 일시 오류(503 혼잡, 429 분당 한도, 500)만 잠깐 쉬고 다시 시도한다.
                # 글자가 이미 나갔으면 다시 시작하면 답이 두 번 보이므로 그대로 실패시킨다.
                if parts or exc.code not in (429, 500, 503) or attempt == RETRIES:
                    raise
                wait = 2.0 * 2**attempt
                if exc.code == 429:
                    delay = _retry_delay_s(exc)
                    if delay is not None and delay > MAX_RETRY_DELAY_S:
                        raise QuotaExhausted(f"429 한도 소진 ({delay:.0f}초 뒤 풀림)") from exc
                    wait = max(wait, (delay or 0) + 1)
                time.sleep(wait)
                # 헛된 시도 시간 + 기다린 시간. run_agent 가 "재시도를 뺀 지연" 을 따로 계산하는 데 쓴다
                yield "retry", (time.perf_counter() - tried) * 1000
        uses = [
            {"id": p.function_call.id or f"call_{i}", "name": p.function_call.name,
             "input": dict(p.function_call.args or {})}
            for i, p in enumerate(parts)
            if p.function_call
        ]  # fmt: skip
        if finish in REFUSAL_REASONS or finish == "refusal":
            stop = "refusal"
        elif finish == "MAX_TOKENS":
            stop = "max_tokens"
        else:
            stop = "tool_use" if uses else "end_turn"
        yield (
            "turn",
            ModelTurn(
                raw=types.Content(role="model", parts=parts),
                text="".join(p.text for p in parts if p.text and not p.thought),
                tool_uses=uses,
                stop_reason=stop,
                usage=_usage_of(usage_meta),
            ),
        )


# ------------------------------------------------------------------ 가짜 모델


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
            {"id": f"call_{len(self.requests)}_{i}", "name": u["name"], "input": u["input"]}
            for i, u in enumerate(step.get("tool_uses") or [])
        ]
        yield (
            "turn",
            ModelTurn(
                raw={"text": text, "tool_uses": uses},
                text=text,
                tool_uses=uses,
                stop_reason=step.get("stop_reason") or ("tool_use" if uses else "end_turn"),
                usage=Usage(**(step.get("usage") or {})),
            ),
        )


# ------------------------------------------------------------------ 도구 반복


@dataclass
class AgentResult:
    text: str = ""
    usage: Usage = field(default_factory=Usage)
    ttft_ms: float | None = None  # 첫 글자가 나온 시각 (요청 시작부터)
    total_ms: float = 0.0
    rounds: int = 0
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    stop_reason: str = ""
    retries: int = 0  # 일시 오류(503/429/500) 재시도 횟수
    retry_ms: float = 0.0  # 재시도로 잃은 시간 합계
    retry_ms_before_first_text: float = 0.0

    @property
    def ttft_clean_ms(self) -> float | None:
        """재시도로 잃은 시간을 뺀 TTFT (무료 등급 혼잡의 영향을 걷어 낸 값)."""
        return None if self.ttft_ms is None else self.ttft_ms - self.retry_ms_before_first_text

    @property
    def total_clean_ms(self) -> float:
        return self.total_ms - self.retry_ms


REFUSAL_TEXT = (
    "이 질문에는 답을 드리기 어려워요. 걱정되는 증상이 있으면 시술 병원이나 의료진과 상담해 주세요."
)


def run_agent(
    llm: LlmClient,
    *,
    model: str,
    system: list[str],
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
            elif kind == "retry":
                result.retries += 1
                result.retry_ms += value
                if result.ttft_ms is None:
                    result.retry_ms_before_first_text += value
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
        messages.append({"role": "model_turn", "raw": turn.raw, "tool_uses": turn.tool_uses})
        results = []
        for use in turn.tool_uses:
            yield "tool", use["name"]
            out, is_error = executor.run(use["name"], dict(use["input"] or {}))
            result.tool_calls.append(
                {"name": use["name"], "input": use["input"], "error": is_error}
            )
            results.append(
                {"id": use["id"], "name": use["name"], "output": out, "is_error": is_error}
            )
        # 여러 도구 결과는 한 메시지에 모아서 돌려준다
        messages.append({"role": "tool_results", "results": results})
        if result.text and not result.text.endswith("\n"):
            result.text += "\n"
            yield "text", "\n"
    result.total_ms = (time.perf_counter() - started) * 1000
    yield "done", result


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
