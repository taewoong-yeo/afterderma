"""라우터 여러 곳에서 쓰는 작은 도구들."""

import base64
import binascii

from app.errors import bad_request

SIGNED_URL_TTL = 600  # 서명 URL 유효 시간(초). openapi: "모든 이미지 URL 은 10분 서명 URL"
POLICY_VERSION = "2026-12"


def encode_cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(f"o:{offset}".encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> int:
    """next_cursor 는 "다음 페이지 시작 위치"를 감싼 불투명 문자열이다 (D-15).

    MVP 는 offset 방식. 목록이 수십 건 수준이라 충분하고, 나중에 (created_at, id) 기반으로
    바꿔도 프론트는 문자열을 그대로 돌려보내기만 하므로 영향이 없다.
    """
    if not cursor:
        return 0
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        prefix, value = raw.split(":", 1)
        offset = int(value)
        if prefix != "o" or offset < 0:
            raise ValueError
        return offset
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise bad_request("cursor 값이 올바르지 않습니다.", "cursor") from exc


def won_short(amount: int) -> str:
    """220000 -> "22만원", 1500 -> "1,500원"."""
    if amount >= 10000:
        man = amount / 10000
        return f"{man:,.0f}만원" if man >= 10 or man == int(man) else f"{man:,.1f}만원"
    return f"{amount:,}원"


def div_round(a: int, b: int) -> int:
    """정수 나눗셈 반올림 (0.5 는 올림). 파이썬 round() 는 짝수 쪽으로 반올림해서 쓰지 않는다."""
    return (2 * a + b) // (2 * b)
