"""Typed contracts for the planner and the critic (validated with Pydantic; constrained decoding on)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Task = Literal["triage", "severity", "rca", "fix_draft", "qa_draft", "release_review", "metrics", "general"]


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="ignore")
    tool: Literal["get_ticket", "search_knowledge", "get_metrics"]
    args: dict = Field(default_factory=dict)


class Plan(BaseModel):
    model_config = ConfigDict(extra="ignore")
    task: Task
    work_item_ids: list[int] = Field(default_factory=list)
    tool_calls: list[ToolCall] = Field(default_factory=list, max_length=4)
    reason: str = ""

    @field_validator("tool_calls", mode="after")
    @classmethod
    def _cap(cls, v: list[ToolCall]) -> list[ToolCall]:
        return v[:3]                                            # hard cap: 3 tool calls per query


class CriticVerdict(BaseModel):
    model_config = ConfigDict(extra="ignore")
    verdict: Literal["PASS", "REVISE"]
    reasons: list[str] = Field(default_factory=list, max_length=5)
