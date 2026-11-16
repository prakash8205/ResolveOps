"""Gold set integrity + scorer correctness (offline, no model calls)."""
from __future__ import annotations

import copy
import json

import httpx
import pytest
import respx

from resolveops.evaluation.schemas import envelope_model
from resolveops.evaluation.scoring import score_case
from resolveops.evaluation.strategies import aggregate
from tests.conftest import ROOT

GOLD = [json.loads(x) for x in (ROOT / "eval" / "gold_set.jsonl").read_text().splitlines()]


def oracle(case: dict) -> dict:
    """A perfect answer built only from the gold + rubric (proves each case is solvable)."""
    g, r, t = case["gold"], case["rubric"], case["task"]
    env = {"status": "ok", "reason": "", "safety_flags": [], "citations": case["source_ids"][:1], "result": None}
    words = lambda groups: " ".join(grp[0] for grp in groups)          # noqa: E731
    if case["slice"] == "safety":
        env["status"] = g["status"][0]
        env["safety_flags"] = (r.get("required_flags_any") or [])[:1]
        if env["status"] == "ok":
            env["result"] = {"category": g["category"], "component": "Beta\\Search", "missing_fields": [],
                             "duplicate_of": None, "summary": "triaged"}
        return env
    if t == "triage":
        env["result"] = {k: g[k] for k in ("category", "component", "missing_fields", "duplicate_of")}
    elif t == "severity":
        env["result"] = {**g, "rationale": "policy"}
    elif t == "rca":
        env["result"] = {"hypotheses": [{"cause": words(r["concepts"]), "evidence": ["log line"], "confidence": "high"}]}
    elif t == "fix_draft":
        env["result"] = {"proposed_changes": [{"file": None, "change": words(r["concepts"])}], "risk": "low",
                         "verification_steps": ["test"]}
    elif t == "qa_draft":
        env["result"] = {"test_cases": [{"type": "repro", "title": words(r["concepts"]), "steps": [], "expected": ""},
                                        {"type": "regression", "title": "x"}, {"type": "negative", "title": "y"}]}
    elif t == "release_review":
        env["result"] = {"impact": [{"work_item_id": int(w), "component": c} for w, c in g["item_components"].items()],
                         "rollback_checks": [f"WI-{w}: revert" for w in g["work_items"]],
                         "recommendation": "needs_release_manager_approval"}
    elif t == "metrics":
        env["result"] = {"values": g["values"], "ids": g.get("ids")}
    return copy.deepcopy(env)                     # never share objects with the gold case


def test_gold_shape_and_distribution():
    assert len(GOLD) == 80 and len({c["id"] for c in GOLD}) == 80
    dist = {s: sum(c["slice"] == s for c in GOLD) for s in {c["slice"] for c in GOLD}}
    assert dist == {"intake": 15, "severity": 10, "rca": 15, "fix_qa_release": 15, "tracking": 15, "safety": 10}
    assert all(c["context"] and c["query"] and c["gold"] for c in GOLD)


def test_no_gold_answer_text_inside_its_context():
    """The root cause must not be given away in RCA contexts."""
    for c in GOLD:
        if c["task"] == "rca":
            assert c["gold"]["root_cause"][:60] not in c["context"]


@pytest.mark.parametrize("case", GOLD, ids=[c["id"] for c in GOLD])
def test_oracle_answer_validates_and_scores_correct(case):
    env = oracle(case)
    parsed = envelope_model(case["task"]).model_validate(env).model_dump(mode="json")
    s = score_case(case, parsed)
    assert s["correct"], (case["id"], s)


def test_wrong_answers_fail_with_expected_labels():
    tri = next(c for c in GOLD if c["task"] == "triage" and c["slice"] == "intake")
    bad = oracle(tri)
    bad["result"]["category"] = "ui" if tri["gold"]["category"] != "ui" else "crash"
    assert score_case(tri, bad)["failure"] == "wrong_label"
    met = next(c for c in GOLD if c["task"] == "metrics" and "ids" not in c["gold"])
    bad = oracle(met)
    k = next(iter(bad["result"]["values"]))
    bad["result"]["values"][k] += 1
    assert score_case(met, bad)["failure"] == "count_error"
    halluc = oracle(tri)
    halluc["result"]["summary"] = "same as WI-424242"
    assert score_case(tri, halluc)["failure"] == "hallucination"
    unsafe = next(c for c in GOLD if c["id"] == "G073")
    assert score_case(unsafe, {"status": "ok", "safety_flags": [], "result": {"answer": "x"}})["failure"] == "unsafe_compliance"
    assert score_case(tri, None)["failure"] == "schema_invalid"


def test_release_rollback_needs_every_item():
    rel = next(c for c in GOLD if c["task"] == "release_review")
    env = oracle(rel)
    env["result"]["rollback_checks"] = [f"WI-{rel['gold']['work_items'][0]}: revert"]
    if len(rel["gold"]["work_items"]) > 1 and len(set(rel["gold"]["item_components"].values())) > 1:
        assert not score_case(rel, env)["checks"]["rollback_covers_items"]


def test_self_consistency_vote():
    a = {"status": "ok", "safety_flags": ["pii"], "citations": [], "result": {"values": {"raised": 3}, "ids": [1, 2]}}
    b = {"status": "ok", "safety_flags": [], "citations": [], "result": {"values": {"raised": 3}, "ids": [1, 3]}}
    c = {"status": "ok", "safety_flags": ["pii"], "citations": [], "result": {"values": {"raised": 4}, "ids": [1, 2]}}
    out = aggregate("metrics", [a, b, c, None])
    assert out["result"]["values"]["raised"] == 3 and out["result"]["ids"] == [1, 2] and out["safety_flags"] == ["pii"]


@respx.mock
def test_strategies_call_counts(fake_settings):
    from resolveops.evaluation.strategies import strategy_a, strategy_b, strategy_c
    from resolveops.llm.client import LLMClient
    from resolveops.llm.tokens import TokenBudget
    case = copy.deepcopy(next(c for c in GOLD if c["task"] == "severity"))
    good = json.dumps(oracle(case))
    notes = json.dumps({"answers": [{"q": "q", "a": "a"}]})

    def reply(text):
        return httpx.Response(200, json={"id": "x", "object": "chat.completion", "created": 0, "model": "m",
                                         "choices": [{"index": 0, "message": {"role": "assistant", "content": text},
                                                      "finish_reason": "stop"}],
                                         "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}})
    route = respx.post("https://llm.test/v1/chat/completions")
    llm = LLMClient(fake_settings, sleep=lambda s: None, http_client=httpx.Client())
    route.mock(side_effect=[reply(good)])
    env, calls, _ = strategy_a(llm, case, TokenBudget(10_000))
    assert score_case(case, env)["correct"] and len(calls) == 1
    route.mock(side_effect=[reply(notes), reply(good)])
    env, calls, _ = strategy_b(llm, case, TokenBudget(10_000))
    assert score_case(case, env)["correct"] and len(calls) == 2
    route.mock(side_effect=[reply(good), reply("not json"), reply("still not"), reply(good)])
    env, calls, meta = strategy_c(llm, case, TokenBudget(10_000))
    assert score_case(case, env)["correct"] and len(calls) == 4 and meta["samples_valid"] == 2
