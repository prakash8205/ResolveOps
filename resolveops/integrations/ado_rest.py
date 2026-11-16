"""Azure DevOps REST client implementing WorkItemSource.

The SAME class serves ADO_MODE=mock (http://localhost:8100) and ADO_MODE=real (https://dev.azure.com):
the mock mirrors the real API shapes, so only base URL + PAT change.

Safety rules enforced here (not just in the UI):
  * project scoping: ADO work-item ids are org-wide, so every item is checked against the requested project
  * writes need ADO_ALLOW_WRITES=true AND an approval_id (human-in-the-loop); otherwise APPROVAL_REQUIRED
  * 429/5xx retried with Retry-After or 2/4/8 s backoff
"""
from __future__ import annotations

import base64
import time
from datetime import datetime
from typing import Any, Callable

import httpx

from resolveops.config import Settings, get_settings
from resolveops.errors import ErrorCode, ResolveOpsError, UpstreamRateLimited, UpstreamUnavailable
from resolveops.integrations.base import Comment, FieldChange, WorkItem, WorkItemUpdate
from resolveops.observability.logging import get_logger, log_event
from resolveops.observability.tracing import span

log = get_logger(__name__)
RETRYABLE = {429, 500, 502, 503, 504}
WRITABLE_FIELDS = {"System.State", "System.AssignedTo", "Microsoft.VSTS.Common.Priority",
                   "Microsoft.VSTS.Common.Severity", "System.Tags", "System.Reason", "Custom.Blocked",
                   "System.AreaPath", "System.IterationPath"}


def parse_ts(value: str | None) -> datetime | None:
    if not value or value.startswith("9999"):
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _identity(v: Any) -> str | None:
    if isinstance(v, dict):
        return v.get("uniqueName") or v.get("displayName")
    return v or None


