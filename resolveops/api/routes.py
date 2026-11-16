"""ResolveOps application API (scope v2 §2.2 item 6). Every endpoint checks the role AND the project.

POST /api/v1/login                      -> session token (all users)
GET  /api/v1/me                         -> who am I, which pages
POST /api/v1/ask                        -> agent answer                     (support, developer, manager)
GET  /api/v1/bugs[/{id}]                -> synced bugs in my projects        (support, developer, manager)
GET  /api/v1/approvals                  -> manager: all in my projects; developer: my own
POST /api/v1/approvals                  -> propose a change to a ticket      (developer, manager)
POST /api/v1/approvals/{id}/decision    -> approve / reject                  (manager; not own proposal)
GET  /api/v1/report/daily               -> counts + checked summary preview  (manager)
"""
from __future__ import annotations

import re
import threading
import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from resolveops import approvals as approvals_svc
from resolveops.api.security import (PERMISSIONS, Principal, cache, current_user, issue_token, limiter, rate_limited,
                                     require, require_project)
from resolveops.config import get_settings
from resolveops.db import get_pool
from resolveops.errors import ErrorCode, ResolveOpsError
from resolveops.llm.usage import usage_run
from resolveops.observability.logging import get_logger, log_event
from resolveops.reports import summary as summary_svc

router = APIRouter(prefix="/api/v1")
log = get_logger(__name__)
PAGES = {"ask": "Ask Copilot", "bugs.read": "Bugs", "approvals.decide": "Approvals", "report.read": "Dashboard"}
TASKS = Literal["triage", "severity", "rca", "fix_draft", "qa", "release", "metrics", "general"]


# ----------------------------------------------------------------------------- login
class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


@router.post("/login", tags=["auth"])
def login(body: LoginIn, request: Request) -> dict:
    client = request.client.host if request.client else "?"
    limiter.check(f"login:{body.username}:{client}", 10)            # slows down password guessing
    from resolveops.integrations.factory import identity
    user = identity().authenticate(body.username, body.password)
    if user is None or not user.roles:
        log_event(log, "login_failed", username=body.username)
        raise HTTPException(401, detail={"code": "UNAUTHORIZED", "message": "invalid username or password"})
    role = user.roles[0]
    token, exp = issue_token(user.username, role, user.projects)
    log_event(log, "login", username=user.username, role=role)
    return {"access_token": token, "token_type": "bearer", "expires_at": exp.isoformat(),
            "user": _me(Principal(user.username, user.display_name, role, tuple(user.projects)))}


def _me(u: Principal) -> dict:
    perms = sorted(PERMISSIONS.get(u.role, set()))
    return {"username": u.username, "display_name": u.display_name, "role": u.role, "projects": list(u.projects),
            "permissions": perms, "pages": [p for k, p in PAGES.items() if k in perms]}


@router.get("/me", tags=["auth"])
def me(user: Principal = Depends(current_user)) -> dict:
    return _me(user)


# ----------------------------------------------------------------------------- ask
class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    task: TASKS | None = None
    conversation_id: str | None = Field(None, pattern=r"^[A-Za-z0-9_-]{1,64}$")


_agent = None
_agent_lock = threading.Lock()                   # one agent run at a time (course key: 1 active request)


def get_agent():
    global _agent
    if _agent is None:
        from resolveops.agents.graph import Agent, postgres_checkpointer
        _agent = Agent(checkpointer=postgres_checkpointer())
    return _agent


def _tool_view(t: dict) -> dict:
    return {"tool": t.get("tool"), "args": t.get("args"), "ok": t.get("ok"), "error": t.get("error"),
            "latency_ms": t.get("latency_ms")}


