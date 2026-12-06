from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuration from environment variables prefixed HABITAT_ (or a .env file)."""

    model_config = SettingsConfigDict(env_prefix="HABITAT_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://habitat:habitat@localhost:5432/habitat"
    jwt_secret: str = Field(min_length=32, default="change-me-change-me-change-me-change-me")
    access_token_minutes: int = 30
    refresh_token_days: int = 30
    allow_registration: bool = True

    storage_backend: Literal["s3", "filesystem"] = "s3"
    storage_path: str = "./data/objects"
    s3_endpoint_url: str | None = "http://localhost:9000"
    s3_bucket: str = "habitat"
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_region: str = "us-east-1"

    max_photo_bytes: int = 25 * 1024 * 1024
    max_records_per_upload: int = 2000


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
