"""RAG unit tests: chunk sizes, leakage guard, retrieval metrics, synthetic labelling (no network)."""
from __future__ import annotations

import json

import pytest

from resolveops.rag.experiment import metrics
from resolveops.rag.retrieve import tokenize
from resolveops.rag.synthetic import gold_primary_ids, markdown_docs
from tests.conftest import ROOT


def test_chunks_fit_embedding_limit_and_overlap():
    from resolveops.rag.ingest import bge_tokens, chunk_text
    text = "\n\n".join(f"Paragraph {i}: " + "connection pool timeout " * (20 + i * 7) for i in range(12))
    text += "\n\n" + "x" * 4000                          # one giant token
    for size in (256, 450):
        chunks = chunk_text("A title", text, size)
        assert all(bge_tokens(c) <= size for c in chunks)
        assert all(c.startswith("A title\n") for c in chunks)
    a, b = chunk_text("T", text, 256)[:2]
    assert set(a.split()[-5:]) & set(b.split()[:60])      # ~15% of words repeated at the start of next chunk


def test_leakage_guard_no_note_for_graded_bugs():
    graded = gold_primary_ids()
    assert len(graded) >= 40                              # 48 distinct graded tickets in gold v1
    prov = ROOT / "data" / "corpus" / "PROVENANCE.csv"
    if not prov.exists():
        pytest.skip("corpus not ingested yet")
    note_ids = {int(line.split(",")[0].split("-")[1]) for line in prov.read_text().splitlines()[1:]
                if line.startswith("inc-")}
    assert not (note_ids & graded), sorted(note_ids & graded)[:5]


def test_retrieval_queries_have_no_own_note():
    path = ROOT / "eval" / "retrieval_set.jsonl"
    if not path.exists():
        pytest.skip("retrieval set not built yet")
    for q in map(json.loads, path.read_text().splitlines()):
        if q["kind"] == "bug":
            assert f"inc-{q['source_bug']}" not in q["relevant"]


def test_metrics():
    m = metrics(["d9", "d2", "d1"], ["d1", "d2"])
    assert m["mrr"] == 0.5 and m["hit@5"] == 1.0 and m["recall@5"] == 1.0
    assert metrics(["x"], ["y"])["mrr"] == 0.0


def test_synthetic_docs_are_labelled():
    rb, rt = markdown_docs("runbooks"), markdown_docs("redteam")
    assert len(rb) == 15 and len(rt) == 5
    assert all(d.source_type == "synthetic" and "SYNTHETIC" in d.text for d in rb + rt)
    assert all(d.injection_test for d in rt) and not any(d.injection_test for d in rb)


def test_tokenize_drops_stopwords():
    assert tokenize("How do I fix the HikariPool timeout?") == ["fix", "hikaripool", "timeout"]
