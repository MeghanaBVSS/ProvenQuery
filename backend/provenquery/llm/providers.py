"""Structured generation with Anthropic, OpenAI or Gemini behind one small interface."""

from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from provenquery.errors import LLMError
from provenquery.settings_store import LLMSettings, get_key

T = TypeVar("T", bound=BaseModel)
MAX_TOKENS = 16_000
TIMEOUT_S = 180.0


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


class Provider(Protocol):
    def generate(self, system: str, user: str, schema: type[T]) -> tuple[T, Usage]: ...


class AnthropicProvider:
    def __init__(self, key: str, cfg: LLMSettings) -> None:
        import anthropic

        self.sdk, self.model = anthropic, cfg.model
        self.client = anthropic.Anthropic(api_key=key, base_url=cfg.base_url, timeout=TIMEOUT_S)

    def generate(self, system: str, user: str, schema: type[T]) -> tuple[T, Usage]:
        a = self.sdk
        try:
            # A safety refusal is retried on a fallback model within the same request.
            r = self.client.beta.messages.parse(
                model=self.model, max_tokens=MAX_TOKENS, system=system, messages=[{"role": "user", "content": user}], output_format=schema,
                output_config={"effort": "medium"}, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            )  # fmt: skip
        except ValidationError as e:
            raise LLMError("The model's answer did not match the schema") from e
        except a.AuthenticationError as e:
            raise LLMError("The Anthropic API key was rejected") from e
        except a.RateLimitError as e:
            raise LLMError("Anthropic rate limit reached") from e
        except a.APIStatusError as e:
            raise LLMError(f"Anthropic returned HTTP {e.status_code}") from e
        except a.APIConnectionError as e:
            raise LLMError("Could not reach the Anthropic API") from e
        if r.stop_reason not in ("end_turn", "stop_sequence") or r.parsed_output is None:
            raise LLMError(f"The model stopped early ({r.stop_reason})")
        return r.parsed_output, Usage(r.usage.input_tokens, r.usage.output_tokens)


class OpenAIProvider:
    def __init__(self, key: str, cfg: LLMSettings) -> None:
        import openai

        self.sdk, self.model = openai, cfg.model
        self.client = openai.OpenAI(api_key=key, base_url=cfg.base_url, timeout=TIMEOUT_S)

    def generate(self, system: str, user: str, schema: type[T]) -> tuple[T, Usage]:
        try:
            r = self.client.chat.completions.parse(
                model=self.model, messages=[{"role": "system", "content": system}, {"role": "user", "content": user}], response_format=schema, max_completion_tokens=MAX_TOKENS,
            )  # fmt: skip
        except (ValidationError, self.sdk.LengthFinishReasonError) as e:
            raise LLMError("The model's answer did not match the schema") from e
        except self.sdk.APIStatusError as e:
            raise LLMError(f"OpenAI returned HTTP {e.status_code}") from e
        except self.sdk.APIConnectionError as e:
            raise LLMError("Could not reach the OpenAI API") from e
        parsed = r.choices[0].message.parsed if r.choices else None
        if parsed is None:
            raise LLMError("The model declined to answer")
        return parsed, Usage(r.usage.prompt_tokens, r.usage.completion_tokens) if r.usage else Usage()


class GeminiProvider:
    def __init__(self, key: str, cfg: LLMSettings) -> None:
        from google import genai
        from google.genai import types

        self.types, self.model = types, cfg.model
        self.client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=int(TIMEOUT_S * 1000), base_url=cfg.base_url))

    def generate(self, system: str, user: str, schema: type[T]) -> tuple[T, Usage]:
        from google.genai import errors

        try:
            r = self.client.models.generate_content(
                model=self.model, contents=user,
                config=self.types.GenerateContentConfig(system_instruction=system, response_mime_type="application/json", response_json_schema=schema.model_json_schema(), max_output_tokens=MAX_TOKENS),
            )  # fmt: skip
            parsed = schema.model_validate_json(r.text or "")
        except errors.APIError as e:
            raise LLMError(f"Gemini returned HTTP {e.code}") from e
        except ValidationError as e:
            raise LLMError("The model's answer did not match the schema") from e
        except OSError as e:
            raise LLMError("Could not reach the Gemini API") from e
        u = r.usage_metadata
        return parsed, Usage((u.prompt_token_count or 0) if u else 0, ((u.candidates_token_count or 0) + (u.thoughts_token_count or 0)) if u else 0)


PROVIDERS: dict[str, Any] = {"anthropic": AnthropicProvider, "openai": OpenAIProvider, "gemini": GeminiProvider}


def create(cfg: LLMSettings) -> Provider:
    key = get_key(cfg.provider)
    if not key:
        raise LLMError(f"No API key is configured for {cfg.provider}")
    return PROVIDERS[cfg.provider](key, cfg)


def cost_usd(cfg: LLMSettings, u: Usage) -> float | None:
    if cfg.input_price_per_mtok is None or cfg.output_price_per_mtok is None:
        return None
    return round((u.input_tokens * cfg.input_price_per_mtok + u.output_tokens * cfg.output_price_per_mtok) / 1e6, 6)
