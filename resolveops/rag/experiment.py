"""Retrieval experiment: chunk size x retriever, measured on eval/retrieval_set.jsonl (no chat-model calls).

    .venv/bin/python -m resolveops.rag.experiment
Metrics over the ranked list of UNIQUE documents (chunks mapped to their document):
  Hit@k     share of queries with at least one relevant doc in the top k
  Recall@k  mean fraction of a query's relevant docs found in the top k
  MRR       mean of 1 / rank of the first relevant doc (0 if none in top 10)
Writes results/retrieval/<config>_<mode>.jsonl (per query) and results/retrieval/summary.json.
"""
from __future__ import annotations

import json
import statistics
import time
from pathlib import Path

from resolveops.rag.retrieve import MODES, Retriever, unique_docs

ROOT = Path(__file__).resolve().parents[2]
QUERIES = ROOT / "eval" / "retrieval_set.jsonl"
OUT = ROOT / "results" / "retrieval"


def metrics(ranked: list[str], relevant: list[str]) -> dict:
    rel = set(relevant)
    first = next((i for i, d in enumerate(ranked[:10], 1) if d in rel), None)
    out = {"mrr": 1.0 / first if first else 0.0}
    for k in (5, 10):
        top = set(ranked[:k])
        out[f"hit@{k}"] = float(bool(top & rel))
        out[f"recall@{k}"] = len(top & rel) / len(rel)
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    queries = [json.loads(x) for x in QUERIES.read_text().splitlines()]
    summary = {"n_queries": len(queries), "runs": {}}
    for config in ("c256", "c450"):
        r = Retriever(config)
        for mode in MODES:
            rows, lat = [], []
            for q in queries:
                t0 = time.perf_counter()
                hits = r.search(q["query"], mode=mode, k=50 if mode != "hybrid_rerank" else 30, projects=q["projects"])
                lat.append((time.perf_counter() - t0) * 1000)
                ranked = unique_docs(hits)
                m = metrics(ranked, q["relevant"])
                rows.append({"qid": q["qid"], "kind": q["kind"], "top_docs": ranked[:10], **m,
                             "latency_ms": round(lat[-1], 1)})
            with (OUT / f"{config}_{mode}.jsonl").open("w") as f:
                for row in rows:
                    f.write(json.dumps(row) + "\n")

            def agg(rs, key):
                return round(sum(x[key] for x in rs) / len(rs), 4)
            block = {key: agg(rows, key) for key in ("hit@5", "hit@10", "recall@5", "recall@10", "mrr")}
            block["by_kind"] = {kind: {key: agg([x for x in rows if x["kind"] == kind], key)
                                       for key in ("hit@5", "recall@10", "mrr")} for kind in ("bug", "public", "hard")}
            block["latency_ms_p50"] = round(statistics.median(lat), 1)
            block["latency_ms_p95"] = round(sorted(lat)[int(0.95 * (len(lat) - 1))], 1)
            summary["runs"][f"{config}_{mode}"] = block
            print(f"{config:5} {mode:14} hit@5={block['hit@5']:.3f} recall@10={block['recall@10']:.3f} "
                  f"mrr={block['mrr']:.3f} p50={block['latency_ms_p50']}ms")
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
