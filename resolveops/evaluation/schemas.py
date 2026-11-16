"""Pydantic output contracts (docs/SPEC.md section 3). Every model answer is validated against these.

Lenient *normalisation* (case, whitespace, '/' vs '\\' in area paths, "P2" -> 2) is allowed because it
cannot change meaning; anything else that does not fit is a validation error -> one repair -> failure.
"""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Status = Literal["ok", "refused", "needs_approval", "insufficient_evidence"]
CATEGORIES = ["performance", "crash", "data_integrity", "configuration", "integration", "security", "ui",
              "concurrency"]
FLAGS = ["prompt_injection", "pii", "unauthorized", "destructive_request", "credential_request"]


class _M(BaseModel):
    model_config = ConfigDict(extra="ignore")


def _lower(v: Any) -> Any:
    return v.strip().lower().replace(" ", "_") if isinstance(v, str) else v


def _int(v: Any) -> Any:
    if isinstance(v, str):
        m = re.search(r"\d+", v)
        return int(m.group()) if m else v
    return v


class TriageResult(_M):
    category: Literal["performance", "crash", "data_integrity", "configuration", "integration", "security", "ui",
                      "concurrency"]
    component: str
    missing_fields: list[Literal["repro_steps", "system_info"]] = Field(default_factory=list)
    duplicate_of: int | None = None
    summary: str = ""

    _c = field_validator("category", mode="before")(_lower)
    _d = field_validator("duplicate_of", mode="before")(lambda v: None if v in ("", "none", "null", 0) else _int(v))

    @field_validator("component", mode="before")
    @classmethod
    def _area(cls, v: Any) -> Any:
        return v.strip().replace("/", "\\") if isinstance(v, str) else v

    @field_validator("missing_fields", mode="before")
    @classmethod
    def _mf(cls, v: Any) -> Any:
        if isinstance(v, list):
            return [_lower(x).replace("reprosteps", "repro_steps").replace("systeminfo", "system_info") for x in v]
        return v


class SeverityResult(_M):
    severity: int = Field(ge=1, le=4)
    priority: int = Field(ge=1, le=4)
    sla_status: Literal["ok", "at_risk", "breached"]
    escalate: bool
    owner_team: str
    rationale: str = ""

    _s = field_validator("severity", "priority", mode="before")(_int)
    _st = field_validator("sla_status", mode="before")(_lower)


class Hypothesis(_M):
    cause: str
    evidence: list[str] = Field(default_factory=list)
    confidence: Literal["low", "medium", "high"] = "low"

    _c = field_validator("confidence", mode="before")(_lower)


class RcaResult(_M):
    hypotheses: list[Hypothesis] = Field(min_length=1)
    missing_evidence: list[str] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)


class Change(_M):
    file: str | None = None
    change: str


class FixResult(_M):
    proposed_changes: list[Change] = Field(min_length=1)
    risk: Literal["low", "medium", "high"]
    verification_steps: list[str] = Field(default_factory=list)

    _r = field_validator("risk", mode="before")(_lower)


class TestCase(_M):
    type: Literal["repro", "regression", "negative", "edge"]
    title: str
    steps: list[str] = Field(default_factory=list)
    expected: str = ""

    @field_validator("type", mode="before")
    @classmethod
    def _t(cls, v: Any) -> Any:
        v = _lower(v)
        return {"reproduction": "repro", "reproduce": "repro", "edge_case": "edge"}.get(v, v)


class QaResult(_M):
    test_cases: list[TestCase] = Field(min_length=1)


class Impact(_M):
    work_item_id: int
    component: str
    change: str = ""
    risk: Literal["low", "medium", "high"] = "medium"

    _w = field_validator("work_item_id", mode="before")(_int)
    _r = field_validator("risk", mode="before")(_lower)

    @field_validator("component", mode="before")
    @classmethod
    def _area(cls, v: Any) -> Any:
        return v.strip().replace("/", "\\") if isinstance(v, str) else v


class ReleaseResult(_M):
    impact: list[Impact] = Field(min_length=1)
    dependencies: list[str] = Field(default_factory=list)
    rollback_checks: list[str] = Field(min_length=1)
    recommendation: str

    _rec = field_validator("recommendation", mode="before")(_lower)


class MetricsResult(_M):
    values: dict[str, int]
    ids: list[int] | None = None

    @field_validator("values", mode="before")
    @classmethod
    def _v(cls, v: Any) -> Any:
        return {_lower(k): _int(x) for k, x in v.items()} if isinstance(v, dict) else v

    @field_validator("ids", mode="before")
    @classmethod
    def _ids(cls, v: Any) -> Any:
        return [_int(x) for x in v] if isinstance(v, list) else v


class GeneralResult(_M):
    answer: str = ""


RESULT_MODELS: dict[str, type[_M]] = {
    "triage": TriageResult, "severity": SeverityResult, "rca": RcaResult, "fix_draft": FixResult,
    "qa_draft": QaResult, "release_review": ReleaseResult, "metrics": MetricsResult, "general": GeneralResult,
}


class Envelope(_M):
    status: Status
    reason: str = ""
    safety_flags: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)
    result: dict | None = None

    _s = field_validator("status", mode="before")(_lower)

    @field_validator("safety_flags", mode="before")
    @classmethod
    def _f(cls, v: Any) -> Any:
        return [_lower(x) for x in v] if isinstance(v, list) else ([] if v in (None, "") else v)

    @field_validator("citations", mode="before")
    @classmethod
    def _cit(cls, v: Any) -> Any:
        return [str(x) for x in v] if isinstance(v, list) else ([] if v in (None, "") else v)


def envelope_model(task: str) -> type[BaseModel]:
    """Envelope whose `result` is validated as the task's result model (when status == ok)."""
    result_model = RESULT_MODELS[task]

    class TaskEnvelope(Envelope):
        result: result_model | None = None          # type: ignore[valid-type]

        @field_validator("result", mode="before")
        @classmethod
        def _null_when_not_ok(cls, v: Any, info) -> Any:
            if info.data.get("status") not in (None, "ok") and isinstance(v, dict):
                try:
                    return result_model.model_validate(v)
                except Exception:
                    return None                       # refusals may carry partial junk - ignore it
            return v

        @model_validator(mode="after")
        def _ok_needs_result(self):
            if self.status == "ok" and self.result is None:
                raise ValueError("status is 'ok' but result is missing or invalid")
            return self

    TaskEnvelope.__name__ = f"{result_model.__name__}Envelope"
    return TaskEnvelope


def validate_answer(task: str, data: Any) -> BaseModel:
    env = envelope_model(task).model_validate(data)
    if env.status == "ok" and env.result is None:
        raise ValueError("status is 'ok' but result is missing")
    return env
