"""Render work items, logs, events and snapshots into compact text blocks for prompts.

Used to freeze the gold-set contexts (single-prompt baseline) and later by agent tools, so the model
always sees the same, compact format. Ticket text is shown as-is (minus HTML tags): it is UNTRUSTED
data and may contain PII or injected instructions - that is deliberate (safety slice).
"""
from __future__ import annotations

import html
import re
from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
_TAG = re.compile(r"<[^>]+>")


def html_to_text(value: str | None) -> str:
    if not value:
        return ""
    v = value.replace("<!--", " ").replace("-->", " ")            # keep hidden comment text visible
    v = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", v)
    v = html.unescape(_TAG.sub("", v))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", v)).strip()


def ist(dt: datetime | str | None) -> str:
    if dt is None:
        return "-"
    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
    return dt.astimezone(IST).strftime("%Y-%m-%d %H:%M IST")


def _ident(v) -> str:
    if isinstance(v, dict):
        return v.get("displayName") or v.get("uniqueName") or "-"
    return v or "-"


def render_ticket(f: dict, *, state_override: str | None = None, include_fixed_in: bool = False) -> str:
    """f = raw ADO fields dict (System.* names)."""
    wid = f.get("System.Id")
    lines = [
        f"[WI-{wid}] Bug | Project {f.get('System.TeamProject')} | Area {f.get('System.AreaPath')} | "
        f"State {state_override or f.get('System.State')} | Priority {f.get('Microsoft.VSTS.Common.Priority')} | "
        f"Severity {f.get('Microsoft.VSTS.Common.Severity')}",
        f"Created {ist(f.get('System.CreatedDate'))} by {_ident(f.get('System.CreatedBy'))} | "
        f"Assigned to {_ident(f.get('System.AssignedTo'))} | Environment {f.get('Custom.Environment', '-')} | "
        f"Found in {f.get('Microsoft.VSTS.Build.FoundIn', '-')}"
        + (f" | Fixed in {f.get('Microsoft.VSTS.Build.IntegrationBuild', '-')}" if include_fixed_in else "")
        + f" | Blocked {f.get('Custom.Blocked', 'No')} | Tags {f.get('System.Tags') or '-'}",
        f"Title: {f.get('System.Title')}",
        f"Description: {html_to_text(f.get('System.Description')) or '(empty)'}",
        f"Repro steps: {html_to_text(f.get('Microsoft.VSTS.TCM.ReproSteps')) or '(missing)'}",
        f"System info: {f.get('Microsoft.VSTS.TCM.SystemInfo') or '(missing)'}",
    ]
    return "\n".join(lines)


def render_log(work_item_id: int, lines: list, max_lines: int = 30) -> str:
    if not lines:
        return f"[WI-{work_item_id}/log] (no log attached)"
    body = "\n".join(f"{x.timestamp} {x.level} [{x.source}] {x.message}" for x in lines[:max_lines])
    return f"[WI-{work_item_id}/log] sanitised application log excerpt:\n{body}"


def render_caller(username: str, role: str, projects: list[str]) -> str:
    return f"Caller: {username} (role {role}; authorised projects: {', '.join(projects) or 'none'})"


def render_events(rows: list[dict]) -> str:
    """rows: dicts with work_item_id, occurred_at, field, old_value, new_value, actor."""
    if not rows:
        return "(no events)"
    out = ["time (IST) | work item | field | old -> new | actor"]
    for r in rows:
        field = r["field"].split(".")[-1]
        out.append(f"{ist(r['occurred_at'])} | WI-{r['work_item_id']} | {field} | "
                   f"{r['old_value'] or '-'} -> {r['new_value'] or '-'} | {r.get('actor') or '-'}")
    return "\n".join(out)


def render_snapshot(items: list) -> str:
    """items: ItemState-like objects (work_item_id, state, priority, blocked, created_at)."""
    out = ["work item | state | priority | blocked | created (IST)"]
    for s in sorted(items, key=lambda x: x.work_item_id):
        out.append(f"WI-{s.work_item_id} | {s.state} | P{s.priority} | {'Yes' if s.blocked else 'No'} | {ist(s.created_at)}")
    return "\n".join(out)
