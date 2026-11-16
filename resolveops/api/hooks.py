"""Receiver for Azure DevOps service hooks (workitem.created / workitem.updated).

ADO "Web Hooks" consumer -> POST /api/v1/hooks/ado with HTTP Basic auth (user/password configured on the
subscription). We record the delivery (idempotent on its id) and re-sync that one work item in the
background, so the hook only has to say *which* item changed; data is always re-read from the source.
"""
from __future__ import annotations

import secrets

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from resolveops.config import get_settings
from resolveops.db import get_pool
from resolveops.integrations.factory import work_items
from resolveops.integrations.sync import sync_item
from resolveops.observability.logging import get_logger, log_event

router = APIRouter(prefix="/api/v1/hooks", tags=["hooks"])
basic = HTTPBasic(auto_error=False)
log = get_logger(__name__)


def check_hook_auth(creds: HTTPBasicCredentials | None = Depends(basic)) -> None:
    cfg = get_settings().integrations
    expected = cfg.ado_webhook_password.get_secret_value()
    ok = bool(creds and expected) and secrets.compare_digest(creds.username, cfg.ado_webhook_user) \
        and secrets.compare_digest(creds.password, expected)
    if not ok:
        raise HTTPException(status_code=401, detail="invalid hook credentials",
                            headers={"WWW-Authenticate": "Basic"})


def _extract(payload: dict) -> tuple[str | None, int | None, int | None]:
    res = payload.get("resource") or {}
    fields = (res.get("revision") or {}).get("fields") or res.get("fields") or {}
    project = fields.get("System.TeamProject") if isinstance(fields.get("System.TeamProject"), str) else None
    wid = res.get("workItemId") or res.get("id")
    return project, wid, res.get("rev")


def process_delivery(delivery_id: str, project: str, wid: int) -> None:
    with get_pool().connection() as conn:
        try:
            sync_item(conn, work_items(), project, wid)
            conn.execute("update resolveops.webhook_inbox set processed_at=now() where delivery_id=%s",
                         (delivery_id,))
        except Exception as e:                       # polling fallback will pick it up later
            conn.rollback()
            conn.execute("update resolveops.webhook_inbox set error=%s where delivery_id=%s",
                         (f"{type(e).__name__}: {e}"[:500], delivery_id))
            log_event(log, "hook_processing_failed", level=40, delivery_id=delivery_id, error=type(e).__name__)
        conn.commit()


@router.post("/ado", status_code=202)
async def receive_ado_hook(request: Request, background: BackgroundTasks, _auth: None = Depends(check_hook_auth)):
    payload = await request.json()
    event_type = payload.get("eventType", "")
    if event_type not in ("workitem.created", "workitem.updated"):
        return {"status": "ignored", "eventType": event_type}
    project, wid, rev = _extract(payload)
    if not (project and wid) or project not in get_settings().integrations.projects:
        return {"status": "ignored", "reason": "unknown project or work item"}
    delivery_id = str(payload.get("id"))
    with get_pool().connection() as conn:
        cur = conn.execute("""insert into resolveops.webhook_inbox (delivery_id, event_type, project, work_item_id, rev)
                              values (%s,%s,%s,%s,%s) on conflict (delivery_id) do nothing""",
                           (delivery_id, event_type, project, wid, rev))
        conn.commit()
    if cur.rowcount == 0:
        return {"status": "duplicate", "delivery_id": delivery_id}
    background.add_task(process_delivery, delivery_id, project, int(wid))
    log_event(log, "hook_received", event_type=event_type, project=project, work_item_id=wid, rev=rev)
    return {"status": "accepted", "delivery_id": delivery_id}
