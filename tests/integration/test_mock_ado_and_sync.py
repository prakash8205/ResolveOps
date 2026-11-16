"""Mock ADO seed invariants, ResolveOps sync, and the service-hook receiver (database resolveops_test)."""
from __future__ import annotations

import hashlib
import json
import uuid

import pytest

from tests.conftest import ROOT, TEST_DSN

pytestmark = pytest.mark.integration


def _sha(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope="module", autouse=True)
def fresh_seed(seeded_test_db):
    """Other suites (contract write tests) may have modified the test data: start this module clean."""
    from devops_mock.seed import Seeder
    Seeder(log_dir=seeded_test_db["log_dir"], truth_path=seeded_test_db["truth_path"]).run()


def test_seed_matches_committed_ground_truth(seeded_test_db):
    """Same code -> same data. If this fails, re-run scripts/reset_demo_data.py and re-commit."""
    assert _sha(seeded_test_db["truth_path"]) == _sha(ROOT / "data" / "seed" / "ground_truth.jsonl")


def test_seed_invariants(seeded_test_db):
    import psycopg
    from psycopg.rows import dict_row
    truth = [json.loads(x) for x in seeded_test_db["truth_path"].read_text().splitlines()]
    assert len(truth) == 150
    with psycopg.connect(TEST_DSN, row_factory=dict_row) as c:
        rows = c.execute("select w.id, w.rev, w.fields, (select count(*) from ado_mock.work_item_updates u "
                         "where u.work_item_id = w.id) as n_upd from ado_mock.work_items w").fetchall()
    by_id = {r["id"]: r for r in rows}
    for t in truth:
        f = by_id[t["id"]]["fields"]
        assert by_id[t["id"]]["rev"] == by_id[t["id"]]["n_upd"]           # one revision per change
        assert f["System.State"] == t["final_state"]
        assert f["System.ChangedDate"] <= "2026-11-13T12:30:00.000Z"
        if f["System.State"] == "Closed":
            assert "Microsoft.VSTS.Common.ClosedDate" in f
        if t["is_injection"]:
            assert f["System.State"] not in ("Closed", "Removed")


@pytest.fixture(scope="module")
def rops_env(mock_ado_server):
    """Point ResolveOps settings at the isolated mock and the test database."""
    from resolveops.config import get_settings
    from resolveops.db import apply_schema, close_pools, get_pool
    mp = pytest.MonkeyPatch()
    mp.setenv("DATABASE_URL", TEST_DSN)
    mp.setenv("ADO_BASE_URL", mock_ado_server)
    mp.setenv("ADO_MODE", "mock")
    get_settings.cache_clear()
    apply_schema(TEST_DSN)
    with get_pool(TEST_DSN).connection() as c:
        c.execute("truncate resolveops.bug_events, resolveops.bugs, resolveops.sync_state, resolveops.webhook_inbox")
    yield get_settings()
    mp.undo()
    get_settings.cache_clear()
    close_pools()


def test_sync_full_then_idempotent(rops_env, seeded_test_db):
    from resolveops.db import get_pool
    from resolveops.integrations.sync import sync_all
    first = sync_all(full=True)
    assert sum(r["items"] for r in first) == 150
    again = sync_all()
    assert sum(r["new_events"] for r in again) == 0                     # dedup by event_id
    truth = [json.loads(x) for x in seeded_test_db["truth_path"].read_text().splitlines()]
    with get_pool().connection() as c:
        n_bugs = c.execute("select count(*) as n from resolveops.bugs").fetchone()["n"]
        reopen_events = c.execute("select count(*) as n from resolveops.bug_events where is_reopen").fetchone()["n"]
        bad_times = c.execute("select count(*) as n from resolveops.bug_events "
                              "where occurred_at > '2026-11-13T12:30:00Z'").fetchone()["n"]
        closed = c.execute("select count(*) as n from resolveops.bugs where state='Closed'").fetchone()["n"]
    assert n_bugs == 150 and bad_times == 0
    assert closed == sum(1 for t in truth if t["final_state"] == "Closed")
    assert reopen_events == sum(t["reopened"] for t in truth) + sum(t["qa_failed"] for t in truth)


