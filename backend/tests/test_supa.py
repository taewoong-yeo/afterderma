"""PostgrestDb / SupabaseStorage 가 Supabase 에 보내는 HTTP 요청 모양 확인 (네트워크 없이)."""

import json

import httpx

from app.supa import PostgrestDb, SupabaseStorage

BASE = "https://ref.supabase.co"


def recorder(response):
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        return response(request) if callable(response) else response

    return seen, httpx.Client(transport=httpx.MockTransport(handler))


def test_select_builds_postgrest_query_with_user_token():
    seen, http = recorder(httpx.Response(200, json=[{"id": "1"}]))
    db = PostgrestDb(http, BASE, "sb_publishable_x", "user.jwt.token")
    rows = db.select(
        "diaries",
        [
            ("user_id", "eq", "u1"),
            ("status", "in", ["IN_RECOVERY", "SETTLED"]),
            ("x", "not.is", None),
        ],
        columns="id,status",
        order=[("performed_at", True), ("created_at", False)],
        limit=21,
        offset=20,
    )
    assert rows == [{"id": "1"}]
    req = seen[0]
    assert req.url.path == "/rest/v1/diaries"
    q = dict(req.url.params.multi_items())
    assert q == {
        "select": "id,status",
        "user_id": "eq.u1",
        "status": 'in.("IN_RECOVERY","SETTLED")',
        "x": "not.is.null",
        "order": "performed_at.desc,created_at.asc",
        "limit": "21",
        "offset": "20",
    }
    # 사용자 토큰으로 보낸다 = RLS 적용
    assert req.headers["authorization"] == "Bearer user.jwt.token"
    assert req.headers["apikey"] == "sb_publishable_x"


def test_timestamp_filter_plus_sign_is_encoded():
    seen, http = recorder(httpx.Response(200, json=[]))
    PostgrestDb(http, BASE, "k", "t").select(
        "x", [("created_at", "gte", "2026-12-29T10:00:00+09:00")]
    )
    assert "%2B09%3A00" in str(seen[0].url) or "%2B09:00" in str(seen[0].url)


def test_count_reads_content_range():
    seen, http = recorder(httpx.Response(200, headers={"content-range": "0-0/42"}))
    assert PostgrestDb(http, BASE, "k", "t").count("notifications", [("read_at", "is", None)]) == 42
    assert seen[0].method == "HEAD"
    assert seen[0].headers["prefer"] == "count=exact"


def test_upsert_and_secret_key_headers():
    seen, http = recorder(httpx.Response(201, json=[{"id": "h"}]))
    db = PostgrestDb(http, BASE, "sb_secret_abc", "sb_secret_abc")
    db.insert("memory_histories", {"diary_id": "d"}, upsert_on="diary_id")
    req = seen[0]
    assert req.url.params["on_conflict"] == "diary_id"
    assert "resolution=merge-duplicates" in req.headers["prefer"]
    # 새 형식 비밀 키는 apikey 헤더로만 보낸다 (JWT 가 아니므로 Authorization 에 넣지 않음)
    assert req.headers["apikey"] == "sb_secret_abc"
    assert "authorization" not in req.headers


def test_storage_sign_returns_absolute_urls_and_skips_errors():
    def respond(request):
        body = json.loads(request.content)
        assert body == {"expiresIn": 600, "paths": ["u/a.webp", "u/b.webp"]}
        return httpx.Response(
            200,
            json=[
                {
                    "path": "u/a.webp",
                    "signedURL": "/object/sign/face-photos/u/a.webp?token=t",
                    "error": None,
                },
                {
                    "path": "u/b.webp",
                    "signedURL": None,
                    "error": "Either the object does not exist",
                },
            ],
        )

    seen, http = recorder(respond)
    urls = SupabaseStorage(http, BASE, "k", "t").sign(
        "face-photos", ["u/a.webp", "u/b.webp", "u/a.webp"], 600
    )
    assert urls == {"u/a.webp": f"{BASE}/storage/v1/object/sign/face-photos/u/a.webp?token=t"}
    assert seen[0].url.path == "/storage/v1/object/sign/face-photos"


def test_missing_publishable_key_is_clear_error():
    import pytest

    from app.supa import MissingKeyError

    _, http = recorder(httpx.Response(200, json=[]))
    with pytest.raises(MissingKeyError, match="SUPABASE_PUBLISHABLE_KEY"):
        PostgrestDb(http, BASE, "", "user.jwt").select("diaries")
