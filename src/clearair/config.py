"""Application settings, read from environment variables (and `.env` in development).

Model names deliberately have no defaults here: they live only in `.env.example`,
so they can be swapped without code changes when Groq's model list changes.
"""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True
    )

    # --- AI (Groq free tier) -------------------------------------------------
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

    @property
    def ai_enabled(self) -> bool:
        """True when real Groq calls can be made (otherwise mock / rule-based fallback)."""
        return (
            not self.mock_ai
            and self.groq_api_key is not None
            and bool(self.groq_model_main)
            and bool(self.groq_model_fast)
        )

    @property
    def redis_enabled(self) -> bool:
        return bool(self.upstash_redis_rest_url and self.upstash_redis_rest_token)


@lru_cache
def get_settings() -> Settings:
    return Settings()
