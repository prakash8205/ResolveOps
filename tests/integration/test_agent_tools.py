"""Real agent tools against the test database + isolated mock ADO; checkpointer persistence across turns."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import httpx
import pytest
import respx

from resolveops.agents.tools import Caller, Toolbox
from resolveops.evaluation.context import IST
from tests.conftest import TEST_DSN

pytestmark = pytest.mark.integration
NOW = datetime(2026, 11, 13, 18, 30, tzinfo=IST)


@pytest.fixture(scope="module")
def tb(mock_ado_server, seeded_test_db):
    from devops_mock.seed import Seeder
    from resolveops.config import get_settings
    from resolveops.db import apply_schema, close_pools, get_pool
    from resolveops.integrations.sync import sync_all
    Seeder(log_dir=seeded_test_db["log_dir"], truth_path=seeded_test_db["truth_path"]).run()
    mp = pytest.MonkeyPatch()
    mp.setenv("DATABASE_URL", TEST_DSN)
    mp.setenv("ADO_BASE_URL", mock_ado_server)
    mp.setenv("LOG_DIR", str(seeded_test_db["log_dir"]))
    get_settings.cache_clear()
    apply_schema(TEST_DSN)
    with get_pool(TEST_DSN).connection() as c:
        c.execute("truncate resolveops.bug_events, resolveops.bugs, resolveops.sync_state")
    sync_all(full=True)
    yield Toolbox(now=NOW)
    mp.undo()
    get_settings.cache_clear()
    close_pools()


def _first(project: str, state: str | None = None) -> int:
    from resolveops.db import get_pool
    q = "select work_item_id from resolveops.bugs where project=%s" + (" and state=%s" if state else "") + " order by 1"
    with get_pool().connection() as c:
        return c.execute(q, (project, state) if state else (project,)).fetchone()["work_item_id"]


def test_tools_enforce_project_scope(tb):
    alpha_only = Caller("dev", "developer", ["Alpha"])
    beta_id = _first("Beta")
    r = tb.run("get_ticket", {"work_item_id": beta_id}, alpha_only)
    assert not r.ok and r.error == "FORBIDDEN"
    r = tb.run("get_metrics", {"kind": "daily", "project": "Beta", "date": "2026-11-13"}, alpha_only)
    assert not r.ok and r.error == "FORBIDDEN"
    r = tb.run("get_metrics", {"kind": "sla_item", "work_item_id": beta_id}, alpha_only)
    assert not r.ok and r.error == "FORBIDDEN"
    assert tb.run("get_ticket", {"work_item_id": 999999}, alpha_only).error == "NOT_FOUND"
    assert tb.run("get_metrics", {"kind": "bogus", "project": "Alpha"}, alpha_only).error == "INVALID_REQUEST"
    assert not tb.run("get_ticket", {"work_item_id": 1}, Caller("x", "intruder", ["Alpha"])).ok    # unknown role


def test_get_metrics_matches_deterministic_metrics(tb):
    from resolveops.db import get_pool
    from resolveops.reports.metrics import daily_metrics
    pm = Caller("pm", "project_manager", ["Alpha", "Beta"])
    r = tb.run("get_metrics", {"kind": "daily", "project": "Alpha", "date": "2026-11-12"}, pm)
    with get_pool().connection() as c:
        expected = daily_metrics(c, "Alpha", date(2026, 11, 12)).counts()
    assert r.ok and r.data["values"] == expected
    w = tb.run("get_metrics", {"kind": "window", "project": "Beta", "start": "2026-11-02", "end": "2026-11-06"}, pm)
    assert w.ok and "2026-11-07 00:00 IST" in w.data["window"]
    s = tb.run("get_metrics", {"kind": "sla_item", "work_item_id": _first("Alpha", "Active")}, pm)
    assert s.ok and s.data["sla_status"] in ("ok", "at_risk", "breached") and s.data["owner_team"]


def test_get_ticket_as_of_shows_ticket_as_filed(tb):
    pm = Caller("pm", "project_manager", ["Alpha", "Beta"])
    wid = _first("Alpha", "Closed")
    now = tb.run("get_ticket", {"work_item_id": wid}, pm)
    from resolveops.db import get_pool
    with get_pool().connection() as c:
        created = c.execute("select created_at from resolveops.bugs where work_item_id=%s", (wid,)).fetchone()["created_at"]
    then = tb.run("get_ticket", {"work_item_id": wid, "as_of": (created + timedelta(seconds=1)).isoformat()}, pm)
    assert "State Closed" in now.data["ticket"] and "State New" in then.data["ticket"]
    assert "Assigned to -" in then.data["ticket"]


def test_search_knowledge_returns_citations(tb):
    r = tb.run("search_knowledge", {"query": "card payments 504 gateway timeout connection pool"},
               Caller("dev", "developer", ["Alpha"]))
    if not r.ok and "no chunks" in r.message:
        pytest.skip("knowledge base not ingested in this database")
    assert r.ok and r.citations and r.citations[0].startswith("DOC-")


@respx.mock
def test_state_persists_across_turns_with_postgres_checkpointer(fake_settings):
    from resolveops.agents.graph import Agent, postgres_checkpointer
    from resolveops.llm.client import LLMClient
    from tests.unit.test_agent import FakeToolbox, env, plan, reply
    respx.post("https://llm.test/v1/chat/completions").mock(side_effect=[
        reply(plan("general")), reply(env(result={"answer": "first"})),
        reply(plan("general")), reply(env(result={"answer": "second"}))])
    llm = LLMClient(fake_settings, sleep=lambda s: None, http_client=httpx.Client())
    agent = Agent(llm=llm, toolbox=FakeToolbox(), checkpointer=postgres_checkpointer(TEST_DSN))
    caller = Caller("pm", "project_manager", ["Alpha"])
    agent.run("What can you do?", caller, now=NOW, thread_id="persist-test-1")
    agent.run("And what about follow-ups?", caller, now=NOW, thread_id="persist-test-1")
    state = agent.graph.get_state({"configurable": {"thread_id": "persist-test-1"}}).values
    assert [h["query"] for h in state["history"]][-2:] == ["What can you do?", "And what about follow-ups?"]
    second_planner_prompt = json.loads(respx.calls[2].request.content)["messages"][-1]["content"]
    assert "What can you do?" in second_planner_prompt          # turn 2 sees turn 1
