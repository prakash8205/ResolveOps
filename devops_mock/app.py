"""Mock Azure DevOps REST API (Work Item Tracking subset), shaped like the real service.

Run:  .venv/bin/uvicorn devops_mock.app:app --port 8100
Real ADO base: https://dev.azure.com/{org}   |   Mock base: http://localhost:8100/{org}

Implemented (api-version=7.1; comments 7.1-preview.4):
  GET    /{org}/{project}/_apis/wit/workitems/{id}
  GET    /{org}/{project}/_apis/wit/workitems?ids=1,2,3
  POST   /{org}/{project}/_apis/wit/wiql
  POST   /{org}/{project}/_apis/wit/workitems/${type}          (create, application/json-patch+json)
  PATCH  /{org}/{project}/_apis/wit/workitems/{id}             (JSON-Patch update)
  GET    /{org}/{project}/_apis/wit/workitems/{id}/updates
  GET    /{org}/{project}/_apis/wit/workItems/{id}/comments
  POST   /{org}/{project}/_apis/wit/workItems/{id}/comments
  GET    /{org}/_apis/projects
  GET    /{org}/_apis/hooks/subscriptions      POST (create)
  GET    /_mock/identities  (mock-only helper for the portal)
"""
from __future__ import annotations

import base64
import hashlib
import json
from contextlib import asynccontextmanager
from datetime import date

from fastapi import BackgroundTasks, Depends, FastAPI, Query, Request
from fastapi.responses import JSONResponse

from devops_mock import hooks, store
from devops_mock.db import apply_schema, close_pools, get_pool
from devops_mock.settings import get_mock_settings
from devops_mock.store import AdoError, Identity
from devops_mock.wiql import WiqlError, parse_wiql

READ, WRITE = "vso.work", "vso.work_write"
FRIENDLY = {"System.Id": "ID", "System.Title": "Title", "System.State": "State",
            "System.AssignedTo": "Assigned To", "System.WorkItemType": "Work Item Type"}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    s = get_mock_settings()
    apply_schema(s.database_url)
    yield
    close_pools()


app = FastAPI(title="Mock Azure DevOps (ResolveOps)", version="7.1-mock", lifespan=lifespan)


# ----------------------------------------------------------------------------- plumbing
def ado_error(status: int, message: str, type_key: str) -> JSONResponse:
    """Real ADO error body shape."""
    return JSONResponse(status_code=status, content={
        "$id": "1", "innerException": None, "message": message,
        "typeName": f"Microsoft.TeamFoundation.WorkItemTracking.Server.{type_key}, Microsoft.TeamFoundation",
        "typeKey": type_key, "errorCode": 0, "eventId": 3200})


@app.exception_handler(AdoError)
async def _ado_error_handler(_req: Request, exc: AdoError):
    return ado_error(exc.status, exc.message, exc.type_key)


@app.exception_handler(WiqlError)
async def _wiql_error_handler(_req: Request, exc: WiqlError):
    return ado_error(400, f"TF51006: The query statement is not supported by the mock: {exc}", "SyntaxException")


def schema() -> str:
    return get_mock_settings().schema_name


def conn_ctx():
    with get_pool(get_mock_settings().database_url).connection() as conn:
        yield conn


class Caller:
    def __init__(self, identity: Identity, scopes: list[str]) -> None:
        self.identity, self.scopes = identity, scopes

    def require(self, scope: str) -> None:
        if scope == WRITE and WRITE not in self.scopes:
            raise AdoError(401, "TF400813: The user is not authorized to access this resource "
                                "(PAT lacks scope vso.work_write).", "UnauthorizedRequestException")


def caller(request: Request, conn=Depends(conn_ctx)) -> Caller:
    """PAT Basic auth: Authorization: Basic base64(':' + PAT). Username is ignored (as in ADO)."""
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("basic "):
        raise AdoError(401, "TF400813: The user is not authorized to access this resource.",
                       "UnauthorizedRequestException")
    try:
        decoded = base64.b64decode(header[6:]).decode()
        pat = decoded.split(":", 1)[1]
    except Exception:
        raise AdoError(401, "TF400813: Malformed Basic credentials.", "UnauthorizedRequestException")
    found = store.identity_for_pat(conn, schema(), hashlib.sha256(pat.encode()).hexdigest())
    if not found:
        raise AdoError(401, "TF400813: The user is not authorized to access this resource.",
                       "UnauthorizedRequestException")
    return Caller(*found)


