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


class IntegrationSettings(_Base):
    """Which implementation backs each external system. Switching mock -> real is a .env change only."""
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")
    # Azure DevOps (work items)
    ado_mode: Literal["mock", "real"] = "mock"
    ado_base_url: str = "http://localhost:8100"          # real: https://dev.azure.com
    ado_org: str = "resolveops-demo"
    ado_project: str = "Alpha"                           # default project
    ado_projects: str = "Alpha,Beta"                     # projects ResolveOps syncs
    ado_pat: SecretStr = SecretStr("")
    ado_api_version: str = "7.1"
    ado_comments_api_version: str = "7.1-preview.4"
    ado_allow_writes: bool = False                       # writes still need an approval id
    ado_webhook_user: str = "ado-hook"
    ado_webhook_password: SecretStr = SecretStr("")
    ado_ca_cert: str | None = None                       # on-prem ADO Server with private CA
    # Code repository
    git_mode: Literal["mock", "git"] = "mock"
    git_repo_path: Path = Path("data/mock_repo")
    # Logs
    log_mode: Literal["mock", "azure_monitor"] = "mock"
    log_dir: Path = Path("data/mock_logs")
    # Notifications
    mail_mode: Literal["preview", "smtp"] = "preview"
    mail_outbox_dir: Path = Path("data/outbox")
    mail_from: str = "resolveops@resolveops.example"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_starttls: bool = True
    # Identity
    auth_mode: Literal["local", "entra"] = "local"
    entra_tenant_id: str = ""
    entra_client_id: str = ""
    entra_client_secret: SecretStr = SecretStr("")
    entra_redirect_uri: str = "http://localhost:8501/auth/callback"

    _norm = field_validator("git_repo_path", "log_dir", "mail_outbox_dir", mode="after")(lambda v: _abs(v))

    @property
    def projects(self) -> list[str]:
        return [p.strip() for p in self.ado_projects.split(",") if p.strip()]


class AuthSettings(_Base):
    """Local login (AUTH_MODE=local): signed session tokens + demo user passwords (generated, in .env)."""
    model_config = SettingsConfigDict(env_prefix="AUTH_", env_file=ENV_FILE, extra="ignore")
    token_secret: SecretStr = SecretStr("")              # HMAC key for session tokens
    token_ttl_minutes: int = 480
    demo_password_support: SecretStr = SecretStr("")
    demo_password_developer: SecretStr = SecretStr("")
    demo_password_manager: SecretStr = SecretStr("")


class ApiSettings(_Base):
    """API behaviour: per-user rate limits and response cache; where the UI finds the API."""
    model_config = SettingsConfigDict(env_prefix="API_", env_file=ENV_FILE, extra="ignore")
    base_url: str = "http://localhost:8000"
    ask_per_minute: int = 6                              # per user (course key: 60 RPM shared by the team)
    requests_per_minute: int = 120                       # per user, all other endpoints
    cache_ttl_seconds: int = 300


class Settings:
    """Aggregate of all setting groups. Each group validates independently."""

    def __init__(self) -> None:
        self.integrations = IntegrationSettings()
        self.llm = LLMPolicy()
        self.agent = AgentPolicy()
        self.chat = ChatSettings()
        self.ollama = OllamaSettings()
        self.embed = EmbedSettings()
        self.obs = ObservabilitySettings()
        self.db = DatabaseSettings()
        self.retrieval = RetrievalSettings()
        self.auth = AuthSettings()
        self.api = ApiSettings()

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
            "ado_mode": self.integrations.ado_mode,
            "ado_base_url": self.integrations.ado_base_url,
            "ado_org": self.integrations.ado_org,
            "ado_projects": self.integrations.projects,
            "ado_allow_writes": self.integrations.ado_allow_writes,
            "git_mode": self.integrations.git_mode,
            "log_mode": self.integrations.log_mode,
            "mail_mode": self.integrations.mail_mode,
            "auth_mode": self.integrations.auth_mode,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
