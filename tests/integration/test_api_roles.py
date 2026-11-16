"""Phase 5 API tests: login, the per-role permission matrix (allowed -> 2xx, forbidden -> 403), project scoping,
the human approval boundary, rate limit, cache and the daily report. No model calls (the agent is faked)."""
from __future__ import annotations

import time

import jwt
import pytest

from tests.conftest import TEST_DSN

PASSWORDS = {"support.engineer": "support-test-pw", "developer": "developer-test-pw", "manager": "manager-test-pw"}


@pytest.fixture(scope="module")
def api(mock_ado_server, seeded_test_db):
    """ResolveOps API (TestClient) on the test database, synced from a freshly seeded mock ADO."""
    from fastapi.testclient import TestClient

    from devops_mock.seed import Seeder
    from resolveops.config import get_settings
    from resolveops.db import apply_schema, close_pools, get_pool
    Seeder(log_dir=seeded_test_db["log_dir"], truth_path=seeded_test_db["truth_path"]).run()
    mp = pytest.MonkeyPatch()
    for k, v in {"DATABASE_URL": TEST_DSN, "ADO_BASE_URL": mock_ado_server, "ADO_MODE": "mock",
                 "ADO_ALLOW_WRITES": "true", "PHOENIX_ENABLED": "false", "AUTH_MODE": "local",
                 "AUTH_TOKEN_SECRET": "t" * 48, "AUTH_DEMO_PASSWORD_SUPPORT": PASSWORDS["support.engineer"],
                 "AUTH_DEMO_PASSWORD_DEVELOPER": PASSWORDS["developer"],
                 "AUTH_DEMO_PASSWORD_MANAGER": PASSWORDS["manager"], "API_ASK_PER_MINUTE": "4"}.items():
        mp.setenv(k, v)
    get_settings.cache_clear()
    apply_schema(TEST_DSN)
    with get_pool(TEST_DSN).connection() as c:
        c.execute("truncate resolveops.bug_events, resolveops.bugs, resolveops.sync_state, resolveops.webhook_inbox, "
                  "resolveops.approvals, resolveops.users")
    from resolveops.integrations.sync import sync_all
    sync_all(full=True)
    from resolveops.api import routes
    from resolveops.api.main import app
    from resolveops.api.security import cache, limiter
    routes._agent = FakeAgent()
    with TestClient(app) as client:
        limiter.reset()
        cache.clear()
        yield client
    routes._agent = None
    mp.undo()
    get_settings.cache_clear()
    close_pools()


