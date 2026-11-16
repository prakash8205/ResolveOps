"""Typed configuration loaded from .env (like .NET IOptions<T> bound from appsettings + user-secrets).

Every setting has a type and a safe default; secrets are SecretStr so they never appear in logs or repr().
Usage:
    from resolveops.config import get_settings
    s = get_settings()
    s.chat.base_url, s.chat.api_key.get_secret_value()
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / ".env"


def _abs(path: str | Path) -> Path:
    p = Path(path).expanduser()
    return p if p.is_absolute() else ROOT / p


class _Base(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")


class ChatSettings(_Base):
    """The ONE course chat endpoint (Qwen/Qwen3-8B). The only model the application may call."""
    model_config = SettingsConfigDict(env_prefix="CHAT_", env_file=ENV_FILE, extra="ignore")
    base_url: str
    model: str = "Qwen/Qwen3-8B"
    api_key: SecretStr
    ca_cert: Path

    _norm = field_validator("ca_cert", mode="after")(lambda v: _abs(v))


class OllamaSettings(_Base):
    """Offline fallback used ONLY when the course endpoint is down. Never report numbers from it."""
    model_config = SettingsConfigDict(env_prefix="OLLAMA_", env_file=ENV_FILE, extra="ignore")
    base_url: str = "http://localhost:11434/v1"
    model: str = "qwen2.5:3b"


class EmbedSettings(_Base):
    model_config = SettingsConfigDict(env_prefix="EMBED_", env_file=ENV_FILE, extra="ignore")
    base_url: str
    model: str = "bge-small-en-v1.5"
    api_key: SecretStr
    ca_cert: Path
    dims: int = 384
    batch_size: int = Field(16, le=16)          # server maximum
    max_chunk_tokens: int = 450                 # bge-small max is 512 model tokens; keep headroom
    cache_path: Path = Path("data/cache/embeddings.sqlite")

    _norm = field_validator("ca_cert", "cache_path", mode="after")(lambda v: _abs(v))


class LLMPolicy(_Base):
    """Limits from the Track B learner guide + our own safety budgets."""
    model_config = SettingsConfigDict(env_prefix="LLM_", env_file=ENV_FILE, extra="ignore")
    provider: Literal["course", "ollama"] = "course"
    context_limit: int = 8192                   # input + output tokens, per call
    default_max_tokens: int = 512
    max_output_tokens: int = Field(1024, le=1024)
    min_interval_s: float = 1.0                 # 60 requests/minute
    timeout_s: float = 120.0
    retry_delays_s: list[float] = [2.0, 4.0, 8.0]
    disable_thinking: bool = True
    temperature: float = 0.0
    lock_file: Path = Path("data/.llm_request.lock")  # cross-process "1 active request" gate

    _norm = field_validator("lock_file", mode="after")(lambda v: _abs(v))


class AgentPolicy(_Base):
    model_config = SettingsConfigDict(env_prefix="AGENT_", env_file=ENV_FILE, extra="ignore")
    max_graph_steps: int = Field(10, le=10)     # course guardrail
    query_token_budget: int = 12000             # total tokens (all calls) per user query
    max_critic_revisions: int = 1


class ObservabilitySettings(_Base):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")
    log_level: str = "INFO"
    phoenix_enabled: bool = False
    phoenix_collector_endpoint: str = "http://localhost:6006/v1/traces"
    service_name: str = "resolveops"
    usage_log_path: Path = Path("results/usage_log.csv")

    _norm = field_validator("usage_log_path", mode="after")(lambda v: _abs(v))


class DatabaseSettings(_Base):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")
    database_url: str = "postgresql:///resolveops"


class RetrievalSettings(_Base):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"


class Settings:
    """Aggregate of all setting groups. Each group validates independently."""

    def __init__(self) -> None:
        self.llm = LLMPolicy()
        self.agent = AgentPolicy()
        self.chat = ChatSettings()
        self.ollama = OllamaSettings()
        self.embed = EmbedSettings()
        self.obs = ObservabilitySettings()
        self.db = DatabaseSettings()
        self.retrieval = RetrievalSettings()

    def safe_summary(self) -> dict:
        """Non-secret view of the configuration (for logs / the Admin page)."""
        return {
            "llm_provider": self.llm.provider,
            "chat_model": self.chat.model if self.llm.provider == "course" else self.ollama.model,
            "chat_host": self.chat.base_url.split("/v1")[0].split("://")[-1],
            "embed_model": self.embed.model,
            "max_graph_steps": self.agent.max_graph_steps,
            "query_token_budget": self.agent.query_token_budget,
            "phoenix_enabled": self.obs.phoenix_enabled,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
