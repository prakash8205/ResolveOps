"""Sync work items from the WorkItemSource into resolveops.bugs (snapshot) + resolveops.bug_events (history).

Two triggers, one idempotent code path:
  * webhook  - ADO service hook (or the mock's) -> resolveops/api/hooks.py -> sync_item()
  * polling  - fallback when hooks are missed:   python -m resolveops.integrations.sync --poll 60
Idempotency: event_id = project:id:rev:field (primary key, ON CONFLICT DO NOTHING); the bug snapshot
is only overwritten by an equal or newer revision.
"""
from __future__ import annotations

import argparse
import time
from datetime import timedelta
from typing import Any

from psycopg.types.json import Jsonb

from resolveops.config import get_settings
from resolveops.db import apply_schema, get_pool
from resolveops.integrations.base import WorkItem, WorkItemSource
from resolveops.integrations.factory import work_items
from resolveops.integrations.state_mapping import canonical, is_reopen
from resolveops.observability.logging import configure_logging, get_logger, log_event

log = get_logger(__name__)
TRACKED_FIELDS = {"System.State", "System.AssignedTo", "Microsoft.VSTS.Common.Priority",
                  "Microsoft.VSTS.Common.Severity", "Custom.Blocked", "System.AreaPath"}
OVERLAP = timedelta(minutes=2)       # re-read a small window: clock skew / same-second changes


def _text(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, dict):
        return v.get("uniqueName") or v.get("displayName")
    return str(v)


def upsert_bug(conn, item: WorkItem) -> None:
    conn.execute("""
        insert into resolveops.bugs (project, work_item_id, rev, title, state, canonical_status, priority, severity,
            area_path, assigned_to, tags, blocked, created_at, changed_at, resolved_at, closed_at, raw_fields, synced_at)
        values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, now())
        on conflict (project, work_item_id) do update set
            rev=excluded.rev, title=excluded.title, state=excluded.state, canonical_status=excluded.canonical_status,
            priority=excluded.priority, severity=excluded.severity, area_path=excluded.area_path,
            assigned_to=excluded.assigned_to, tags=excluded.tags, blocked=excluded.blocked,
            created_at=excluded.created_at, changed_at=excluded.changed_at, resolved_at=excluded.resolved_at,
            closed_at=excluded.closed_at, raw_fields=excluded.raw_fields, synced_at=now()
        where resolveops.bugs.rev <= excluded.rev
    """, (item.project, item.id, item.rev, item.title, item.state, canonical(item.state), item.priority,
          item.severity, item.area_path, item.assigned_to, item.tags, item.blocked, item.created_at,
          item.changed_at, item.resolved_at, item.closed_at, Jsonb(item.raw_fields)))


def insert_events(conn, project: str, src: WorkItemSource, wid: int) -> int:
    added = 0
    for upd in src.get_updates(project, wid):
        for ch in upd.changes:
            if ch.field not in TRACKED_FIELDS:
                continue
            old, new = _text(ch.old), _text(ch.new)
            is_state = ch.field == "System.State"
            cur = conn.execute("""
                insert into resolveops.bug_events (event_id, project, work_item_id, rev, field, old_value, new_value,
                    old_status, new_status, is_reopen, actor, occurred_at)
                values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict (event_id) do nothing
            """, (f"{project}:{wid}:{upd.rev}:{ch.field}", project, wid, upd.rev, ch.field, old, new,
                  canonical(old) if is_state else None, canonical(new) if is_state else None,
                  is_state and is_reopen(old, new), upd.actor, upd.changed_at))
            added += cur.rowcount
    return added


def sync_item(conn, src: WorkItemSource, project: str, wid: int) -> int:
    item = src.get_work_item(project, wid)
    upsert_bug(conn, item)
    return insert_events(conn, project, src, wid)


def sync_project(conn, src: WorkItemSource, project: str, *, full: bool = False) -> dict:
    row = conn.execute("select cursor from resolveops.sync_state where project=%s", (project,)).fetchone()
    since = None if full or not row or not row["cursor"] else row["cursor"] - OVERLAP
    ids = src.query_ids(project, changed_since=since)
    items = src.get_work_items(project, ids)
    events = 0
    newest = row["cursor"] if row and row["cursor"] and not full else None
    for item in items:
        upsert_bug(conn, item)
        events += insert_events(conn, project, src, item.id)
        if item.changed_at and (newest is None or item.changed_at > newest):
            newest = item.changed_at
    conn.execute("""
        insert into resolveops.sync_state (project, cursor, last_run_at, last_mode, items_synced)
        values (%s,%s,now(),%s,%s)
        on conflict (project) do update set cursor=excluded.cursor, last_run_at=now(),
            last_mode=excluded.last_mode, items_synced=excluded.items_synced
    """, (project, newest, "full" if full else "incremental", len(items)))
    conn.commit()
    result = {"project": project, "items": len(items), "new_events": events,
              "cursor": newest.isoformat() if newest else None, "mode": "full" if full else "incremental"}
    log_event(log, "sync_project", **result)
    return result


def sync_all(full: bool = False, projects: list[str] | None = None) -> list[dict]:
    s = get_settings()
    apply_schema()
    src = work_items(s)
    with get_pool().connection() as conn:
        return [sync_project(conn, src, p, full=full) for p in (projects or s.integrations.projects)]


def main() -> None:
    ap = argparse.ArgumentParser(description="Sync work items from ADO (mock or real) into ResolveOps")
    ap.add_argument("--full", action="store_true", help="ignore cursor and re-read everything")
    ap.add_argument("--project", action="append", help="limit to project(s)")
    ap.add_argument("--poll", type=int, default=0, help="poll every N seconds (fallback for missed hooks)")
    a = ap.parse_args()
    configure_logging(get_settings().obs.log_level)
    while True:
        for r in sync_all(full=a.full, projects=a.project):
            print(r)
        if not a.poll:
            break
        a.full = False
        time.sleep(a.poll)


if __name__ == "__main__":
    main()


