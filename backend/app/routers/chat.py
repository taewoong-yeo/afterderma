"""견적 검증 채팅 (openapi 4-1, 4-2, 채팅 목록/메시지, 리포트 다시 보기). 게스트도 쓸 수 있다.

SSE(Server-Sent Events) 로 한 턴을 흘려보낸다:
    session_init → agent_status* → (slot_elicitation | ui_quote_report?) → message_delta* → done
실패하면 어디서든 error 이벤트 후 끝난다. 스트림이 시작된 뒤에는 HTTP 상태를 바꿀 수 없기 때문이다.
세션/메시지/리포트는 mock 이어도 실제 DB 에 저장한다 (새로고침 후 이어보기, 다이어리 연결에 필요).
"""

import json
import logging
import time
import uuid
from collections.abc import Iterator
from datetime import date, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.ai.provider import AIProvider, get_provider
from app.ai.quote_mock import QuoteContext, Slots
from app.auth import GUEST_DENIED_MESSAGE, CurrentUser, User
from app.catalog import Catalog
from app.common import SIGNED_URL_TTL, decode_cursor, encode_cursor
from app.config import Settings, get_settings
from app.errors import ApiError, not_found
from app.images import clean_image, read_upload
from app.ratelimit import enforce
from app.routers.diaries import stored_recovery_factor
from app.timeutil import iso, iso_ts, now_kst, today_kst

log = logging.getLogger("afterderma")
router = APIRouter(tags=["Chat"])

ATTACH_BUCKET = "chat-attachments"
ATTACH_LIMIT = {True: 10, False: 30}  # 게스트 / 회원, 1시간
TURN_LIMIT = {True: 20, False: 100}  # 게스트 / 회원, 24시간


class ChatStreamRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: uuid.UUID | None = None
    message: str = Field(min_length=1, max_length=2000)
    attachment_id: uuid.UUID | None = None
    planned_procedure_date: date | None = None
    quick_reply_value: str | None = Field(default=None, max_length=100)


# ------------------------------------------------------------------ 4-1 첨부


@router.post("/chat/attachments", status_code=201)
def upload_attachment(user: User, file: Annotated[UploadFile, File()]):
    enforce(
        user.db,
        "chat_attachments",
        user_id=user.id,
        limit=ATTACH_LIMIT[user.is_guest],
        window=timedelta(hours=1),
        message=f"견적서 사진은 1시간에 {ATTACH_LIMIT[user.is_guest]}장까지 올릴 수 있어요.",
    )
    raw = read_upload(file, "file")
    # 견적서는 글자만 읽으면 되므로 작은 사진도 받는다 (얼굴 사진보다 최소 크기를 낮춤)
    clean = clean_image(raw, "file", min_side=32)
    attachment_id = str(uuid.uuid4())
    path = f"{user.id}/{attachment_id}.webp"
    storage = user.admin_storage()
    storage.upload(ATTACH_BUCKET, path, clean.data, clean.content_type)
    try:
        user.db.insert(
            "chat_attachments",
            {
                "id": attachment_id,
                "user_id": user.id,
                "storage_path": path,
                "mime_type": clean.content_type,
                "size_bytes": len(clean.data),
            },
        )
    except Exception:
        storage.remove(ATTACH_BUCKET, [path])
        raise
    url = user.storage.sign(ATTACH_BUCKET, [path], SIGNED_URL_TTL).get(path)
    return {
        "attachment_id": attachment_id,
        "preview_url": url,
        "expires_at": iso(now_kst() + timedelta(seconds=SIGNED_URL_TTL)),
    }


# ------------------------------------------------------------------ 4-2 스트림


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _chunks(text: str, size: int = 14) -> Iterator[str]:
    for i in range(0, len(text), size):
        yield text[i : i + size]


def report_view(row: dict) -> dict:
    payload = {k: v for k, v in (row.get("payload") or {}).items() if not k.startswith("_")}
    return {
        "report_id": row["id"],
        "session_id": row.get("session_id"),
        "created_at": iso_ts(row["created_at"]),
        **payload,
    }


