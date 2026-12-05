"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for TRUSTLAYER."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "TRUSTLAYER"
    APP_ENV: str = "development"
    DEBUG: bool = False
    LOG_LEVEL: str = "INFO"

    # Security
    SECRET_KEY: str = "trustlayer-dev-secret-key-change-in-production-32chars"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480
    JWT_ALGORITHM: str = "HS256"

    # Database
    DATABASE_URL: str = "sqlite:///./trustlayer_local.db"
    DB_POOL_SIZE: int = 20
    DB_MAX_OVERFLOW: int = 10

    # Redis & Queue
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/1"
    ASYNC_QUEUE_MODE: str = "inline"  # "celery" | "inline"

    # AI Provider
    LLM_PROVIDER: str = "deterministic"  # "openai" | "deterministic"
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    LLM_TIMEOUT_SECONDS: float = 15.0
    AGENT_TIMEOUT_SECONDS: float = 20.0
    AGENT_MAX_RETRIES: int = 2

    # Speech-to-Text
    STT_PROVIDER: str = "mock"  # "whisper" | "mock"
    WHISPER_API_URL: str = ""
    WHISPER_API_KEY: str = ""
    WHISPER_MODEL: str = "whisper-1"
    MAX_AUDIO_UPLOAD_MB: int = 25

    # Risk Scoring Thresholds (0-100)
    RISK_THRESHOLD_LOW: float = 30.0
    RISK_THRESHOLD_MEDIUM: float = 60.0
    RISK_THRESHOLD_HIGH: float = 80.0
    UNCERTAINTY_ESCALATION_THRESHOLD: float = 0.45

    # Rate Limiting
    RATE_LIMIT_REQUESTS_PER_MINUTE: int = 600


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
