from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings, get_settings

ASYMMETRIC_ALGS = ["ES256", "RS256", "EdDSA"]

KeyResolver = Callable[[str], Any]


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
        except jwt.PyJWTError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="유효하지 않은 토큰입니다.",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc


@lru_cache
def _jwks_client(url: str) -> jwt.PyJWKClient:
    # 공개키를 메모리에 캐시하고, 모르는 kid 가 오면 다시 받아온다.
    return jwt.PyJWKClient(url, cache_keys=True, lifespan=600)


def get_verifier(settings: Annotated[Settings, Depends(get_settings)]) -> TokenVerifier:
    if not settings.supabase_url:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, "SUPABASE_URL 이 설정되지 않았습니다."
        )
    client = _jwks_client(settings.jwks_url)
    return TokenVerifier(
        issuer=settings.issuer,
        audience=settings.jwt_audience,
        resolve_key=lambda token: client.get_signing_key_from_jwt(token).key,
        legacy_secret=settings.supabase_jwt_secret,
    )


bearer = HTTPBearer(auto_error=False)


def current_claims(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    verifier: Annotated[TokenVerifier, Depends(get_verifier)],
) -> dict[str, Any]:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="로그인이 필요합니다.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return verifier.verify(credentials.credentials)
