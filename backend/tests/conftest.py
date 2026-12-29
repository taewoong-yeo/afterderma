import io
import time
import uuid

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from PIL import Image

from app.auth import TokenVerifier, get_backend, get_verifier
from app.config import Settings, get_settings
from app.main import app
from tests.fakes import FakeBackend, FakeStore

ISSUER = "https://example.supabase.co/auth/v1"
LEGACY_SECRET = "legacy-test-secret-at-least-32-bytes-long"
PRIVATE_KEY = ec.generate_private_key(ec.SECP256R1())
OTHER_KEY = ec.generate_private_key(ec.SECP256R1())

MEMBER_ID = "11111111-2222-3333-4444-555555555555"
OTHER_ID = "99999999-8888-7777-6666-555555555555"
GUEST_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def make_token(key=PRIVATE_KEY, alg="ES256", **overrides) -> str:
    now = int(time.time())
    claims = {
        "sub": MEMBER_ID,
        "email": "diary@example.com",
        "aud": "authenticated",
        "iss": ISSUER,
        "iat": now,
        "exp": now + 3600,
        "role": "authenticated",
        "is_anonymous": False,
        "app_metadata": {"provider": "google"},
    }
    claims.update(overrides)
    return jwt.encode(claims, key, algorithm=alg, headers={"kid": "test-kid"})


def auth(token: str | None = None, **claims) -> dict[str, str]:
    return {"Authorization": f"Bearer {token or make_token(**claims)}"}


MEMBER = auth()
OTHER = auth(sub=OTHER_ID)
GUEST = auth(sub=GUEST_ID, is_anonymous=True, email="")


@pytest.fixture
def store() -> FakeStore:
    s = FakeStore()
    s.add_user(MEMBER_ID)
    s.add_user(OTHER_ID)
    s.add_user(GUEST_ID, guest=True)
    return s


@pytest.fixture
def backend(store) -> FakeBackend:
    return FakeBackend(store)


@pytest.fixture
def client(backend):
    verifier = TokenVerifier(
        issuer=ISSUER,
        audience="authenticated",
        resolve_key=lambda _token: PRIVATE_KEY.public_key(),
        legacy_secret=LEGACY_SECRET,
    )
    app.dependency_overrides[get_verifier] = lambda: verifier
    app.dependency_overrides[get_backend] = lambda: backend
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, supabase_url="https://example.supabase.co", chat_stream_delay_ms=0
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def png_bytes(
    size=(320, 400), color=(200, 160, 150), fmt="PNG", exif: bytes | None = None
) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", size, color)
    kwargs = {"exif": exif} if exif else {}
    img.save(buf, format=fmt, **kwargs)
    return buf.getvalue()


def grant_face_consent(client, headers=MEMBER):
    for t in ("SENSITIVE_HEALTH", "FACE_PHOTO"):
        res = client.post(
            "/api/v1/users/me/consents",
            json={"consent_type": t, "policy_version": "2026-12", "granted": True},
            headers=headers,
        )
        assert res.status_code == 201, res.text


def new_uuid() -> str:
    return str(uuid.uuid4())
