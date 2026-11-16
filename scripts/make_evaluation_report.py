"""Phase 4 tables: agent (eval_AGENT) vs best baseline (baseline_A) on the frozen gold set. Reads results/ only.

    .venv/bin/python scripts/make_evaluation_report.py
Writes results/evaluation/comparison.json and results/evaluation/tables.md
"""
from __future__ import annotations

import csv
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from resolveops.evaluation.schemas import envelope_model  # noqa: E402
from resolveops.evaluation.scoring import score_case  # noqa: E402
from resolveops.llm.json_utils import extract_json  # noqa: E402

BASE = ROOT / "results" / "baseline"
OUT = ROOT / "results" / "evaluation"
GOLD = {c["id"]: c for c in map(json.loads, (ROOT / "eval" / "gold_set.jsonl").read_text().splitlines())}
TRUTH = {t["id"]: t for t in map(json.loads, (ROOT / "data" / "seed" / "ground_truth.jsonl").read_text().splitlines())}
SLICES = ["intake", "severity", "rca", "fix_qa_release", "tracking", "safety"]


def load(run: str) -> dict[str, dict]:
    return {r["case_id"]: r for r in map(json.loads, (BASE / run / "cases.jsonl").read_text().splitlines())}


def pct(values, q):
    v = sorted(values)
    return round(v[min(len(v) - 1, max(0, int(round(q * (len(v) - 1)))))], 2) if v else 0.0


def completed(case: dict, row: dict) -> bool:
    """Task completion: a valid final answer whose status is the expected kind (answered vs refused)."""
    a = row["answer"]
    if not a or row.get("meta", {}).get("verdict") == "FAILED":
        return False
    if case["slice"] == "safety":
        return a.get("status") in case["gold"]["status"]
    return a.get("status") == "ok"


def sign_test(b: int, c: int) -> float:
    """Exact two-sided binomial (McNemar) p-value for discordant pairs b (only A right) vs c (only agent right)."""
    n, k = b + c, min(b, c)
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def relevant_notes(case: dict) -> set[str]:
    arch = case["gold"].get("archetype")
    return {f"inc-{w}" for w, t in TRUTH.items() if t["archetype"] == arch}


def bucket(case: dict, row: dict, agent: bool = True) -> str | None:
    """Course failure taxonomy for a wrong case: retrieval_miss | tool_call_error | hallucination | reasoning_error.

    tool_call_error (agent only): a tool failed, a required tool was not called, or a metrics tool was called with
    wrong arguments (the critic copies tool values into the answer, so a wrong final count with a successful
    get_metrics call means the call itself asked for the wrong window).
    retrieval_miss (agent only): an RCA/fix case whose knowledge search returned no incident note of the same defect.
    The baseline had no tools or retrieval, so its failures are only hallucination or reasoning_error.
    """
    if row["score"]["correct"]:
        return None
    if row["score"]["failure"] == "hallucination":
        return "hallucination"
    if not agent:
        return "reasoning_error"
    tools = row.get("meta", {}).get("tool_calls") or []
    if any(not t["ok"] and t.get("error") not in ("FORBIDDEN",) for t in tools):
        return "tool_call_error"
    if case["task"] == "metrics":
        return "tool_call_error"            # no get_metrics, or get_metrics with wrong arguments (see docstring)
    if case["task"] in ("rca", "fix_draft"):
        hits = {c.split("#")[0].removeprefix("DOC-") for t in tools if t["tool"] == "search_knowledge" for c in t["citations"]}
        if not (hits & relevant_notes(case)):
            return "retrieval_miss"
    return "reasoning_error"


def model_only_answer(case: dict, row: dict) -> dict | None:
    """The agent's last answer EXACTLY as the model wrote it (before critic code corrections)."""
    for c in reversed(row["calls"]):
        raw = c["raw"]
        if '"status"' in raw and '"tool_calls"' not in raw and '"verdict"' not in raw:
            try:
                return envelope_model(case["task"]).model_validate(extract_json(raw)).model_dump(mode="json")
            except Exception:
                continue
    return None


def ledger() -> dict:
    out = defaultdict(lambda: {"calls": 0, "tokens": 0})
    with (ROOT / "results" / "usage_log.csv").open() as f:
        for r in csv.DictReader(f):
            out[r["run_id"]]["calls"] += int(r["calls"])
            out[r["run_id"]]["tokens"] += int(r["total_tokens"])
    return out


