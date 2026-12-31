from functools import lru_cache
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bot_token: SecretStr
    database_url: str = Field(min_length=1)
    app_env: str = "development"
    log_level: str = "INFO"
    worker_concurrency: int = Field(default=1, ge=1, le=8)
    max_upload_mb: int = Field(default=2000, ge=1)
    ffmpeg_binary: str = "ffmpeg"
    ffprobe_binary: str = "ffprobe"
    trust_proxy: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
