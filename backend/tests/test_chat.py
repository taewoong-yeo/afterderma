"""견적 검증 채팅 4-1, 4-2, 목록/메시지, 리포트 다시 보기."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from app.timeutil import today_kst
from tests.conftest import GUEST, GUEST_ID, MEMBER, MEMBER_ID, OTHER, new_uuid, png_bytes
from tests.test_auth import assert_error

STREAM = "/api/v1/chat/stream"
FULL_QUOTE = "강남 A의원에서 울쎄라 300샷 + 쥬베룩 2바이알 180만원 견적 받았어요"


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line)
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def chat(client, message, headers=MEMBER, **extra) -> list[tuple[str, dict]]:
    res = client.post(STREAM, json={"message": message, **extra}, headers=headers)
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("text/event-stream")
    assert res.headers["cache-control"] == "no-cache"
    return parse_sse(res.text)


def names(events):
    return [e for e, _ in events]


def data(events, name):
    return next(d for e, d in events if e == name)


# ------------------------------------------------------------------ 한 번에 다 말한 경우 → 리포트


def test_full_quote_makes_report_in_one_turn(client, store):
    planned = str(today_kst() + timedelta(days=7))
    events = chat(client, FULL_QUOTE, planned_procedure_date=planned)
    assert names(events)[0] == "session_init"
    assert names(events)[-1] == "done"
    order = [e for e in names(events) if e != "agent_status"]
    assert order[:2] == ["session_init", "ui_quote_report"]
    assert set(order[2:-1]) == {"message_delta"}
    steps = [d["step"] for e, d in events if e == "agent_status"]
    assert steps == ["MAPPING_PROCEDURES", "CHECKING_MEMORY", "CHECKING_SCHEDULE", "WRITING_REPORT"]

    report = data(events, "ui_quote_report")
    assert report["clinic_env"] == {
        "clinic_name": "강남 A의원",
        "tags": [],
        "price_verdict_label": "시세 비교 미제공",
    }
    assert report["price_analysis"] == {
        "quoted_price": 1_800_000, "regional_avg_sum": None, "diff_rate_percent": None, "verdict": "UNKNOWN",
    }  # fmt: skip
    layers = report["layer_distribution"]
    assert layers["smas"] == [
        {"name": "울쎄라 300샷", "depth_mm": 4.5, "principle": "고강도 집속 초음파(HIFU)"}
    ]
    assert layers["dermis"][0]["name"] == "쥬베룩 2바이알"
    assert layers["epidermis"] == [] and layers["has_redundant_overlap"] is False
    assert report["memory_warnings"] == []
    assert report["schedule_and_cooltime"] == {"downtime_conflicts": [], "cooltime_violations": []}
    assert "진단" in report["disclaimer"] and "_meta" not in report

    done = data(events, "done")
    assert done["draft_report_id"] == report["report_id"]
    text = "".join(d["text"] for e, d in events if e == "message_delta")
    assert "SMAS" in text and "가격은 지역 평균 자료가 없어" in text
    assert "평균 대비" not in text

    row = store.rows("quote_reports")[0]
    assert (
        row["user_id"] == MEMBER_ID
        and row["summary"] == "울쎄라 300샷 + 쥬베룩 2바이알 · 견적 180만원"
    )
    assert row["payload"]["_meta"]["procedures"][0] == {
        "name": "울쎄라 300샷", "shot_or_volume": "300샷", "shot_count": 300, "price": None,
    }  # fmt: skip
    msgs = store.rows("chat_messages")
    assert [(m["turn_index"], m["role"]) for m in msgs] == [(1, "USER"), (1, "ASSISTANT")]
    assert store.rows("chat_sessions")[0]["last_turn_index"] == 1


def test_report_to_diary_link(client, store):
    events = chat(client, FULL_QUOTE, planned_procedure_date=str(today_kst()))
    report_id = data(events, "done")["draft_report_id"]
    res = client.post(
        "/api/v1/diaries",
        json={"draft_report_id": report_id, "performed_at": str(today_kst())},
        headers=MEMBER,
    )
    assert res.status_code == 201, res.text
    diary = store.rows("diaries")[0]
    assert diary["clinic_name"] == "강남 A의원"
    assert diary["total_paid_cost"] == 1_800_000
    assert diary["title"] == "울쎄라 300샷 + 쥬베룩 2바이알"
    procs = store.rows("diary_procedures")
    assert procs[0]["shot_count"] == 300 and procs[0]["catalog_id"] == store.catalog_id("울쎄라")


# ------------------------------------------------------------------ 역질문 (slot filling)


def test_slot_elicitation_across_turns(client):
    first = chat(client, "견적 좀 봐 주세요")
    assert [e for e in names(first) if e != "agent_status"] == [
        "session_init",
        "slot_elicitation",
        "done",
    ]
    slot = data(first, "slot_elicitation")
    assert slot["slot"] == "PROCEDURE_ITEMS" and slot["allow_free_text"] is True
    assert {"label": "울쎄라", "value": "울쎄라"} in slot["options"]
    sid = data(first, "session_init")["session_id"]
    assert data(first, "done") == {"session_id": sid, "draft_report_id": None}

    second = chat(client, "울쎄라", session_id=sid, quick_reply_value="울쎄라")
    assert data(second, "session_init") == {"session_id": sid, "turn_index": 2}
    assert data(second, "slot_elicitation")["slot"] == "CLINIC_NAME"

    third = chat(client, "병원 이름은 건너뛸게요", session_id=sid, quick_reply_value="__SKIP__")
    assert data(third, "slot_elicitation")["slot"] == "QUOTED_PRICE"

    fourth = chat(client, "120", session_id=sid)  # 단위 없는 숫자 = 만원
    date_slot = data(fourth, "slot_elicitation")
    assert date_slot["slot"] == "PLANNED_DATE"
    assert len(date_slot["options"]) == 4

    pick = date_slot["options"][1]
    fifth = chat(client, pick["label"], session_id=sid, quick_reply_value=pick["value"])
    report = data(fifth, "ui_quote_report")
    assert report["clinic_env"]["clinic_name"] is None
    assert report["price_analysis"]["quoted_price"] == 1_200_000
    assert report["layer_distribution"]["smas"][0]["name"] == "울쎄라"


# ------------------------------------------------------------------ 회원 기록 사용


def test_member_memory_cooltime_and_schedule_conflicts(client, store):
    today = today_kst()
    shrink_day = today - timedelta(days=60)
    store.rows("memory_histories").append(
        {"id": "h1", "user_id": MEMBER_ID, "source": "MANUAL", "procedure_raw_name": "슈링크",
         "catalog_id": store.catalog_id("슈링크"), "performed_at": str(shrink_day),
         "reaction_tags": ["#볼패임느낌"], "created_at": "2026-01-01T00:00:00+00:00"}
    )  # fmt: skip
    planned = today + timedelta(days=3)
    store.rows("schedules").append(
        {"id": "s1", "user_id": MEMBER_ID, "title": "친구 결혼식", "event_date": str(planned + timedelta(days=2)),
         "importance": "HIGH", "created_at": "2026-01-01T00:00:00+00:00"}
    )  # fmt: skip
    store.rows("schedules").append(
        {"id": "s2", "user_id": MEMBER_ID, "title": "먼 일정", "event_date": str(planned + timedelta(days=30)),
         "importance": "HIGH", "created_at": "2026-01-01T00:00:00+00:00"}
    )  # fmt: skip
    # 남의 이력은 쓰지 않는다 (RLS)
    store.rows("memory_histories").append(
        {"id": "h2", "user_id": "someone-else", "source": "MANUAL", "procedure_raw_name": "울쎄라",
         "catalog_id": store.catalog_id("울쎄라"), "performed_at": str(today), "reaction_tags": []}
    )  # fmt: skip

    events = chat(client, "강남 A의원 울쎄라 300샷 150만원", planned_procedure_date=str(planned))
    report = data(events, "ui_quote_report")
    assert report["memory_warnings"] == [
        {"target_item": "울쎄라 300샷", "matched_history_id": "h1",
         "matched_past_item": f"슈링크 ({shrink_day.isoformat()[:7]})",
         "shared_principle": "고강도 집속 초음파(HIFU)", "past_tags": ["#볼패임느낌"]}
    ]  # fmt: skip
    assert report["schedule_and_cooltime"]["cooltime_violations"] == [
        {"target_item": "울쎄라 300샷", "elapsed_days": 63, "recommended_min_days": 180,
         "available_from": str(shrink_day + timedelta(days=180))}
    ]  # fmt: skip
    conflict = report["schedule_and_cooltime"]["downtime_conflicts"]
    assert conflict == [
        {"schedule_id": "s1", "schedule_title": "친구 결혼식", "schedule_date": str(planned + timedelta(days=2)),
         "causing_item": "울쎄라 300샷", "expected_downtime": "평균 0~3일 (붓기·뻐근함)", "risk_level": "HIGH_RISK"}
    ]  # fmt: skip
    text = "".join(d["text"] for e, d in events if e == "message_delta")
    assert "권장 간격(180일)" in text and "친구 결혼식" in text


def test_redundant_overlap(client):
    report = data(
        chat(
            client,
            "울쎄라 300샷이랑 슈링크 400샷 50만원 강남 A의원",
            planned_procedure_date=str(today_kst()),
        ),
        "ui_quote_report",
    )
    assert report["layer_distribution"]["has_redundant_overlap"] is True
    assert len(report["layer_distribution"]["smas"]) == 2


# ------------------------------------------------------------------ 게스트, 가드레일, 오류


def test_guest_can_chat_but_gets_no_personal_checks(client, store):
    store.rows("memory_histories").append(
        {"id": "h1", "user_id": GUEST_ID, "source": "MANUAL", "procedure_raw_name": "슈링크",
         "catalog_id": store.catalog_id("슈링크"), "performed_at": str(today_kst()), "reaction_tags": []}
    )  # fmt: skip
    events = chat(client, FULL_QUOTE, headers=GUEST, planned_procedure_date=str(today_kst()))
    report = data(events, "ui_quote_report")
    assert report["memory_warnings"] == []
    assert report["schedule_and_cooltime"]["cooltime_violations"] == []
    text = "".join(d["text"] for e, d in events if e == "message_delta")
    assert "로그인하면" in text
    assert store.rows("quote_reports")[0]["user_id"] == GUEST_ID
    # 게스트도 자기 리포트/목록은 볼 수 있다
    rid = report["report_id"]
    assert client.get(f"/api/v1/quote-reports/{rid}", headers=GUEST).status_code == 200
    assert len(client.get("/api/v1/chat/sessions", headers=GUEST).json()["items"]) == 1
    # 하지만 리포트로 다이어리를 만들 수는 없다
    res = client.post(
        "/api/v1/diaries",
        json={"draft_report_id": rid, "performed_at": str(today_kst())},
        headers=GUEST,
    )
    assert_error(res, 403, "GUEST_ACCESS_DENIED")


@pytest.mark.parametrize(
    "message", ["이거 염증인가요?", "무슨 약 먹어야 해요", "강남에서 병원 추천해 주세요"]
)
def test_guardrail_refuses_diagnosis_prescription_and_clinic_inducement(client, message):
    events = chat(client, message)
    assert "ui_quote_report" not in names(events) and "slot_elicitation" not in names(events)
    text = "".join(d["text"] for e, d in events if e == "message_delta")
    assert "진단이나 처방, 특정 병원 추천은 할 수 없어요" in text
    assert data(events, "done")["draft_report_id"] is None


def test_unknown_or_foreign_session_is_404(client):
    first = chat(client, "견적 봐 주세요")
    sid = data(first, "session_init")["session_id"]
    assert_error(
        client.post(STREAM, json={"message": "hi", "session_id": sid}, headers=OTHER),
        404,
        "RESOURCE_NOT_FOUND",
    )
    assert_error(
        client.post(STREAM, json={"message": "hi", "session_id": new_uuid()}, headers=MEMBER),
        404,
        "RESOURCE_NOT_FOUND",
    )
    assert_error(
        client.get(f"/api/v1/chat/sessions/{sid}/messages", headers=OTHER),
        404,
        "RESOURCE_NOT_FOUND",
    )


def test_stream_validation(client):
    assert_error(
        client.post(STREAM, json={"message": ""}, headers=MEMBER), 400, "INVALID_PARAMETER"
    )
    assert_error(
        client.post(STREAM, json={"message": "x" * 2001}, headers=MEMBER), 400, "INVALID_PARAMETER"
    )
    assert_error(
        client.post(STREAM, json={"message": "x", "foo": 1}, headers=MEMBER),
        400,
        "INVALID_PARAMETER",
    )
    assert_error(client.post(STREAM, json={"message": "x"}), 401, "UNAUTHORIZED")


def test_guest_turn_limit_20_per_day(client, store):
    now = datetime.now(UTC)
    for i in range(20):
        store.rows("chat_messages").append(
            {"id": f"m{i}", "user_id": GUEST_ID, "session_id": "s", "turn_index": i + 1, "role": "USER",
             "content": "x", "created_at": (now - timedelta(hours=23)).isoformat()}
        )  # fmt: skip
    res = client.post(STREAM, json={"message": "견적"}, headers=GUEST)
    assert_error(res, 429, "RATE_LIMITED")
    assert int(res.headers["retry-after"]) > 0
    # 회원 한도는 따로 (100)
    assert client.post(STREAM, json={"message": "견적"}, headers=MEMBER).status_code == 200


def test_stream_error_event_when_provider_fails(client):
    from app.ai.provider import get_provider
    from app.main import app

    class Broken:
        def chat_turn(self, *_a, **_k):
            raise RuntimeError("LLM down")

    app.dependency_overrides[get_provider] = lambda: Broken()
    events = chat(client, "견적")
    assert names(events)[0] == "session_init"
    assert names(events)[-1] == "error"
    assert data(events, "error")["code"] == "INTERNAL_ERROR"


# ------------------------------------------------------------------ 4-1 첨부 + OCR


def upload(client, headers=MEMBER, data=None, ctype="image/png"):
    return client.post(
        "/api/v1/chat/attachments",
        files={"file": ("quote.png", data if data is not None else png_bytes((600, 800)), ctype)},
        headers=headers,
    )


def test_attachment_upload_then_ocr_in_stream(client, store):
    res = upload(client, headers=GUEST)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["preview_url"].startswith("https://storage.test/chat-attachments/")
    assert body["expires_at"].endswith("+09:00")
    (bucket, path), _ = next(iter(store.files.items()))
    assert bucket == "chat-attachments" and path == f"{GUEST_ID}/{body['attachment_id']}.webp"

    events = chat(client, "이 견적서 봐 주세요", headers=GUEST, attachment_id=body["attachment_id"],
                  planned_procedure_date=str(today_kst()))  # fmt: skip
    assert [d["step"] for e, d in events if e == "agent_status"][0] == "READING_ATTACHMENT"
    report = data(events, "ui_quote_report")  # 예시 견적서(mock OCR)에 병원·시술·합계가 모두 있다
    assert report["clinic_env"]["clinic_name"]
    assert report["price_analysis"]["quoted_price"] > 0
    att = store.rows("chat_attachments")[0]
    assert att["ocr_result"]["model_version"] == "mock-ocr-v0"
    assert att["session_id"] == data(events, "session_init")["session_id"]

    msgs = client.get(f"/api/v1/chat/sessions/{att['session_id']}/messages", headers=GUEST).json()[
        "messages"
    ]
    assert msgs[0]["role"] == "USER" and msgs[0]["attachment_preview_url"].startswith(
        "https://storage.test/"
    )
    assert msgs[1]["role"] == "ASSISTANT" and msgs[1]["report_id"] == report["report_id"]


def test_attachment_of_someone_else_is_404(client):
    aid = upload(client).json()["attachment_id"]
    res = client.post(STREAM, json={"message": "봐 주세요", "attachment_id": aid}, headers=OTHER)
    assert_error(res, 404, "RESOURCE_NOT_FOUND")


def test_attachment_validation_and_guest_limit(client, store):
    assert_error(
        upload(client, data=b"%PDF-1.4", ctype="application/pdf"), 415, "UNSUPPORTED_MEDIA_TYPE"
    )
    now = datetime.now(UTC).isoformat()
    for i in range(10):
        store.rows("chat_attachments").append(
            {"id": f"a{i}", "user_id": GUEST_ID, "storage_path": f"{GUEST_ID}/a{i}.webp", "mime_type": "image/webp",
             "size_bytes": 10, "created_at": now}
        )  # fmt: skip
    assert_error(upload(client, headers=GUEST), 429, "RATE_LIMITED")
    assert upload(client, headers=MEMBER).status_code == 201


# ------------------------------------------------------------------ 목록 / 리포트


def test_sessions_list_and_report_ownership(client):
    a = chat(client, FULL_QUOTE, planned_procedure_date=str(today_kst()))
    chat(client, "견적 봐 주세요")
    items = client.get("/api/v1/chat/sessions", headers=MEMBER).json()["items"]
    assert len(items) == 2
    by_id = {i["session_id"]: i for i in items}
    first_sid = data(a, "session_init")["session_id"]
    assert by_id[first_sid]["latest_report_id"] == data(a, "done")["draft_report_id"]
    assert by_id[first_sid]["title"] == FULL_QUOTE[:60]

    rid = data(a, "done")["draft_report_id"]
    report = client.get(f"/api/v1/quote-reports/{rid}", headers=MEMBER).json()
    assert (
        report["report_id"] == rid and report["session_id"] == first_sid and "_meta" not in report
    )
    assert_error(
        client.get(f"/api/v1/quote-reports/{rid}", headers=OTHER), 404, "RESOURCE_NOT_FOUND"
    )
    assert client.get("/api/v1/chat/sessions", headers=OTHER).json()["items"] == []


def test_me_shows_recent_quote_summary(client):
    chat(client, FULL_QUOTE, planned_procedure_date=str(today_kst()))
    summary = client.get("/api/v1/auth/me", headers=MEMBER).json()["recent_quote_summary"]
    assert summary["clinic_name"] == "강남 A의원"
    assert summary["summary"] == "울쎄라 300샷 + 쥬베룩 2바이알 · 견적 180만원"
