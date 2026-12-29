"""Application configuration, read from HYB_* environment variables."""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "insecure-development-secret-change-me"  # noqa: S105 - refused in production


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HYB_", env_file=".env", extra="ignore")

    env: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+asyncpg://hyb:hyb@localhost:5432/hyb"
    secret_key: SecretStr = SecretStr(DEV_SECRET)
    data_dir: Path = Path("./data")
    web_dir: Path | None = None
    allowed_origins: list[str] = Field(default_factory=list)
    cookie_secure: bool = False
    session_days: int = 14
    setup_token: SecretStr | None = None
    trusted_proxy: bool = False
    log_level: str = "INFO"

    embedded_worker: bool = False
    worker_concurrency: int = 2
    job_lease_seconds: int = 60
    job_max_attempts: int = 3

    rate_limit_per_minute: int = 240
    auth_rate_limit_per_minute: int = 10

    max_upload_mb: int = 200
    max_document_mb: int = 50
    max_audio_minutes: int = 180
    max_video_minutes: int = 180
    max_document_pages: int = 1500
    max_archive_files: int = 3000
    max_archive_uncompressed_mb: int = 200
    video_max_frames: int = 48
    video_frame_interval_s: float = 10.0
    user_storage_mb: int = 5000

    # Ceilings. Users can ask for less per task, never for more.
    max_task_steps: int = 12
    max_agent_iterations: int = 12
    max_parallel_steps: int = 4
    max_task_seconds: int = 1800
    max_task_tokens: int = 400_000
    max_task_cost: float = 5.0
    max_active_tasks_per_user: int = 5

    sandbox_seconds: int = 30
    sandbox_memory_mb: int = 1024
    # "auto" enables code execution only when the bubblewrap probe succeeds.
    code_execution: Literal["auto", "off"] = "auto"

    retention_days_task_events: int = 90
    retention_days_audit: int = 365

    @model_validator(mode="after")
    def _production_checks(self) -> "Settings":
        if self.env == "production":
            key = self.secret_key.get_secret_value()
            if key == DEV_SECRET or len(key) < 32:
                raise ValueError("HYB_SECRET_KEY must be set to a random value of at least 32 characters in production")
        return self

    @property
    def files_dir(self) -> Path:
        return self.data_dir.resolve() / "files"


@lru_cache
def get_settings() -> Settings:
    return Settings()