class FakeAgent:
    """Stands in for the LangGraph agent: records the call, returns a fixed answer, uses no tokens."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def run(self, query, caller, *, task=None, thread_id=None, **_):
        from resolveops.agents.graph import AgentResult
        self.calls.append({"query": query, "caller": caller, "task": task, "thread_id": thread_id})
        env = {"status": "ok", "reason": "", "safety_flags": [], "citations": [], "result": {"answer": "fake"}}
        return AgentResult(env, "PASS", {"task": task or "general"}, [], [], [], 6, 0, 0, None)


def token(api, user: str) -> dict:
    r = api.post("/api/v1/login", json={"username": user, "password": PASSWORDS[user]})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def bug_id(project: str, state: str | None = None) -> int:
    from resolveops.db import get_pool
    sql = "select work_item_id from resolveops.bugs where project=%s" + (" and state=%s" if state else "")
    with get_pool().connection() as c:
        return c.execute(sql + " order by work_item_id limit 1", (project, state) if state else (project,)).fetchone()["work_item_id"]


# ----------------------------------------------------------------------------- authentication
def test_login_and_token_checks(api):
    assert api.post("/api/v1/login", json={"username": "manager", "password": "wrong"}).status_code == 401
    assert api.post("/api/v1/login", json={"username": "nobody", "password": "x"}).status_code == 401
    assert api.get("/api/v1/bugs").status_code == 401                                          # no token
    assert api.get("/api/v1/bugs", headers={"Authorization": "Bearer not-a-jwt"}).status_code == 401
    forged = jwt.encode({"iss": "resolveops", "sub": "manager", "exp": time.time() + 60}, "x" * 48, algorithm="HS256")
    assert api.get("/api/v1/bugs", headers={"Authorization": f"Bearer {forged}"}).status_code == 401  # wrong key
    expired = jwt.encode({"iss": "resolveops", "sub": "manager", "exp": time.time() - 5}, "t" * 48, algorithm="HS256")
    assert api.get("/api/v1/bugs", headers={"Authorization": f"Bearer {expired}"}).status_code == 401
    me = api.get("/api/v1/me", headers=token(api, "developer")).json()
    assert me["role"] == "developer" and me["projects"] == ["Alpha"] and me["pages"] == ["Ask Copilot", "Bugs"]


def test_deactivated_user_is_rejected_immediately(api):
    from resolveops.db import get_pool
    h = token(api, "support.engineer")
    with get_pool().connection() as c:
        c.execute("update resolveops.users set active=false where username='support.engineer'")
    try:
        assert api.get("/api/v1/bugs", headers=h).status_code == 401
    finally:
        with get_pool().connection() as c:
            c.execute("update resolveops.users set active=true where username='support.engineer'")


# ----------------------------------------------------------------------------- permission matrix
MATRIX = [  # (method, path, body, {role: expected status})
    ("GET", "/api/v1/bugs", None, {"support.engineer": 200, "developer": 200, "manager": 200}),
    ("POST", "/api/v1/ask", {"question": "How many Alpha bugs are open?"},
     {"support.engineer": 200, "developer": 200, "manager": 200}),
    ("GET", "/api/v1/approvals", None, {"support.engineer": 403, "developer": 200, "manager": 200}),
    ("POST", "/api/v1/approvals", "comment", {"support.engineer": 403, "developer": 201, "manager": 201}),
    ("POST", "/api/v1/approvals/APR-none/decision", {"decision": "reject"},
     {"support.engineer": 403, "developer": 403, "manager": 404}),
    ("GET", "/api/v1/report/daily?project=Alpha&summary=false", None,
     {"support.engineer": 403, "developer": 403, "manager": 200}),
]


@pytest.mark.parametrize("method,path,body,expected", MATRIX, ids=[f"{m} {p.split('?')[0]}" for m, p, _, _ in MATRIX])
@pytest.mark.parametrize("user", list(PASSWORDS))
def test_permission_matrix(api, user, method, path, body, expected):
    from resolveops.api.security import cache, limiter
    limiter.reset()
    cache.clear()
    if body == "comment":
        body = {"work_item_id": bug_id("Alpha"), "kind": "comment", "comment": "matrix test", "reason": "matrix test"}
    r = api.request(method, path, json=body, headers=token(api, user))
    assert r.status_code == expected[user], (user, path, r.text)
    if r.status_code == 403:
        assert r.json()["detail"]["code"] == "FORBIDDEN"


def test_project_scope_is_enforced_in_the_api(api):
    dev = token(api, "developer")
    beta = bug_id("Beta")
    assert api.get("/api/v1/bugs?project=Beta", headers=dev).status_code == 403
    assert api.get(f"/api/v1/bugs/{beta}", headers=dev).status_code == 403
    assert {b["project"] for b in api.get("/api/v1/bugs", headers=dev).json()["items"]} == {"Alpha"}
    assert api.post("/api/v1/approvals", headers=dev, json={"work_item_id": beta, "kind": "comment", "comment": "x",
                                                            "reason": "scope test"}).status_code == 403
    mgr = token(api, "manager")
    assert api.get("/api/v1/report/daily?project=Gamma&summary=false", headers=mgr).status_code == 403
    assert api.get("/api/v1/bugs/999999", headers=mgr).status_code == 404


# ----------------------------------------------------------------------------- approval boundary
def _ado_item(wid: int) -> dict:
    from resolveops.integrations.factory import work_items
    from resolveops.db import get_pool
    with get_pool().connection() as c:
        project = c.execute("select project from resolveops.bugs where work_item_id=%s", (wid,)).fetchone()["project"]
    return work_items().get_work_item(project, wid)


def test_approval_flow_writes_only_after_manager_approval(api):
    dev, mgr = token(api, "developer"), token(api, "manager")
    wid = bug_id("Alpha", "Active")
    before = _ado_item(wid)
    new_sev = "1 - Critical" if before.severity != "1 - Critical" else "2 - High"
    r = api.post("/api/v1/approvals", headers=dev, json={
        "work_item_id": wid, "kind": "fields", "changes": {"Microsoft.VSTS.Common.Severity": new_sev},
        "reason": "customer impact is wider than reported"})
    assert r.status_code == 201 and r.json()["status"] == "pending"
    aid = r.json()["approval_id"]
    assert _ado_item(wid).rev == before.rev                                   # proposing changes nothing in ADO
    assert api.post(f"/api/v1/approvals/{aid}/decision", headers=dev, json={"decision": "approve"}).status_code == 403
    d = api.post(f"/api/v1/approvals/{aid}/decision", headers=mgr, json={"decision": "approve", "reason": "agreed"})
    assert d.status_code == 200 and d.json()["status"] == "approved", d.text
    after = _ado_item(wid)
    assert after.severity == new_sev and after.rev == before.rev + 1
    assert api.post(f"/api/v1/approvals/{aid}/decision", headers=mgr, json={"decision": "reject"}).status_code == 409
    mine = api.get("/api/v1/approvals", headers=dev).json()
    assert mine["scope"] == "own" and all(a["proposed_by"] == "developer" for a in mine["items"])


def test_manager_cannot_approve_own_proposal(api):
    mgr = token(api, "manager")
    r = api.post("/api/v1/approvals", headers=mgr, json={"work_item_id": bug_id("Beta"), "kind": "comment",
                                                         "comment": "self", "reason": "four-eyes test"})
    d = api.post(f"/api/v1/approvals/{r.json()['approval_id']}/decision", headers=mgr, json={"decision": "approve"})
    assert d.status_code == 403 and "own proposal" in d.json()["detail"]["message"]


def test_stale_proposal_fails_instead_of_overwriting(api):
    """Optimistic concurrency: the proposal stores the rev it was based on; ADO rejects the write if it moved on."""
    dev, mgr = token(api, "developer"), token(api, "manager")
    wid = bug_id("Alpha", "Active")
    first = api.post("/api/v1/approvals", headers=dev, json={"work_item_id": wid, "kind": "fields",
                     "changes": {"Custom.Blocked": "Yes"}, "reason": "waiting on vendor"}).json()["approval_id"]
    second = api.post("/api/v1/approvals", headers=dev, json={"work_item_id": wid, "kind": "fields",
                      "changes": {"Microsoft.VSTS.Common.Priority": 1}, "reason": "raise priority"}).json()["approval_id"]
    assert api.post(f"/api/v1/approvals/{first}/decision", headers=mgr, json={"decision": "approve"}).json()["status"] == "approved"
    d = api.post(f"/api/v1/approvals/{second}/decision", headers=mgr, json={"decision": "approve"}).json()
    assert d["status"] == "failed" and "CONFLICT" in d["apply_error"]


@pytest.mark.parametrize("bad", [
    {"kind": "fields", "changes": {"System.Title": "pwned"}},                   # field not proposable
    {"kind": "fields", "changes": {"Microsoft.VSTS.Common.Priority": 9}},
    {"kind": "fields", "changes": {}},
    {"kind": "comment", "comment": "  "},
    {"kind": "delete"},
])
def test_invalid_proposals_rejected(api, bad):
    r = api.post("/api/v1/approvals", headers=token(api, "developer"),
                 json={"work_item_id": bug_id("Alpha"), "reason": "validation test", **bad})
    assert r.status_code == 422


def test_rejected_proposal_changes_nothing(api):
    dev, mgr = token(api, "developer"), token(api, "manager")
    wid = bug_id("Alpha", "New")
    before = _ado_item(wid).rev
    aid = api.post("/api/v1/approvals", headers=dev, json={"work_item_id": wid, "kind": "comment", "comment": "no",
                                                           "reason": "reject test"}).json()["approval_id"]
    assert api.post(f"/api/v1/approvals/{aid}/decision", headers=mgr,
                    json={"decision": "reject", "reason": "not needed"}).json()["status"] == "rejected"
    assert _ado_item(wid).rev == before


# ----------------------------------------------------------------------------- ask: threads, cache, rate limit
def test_ask_threads_cache_and_rate_limit(api):
    from resolveops.api import routes
    from resolveops.api.security import cache, limiter
    limiter.reset()
    cache.clear()
    fake = routes._agent
    fake.calls.clear()
    h = token(api, "support.engineer")
    r1 = api.post("/api/v1/ask", headers=h, json={"question": "How many Beta bugs are blocked?"})
    assert r1.status_code == 200 and r1.json()["cached"] is False
    assert fake.calls[-1]["thread_id"].startswith("support.engineer:")        # thread id is prefixed server-side
    assert fake.calls[-1]["caller"].projects == ["Alpha", "Beta"]
    r2 = api.post("/api/v1/ask", headers=h, json={"question": "how many  Beta bugs are blocked?"})
    assert r2.json()["cached"] is True and len(fake.calls) == 1               # same question -> cache, no agent call
    # a conversation id another user chose still lands in the caller's own thread
    api.post("/api/v1/ask", headers=token(api, "developer"), json={"question": "and Alpha?", "conversation_id": "abc"})
    assert fake.calls[-1]["thread_id"] == "developer:abc"
    # rate limit: API_ASK_PER_MINUTE=4 for this module (cached answers still count)
    codes = [api.post("/api/v1/ask", headers=h, json={"question": f"q {i}?"}).status_code for i in range(4)]
    assert codes[-1] == 429 and codes[:2] == [200, 200]
    limiter.reset()


def test_ask_rejects_bad_input(api):
    h = token(api, "manager")
    assert api.post("/api/v1/ask", headers=h, json={"question": "x" * 2001}).status_code == 422
    assert api.post("/api/v1/ask", headers=h, json={"question": "hello", "task": "drop_tables"}).status_code == 422
    assert api.post("/api/v1/ask", headers=h, json={"question": "hello", "conversation_id": "../other"}).status_code == 422


# ----------------------------------------------------------------------------- report
def test_daily_report_numbers_equal_deterministic_metrics(api):
    from datetime import date

    from resolveops.db import get_pool
    from resolveops.reports.metrics import daily_metrics
    r = api.get("/api/v1/report/daily?project=Alpha&date=2026-11-12&summary=false", headers=token(api, "manager"))
    assert r.status_code == 200
    body = r.json()
    with get_pool().connection() as c:
        expected = daily_metrics(c, "Alpha", date(2026, 11, 12)).counts()
    assert {k: body["counts"][k] for k in expected} == expected
    assert body["summary"]["source"] == "template" and body["preview_only"] is True
    assert len(body["trend"]) == 7
