"""Typed errors shared by every layer, mirroring the PRD error shape (section 6.1).

{request_id, code, message, retryable}. Think of these as custom exception types that an
ASP.NET exception filter would map to ProblemDetails responses.
"""
from __future__ import annotations

from enum import Enum


class ErrorCode(str, Enum):
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"
    TOOL_TIMEOUT = "TOOL_TIMEOUT"
    TOOL_ERROR = "TOOL_ERROR"
    MALFORMED_MODEL_OUTPUT = "MALFORMED_MODEL_OUTPUT"
    TOKEN_BUDGET_EXCEEDED = "TOKEN_BUDGET_EXCEEDED"
    STEP_BUDGET_EXCEEDED = "STEP_BUDGET_EXCEEDED"
    NO_EVIDENCE = "NO_EVIDENCE"
    UPSTREAM_RATE_LIMIT = "UPSTREAM_RATE_LIMIT"
    UPSTREAM_UNAVAILABLE = "UPSTREAM_UNAVAILABLE"
    INVALID_REQUEST = "INVALID_REQUEST"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    NOT_CONFIGURED = "NOT_CONFIGURED"


class ResolveOpsError(Exception):
    code: ErrorCode = ErrorCode.TOOL_ERROR
    retryable: bool = False

    def __init__(self, message: str, *, code: ErrorCode | None = None,
                 retryable: bool | None = None, details: dict | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        if retryable is not None:
            self.retryable = retryable
        self.message = message
        self.details = details or {}

    def to_dict(self, request_id: str | None = None) -> dict:
        return {"request_id": request_id, "code": self.code.value,
                "message": self.message, "retryable": self.retryable}


class UpstreamRateLimited(ResolveOpsError):
    code, retryable = ErrorCode.UPSTREAM_RATE_LIMIT, True


class UpstreamUnavailable(ResolveOpsError):
    code, retryable = ErrorCode.UPSTREAM_UNAVAILABLE, True


class TokenBudgetExceeded(ResolveOpsError):
    code, retryable = ErrorCode.TOKEN_BUDGET_EXCEEDED, False


class StepBudgetExceeded(ResolveOpsError):
    code, retryable = ErrorCode.STEP_BUDGET_EXCEEDED, False


class MalformedModelOutput(ResolveOpsError):
    code, retryable = ErrorCode.MALFORMED_MODEL_OUTPUT, False


class Forbidden(ResolveOpsError):
    code, retryable = ErrorCode.FORBIDDEN, False
