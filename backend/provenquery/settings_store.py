"""Runtime settings, editable from the UI. Secrets are write-only: the API reports whether one is set."""

from typing import Any, Literal

from pydantic import Field

from provenquery import security
from provenquery.config import env
from provenquery.db.models import Setting
from provenquery.db.session import session
from provenquery.domain.models import Budget, Mode, Model, Thresholds

Provider = Literal["anthropic", "openai", "gemini"]


class LLMSettings(Model):
    provider: Provider = "anthropic"
    model: str = Field("claude-opus-5-6", max_length=100)
    base_url: str | None = Field(None, max_length=300)
    input_price_per_mtok: float | None = Field(4.0, ge=0)
    output_price_per_mtok: float | None = Field(20.0, ge=0)


class Settings(Model):
    mode: Mode = Mode.deterministic
    thresholds: Thresholds = Field(default_factory=lambda: Thresholds())
    budget: Budget = Field(default_factory=lambda: Budget())
    llm: LLMSettings = Field(default_factory=lambda: LLMSettings())


def load() -> Settings:
    with session() as s:
        row = s.get(Setting, "app")
        return Settings.model_validate(row.value) if row and row.value else Settings()


def save(value: Settings) -> None:
    with session() as s:
        s.merge(Setting(key="app", value=value.model_dump(mode="json")))


def set_key(provider: str, key: str | None) -> None:
    with session() as s:
        name = f"llm_key:{provider}"
        if key:
            s.merge(Setting(key=name, value=None, secret_enc=security.encrypt(key)))
        elif row := s.get(Setting, name):
            s.delete(row)


def get_key(provider: str) -> str | None:
    with session() as s:
        row = s.get(Setting, f"llm_key:{provider}")
        if row and row.secret_enc:
            return security.decrypt(row.secret_enc)
    return getattr(env(), f"{provider}_api_key")


def key_status() -> dict[str, Any]:
    with session() as s:
        stored = {p: s.get(Setting, f"llm_key:{p}") is not None for p in ("anthropic", "openai", "gemini")}
    return {p: "stored" if has else "environment" if getattr(env(), f"{p}_api_key") else None for p, has in stored.items()}
