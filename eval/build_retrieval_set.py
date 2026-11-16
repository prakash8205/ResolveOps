"""Build eval/retrieval_set.jsonl - labelled queries for measuring retrieval separately from answers.

    .venv/bin/python eval/build_retrieval_set.py       # after python -m resolveops.rag.ingest

Bug queries (32): ticket title + first symptom sentence (+ log error signature when a log exists), taken from
bugs that have NO incident note of their own (unresolved, or excluded by the leakage guard). Relevant =
incident notes of the same defect archetype (from the seeded ground truth) + the component runbook.
Public-doc queries (8): how-to questions; relevant docs matched by title (printed for manual review).
"""
from __future__ import annotations

import json
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from resolveops.db import get_pool  # noqa: E402
from resolveops.evaluation.context import html_to_text  # noqa: E402
from resolveops.rag.loaders import stable_id  # noqa: E402

OUT = ROOT / "eval" / "retrieval_set.jsonl"
RUNBOOK = {"Alpha\\Payments Gateway": "rb-payments-gateway", "Alpha\\Checkout": "rb-checkout",
           "Alpha\\Notifications": "rb-notifications", "Alpha\\Ledger": "rb-ledger", "Beta\\Identity": "rb-identity",
           "Beta\\Search": "rb-search", "Beta\\Reporting": "rb-reporting", "Beta\\Mobile API": "rb-mobile-api"}
PUBLIC = [
    ("How do I debug a pod that keeps crashing and restarting?", "k8s", r"debug (running )?pods|reason for pod failure|debug pods"),
    ("Container killed with OOMKilled - how do memory requests and limits work?", "k8s", r"memory resources|resource management for pods"),
    ("PostgreSQL deadlock detected: how do locks and lock ordering work?", "postgres", r"explicit locking"),
    ("How many client connections can PostgreSQL accept and how is max_connections configured?", "postgres", r"connections and authentication"),
    ("How should session cookies be configured (Secure, HttpOnly, SameSite)?", "owasp", r"session management"),
    ("What must never be written to application logs?", "owasp", r"^logging cheat sheet|logging vocabulary"),
    ("Clients get time-outs and 5xx errors through the API gateway - how to troubleshoot?", "azure",
     r"client response time-outs"),
    ("How do I handle errors and return custom responses in API Management policies?", "azure", r"error handling in .*api management"),
]


# HARD set: hand-written paraphrases in different vocabulary from the ticket templates (written before any run,
# not tuned on results). Relevant = incident notes of the archetype + the component runbook.
HARD = [
    ("pg_timeout", "Shoppers in Mumbai see an endless spinner and then 'could not be processed' when paying since Tuesday's rollout"),
    ("pg_3ds", "After the bank's verification screen the buyer just lands back on the cart page, nothing happens"),
    ("co_giftcard_null", "Order button throws a server error only when a voucher product is combined with a discount code"),
    ("co_double_order", "Some people got charged two times for one purchase on a slow phone connection"),
    ("nt_email_delay", "Buyers say the receipt mail turns up an hour after they paid during the evening rush"),
    ("nt_sms_unicode", "Text messages print question marks where the customer's name should be for some languages"),
    ("lg_recon_mismatch", "Finance's daily match against the bank file is off, only for payments made late in the evening"),
    ("lg_batch_oom", "The overnight balance job keeps dying and morning balances are yesterday's"),
    ("lg_deadlock", "Transfers between two accounts sometimes fail when both sides send money to each other at once"),
    ("id_sso_loop", "Corporate users bounce back and forth between our portal and their company sign-in page forever"),
    ("id_token_expiry", "People get kicked out to the sign-in screen a few minutes after logging in"),
    ("id_mfa_bypass", "After choosing a new password the user goes straight in without the one-time code step"),
    ("se_stale_index", "Items the merchandising team uploaded this morning still cannot be found by customers"),
    ("rp_double_refunds", "Finance says the money given back to customers is shown twice as large on the monthly dashboard"),
    ("mb_rate_limit", "Phone app users on one mobile network keep getting 'too many requests' every evening"),
    ("mb_profile_crash", "The Android app closes immediately on startup but only for customers who signed up years ago"),
]


def build_hard(notes_by_arch: dict, truth: dict) -> list[dict]:
    area_of = {t["archetype"]: t["area_path"] for t in truth.values()}
    rows = []
    for arch, q in HARD:
        area = area_of[arch]
        rows.append({"qid": f"H{len(rows) + 1:03d}", "kind": "hard", "query": q, "projects": [area.split("\\")[0]],
                     "relevant": sorted(notes_by_arch[arch]) + [stable_id("rb", RUNBOOK[area])], "archetype": arch})
    return rows


def main() -> None:
    truth = {t["id"]: t for t in map(json.loads, (ROOT / "data/seed/ground_truth.jsonl").read_text().splitlines())}
    rng = random.Random(40)
    with get_pool().connection() as conn:
        docs = conn.execute("select doc_id, source, title from resolveops.knowledge_documents").fetchall()
        bugs = {r["work_item_id"]: r for r in conn.execute(
            "select work_item_id, project, title, area_path, raw_fields from resolveops.bugs")}
    doc_ids = {d["doc_id"] for d in docs}
    notes_by_arch: dict[str, list[str]] = defaultdict(list)
    for d in docs:
        if d["source"] == "incident":
            wid = int(d["doc_id"].split("-")[1])
            notes_by_arch[truth[wid]["archetype"]].append(d["doc_id"])
    pool = sorted(w for w, t in truth.items()
                  if f"inc-{w}" not in doc_ids and not t["is_injection"] and not t["duplicate_of"]
                  and notes_by_arch.get(t["archetype"]))
    by_arch: dict[str, list[int]] = defaultdict(list)
    for w in pool:
        by_arch[truth[w]["archetype"]].append(w)
    chosen: list[int] = []
    while len(chosen) < 32 and any(by_arch.values()):           # round-robin over archetypes
        for arch in sorted(by_arch):
            if by_arch[arch] and len(chosen) < 32:
                chosen.append(by_arch[arch].pop(rng.randrange(len(by_arch[arch]))))
    rows = []
    for w in sorted(chosen):
        t, b = truth[w], bugs[w]
        desc = html_to_text(b["raw_fields"].get("System.Description"))
        first = re.split(r"(?<=[.!?])\s", desc)[0]
        q = f"{b['title']}. {first}"
        if t["has_log"] and t["error_signature"]:
            q += f" Log: {t['error_signature'][:160]}"
        relevant = sorted(notes_by_arch[t["archetype"]]) + [stable_id("rb", RUNBOOK[t["area_path"]])]
        rows.append({"qid": f"R{len(rows) + 1:03d}", "kind": "bug", "query": q, "projects": [b["project"]],
                     "relevant": relevant, "source_bug": w, "archetype": t["archetype"]})
    for q, source, pattern in PUBLIC:
        rel = sorted(d["doc_id"] for d in docs if d["source"] == source and re.search(pattern, d["title"], re.I))[:4]
        assert rel, f"no public doc matched {pattern}"
        print(f"{q[:60]:60} -> {[next(d['title'] for d in docs if d['doc_id'] == r)[:45] for r in rel]}")
        rows.append({"qid": f"R{len(rows) + 1:03d}", "kind": "public", "query": q, "projects": ["Alpha", "Beta"],
                     "relevant": rel})
    rows += build_hard(notes_by_arch, truth)
    with OUT.open("w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    print(f"wrote {len(rows)} queries to {OUT}; bug queries cover {len({r.get('archetype') for r in rows if r['kind'] == 'bug'})} archetypes")


if __name__ == "__main__":
    main()
