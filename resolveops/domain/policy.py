"""Deterministic business policy: routing, SLA clock, escalation (docs/SPEC.md section 4).

Used by the gold-set builder now and by agent tools later, so "the rules" exist in exactly one place.
"""
from __future__ import annotations

import json
from datetime import datetime
from functools import lru_cache
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[2] / "config"


@lru_cache(maxsize=1)
def routing() -> dict[str, str]:
    return json.loads((CONFIG / "routing.json").read_text())["areas"]


@lru_cache(maxsize=1)
def sla_policy() -> dict:
    return json.loads((CONFIG / "sla_policy.json").read_text())


def owner_team(area_path: str) -> str | None:
    return routing().get(area_path)


def sla_target_hours(priority: int | None) -> float | None:
    if priority is None:
        return None
    return float(sla_policy()["resolution_hours"][str(int(priority))])


def sla_status(created_at: datetime, priority: int | None, as_of: datetime,
               resolved_at: datetime | None = None) -> tuple[str, float, float | None]:
    """Return (status, elapsed_hours, target_hours). status: ok | at_risk | breached | met | missed.

    Clock: created -> first resolution (if resolved before as_of) else created -> as_of. No pauses (v1).
    """
    target = sla_target_hours(priority)
    end = resolved_at if resolved_at and resolved_at <= as_of else as_of
    elapsed = (end - created_at).total_seconds() / 3600
    if target is None:
        return "ok", elapsed, None
    if resolved_at and resolved_at <= as_of:
        return ("met" if elapsed <= target else "missed"), elapsed, target
    if elapsed > target:
        return "breached", elapsed, target
    if elapsed >= target * sla_policy()["at_risk_fraction"]:
        return "at_risk", elapsed, target
    return "ok", elapsed, target


def should_escalate(severity: int, status: str) -> bool:
    """Escalate to the Delivery Manager when severity is 1 or the SLA is breached."""
    return severity == 1 or status == "breached"
