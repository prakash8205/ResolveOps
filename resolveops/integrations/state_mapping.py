"""Map organisation-specific ADO states to ResolveOps canonical statuses (PRD section 3.3).

The mapping lives in config/state_mapping.json so a real organisation's process can be plugged in
without code changes. 'Reopened' is not a state: it is a TRANSITION from a done-category state back
to an active-category state, detected from history.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[2] / "config" / "state_mapping.json"

CANONICAL = ["New", "Triaged", "In Progress", "Fix Proposed", "Fixed", "QA Pending", "QA Verified",
             "Release Ready", "Deployed", "Closed", "Reopened", "Removed"]


@lru_cache(maxsize=4)
def load_mapping(path: str | None = None) -> dict:
    return json.loads(Path(path or CONFIG).read_text())


def canonical(state: str | None, mapping: dict | None = None) -> str | None:
    if state is None:
        return None
    m = mapping or load_mapping()
    return m["states"].get(state, state)


def category(state: str | None, mapping: dict | None = None) -> str | None:
    """open | resolved | closed | removed (used for 'fixed today', 'reopened', backlog)."""
    if state is None:
        return None
    m = mapping or load_mapping()
    for cat, states in m["categories"].items():
        if state in states:
            return cat
    return "open"


def is_reopen(old_state: str | None, new_state: str | None, mapping: dict | None = None) -> bool:
    return category(old_state, mapping) in ("resolved", "closed") and category(new_state, mapping) == "open"
