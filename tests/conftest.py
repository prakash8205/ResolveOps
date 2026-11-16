"""Shared pytest fixtures (like an xUnit class fixture / test base class)."""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def fake_settings(monkeypatch, tmp_path):
    """Settings pointing at fake hosts and temp files; never touches the real endpoints or results/."""
    env = {
        "CHAT_BASE_URL": "https://llm.test/v1", "CHAT_MODEL": "Qwen/Qwen3-8B",
        "CHAT_API_KEY": "test-key", "CHAT_CA_CERT": str(ROOT / "certs/vm04-ca.crt"),
        "EMBED_BASE_URL": "https://embed.test/v1", "EMBED_MODEL": "bge-small-en-v1.5",
        "EMBED_API_KEY": "test-key", "EMBED_CA_CERT": str(ROOT / "certs/vm02-ca.crt"),
        "EMBED_CACHE_PATH": str(tmp_path / "emb.sqlite"),
        "LLM_PROVIDER": "course", "LLM_MIN_INTERVAL_S": "0", "LLM_LOCK_FILE": str(tmp_path / "llm.lock"),
        "USAGE_LOG_PATH": str(tmp_path / "usage.csv"), "PHOENIX_ENABLED": "false",
    }
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    from resolveops.config import Settings
    return Settings()