def _member_context(user: CurrentUser) -> dict[str, Any]:
    """회원의 실제 기록: 시술 이력, 회복 중 다이어리, 다가오는 일정, 회복 계수."""
    db = user.db
    histories = db.select(
        "memory_histories",
        [("user_id", "eq", user.id)],
        columns="id,procedure_raw_name,catalog_id,performed_at,reaction_tags",
        order=[("performed_at", True)],
        limit=50,
    )
    diaries = db.select(
        "diaries",
        [("user_id", "eq", user.id), ("status", "eq", "IN_RECOVERY")],
        columns="id,performed_at",
        limit=20,
    )
    if diaries:
        procs = db.select(
            "diary_procedures",
            [("diary_id", "in", [d["id"] for d in diaries])],
            columns="diary_id,raw_name,catalog_id",
        )
        for d in diaries:
            d["procedures"] = [p for p in procs if p["diary_id"] == d["id"]]
    schedules = db.select(
        "schedules",
        [("user_id", "eq", user.id), ("event_date", "gte", str(today_kst()))],
        columns="id,title,event_date,importance",
        order=[("event_date", False)],
        limit=50,
    )
    return {
        "histories": histories,
        "recent_diaries": diaries,
        "schedules": schedules,
        "recovery_factor": stored_recovery_factor(db, user),
    }