def api_version(api_version: str | None = Query(None, alias="api-version")) -> str:
    if not api_version:
        raise AdoError(400, "VS800075: The project-scoped API requires an api-version query parameter.",
                       "VssVersionNotSpecifiedException")
    if not api_version.startswith(("7.0", "7.1")):
        raise AdoError(400, f"VS800006: API version {api_version} is not supported by the mock (use 7.1).",
                       "VssVersionOutOfRangeException")
    return api_version


def check_project(conn, project: str) -> None:
    if not store.project_exists(conn, schema(), project):
        raise AdoError(404, f"TF200016: The following project does not exist: {project}.",
                       "ProjectDoesNotExistWithNameException")


def base_url(org: str, project: str | None = None) -> str:
    b = f"{get_mock_settings().public_url.rstrip('/')}/{org}"
    return f"{b}/{project}" if project else b


def render_item(row: dict, org: str, expand: str | None, fields_filter: list[str] | None) -> dict:
    b = base_url(org, row["project"])
    url = f"{b}/_apis/wit/workItems/{row['id']}"
    fields = row["fields"]
    if fields_filter:
        fields = {k: v for k, v in fields.items() if k in fields_filter}
    for k in [k for k, v in fields.items() if isinstance(v, dict) and "uniqueName" in v]:
        fields[k] = {**fields[k], "url": f"{base_url(org)}/_apis/Identities/{fields[k]['id']}"}
    out = {"id": row["id"], "rev": row["rev"], "fields": fields}
    if expand and expand.lower() in ("relations", "all"):
        out["relations"] = row["relations"]
    out["_links"] = {"self": {"href": url}, "workItemUpdates": {"href": f"{url}/updates"},
                     "workItemComments": {"href": f"{url}/comments"},
                     "html": {"href": f"{b}/_workitems/edit/{row['id']}"}}
    out["url"] = url
    return out


async def patch_body(request: Request) -> list[dict]:
    try:
        ops = json.loads(await request.body() or b"[]")
    except json.JSONDecodeError:
        raise AdoError(400, "VS402865: The request body is not valid JSON-Patch.", "InvalidPatchDocumentException")
    if not isinstance(ops, list):
        raise AdoError(400, "VS402865: JSON-Patch body must be an array of operations.",
                       "InvalidPatchDocumentException")
    return ops


# ----------------------------------------------------------------------------- routes
@app.get("/_mock/health")
def health():
    return {"status": "ok", "org": get_mock_settings().org}


@app.get("/_mock/identities")
def identities(_c: Caller = Depends(caller), conn=Depends(conn_ctx)):
    rows = store.list_identities(conn, schema())
    return {"count": len(rows), "value": rows}


@app.get("/{org}/_apis/projects")
def projects(org: str, _v: str = Depends(api_version), _c: Caller = Depends(caller), conn=Depends(conn_ctx)):
    rows = conn.execute(f"select id::text, name, description from {schema()}.projects order by name").fetchall()
    return {"count": len(rows), "value": [{**r, "url": f"{base_url(org)}/_apis/projects/{r['id']}",
                                            "state": "wellFormed", "visibility": "private"} for r in rows]}


@app.get("/{org}/{project}/_apis/wit/workitems/{wid}")
@app.get("/{org}/{project}/_apis/wit/workItems/{wid}")
def get_work_item(org: str, project: str, wid: int, _v: str = Depends(api_version),
                  expand: str | None = Query(None, alias="$expand"), fields: str | None = None,
                  _c: Caller = Depends(caller), conn=Depends(conn_ctx)):
    check_project(conn, project)
    row = store.get_item(conn, schema(), wid)
    if not row:
        raise AdoError(404, f"TF401232: Work item {wid} does not exist, or you do not have permissions to read it.",
                       "WorkItemUnauthorizedAccessException")
    return render_item(row, org, expand, fields.split(",") if fields else None)


@app.get("/{org}/{project}/_apis/wit/workitems")
@app.get("/{org}/{project}/_apis/wit/workItems")
def get_work_items_batch(org: str, project: str, ids: str, _v: str = Depends(api_version),
                         expand: str | None = Query(None, alias="$expand"), fields: str | None = None,
                         error_policy: str | None = Query(None, alias="errorPolicy"),
                         _c: Caller = Depends(caller), conn=Depends(conn_ctx)):
    check_project(conn, project)
    id_list = [int(x) for x in ids.split(",") if x.strip()]
    if len(id_list) > 200:
        raise AdoError(400, "VS402337: The maximum number of work items per request is 200.", "InvalidArgumentException")
    rows = store.get_items(conn, schema(), id_list)
    if len(rows) != len(id_list) and (error_policy or "").lower() != "omit":
        missing = sorted(set(id_list) - {r["id"] for r in rows})
        raise AdoError(404, f"TF401232: Work item {missing[0]} does not exist, or you do not have permissions to read it.",
                       "WorkItemUnauthorizedAccessException")
    ff = fields.split(",") if fields else None
    return {"count": len(rows), "value": [render_item(r, org, expand, ff) for r in rows]}


