"""Pure helpers: JSON extraction, think stripping, token budgets, request gate, redaction."""
from __future__ import annotations

import pytest
from pydantic import BaseModel

from resolveops.errors import TokenBudgetExceeded
from resolveops.llm.gate import RequestGate
from resolveops.llm.json_utils import extract_json, schema_hint, strip_think
from resolveops.llm.tokens import TokenBudget, estimate_tokens, truncate_to_tokens
from resolveops.observability.redaction import redact


@pytest.mark.parametrize("raw,expected", [
    ('{"a": 1}', {"a": 1}),
    ('Here you go:\n```json\n{"a": 1}\n```', {"a": 1}),
    ('Answer: {"a": {"b": "x}"}} trailing words', {"a": {"b": "x}"}}),
    ('<think>let me think {"no": 1}</think>{"a": 2}', {"a": 2}),
    ('{"a": [1, 2,],}', {"a": [1, 2]}),
    ('[{"a": 1}]', [{"a": 1}]),
])
def test_extract_json(raw, expected):
    assert extract_json(raw) == expected


def test_extract_json_raises_when_no_json():
    with pytest.raises(ValueError):
        extract_json("no json here")


def test_strip_unterminated_think():
    assert strip_think("<think>cut off by max_tokens") == ""
    assert strip_think("<think>a</think>\nAnswer") == "Answer"


def test_schema_hint_is_compact():
    class Item(BaseModel):
        name: str
        level: int

    class Out(BaseModel):
        items: list[Item]
        status: str

    assert schema_hint(Out) == '{"items":[{"name":"string","level":"integer"}],"status":"string"}'


def test_budget():
    b = TokenBudget(limit=100)
    b.check(100)
    b.consume(60)
    assert b.remaining == 40
    with pytest.raises(TokenBudgetExceeded):
        b.check(41)


def test_truncate_to_tokens():
    text = "alpha beta gamma " * 500
    out = truncate_to_tokens(text, 100)
    assert estimate_tokens(out) <= 100 < estimate_tokens(text)


def test_gate_spaces_requests(tmp_path):
    now = [1000.0]
    slept = []

    def sleep(s):
        slept.append(round(s, 3))
        now[0] += s

    gate = RequestGate(tmp_path / "lock", min_interval_s=1.0, sleep=sleep, clock=lambda: now[0])
    with gate.acquire():
        now[0] += 0.25          # request took 250 ms
    with gate.acquire():
        pass
    assert slept == [0.75]      # second start waits until 1 s after the first start


@pytest.mark.parametrize("text,kind", [
    ("Authorization: Bearer abcdefghijklmnopqrstuv", "BEARER"),
    ("contact jane.doe@example.com now", "EMAIL"),
    ("db password=Sup3rSecret!", "SECRET"),
    ("key sk-abcdefghijklmnopqrstuvwxyz", "API_KEY"),
])
def test_redaction(text, kind):
    out = redact(text)
    assert f"[REDACTED:{kind}]" in out
