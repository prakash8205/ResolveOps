"""LLM client behaviour against a fake endpoint (respx). Spends zero real tokens."""
from __future__ import annotations

import csv
import json

import httpx
import pytest
import respx
from pydantic import BaseModel

from resolveops.errors import (ErrorCode, MalformedModelOutput, ResolveOpsError, TokenBudgetExceeded,
                               UpstreamRateLimited)
from resolveops.llm.client import LLMClient
from resolveops.llm.tokens import TokenBudget

URL = "https://llm.test/v1/chat/completions"


def completion(content: str, p: int = 10, c: int = 5) -> httpx.Response:
    return httpx.Response(200, json={
        "id": "x", "object": "chat.completion", "created": 0, "model": "Qwen/Qwen3-8B",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": p, "completion_tokens": c, "total_tokens": p + c}})


class Triage(BaseModel):
    component: str
    priority: int


@pytest.fixture
def sleeps():
    return []


@pytest.fixture
def llm(fake_settings, sleeps):
    return LLMClient(fake_settings, sleep=sleeps.append, http_client=httpx.Client())


MSG = [{"role": "user", "content": "hi"}]


@respx.mock
def test_success_strips_think_logs_usage_and_disables_thinking(llm, fake_settings):
    route = respx.post(URL).mock(return_value=completion("<think>hmm</think>Hello", 12, 3))
    r = llm.chat(MSG, label="unit")
    assert r.text == "Hello" and r.total_tokens == 15 and r.retries == 0
    body = json.loads(route.calls[0].request.content)
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["model"] == "Qwen/Qwen3-8B"
    rows = list(csv.DictReader(fake_settings.obs.usage_log_path.open()))
    assert rows[-1]["label"] == "unit" and rows[-1]["total_tokens"] == "15"
    assert rows[-1]["endpoint"] == "course_endpoint"


@respx.mock
def test_max_tokens_clamped_to_1024(llm):
    route = respx.post(URL).mock(return_value=completion("ok"))
    llm.chat(MSG, max_tokens=5000)
    assert json.loads(route.calls[0].request.content)["max_tokens"] == 1024


@respx.mock
def test_retries_429_with_backoff_then_succeeds(llm, sleeps):
    respx.post(URL).mock(side_effect=[httpx.Response(429), httpx.Response(503), completion("ok")])
    r = llm.chat(MSG)
    assert r.text == "ok" and r.retries == 2
    assert sleeps == [2.0, 4.0]


@respx.mock
def test_gives_up_after_three_retries_with_typed_error(llm, sleeps):
    route = respx.post(URL).mock(return_value=httpx.Response(429))
    with pytest.raises(UpstreamRateLimited) as ei:
        llm.chat(MSG)
    assert sleeps == [2.0, 4.0, 8.0] and route.call_count == 4
    assert ei.value.code == ErrorCode.UPSTREAM_RATE_LIMIT and ei.value.retryable


@respx.mock
def test_bad_request_is_not_retried(llm, sleeps):
    route = respx.post(URL).mock(return_value=httpx.Response(400, json={"error": "bad"}))
    with pytest.raises(ResolveOpsError) as ei:
        llm.chat(MSG)
    assert ei.value.code == ErrorCode.INVALID_REQUEST and route.call_count == 1 and sleeps == []


@respx.mock
def test_oversize_prompt_rejected_before_any_call(llm):
    route = respx.post(URL).mock(return_value=completion("x"))
    with pytest.raises(TokenBudgetExceeded):
        llm.chat([{"role": "user", "content": "word " * 9000}])
    assert route.call_count == 0


@respx.mock
def test_query_budget_enforced_and_consumed(llm):
    respx.post(URL).mock(return_value=completion("ok", 40, 10))
    budget = TokenBudget(limit=700)
    llm.chat(MSG, max_tokens=100, budget=budget)
    assert budget.used == 50 and budget.calls == 1
    with pytest.raises(TokenBudgetExceeded):
        llm.chat(MSG, max_tokens=1000, budget=budget)


@respx.mock
def test_chat_json_valid_first_try(llm):
    respx.post(URL).mock(return_value=completion('Sure! ```json\n{"component": "payments", "priority": 2}\n```'))
    res = llm.chat_json(MSG, Triage)
    assert res.value == Triage(component="payments", priority=2) and res.valid_first_try and len(res.calls) == 1


@respx.mock
def test_chat_json_repairs_once(llm):
    route = respx.post(URL).mock(side_effect=[completion('{"component": "payments"}'),
                                              completion('{"component": "payments", "priority": 1}')])
    res = llm.chat_json(MSG, Triage)
    assert res.repaired and res.value.priority == 1 and len(res.calls) == 2
    repair_prompt = json.loads(route.calls[1].request.content)["messages"][-1]["content"]
    assert "priority" in repair_prompt and "not valid" in repair_prompt


@respx.mock
def test_chat_json_typed_failure_after_repair(llm):
    respx.post(URL).mock(side_effect=[completion("I think it is payments"), completion("still prose")])
    with pytest.raises(MalformedModelOutput) as ei:
        llm.chat_json(MSG, Triage)
    assert ei.value.code == ErrorCode.MALFORMED_MODEL_OUTPUT and "raw_repair" in ei.value.details


@respx.mock
def test_constrained_mode_sends_json_schema(llm):
    route = respx.post(URL).mock(return_value=completion('{"component": "auth", "priority": 3}'))
    llm.chat_json(MSG, Triage, constrained=True)
    rf = json.loads(route.calls[0].request.content)["response_format"]
    assert rf["type"] == "json_schema" and rf["json_schema"]["schema"]["required"] == ["component", "priority"]