@app.post("/{org}/{project}/_apis/wit/wiql")
async def wiql(org: str, project: str, request: Request, _v: str = Depends(api_version),
               top: int | None = Query(None, alias="$top"),
               time_precision: bool = Query(False, alias="timePrecision"),
               c: Caller = Depends(caller), conn=Depends(conn_ctx)):
    check_project(conn, project)
    body = json.loads(await request.body() or b"{}")
    if not body.get("query"):
        raise AdoError(400, "TF51005: The query is empty.", "SyntaxException")
    today = request.headers.get("x-mock-today")              # test hook for deterministic @Today
    q = parse_wiql(body["query"], project=project, me=c.identity.unique_name,
                   today=date.fromisoformat(today) if today else None, time_precision=time_precision)
    ids = store.run_wiql(conn, schema(), q, top)
    b = base_url(org, project)
    return {
        "queryType": "flat", "queryResultType": "workItem", "asOf": store.iso(store.now()),
        "columns": [{"referenceName": f, "name": FRIENDLY.get(f, f.split(".")[-1]),
                     "url": f"{base_url(org)}/_apis/wit/fields/{f}"} for f in q.columns],
        "sortColumns": [{"field": {"referenceName": f}, "descending": d == "DESC"} for f, d in q.order_by],
        "workItems": [{"id": i, "url": f"{b}/_apis/wit/workItems/{i}"} for i in ids],
    }


@app.post("/{org}/{project}/_apis/wit/workitems/{type_token}")
@app.post("/{org}/{project}/_apis/wit/workItems/{type_token}")
async def create_work_item(org: str, project: str, type_token: str, request: Request, background: BackgroundTasks,
                           _v: str = Depends(api_version), c: Caller = Depends(caller), conn=Depends(conn_ctx)):
    c.require(WRITE)
    check_project(conn, project)
    if not type_token.startswith("$"):
        raise AdoError(400, "Use /workitems/${type} to create a work item.", "InvalidArgumentException")
    wit = type_token[1:]
    if wit != "Bug":
        raise AdoError(400, f"TF237124: Work item type {wit} is not supported by the mock (Bug only).",
                       "WorkItemTypeNotFoundException")
    ops = await patch_body(request)
    row, delta = store.apply_patch(conn, schema(), wid=None, project=project, work_item_type=wit, ops=ops,
                                   who=c.identity)
    conn.commit()
    background.add_task(hooks.deliver, "workitem.created", row, delta, c.identity, base_url(org, project))
    return render_item(row, org, "all", None)


@app.patch("/{org}/{project}/_apis/wit/workitems/{wid}")
@app.patch("/{org}/{project}/_apis/wit/workItems/{wid}")
async def update_work_item(org: str, project: str, wid: int, request: Request, background: BackgroundTasks,
                           _v: str = Depends(api_version), c: Caller = Depends(caller), conn=Depends(conn_ctx)):
    c.require(WRITE)
    check_project(conn, project)
    ops = await patch_body(request)
    existing = store.get_item(conn, schema(), wid)
    if not existing:
        raise AdoError(404, f"TF401232: Work item {wid} does not exist, or you do not have permissions to read it.",
                       "WorkItemUnauthorizedAccessException")
    row, delta = store.apply_patch(conn, schema(), wid=wid, project=existing["project"], work_item_type="Bug",
                                   ops=ops, who=c.identity)
    conn.commit()
    background.add_task(hooks.deliver, "workitem.updated", row, delta, c.identity, base_url(org, row["project"]))
    return render_item(row, org, "all", None)


