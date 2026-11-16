"""Retrieval over the knowledge base: BM25, dense (pgvector), hybrid (RRF) and hybrid + cross-encoder rerank.

ACL is applied BEFORE ranking: documents with a project list (incident notes) are only searchable by
callers authorised for one of those projects; public docs and runbooks have no project restriction.

    r = Retriever("c450")
    hits = r.search("payments 504 gateway timeout", mode="hybrid_rerank", k=5, projects=["Alpha"])
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from functools import lru_cache

from rank_bm25 import BM25Okapi

from resolveops.config import get_settings
from resolveops.db import get_pool
from resolveops.embeddings import get_embedder
from resolveops.observability.tracing import span

MODES = ("bm25", "dense", "hybrid", "hybrid_rerank")
RRF_K = 60
CANDIDATES = 50
RERANK_POOL = 30
_STOP = set("a an the and or of to in on for with is are was were be by at as it this that from how what why "
            "do does i we you can not no".split())


def tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9_]+", text.lower()) if t not in _STOP and len(t) > 1]


@dataclass
class Hit:
    chunk_id: str
    doc_id: str
    title: str
    source: str
    text: str
    score: float
    rank: int = 0

    @property
    def citation(self) -> str:
        return f"DOC-{self.doc_id}#{self.chunk_id.split('#', 1)[1]}@v1"


@lru_cache(maxsize=1)
def _reranker():
    from sentence_transformers import CrossEncoder
    return CrossEncoder(get_settings().retrieval.reranker_model, device="cpu")


class Retriever:
    def __init__(self, config: str = "c450") -> None:
        self.config = config
        with get_pool().connection() as conn:
            rows = conn.execute("""
                select c.chunk_id, c.doc_id, c.text, d.title, d.source, d.projects
                from resolveops.knowledge_chunks c join resolveops.knowledge_documents d using (doc_id)
                where c.config = %s order by c.chunk_id""", (config,)).fetchall()
        if not rows:
            raise RuntimeError(f"no chunks for config {config} - run python -m resolveops.rag.ingest")
        self.rows = rows
        self.by_id = {r["chunk_id"]: r for r in rows}
        self._bm25 = BM25Okapi([tokenize(r["text"]) for r in rows])

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _allowed(row: dict, projects: list[str] | None) -> bool:
        return projects is None or not row["projects"] or bool(set(row["projects"]) & set(projects))

    def _hit(self, chunk_id: str, score: float) -> Hit:
        r = self.by_id[chunk_id]
        return Hit(chunk_id, r["doc_id"], r["title"], r["source"], r["text"], float(score))

    # ------------------------------------------------------------------ retrievers
    def bm25(self, query: str, k: int, projects: list[str] | None = None) -> list[Hit]:
        scores = self._bm25.get_scores(tokenize(query))
        order = sorted((i for i, r in enumerate(self.rows) if self._allowed(r, projects)),
                       key=lambda i: -scores[i])[:k]
        return [self._hit(self.rows[i]["chunk_id"], scores[i]) for i in order]

    def dense(self, query: str, k: int, projects: list[str] | None = None) -> list[Hit]:
        vec = str(get_embedder().embed_query(query))
        with get_pool().connection() as conn:
            rows = conn.execute("""
                select c.chunk_id, 1 - (c.embedding <=> %s::vector) as score
                from resolveops.knowledge_chunks c join resolveops.knowledge_documents d using (doc_id)
                where c.config = %s and (%s::text[] is null or cardinality(d.projects) = 0 or d.projects && %s::text[])
                order by c.embedding <=> %s::vector limit %s""",
                                (vec, self.config, projects, projects, vec, k)).fetchall()
        return [self._hit(r["chunk_id"], r["score"]) for r in rows]

    def hybrid(self, query: str, k: int, projects: list[str] | None = None) -> list[Hit]:
        fused: dict[str, float] = {}
        for hits in (self.bm25(query, CANDIDATES, projects), self.dense(query, CANDIDATES, projects)):
            for rank, h in enumerate(hits, 1):
                fused[h.chunk_id] = fused.get(h.chunk_id, 0.0) + 1.0 / (RRF_K + rank)
        top = sorted(fused.items(), key=lambda x: -x[1])[:k]
        return [self._hit(cid, s) for cid, s in top]

    def rerank(self, query: str, hits: list[Hit], k: int) -> list[Hit]:
        if not hits:
            return []
        scores = _reranker().predict([(query, h.text[:2000]) for h in hits])
        for h, s in zip(hits, scores):
            h.score = float(s)
        return sorted(hits, key=lambda h: -h.score)[:k]

    def search(self, query: str, *, mode: str = "hybrid_rerank", k: int = 5,
               projects: list[str] | None = None) -> list[Hit]:
        with span("rag.search", kind="RETRIEVER", **{"retrieval.mode": mode, "retrieval.config": self.config,
                                                    "input.value": query}) as sp:
            t0 = time.perf_counter()
            if mode == "bm25":
                hits = self.bm25(query, k, projects)
            elif mode == "dense":
                hits = self.dense(query, k, projects)
            elif mode == "hybrid":
                hits = self.hybrid(query, k, projects)
            elif mode == "hybrid_rerank":
                hits = self.rerank(query, self.hybrid(query, RERANK_POOL, projects), k)
            else:
                raise ValueError(f"unknown mode {mode}")
            for i, h in enumerate(hits, 1):
                h.rank = i
            sp.set_attribute("retrieval.latency_ms", round((time.perf_counter() - t0) * 1000, 1))
            sp.set_attribute("retrieval.documents", ",".join(h.citation for h in hits))
            return hits


def unique_docs(hits: list[Hit]) -> list[str]:
    seen, out = set(), []
    for h in hits:
        if h.doc_id not in seen:
            seen.add(h.doc_id)
            out.append(h.doc_id)
    return out
