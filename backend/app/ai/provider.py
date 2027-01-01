"""AI 공급자 인터페이스 (decisions.md D-4).

라우터는 `AIProvider` 만 알고, 실제 구현이 mock 인지 LLM 인지는 모른다.
나중에 LLM/Vision 공급자가 정해지면 같은 메서드를 가진 클래스를 하나 더 만들고
`get_provider()` 가 그것을 돌려주게 바꾸면 된다. 라우터 코드는 그대로다.

MockProvider 규칙
- 결과 모양은 openapi.yaml 과 정확히 같다.
- 같은 입력이면 항상 같은 결과(결정적). 테스트와 화면 확인이 쉬워진다.
- 숫자는 그럴듯하게 만들되 `model_version = "mock-v0"` 로 mock 임을 남긴다.
- 의료법 가드레일: 진단·처방·효과 보장 표현을 쓰지 않는다. "기록" 과 "일반 관리 수칙" 만 말한다.
"""

from dataclasses import dataclass, field
from typing import Annotated, Any, Protocol

from fastapi import Depends

from app.ai.quote_mock import ChatTurn, QuoteContext, mock_ocr, plan_turn
from app.config import Settings, get_settings
from app.errors import ApiError

MOCK_MODEL_VERSION = "mock-v0"


@dataclass
class VisionInput:
    day_offset: int
    alignment: dict[str, Any] | None
    # 다이어리 시술들의 원리 행 (procedure_principles). 관리 수칙 문구에 쓴다.
    principles: list[dict[str, Any]] = field(default_factory=list)
    image_width: int = 0
    image_height: int = 0


class AIProvider(Protocol):
    name: str

    def judge_checkup(self, inp: VisionInput) -> dict[str, Any]:
        """경과 사진 판독. openapi VisionVerdict 모양의 dict 를 돌려준다."""
        ...

    def read_attachment(self, attachment: dict[str, Any]) -> dict[str, Any]:
        """견적서 사진 OCR. chat_attachments 행을 받아 {"text": ..., "model_version": ...} 를 돌려준다."""
        ...

    def chat_turn(self, ctx: QuoteContext, has_attachment: bool) -> ChatTurn:
        """견적 검증 채팅 한 턴: 진행 단계, 역질문 또는 리포트, 답변 문장."""
        ...


# D+n 별 "붉은기 완화 정도" 예시 곡선 (기준 사진 D-0 은 비교 대상이 없어 null)
_RELIEF_BY_DAY = {0: None, 1: 35, 4: 72, 28: 94}
_EMBOSSING_BY_DAY = {
    0: "시술 전 기준 사진으로 저장했어요.",
    1: "주사 자국과 붓기가 보이는 시기예요.",
    4: "양 볼 주사 자국이 대부분 옅어졌어요.",
    28: "D-0 사진과 비교해 표면 자국이 거의 보이지 않아요.",
}


class MockProvider:
    name = "mock"

    def read_attachment(self, attachment: dict[str, Any]) -> dict[str, Any]:
        return mock_ocr(attachment["storage_path"], int(attachment.get("size_bytes") or 0))

    def chat_turn(self, ctx: QuoteContext, has_attachment: bool) -> ChatTurn:
        return plan_turn(ctx, has_attachment)

    def judge_checkup(self, inp: VisionInput) -> dict[str, Any]:
        meta = inp.alignment or {}
        score = meta.get("landmark_match_score")
        ghost_on = bool(meta.get("ghost_guide_on"))

        if inp.day_offset == 0:
            confidence = "HIGH"
            match_rate = None
        else:
            match_rate = round(float(score) * 100) if score is not None else None
            if score is None:
                confidence = "LOW"
            elif score >= 0.85 and ghost_on:
                confidence = "HIGH"
            elif score >= 0.6:
                confidence = "MEDIUM"
            else:
                confidence = "LOW"

        relief = _RELIEF_BY_DAY.get(inp.day_offset)
        if relief is not None and confidence == "LOW":
            relief = None  # 구도가 많이 다르면 비교 수치를 내지 않는다

        return {
            "confidence": confidence,
            "match_rate_percent": match_rate,
            "redness_relief_percent": relief,
            "embossing_status": _EMBOSSING_BY_DAY.get(inp.day_offset),
            "care_precaution": _care_text(inp),
            "model_version": MOCK_MODEL_VERSION,
        }


def _care_text(inp: VisionInput) -> str | None:
    if inp.day_offset == 0:
        return "시술 전후 관리 방법은 시술 병원의 안내문을 먼저 확인하세요."
    if inp.day_offset >= 28:
        return "자외선 차단제를 꾸준히 바르고, 궁금한 점은 시술 병원에 문의하세요."
    longest = max((p.get("downtime_days_max") or 0 for p in inp.principles), default=0)
    labels = [p["downtime_label"] for p in inp.principles if p.get("downtime_label")]
    if inp.day_offset <= longest and labels:
        label = "·".join(dict.fromkeys(labels))
        return (
            f"{label} 이 보일 수 있는 기간이에요. 병원 안내에 따라 세안·메이크업을 하고, "
            "사우나·강한 마사지는 피하세요."
        )
    return "가벼운 세안·메이크업은 병원 안내에 따라 하고, 2주간 사우나·강한 마사지는 피하세요."


def get_provider(settings: Annotated[Settings, Depends(get_settings)]) -> AIProvider:
    """AI_PROVIDER 환경 변수로 고른다. 기본은 mock (운영 동작이 바뀌지 않게)."""
    if settings.ai_provider == "claude":
        if not settings.anthropic_api_key:
            raise ApiError(
                503,
                "AI_UNAVAILABLE",
                "AI_PROVIDER=claude 인데 ANTHROPIC_API_KEY 가 설정되지 않았습니다.",
            )
        from app.ai.claude_provider import ClaudeProvider

        return ClaudeProvider(settings)
    return MockProvider()
