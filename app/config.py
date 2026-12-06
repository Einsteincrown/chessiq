from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "ChessIQ API"
    environment: str = "development"
    log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"
    database_url: str = "postgresql+asyncpg://chessiq:chessiq@localhost:5432/chessiq"
    redis_url: str = "redis://localhost:6379/0"
    coingecko_api_key: SecretStr | None = None
    coingecko_api_base_url: str = "https://api.coingecko.com/api/v3"
    coingecko_api_tier: Literal["demo", "basic", "paid", "enterprise"] = "demo"
    coingecko_timeout_seconds: float = Field(default=15, gt=0, le=120)
    coingecko_max_retries: int = Field(default=3, ge=0, le=8)
    coingecko_cache_ttl_seconds: int = Field(default=300, ge=0)
    max_history_days: int | None = Field(default=365, gt=0)
    agent_llm_provider: Literal["openai_compatible"] = "openai_compatible"
    agent_llm_model: str = "gpt-4o-mini"
    agent_llm_base_url: str = "https://api.openai.com/v1"
    agent_llm_api_key: SecretStr | None = None
    agent_llm_temperature: float = Field(default=0.2, ge=0, le=2)
    agent_llm_max_output_tokens: int = Field(default=1600, ge=128, le=8192)
    agent_llm_timeout_seconds: float = Field(default=30, gt=0, le=180)
    agent_llm_max_retries: int = Field(default=2, ge=0, le=5)
    agent_max_iterations: int = Field(default=8, ge=1, le=30)
    agent_execution_timeout_seconds: int = Field(default=180, ge=10, le=900)
    agent_max_tool_calls: int = Field(default=12, ge=1, le=60)
    agent_max_concurrency: int = Field(default=3, ge=1, le=12)
    agent_execute_token: SecretStr | None = None
    solana_rpc_url: str = "https://api.devnet.solana.com"
    solana_signer_key: SecretStr | None = None
    solana_rpc_timeout_seconds: float = Field(default=15, gt=0, le=60)

    @model_validator(mode="after")
    def enforce_plan_ceiling(self):
        if self.coingecko_api_tier == "demo":
            self.max_history_days = min(self.max_history_days or 365, 365)
        elif self.coingecko_api_tier == "basic":
            self.max_history_days = min(self.max_history_days or 730, 730)
        elif self.coingecko_api_tier in {"paid", "enterprise"} and self.max_history_days is None:
            self.max_history_days = 3650
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
