from pydantic_settings import BaseSettings
from functools import lru_cache
from typing import List


class Settings(BaseSettings):
    # Database
    # Render 등에서 단일 연결 문자열(DATABASE_URL)을 제공하는 경우 이 값이 우선 사용됨 (database.py 참고)
    DATABASE_URL: str = ""
    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DB_USER: str = "postgres"
    DB_PASSWORD: str = ""
    DB_NAME: str = "ai_hub"

    # Gemini API
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"

    # Anthropic Claude API
    ANTHROPIC_API_KEY: str = ""
    CLAUDE_MODEL: str = "claude-sonnet-4-6"

    # Perplexity API
    PERPLEXITY_API_KEY: str = ""
    PERPLEXITY_MODEL: str = "sonar-pro"

    # JWT
    SECRET_KEY: str = "change-this-secret-key-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480

    # Admin
    ADMIN_IP_RESTRICTION: bool = False

    # FAQ similarity threshold
    FAQ_SIMILARITY_THRESHOLD: float = 0.65

    # CORS
    CORS_ORIGINS: str = "http://localhost:3000,http://localhost:8080"
    # CORS_ORIGINS: str = "https://swhub-ai.onrender.com/"

    # 외부 사이트 전용 공개 API 도메인 제한 (/api/search) — 콤마로 여러 도메인 허용 가능
    SEARCH_ALLOWED_ORIGINS: str = "http://127.0.0.1:8000"
    # SEARCH_ALLOWED_ORIGINS: str = "https://swsijanghub.kr,https://www.swsijanghub.kr"

    # 네이버 개발자 API (DataLab 검색 트렌드용)
    # 발급: https://developers.naver.com/apps/#/register
    NAVER_CLIENT_ID: str = ""
    NAVER_CLIENT_SECRET: str = ""

    # 공공데이터포털 소상공인시장진흥공단 상가(상권)정보 API (상권분석 질문용)
    # 발급: https://www.data.go.kr/data/15012005/openapi.do — Encoding/Decoding 키 모두 사용 가능
    SBIZ_API_KEY: str = ""

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        # 다른 브랜치 전용 환경변수(.env)가 남아 있어도 기동이 실패하지 않도록 정의되지 않은 키는 무시
        extra = "ignore"


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
