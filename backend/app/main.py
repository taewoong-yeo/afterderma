from typing import Annotated, Any

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.auth import current_claims
from app.config import get_settings

app = FastAPI(title="AfterDerma API")

settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_origin_regex=settings.cors_origin_regex or None,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


class Me(BaseModel):
    id: str
    email: str | None = None
    provider: str | None = None


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/me")
def me(claims: Annotated[dict[str, Any], Depends(current_claims)]) -> Me:
    return Me(
        id=claims["sub"],
        email=claims.get("email") or None,
        provider=(claims.get("app_metadata") or {}).get("provider"),
    )
