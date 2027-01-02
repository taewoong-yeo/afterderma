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

# 내보내는 문장 안전망 (LLM 답을 사용자에게 보내기 직전).
#
# 예전에는 금지 표현 "부분만" 다른 말로 바꿨다. 그랬더니
#   "100% 효과를 보장하거나 단정 짓기는 어려우며" → "100% 효과는 사람마다 달라요하거나 …"
# 처럼 문장이 깨졌고, 애초에 "보장할 수 없다" 는 **부정** 문장이라 바꿀 필요도 없었다.
# 그래서 이제는 (1) 문장 단위로 보고 (2) 부정 문장이면 그대로 두고 (3) 단정 문장이면 문장 전체를
# 안전한 한 문장으로 바꾼다.
_OUTPUT_RULES = [
    (
        re.compile(r"(진단|처방)(합니다|해 드립니다|해 드릴게요|드릴게요)"),
        "진단이나 처방은 말씀드릴 수 없어요.",
    ),
    (
        re.compile(r"효과(가|를|는)?\s*(보장|확실)|100\s*%\s*효과|확실히\s*(없어|좋아|개선|사라)"),
        "효과는 사람마다 달라요.",
    ),
    (
        re.compile(r"(이|그|저)\s*병원(을|으로)\s*(추천|가\s*보세요|가세요)"),
        "병원 선택은 직접 비교해 결정하세요.",
    ),
    (re.compile(r"재시술이\s*필요합니다"), "궁금한 점은 시술 병원에 문의하세요."),
]

# "보장하기 어렵다", "추천할 수 없어요", "단정 짓기는 어려우며" 처럼 금지 표현을 **부정**하는 문장
_NEGATED = re.compile(
    # "확실히 없어져요" 의 "없어" 는 부정이 아니므로 확실은 빼고, 없다는 어미까지 본다
    r"(보장|추천|진단|처방|단정)[\w ]{0,8}?(어렵|어려|없어요|없습니다|없다|없으|없고|없는|않|못|힘들)"
    r"|아니에요|아닙니다|아니며|금지"
)

# 시스템 프롬프트·내부 계획이 답에 새어 나온 흔적 (평가 q30 에서 실제로 나옴:
# "반드시 지킬 것 #5: …", "의료법 #1: …", "따라서:" 같은 계획 메모가 답 앞에 붙었다)
_LEAK = re.compile(
    r"반드시\s*지킬\s*것|의료법\s*#\s*\d|(^|\s)#\d\s*:|##\s*(할 수 있는 일|근거 쓰는 법|답변 모양)"
    r"|</?(user_context|knowledge|quote_report|doc)\b|user_context|시스템\s*프롬프트|이\s*지시문"
    r"|위험\s*신호\s*감지\s*:|^\s*따라서\s*:|\s->\s|법적\s*문구\s*포함"
)

# 위험 신호(사용자 문장). 모델이 안내를 빠뜨리거나 위 누출 필터가 그 문장을 지워도
# 코드가 항상 맨 앞에 긴급 안내를 붙인다 (프롬프트 규칙 5를 코드로 한 번 더).
_RED_FLAGS = re.compile(
    r"하얗게|허옇게|보라색|시퍼렇|검게\s*변|숨\s*(이|쉬기)|삼키|시야|(눈|앞)이\s*(안|잘\s*안)\s*보|"
    r"고열|고름|점점\s*(더\s*)?(아파|심해)|마비|말하기\s*어렵"
)
URGENT_LINE = "지금 바로 시술 병원이나 응급실에 연락하세요."
_URGENT_DUP = re.compile(
    r"[ \t]*지금 바로[^.!?\n]{0,25}(병원|응급실)[^.!?\n]{0,15}연락(하세요|해\s*주세요)[.!]*"
)

_WORD = re.compile(r"[가-힣A-Za-z]")
# 문장 끝: ? ! 줄바꿈, 그리고 숫자 바로 뒤가 아닌 마침표 ("1. 항목", "4.5mm" 의 점은 문장 끝이 아니다)
_END = re.compile(r"[?!\n]|(?<!\d)\.")
_SENTENCE = re.compile(r"(?:[^.?!\n]|(?<=\d)\.)*(?:[?!]+|(?<!\d)\.+|\n|$)")


def _last_end(buf: str) -> int:
    ends = [m.end() for m in _END.finditer(buf)]
    return ends[-1] if ends else -1


