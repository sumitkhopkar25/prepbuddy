"""Load ingestion configuration only at the adapter and worker boundaries."""

from functools import lru_cache

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class CVStorageSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="CV_S3_", extra="ignore")

    bucket: str = Field(min_length=1)
    endpoint_url: str | None = None
    region: str = "us-east-1"
    access_key_id: SecretStr | None = None
    secret_access_key: SecretStr | None = None

    @model_validator(mode="after")
    def check_credentials(self) -> "CVStorageSettings":
        if (self.access_key_id is None) != (self.secret_access_key is None):
            raise ValueError("Both S3 credential settings are required when either is provided")
        return self


class CVWorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="CV_", extra="ignore")

    redis_url: SecretStr
    worker_lease_seconds: int = Field(default=90, ge=5, le=600)
    dispatch_redelivery_seconds: int = Field(default=15, ge=1, le=600)


@lru_cache(maxsize=1)
def get_storage_settings() -> CVStorageSettings:
    return CVStorageSettings()


@lru_cache(maxsize=1)
def get_worker_settings() -> CVWorkerSettings:
    return CVWorkerSettings()
