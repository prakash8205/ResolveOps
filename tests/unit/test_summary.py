"""Daily summary: numbers written by the model are checked by code; a wrong number -> template text."""
from __future__ import annotations

from dataclasses import dataclass, field

from resolveops.reports.summary import SummaryText, check_numbers, summarise, template_summary

M = {"project": "Alpha", "date": "2026-11-12",
     "counts": {"raised": 4, "fixed": 3, "qa_verified": 2, "closed": 2, "reopened": 1, "backlog": 31, "p1_open": 2,
                "p2_open": 8, "blocked": 5, "sla_breached": 11, "sla_at_risk": 0}}


@dataclass
class _Res:
    value: SummaryText
    calls: list = field(default_factory=list)


class FakeLLM:
    model = "fake-model"

    def __init__(self, text: str) -> None:
        self.text = text

    def chat_json(self, messages, schema, **_):
        return _Res(SummaryText(summary=self.text))


def test_template_uses_only_counts():
    assert check_numbers(template_summary(M), M) == []


def test_correct_model_text_is_kept():
    text = "On 12 Nov 2026 Alpha raised 4 bugs and fixed 3; 1 was reopened. The backlog is 31 with 2 P1 and 5 blocked."
    out = summarise(M, FakeLLM(text))
    assert out["source"] == "llm" and out["text"] == text and out["mismatches"] == []


def test_invented_number_falls_back_to_template():
    out = summarise(M, FakeLLM("Alpha raised 4 bugs, 7 more than yesterday, and the backlog is 31."))
    assert out["source"] == "template" and out["mismatches"] == ["7"]
    assert out["text"] == template_summary(M)


def test_arithmetic_by_the_model_is_rejected():
    # 4 raised - 3 fixed = 1 net, but "net 1" happens to be a count (reopened); "34" is not.
    out = summarise(M, FakeLLM("Backlog grew to 34 after 4 raised and 3 fixed."))
    assert out["source"] == "template" and "34" in out["mismatches"]


def test_model_failure_falls_back_to_template():
    class Broken:
        model = "x"

        def chat_json(self, *a, **k):
            raise RuntimeError("down")
    out = summarise(M, Broken())
    assert out["source"] == "template" and out["error"] == "RuntimeError"
