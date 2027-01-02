from functools import lru_cache

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    supabase_url: str = ""
    # 공개 키 (sb_publishable_... 또는 레거시 anon key). 사용자 토큰으로 DB 를 부를 때 apikey 헤더로 보낸다.
    # 브라우저에 노출돼도 되는 값이라 비밀이 아니다.
    supabase_publishable_key: str = Field(
        default="",
        validation_alias=AliasChoices("SUPABASE_PUBLISHABLE_KEY", "SUPABASE_ANON_KEY"),
    )
    # 비밀 키 (sb_secret_... 또는 레거시 service_role key). RLS 를 우회하므로 절대 커밋하지 않는다.
    # 사진 업로드(Storage), Vision 판독 저장처럼 "서버만 쓰는" 곳에서만 쓴다.
    supabase_secret_key: str = Field(
        default="",
        validation_alias=AliasChoices("SUPABASE_SECRET_KEY", "SUPABASE_SERVICE_ROLE_KEY"),
    )
    # 레거시 HS256 대칭키. 새 프로젝트(비대칭 서명키)에서는 비워 둔다.
    supabase_jwt_secret: str = ""
    jwt_audience: str = "authenticated"
    # 쉼표로 구분된 허용 출처 목록 (예: http://localhost:5173,https://afterderma.vercel.app)
    cors_origins: str = "http://localhost:5173"
    # (선택) 정규식으로 허용할 출처. Vercel 미리보기 배포 주소처럼 매번 바뀌는 주소용.
    # 예: ^https://afterderma-[a-z0-9-]+-myteam\.vercel\.app$
    cors_origin_regex: str = ""
    # 채팅 mock 이 글자 조각 사이에 쉬는 시간(ms). 스트리밍처럼 보이게 하려는 것. 테스트에서는 0.
    chat_stream_delay_ms: int = 25

    # ---- AI (docs/ai/README.md) -------------------------------------------------
    # mock = 규칙 기반(키 불필요, 기본값이라 운영은 바뀌지 않는다) / gemini = Google Gemini API
    ai_provider: str = "mock"
    # 🔒 Gemini API 키 (aistudio.google.com > Get API key). 채팅과 임베딩 둘 다 이 키 하나로. 절대 커밋하지 않는다.
    gemini_api_key: str = Field(
        default="", validation_alias=AliasChoices("GEMINI_API_KEY", "GOOGLE_API_KEY")
    )
    ai_model: str = "gemini-3.5-flash-lite"  # 비교용 gemini-helium (docs/ai/README.md 2-4)
    ai_effort: str = "low"  # Gemini thinking_level: minimal | low | medium | high. 채팅은 low
    ai_context_strategy: str = "summary+tools+rag"
    ai_embedding_model: str = "gemini-embedding-2"
    ai_rag_mode: str = (
        "semantic"  # keyword | semantic | hybrid (semantic 이 실패하면 keyword 로 대신)
    )

    @field_validator(
        "supabase_url",
        "supabase_publishable_key",
        "supabase_secret_key",
        "supabase_jwt_secret",
        "gemini_api_key",
        mode="before",
    )
    @classmethod
    def _clean_secret(cls, value: object) -> object:
        # 대시보드에 붙여 넣을 때 딸려 오기 쉬운 앞뒤 공백·줄바꿈·따옴표를 지운다.
        # 따옴표가 남아 있으면 Supabase 가 "Invalid API key" 로 거절한다.
        if isinstance(value, str):
            value = value.strip().strip("\"'").strip()
        return value

    @field_validator("gemini_api_key", mode="after")
    @classmethod
    def _placeholder_key(cls, value: str) -> str:
        # .env 에 "여기에_키_붙여넣기" 같은 안내 문구가 남아 있으면 "키 없음" 으로 본다 (진짜 키는 ASCII 만)
        return value if value.isascii() and len(value) >= 20 else ""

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
