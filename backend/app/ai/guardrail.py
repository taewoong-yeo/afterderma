"""의료법 가드레일 (review.md R-2).

"LLM 에게 부탁" 만으로는 부족해서, 내보내기 직전에 코드로 한 번 더 거른다.
- 진단·처방처럼 보이는 말 금지 (의료법 제27조 제1항: 비의료인 의료행위)
- 특정 병원으로 유도 금지 (제27조 제3항: 환자 유인·알선)
- 효과 보장 표현 금지

규칙은 단순한 문자열 목록이다. 출시 전에 법률 검토를 받아 목록을 늘린다.
"""

import re
from collections.abc import Iterable, Iterator

DISCLAIMER = "본 정보는 의학적 진단이나 처방이 아니며, 시술 결정은 반드시 의료진과 상담하세요."

GUARD_REPLY = (
    "저는 진단이나 처방, 특정 병원 추천은 할 수 없어요. "
    "대신 가져오신 견적의 시술 구성과 내 기록(지난 시술·일정)과 겹치는 부분을 정리해 드릴게요. "
    "증상이 걱정되면 시술 병원이나 의료진과 꼭 상담하세요."
)

# 사용자가 이런 것을 물으면 리포트 대신 안내 문구로 답한다
_FORBIDDEN_ASKS = [
    r"진단",
    r"처방",
    r"(무슨|어떤|먹을)\s*약",
    r"약\s*(먹|발라|처방)",
    r"병원\s*(추천|소개|알려)",
    r"(어디|어느\s*병원)(가|이)\s*(싸|저렴|잘|좋)",
    r"싼\s*(곳|병원)",
    r"(염증|부작용|감염)\s*(인가|인지|맞나|같아)",
]

# 내보내는 문장에서 이런 표현은 바꾸거나 지운다 (안전망)
_OUTPUT_REWRITES = [
    (re.compile(r"(진단|처방)(합니다|해 드립니다|드릴게요)"), "말씀드릴 수 없어요"),
    (re.compile(r"효과(가|를)?\s*보장"), "효과는 사람마다 달라요"),
    (
        re.compile(r"(이|그|저)\s*병원(을|으로)\s*(추천|가세요)"),
        "병원 선택은 직접 비교해 결정하세요",
    ),
    (re.compile(r"재시술이\s*필요합니다"), "궁금한 점은 시술 병원에 문의하세요"),
]


def is_forbidden_ask(text: str) -> bool:
    return any(re.search(p, text) for p in _FORBIDDEN_ASKS)


def sanitize(text: str) -> str:
    for pattern, replacement in _OUTPUT_REWRITES:
        text = pattern.sub(replacement, text)
    return text


def sanitize_stream(chunks: Iterable[str]) -> Iterator[str]:
    """LLM 이 글자 조각으로 흘려보내는 답을 문장 단위로 모아서 거른다.

    조각 단위로 거르면 "진단합" + "니다" 처럼 금지 표현이 두 조각에 걸쳐 빠져나간다.
    그래서 문장 끝(. ? ! 줄바꿈)이 나올 때까지 모았다가 sanitize() 후 내보낸다.
    """
    buf = ""
    for chunk in chunks:
        buf += chunk
        cut = max(buf.rfind(ch) for ch in ".?!\n")
        if cut >= 0:
            out, buf = buf[: cut + 1], buf[cut + 1 :]
            yield sanitize(out)
    if buf:
        yield sanitize(buf)