@router.post("/ask", tags=["copilot"])
def ask(body: AskIn, _rl: Principal = Depends(rate_limited("ask")), user: Principal = Depends(require("ask"))) -> dict:
    from resolveops.agents.tools import Caller
    q = re.sub(r"\s+", " ", body.question).strip()
    # Cache only stand-alone questions (follow-ups depend on the conversation). The key includes the role and
    # projects, so a cached answer is only reused for a caller with exactly the same access.
    key = cache.key("ask", user.role, sorted(user.projects), q.lower(), body.task)
    if body.conversation_id is None and (hit := cache.get(key)):
        return hit | {"cached": True}
    conversation = body.conversation_id or uuid.uuid4().hex[:12]
    thread_id = f"{user.username}:{conversation}"     # server-side prefix: nobody can read another user's thread
    with _agent_lock, usage_run("api_ask"):
        try:
            r = get_agent().run(q, Caller(user.username, user.role, list(user.projects)), task=body.task,
                                thread_id=thread_id)
        except ResolveOpsError:
            raise
        except Exception as e:
            log_event(log, "ask_failed", level=40, error=type(e).__name__)
            raise ResolveOpsError("the copilot failed to answer; try again", code=ErrorCode.UPSTREAM_UNAVAILABLE,
                                  retryable=True) from e
    out = {"conversation_id": conversation, "answer": r.envelope, "verdict": r.verdict,
           "task": (r.plan or {}).get("task") or body.task, "tools": [_tool_view(t) for t in r.tool_results],
           "corrections": r.corrections, "errors": r.errors, "steps": r.steps, "tokens": r.tokens,
           "llm_calls": r.llm_calls, "trace_id": r.trace_id, "model": get_settings().chat.model, "cached": False}
    log_event(log, "ask", username=user.username, verdict=r.verdict, tokens=r.tokens, steps=r.steps)
    if body.conversation_id is None and r.verdict in ("PASS", "REFUSE"):
        cache.put(key, out, get_settings().api.cache_ttl_seconds)
    return out


# ----------------------------------------------------------------------------- bugs
BUG_COLUMNS = ("project, work_item_id, rev, title, state, canonical_status, priority, severity, area_path, "
               "assigned_to, tags, blocked, created_at, changed_at, resolved_at, closed_at")


@router.get("/bugs", tags=["bugs"])
def list_bugs(project: str | None = None, state: str | None = None, priority: int | None = Query(None, ge=1, le=4),
              q: str | None = Query(None, max_length=100), limit: int = Query(200, ge=1, le=500),
              _rl: Principal = Depends(rate_limited("api")), user: Principal = Depends(require("bugs.read"))) -> dict:
    if project is not None:
        require_project(user, project)
    projects = [project] if project else list(user.projects)
    sql = f"select {BUG_COLUMNS} from resolveops.bugs where project = any(%s)"
    params: list = [projects]
    if state:
        sql += " and state=%s"
        params.append(state)
    if priority:
        sql += " and priority=%s"
        params.append(priority)
    if q:
        sql += " and title ilike %s"
        params.append(f"%{q.replace('%', '').replace('_', '')}%")
    with get_pool().connection() as conn:
        rows = conn.execute(sql + " order by changed_at desc limit %s", [*params, limit]).fetchall()
    return {"projects": projects, "count": len(rows), "items": [dict(r) for r in rows]}


def _bug_row(conn, work_item_id: int):
    return conn.execute("select * from resolveops.bugs where work_item_id=%s", (work_item_id,)).fetchone()


@router.get("/bugs/{work_item_id}", tags=["bugs"])
def get_bug(work_item_id: int, _rl: Principal = Depends(rate_limited("api")),
            user: Principal = Depends(require("bugs.read"))) -> dict:
    with get_pool().connection() as conn:
        row = _bug_row(conn, work_item_id)
        if row is None:
            raise HTTPException(404, detail={"code": "NOT_FOUND", "message": f"WI-{work_item_id} not found"})
        require_project(user, row["project"])
        pending = conn.execute("""select approval_id, kind, status, proposed_by, proposed_at from resolveops.approvals
                                  where work_item_id=%s order by proposed_at desc limit 10""", (work_item_id,)).fetchall()
    f = row["raw_fields"] or {}
    from resolveops.domain.policy import owner_team
    return {**{k: row[k] for k in BUG_COLUMNS.replace(" ", "").split(",")},
            "description_html": f.get("System.Description", ""), "repro_steps_html": f.get("Microsoft.VSTS.TCM.ReproSteps", ""),
            "environment": f.get("Custom.Environment"), "found_in": f.get("Microsoft.VSTS.Build.FoundIn"),
            "owner_team": owner_team(row["area_path"] or ""), "approvals": [dict(p) for p in pending]}


