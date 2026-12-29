"""시간 유틸. 날짜는 모두 한국 시간(Asia/Seoul) 기준 달력 날짜로 계산한다.

한국은 서머타임이 없어서 +09:00 고정 오프셋으로 충분하다.
(zoneinfo 를 쓰면 Windows 처럼 tz 데이터가 없는 환경에서 별도 패키지가 필요해진다.)
"""

from datetime import UTC, date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9), "KST")


def now_kst() -> datetime:
    return datetime.now(KST)


def today_kst() -> date:
    return now_kst().date()


def iso(dt: datetime) -> str:
    """DB 에서 온 timestamptz(UTC) 를 +09:00 ISO 문자열로."""
    return dt.astimezone(KST).isoformat(timespec="seconds")


def parse_ts(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    # PostgREST 는 "2026-12-29T01:02:03.123456+00:00" 형식을 준다
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def iso_ts(value: str | datetime) -> str:
    return iso(parse_ts(value))


def parse_date(value: str | date) -> date:
    return value if isinstance(value, date) else date.fromisoformat(value[:10])