@router.post("/chat/stream")
def stream_chat(
    user: User,
    body: ChatStreamRequest,
    provider: Annotated[AIProvider, Depends(get_provider)],
    settings: Annotated[Settings, Depends(get_settings)],
):
    db = user.db
    # 스트림을 열기 전에 확인할 수 있는 오류는 보통 HTTP 오류(404, 429)로 돌려준다.
    enforce(
        db,
        "chat_messages",
        user_id=user.id,
        limit=TURN_LIMIT[user.is_guest],
        window=timedelta(hours=24),
        extra=[("role", "eq", "USER")],
        message=f"상담은 하루 {TURN_LIMIT[user.is_guest]}번까지 할 수 있어요. 내일 다시 이용해 주세요.",
    )
    session = None
    if body.session_id:
        rows = db.select(
            "chat_sessions", [("id", "eq", str(body.session_id)), ("user_id", "eq", user.id)]
        )
        if not rows:
            raise not_found("채팅을 찾을 수 없습니다.")
        session = rows[0]
    attachment = None
    if body.attachment_id:
        rows = db.select(
            "chat_attachments", [("id", "eq", str(body.attachment_id)), ("user_id", "eq", user.id)]
        )
        if not rows:
            raise not_found("첨부한 사진을 찾을 수 없습니다.")
        attachment = rows[0]
    if session is None:
        session = db.insert(
            "chat_sessions", {"user_id": user.id, "title": body.message.strip()[:60]}
        )[0]

    delay = max(0, settings.chat_stream_delay_ms) / 1000

    def events() -> Iterator[str]:
        sid = session["id"]
        turn = int(session.get("last_turn_index") or 0) + 1
        try:
            yield sse("session_init", {"session_id": sid, "turn_index": turn})
            db.insert(
                "chat_messages",
                {
                    "session_id": sid,
                    "user_id": user.id,
                    "turn_index": turn,
                    "role": "USER",
                    "content": body.message,
                    "attachment_id": attachment["id"] if attachment else None,
                    "metadata": {"quick_reply_value": body.quick_reply_value}
                    if body.quick_reply_value
                    else {},
                },
            )

            ocr_text = None
            if attachment:
                ocr = attachment.get("ocr_result") or provider.read_attachment(attachment)
                ocr_text = ocr.get("text")
                db.update(
                    "chat_attachments",
                    {"session_id": sid, "ocr_result": ocr},
                    [("id", "eq", attachment["id"])],
                )

            last = db.select(
                "chat_messages",
                [("session_id", "eq", sid), ("role", "eq", "ASSISTANT")],
                columns="metadata",
                order=[("turn_index", True)],
                limit=1,
            )
            meta = last[0]["metadata"] if last else {}
            history = _history(db, sid, turn) if provider.name != "mock" else []
            ctx = QuoteContext(
                message=body.message,
                quick_reply_value=body.quick_reply_value,
                asked_slot=(meta.get("slot_elicitation") or {}).get("slot"),
                slots=Slots.from_dict(meta.get("slots")),
                ocr_text=ocr_text,
                planned_date=body.planned_procedure_date,
                today=today_kst(),
                catalog=Catalog.load(db, with_rules=True),
                is_guest=user.is_guest,
                db=db,
                user_id=user.id,
                history=history,
                **({} if user.is_guest else _member_context(user)),
            )
            result = provider.chat_turn(ctx, has_attachment=attachment is not None)

            for step, text in result.steps:
                yield sse("agent_status", {"step": step, "display_text": text})
                if delay:
                    time.sleep(delay * 4)
            if result.slot_elicitation:
                yield sse("slot_elicitation", result.slot_elicitation)

            report_id = None
            if result.report is not None:
                row = db.insert(
                    "quote_reports",
                    {
                        "user_id": user.id,
                        "session_id": sid,
                        "clinic_name": result.report["clinic_env"]["clinic_name"],
                        "quoted_price": result.report["price_analysis"]["quoted_price"],
                        "price_verdict": "UNKNOWN",
                        "summary": result.summary,
                        "payload": result.report,
                    },
                )[0]
                report_id = row["id"]
                yield sse("ui_quote_report", report_view(row))

            # 슬롯 질문은 slot_elicitation 이벤트의 question 으로 보여 주므로 글자 스트림은 생략한다.
            if result.text_stream is not None:
                # LLM 공급자: 모델이 만드는 대로 바로 흘려보낸다 (다 읽으면 result.text 가 채워진다)
                for piece in result.text_stream:
                    yield sse("message_delta", {"text": piece})
            elif not result.slot_elicitation:
                for piece in _chunks(result.text):
                    yield sse("message_delta", {"text": piece})
                    if delay:
                        time.sleep(delay)
            # 행동 도구가 만든 확인 카드. 사용자가 확인해야 저장된다 (POST .../actions/{action_id})
            for action in result.pending_actions:
                yield sse("ui_pending_action", {"session_id": sid, **_action_view(action)})

            db.insert(
                "chat_messages",
                {
                    "session_id": sid,
                    "user_id": user.id,
                    "turn_index": turn,
                    "role": "ASSISTANT",
                    "content": result.text,
                    "metadata": {
                        "slots": result.slots.to_dict(),
                        "slot_elicitation": result.slot_elicitation,
                        "report_id": report_id,
                        **(
                            {"pending_actions": result.pending_actions}
                            if result.pending_actions
                            else {}
                        ),
                        **({"ai": result.ai_meta} if result.ai_meta else {}),
                    },
                },
            )
            db.update(
                "chat_sessions",
                {"last_turn_index": turn, "last_message_at": now_kst()},
                [("id", "eq", sid)],
            )
            yield sse("done", {"session_id": sid, "draft_report_id": report_id})
        except Exception:
            log.exception("chat stream failed session=%s", sid)
            yield sse(
                "error",
                {
                    "code": "INTERNAL_ERROR",
                    "message": "답변을 만드는 중 문제가 생겼어요. 다시 시도해 주세요.",
                },
            )

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        # 프록시가 모아서 보내지 않도록(버퍼링 끄기) 알려 준다.
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _history(db, sid: str, turn: int) -> list[dict]:
    """같은 세션의 지난 대화(최근 6개). LLM 이 앞 내용을 기억하게 한다."""
    if turn <= 1:
        return []
    rows = db.select(
        "chat_messages",
        [("session_id", "eq", sid), ("turn_index", "lt", turn)],
        columns="turn_index,role,content",
        order=[("turn_index", True)],
        limit=6,
    )
    rows.sort(key=lambda m: (m["turn_index"], m["role"] != "USER"))
    out = [
        {"role": "user" if m["role"] == "USER" else "assistant", "content": m["content"]}
        for m in rows
        if m.get("content")
    ]
    while out and out[0]["role"] != "user":  # 첫 메시지는 user 여야 한다
        out.pop(0)
    return out


def _action_view(action: dict) -> dict:
    return {k: action[k] for k in ("action_id", "type", "title", "payload", "status")}


# ------------------------------------------------------------------ 확인 카드 처리


class ActionDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["CONFIRM", "DECLINE"]