# ----------------------------------------------------------------------------- approvals
@router.get("/approvals", tags=["approvals"])
def list_approvals(status: Literal["pending", "approved", "rejected", "failed"] | None = None,
                   _rl: Principal = Depends(rate_limited("api")), user: Principal = Depends(current_user)) -> dict:
    if user.can("approvals.read_all"):
        mine = None
    elif user.can("approvals.read_own"):
        mine = user.username
    else:
        raise HTTPException(403, detail={"code": "FORBIDDEN", "message": f"role '{user.role}' may not view approvals"})
    with get_pool().connection() as conn:
        items = approvals_svc.list_for(conn, projects=list(user.projects), status=status, proposed_by=mine)
    return {"count": len(items), "items": items, "scope": "own" if mine else "all"}


@router.post("/approvals", status_code=201, tags=["approvals"])
def propose(body: approvals_svc.Proposal, _rl: Principal = Depends(rate_limited("api")),
            user: Principal = Depends(require("approvals.propose"))) -> dict:
    with get_pool().connection() as conn:
        row = _bug_row(conn, body.work_item_id)
        if row is None:
            raise HTTPException(404, detail={"code": "NOT_FOUND", "message": f"WI-{body.work_item_id} not found"})
        require_project(user, row["project"])
        # expected_rev = the ticket's current revision in ADO (the system of record, not our synced copy);
        # if anyone changes the ticket before approval, the write is refused instead of overwriting their change.
        from resolveops.integrations.factory import work_items
        rev = work_items().get_work_item(row["project"], body.work_item_id).rev
        out = approvals_svc.create(conn, project=row["project"], rev=rev, proposal=body, proposed_by=user.username)
    cache.clear()
    return out


@router.post("/approvals/{approval_id}/decision", tags=["approvals"])
def decide(approval_id: str, body: approvals_svc.Decision, _rl: Principal = Depends(rate_limited("api")),
           user: Principal = Depends(require("approvals.decide"))) -> dict:
    from resolveops.integrations.factory import work_items
    with get_pool().connection() as conn:
        existing = approvals_svc.get(conn, approval_id)
        if existing is None:
            raise HTTPException(404, detail={"code": "NOT_FOUND", "message": f"{approval_id} not found"})
        require_project(user, existing["project"])
        source = work_items()
        out = approvals_svc.decide(conn, source, approval_id=approval_id, decision=body, decided_by=user.username)
        if out["status"] == "approved":                  # refresh our copy now (the service hook also does this)
            from resolveops.integrations.sync import sync_item
            try:
                sync_item(conn, source, out["project"], out["work_item_id"])
                conn.commit()
            except Exception:
                conn.rollback()
    cache.clear()
    return out


# ----------------------------------------------------------------------------- report
@router.get("/report/daily", tags=["report"])
def daily_report(project: str = "Alpha", day: date | None = Query(None, alias="date"), summary: bool = True,
                 _rl: Principal = Depends(rate_limited("api")), user: Principal = Depends(require("report.read"))) -> dict:
    require_project(user, project)
    with get_pool().connection() as conn:
        latest = summary_svc.latest_activity_date(conn, [project])
        day = day or latest                       # default: the most recent day with any bug activity
        key = cache.key("daily", project, day, summary)
        if hit := cache.get(key):
            return hit | {"cached": True}
        m = summary_svc.compute(conn, project, day)
    with usage_run("api_daily_summary"):
        if summary:
            with _agent_lock:
                m["summary"] = summary_svc.summarise(m)
        else:
            m["summary"] = summary_svc.summarise(m, use_llm=False)
    out = m | {"latest_activity_date": latest.isoformat(), "preview_only": True, "cached": False}
    cache.put(key, out, get_settings().api.cache_ttl_seconds)
    return out
