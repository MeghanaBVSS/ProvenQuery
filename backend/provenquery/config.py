"""Process-level configuration. Runtime-tunable settings live in the database (see db/repo.py)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Env(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PQ_", env_file=("../.env", ".env"), extra="ignore")

    app_dsn: str = "postgresql://pq_app:pq_app_dev@127.0.0.1:5440/provenquery"
    # Demo source, reached only through the read-only role.
    source_dsn: str = "postgresql://pq_reader:pq_reader_dev@127.0.0.1:5440/shop"
    # Used by the dataset generator alone. Leave unset in any deployment that has no demo data.
    source_owner_dsn: str = "postgresql://shop_owner:shop_owner_dev@127.0.0.1:5440/shop"
    sandbox_dsn: str = "postgresql://pq_sandbox:pq_sandbox_dev@127.0.0.1:5441/postgres"
    redis_url: str = "redis://127.0.0.1:6390/0"

    secret_key: str = "dev-only-secret-change-me"  # noqa: S105, refused in production
    api_token: str | None = None
    environment: str = "development"
    log_level: str = "INFO"
    log_json: bool = False
    max_snapshot_mb: int = 4096

    anthropic_api_key: str | None = None
    openai_api_key: str | None = None
    gemini_api_key: str | None = None


@lru_cache
def env() -> Env:
    e = Env()
    if e.environment == "production" and e.secret_key.startswith("dev-only"):
        raise RuntimeError("PQ_SECRET_KEY must be set in production")
    return e
