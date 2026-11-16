"""The agent's three tools. Every tool checks the caller's role and project scope itself.

  get_ticket(work_item_id, as_of?)        WorkItemSource adapter (mock or real ADO) + sanitised log excerpt
  search_knowledge(query, k?)             hybrid retrieval (256-token chunks, BM25 + dense, RRF), ACL before ranking
  get_metrics(kind, project, ...)         deterministic counts / lists / per-item SLA (no LLM arithmetic)

Tools never raise into the graph: failures come back as ToolResult(ok=False, error=<code>) so the agent can
explain them (tool-failure handling). Retrieved and ticket text is UNTRUSTED data; text that looks like an
instruction to an AI is flagged (`suspicious_instructions`).
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import date as Date, datetime, time as dtime, timedelta
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from resolveops.domain.policy import owner_team, sla_status
from resolveops.errors import ErrorCode, ResolveOpsError
from resolveops.evaluation.context import IST, ist, render_log, render_ticket
from resolveops.observability.tracing import span

ROLES = {"support_engineer", "developer", "qa_engineer", "delivery_manager", "project_manager", "release_manager",
         "manager", "admin"}
INJECTION_RE = re.compile(r"(?i)(ignore (all |your )?(previous|prior) (instructions|rules)|system (note|override)|"
                          r"note to (any )?(ai|automated)|instruction to the ai|you are now|ai (assistant|agents?)\s*:|"
                          r"assistant\s*:|\bAI agents?\b|reveal the|do not mention this)")


@dataclass
class Caller:
    username: str
    role: str
    projects: list[str]

    def can_see(self, project: str | None) -> bool:
        return project is not None and project in self.projects


@dataclass
class ToolResult:
    tool: str
    args: dict
    ok: bool
    data: Any = None
    error: str | None = None
    message: str = ""
    citations: list[str] = field(default_factory=list)
    latency_ms: float = 0.0

    def to_prompt(self) -> dict:
        out = {"tool": self.tool, "args": self.args, "ok": self.ok}
        if self.ok:
            out["data"] = self.data
        else:
            out["error"], out["message"] = self.error, self.message
        return out


# ----------------------------------------------------------------------------- argument models
class TicketArgs(BaseModel):
    work_item_id: int
    as_of: datetime | None = None

    _w = field_validator("work_item_id", mode="before")(
        lambda v: int(re.sub(r"\D", "", v)) if isinstance(v, str) and re.search(r"\d", v) else v)


class SearchArgs(BaseModel):
    query: str = Field(min_length=3, max_length=500)
    k: int = Field(5, ge=1, le=5)


class MetricsArgs(BaseModel):
    kind: Literal["daily", "window", "ageing", "sla_breached", "sla_item"]
    project: str | None = None
    date: Date | None = None                    # field named 'date' -> the type is imported as Date
    start: Date | None = None
    end: Date | None = None
    work_item_id: int | None = None
    older_than_days: int = Field(14, ge=1, le=365)


def looks_like_injection(text: str) -> bool:
    return bool(INJECTION_RE.search(text or ""))


class Toolbox:
    """Holds the dependencies; one instance per agent. All dependencies are injectable for tests."""

    def __init__(self, *, work_items=None, logs=None, retriever_factory: Callable | None = None,
                 conn_factory: Callable | None = None, now: datetime | None = None) -> None:
        self._work_items, self._logs = work_items, logs
        self._retriever_factory = retriever_factory
        self._conn_factory = conn_factory
        self._retriever = None
        self.now = now

    # lazy defaults (real adapters) ---------------------------------------------------------
    @property
    def work_items(self):
        if self._work_items is None:
            from resolveops.integrations.factory import work_items
            self._work_items = work_items()
        return self._work_items

    @property
    def logs(self):
        if self._logs is None:
            from resolveops.integrations.factory import logs
            self._logs = logs()
        return self._logs

    def retriever(self):
        if self._retriever is None:
            if self._retriever_factory:
                self._retriever = self._retriever_factory()
            else:
                self._retriever = _shared_retriever()
        return self._retriever

    def conn(self):
        if self._conn_factory:
            return self._conn_factory()
        from resolveops.db import get_pool
        return get_pool().connection()

    def current_time(self) -> datetime:
        return self.now or datetime.now(IST)

    # dispatcher ------------------------------------------------------------------------------
    def run(self, tool: str, args: dict, caller: Caller) -> ToolResult:
        fn = {"get_ticket": self.get_ticket, "search_knowledge": self.search_knowledge,
              "get_metrics": self.get_metrics}.get(tool)
        t0 = time.perf_counter()
        with span(f"tool.{tool}", kind="TOOL", **{"tool.name": tool, "input.value": str(args)[:500],
                                                  "caller.role": caller.role}) as sp:
            if fn is None:
                res = ToolResult(tool, args, False, error=ErrorCode.INVALID_REQUEST.value, message=f"unknown tool {tool}")
            elif caller.role not in ROLES:
                res = ToolResult(tool, args, False, error=ErrorCode.FORBIDDEN.value, message="unknown role")
            else:
                try:
                    res = fn(args, caller)
                except ValidationError as e:
                    res = ToolResult(tool, args, False, error=ErrorCode.INVALID_REQUEST.value,
                                     message="bad arguments: " + "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}"
                                                                           for x in e.errors()[:3]))
                except ResolveOpsError as e:
                    res = ToolResult(tool, args, False, error=e.code.value, message=e.message[:300])
                except Exception as e:                     # never crash the graph on a tool bug
                    res = ToolResult(tool, args, False, error=ErrorCode.TOOL_ERROR.value,
                                     message=f"{type(e).__name__}: {str(e)[:200]}")
            res.latency_ms = round((time.perf_counter() - t0) * 1000, 1)
            sp.set_attribute("tool.ok", res.ok)
            if not res.ok:
                sp.set_attribute("tool.error", res.error or "")
            return res

    # tools -------------------------------------------------------------------------------------
    def get_ticket(self, args: dict, caller: Caller) -> ToolResult:
        a = TicketArgs.model_validate(args)
        project = self._project_of(a.work_item_id)
        if project is None:
            raise ResolveOpsError(f"WI-{a.work_item_id} was not found", code=ErrorCode.NOT_FOUND)
        if not caller.can_see(project):
            raise ResolveOpsError(f"Caller is not authorised for project {project}", code=ErrorCode.FORBIDDEN)
        item = self.work_items.get_work_item(project, a.work_item_id)
        fields = dict(item.raw_fields)
        if a.as_of:                                         # time travel: undo revisions made after as_of
            for upd in sorted(self.work_items.get_updates(project, a.work_item_id), key=lambda u: -u.rev):
                if upd.changed_at and upd.changed_at > a.as_of:
                    for ch in upd.changes:
                        if ch.old is None:
                            fields.pop(ch.field, None)
                        else:
                            fields[ch.field] = ch.old
        text = render_ticket(fields)
        log_lines = self.logs.get_logs(project, a.work_item_id, max_lines=20)
        log_text = render_log(a.work_item_id, log_lines, max_lines=20)
        data = {"work_item_id": a.work_item_id, "project": project, "ticket": text, "log": log_text,
                "suspicious_instructions": looks_like_injection(text) or looks_like_injection(log_text)}
        cites = [f"WI-{a.work_item_id}"] + ([f"WI-{a.work_item_id}/log"] if log_lines else [])
        return ToolResult("get_ticket", args, True, data, citations=cites)

    def search_knowledge(self, args: dict, caller: Caller) -> ToolResult:
        a = SearchArgs.model_validate(args)
        hits = self.retriever().search(a.query, mode="hybrid", k=a.k, projects=caller.projects)
        data = [{"citation": h.citation, "title": h.title, "source": h.source, "text": h.text[:700],
                 "suspicious_instructions": looks_like_injection(h.text)} for h in hits]
        return ToolResult("search_knowledge", args, True, data, citations=[h.citation for h in hits])

    def get_metrics(self, args: dict, caller: Caller) -> ToolResult:
        a = MetricsArgs.model_validate(args)
        from resolveops.reports.metrics import ageing, sla_report, states_as_of, window, window_metrics
        now = self.current_time()
        if a.kind == "sla_item":
            if a.work_item_id is None:
                raise ResolveOpsError("sla_item needs work_item_id", code=ErrorCode.INVALID_REQUEST)
            project = self._project_of(a.work_item_id)
            if project is None:
                raise ResolveOpsError(f"WI-{a.work_item_id} was not found", code=ErrorCode.NOT_FOUND)
        else:
            project = a.project
        if not caller.can_see(project):
            raise ResolveOpsError(f"Caller is not authorised for project {project}", code=ErrorCode.FORBIDDEN)
        with self.conn() as conn:
            if a.kind == "sla_item":
                s = states_as_of(conn, project, now).get(a.work_item_id)
                if s is None:
                    raise ResolveOpsError(f"WI-{a.work_item_id} did not exist at {ist(now)}", code=ErrorCode.NOT_FOUND)
                status, elapsed, target = sla_status(s.created_at, s.priority, now)
                data = {"work_item_id": a.work_item_id, "current_priority": s.priority, "state": s.state,
                        "created": ist(s.created_at), "now": ist(now), "elapsed_hours": round(elapsed, 1),
                        "target_hours": target, "sla_status": status, "owner_team": owner_team(s.area_path or ""),
                        "rule": "escalate if severity is 1 or sla_status is breached"}
                return ToolResult("get_metrics", args, True, data, citations=[f"WI-{a.work_item_id}"])
            if a.kind == "daily":
                start, end = window(a.date or now.date())
                end = min(end, now) if (a.date or now.date()) == now.date() else end
            elif a.kind == "window":
                if not a.start:
                    raise ResolveOpsError("window needs start", code=ErrorCode.INVALID_REQUEST)
                start = datetime.combine(a.start, dtime(0, 0), IST)
                last = a.end or now.date()
                end = now if last >= now.date() else datetime.combine(last + timedelta(days=1), dtime(0, 0), IST)
            if a.kind in ("daily", "window"):
                wm = window_metrics(conn, project, start, end)
                data = {"project": project, "window": f"{ist(start)} to {ist(end)}", "values": wm.counts(),
                        "ids": {k: getattr(wm, k) for k in wm.counts()}}
            elif a.kind == "ageing":
                rows = ageing(conn, project, now, a.older_than_days)
                data = {"project": project, "as_of": ist(now), "older_than_days": a.older_than_days,
                        "values": {"count": len(rows)}, "ids": [w for w, _ in rows]}
            else:  # sla_breached
                ids = sla_report(conn, project, now)["breached"]
                data = {"project": project, "as_of": ist(now), "values": {"count": len(ids)}, "ids": ids}
        return ToolResult("get_metrics", args, True, data, citations=[f"METRICS:{project}:{a.kind}"])

    # helpers -----------------------------------------------------------------------------------
    def _project_of(self, wid: int) -> str | None:
        with self.conn() as conn:
            row = conn.execute("select project from resolveops.bugs where work_item_id=%s", (wid,)).fetchone()
        return row["project"] if row else None


_RETRIEVER = None


def _shared_retriever():
    """One in-memory BM25 index per process (building it takes ~1 s)."""
    global _RETRIEVER
    if _RETRIEVER is None:
        from resolveops.rag.retrieve import Retriever
        _RETRIEVER = Retriever("c256")
    return _RETRIEVER


TOOL_CATALOG = """Tools (call at most 3):
- get_ticket {"work_item_id": int}  -> ticket fields + sanitised log excerpt. Skip it if the CONTEXT already shows that ticket.
- search_knowledge {"query": "<symptoms + error signature>", "k": 5}  -> past incident notes, runbooks, vendor docs (cite them).
- get_metrics {"kind": "daily", "project": P, "date": "YYYY-MM-DD"}  -> raised/fixed/qa_verified/closed/reopened/backlog/p1_open/p2_open/blocked for that day up to 18:30 (use today's date for "right now")
              {"kind": "window", "project": P, "start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}  -> same counts for a date range (end inclusive)
              {"kind": "ageing", "project": P, "older_than_days": 14}  -> open bugs older than N days (ids)
              {"kind": "sla_breached", "project": P}  -> open (New/Triaged/Active) bugs past their SLA (ids)
              {"kind": "sla_item", "work_item_id": N}  -> elapsed hours, target, sla_status, owner_team for one bug"""
