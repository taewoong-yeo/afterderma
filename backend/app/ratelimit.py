"""요청 한도(rate limit).

왜 메모리 카운터가 아니라 DB 로 세나?
- Vercel 서버리스는 요청마다 다른 인스턴스가 뜰 수 있어서 메모리 카운터가 공유되지 않는다.
- 업로드/채팅은 어차피 DB 에 행이 남는다 (diary_checkups, chat_attachments, chat_messages).
  "최근 1시간 동안 내가 만든 행 수"를 세면 별도 저장소(Redis) 없이 정확한 한도가 된다.
- RLS 때문에 본인 행만 세어진다.
"""

from collections.abc import Sequence
from datetime import timedelta

from app.errors import ApiError
from app.supa import Db, Filter
from app.timeutil import now_kst, parse_ts


def enforce(
    db: Db,
    table: str,
    *,
    user_id: str,
    limit: int,
    window: timedelta,
    extra: Sequence[Filter] = (),
    message: str,
) -> None:
    since = now_kst() - window
    rows = db.select(
        table,
        [("user_id", "eq", user_id), ("created_at", "gte", since.isoformat()), *extra],
        columns="created_at",
        order=[("created_at", False)],
        limit=limit,
    )
    if len(rows) < limit:
        return
    # 가장 오래된 기록이 창 밖으로 나가는 시각까지 기다리면 된다.
    oldest = parse_ts(rows[0]["created_at"])
    retry_after = max(1, int((oldest + window - now_kst()).total_seconds()) + 1)
    raise ApiError(429, "RATE_LIMITED", message, headers={"Retry-After": str(retry_after)})