@app.get("/{org}/{project}/_apis/wit/workitems/{wid}/updates")
@app.get("/{org}/{project}/_apis/wit/workItems/{wid}/updates")
def work_item_updates(org: str, project: str, wid: int, _v: str = Depends(api_version),
                      top: int | None = Query(None, alias="$top"), skip: int = Query(0, alias="$skip"),
                      _c: Caller = Depends(caller), conn=Depends(conn_ctx)):
    check_project(conn, project)
    if not store.get_item(conn, schema(), wid):
        raise AdoError(404, f"TF401232: Work item {wid} does not exist, or you do not have permissions to read it.",
                       "WorkItemUnauthorizedAccessException")
    rows = store.get_updates(conn, schema(), wid)
    last_rev = rows[-1]["rev"] if rows else 0
    url = f"{base_url(org, project)}/_apis/wit/workItems/{wid}/updates"
    value = []
    for i, r in enumerate(rows):
        # Real ADO quirk: revisedDate is when this revision was SUPERSEDED (next change time);
        # the current revision reports 9999-01-01. The change time itself is fields.System.ChangedDate.newValue.
        revised = store.iso(rows[i + 1]["changed_at"]) if r["rev"] != last_rev else "9999-01-01T00:00:00Z"
        value.append({"id": r["rev"], "workItemId": wid, "rev": r["rev"],
                      "revisedBy": {"id": r["by_id"], "displayName": r["display_name"], "uniqueName": r["unique_name"]},
                      "revisedDate": revised, "fields": r["fields"], "url": f"{url}/{r['rev']}"})
    value = value[skip: skip + top if top else None]
    return {"count": len(value), "value": value}


def _render_comment(org: str, project: str, wid: int, r: dict) -> dict:
    return {"workItemId": wid, "id": r["id"], "version": 1, "text": r["text"],
            "createdBy": {"id": r["by_id"], "displayName": r["display_name"], "uniqueName": r["unique_name"]},
            "createdDate": store.iso(r["created_at"]), "modifiedDate": store.iso(r["created_at"]),
            "url": f"{base_url(org, project)}/_apis/wit/workItems/{wid}/comments/{r['id']}"}


@app.get("/{org}/{project}/_apis/wit/workItems/{wid}/comments")
@app.get("/{org}/{project}/_apis/wit/workitems/{wid}/comments")
def get_comments(org: str, project: str, wid: int, _v: str = Depends(api_version),
                 _c: Caller = Depends(caller), conn=Depends(conn_ctx)):
    check_project(conn, project)
    if not store.get_item(conn, schema(), wid):
        raise AdoError(404, f"TF401232: Work item {wid} does not exist, or you do not have permissions to read it.",
                       "WorkItemUnauthorizedAccessException")
    rows = store.list_comments(conn, schema(), wid)
    return {"totalCount": len(rows), "count": len(rows),
            "comments": [_render_comment(org, project, wid, r) for r in rows]}


@app.post("/{org}/{project}/_apis/wit/workItems/{wid}/comments")
@app.post("/{org}/{project}/_apis/wit/workitems/{wid}/comments")
async def post_comment(org: str, project: str, wid: int, request: Request, _v: str = Depends(api_version),
                       c: Caller = Depends(caller), conn=Depends(conn_ctx)):
    c.require(WRITE)
    check_project(conn, project)
    if not store.get_item(conn, schema(), wid):
        raise AdoError(404, f"TF401232: Work item {wid} does not exist, or you do not have permissions to read it.",
                       "WorkItemUnauthorizedAccessException")
    body = json.loads(await request.body() or b"{}")
    if not (body.get("text") or "").strip():
        raise AdoError(400, "Comment text is required.", "InvalidArgumentException")
    r = store.add_comment(conn, schema(), wid, body["text"], c.identity)
    conn.commit()
    return _render_comment(org, project, wid, r)


@app.get("/{org}/_apis/hooks/subscriptions")
def list_hook_subscriptions(org: str, _v: str = Depends(api_version), _c: Caller = Depends(caller),
                            conn=Depends(conn_ctx)):
    rows = store.list_subscriptions(conn, schema())
    return {"count": len(rows), "value": [
        {"id": str(r["id"]), "publisherId": "tfs", "eventType": r["event_type"], "consumerId": "webHooks",
         "consumerActionId": "httpRequest", "consumerInputs": {"url": r["url"]}} for r in rows]}


@app.post("/{org}/_apis/hooks/subscriptions")
async def create_hook_subscription(org: str, request: Request, _v: str = Depends(api_version),
                                   c: Caller = Depends(caller), conn=Depends(conn_ctx)):
    c.require(WRITE)
    body = json.loads(await request.body() or b"{}")
    if body.get("eventType") not in ("workitem.created", "workitem.updated"):
        raise AdoError(400, "Only workitem.created / workitem.updated are supported.", "InvalidArgumentException")
    inputs = body.get("consumerInputs") or {}
    r = store.create_subscription(conn, schema(), body["eventType"], inputs["url"],
                                  inputs.get("basicAuthUsername"), inputs.get("basicAuthPassword"))
    conn.commit()
    return {"id": str(r["id"]), "eventType": r["event_type"], "consumerInputs": {"url": r["url"]}}
