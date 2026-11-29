"""Application settings, read from environment variables (and `.env` in development).

Model names deliberately have no defaults here: they live only in `.env.example`,
so they can be swapped without code changes when Groq's model list changes.
"""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True
    )

    # --- AI: which provider ("groq" or "gemini") -----------------------------
    ai_provider: Literal["groq", "gemini"] = "groq"

    # --- Google Gemini (OpenAI-compatible endpoint) ----------------------------
    gemini_api_key: SecretStr | None = None
    gemini_model_main: str | None = None
    gemini_model_fast: str | None = None  # optional; falls back to the main model
    gemini_reasoning_effort: str | None = None

    # --- Groq ------------------------------------------------------------------
    groq_api_key: SecretStr | None = None
    groq_model_main: str | None = None
    groq_model_fast: str | None = None
    # Only for reasoning models (e.g. gpt-oss): "low" keeps answers fast on the free tier.
    groq_reasoning_effort: str | None = None
    mock_ai: bool = True

    # --- Optional data / infra ----------------------------------------------
    openaq_api_key: SecretStr | None = None
    upstash_redis_rest_url: str | None = None
    upstash_redis_rest_token: SecretStr | None = None

    # --- Feature flags -------------------------------------------------------
    feature_community: bool = False

    # --- App -----------------------------------------------------------------
    debug: bool = False

    @field_validator("debug", mode="before")
    @classmethod
    def _parse_debug(cls, value: object) -> bool:
        # Windows toolchains sometimes set DEBUG=release; treat non-boolean strings safely as False.
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            norm = value.strip().lower()
            if norm in {"1", "true", "yes", "on", "debug"}:
                return True
            if norm in {"0", "false", "no", "off", "release", ""}:
                return False
            return False
        return bool(value)

    @property
    def ai_enabled(self) -> bool:
        """True when real AI calls can be made (otherwise rule-based basic mode)."""
        if self.mock_ai:
            return False
        if self.ai_provider == "gemini":
            return self.gemini_api_key is not None and bool(self.gemini_model_main)
        return (
            self.groq_api_key is not None
            and bool(self.groq_model_main)
            and bool(self.groq_model_fast)
        )

    @property
    def redis_enabled(self) -> bool:
        return bool(self.upstash_redis_rest_url and self.upstash_redis_rest_token)


@lru_cache
def get_settings() -> Settings:
    return Settings()
