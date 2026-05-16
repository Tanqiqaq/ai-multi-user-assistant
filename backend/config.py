"""Application configuration - loads from .env file"""
import os
import sys

# Force UTF-8 encoding (critical for non-ASCII content on Linux)
for _stream_name in ("stdout", "stderr"):
    _stream = getattr(sys, _stream_name)
    if _stream.encoding and _stream.encoding.lower() not in ("utf-8", "utf8"):
        try:
            _stream.reconfigure(encoding="utf-8")
        except Exception:
            pass

from dotenv import load_dotenv
from pydantic_settings import BaseSettings

_env_path = os.path.join(os.path.dirname(__file__), ".env")
if os.path.exists(_env_path):
    load_dotenv(_env_path)


class Settings(BaseSettings):
    """Global settings, auto-loaded from .env"""

    # Database
    DB_HOST: str = "127.0.0.1"
    DB_PORT: int = 3306
    DB_USER: str = "root"
    DB_PASSWORD: str = ""
    DB_NAME: str = "ai_assistant"

    # AI API (OpenAI-compatible)
    AI_API_BASE: str = "https://api.openai.com/v1"
    AI_API_KEY: str = ""
    AI_MODEL: str = "gpt-4o-mini"
    AI_ENABLE_WEB_SEARCH: bool = False
    BAIDU_SEARCH_API_KEYS: str = ""
    BAIDU_SEARCH_TOP_K: int = 20
    BAIDU_SEARCH_RECENCY_FILTER: str = ""
    BAIDU_SEARCH_EDITION: str = "lite"

    # Speech-to-Text (OpenAI Whisper compatible)
    STT_API_BASE: str = ""
    STT_API_KEY: str = ""
    STT_MODEL: str = "whisper-1"

    # Server
    BACKEND_HOST: str = "0.0.0.0"
    BACKEND_PORT: int = 8000
    CORS_ORIGINS: str = "http://localhost:3000,http://localhost:5173"
    DEV_RELOAD: bool = False
    SECRET_KEY: str = "change-this-to-a-random-secret-key"

    @property
    def database_url(self) -> str:
        return (
            f"mysql+pymysql://{self.DB_USER}:{self.DB_PASSWORD}"
            f"@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
            f"?charset=utf8mb4"
        )

    @property
    def async_database_url(self) -> str:
        return (
            f"mysql+aiomysql://{self.DB_USER}:{self.DB_PASSWORD}"
            f"@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
            f"?charset=utf8mb4"
        )

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    class Config:
        env_file = os.path.join(os.path.dirname(__file__), ".env")
        env_file_encoding = "utf-8"


settings = Settings()