def _wiql_str(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def to_work_item(raw: dict, project: str) -> WorkItem:
    f = raw.get("fields", {})
    tags = [t.strip() for t in (f.get("System.Tags") or "").split(";") if t.strip()]
    attachments = [{"name": (r.get("attributes") or {}).get("name"), "url": r.get("url"),
                    "comment": (r.get("attributes") or {}).get("comment")}
                   for r in raw.get("relations") or [] if r.get("rel") == "AttachedFile"]
    return WorkItem(
        id=raw["id"], project=f.get("System.TeamProject", project), rev=raw.get("rev", f.get("System.Rev", 0)),
        title=f.get("System.Title", ""), state=f.get("System.State", ""),
        work_item_type=f.get("System.WorkItemType", ""), area_path=f.get("System.AreaPath", ""),
        priority=f.get("Microsoft.VSTS.Common.Priority"), severity=f.get("Microsoft.VSTS.Common.Severity"),
        assigned_to=_identity(f.get("System.AssignedTo")),
        created_at=parse_ts(f.get("System.CreatedDate")), changed_at=parse_ts(f.get("System.ChangedDate")),
        tags=tags, description_html=f.get("System.Description", "") or "",
        repro_steps_html=f.get("Microsoft.VSTS.TCM.ReproSteps", "") or "",
        system_info=f.get("Microsoft.VSTS.TCM.SystemInfo", "") or "",
        found_in=f.get("Microsoft.VSTS.Build.FoundIn"), fixed_in=f.get("Microsoft.VSTS.Build.IntegrationBuild"),
        environment=f.get("Custom.Environment"), blocked=(f.get("Custom.Blocked") == "Yes"),
        resolved_at=parse_ts(f.get("Microsoft.VSTS.Common.ResolvedDate")),
        closed_at=parse_ts(f.get("Microsoft.VSTS.Common.ClosedDate")),
        attachments=attachments, url=(raw.get("_links", {}).get("html", {}) or {}).get("href", raw.get("url", "")),
        raw_fields=f,
    )


class AdoRestWorkItemSource:
    def __init__(self, settings: Settings | None = None, *, http_client: httpx.Client | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.cfg = (settings or get_settings()).integrations
        self._delays = list((settings or get_settings()).llm.retry_delays_s)
        pat = self.cfg.ado_pat.get_secret_value()
        if not pat:
            raise ResolveOpsError("ADO_PAT is not configured", code=ErrorCode.NOT_CONFIGURED)
        token = base64.b64encode(f":{pat}".encode()).decode()
        self._headers = {"Authorization": f"Basic {token}", "Accept": "application/json"}
        verify: Any = self.cfg.ado_ca_cert or True
        self._http = http_client or httpx.Client(timeout=30, verify=verify)
        self.base = f"{self.cfg.ado_base_url.rstrip('/')}/{self.cfg.ado_org}"
        self._sleep = sleep

    # ------------------------------------------------------------------ http
    def _url(self, project: str, path: str) -> str:
        return f"{self.base}/{project}/_apis/wit/{path}"

    def _request(self, method: str, url: str, *, params: dict | None = None, json: Any = None,
                 content_type: str = "application/json", api_version: str | None = None) -> Any:
        params = {"api-version": api_version or self.cfg.ado_api_version, **(params or {})}
        headers = {**self._headers, "Content-Type": content_type}
        attempt = 0
        while True:
            try:
                r = self._http.request(method, url, params=params, json=json, headers=headers)
            except (httpx.TimeoutException, httpx.TransportError) as e:
                r, err = None, e
            else:
                err = None
            if r is not None and r.status_code < 400:
                return r.json()
            status = r.status_code if r is not None else None
            if status is not None and status not in RETRYABLE:
                self._raise_for(r)
            if attempt >= len(self._delays):
                cls = UpstreamRateLimited if status == 429 else UpstreamUnavailable
                raise cls(f"Azure DevOps request failed after {attempt} retries ({status or err})")
            retry_after = r.headers.get("Retry-After") if r is not None else None
            delay = float(retry_after) if retry_after and retry_after.isdigit() else self._delays[attempt]
            attempt += 1
            log_event(log, "ado_retry", level=30, status=status, delay_s=delay, attempt=attempt)
            self._sleep(delay)

    @staticmethod
    def _raise_for(r: httpx.Response) -> None:
        try:
            msg = r.json().get("message", r.text[:200])
        except Exception:
            msg = r.text[:200]
        code = {401: ErrorCode.UNAUTHORIZED, 403: ErrorCode.FORBIDDEN, 404: ErrorCode.NOT_FOUND,
                409: ErrorCode.CONFLICT, 412: ErrorCode.CONFLICT}.get(r.status_code, ErrorCode.INVALID_REQUEST)
        raise ResolveOpsError(f"Azure DevOps HTTP {r.status_code}: {msg}", code=code,
                              details={"status": r.status_code})

    def _scoped(self, item: WorkItem, project: str) -> WorkItem:
        if item.project.lower() != project.lower():
            raise ResolveOpsError(f"Work item {item.id} does not belong to project {project}",
                                  code=ErrorCode.NOT_FOUND)
        return item

    # ------------------------------------------------------------------ reads
    def get_work_item(self, project: str, work_item_id: int) -> WorkItem:
        with span("ado.get_work_item", kind="TOOL", project=project, work_item_id=work_item_id):
            raw = self._request("GET", self._url(project, f"workitems/{int(work_item_id)}"),
                                params={"$expand": "relations"})
            return self._scoped(to_work_item(raw, project), project)

    def get_work_items(self, project: str, ids: list[int]) -> list[WorkItem]:
        out: list[WorkItem] = []
        for i in range(0, len(ids), 200):
            chunk = ids[i:i + 200]
            raw = self._request("GET", self._url(project, "workitems"),
                                params={"ids": ",".join(map(str, chunk)), "$expand": "relations",
                                        "errorPolicy": "omit"})
            out += [to_work_item(x, project) for x in raw.get("value", []) if x]
        return [w for w in out if w.project.lower() == project.lower()]

    def query_ids(self, project: str, *, states: list[str] | None = None, area_under: str | None = None,
                  changed_since: datetime | None = None, work_item_type: str = "Bug",
                  top: int | None = None) -> list[int]:
        clauses = ["[System.TeamProject] = @project", f"[System.WorkItemType] = {_wiql_str(work_item_type)}"]
        if states:
            clauses.append(f"[System.State] IN ({', '.join(_wiql_str(s) for s in states)})")
        if area_under:
            clauses.append(f"[System.AreaPath] UNDER {_wiql_str(area_under)}")
        params: dict = {}
        if changed_since:
            clauses.append(f"[System.ChangedDate] >= {_wiql_str(changed_since.isoformat())}")
            params["timePrecision"] = "true"
        if top:
            params["$top"] = top
        query = f"SELECT [System.Id] FROM WorkItems WHERE {' AND '.join(clauses)} ORDER BY [System.ChangedDate] ASC"
        raw = self._request("POST", self._url(project, "wiql"), params=params, json={"query": query})
        return [w["id"] for w in raw.get("workItems", [])]

    def get_updates(self, project: str, work_item_id: int) -> list[WorkItemUpdate]:
        raw = self._request("GET", self._url(project, f"workitems/{int(work_item_id)}/updates"))
        out = []
        for u in raw.get("value", []):
            fields = u.get("fields") or {}
            changed = parse_ts((fields.get("System.ChangedDate") or {}).get("newValue")) \
                or parse_ts(u.get("revisedDate"))
            changes = [FieldChange(k, v.get("oldValue"), v.get("newValue")) for k, v in fields.items()]
            out.append(WorkItemUpdate(work_item_id, u["rev"], changed, _identity(u.get("revisedBy")), changes))
        return out

    def get_comments(self, project: str, work_item_id: int) -> list[Comment]:
        raw = self._request("GET", self._url(project, f"workItems/{int(work_item_id)}/comments"),
                            api_version=self.cfg.ado_comments_api_version)
        return [Comment(c["id"], work_item_id, c.get("text", ""), _identity(c.get("createdBy")),
                        parse_ts(c.get("createdDate"))) for c in raw.get("comments", [])]

    # ------------------------------------------------------------------ writes (approval-gated)
    def _check_write(self, approval_id: str | None) -> None:
        if not self.cfg.ado_allow_writes:
            raise ResolveOpsError("Azure DevOps writes are disabled (ADO_ALLOW_WRITES=false)",
                                  code=ErrorCode.APPROVAL_REQUIRED)
        if not approval_id:
            raise ResolveOpsError("A human approval id is required for any Azure DevOps write",
                                  code=ErrorCode.APPROVAL_REQUIRED)

    def add_comment(self, project: str, work_item_id: int, text: str, *, approval_id: str) -> Comment:
        self._check_write(approval_id)
        self.get_work_item(project, work_item_id)                      # scope check
        c = self._request("POST", self._url(project, f"workItems/{int(work_item_id)}/comments"),
                          json={"text": text}, api_version=self.cfg.ado_comments_api_version)
        log_event(log, "ado_write_comment", work_item_id=work_item_id, approval_id=approval_id)
        return Comment(c["id"], work_item_id, c["text"], _identity(c.get("createdBy")), parse_ts(c.get("createdDate")))

    def update_fields(self, project: str, work_item_id: int, changes: dict[str, Any], *, expected_rev: int,
                      approval_id: str) -> WorkItem:
        self._check_write(approval_id)
        bad = set(changes) - WRITABLE_FIELDS
        if bad:
            raise ResolveOpsError(f"Fields not writable by ResolveOps: {sorted(bad)}", code=ErrorCode.FORBIDDEN)
        self.get_work_item(project, work_item_id)                      # scope check
        ops = [{"op": "test", "path": "/rev", "value": expected_rev}]
        ops += [{"op": "add", "path": f"/fields/{k}", "value": v} for k, v in changes.items()]
        raw = self._request("PATCH", self._url(project, f"workitems/{int(work_item_id)}"), json=ops,
                            content_type="application/json-patch+json")
        log_event(log, "ado_write_fields", work_item_id=work_item_id, fields=sorted(changes), approval_id=approval_id)
        return to_work_item(raw, project)
