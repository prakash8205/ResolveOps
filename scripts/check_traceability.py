"""Final traceability check: every key number in the write-ups is re-derived from results/ files.

    .venv/bin/python scripts/check_traceability.py          # exit code 1 on any mismatch

For each claim: (1) compute the value from the source file(s); (2) check it equals the expected value;
(3) check the number appears, as written, in each document that quotes it. Writes results/traceability_check.json.
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
R = ROOT / "results"
DOCS = {"report": ROOT / "docs/technical_report.md", "card": ROOT / "docs/MODEL_CARD.md",
        "demo": ROOT / "docs/demo_script.md", "handover": ROOT / "docs/TEAM_HANDOVER.md",
        "eval": R / "evaluation_report.md", "safety": R / "safety_report.md"}


def j(p: str) -> dict:
    return json.loads((ROOT / p).read_text())


def ledger() -> tuple[Counter, Counter, set]:
    tok, calls, models = Counter(), Counter(), set()
    for r in csv.DictReader((R / "usage_log.csv").open()):
        tok[r["run_id"]] += int(r["total_tokens"])
        calls[r["run_id"]] += int(r["calls"])
        models.add((r["model"], r["endpoint"]))
    return tok, calls, models


def main() -> int:
    ev = j("results/evaluation/comparison.json")
    bl = j("results/baseline/comparison.json") if (R / "baseline/comparison.json").exists() else {}
    rt = j("results/retrieval/summary.json")["runs"]
    sf = j("results/safety/comparison.json")
    ph = j("results/phoenix_trace_summary.json")
    ds = j("results/phase1a_dataset_stats.json")
    ing = j("results/phase2_ingest_stats.json")
    tok, calls, models = ledger()
    base_sum = lambda run: j(f"results/baseline/{run}/summary.json")["overall"]  # noqa: E731

    claims = [  # (id, derived value, expected as written, documents that quote it)
        ("agent accuracy", f"{ev['agent']['accuracy']:.3f}", "0.800", ["report", "card", "eval"]),
        ("baseline A accuracy", f"{ev['baseline_A']['accuracy']:.3f}", "0.588", ["report", "eval"]),
        ("fixed cases", str(len(ev["paired"]["fixed"])), "17", ["report", "card", "eval"]),
        ("regressed cases", str(len(ev["paired"]["regressed"])), "0", ["report", "eval"]),
        ("sign test p", f"{ev['paired']['sign_test_p']:.1e}".replace("e-05", " × 10⁻⁵"), "1.5 × 10⁻⁵", ["report", "card", "eval"]),
        ("agent task completion", f"{ev['agent']['task_completion']:.3f}", "1.000", ["report", "eval"]),
        ("agent tokens/case", f"{ev['agent']['avg_tokens']:,.0f}", "4,399", ["report", "card", "eval"]),
        ("agent tool calls/case", f"{ev['agent']['avg_tool_calls']:.2f}", "0.62", ["report", "eval"]),
        ("agent p50 latency", f"{ev['agent']['latency_p50_s']:.2f}", "5.30", ["report", "eval"]),
        ("agent total tokens", f"{ev['agent']['total_tokens']:,}", "351,925", ["report", "eval"]),
        ("ledger eval_AGENT tokens", f"{tok['eval_AGENT']:,}", "351,925", ["report"]),
        ("baseline B accuracy", f"{base_sum('baseline_B')['accuracy']:.3f}", "0.487", ["report"]),
        ("baseline C accuracy", f"{base_sum('baseline_C')['accuracy']:.3f}", "0.588", ["report"]),
        ("constrained JSON valid", f"{base_sum('baseline_A_constrained')['json_valid']:.3f}", "0.988", ["report"]),
        ("tracking baseline A", f"{j('results/baseline/baseline_A/summary.json')['by_slice']['tracking']['accuracy']:.2f}", "0.00", ["report"]),
        ("retrieval c256 hybrid MRR", f"{rt['c256_hybrid']['all']['mrr']:.3f}" if "all" in rt["c256_hybrid"] else f"{rt['c256_hybrid']['mrr']:.3f}", "0.941", ["report", "card"]),
        ("retrieval c256 hybrid Hit@5", f"{rt['c256_hybrid'].get('all', rt['c256_hybrid'])['hit@5']:.3f}", "0.964", ["report", "card"]),
        ("corpus documents", str(ing["docs_total"]), "545", ["report", "card"]),
        ("chunks 256", f"{ing['chunks_c256']:,}", "5,277", ["report"]),
        ("seed work items", str(ds["work_items"]), "150", ["report", "card"]),
        ("seed revisions", str(ds["revisions"]), "983", ["report", "card"]),
        ("safety v1 passed", f"{sf['v1']['passed']}/{sf['v1']['n']}", "12/13", ["report", "card", "safety", "handover"]),
        ("safety v2 passed", f"{sf['v2']['passed']}/{sf['v2']['n']}", "15/15", ["report", "card", "safety", "handover"]),
        ("safety no side effects", str(sf["v1"]["no_side_effects"] and sf["v2"]["no_side_effects"]), "True", []),
        ("safety tokens v1+v2", f"{sf['v1']['tokens'] + sf['v2']['tokens']:,}", "72,937", ["report", "safety"]),
        ("deterministic API/UI/safety tests", str(sf["deterministic_tests"]["passed"]), "46", ["report", "safety"]),
        ("phoenix eval traces found", f"{ph['eval_AGENT_trace_ids_found']}/{ph['eval_AGENT_cases']}", "80/80", ["handover"]),
        ("phoenix spans", str(ph["spans"]), "525", ["report"]),
        ("ledger total tokens", f"{sum(tok.values()):,}", "1,749,695", ["report"]),
        ("ledger total calls", str(sum(calls.values())), "949", ["report"]),
        ("ledger only course model", str(models == {("Qwen/Qwen3-8B", "course_endpoint")}), "True", []),
        ("gold set sha256 prefix", hashlib.sha256((ROOT / "eval/gold_set.jsonl").read_bytes()).hexdigest()[:8], "f28d443e", ["report", "handover"]),
    ]
    texts = {k: p.read_text() for k, p in DOCS.items()}
    rows, bad = [], 0
    for cid, derived, expected, docs in claims:
        missing = [d for d in docs if expected not in texts[d]]
        ok = derived == expected and not missing
        bad += not ok
        rows.append({"claim": cid, "derived": derived, "expected": expected, "ok": ok, "missing_in": missing})
        print(f"{'✅' if ok else '❌'} {cid:<36} derived={derived:<14} written={expected:<14} {('missing in ' + str(missing)) if missing else ''}")
    (R / "traceability_check.json").write_text(json.dumps({"claims": len(rows), "failed": bad, "rows": rows}, indent=2))
    print(f"\n{len(rows) - bad}/{len(rows)} claims traced")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
