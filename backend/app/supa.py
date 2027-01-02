"""Supabase(DB, Storage) 접근 계층.

왜 supabase-py 대신 httpx 로 직접 부르나?
- 우리가 쓰는 기능은 PostgREST(테이블 CRUD)와 Storage(업로드, 서명 URL) 몇 개뿐이다.
- 이 파일의 `Db` / `Storage` 인터페이스만 지키면 테스트에서는 메모리 가짜(tests/fakes.py)로 갈아 끼울 수 있다.

접속 방식 (decisions.md D-6)
- 사용자 요청: apikey = 공개 키, Authorization = **사용자 토큰** → DB 의 RLS 가 그대로 적용된다.
  백엔드 코드에 버그가 있어도 남의 행은 DB 가 막는다.
- 서버 전용 쓰기(Vision 판독 저장, 사진 업로드, 회복 계수 갱신): 비밀 키(service role) → RLS 우회.
  이런 곳은 코드에서 반드시 user_id 를 직접 넣는다.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from app.config import Settings

# (컬럼, 연산자, 값). 연산자: eq, neq, gt, gte, lt, lte, in, is, not.is
Filter = tuple[str, str, Any]
# (컬럼, 내림차순 여부)
Order = tuple[str, bool]


class DbError(Exception):
    """Supabase(PostgREST/Storage) 가 돌려준 오류. 로그에서 원인을 바로 알 수 있게 내용을 다 들고 다닌다."""

    def __init__(
        self,
        status: int,
        message: str,
        code: str | None = None,
        *,
        hint: str | None = None,
        path: str | None = None,
        key_name: str | None = None,
    ):
        super().__init__(
            f"supabase {status} code={code} path={path} key={key_name} message={message!r} hint={hint!r}"
        )
        self.status = status
        self.code = code
        self.message = message
        self.hint = hint
        self.path = path
        self.key_name = key_name


class Db(Protocol):
    def select(
        self,
        table: str,
        filters: Sequence[Filter] = (),
        *,
        columns: str = "*",
        order: Sequence[Order] = (),
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[dict[str, Any]]: ...

    def count(self, table: str, filters: Sequence[Filter] = ()) -> int: ...

    def insert(
        self, table: str, rows: dict | list[dict], *, upsert_on: str | None = None
    ) -> list[dict[str, Any]]: ...

    def update(
        self, table: str, values: dict, filters: Sequence[Filter]
    ) -> list[dict[str, Any]]: ...

    def delete(self, table: str, filters: Sequence[Filter]) -> list[dict[str, Any]]: ...

    def rpc(self, fn: str, params: dict[str, Any]) -> list[dict[str, Any]]: ...


class Storage(Protocol):
    def upload(self, bucket: str, path: str, data: bytes, content_type: str) -> None: ...

    def sign(self, bucket: str, paths: Iterable[str], expires_in: int) -> dict[str, str]: ...

    def remove(self, bucket: str, paths: Iterable[str]) -> None: ...


def _fmt(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def _filter_params(filters: Sequence[Filter]) -> list[tuple[str, str]]:
    params: list[tuple[str, str]] = []
    for col, op, value in filters:
        if op == "in":
            # 값에 쉼표가 있어도 깨지지 않게 큰따옴표로 감싼다
            inner = ",".join('"' + _fmt(v).replace('"', '\\"') + '"' for v in value)
            params.append((col, f"in.({inner})"))
        else:
            params.append((col, f"{op}.{_fmt(value)}"))
    return params


def _jsonable(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    return obj


class ConfigKeyError(DbError):
    """Supabase 키 환경 변수가 비었거나 틀림. 사용자 잘못이 아니라 배포 설정 문제다.

    오류 처리기가 "어느 환경 변수를 고쳐야 하는지" 를 문구에 넣어 돌려준다.
    """


# 예전 이름 (호환)
MissingKeyError = ConfigKeyError


def _auth_headers(
    apikey: str, bearer: str, key_name: str = "SUPABASE_PUBLISHABLE_KEY"
) -> dict[str, str]:
    if not apikey:
        raise ConfigKeyError(
            500, f"{key_name} 가 설정되지 않았습니다.", "config", key_name=key_name
        )
    # 새 형식 키(sb_secret_..., sb_publishable_...)는 JWT 가 아니다. 이 키만 apikey 헤더로 보내면
    # Supabase 게이트웨이가 알맞은 역할의 JWT 로 바꿔 준다. 사용자 토큰이나 레거시 키(eyJ...)는 그대로 보낸다.
    if bearer.startswith("sb_"):
        return {"apikey": apikey}
    return {"apikey": apikey, "Authorization": f"Bearer {bearer}"}


def _raise_for(res: httpx.Response, key_name: str | None = None) -> None:
    if res.is_success:
        return
    try:
        body = res.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    message = str(body.get("message") or body.get("error") or res.text[:200])
    # 경로만 남기고 쿼리(사용자 id 등 값)는 로그에 남기지 않는다
    args = dict(
        hint=body.get("hint"),
        path=res.request.url.path if res.request else None,
        key_name=key_name,
    )
    # "Invalid API key" / "No API key found" = 게이트웨이가 apikey 헤더 자체를 거절 → 환경 변수 문제
    if res.status_code == 401 and "api key" in message.lower():
        raise ConfigKeyError(
            401,
            f"{key_name} 값이 Supabase 에서 거절됐습니다 ({message}).",
            body.get("code"),
            **args,
        )
    raise DbError(res.status_code, message, body.get("code"), **args)


@dataclass
class PostgrestDb:
    http: httpx.Client
    base_url: str  # https://<ref>.supabase.co
    apikey: str
    bearer: str
    # 오류 메시지에 "어느 환경 변수의 키였는지" 를 넣으려고 들고 다닌다
    key_name: str = "SUPABASE_PUBLISHABLE_KEY"

    @property
    def _headers(self) -> dict[str, str]:
        return _auth_headers(self.apikey, self.bearer, self.key_name)

    def _check(self, res: httpx.Response) -> None:
        _raise_for(res, self.key_name)

    def _url(self, table: str) -> str:
        return f"{self.base_url}/rest/v1/{table}"

    def select(self, table, filters=(), *, columns="*", order=(), limit=None, offset=None):
        params = [("select", columns), *_filter_params(filters)]
        if order:
            params.append(("order", ",".join(f"{c}.{'desc' if d else 'asc'}" for c, d in order)))
        if limit is not None:
            params.append(("limit", str(limit)))
        if offset:
            params.append(("offset", str(offset)))
        res = self.http.get(self._url(table), params=params, headers=self._headers)
        self._check(res)
        return res.json()

    def count(self, table, filters=()):
        params = [("select", "*"), *_filter_params(filters)]
        headers = {**self._headers, "Prefer": "count=exact"}
        res = self.http.head(self._url(table), params=params, headers=headers)
        self._check(res)
        # Content-Range: 0-9/42  또는  */0
        total = res.headers.get("content-range", "*/0").rsplit("/", 1)[-1]
        return int(total) if total.isdigit() else 0

    def insert(self, table, rows, *, upsert_on=None):
        prefer = ["return=representation"]
        params = []
        if upsert_on:
            prefer.append("resolution=merge-duplicates")
            params.append(("on_conflict", upsert_on))
        res = self.http.post(
            self._url(table),
            params=params,
            json=_jsonable(rows),
            headers={**self._headers, "Prefer": ",".join(prefer)},
        )
        self._check(res)
        return res.json()

    def update(self, table, values, filters):
        if not filters:
            raise ValueError("update 에는 조건이 꼭 필요합니다")
        res = self.http.patch(
            self._url(table),
            params=_filter_params(filters),
            json=_jsonable(values),
            headers={**self._headers, "Prefer": "return=representation"},
        )
        self._check(res)
        return res.json()

    def delete(self, table, filters):
        if not filters:
            raise ValueError("delete 에는 조건이 꼭 필요합니다")
        res = self.http.delete(
            self._url(table),
            params=_filter_params(filters),
            headers={**self._headers, "Prefer": "return=representation"},
        )
        self._check(res)
        return res.json()

    def rpc(self, fn, params):
        """DB 함수 호출 (POST /rest/v1/rpc/<fn>). 사용자 토큰이면 함수 안의 조회에도 RLS 가 적용된다."""
        res = self.http.post(
            f"{self.base_url}/rest/v1/rpc/{fn}", json=_jsonable(params), headers=self._headers
        )
        self._check(res)
        return res.json()


@dataclass
class SupabaseStorage:
    http: httpx.Client
    base_url: str
    apikey: str
    bearer: str
    # 오류 메시지에 "어느 환경 변수의 키였는지" 를 넣으려고 들고 다닌다
    key_name: str = "SUPABASE_PUBLISHABLE_KEY"

    @property
    def _headers(self) -> dict[str, str]:
        return _auth_headers(self.apikey, self.bearer, self.key_name)

    def _check(self, res: httpx.Response) -> None:
        _raise_for(res, self.key_name)

    def upload(self, bucket, path, data, content_type):
        res = self.http.post(
            f"{self.base_url}/storage/v1/object/{bucket}/{quote(path)}",
            content=data,
            headers={**self._headers, "Content-Type": content_type, "x-upsert": "false"},
        )
        self._check(res)

    def sign(self, bucket, paths, expires_in):
        paths = [p for p in dict.fromkeys(paths) if p]
        if not paths:
            return {}
        res = self.http.post(
            f"{self.base_url}/storage/v1/object/sign/{bucket}",
            json={"expiresIn": expires_in, "paths": paths},
            headers=self._headers,
        )
        self._check(res)
        out: dict[str, str] = {}
        for item in res.json():
            signed = item.get("signedURL") or item.get("signedUrl")
            if signed and not item.get("error"):
                out[item["path"]] = f"{self.base_url}/storage/v1{signed}"
        return out

    def remove(self, bucket, paths):
        paths = list(paths)
        if not paths:
            return
        res = self.http.request(
            "DELETE",
            f"{self.base_url}/storage/v1/object/{bucket}",
            json={"prefixes": paths},
            headers=self._headers,
        )
        self._check(res)


SECRET_KEY_NAME = "SUPABASE_SECRET_KEY"


class Backend(Protocol):
    """사용자용/서버용 클라이언트를 만들어 주는 공장. 테스트에서는 가짜로 바꾼다."""

    def user_db(self, token: str) -> Db: ...

    def user_storage(self, token: str) -> Storage: ...

    def admin_db(self) -> Db | None: ...

    def admin_storage(self) -> Storage | None: ...


_http: httpx.Client | None = None


def _client() -> httpx.Client:
    # 연결을 재사용해서 요청마다 TLS 핸드셰이크를 하지 않게 한다.
    global _http
    if _http is None:
        _http = httpx.Client(timeout=httpx.Timeout(15.0, connect=5.0))
    return _http


@dataclass
class SupabaseBackend:
    settings: Settings

    @property
    def _base(self) -> str:
        return self.settings.supabase_url.rstrip("/")

    def user_db(self, token):
        return PostgrestDb(_client(), self._base, self.settings.supabase_publishable_key, token)

    def user_storage(self, token):
        return SupabaseStorage(_client(), self._base, self.settings.supabase_publishable_key, token)

    def admin_db(self):
        key = self.settings.supabase_secret_key
        return PostgrestDb(_client(), self._base, key, key, SECRET_KEY_NAME) if key else None

    def admin_storage(self):
        key = self.settings.supabase_secret_key
        return SupabaseStorage(_client(), self._base, key, key, SECRET_KEY_NAME) if key else None


def _key_kind(key: str) -> str:
    if key.startswith("sb_publishable_"):
        return "sb_publishable"
    if key.startswith("sb_secret_"):
        return "sb_secret"
    if key.startswith("eyJ"):
        return "legacy_jwt"
    return "unknown"


def probe_keys(settings: Settings, http: httpx.Client | None = None) -> dict[str, Any]:
    """배포 환경 변수 점검. 키 값은 돌려주지 않고 "종류" 와 "Supabase 가 받아 주는지" 만 알려 준다.

    - 공개 키: GET /auth/v1/settings (공개 키로 읽을 수 있는 공개 설정)
    - 비밀 키: GET /rest/v1/procedure_principles?limit=1 (service_role 이면 RLS 와 상관없이 읽힘)
    """
    http = http or _client()
    base = settings.supabase_url.rstrip("/")

    def check(key: str, url: str) -> dict[str, Any]:
        if not key:
            return {"status": "missing"}
        try:
            res = http.get(url, headers=_auth_headers(key, key))
        except httpx.HTTPError as exc:
            return {"status": "unreachable", "kind": _key_kind(key), "detail": type(exc).__name__}
        status = (
            "ok"
            if res.is_success
            else ("invalid" if res.status_code == 401 else f"http_{res.status_code}")
        )
        return {"status": status, "kind": _key_kind(key)}

    if not base:
        return {"supabase_url": "missing"}
    return {
        "supabase_url": base,
        "SUPABASE_PUBLISHABLE_KEY": check(
            settings.supabase_publishable_key, f"{base}/auth/v1/settings"
        ),
        "SUPABASE_SECRET_KEY": check(
            settings.supabase_secret_key, f"{base}/rest/v1/procedure_principles?select=code&limit=1"
        ),
    }
