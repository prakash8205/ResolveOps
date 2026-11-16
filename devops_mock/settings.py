"""Settings for the mock Azure DevOps service (separate from ResolveOps settings on purpose:
it is a different 'system' that just happens to run on the same laptop)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]


class MockSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DEVOPS_MOCK_", env_file=ROOT / ".env", extra="ignore")

    database_url: str = "postgresql:///resolveops"
    schema_name: str = "ado_mock"
    org: str = "resolveops-demo"
    host: str = "127.0.0.1"
    port: int = 8100
    public_url: str = "http://localhost:8100"          # used to build "url" links like real ADO
    portal_pat: SecretStr = SecretStr("")              # full-scope PAT used by the Streamlit portal
    readonly_pat: SecretStr = SecretStr("")            # read-only PAT (contract tests check writes fail)
    hook_url: str = "http://localhost:8000/api/v1/hooks/ado"
    hook_user: str = "ado-hook"
    hook_password: SecretStr = SecretStr("")
    hooks_enabled: bool = True


@lru_cache(maxsize=1)
def get_mock_settings() -> MockSettings:
    return MockSettings()
