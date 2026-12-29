import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.auth import TokenVerifier, get_verifier
from app.main import app

ISSUER = "https://example.supabase.co/auth/v1"
LEGACY_SECRET = "legacy-test-secret-at-least-32-bytes-long"
PRIVATE_KEY = ec.generate_private_key(ec.SECP256R1())
OTHER_KEY = ec.generate_private_key(ec.SECP256R1())


def make_token(key=PRIVATE_KEY, alg="ES256", **overrides) -> str:
    now = int(time.time())
    claims = {
        "sub": "11111111-2222-3333-4444-555555555555",
        "email": "diary@example.com",
        "aud": "authenticated",
        "iss": ISSUER,
        "iat": now,
        "exp": now + 3600,
        "role": "authenticated",
        "app_metadata": {"provider": "google"},
    }
    claims.update(overrides)
    return jwt.encode(claims, key, algorithm=alg, headers={"kid": "test-kid"})


@pytest.fixture
def client():
    verifier = TokenVerifier(
        issuer=ISSUER,
        audience="authenticated",
        resolve_key=lambda _token: PRIVATE_KEY.public_key(),
        legacy_secret=LEGACY_SECRET,
    )
    app.dependency_overrides[get_verifier] = lambda: verifier
    yield TestClient(app)
    app.dependency_overrides.clear()


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_me_with_valid_token(client):
    res = client.get("/me", headers=auth(make_token()))
    assert res.status_code == 200
    assert res.json() == {
        "id": "11111111-2222-3333-4444-555555555555",
        "email": "diary@example.com",
        "provider": "google",
    }


def test_me_kakao_user_without_email(client):
    token = make_token(email="", app_metadata={"provider": "kakao"})
    res = client.get("/me", headers=auth(token))
    assert res.status_code == 200
    assert res.json()["email"] is None
    assert res.json()["provider"] == "kakao"


def test_me_with_legacy_hs256_token(client):
    res = client.get("/me", headers=auth(make_token(key=LEGACY_SECRET, alg="HS256")))
    assert res.status_code == 200


def test_me_without_token(client):
    res = client.get("/me")
    assert res.status_code == 401
    assert res.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "token",
    [
        "not-a-jwt",
        make_token(key=OTHER_KEY),  # 다른 키로 서명
        make_token(exp=int(time.time()) - 10),  # 만료
        make_token(aud="anon"),  # 잘못된 audience
        make_token(iss="https://evil.example/auth/v1"),  # 잘못된 issuer
        make_token(key="wrong-secret-wrong-secret-wrong-secret", alg="HS256"),
    ],
    ids=["garbage", "wrong-key", "expired", "wrong-aud", "wrong-iss", "wrong-hs-secret"],
)
def test_me_with_invalid_token(client, token):
    res = client.get("/me", headers=auth(token))
    assert res.status_code == 401


def test_cors_preflight_allows_frontend(client):
    res = client.options(
        "/me",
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
    settings = Settings(_env_file=None)
    assert settings.cors_origin_list == ["http://localhost:5173", "https://afterderma.vercel.app"]
    assert settings.cors_origin_regex.startswith("^https://")


def test_health_and_cors_preflight(client):
    assert client.get("/health").json() == {"status": "ok"}
    res = client.options(
        "/me",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert res.status_code == 200
    assert res.headers["access-control-allow-origin"] == "http://localhost:5173"