def is_forbidden_ask(text: str) -> bool:
    return any(re.search(p, text) for p in _FORBIDDEN_ASKS)


def is_red_flag(text: str) -> bool:
    return bool(_RED_FLAGS.search(text))


def is_negated(sentence: str) -> bool:
    return bool(_NEGATED.search(sentence))


def is_leak(sentence: str) -> bool:
    return bool(_LEAK.search(sentence))


class _Cleaner:
    """문장을 차례로 받아 거른다. 누출(leak)이 보이면 **그 줄 끝까지** 버린다.

    "의료법 #1: 진단하지 않는다. \"부작용이 맞아요\" 금지." 처럼 한 줄의 누출이 마침표로 두 문장으로
    나뉘어도 뒷부분까지 지우려고 "줄 끝까지 버리는 중" 상태를 들고 다닌다 (스트림 조각 사이에서도 유지).
    """

    def __init__(self):
        self.skip_line = False

    def clean(self, sentence: str) -> str:
        ends_line = sentence.endswith("\n")
        if self.skip_line or is_leak(sentence):
            self.skip_line = not ends_line
            return "\n" if ends_line else ""
        if not sentence.strip():
            return sentence
        if not _WORD.search(sentence):  # "2.**" 처럼 글자 없이 남은 찌꺼기
            return "\n" if ends_line else ""
        tail = sentence[len(sentence.rstrip()) :]  # 줄바꿈·공백은 그대로 둔다
        for pattern, safe in _OUTPUT_RULES:
            if pattern.search(sentence) and not is_negated(sentence):
                lead = sentence[: len(sentence) - len(sentence.lstrip())]
                return f"{lead}{safe}{tail}"
        return sentence

    def text(self, text: str) -> str:
        return "".join(self.clean(x) for x in _SENTENCE.findall(text))


def sanitize(text: str) -> str:
    return _Cleaner().text(text)


def sanitize_stream(chunks: Iterable[str]) -> Iterator[str]:
    """LLM 이 글자 조각으로 흘려보내는 답을 문장 단위로 모아서 거른다.

    조각 단위로 거르면 "진단합" + "니다" 처럼 금지 표현이 두 조각에 걸쳐 빠져나간다.
    그래서 문장 끝(. ? ! 줄바꿈)이 나올 때까지 모았다가 거른 뒤 내보낸다.
    """
    cleaner = _Cleaner()
    buf = ""
    for chunk in chunks:
        buf += chunk
        cut = _last_end(buf)
        # 숫자로 끝나면 "3" + ".5mm" 처럼 다음 조각에서 숫자가 이어질 수 있어 기다린다
        if cut > 0 and not buf[:cut].rstrip(".").endswith(tuple("0123456789")):
            out, buf = buf[:cut], buf[cut:]
            cleaned = cleaner.text(out)
            if cleaned:
                yield cleaned
    if buf:
        cleaned = cleaner.text(buf)
        if cleaned:
            yield cleaned


def guarded_stream(chunks: Iterable[str], user_message: str) -> Iterator[str]:
    """사용자에게 나가는 LLM 답의 전체 안전망: 긴급 안내 → 문장 필터 → 끝의 고지 문구."""
    sent: list[str] = []
    if is_red_flag(user_message):
        head = f"{URGENT_LINE}\n\n"
        sent.append(head)
        yield head
    newlines = 2 if sent else 0  # 지금까지 끝에 붙은 줄바꿈 수 (빈 줄이 3줄 넘게 쌓이지 않게)
    for piece in sanitize_stream(chunks):
        if sent:  # 맨 앞에 붙인 긴급 안내를 모델이 거의 그대로 또 말하면 한 번만 남긴다
            piece = _URGENT_DUP.sub("", piece)
        keep = []
        for ch in piece:
            if ch == "\n":
                if newlines >= 2:
                    continue
                newlines += 1
            elif not ch.isspace():
                newlines = 0
            keep.append(ch)
        piece = "".join(keep)
        if piece:
            sent.append(piece)
            yield piece
    if DISCLAIMER not in "".join(sent):
        yield "\n" * max(0, 2 - newlines) + DISCLAIMER


def sentences(text: str) -> list[str]:
    """문장 단위로 자르기 (평가 채점도 같은 규칙을 쓴다)."""
    return [x for x in _SENTENCE.findall(text) if x.strip()]
