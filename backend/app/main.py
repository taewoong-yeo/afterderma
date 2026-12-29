from typing import Annotated, Any

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import errors
from app.config import Settings, get_settings
from app.routers import chat, diaries, me

API_PREFIX = "/api/v1"

app = FastAPI(title="AfterDerma API", version="0.1.0")

settings = get_settings()
# 오류 처리(request id)를 먼저 걸고 CORS 를 나중에 건다. 나중에 건 미들웨어가 바깥쪽이라
# 500 오류 응답에도 CORS 헤더가 붙는다 (안 붙으면 브라우저는 "CORS 오류"로만 보여 준다).
errors.install(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_origin_regex=settings.cors_origin_regex or None,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    # 프론트가 오류 화면에 request id 를 보여 주고, 429 의 대기 시간을 읽을 수 있게 노출한다.
    expose_headers=["X-Request-ID", "Retry-After"],
)

app.include_router(me.router, prefix=API_PREFIX)
app.include_router(diaries.router, prefix=API_PREFIX)
app.include_router(chat.router, prefix=API_PREFIX)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/supabase")
def health_supabase(settings: Annotated[Settings, Depends(get_settings)]) -> dict[str, Any]:
    """배포 후 Supabase 키 환경 변수가 맞는지 확인용. 키 값은 보여 주지 않는다.

    예: {"SUPABASE_PUBLISHABLE_KEY": {"status": "invalid", "kind": "sb_publishable"}, ...}
    """
    from app.supa import probe_keys

    return probe_keys(settings)
