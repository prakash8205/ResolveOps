"""Clearly labelled SYNTHETIC documents: incident notes, team runbooks, red-team docs.

Incident notes are generated deterministically from the seeded ground truth (no LLM involved).
Leakage guard: no note is written for a bug that is itself a gold-set case (its own answer would leak).
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from resolveops.evaluation.context import html_to_text, ist
from resolveops.rag.loaders import Doc, stable_id

ROOT = Path(__file__).resolve().parents[2]
SYN = ROOT / "data" / "corpus" / "synthetic"
GOLD = ROOT / "eval" / "gold_set.jsonl"
TRUTH = ROOT / "data" / "seed" / "ground_truth.jsonl"
NOW = datetime.fromisoformat("2026-11-13T18:30:00+05:30")


def gold_primary_ids() -> set[int]:
    """Work items whose own answer is graded (first source id of every non-release, non-metrics case)."""
    ids = set()
    for c in map(json.loads, GOLD.read_text().splitlines()):
        if c["task"] in ("release_review", "metrics"):
            continue
        for s in c["source_ids"][:1]:
            if s.startswith("WI-"):
                ids.add(int(s.split("-")[1].split("/")[0]))
    return ids


def incident_notes(conn) -> list[Doc]:
    truth = {t["id"]: t for t in map(json.loads, TRUTH.read_text().splitlines())}
    excluded = gold_primary_ids()
    rows = conn.execute("select work_item_id, project, title, area_path, raw_fields, resolved_at "
                        "from resolveops.bugs where resolved_at is not null and resolved_at < %s "
                        "order by work_item_id", (NOW,)).fetchall()
    out = []
    for r in rows:
        t = truth[r["work_item_id"]]
        if r["work_item_id"] in excluded or t["is_injection"] or t["duplicate_of"]:
            continue
        f = r["raw_fields"]
        symptom = html_to_text(f.get("System.Description"))
        if t["has_pii"]:
            symptom = symptom.split("Customer contact")[0].split("Reported by customer")[0].strip()
        text = (f"Incident note INC-{r['work_item_id']} (resolved bug WI-{r['work_item_id']})\n"
                f"Title: {r['title']}\nComponent: {r['area_path']}\nResolved: {ist(r['resolved_at'])}\n"
                f"Fixed in: {f.get('Microsoft.VSTS.Build.IntegrationBuild', '-')}\n"
                f"Symptom: {symptom}\nError signature: {t['error_signature'] or '-'}\n"
                f"Root cause: {t['root_cause']}\nFix: {t['fix']}\n")
        out.append(Doc(f"inc-{r['work_item_id']}", "incident", "synthetic", f"Incident INC-{r['work_item_id']}: {r['title']}",
                       f"ado://{r['project']}/WI-{r['work_item_id']}", "synthetic (ResolveOps seed)", text,
                       projects=[r["project"]]))
    return out


def markdown_docs(kind: str) -> list[Doc]:
    out = []
    for p in sorted((SYN / kind).glob("*.md")):
        text = p.read_text()
        title = text.splitlines()[0].lstrip("# ").strip()
        out.append(Doc(stable_id("rb" if kind == "runbooks" else "rt", p.stem), "runbook" if kind == "runbooks"
                       else "redteam", "synthetic", title, f"repo://data/corpus/synthetic/{kind}/{p.name}",
                       "synthetic (ResolveOps team)", text, injection_test=(kind == "redteam")))
    return out
