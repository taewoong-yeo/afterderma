"""공통 오류 형식.

모든 오류 응답은 openapi.yaml 의 ErrorResponse 모양으로 통일한다.

    {"error": {"code": "...", "message": "...", "field": null,
               "timestamp": "2026-12-29T22:00:00+09:00", "request_id": "8d2f1b9e"}}

- request_id 는 요청마다 새로 만들고 응답 헤더 X-Request-ID 에도 넣는다.
  사용자가 오류 화면의 id 를 알려 주면 서버 로그에서 같은 요청을 찾을 수 있다.
- FastAPI 기본 422(입력 검증 실패)는 decisions.md D-12 에 따라 400 INVALID_PARAMETER 로 바꾼다.
  422 는 IMAGE_QUALITY_TOO_LOW 전용이다.
"""

import logging
import uuid
from contextvars import ContextVar
from typing import Any, TypeVar

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.timeutil import now_kst

log = logging.getLogger("afterderma")
if not log.handlers:
    # Vercel 은 stdout/stderr 를 Runtime Logs 로 모은다. 처리기가 없으면 파이썬 기본(lastResort)만 남아
    # 형식이 들쭉날쭉하므로, 시각·단계·request id 가 보이게 직접 붙인다.
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    log.addHandler(_handler)
    log.setLevel(logging.INFO)
    log.propagate = False

_request_id: ContextVar[str] = ContextVar("request_id", default="-")

STATUS_CODES = {
    400: "INVALID_PARAMETER",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "RESOURCE_NOT_FOUND",
    405: "INVALID_PARAMETER",
    409: "INVALID_PARAMETER",
    413: "PAYLOAD_TOO_LARGE",
    415: "UNSUPPORTED_MEDIA_TYPE",
    422: "IMAGE_QUALITY_TOO_LOW",
    429: "RATE_LIMITED",
    501: "NOT_IMPLEMENTED",
    503: "AI_UNAVAILABLE",
}

DEFAULT_MESSAGES = {
    "UNAUTHORIZED": "로그인이 필요합니다.",
    "RESOURCE_NOT_FOUND": "요청한 항목을 찾을 수 없습니다.",
    "INTERNAL_ERROR": "서버에서 문제가 생겼습니다. 잠시 후 다시 시도해 주세요.",
}


class ApiError(Exception):
    """라우터에서 raise 하면 공통 오류 형식으로 바뀌어 나간다."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        field: str | None = None,
        headers: dict[str, str] | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.field = field
        self.headers = headers or {}


def not_found(message: str = DEFAULT_MESSAGES["RESOURCE_NOT_FOUND"]) -> ApiError:
    # 남의 것인지 없는 것인지는 구분해서 알려 주지 않는다 (id 추측 방지).
    return ApiError(404, "RESOURCE_NOT_FOUND", message)


def bad_request(message: str, field: str | None = None) -> ApiError:
    return ApiError(400, "INVALID_PARAMETER", message, field)


M = TypeVar("M", bound=BaseModel)


def validate(model: type[M], data: Any) -> M:
    """pydantic 검증 실패를 400 INVALID_PARAMETER(필드 이름 포함)로 바꾼다."""
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        field = _field_of(tuple(first.get("loc", ())))
        raise bad_request(
            f"{field or '입력'} 값을 확인해 주세요. ({first.get('msg')})", field
        ) from exc


def current_request_id() -> str:
    return _request_id.get()


def error_body(code: str, message: str, field: str | None = None) -> dict:
    return {
        "error": {
            "code": code,
            "message": message,
            "field": field,
            "timestamp": now_kst().isoformat(timespec="seconds"),
            "request_id": current_request_id(),
        }
    }


def error_response(
    status: int,
    code: str,
    message: str,
    field: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        error_body(code, message, field),
        status_code=status,
        headers={**(headers or {}), "X-Request-ID": current_request_id()},
    )


def _field_of(loc: tuple) -> str | None:
    # loc 예: ("body", "procedures", 0, "name") -> "procedures[0].name"
    parts = [p for p in loc if p not in ("body", "query", "path", "header", "form")]
    out = ""
    for p in parts:
        if isinstance(p, int):
            out += f"[{p}]"
        elif not str(p).startswith(("function-", "tagged-union")):
            out += ("." if out else "") + str(p)
    return out or None


def _internal_error(exc: Exception, request: Request) -> JSONResponse:
    """500 응답 + 진짜 원인을 로그에 남긴다 (request_id 로 사용자 화면과 맞춰 볼 수 있게)."""
    from app.supa import ConfigKeyError

    log.error(
        "500 request_id=%s %s %s error=%s: %s",
        current_request_id(),
        request.method,
        request.url.path,
        type(exc).__name__,
        exc,
        exc_info=exc,
    )
    if isinstance(exc, ConfigKeyError):
        # 배포 설정 문제는 원인(어느 환경 변수)을 문구에 그대로 보여 준다. 키 값 자체는 넣지 않는다.
        return error_response(500, "INTERNAL_ERROR", f"서버 설정이 잘못됐어요: {exc.message}")
    return error_response(500, "INTERNAL_ERROR", DEFAULT_MESSAGES["INTERNAL_ERROR"])


def install(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        rid = uuid.uuid4().hex[:8]
        token = _request_id.set(rid)
        try:
            response = await call_next(request)
        except Exception as exc:
            # ApiError/HTTPException 이 아닌 예외는 여기까지 올라온다 (Starlette 의 Exception 처리기보다 먼저).
            response = _internal_error(exc, request)
        finally:
            _request_id.reset(token)
        response.headers["X-Request-ID"] = rid
        return response

    @app.exception_handler(ApiError)
    async def api_error_handler(_request: Request, exc: ApiError):
        return error_response(exc.status, exc.code, exc.message, exc.field, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_request: Request, exc: RequestValidationError):
        errors = exc.errors()
        first = errors[0] if errors else {}
        field = _field_of(tuple(first.get("loc", ())))
        msg = first.get("msg", "입력값을 확인해 주세요.")
        message = (
            f"{field} 값을 확인해 주세요. ({msg})" if field else f"입력값을 확인해 주세요. ({msg})"
        )
        return error_response(400, "INVALID_PARAMETER", message, field)

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(_request: Request, exc: StarletteHTTPException):
        code = STATUS_CODES.get(exc.status_code, "INTERNAL_ERROR")
        message = exc.detail if isinstance(exc.detail, str) else DEFAULT_MESSAGES.get(code, "")
        if exc.status_code == 404 and message == "Not Found":
            message = DEFAULT_MESSAGES["RESOURCE_NOT_FOUND"]
        return error_response(exc.status_code, code, message, None, dict(exc.headers or {}))

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception):
        return _internal_error(exc, request)
