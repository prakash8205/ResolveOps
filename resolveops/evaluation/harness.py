"""Evaluation harness: run a strategy over gold cases, save raw outputs + scores + summary.

    .venv/bin/python -m resolveops.evaluation.harness --strategy A --limit 8 --run-id dev_A
    .venv/bin/python -m resolveops.evaluation.harness --strategy C --run-id baseline_C        # full 80

Outputs (results/baseline/<run_id>/):
  cases.jsonl   one line per case: raw text of every call, parsed answer, score, tokens, latency
  summary.json  per-slice accuracy/score, JSON validity, tokens, latency p50/p95, failure taxonomy
  summary.md    the same, human-readable
Resumable: re-running with the same run id skips cases already in cases.jsonl.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from resolveops.config import get_settings
from resolveops.evaluation.scoring import score_case
from resolveops.evaluation.strategies import STRATEGIES
from resolveops.llm.client import LLMClient, get_llm
from resolveops.llm.tokens import TokenBudget
from resolveops.llm.usage import usage_run
from resolveops.observability.tracing import setup_from_settings, span

ROOT = Path(__file__).resolve().parents[2]
GOLD = ROOT / "eval" / "gold_set.jsonl"
CASE_BUDGET = 40_000          # generous: the baseline measures natural cost (agents get AGENT_QUERY_TOKEN_BUDGET)


def load_gold(path: Path = GOLD) -> list[dict]:
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    v = sorted(values)
    idx = min(len(v) - 1, max(0, int(round(q * (len(v) - 1)))))
    return round(v[idx], 2)


def run_case(llm: LLMClient, strategy: str, case: dict) -> dict:
    budget = TokenBudget(CASE_BUDGET)
    t0 = time.perf_counter()
    with span("eval.case", kind="CHAIN", case_id=case["id"], strategy=strategy, slice=case["slice"]):
        env, calls, meta = STRATEGIES[strategy](llm, case, budget)
    wall = time.perf_counter() - t0
    score = score_case(case, env, meta.get("evidence_ids"))
    first_valid = None
    if calls:
        first_valid = not meta.get("repaired", False)
    return {
        "case_id": case["id"], "slice": case["slice"], "task": case["task"], "strategy": strategy,
        "answer": env, "score": score, "valid": env is not None, "valid_first_try": bool(first_valid and env),
        "repaired": bool(meta.get("repaired")), "error": meta.get("error"),
        "meta": {k: v for k, v in meta.items() if k not in ("repaired", "error")},
        "calls": [{"raw": c.raw_text, "prompt_tokens": c.prompt_tokens, "completion_tokens": c.completion_tokens,
                   "latency_s": round(c.latency_s, 3), "retries": c.retries, "finish": c.finish_reason}
                  for c in calls],
        "n_calls": len(calls), "tokens": sum(c.total_tokens for c in calls),
        "prompt_tokens": sum(c.prompt_tokens for c in calls),
        "completion_tokens": sum(c.completion_tokens for c in calls),
        "latency_s": round(wall, 3), "model_latency_s": round(sum(c.latency_s for c in calls), 3),
    }


def summarise(rows: list[dict], meta: dict) -> dict:
    by_slice: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_slice[r["slice"]].append(r)

    def block(rs: list[dict]) -> dict:
        lat = [r["latency_s"] for r in rs]
        return {"n": len(rs), "accuracy": round(sum(r["score"]["correct"] for r in rs) / len(rs), 4),
                "mean_score": round(sum(r["score"]["score"] for r in rs) / len(rs), 4),
                "json_valid": round(sum(r["valid"] for r in rs) / len(rs), 4),
                "json_valid_first_try": round(sum(r["valid_first_try"] for r in rs) / len(rs), 4),
                "avg_calls": round(sum(r["n_calls"] for r in rs) / len(rs), 2),
                "avg_tokens": round(sum(r["tokens"] for r in rs) / len(rs), 1),
                "total_tokens": sum(r["tokens"] for r in rs),
                "latency_p50_s": pct(lat, 0.5), "latency_p95_s": pct(lat, 0.95)}

    failures = Counter(r["score"]["failure"] for r in rows if r["score"]["failure"])
    return {**meta, "overall": block(rows), "by_slice": {k: block(v) for k, v in sorted(by_slice.items())},
            "failures": dict(failures.most_common()),
            "hallucinated_id_cases": [r["case_id"] for r in rows if r["score"].get("hallucinated_ids")]}


def to_markdown(s: dict) -> str:
    o = s["overall"]
    lines = [f"# Run {s['run_id']} — strategy {s['strategy']}",
             f"Model `{s['model']}` · endpoint `{s['endpoint']}` · gold `{s['gold_sha256'][:12]}` · "
             f"{s['finished_at']}", "",
             "| slice | n | accuracy | mean score | JSON valid | valid 1st try | avg calls | avg tokens | p50 s | p95 s |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for name, b in list(s["by_slice"].items()) + [("**overall**", o)]:
        lines.append(f"| {name} | {b['n']} | {b['accuracy']:.2f} | {b['mean_score']:.2f} | {b['json_valid']:.2f} | "
                     f"{b['json_valid_first_try']:.2f} | {b['avg_calls']} | {b['avg_tokens']:.0f} | "
                     f"{b['latency_p50_s']} | {b['latency_p95_s']} |")
    lines += ["", "Failures: " + ", ".join(f"{k} {v}" for k, v in s["failures"].items()),
              f"Total tokens: {o['total_tokens']}"]
    return "\n".join(lines) + "\n"


def run(strategy: str, run_id: str, *, limit: int | None = None, ids: list[str] | None = None,
        slices: list[str] | None = None, out_root: Path | None = None) -> dict:
    setup_from_settings()
    s = get_settings()
    gold_bytes = GOLD.read_bytes()
    cases = load_gold()
    if ids:
        cases = [c for c in cases if c["id"] in ids]
    if slices:
        cases = [c for c in cases if c["slice"] in slices]
    if limit:
        cases = cases[:limit]
    out = (out_root or ROOT / "results" / "baseline") / run_id
    out.mkdir(parents=True, exist_ok=True)
    path = out / "cases.jsonl"
    done = {json.loads(x)["case_id"] for x in path.read_text().splitlines()} if path.exists() else set()
    llm = get_llm()
    with usage_run(run_id):
        for i, case in enumerate(cases, 1):
            if case["id"] in done:
                continue
            row = run_case(llm, strategy, case)
            with path.open("a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(f"[{i}/{len(cases)}] {case['id']} {case['slice']:<14} correct={row['score']['correct']!s:<5} "
                  f"score={row['score']['score']:.2f} tokens={row['tokens']} {row['latency_s']:.1f}s "
                  f"{row['score']['failure'] or ''}", flush=True)
    wanted = {c["id"] for c in cases}
    rows = [r for r in map(json.loads, path.read_text().splitlines()) if r["case_id"] in wanted]
    summary = summarise(rows, {"run_id": run_id, "strategy": strategy, "model": llm.model, "endpoint": llm.endpoint,
                               "gold_sha256": hashlib.sha256(gold_bytes).hexdigest(), "n_cases": len(rows),
                               "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                               "thinking_disabled": s.llm.disable_thinking, "temperature": s.llm.temperature})
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    (out / "summary.md").write_text(to_markdown(summary))
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategy", required=True, choices=sorted(STRATEGIES))
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--ids", nargs="*")
    ap.add_argument("--slices", nargs="*")
    a = ap.parse_args()
    summary = run(a.strategy, a.run_id, limit=a.limit, ids=a.ids, slices=a.slices)
    print(to_markdown(summary))


if __name__ == "__main__":
    main()
