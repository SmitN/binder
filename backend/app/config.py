from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_EXAMPLE_SECRETS = {"dev-insecure-secret-change-in-production"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    redis_url: str
    anthropic_api_key: str = ""
    s3_bucket: str = ""
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    aws_region: str = "us-east-1"
    # Set only for local MinIO. Unset in prod, where boto3 talks to real S3.
    s3_endpoint_url: str | None = None
    # When set (prod), objects are written with SSE-KMS under this key. When unset,
    # S3 default encryption applies (MinIO locally).
    s3_kms_key_id: str | None = None
    # "fake" is a deterministic, offline stand-in for local dev, demos and tests:
    # it reads the page's embedded text layer and never calls the network. Real
    # classification/extraction needs "anthropic" plus credentials.
    llm_provider: Literal["fake", "anthropic"] = "fake"
    llm_model: str = "claude-opus-5-5"
    max_upload_mb: int = 50
    # Open self-serve firm registration. Turn off for a pilot: firms are then
    # created by an operator, and new users join by invite only.
    allow_signup: bool = True
    jwt_secret_key: str
    # "development" is the only relaxed mode: it alone sends the refresh cookie
    # without Secure (plain http://localhost can't set Secure cookies), serves the
    # OpenAPI docs, and accepts a weak JWT secret. Any other value is treated as a
    # real deployment, so a typo ("prod", "Production") fails safe.
    env: str = "development"

    @property
    def is_development(self) -> bool:
        return self.env == "development"

    @model_validator(mode="after")
    def _strong_secret_outside_development(self) -> "Settings":
        if not self.is_development and (
            len(self.jwt_secret_key.encode()) < 32 or self.jwt_secret_key in _EXAMPLE_SECRETS
        ):
            raise ValueError(
                "JWT_SECRET_KEY must be a random value of at least 32 bytes outside development"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