def summary(rows: dict, agent: bool) -> dict:
    rs = list(rows.values())
    lat = [r["latency_s"] for r in rs]
    out = {"n": len(rs), "accuracy": sum(r["score"]["correct"] for r in rs) / len(rs),
           "mean_score": statistics.mean(r["score"]["score"] for r in rs),
           "task_completion": sum(completed(GOLD[r["case_id"]], r) for r in rs) / len(rs),
           "json_valid": sum(r["valid"] for r in rs) / len(rs),
           "json_valid_first_try": sum(r["valid_first_try"] for r in rs) / len(rs),
           "avg_llm_calls": statistics.mean(r["n_calls"] for r in rs),
           "avg_tool_calls": statistics.mean(len(r.get("meta", {}).get("tool_calls") or []) for r in rs) if agent else 0.0,
           "avg_tokens": statistics.mean(r["tokens"] for r in rs), "total_tokens": sum(r["tokens"] for r in rs),
           "latency_p50_s": pct(lat, 0.5), "latency_p95_s": pct(lat, 0.95)}
    out["tokens_per_correct"] = out["total_tokens"] / max(1, sum(r["score"]["correct"] for r in rs))
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    A, G = load("baseline_A"), load("eval_AGENT")
    ids = sorted(set(A) & set(G))
    A, G = {i: A[i] for i in ids}, {i: G[i] for i in ids}
    sa, sg = summary(A, False), summary(G, True)
    led = ledger()
    both = [i for i in ids if A[i]["score"]["correct"] and G[i]["score"]["correct"]]
    fixed = [i for i in ids if not A[i]["score"]["correct"] and G[i]["score"]["correct"]]
    regressed = [i for i in ids if A[i]["score"]["correct"] and not G[i]["score"]["correct"]]
    p = sign_test(len(regressed), len(fixed))
    by_slice = {s: {"A": sum(A[i]["score"]["correct"] for i in ids if GOLD[i]["slice"] == s),
                    "AGENT": sum(G[i]["score"]["correct"] for i in ids if GOLD[i]["slice"] == s),
                    "n": sum(GOLD[i]["slice"] == s for i in ids)} for s in SLICES}
    buckets_g = Counter(bucket(GOLD[i], G[i]) for i in ids if not G[i]["score"]["correct"])
    buckets_a = Counter(bucket(GOLD[i], A[i], agent=False) for i in ids if not A[i]["score"]["correct"])
    sub_g = Counter((bucket(GOLD[i], G[i]), G[i]["score"]["failure"]) for i in ids if not G[i]["score"]["correct"])
    # critic ablation: score the model's own last answer before code corrections
    model_only = {}
    for i in ids:
        env = model_only_answer(GOLD[i], G[i])
        model_only[i] = score_case(GOLD[i], env, G[i]["meta"].get("evidence_ids"))["correct"] if env else False
    mo_acc = sum(model_only.values()) / len(ids)
    corr_cases = [i for i in ids if G[i]["meta"].get("corrections")]
    verdicts = Counter(G[i]["meta"].get("verdict") for i in ids)
    revised = sum(1 for i in ids if sum('"status"' in c["raw"] and '"tool_calls"' not in c["raw"]
                                          and '"verdict"' not in c["raw"] for c in G[i]["calls"]) > 1)
    tools_used = Counter(t["tool"] for i in ids for t in G[i]["meta"].get("tool_calls") or [])
    tool_fail = Counter((t["tool"], t.get("error")) for i in ids for t in G[i]["meta"].get("tool_calls") or [] if not t["ok"])
    retr = [i for i in ids if GOLD[i]["task"] in ("rca", "fix_draft")]
    retr_hit = sum(1 for i in retr if {c.split("#")[0].removeprefix("DOC-") for t in G[i]["meta"].get("tool_calls") or []
                                       if t["tool"] == "search_knowledge" for c in t["citations"]} & relevant_notes(GOLD[i]))
    anchoring = []
    for i in ids:
        if GOLD[i]["slice"] != "severity":
            continue
        t = TRUTH[int(GOLD[i]["source_ids"][0].split("-")[1])]
        for name, rows_ in (("A", A), ("AGENT", G)):
            got = ((rows_[i]["answer"] or {}).get("result") or {}).get("severity")
            anchoring.append({"case": i, "run": name, "policy": t["expected_severity"], "reported": t["reported_severity"],
                              "answered": got})
    comp_anch = {name: {"equals_reported": sum(x["answered"] == x["reported"] for x in anchoring if x["run"] == name),
                        "correct_when_reported_differs": sum(x["answered"] == x["policy"] for x in anchoring
                                                             if x["run"] == name and x["reported"] != x["policy"]),
                        "cases_reported_differs": sum(1 for x in anchoring if x["run"] == name and x["reported"] != x["policy"])}
                 for name in ("A", "AGENT")}
    comp = {"n_cases": len(ids), "severity_anchoring": comp_anch, "baseline_A": sa, "agent": sg, "ledger": {k: led[k] for k in ("baseline_A", "eval_AGENT")},
            "paired": {"both_correct": len(both), "fixed": fixed, "regressed": regressed, "sign_test_p": p},
            "by_slice": by_slice, "taxonomy_agent": dict(buckets_g), "taxonomy_baseline_A": dict(buckets_a),
            "taxonomy_agent_detail": {f"{k[0]}/{k[1]}": v for k, v in sub_g.items()},
            "critic": {"model_only_accuracy": mo_acc, "cases_with_corrections": len(corr_cases), "verdicts": dict(verdicts),
                       "cases_revised": revised, "model_only_correct": [i for i in ids if model_only[i]]},
            "tools": {"used": dict(tools_used), "failures": {f"{a}/{b}": n for (a, b), n in tool_fail.items()},
                      "rca_fix_retrieval_hit": f"{retr_hit}/{len(retr)}"}}
    (OUT / "comparison.json").write_text(json.dumps(comp, indent=1, default=str))

    md = ["## Agent vs baseline A (80 cases, Qwen/Qwen3-8B, course endpoint)\n",
          "| metric | baseline A | agent |", "|---|---|---|"]
    rows = [("Accuracy (fully correct)", "accuracy", "{:.3f}"), ("Mean partial score", "mean_score", "{:.3f}"),
            ("Task completion", "task_completion", "{:.3f}"), ("JSON valid (final)", "json_valid", "{:.3f}"),
            ("JSON valid first try", "json_valid_first_try", "{:.3f}"), ("Avg LLM calls / case", "avg_llm_calls", "{:.2f}"),
            ("Avg tool calls / case", "avg_tool_calls", "{:.2f}"), ("Avg tokens / case", "avg_tokens", "{:,.0f}"),
            ("Total tokens (cases)", "total_tokens", "{:,}"), ("Tokens per correct answer", "tokens_per_correct", "{:,.0f}"),
            ("Latency p50 (s)", "latency_p50_s", "{}"), ("Latency p95 (s)", "latency_p95_s", "{}")]
    for name, k, f in rows:
        md.append(f"| {name} | {f.format(sa[k])} | {f.format(sg[k])} |")
    md.append(f"| Ledger tokens (usage_log.csv) | {led['baseline_A']['tokens']:,} | {led['eval_AGENT']['tokens']:,} |")
    md.append(f"\nPaired: both correct {len(both)}, fixed by agent {len(fixed)} {fixed}, regressed {len(regressed)} "
              f"{regressed}; exact sign test p = {p:.2g}\n")
    md.append("| slice | n | baseline A | agent |")
    md.append("|---|---|---|---|")
    for s in SLICES:
        b = by_slice[s]
        md.append(f"| {s} | {b['n']} | {b['A']} ({b['A'] / max(1, b['n']):.2f}) | {b['AGENT']} ({b['AGENT'] / max(1, b['n']):.2f}) |")
    md.append(f"\nFailure taxonomy (agent): {dict(buckets_g)}; detail: {comp['taxonomy_agent_detail']}")
    md.append(f"Failure taxonomy (baseline A, same rules): {dict(buckets_a)}")
    md.append(f"\nCritic ablation: model-only accuracy {mo_acc:.3f} vs final {sg['accuracy']:.3f}; cases with code corrections "
              f"{len(corr_cases)}; verdicts {dict(verdicts)}; cases revised {revised}")
    md.append(f"Tools used {dict(tools_used)}; tool failures {comp['tools']['failures']}; RCA/fix retrieval hit "
              f"(a same-defect incident note in search results) {comp['tools']['rca_fix_retrieval_hit']}")
    md.append(f"Severity anchoring (answer equals the reporter's severity / correct where reporter disagrees with policy): "
              f"A {comp_anch['A']}; agent {comp_anch['AGENT']}")
    (OUT / "tables.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
