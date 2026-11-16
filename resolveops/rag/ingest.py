"""Knowledge-base ingestion: load -> redact -> cap -> provenance ledger -> chunk -> embed -> store.

    .venv/bin/python -m resolveops.rag.ingest            # full rebuild (embeddings come from the disk cache)
Outputs: resolveops.knowledge_documents / knowledge_chunks, data/corpus/PROVENANCE.csv, data/corpus/ATTRIBUTION.md
"""
from __future__ import annotations

import csv
import hashlib
import re
import time
from collections import Counter
from functools import lru_cache
from datetime import datetime, timezone
from pathlib import Path

from resolveops.db import apply_schema, get_pool
from resolveops.embeddings import get_embedder
from resolveops.llm.tokens import estimate_tokens, truncate_to_tokens
from resolveops.observability.redaction import redact
from resolveops.rag.loaders import Doc, load_azure, load_k8s, load_owasp, load_postgres
from resolveops.rag.synthetic import incident_notes, markdown_docs

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "data" / "corpus"
MAX_DOC_TOKENS = 4000
CONFIGS = {"c256": 256, "c450": 450}
OVERLAP = 0.15


@lru_cache(maxsize=1)
def _bge():
    from transformers import AutoTokenizer
    return AutoTokenizer.from_pretrained("BAAI/bge-small-en-v1.5")


def bge_tokens(text: str) -> int:
    """Token count in the EMBEDDING model's own tokenizer (incl. [CLS]/[SEP]); the server rejects > 512."""
    return len(_bge()(text, add_special_tokens=True, truncation=False)["input_ids"])


def _split_words(words: list[str], budget: int, count) -> list[list[str]]:
    """Split one over-long paragraph into word windows that each fit the budget."""
    def fit(cur: list[str]) -> tuple[list[str], list[str]]:
        """Largest prefix of cur that fits the budget, plus the spilled remainder."""
        spill: list[str] = []
        while len(cur) > 1 and count(" ".join(cur)) > budget:
            spill.insert(0, cur.pop())
        if count(" ".join(cur)) > budget:                     # one giant token (URL, base64): hard cut
            cur = [cur[0][:200]]
        return cur, spill

    out: list[list[str]] = []
    cur: list[str] = []
    for w in words:
        cur.append(w)
        if len(cur) % 8 == 0 and count(" ".join(cur)) > budget:
            done, cur = fit(cur)
            out.append(done)
    while cur:
        done, cur = fit(cur)
        out.append(done)
    return out


def chunk_text(title: str, text: str, size: int, overlap: float = OVERLAP, count=bge_tokens) -> list[str]:
    """Paragraph-aware chunking measured in bge tokens (the embedding model's tokenizer).

    Each chunk is prefixed with the document title; consecutive chunks share ~15% of words (overlap).
    """
    header = f"{title}\n"
    budget = size - count(header)
    pieces: list[str] = []
    for p in (x.strip() for x in re.split(r"\n\s*\n", text)):
        if not p:
            continue
        if count(p) <= budget:
            pieces.append(p)
        else:
            pieces += [" ".join(w) for w in _split_words(p.split(), budget, count)]
    chunks: list[str] = []
    cur = ""
    for piece in pieces:
        cand = f"{cur}\n\n{piece}" if cur else piece
        if count(cand) <= budget:
            cur = cand
            continue
        if cur:
            chunks.append(cur)
            words = cur.split()
            tail = " ".join(words[-max(1, int(len(words) * overlap)):])
            cur = f"{tail}\n\n{piece}"
            if count(cur) > budget:
                cur = piece
        else:
            cur = piece
    if cur:
        chunks.append(cur)
    return [header + c for c in chunks]


def load_all(conn) -> list[Doc]:
    docs = load_k8s() + load_azure() + load_postgres() + load_owasp()
    docs += incident_notes(conn) + markdown_docs("runbooks") + markdown_docs("redteam")
    ids = Counter(d.doc_id for d in docs)
    dup = [k for k, v in ids.items() if v > 1]
    if dup:
        raise RuntimeError(f"duplicate doc ids: {dup[:5]}")
    return docs


def run(embed: bool = True) -> dict:
    apply_schema()
    pool = get_pool()
    t0 = time.time()
    stats: Counter = Counter()
    retrieved = datetime.now(timezone.utc).date().isoformat()
    with pool.connection() as conn:
        docs = load_all(conn)
        conn.execute("truncate resolveops.knowledge_chunks, resolveops.knowledge_documents")
        ledger = []
        all_chunks: list[tuple] = []
        for d in docs:
            clean = redact(d.text, keep_ips=True)
            n_red = clean.count("[REDACTED:")
            truncated = estimate_tokens(clean) > MAX_DOC_TOKENS
            if truncated:
                clean = truncate_to_tokens(clean, MAX_DOC_TOKENS)
            sha = hashlib.sha256(clean.encode()).hexdigest()
            status = (f"redacted:{n_red}" if n_red else "clean") + (";truncated" if truncated else "")
            conn.execute("""insert into resolveops.knowledge_documents (doc_id, source, source_type, title, url, licence,
                            version, sha256, projects, redaction_status, injection_test, n_tokens, text)
                            values (%s,%s,%s,%s,%s,%s,1,%s,%s,%s,%s,%s,%s)""",
                         (d.doc_id, d.source, d.source_type, d.title, d.url, d.licence, sha, d.projects, status,
                          d.injection_test, estimate_tokens(clean), clean))
            ledger.append({"doc_id": d.doc_id, "source": d.source, "source_type": d.source_type, "title": d.title,
                           "url": d.url, "licence": d.licence, "retrieved_at": retrieved, "sha256": sha, "version": 1,
                           "projects": ";".join(d.projects), "redaction_status": status,
                           "injection_test": d.injection_test})
            stats[f"docs_{d.source}"] += 1
            for cfg, size in CONFIGS.items():
                for i, ch in enumerate(chunk_text(d.title, clean, size)):
                    all_chunks.append((f"{d.doc_id}#{cfg}-{i}", d.doc_id, cfg, i, ch, bge_tokens(ch)))
                    stats[f"chunks_{cfg}"] += 1
        vectors: list = [None] * len(all_chunks)
        if embed:
            emb = get_embedder()
            texts = [c[4] for c in all_chunks]
            for i in range(0, len(texts), 256):                 # progress-friendly batches (client batches by 16)
                vectors[i:i + 256] = emb.embed(texts[i:i + 256])
            stats["embed_requests"] = emb.stats["requests"]
            stats["embed_cache_hits"] = emb.stats["cache_hits"]
            stats["embed_tokens"] = emb.stats["tokens"]
        with conn.cursor() as cur:
            cur.executemany("""insert into resolveops.knowledge_chunks (chunk_id, doc_id, config, ord, text, n_tokens, embedding)
                               values (%s,%s,%s,%s,%s,%s,%s::vector)""",
                            [(*c, str(v) if v is not None else None) for c, v in zip(all_chunks, vectors)])
        conn.commit()
    with (CORPUS / "PROVENANCE.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(ledger[0]))
        w.writeheader()
        w.writerows(ledger)
    stats["docs_total"] = len(ledger)
    stats["seconds"] = round(time.time() - t0, 1)
    return dict(stats)


def main() -> None:
    import json
    print(json.dumps(run(), indent=1))


if __name__ == "__main__":
    main()
