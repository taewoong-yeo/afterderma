from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings, get_settings
from app.errors import ApiError
from app.supa import Backend, Db, Storage, SupabaseBackend

ASYMMETRIC_ALGS = ["ES256", "RS256", "EdDSA"]

KeyResolver = Callable[[str], Any]

GUEST_DENIED_MESSAGE = "시술 이력 저장 및 예후 관리는 소셜 로그인 후 이용 가능합니다."


def _unauthorized(code: str, message: str) -> ApiError:
    return ApiError(401, code, message, headers={"WWW-Authenticate": "Bearer"})


@dataclass
class TokenVerifier:
    """Supabase access token(JWT) 검증기.

    - 비대칭 서명(ES256/RS256): JWKS 공개키로 검증 (권장)
    - HS256: 레거시 JWT secret 이 설정된 경우에만 허용
    """

    issuer: str
    audience: str
    resolve_key: KeyResolver
    legacy_secret: str = ""

    def verify(self, token: str) -> dict[str, Any]:
        try:
            alg = jwt.get_unverified_header(token).get("alg")
            if alg == "HS256":
                if not self.legacy_secret:
                    raise jwt.InvalidTokenError("HS256 token but no legacy secret configured")
                key, algorithms = self.legacy_secret, ["HS256"]
            elif alg in ASYMMETRIC_ALGS:
                key, algorithms = self.resolve_key(token), [alg]
            else:
                raise jwt.InvalidTokenError(f"unsupported alg: {alg}")

            return jwt.decode(
                token,
                key,
                algorithms=algorithms,
                audience=self.audience,
                issuer=self.issuer,
                options={"require": ["exp", "sub"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise _unauthorized(
                "TOKEN_EXPIRED", "로그인이 만료되었습니다. 다시 로그인해 주세요."
            ) from exc
        except jwt.PyJWTError as exc:
            raise _unauthorized("UNAUTHORIZED", "유효하지 않은 토큰입니다.") from exc


@lru_cache
def _jwks_client(url: str) -> jwt.PyJWKClient:
    # 공개키를 메모리에 캐시하고, 모르는 kid 가 오면 다시 받아온다.
    return jwt.PyJWKClient(url, cache_keys=True, lifespan=600)


def get_verifier(settings: Annotated[Settings, Depends(get_settings)]) -> TokenVerifier:
    if not settings.supabase_url:
        raise ApiError(500, "INTERNAL_ERROR", "SUPABASE_URL 이 설정되지 않았습니다.")
    client = _jwks_client(settings.jwks_url)
    return TokenVerifier(
        issuer=settings.issuer,
        audience=settings.jwt_audience,
        resolve_key=lambda token: client.get_signing_key_from_jwt(token).key,
        legacy_secret=settings.supabase_jwt_secret,
    )


def get_backend(settings: Annotated[Settings, Depends(get_settings)]) -> Backend:
    return SupabaseBackend(settings)


bearer = HTTPBearer(auto_error=False)


def current_claims(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    verifier: Annotated[TokenVerifier, Depends(get_verifier)],
) -> dict[str, Any]:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("UNAUTHORIZED", "로그인이 필요합니다.")
    claims = verifier.verify(credentials.credentials)
    claims["_token"] = credentials.credentials
    return claims


@dataclass
class CurrentUser:
    """요청한 사용자 + 그 사용자 권한으로 동작하는 DB/Storage 클라이언트."""

    id: str
    is_guest: bool
    claims: dict[str, Any]
    db: Db  # 사용자 토큰 → RLS 적용
    storage: Storage  # 사용자 토큰 → 본인 파일만 서명 가능
    backend: Backend

    def admin_db(self) -> Db:
        db = self.backend.admin_db()
        if db is None:
            raise _server_key_missing()
        return db

    def admin_storage(self) -> Storage:
        st = self.backend.admin_storage()
        if st is None:
            raise _server_key_missing()
        return st


def _server_key_missing() -> ApiError:
    return ApiError(
        500,
        "INTERNAL_ERROR",
        "서버 저장소 설정(SUPABASE_SECRET_KEY)이 아직 없어 사진을 저장할 수 없습니다.",
    )


def current_user(
    claims: Annotated[dict[str, Any], Depends(current_claims)],
    backend: Annotated[Backend, Depends(get_backend)],
) -> CurrentUser:
    token = claims["_token"]
    return CurrentUser(
        id=claims["sub"],
        # 게스트 = Supabase 익명 로그인. 토큰의 is_anonymous 클레임으로 구분한다.
        is_guest=bool(claims.get("is_anonymous")),
        claims=claims,
        db=backend.user_db(token),
        storage=backend.user_storage(token),
        backend=backend,
    )


def member_user(user: Annotated[CurrentUser, Depends(current_user)]) -> CurrentUser:
    """회원 전용 API 의 문지기. 게스트면 403 GUEST_ACCESS_DENIED.

    DB 의 RLS(restrictive "members only" 정책)도 게스트를 막지만, 그 경우엔 "빈 결과"나 모호한 오류가
    나오므로 여기서 먼저 분명한 오류를 돌려준다.
    """
    if user.is_guest:
        raise ApiError(403, "GUEST_ACCESS_DENIED", GUEST_DENIED_MESSAGE)
    return user


User = Annotated[CurrentUser, Depends(current_user)]
Member = Annotated[CurrentUser, Depends(member_user)]
