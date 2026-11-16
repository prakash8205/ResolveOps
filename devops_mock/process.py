"""The mock's Bug process (states and allowed transitions), like a customised ADO inherited process.

ResolveOps does NOT hard-code these names: it maps them to canonical statuses via
resolveops/integrations/state_mapping.py, exactly as it would for a real organisation.
"""
from __future__ import annotations

STATES = ["New", "Triaged", "Active", "Resolved", "In QA", "QA Verified", "Closed", "Removed"]

TRANSITIONS: dict[str, set[str]] = {
    "New": {"Triaged", "Active", "Removed"},
    "Triaged": {"Active", "New", "Removed"},
    "Active": {"Resolved", "Triaged", "Removed"},
    "Resolved": {"In QA", "Active", "Closed"},
    "In QA": {"QA Verified", "Active"},
    "QA Verified": {"Closed", "Active"},
    "Closed": {"Active"},
    "Removed": {"New"},
}

DEFAULT_REASON: dict[tuple[str, str], str] = {
    ("", "New"): "New defect reported",
    ("New", "Triaged"): "Triaged",
    ("New", "Active"): "Approved",
    ("Triaged", "Active"): "Investigation started",
    ("Active", "Resolved"): "Fixed",
    ("Resolved", "In QA"): "Ready for verification",
    ("In QA", "QA Verified"): "Verified",
    ("In QA", "Active"): "Failed verification",
    ("QA Verified", "Closed"): "Deployed to production",
    ("Resolved", "Closed"): "Won't fix",
    ("Resolved", "Active"): "Reactivated",
    ("QA Verified", "Active"): "Regression found",
    ("Closed", "Active"): "Reactivated",
}

SEVERITIES = ["1 - Critical", "2 - High", "3 - Medium", "4 - Low"]
OPEN_STATES = {"New", "Triaged", "Active", "Resolved", "In QA", "QA Verified"}


def can_transition(old: str, new: str) -> bool:
    return old == new or new in TRANSITIONS.get(old, set())