@router.post("/chat/sessions/{session_id}/actions/{action_id}")
def decide_action(session_id: uuid.UUID, action_id: uuid.UUID, body: ActionDecision, user: User):
    """AI 가 만든 기록 초안을 사용자가 확인(저장)하거나 거절한다.

    AI 는 기록을 직접 쓰지 않는다. 여기서 **사용자 토큰**으로 저장하므로 RLS 가 본인 행만 허용한다.
    """
    db = user.db
    rows = db.select(
        "chat_messages",
        [("session_id", "eq", str(session_id)), ("role", "eq", "ASSISTANT")],
        columns="id,metadata",
        order=[("turn_index", True)],
        limit=50,
    )
    for msg in rows:
        meta = msg.get("metadata") or {}
        actions = meta.get("pending_actions") or []
        action = next((a for a in actions if a.get("action_id") == str(action_id)), None)
        if action is not None:
            break
    else:
        raise not_found("확인할 기록 초안을 찾을 수 없습니다.")
    if action["status"] != "PENDING":
        raise ApiError(409, "INVALID_PARAMETER", "이미 처리한 기록 초안입니다.")

    result: dict[str, Any] = {}
    if body.decision == "CONFIRM":
        if user.is_guest:
            raise ApiError(403, "GUEST_ACCESS_DENIED", GUEST_DENIED_MESSAGE)
        if action["type"] == "CREATE_DIARY":
            from app.routers.diaries import create_diary

            result = create_diary(user, dict(action["payload"]))
        elif action["type"] == "ADD_MEMORY_HISTORY":
            row = db.insert(
                "memory_histories",
                {"user_id": user.id, "source": "MANUAL", **action["payload"]},
            )[0]
            result = {"history_id": row["id"]}
        else:
            raise ApiError(400, "INVALID_PARAMETER", "알 수 없는 기록 초안입니다.")
    action["status"] = "CONFIRMED" if body.decision == "CONFIRM" else "DECLINED"
    db.update("chat_messages", {"metadata": meta}, [("id", "eq", msg["id"])])
    return {"action_id": str(action_id), "status": action["status"], **result}


# ------------------------------------------------------------------ 목록 / 메시지 / 리포트


@router.get("/chat/sessions")
def list_sessions(
    user: User,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: str | None = None,
):
    offset = decode_cursor(cursor)
    rows = user.db.select(
        "chat_sessions",
        [("user_id", "eq", user.id)],
        order=[("last_message_at", True)],
        limit=limit + 1,
        offset=offset,
    )
    has_more = len(rows) > limit
    rows = rows[:limit]
    reports = (
        user.db.select(
            "quote_reports",
            [("session_id", "in", [r["id"] for r in rows])],
            columns="id,session_id,created_at",
            order=[("created_at", True)],
        )
        if rows
        else []
    )
    latest: dict[str, str] = {}
    for r in reports:
        latest.setdefault(r["session_id"], r["id"])
    return {
        "items": [
            {
                "session_id": r["id"],
                "title": r.get("title"),
                "last_message_at": iso_ts(r["last_message_at"]),
                "latest_report_id": latest.get(r["id"]),
            }
            for r in rows
        ],
        "next_cursor": encode_cursor(offset + limit) if has_more else None,
    }


@router.get("/chat/sessions/{session_id}/messages")
def list_messages(session_id: uuid.UUID, user: User):
    db = user.db
    if not db.select(
        "chat_sessions", [("id", "eq", str(session_id)), ("user_id", "eq", user.id)], columns="id"
    ):
        raise not_found("채팅을 찾을 수 없습니다.")
    rows = db.select(
        "chat_messages", [("session_id", "eq", str(session_id))], order=[("turn_index", False)]
    )
    rows.sort(key=lambda m: (m["turn_index"], m["role"] != "USER"))
    att_ids = [m["attachment_id"] for m in rows if m.get("attachment_id")]
    paths: dict[str, str] = {}
    if att_ids:
        for a in db.select("chat_attachments", [("id", "in", att_ids)], columns="id,storage_path"):
            paths[a["id"]] = a["storage_path"]
    urls = user.storage.sign(ATTACH_BUCKET, list(paths.values()), SIGNED_URL_TTL)
    return {
        "session_id": str(session_id),
        "messages": [
            {
                "message_id": m["id"],
                "turn_index": m["turn_index"],
                "role": m["role"],
                "content": m["content"],
                "attachment_preview_url": urls.get(paths.get(m.get("attachment_id") or "", "")),
                "report_id": (m.get("metadata") or {}).get("report_id"),
                "created_at": iso_ts(m["created_at"]),
            }
            for m in rows
        ],
    }


@router.get("/quote-reports/{report_id}")
def get_quote_report(report_id: uuid.UUID, user: User):
    rows = user.db.select(
        "quote_reports", [("id", "eq", str(report_id)), ("user_id", "eq", user.id)]
    )
    if not rows:
        raise not_found("견적 리포트를 찾을 수 없습니다.")
    return report_view(rows[0])
