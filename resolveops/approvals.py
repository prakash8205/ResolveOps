"""Human approval boundary: every change to Azure DevOps proposed through ResolveOps is stored here first
and written only after a Manager approves it (four-eyes: nobody approves their own proposal).

The agent never calls this module: it can only *suggest*; a person turns a suggestion into a proposal
and another person approves it. The ADO adapter refuses any write without an approval id
(`AdoRestWorkItemSource._check_write`).
"""
from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from resolveops.errors import ErrorCode, ResolveOpsError
from resolveops.integrations.ado_rest import WRITABLE_FIELDS
from resolveops.observability.logging import get_logger, log_event

log = get_logger(__name__)
SEVERITIES = ["1 - Critical", "2 - High", "3 - Medium", "4 - Low"]
# Fields a proposal may change in this capstone (subset of the adapter's WRITABLE_FIELDS).
PROPOSABLE = {"System.State", "Microsoft.VSTS.Common.Priority", "Microsoft.VSTS.Common.Severity",
              "System.AssignedTo", "System.Tags", "Custom.Blocked"}
assert PROPOSABLE <= WRITABLE_FIELDS


class Proposal(BaseModel):
    work_item_id: int = Field(gt=0)
    kind: Literal["comment", "fields"]
    changes: dict[str, Any] = Field(default_factory=dict)
    comment: str | None = Field(None, max_length=4000)
    reason: str = Field(min_length=3, max_length=1000)
    source: Literal["user", "agent"] = "user"

    @field_validator("changes")
    @classmethod
    def _fields_allowed(cls, v: dict) -> dict:
        bad = set(v) - PROPOSABLE
        if bad:
            raise ValueError(f"fields not allowed: {sorted(bad)}")
        if "Microsoft.VSTS.Common.Priority" in v and v["Microsoft.VSTS.Common.Priority"] not in (1, 2, 3, 4):
            raise ValueError("priority must be 1-4")
        if "Microsoft.VSTS.Common.Severity" in v and v["Microsoft.VSTS.Common.Severity"] not in SEVERITIES:
            raise ValueError(f"severity must be one of {SEVERITIES}")
        if "Custom.Blocked" in v and v["Custom.Blocked"] not in ("Yes", "No"):
            raise ValueError("Custom.Blocked must be Yes or No")
        return v

    @model_validator(mode="after")
    def _shape(self):
        if self.kind == "fields" and not self.changes:
            raise ValueError("a 'fields' proposal needs at least one change")
        if self.kind == "comment" and not (self.comment or "").strip():
            raise ValueError("a 'comment' proposal needs comment text")
        return self


class Decision(BaseModel):
    decision: Literal["approve", "reject"]
    reason: str = Field("", max_length=1000)


def create(conn, *, project: str, rev: int, proposal: Proposal, proposed_by: str) -> dict:
    approval_id = f"APR-{uuid.uuid4().hex[:10]}"
    import json
    row = conn.execute("""insert into resolveops.approvals (approval_id, project, work_item_id, kind, changes, comment,
                                  reason, expected_rev, source, proposed_by)
                          values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning *""",
                       (approval_id, project, proposal.work_item_id, proposal.kind, json.dumps(proposal.changes),
                        proposal.comment, proposal.reason, rev, proposal.source, proposed_by)).fetchone()
    conn.commit()
    log_event(log, "approval_proposed", approval_id=approval_id, work_item_id=proposal.work_item_id,
              kind=proposal.kind, source=proposal.source, proposed_by=proposed_by)
    return dict(row)


def list_for(conn, *, projects: list[str], status: str | None = None, proposed_by: str | None = None) -> list[dict]:
    sql = "select * from resolveops.approvals where project = any(%s)"
    params: list[Any] = [list(projects)]
    if status:
        sql += " and status=%s"
        params.append(status)
    if proposed_by:
        sql += " and proposed_by=%s"
        params.append(proposed_by)
    return [dict(r) for r in conn.execute(sql + " order by proposed_at desc limit 200", params).fetchall()]


def get(conn, approval_id: str) -> dict | None:
    row = conn.execute("select * from resolveops.approvals where approval_id=%s", (approval_id,)).fetchone()
    return dict(row) if row else None


def decide(conn, work_items, *, approval_id: str, decision: Decision, decided_by: str) -> dict:
    """Record the decision; on approve, apply the change to ADO through the approval-gated adapter."""
    row = conn.execute("select * from resolveops.approvals where approval_id=%s for update", (approval_id,)).fetchone()
    if row is None:
        raise ResolveOpsError(f"{approval_id} not found", code=ErrorCode.NOT_FOUND)
    if row["status"] != "pending":
        raise ResolveOpsError(f"{approval_id} is already {row['status']}", code=ErrorCode.CONFLICT)
    if row["proposed_by"] == decided_by:
        raise ResolveOpsError("you cannot approve or reject your own proposal (four-eyes rule)",
                              code=ErrorCode.FORBIDDEN)
    status, applied_rev, error = "rejected", None, None
    if decision.decision == "approve":
        try:
            if row["kind"] == "comment":
                work_items.add_comment(row["project"], row["work_item_id"], row["comment"], approval_id=approval_id)
            else:
                item = work_items.update_fields(row["project"], row["work_item_id"], dict(row["changes"]),
                                                expected_rev=row["expected_rev"], approval_id=approval_id)
                applied_rev = item.rev
            status = "approved"
        except ResolveOpsError as e:          # e.g. CONFLICT: the ticket changed since the proposal was made
            status, error = "failed", f"{e.code.value}: {e.message}"[:500]
    out = conn.execute("""update resolveops.approvals set status=%s, decided_by=%s, decided_at=now(),
                              decision_reason=%s, applied_rev=%s, apply_error=%s
                          where approval_id=%s returning *""",
                       (status, decided_by, decision.reason, applied_rev, error, approval_id)).fetchone()
    conn.commit()
    log_event(log, "approval_decided", approval_id=approval_id, status=status, decided_by=decided_by)
    return dict(out)