def test_webhook_receiver(rops_env, mock_ado_server):
    from fastapi.testclient import TestClient
    from resolveops.api.main import app
    from resolveops.db import get_pool
    cfg = rops_env.integrations
    auth = (cfg.ado_webhook_user, cfg.ado_webhook_password.get_secret_value())
    with get_pool().connection() as c:
        wid = c.execute("select work_item_id from resolveops.bugs where project='Beta' limit 1").fetchone()["work_item_id"]
    payload = {"id": str(uuid.uuid4()), "eventType": "workitem.updated",
               "resource": {"workItemId": wid, "rev": 99, "revision": {"fields": {"System.TeamProject": "Beta"}}}}
    with TestClient(app) as client:
        assert client.post("/api/v1/hooks/ado", json=payload).status_code == 401
        assert client.post("/api/v1/hooks/ado", json=payload, auth=(auth[0], "wrong")).status_code == 401
        r = client.post("/api/v1/hooks/ado", json=payload, auth=auth)
        assert r.status_code == 202 and r.json()["status"] == "accepted"
        assert client.post("/api/v1/hooks/ado", json=payload, auth=auth).json()["status"] == "duplicate"
        other = dict(payload, id=str(uuid.uuid4()), eventType="git.push")
        assert client.post("/api/v1/hooks/ado", json=other, auth=auth).json()["status"] == "ignored"
    with get_pool().connection() as c:
        row = c.execute("select processed_at, error from resolveops.webhook_inbox where delivery_id=%s",
                        (payload["id"],)).fetchone()
    assert row["processed_at"] is not None and row["error"] is None


@pytest.mark.parametrize("project,day", [("Alpha", "2026-11-13"), ("Alpha", "2026-11-10"), ("Beta", "2026-11-11")])
def test_daily_metrics_match_independent_replay(rops_env, project, day):
    """Recompute the evening-report counts straight from the mock's raw revisions (independent code path)."""
    from datetime import date

    import psycopg
    from psycopg.rows import dict_row

    from resolveops.db import get_pool
    from resolveops.integrations.sync import sync_all
    from resolveops.reports.metrics import daily_metrics, window
    sync_all(full=True)
    start, end = window(date.fromisoformat(day))
    with psycopg.connect(TEST_DSN, row_factory=dict_row) as c:
        ups = c.execute("select u.work_item_id, u.rev, u.changed_at, u.fields from ado_mock.work_item_updates u "
                        "join ado_mock.work_items w on w.id = u.work_item_id where w.project=%s "
                        "order by u.work_item_id, u.rev", (project,)).fetchall()
    resolved_like, open_like = {"Resolved", "In QA", "QA Verified", "Closed"}, {"New", "Triaged", "Active"}
    exp = {"raised": set(), "fixed": set(), "closed": set(), "reopened": set()}
    state_at_end: dict[int, str] = {}
    for u in ups:
        st = u["fields"].get("System.State")
        if u["rev"] == 1 and start <= u["changed_at"] < end:
            exp["raised"].add(u["work_item_id"])
        if st and start <= u["changed_at"] < end:
            if st["newValue"] == "Resolved":
                exp["fixed"].add(u["work_item_id"])
            if st["newValue"] == "Closed":
                exp["closed"].add(u["work_item_id"])
            if st.get("oldValue") in resolved_like and st["newValue"] in open_like:
                exp["reopened"].add(u["work_item_id"])
        if st and u["changed_at"] < end:
            state_at_end[u["work_item_id"]] = st["newValue"]
    backlog = {w for w, s in state_at_end.items() if s not in ("Closed", "Removed")}
    with get_pool().connection() as conn:
        got = daily_metrics(conn, project, date.fromisoformat(day))
    assert set(got.raised) == exp["raised"] and set(got.fixed) == exp["fixed"]
    assert set(got.closed) == exp["closed"] and set(got.reopened) == exp["reopened"]
    assert set(got.backlog) == backlog
