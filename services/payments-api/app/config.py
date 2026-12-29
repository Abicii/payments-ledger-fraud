from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    app_name: str = "Payments API"
    environment: str = "development"
    log_level: str = "INFO"
    idempotency_lock_timeout_seconds: int = 30
    idempotency_cache_ttl_seconds: int = 86400
    idempotency_retention_hours: int = 24
    rate_limit_capacity: int = 20
    rate_limit_refill_per_second: float = 5.0

    # Required connection strings (no defaults -> fail fast if missing)
    database_url: str
    redis_url: str

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()  # type: ignore[call-arg]
