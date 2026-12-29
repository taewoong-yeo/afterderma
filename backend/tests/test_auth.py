"""인증, 게스트 차단, 공통 오류 형식, /auth/me, 동의 API."""

import time
from datetime import timedelta

import pytest

from app.timeutil import today_kst
from tests.conftest import (
    GUEST,
    GUEST_ID,
    LEGACY_SECRET,
    MEMBER,
    MEMBER_ID,
    OTHER,
    OTHER_KEY,
    auth,
    make_token,
)

ME = "/api/v1/auth/me"


def assert_error(res, status: int, code: str):
    assert res.status_code == status, res.text
    err = res.json()["error"]
    assert err["code"] == code
    assert set(err) == {"code", "message", "field", "timestamp", "request_id"}
    assert err["timestamp"].endswith("+09:00")
    assert err["request_id"] == res.headers["x-request-id"]
    return err


def test_health(client):
    res = client.get("/health")
    assert res.json() == {"status": "ok"}
    assert len(res.headers["x-request-id"]) == 8


def test_old_me_path_is_gone(client):
    assert_error(client.get("/me", headers=MEMBER), 404, "RESOURCE_NOT_FOUND")


def test_me_member_without_data(client):
    res = client.get(ME, headers=MEMBER)
    assert res.status_code == 200
    assert res.json() == {
        "user_id": MEMBER_ID,
        "user_type": "MEMBER",
        "nickname": None,
        "profile_image_url": None,
        "is_onboarded": False,
        "unread_notification_count": 0,
        "active_diary_banner": None,
        "recent_quote_summary": None,
    }


def test_me_member_uses_profile_and_banner(client, store):
    store.rows("profiles")[0]["nickname"] = "태웅"
    store.rows("notifications").append({"id": "n1", "user_id": MEMBER_ID, "read_at": None})
    store.rows("notifications").append(
        {"id": "n2", "user_id": MEMBER_ID, "read_at": "2026-12-01T00:00:00+00:00"}
    )
    performed = today_kst() - timedelta(days=4)
    res = client.post(
        "/api/v1/diaries",
        json={
            "clinic_name": "강남 A의원",
            "performed_at": str(performed),
            "procedures": [{"name": "울쎄라"}],
        },
        headers=MEMBER,
    )
    assert res.status_code == 201
    body = client.get(ME, headers=MEMBER).json()
    assert body["nickname"] == "태웅"
    assert body["unread_notification_count"] == 1
    banner = body["active_diary_banner"]
    assert banner["clinic_name"] == "강남 A의원"
    assert banner["day_offset"] == 4
    assert banner["today_checkpoint_due"] is True
    assert banner["checkpoint_label"].startswith("D+4")


def test_me_guest(client):
    res = client.get(ME, headers=GUEST)
    assert res.status_code == 200
    body = res.json()
    assert body["user_type"] == "GUEST"
    assert body["user_id"] == GUEST_ID
    assert body["active_diary_banner"] is None and body["recent_quote_summary"] is None


def test_me_with_legacy_hs256_token(client):
    assert (
        client.get(ME, headers=auth(make_token(key=LEGACY_SECRET, alg="HS256"))).status_code == 200
    )


def test_me_without_token(client):
    res = client.get(ME)
    assert_error(res, 401, "UNAUTHORIZED")
    assert res.headers["www-authenticate"] == "Bearer"


def test_expired_token_has_own_code(client):
    res = client.get(ME, headers=auth(exp=int(time.time()) - 10))
    assert_error(res, 401, "TOKEN_EXPIRED")


@pytest.mark.parametrize(
    "token",
    [
        "not-a-jwt",
        make_token(key=OTHER_KEY),  # 다른 키로 서명
        make_token(aud="anon"),  # 잘못된 audience
        make_token(iss="https://evil.example/auth/v1"),  # 잘못된 issuer
        make_token(key="wrong-secret-wrong-secret-wrong-secret", alg="HS256"),
    ],
    ids=["garbage", "wrong-key", "wrong-aud", "wrong-iss", "wrong-hs-secret"],
)
def test_invalid_tokens(client, token):
    assert_error(client.get(ME, headers=auth(token)), 401, "UNAUTHORIZED")


@pytest.mark.parametrize(
    "method,path",
    [
        ("get", "/api/v1/diaries"),
        ("post", "/api/v1/diaries"),
        ("get", "/api/v1/diaries/1b4e28ba-2fa1-11d2-883f-0016d3cca427"),
        ("post", "/api/v1/diaries/1b4e28ba-2fa1-11d2-883f-0016d3cca427/settle"),
        ("post", "/api/v1/diaries/1b4e28ba-2fa1-11d2-883f-0016d3cca427/checkups"),
    ],
)
def test_guest_gate_on_member_routes(client, method, path):
    res = getattr(client, method)(path, headers=GUEST, **({"json": {}} if method == "post" else {}))
    err = assert_error(res, 403, "GUEST_ACCESS_DENIED")
    assert "로그인" in err["message"]


def test_validation_error_is_400_with_field(client):
    res = client.get("/api/v1/diaries?status=WRONG", headers=MEMBER)
    err = assert_error(res, 400, "INVALID_PARAMETER")
    assert err["field"] == "status"


def test_consents_guest_allowed_and_latest_wins(client):
    for granted in (True, False):
        res = client.post(
            "/api/v1/users/me/consents",
            json={"consent_type": "FACE_PHOTO", "policy_version": "2026-12", "granted": granted},
            headers=GUEST,
        )
        assert res.status_code == 201
        assert res.json()["recorded_at"].endswith("+09:00")
    time.sleep(0.001)
    items = client.get("/api/v1/users/me/consents", headers=GUEST).json()["items"]
    assert items == [
        {"consent_type": "FACE_PHOTO", "policy_version": "2026-12", "granted": False,
         "recorded_at": items[0]["recorded_at"]}
    ]  # fmt: skip
    # 다른 사람에게는 보이지 않는다 (RLS)
    assert client.get("/api/v1/users/me/consents", headers=OTHER).json()["items"] == []


def test_consent_rejects_unknown_type_and_extra_fields(client):
    res = client.post(
        "/api/v1/users/me/consents",
        json={"consent_type": "NOPE", "policy_version": "2026-12", "granted": True},
        headers=MEMBER,
    )
    assert_error(res, 400, "INVALID_PARAMETER")
    res = client.post(
        "/api/v1/users/me/consents",
        json={
            "consent_type": "TERMS",
            "policy_version": "2026-12",
            "granted": True,
            "user_id": "x",
        },
        headers=MEMBER,
    )
    assert_error(res, 400, "INVALID_PARAMETER")


def test_cors_preflight_allows_frontend(client):
    res = client.options(
        ME,
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert res.status_code == 200
    assert res.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_cors_settings_from_env(monkeypatch):
    from app.config import Settings

    monkeypatch.setenv("CORS_ORIGINS", " http://localhost:5173 , https://afterderma.vercel.app/ ,")
    monkeypatch.setenv("CORS_ORIGIN_REGEX", r"^https://afterderma-[a-z0-9-]+\.vercel\.app$")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "legacy-service-role")
    settings = Settings(_env_file=None)
    assert settings.cors_origin_list == ["http://localhost:5173", "https://afterderma.vercel.app"]
    assert settings.cors_origin_regex.startswith("^https://")
    # 예전 이름(SUPABASE_SERVICE_ROLE_KEY)도 비밀 키로 받아 준다
    assert settings.supabase_secret_key == "legacy-service-role"
