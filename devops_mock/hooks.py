"""Service-hook delivery (ADO 'Web Hooks' consumer). Payload shapes follow the real
workitem.created / workitem.updated events closely enough for ResolveOps' receiver.
"""
from __future__ import annotations

import time
import uuid

import httpx

from devops_mock import store
from devops_mock.db import get_pool
from devops_mock.settings import get_mock_settings


def build_payload(event_type: str, row: dict, delta: dict, who: store.Identity, base: str) -> dict:
    wid, rev = row["id"], row["rev"]
    project = row["project"]
    item_url = f"{base}/_apis/wit/workItems/{wid}"
    if event_type == "workitem.created":
        resource = {"id": wid, "rev": rev, "fields": row["fields"], "url": item_url}
    else:
        resource = {"id": rev, "workItemId": wid, "rev": rev, "revisedBy": who.ref(base),
                    "revisedDate": "9999-01-01T00:00:00Z", "fields": delta,
                    "revision": {"id": wid, "rev": rev, "fields": row["fields"], "url": f"{item_url}/revisions/{rev}"},
                    "url": f"{item_url}/updates/{rev}"}
    title = row["fields"].get("System.Title", "")
    return {
        "subscriptionId": None, "notificationId": 0, "id": str(uuid.uuid4()),
        "eventType": event_type, "publisherId": "tfs",
        "message": {"text": f"Bug #{wid} ({title}) {'created' if event_type.endswith('created') else 'updated'} "
                            f"by {who.display_name}"},
        "resource": resource, "resourceVersion": "1.0",
        "resourceContainers": {"project": {"id": project}},
        "createdDate": store.iso(store.now()),
    }


def deliver(event_type: str, row: dict, delta: dict, who: store.Identity, base: str,
            delays: tuple[float, ...] = (0.5, 1.0, 2.0)) -> None:
    """Called as a FastAPI background task (after the HTTP response has been sent)."""
    s = get_mock_settings()
    if not s.hooks_enabled:
        return
    pool = get_pool(s.database_url)
    with pool.connection() as conn:
        subs = store.list_subscriptions(conn, s.schema_name, event_type)
    for sub in subs:
        payload = build_payload(event_type, row, delta, who, base)
        payload["subscriptionId"] = str(sub["id"])
        auth = (sub["basic_user"], sub["basic_password"]) if sub["basic_user"] else None
        status, error, attempts = None, None, 0
        for delay in (0.0, *delays):
            if delay:
                time.sleep(delay)
            attempts += 1
            try:
                r = httpx.post(sub["url"], json=payload, auth=auth, timeout=5)
                status, error = r.status_code, None
                if r.status_code < 500:
                    break
            except httpx.HTTPError as e:              # receiver down -> ResolveOps polling fallback covers it
                status, error = None, type(e).__name__
        with pool.connection() as conn:
            store.record_delivery(conn, s.schema_name, str(sub["id"]), event_type, row["id"], row["rev"],
                                  status, error, attempts)
