"""배포 설정(Supabase 키) 문제를 빨리, 정확하게 드러내는지.

운영 사고(2026-12-29): 게스트가 채팅을 보내면 500. 백엔드가 사용자 토큰으로 부른
GET /rest/v1/chat_messages 를 Supabase 가 401 "Invalid API key" 로 거절했다.
같은 토큰 + 프론트의 공개 키로 직접 부르면 200 이었으므로, 백엔드 환경 변수
SUPABASE_PUBLISHABLE_KEY 값이 틀린 것. 그런데 500 응답과 로그로는 원인을 알 수 없었다.
"""

import logging

import httpx
import pytest

from app.auth import get_backend
from app.config import Settings
from app.main import app
from app.supa import ConfigKeyError, PostgrestDb, SupabaseBackend, SupabaseStorage, probe_keys
from tests.conftest import GUEST, MEMBER

BASE = "https://ref.supabase.co"
PUBLISHABLE = "sb_publishable_good"
SECRET = "sb_secret_good"


def supabase_double(valid: set[str]):
    """apikey 헤더가 valid 안에 있을 때만 받아 주는 가짜 Supabase 게이트웨이."""
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        key = req.headers.get("apikey")
        if not key:
            return httpx.Response(401, json={"message": "No API key found in request"})
        if key not in valid:
            return httpx.Response(
                401, json={"message": "Invalid API key", "hint": "Double check your API key."}
            )
        if req.method == "HEAD":
            return httpx.Response(200, headers={"content-range": "*/0"})
        return httpx.Response(200, json=[] if "/rest/v1/" in req.url.path else {})

    return seen, httpx.Client(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    "raw",
    [f'"{PUBLISHABLE}"', f" {PUBLISHABLE}\n", f"'{PUBLISHABLE}'"],
    ids=["double-quotes", "whitespace-newline", "single-quotes"],
)
def test_pasted_keys_are_cleaned(monkeypatch, raw):
    # 대시보드에 따옴표/공백째 붙여 넣으면 Supabase 는 "Invalid API key" 로 거절한다
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", raw)
    monkeypatch.setenv("SUPABASE_SECRET_KEY", raw.replace("publishable", "secret"))
    monkeypatch.setenv("SUPABASE_URL", f" {BASE}/ ")
    s = Settings(_env_file=None)
    assert s.supabase_publishable_key == PUBLISHABLE
    assert s.supabase_secret_key == SECRET
    assert s.issuer == f"{BASE}/auth/v1"


def test_user_calls_use_publishable_key_and_user_jwt_admin_calls_only_secret(monkeypatch):
    seen, http = supabase_double({PUBLISHABLE, SECRET})
    monkeypatch.setattr("app.supa._client", lambda: http)
    backend = SupabaseBackend(
        Settings(
            _env_file=None,
            supabase_url=BASE,
            supabase_publishable_key=PUBLISHABLE,
            supabase_secret_key=SECRET,
        )
    )
    backend.user_db("user.jwt").select("chat_messages", [("role", "eq", "USER")])
    backend.admin_db().select("vision_verdicts")
    user_req, admin_req = seen
    assert user_req.headers["apikey"] == PUBLISHABLE
    assert user_req.headers["authorization"] == "Bearer user.jwt"
    # 새 비밀 키는 JWT 가 아니라 apikey 헤더로만 보낸다
    assert admin_req.headers["apikey"] == SECRET
    assert "authorization" not in admin_req.headers


def test_invalid_key_401_becomes_config_error_naming_the_env_var():
    _, http = supabase_double({PUBLISHABLE})
    with pytest.raises(ConfigKeyError, match="SUPABASE_PUBLISHABLE_KEY") as err:
        PostgrestDb(http, BASE, "sb_publishable_typo", "user.jwt").count("chat_messages")
    assert err.value.status == 401 and err.value.path == "/rest/v1/chat_messages"
    with pytest.raises(ConfigKeyError, match="SUPABASE_SECRET_KEY"):
        SupabaseStorage(
            http, BASE, "sb_secret_typo", "sb_secret_typo", "SUPABASE_SECRET_KEY"
        ).upload("face-photos", "u/a.webp", b"x", "image/webp")


class ListHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record):
        self.records.append(record)


@pytest.fixture
def logs():
    h = ListHandler()
    logger = logging.getLogger("afterderma")
    logger.addHandler(h)
    yield h.records
    logger.removeHandler(h)


@pytest.fixture
def broken_key_client(client, monkeypatch):
    """운영 사고 재현: 백엔드의 공개 키 값만 틀리고 나머지는 정상."""
    _, http = supabase_double({PUBLISHABLE, SECRET})
    monkeypatch.setattr("app.supa._client", lambda: http)
    real = SupabaseBackend(
        Settings(_env_file=None, supabase_url=BASE, supabase_publishable_key="sb_publishable_WRONG",
                 supabase_secret_key=SECRET)
    )  # fmt: skip
    app.dependency_overrides[get_backend] = lambda: real
    return client


def test_chat_stream_with_wrong_publishable_key_reports_cause(broken_key_client, logs):
    res = broken_key_client.post(
        "/api/v1/chat/stream", json={"message": "울쎄라 300샷 견적 180만원"}, headers=GUEST
    )
    assert res.status_code == 500
    err = res.json()["error"]
    assert err["code"] == "INTERNAL_ERROR"
    assert "SUPABASE_PUBLISHABLE_KEY" in err["message"]
    assert "sb_publishable_WRONG" not in res.text  # 키 값은 응답에 넣지 않는다
    # 로그에는 진짜 예외(상태, 경로, Supabase 문구)와 request_id 가 남는다
    text = "\n".join(r.getMessage() for r in logs)
    assert err["request_id"] in text
    assert (
        "ConfigKeyError" in text and "Invalid API key" in text and "/rest/v1/chat_messages" in text
    )
    assert any(r.exc_info for r in logs)


def test_unexpected_exception_is_logged_with_traceback(client, logs, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("something exploded")

    monkeypatch.setattr("app.routers.me._recent_quote_summary", boom)
    res = client.get("/api/v1/auth/me", headers=MEMBER)
    assert res.status_code == 500
    assert (
        res.json()["error"]["message"] == "서버에서 문제가 생겼습니다. 잠시 후 다시 시도해 주세요."
    )
    rec = next(r for r in logs if "something exploded" in r.getMessage())
    assert rec.exc_info and res.json()["error"]["request_id"] in rec.getMessage()


def test_probe_keys_reports_status_without_values():
    _, http = supabase_double({PUBLISHABLE, SECRET})
    ok = probe_keys(Settings(_env_file=None, supabase_url=BASE, supabase_publishable_key=PUBLISHABLE,
                             supabase_secret_key=SECRET), http)  # fmt: skip
    assert ok["SUPABASE_PUBLISHABLE_KEY"] == {"status": "ok", "kind": "sb_publishable"}
    assert ok["SUPABASE_SECRET_KEY"] == {"status": "ok", "kind": "sb_secret"}
    bad = probe_keys(
        Settings(_env_file=None, supabase_url=BASE, supabase_publishable_key="sb_publishable_x"),
        http,
    )
    assert bad["SUPABASE_PUBLISHABLE_KEY"] == {"status": "invalid", "kind": "sb_publishable"}
    assert bad["SUPABASE_SECRET_KEY"] == {"status": "missing"}
    assert "sb_publishable_x" not in str(bad)
