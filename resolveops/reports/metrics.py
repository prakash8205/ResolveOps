"""Deterministic tracking metrics from the immutable event history (PRD sections 3.3 and 8).

Nothing here uses a language model. Definitions (also in docs/SPEC.md section 5):
  window       project-local day [00:00, cutoff) in Asia/Kolkata, cutoff 18:30 by default
  raised       distinct items whose System.CreatedDate is in the window
  fixed        distinct items with a State transition INTO a fixed state (config fixed_states) in the window
  qa_verified  distinct items with a State transition into a QA-verified state in the window
  closed       distinct items with a State transition into a closed state in the window
  reopened     distinct items with a reopen transition (resolved/closed category -> open category) in the window
  backlog      items created before window end whose state at window end is not closed/removed
  p1_open / p2_open / blocked   backlog items with Priority 1 / 2 / Blocked=Yes at window end
State "as of T" is rebuilt from the last event per field with occurred_at < T.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from resolveops.domain.policy import sla_policy, sla_status
from resolveops.integrations.state_mapping import category, load_mapping

IST = ZoneInfo("Asia/Kolkata")


def window(day: date, cutoff: str | None = None, tz: ZoneInfo = IST) -> tuple[datetime, datetime]:
    hh, mm = map(int, (cutoff or sla_policy()["report_cutoff_local"]).split(":"))
    return datetime.combine(day, time(0, 0), tz), datetime.combine(day, time(hh, mm), tz)


@dataclass
class ItemState:
    work_item_id: int
    state: str | None = None
    priority: int | None = None
    blocked: bool = False
    area_path: str | None = None
    assigned_to: str | None = None
    created_at: datetime | None = None
    resolved_at: datetime | None = None        # first transition into a fixed state before T


def states_as_of(conn, project: str, t: datetime) -> dict[int, ItemState]:
    rows = conn.execute("""
        select distinct on (work_item_id, field) work_item_id, field, new_value
        from resolveops.bug_events where project=%s and occurred_at < %s
        order by work_item_id, field, occurred_at desc, rev desc
    """, (project, t)).fetchall()
    created = {r["work_item_id"]: r["created_at"] for r in conn.execute(
        "select work_item_id, created_at from resolveops.bugs where project=%s and created_at < %s", (project, t))}
    fixed_states = load_mapping()["fixed_states"]
    first_fix = {r["work_item_id"]: r["t"] for r in conn.execute("""
        select work_item_id, min(occurred_at) as t from resolveops.bug_events
        where project=%s and field='System.State' and new_value = any(%s) and occurred_at < %s
        group by work_item_id""", (project, fixed_states, t))}
    out: dict[int, ItemState] = {}
    for r in rows:
        wid = r["work_item_id"]
        if wid not in created:
            continue
        s = out.setdefault(wid, ItemState(wid, created_at=created[wid], resolved_at=first_fix.get(wid)))
        v = r["new_value"]
        if r["field"] == "System.State":
            s.state = v
        elif r["field"] == "Microsoft.VSTS.Common.Priority":
            s.priority = int(v) if v is not None else None
        elif r["field"] == "Custom.Blocked":
            s.blocked = v == "Yes"
        elif r["field"] == "System.AreaPath":
            s.area_path = v
        elif r["field"] == "System.AssignedTo":
            s.assigned_to = v
    return out


def is_backlog(state: str | None) -> bool:
    return state is not None and category(state) not in ("closed", "removed")


@dataclass
class WindowMetrics:
    project: str
    start: datetime
    end: datetime
    raised: list[int] = field(default_factory=list)
    fixed: list[int] = field(default_factory=list)
    qa_verified: list[int] = field(default_factory=list)
    closed: list[int] = field(default_factory=list)
    reopened: list[int] = field(default_factory=list)
    backlog: list[int] = field(default_factory=list)
    p1_open: list[int] = field(default_factory=list)
    p2_open: list[int] = field(default_factory=list)
    blocked: list[int] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        return {k: len(getattr(self, k)) for k in
                ("raised", "fixed", "qa_verified", "closed", "reopened", "backlog", "p1_open", "p2_open", "blocked")}


def _transition_ids(conn, project: str, start: datetime, end: datetime, states: list[str]) -> list[int]:
    return sorted(r["work_item_id"] for r in conn.execute("""
        select distinct work_item_id from resolveops.bug_events
        where project=%s and field='System.State' and new_value = any(%s)
          and occurred_at >= %s and occurred_at < %s""", (project, states, start, end)))


def window_metrics(conn, project: str, start: datetime, end: datetime) -> WindowMetrics:
    m = load_mapping()
    wm = WindowMetrics(project, start, end)
    wm.raised = sorted(r["work_item_id"] for r in conn.execute(
        "select work_item_id from resolveops.bugs where project=%s and created_at >= %s and created_at < %s",
        (project, start, end)))
    wm.fixed = _transition_ids(conn, project, start, end, m["fixed_states"])
    wm.qa_verified = _transition_ids(conn, project, start, end, m["qa_verified_states"])
    wm.closed = _transition_ids(conn, project, start, end, m["closed_states"])
    wm.reopened = sorted(r["work_item_id"] for r in conn.execute("""
        select distinct work_item_id from resolveops.bug_events
        where project=%s and is_reopen and occurred_at >= %s and occurred_at < %s""", (project, start, end)))
    snap = states_as_of(conn, project, end)
    open_items = [s for s in snap.values() if is_backlog(s.state)]
    wm.backlog = sorted(s.work_item_id for s in open_items)
    wm.p1_open = sorted(s.work_item_id for s in open_items if s.priority == 1)
    wm.p2_open = sorted(s.work_item_id for s in open_items if s.priority == 2)
    wm.blocked = sorted(s.work_item_id for s in open_items if s.blocked)
    return wm


def daily_metrics(conn, project: str, day: date, cutoff: str | None = None) -> WindowMetrics:
    return window_metrics(conn, project, *window(day, cutoff))


def ageing(conn, project: str, as_of: datetime, older_than_days: int | None = None) -> list[tuple[int, float]]:
    """Open (backlog) items older than N days at as_of -> [(id, age_days)] sorted by age desc."""
    days = older_than_days if older_than_days is not None else sla_policy()["ageing_threshold_days"]
    out = []
    for s in states_as_of(conn, project, as_of).values():
        if is_backlog(s.state) and s.created_at:
            age = (as_of - s.created_at).total_seconds() / 86400
            if age > days:
                out.append((s.work_item_id, round(age, 1)))
    return sorted(out, key=lambda x: (-x[1], x[0]))


def sla_report(conn, project: str, as_of: datetime) -> dict[str, list[int]]:
    """SLA status of items whose clock is still running (open category) at as_of."""
    res: dict[str, list[int]] = {"breached": [], "at_risk": [], "ok": []}
    for s in states_as_of(conn, project, as_of).values():
        if category(s.state) != "open":
            continue
        status, _e, _t = sla_status(s.created_at, s.priority, as_of, None)
        res.setdefault(status, []).append(s.work_item_id)
    return {k: sorted(v) for k, v in res.items()}


def days_back(day: date, n: int) -> list[date]:
    return [day - timedelta(days=i) for i in range(n)]
