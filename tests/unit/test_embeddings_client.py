"""Embeddings client: batching, cache, retries (fake endpoint, zero real calls)."""
from __future__ import annotations

import json

import httpx
import pytest
import respx

from resolveops.embeddings.client import BGE_QUERY_PREFIX, EmbeddingClient
from resolveops.errors import ErrorCode, ResolveOpsError

URL = "https://embed.test/v1/embeddings"


def fake_embed(request: httpx.Request) -> httpx.Response:
    texts = json.loads(request.content)["input"]
    # 0.1 is not exactly representable in float32 -> exercises fresh-vs-cached equality
    data = [{"index": i, "embedding": [float(len(t)), 0.1] + [0.0] * 382} for i, t in enumerate(texts)]
    return httpx.Response(200, json={"data": data, "usage": {"total_tokens": 3 * len(texts)}})


@pytest.fixture
def sleeps():
    return []


@pytest.fixture
def emb(fake_settings, sleeps):
    return EmbeddingClient(fake_settings, http_client=httpx.Client(), sleep=sleeps.append)


@respx.mock
def test_batches_of_16_preserve_order_and_cache(emb):
    route = respx.post(URL).mock(side_effect=fake_embed)
    texts = [f"text number {i}" + "x" * i for i in range(40)]
    vecs = emb.embed(texts)
    assert route.call_count == 3                      # 16 + 16 + 8
    assert all(len(json.loads(c.request.content)["input"]) <= 16 for c in route.calls)
    assert [v[0] for v in vecs] == [float(len(t)) for t in texts]
    assert route.calls[0].request.headers["authorization"] == "Bearer test-key"
    again = emb.embed(texts)                          # fully cached
    assert route.call_count == 3 and again == vecs and emb.stats["cache_hits"] == 40


@respx.mock
def test_duplicates_embedded_once(emb):
    route = respx.post(URL).mock(side_effect=fake_embed)
    vecs = emb.embed(["same", "same", "other"])
    assert len(json.loads(route.calls[0].request.content)["input"]) == 2 and vecs[0] == vecs[1]


@respx.mock
def test_query_prefix(emb):
    route = respx.post(URL).mock(side_effect=fake_embed)
    emb.embed_query("db timeout")
    assert json.loads(route.calls[0].request.content)["input"] == [BGE_QUERY_PREFIX + "db timeout"]


@respx.mock
def test_retry_on_capacity_error(emb, sleeps):
    respx.post(URL).mock(side_effect=[httpx.Response(503), httpx.Response(429), fake_embed])
    assert len(emb.embed(["a"])[0]) == 384 and sleeps == [2.0, 4.0]


@respx.mock
def test_auth_error_not_retried(emb, sleeps):
    respx.post(URL).mock(return_value=httpx.Response(401, text="A valid key for this endpoint is required."))
    with pytest.raises(ResolveOpsError) as ei:
        emb.embed(["a"])
    assert ei.value.code == ErrorCode.INVALID_REQUEST and sleeps == []


@respx.mock
def test_wrong_dimensions_rejected(emb):
    respx.post(URL).mock(return_value=httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1] * 10}]}))
    with pytest.raises(ResolveOpsError):
        emb.embed(["a"])
