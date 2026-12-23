"""Application configuration."""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_PATH = PROJECT_ROOT / "data" / "advanced_converter.db"
DEFAULT_STORAGE_PATH = PROJECT_ROOT / "data" / "storage"


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_prefix="AC_",
        extra="ignore",
    )

    database_url: str = f"sqlite:///{DEFAULT_DATABASE_PATH.as_posix()}"
    app_name: str = "Advanced Converter API"

    storage_dir: Path = DEFAULT_STORAGE_PATH
    max_concurrent_uploads: int = Field(
        default=3,
        ge=1,
        le=32,
    )
    min_free_storage_bytes: int = Field(
        default=256 * 1024 * 1024,
        gt=0,
        le=10 * 1024 * 1024 * 1024,
    )
    max_upload_size_bytes: int = Field(
        default=100 * 1024 * 1024,
        gt=0,
        le=1024 * 1024 * 1024,
    )
    upload_chunk_size_bytes: int = Field(
        default=1024 * 1024,
        gt=0,
        le=16 * 1024 * 1024,
    )
    upload_request_overhead_bytes: int = Field(
        default=1024 * 1024,
        gt=0,
        le=16 * 1024 * 1024,
    )
    ffmpeg_timeout_seconds: int = Field(
        default=120,
        ge=1,
        le=600,
    )
    ffmpeg_threads: int = Field(
        default=2,
        ge=1,
        le=8,
    )


settings = Settings()
