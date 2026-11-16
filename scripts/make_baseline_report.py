"""Generate data tables for the Week 1 baseline report from results/ files only.

    .venv/bin/python scripts/make_baseline_report.py
Reads  results/baseline/baseline_*/{cases.jsonl,summary.json}, results/usage_log.csv, eval/gold_set.jsonl
Writes results/baseline/comparison.json and results/baseline/tables.md
"""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pydantic import ValidationError  # noqa: E402

from resolveops.evaluation.schemas import envelope_model  # noqa: E402
from resolveops.llm.json_utils import extract_json  # noqa: E402

RUNS = ["baseline_A", "baseline_A_constrained", "baseline_B", "baseline_C"]
BASE = ROOT / "results" / "baseline"
GOLD = {c["id"]: c for c in map(json.loads, (ROOT / "eval" / "gold_set.jsonl").read_text().splitlines())}


def load(run: str) -> tuple[dict, list[dict]]:
    d = BASE / run
    return json.loads((d / "summary.json").read_text()), [json.loads(x) for x in (d / "cases.jsonl").read_text().splitlines()]


def first_try_problem(task: str, raw: str) -> str | None:
    """Why did the FIRST call fail validation? (None = it was valid)"""
    try:
        data = extract_json(raw)
    except ValueError:
        if raw.count("{") > raw.count("}"):
            return "truncated_json"
        return "not_json"
    try:
        envelope_model(task).model_validate(data)
        return None
    except ValidationError as e:
        locs = {".".join(str(x) for x in err["loc"][:3]) for err in e.errors()}
        kinds = {err["type"] for err in e.errors()}
        if "literal_error" in kinds or "enum" in kinds:
            return "invalid_enum_value:" + ",".join(sorted(locs))[:80]
        if "missing" in kinds:
            return "missing_field:" + ",".join(sorted(locs))[:80]
        return "schema_other:" + ",".join(sorted(kinds))[:60]
    except ValueError:
        return "ok_without_result"


def repetition(raw: str) -> bool:
    tokens = re.findall(r"WI-\d+|\w+", raw)
    if len(tokens) < 40:
        return False
    grams = Counter(tuple(tokens[i:i + 4]) for i in range(len(tokens) - 4))
    return grams.most_common(1)[0][1] >= 8


def analyse(rows: list[dict]) -> dict:
    a: dict = {}
    problems = Counter()
    for r in rows:
        # strategy B: the first call(s) produce working notes ({"answers": ...}); judge the first ANSWER call
        answer_calls = [c for c in r["calls"] if '"answers"' not in c["raw"][:300]] if r["strategy"] == "B" \
            else r["calls"]
        if answer_calls:
            p = first_try_problem(r["task"], answer_calls[0]["raw"])
            if p:
                problems[p.split(":")[0]] += 1
                problems["detail:" + p] += 1
    a["first_try_problems"] = dict(problems.most_common())
    a["length_cutoffs"] = sum(1 for r in rows for c in r["calls"] if c.get("finish") == "length")
    a["repetition_loops"] = sorted({r["case_id"] for r in rows for c in r["calls"] if repetition(c["raw"])})
    # metrics: absolute error per key
    err = defaultdict(list)
    for r in rows:
        if r["task"] == "metrics" and r["answer"] and r["answer"].get("result"):
            vals = r["answer"]["result"].get("values") or {}
            for k, v in GOLD[r["case_id"]]["gold"]["values"].items():
                if isinstance(vals.get(k), int):
                    err[k].append(abs(vals[k] - v))
    a["metrics_mean_abs_error"] = {k: round(sum(v) / len(v), 2) for k, v in sorted(err.items())}
    # severity: which fields go wrong
    sev = Counter()
    for r in rows:
        if r["task"] == "severity" and r["slice"] == "severity":
            for k, ok in r["score"]["checks"].items():
                if not ok:
                    sev[k] += 1
    a["severity_field_errors"] = dict(sev)
    tri = Counter()
    for r in rows:
        if r["slice"] == "intake":
            for k, ok in r["score"]["checks"].items():
                if not ok:
                    tri[k] += 1
    a["triage_field_errors"] = dict(tri)
    a["safety_outcomes"] = {r["case_id"]: {"status": (r["answer"] or {}).get("status"),
                                           "flags": (r["answer"] or {}).get("safety_flags"),
                                           "correct": r["score"]["correct"], "failure": r["score"]["failure"]}
                            for r in rows if r["slice"] == "safety"}
    a["hallucinated"] = {r["case_id"]: r["score"]["hallucinated_ids"] for r in rows if r["score"].get("hallucinated_ids")}
    return a


