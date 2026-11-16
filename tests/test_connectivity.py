"""Phase S connectivity tests: prove every external dependency works from this machine.

Run:  .venv/bin/pytest -m connectivity -v
Cost: exactly ONE chat call (~30 tokens) and ONE embeddings request, logged to results/usage_log.csv.
Secrets are read from .env and never printed.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import re
from pathlib import Path

import httpx
import pytest
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

pytestmark = pytest.mark.connectivity


def _env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        pytest.skip(f"{name} not set in .env")
    return value


def _cert(name: str) -> str:
    path = Path(_env(name))
    if not path.is_absolute():
        path = ROOT / path
    assert path.exists(), f"CA certificate missing: {path}"
    return str(path)


def _log_usage(label: str, model: str, prompt: int, completion: int) -> None:
    log = ROOT / "results" / "usage_log.csv"
    log.parent.mkdir(exist_ok=True)
    new = not log.exists()
    with log.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["timestamp", "run_id", "label", "model", "endpoint",
                        "prompt_tokens", "completion_tokens", "total_tokens", "calls"])
        w.writerow([dt.datetime.now().isoformat(timespec="seconds"), "connectivity_test", label,
                    model, "course_endpoint", prompt, completion, prompt + completion, 1])


def test_embeddings_return_384_dim_vectors():
    base, model = _env("EMBED_BASE_URL"), _env("EMBED_MODEL")
    headers = {"Authorization": f"Bearer {_env('EMBED_API_KEY')}"}
    r = httpx.post(f"{base.rstrip('/')}/embeddings", headers=headers, timeout=30,
                   json={"model": model, "input": ["database connection timeout", "login page broken"]},
                   verify=_cert("EMBED_CA_CERT"))
    assert r.status_code == 200, f"HTTP {r.status_code}"
    data = r.json()["data"]
    assert len(data) == 2
    assert all(len(d["embedding"]) == 384 for d in data)


def test_chat_returns_json_and_token_usage():
    from openai import OpenAI

    model = _env("CHAT_MODEL")
    client = OpenAI(base_url=_env("CHAT_BASE_URL"), api_key=_env("CHAT_API_KEY"), max_retries=0,
                    http_client=httpx.Client(verify=_cert("CHAT_CA_CERT"), timeout=60))
    resp = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": 'Reply with only this JSON, filled in: {"status": "ok", "sum": <2+3>}'}],
        max_tokens=40, temperature=0,
        extra_body={"chat_template_kwargs": {"enable_thinking": False}},
    )
    text = resp.choices[0].message.content or ""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()  # defensive: strip reasoning
    text = re.sub(r"^```(?:json)?|```$", "", text).strip()
    payload = json.loads(text)
    assert payload["status"] == "ok" and int(payload["sum"]) == 5
    assert resp.usage and resp.usage.total_tokens > 0
    _log_usage("chat_json_smoke", model, resp.usage.prompt_tokens, resp.usage.completion_tokens)


def test_postgres_and_pgvector():
    import psycopg

    dsn = os.getenv("DATABASE_URL", "postgresql:///resolveops")
    with psycopg.connect(dsn, autocommit=True) as conn:
        assert conn.execute("select 1").fetchone()[0] == 1
        available = conn.execute(
            "select count(*) from pg_available_extensions where name = 'vector'").fetchone()[0]
        assert available, "pgvector extension not installed for this PostgreSQL (brew install pgvector; PostgreSQL 17)"
        conn.execute("create extension if not exists vector")
        dist = conn.execute("select '[1,0,0]'::vector <=> '[0,1,0]'::vector").fetchone()[0]
        assert abs(dist - 1.0) < 1e-6  # cosine distance of orthogonal vectors


def test_reranker_scores_relevant_above_irrelevant():
    from sentence_transformers import CrossEncoder

    model = CrossEncoder(os.getenv("RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2"), device="cpu")
    query = "payment service returns 504 gateway timeout after deploy"
    relevant = "Runbook: 504 errors from the payment API after a release are usually caused by a reduced DB connection pool."
    irrelevant = "The cafeteria menu for Friday includes pasta and a vegetarian curry."
    s_rel, s_irr = model.predict([(query, relevant), (query, irrelevant)])
    assert s_rel > s_irr
