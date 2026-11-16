"""Embeddings client for the course bge-small-en-v1.5 endpoint (384-d).

- batches of <= 16 texts (server limit)
- retries 429/5xx/connection errors with 2/4/8 s backoff
- disk cache (SQLite, keyed by sha256(model + text)) so re-indexing never re-pays for vectors
- warns when a text is longer than ~450 tokens (bge-small truncates at 512 model tokens)
"""
from __future__ import annotations

import hashlib
import sqlite3
import threading
import time
from array import array
from pathlib import Path
from typing import Callable, Sequence

import httpx

from resolveops.config import Settings, get_settings
from resolveops.errors import ErrorCode, ResolveOpsError, UpstreamRateLimited, UpstreamUnavailable
from resolveops.llm.tokens import estimate_tokens
from resolveops.observability.logging import get_logger, log_event
from resolveops.observability.tracing import span

log = get_logger(__name__)
RETRYABLE = {429, 500, 502, 503, 504}
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class EmbeddingCache:
    """Tiny SQLite key-value store: hash -> float32 vector bytes."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.execute("create table if not exists emb (k text primary key, v blob not null)")
        self._lock = threading.Lock()

    def get_many(self, keys: Sequence[str]) -> dict[str, list[float]]:
        out: dict[str, list[float]] = {}
        with self._lock:
            for i in range(0, len(keys), 500):
                chunk = list(keys[i:i + 500])
                q = f"select k, v from emb where k in ({','.join('?' * len(chunk))})"
                for k, v in self._conn.execute(q, chunk):
                    out[k] = array("f", v).tolist()
        return out

    def put_many(self, items: dict[str, list[float]]) -> None:
        with self._lock, self._conn:
            self._conn.executemany("insert or replace into emb values (?, ?)",
                                   [(k, array("f", v).tobytes()) for k, v in items.items()])

    def __len__(self) -> int:
        return self._conn.execute("select count(*) from emb").fetchone()[0]


class EmbeddingClient:
    def __init__(self, settings: Settings | None = None, *, http_client: httpx.Client | None = None,
                 cache: EmbeddingCache | None = None, sleep: Callable[[float], None] = time.sleep,
                 retry_delays_s: Sequence[float] | None = None) -> None:
        self.s = settings or get_settings()
        cfg = self.s.embed
        self.model, self.dims, self.batch_size = cfg.model, cfg.dims, cfg.batch_size
        self.url = cfg.base_url.rstrip("/") + "/embeddings"
        self._headers = {"Authorization": f"Bearer {cfg.api_key.get_secret_value()}"}
        self._http = http_client or httpx.Client(verify=str(cfg.ca_cert), timeout=60)
        self.cache = cache or EmbeddingCache(cfg.cache_path)
        self._sleep = sleep
        self._delays = list(retry_delays_s if retry_delays_s is not None else self.s.llm.retry_delays_s)
        self.stats = {"requests": 0, "cache_hits": 0, "embedded": 0, "tokens": 0}

    def _key(self, text: str) -> str:
        return hashlib.sha256(f"{self.model}\x00{text}".encode()).hexdigest()

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed document texts. Order of output matches input."""
        if not texts:
            return []
        keys = [self._key(t) for t in texts]
        cached = self.cache.get_many(list(dict.fromkeys(keys)))
        self.stats["cache_hits"] += sum(1 for k in keys if k in cached)
        todo: dict[str, str] = {}
        for k, t in zip(keys, texts):
            if k not in cached and k not in todo:
                todo[k] = t
                if estimate_tokens(t) > self.s.embed.max_chunk_tokens:
                    log_event(log, "embed_text_too_long", level=30, est_tokens=estimate_tokens(t))
        if todo:
            with span("embeddings.embed", kind="EMBEDDING", **{"embedding.model_name": self.model,
                                                             "embedding.count": len(todo)}):
                items = list(todo.items())
                for i in range(0, len(items), self.batch_size):
                    batch = items[i:i + self.batch_size]
                    vectors = self._post([t for _, t in batch])
                    # round-trip through float32 so fresh and cached results are bit-identical
                    fresh = {k: array("f", v).tolist() for (k, _), v in zip(batch, vectors)}
                    self.cache.put_many(fresh)
                    cached.update(fresh)
        return [cached[k] for k in keys]

    def embed_query(self, query: str) -> list[float]:
        """bge models retrieve better when *queries* (not documents) carry this instruction prefix."""
        return self.embed([BGE_QUERY_PREFIX + query])[0]

    def _post(self, batch: list[str]) -> list[list[float]]:
        attempt = 0
        while True:
            self.stats["requests"] += 1
            try:
                r = self._http.post(self.url, headers=self._headers, json={"model": self.model, "input": batch})
                status = r.status_code
            except (httpx.TimeoutException, httpx.TransportError) as e:
                status, r = None, None
                err: Exception | None = e
            else:
                err = None
            if r is not None and status == 200:
                data = sorted(r.json()["data"], key=lambda d: d.get("index", 0))
                vecs = [d["embedding"] for d in data]
                if len(vecs) != len(batch) or any(len(v) != self.dims for v in vecs):
                    raise ResolveOpsError("Embeddings response shape mismatch", code=ErrorCode.TOOL_ERROR)
                self.stats["embedded"] += len(batch)
                self.stats["tokens"] += (r.json().get("usage") or {}).get("total_tokens", 0)
                return vecs
            if status is not None and status not in RETRYABLE:
                raise ResolveOpsError(f"Embeddings endpoint rejected request: HTTP {status}",
                                      code=ErrorCode.INVALID_REQUEST, details={"status": status})
            if attempt >= len(self._delays):
                cls = UpstreamRateLimited if status == 429 else UpstreamUnavailable
                raise cls(f"Embeddings endpoint failed after {attempt} retries ({status or err})")
            delay = self._delays[attempt]
            attempt += 1
            log_event(log, "embed_retry", level=30, status=status, delay_s=delay, attempt=attempt)
            self._sleep(delay)


_default: EmbeddingClient | None = None


def get_embedder() -> EmbeddingClient:
    global _default
    if _default is None:
        _default = EmbeddingClient()
    return _default
