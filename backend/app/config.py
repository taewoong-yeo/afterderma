from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    supabase_url: str = ""
    # 레거시 HS256 대칭키. 새 프로젝트(비대칭 서명키)에서는 비워 둔다.
    supabase_jwt_secret: str = ""
    jwt_audience: str = "authenticated"
    # 쉼표로 구분된 허용 출처 목록 (예: http://localhost:5173,https://afterderma.vercel.app)
    cors_origins: str = "http://localhost:5173"
    # (선택) 정규식으로 허용할 출처. Vercel 미리보기 배포 주소처럼 매번 바뀌는 주소용.
    # 예: ^https://afterderma-[a-z0-9-]+-myteam\.vercel\.app$
    cors_origin_regex: str = ""

    @property
    def issuer(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"

    @property
    def jwks_url(self) -> str:
        return f"{self.issuer}/.well-known/jwks.json"

    @property
    def cors_origin_list(self) -> list[str]:
        # 브라우저가 보내는 Origin 에는 끝 슬래시가 없으므로, 붙여 넣은 값의 "/" 는 떼어 낸다.
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
