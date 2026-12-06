from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_ENV,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    postgres_db: str = "vaultforge"
    postgres_user: str = "vaultforge"
    postgres_password: SecretStr
    postgres_host: str = "127.0.0.1"
    postgres_port: int = Field(default=5433, ge=1, le=65535)

    celery_broker_url: str = "redis://127.0.0.1:6379/0"
    crafting_scan_interval_seconds: int = Field(default=5, ge=2, le=60)
    crafting_scan_batch_size: int = Field(default=16, ge=1, le=100)
    crafting_dispatch_lease_seconds: int = Field(default=120, ge=90, le=600)

    events_redis_url: str = "redis://127.0.0.1:6379/0"
    events_relay_interval_seconds: int = Field(default=2, ge=2, le=60)
    events_relay_batch_size: int = Field(default=16, ge=1, le=50)
    events_relay_lease_seconds: int = Field(default=120, ge=90, le=600)

    @property
    def database_url(self) -> URL:
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
