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


# ----------------------------------------------------------------------------- database / mock ADO fixtures
TEST_DB = "resolveops_test"
TEST_DSN = f"postgresql:///{TEST_DB}"


def _ensure_test_db() -> None:
    import psycopg
    with psycopg.connect("postgresql:///postgres", autocommit=True) as c:
        if not c.execute("select 1 from pg_database where datname=%s", (TEST_DB,)).fetchone():
            c.execute(f"create database {TEST_DB}")
    with psycopg.connect(TEST_DSN, autocommit=True) as c:
        c.execute("create extension if not exists vector")


def _free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def seeded_test_db(tmp_path_factory):
    """Seed the mock ADO schema in resolveops_test (never the demo database)."""
    import os
    _ensure_test_db()
    out = tmp_path_factory.mktemp("seed")
    os.environ["DEVOPS_MOCK_DATABASE_URL"] = TEST_DSN
    os.environ["DEVOPS_MOCK_HOOKS_ENABLED"] = "false"
    from devops_mock.settings import get_mock_settings
    get_mock_settings.cache_clear()
    from devops_mock.seed import Seeder
    seeder = Seeder(log_dir=out / "logs", truth_path=out / "ground_truth.jsonl")
    stats = seeder.run()
    return {"dsn": TEST_DSN, "stats": stats, "truth_path": out / "ground_truth.jsonl", "log_dir": out / "logs"}


@pytest.fixture(scope="session")
def mock_ado_server(seeded_test_db):
    """Run the mock ADO API in a background thread on a free port, against resolveops_test."""
    import threading
    import time

    import httpx
    import uvicorn

    port = _free_port()
    import os
    os.environ["DEVOPS_MOCK_PUBLIC_URL"] = f"http://127.0.0.1:{port}"
    from devops_mock.settings import get_mock_settings
    get_mock_settings.cache_clear()
    from devops_mock.app import app
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/_mock/health", timeout=0.5).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)