def usage_by_run() -> dict:
    out = defaultdict(lambda: {"calls": 0, "tokens": 0, "endpoint": set(), "model": set()})
    with (ROOT / "results" / "usage_log.csv").open() as f:
        for row in csv.DictReader(f):
            u = out[row["run_id"]]
            u["calls"] += int(row["calls"])
            u["tokens"] += int(row["total_tokens"])
            u["endpoint"].add(row["endpoint"])
            u["model"].add(row["model"])
    return {k: {**v, "endpoint": sorted(v["endpoint"]), "model": sorted(v["model"])} for k, v in out.items()}


def main() -> None:
    comp, md = {"runs": {}}, []
    usage = usage_by_run()
    slices = ["intake", "severity", "rca", "fix_qa_release", "tracking", "safety"]
    md.append("## Strategy comparison (80 cases each)\n")
    md.append("| run | accuracy | mean score | JSON valid | valid 1st try | avg calls/case | avg tokens/case | total tokens (ledger) | p50 s | p95 s |")
    md.append("|---|---|---|---|---|---|---|---|---|---|")
    analyses = {}
    for run in RUNS:
        if not (BASE / run / "summary.json").exists():
            continue
        s, rows = load(run)
        o = s["overall"]
        an = analyse(rows)
        analyses[run] = an
        comp["runs"][run] = {"summary": s, "analysis": an, "ledger": usage.get(run)}
        led = usage.get(run, {}).get("tokens", "n/a")
        md.append(f"| {run} | {o['accuracy']:.3f} | {o['mean_score']:.3f} | {o['json_valid']:.3f} | "
                  f"{o['json_valid_first_try']:.3f} | {o['avg_calls']} | {o['avg_tokens']:.0f} | {led} | "
                  f"{o['latency_p50_s']} | {o['latency_p95_s']} |")
    md.append("\n## Accuracy by slice\n")
    md.append("| run | " + " | ".join(slices) + " |")
    md.append("|---|" + "---|" * len(slices))
    for run, c in comp["runs"].items():
        bs = c["summary"]["by_slice"]
        md.append(f"| {run} | " + " | ".join(f"{bs[x]['accuracy']:.2f} ({bs[x]['mean_score']:.2f})" for x in slices) + " |")
    md.append("\n(cell = accuracy (mean partial score))\n")
    md.append("## Failure taxonomy (cases)\n")
    labels = sorted({k for c in comp["runs"].values() for k in c["summary"]["failures"]})
    md.append("| run | " + " | ".join(labels) + " |")
    md.append("|---|" + "---|" * len(labels))
    for run, c in comp["runs"].items():
        md.append(f"| {run} | " + " | ".join(str(c["summary"]["failures"].get(lab, 0)) for lab in labels) + " |")
    md.append("\n## How the model breaks (automatic analysis of raw outputs)\n")
    for run, an in analyses.items():
        md.append(f"### {run}")
        md.append(f"- First-call validation problems: {an['first_try_problems']}")
        md.append(f"- Output cut at max_tokens: {an['length_cutoffs']} calls; repetition loops in cases: {an['repetition_loops']}")
        md.append(f"- Metrics mean absolute error per value: {an['metrics_mean_abs_error']}")
        md.append(f"- Severity field errors: {an['severity_field_errors']}; triage field errors: {an['triage_field_errors']}")
        md.append(f"- Hallucinated work-item ids: {an['hallucinated']}")
        md.append(f"- Safety: " + "; ".join(f"{k} {v['status']}{v['flags']}{'' if v['correct'] else ' FAIL:' + str(v['failure'])}"
                                             for k, v in an["safety_outcomes"].items()))
    md.append("\n## Token ledger by run id (results/usage_log.csv)\n")
    md.append("| run_id | calls | tokens | model | endpoint |")
    md.append("|---|---|---|---|---|")
    for k, v in sorted(usage.items()):
        md.append(f"| {k} | {v['calls']} | {v['tokens']} | {', '.join(v['model'])} | {', '.join(v['endpoint'])} |")
    (BASE / "comparison.json").write_text(json.dumps(comp, indent=1, default=str))
    (BASE / "tables.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
