"""Token ledger: one CSV row per model call in results/usage_log.csv (shared group key accounting)."""
from __future__ import annotations

import csv
import fcntl
import os
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

HEADER = ["timestamp", "run_id", "label", "model", "endpoint",
          "prompt_tokens", "completion_tokens", "total_tokens", "calls"]

# The current run id, set by experiment scripts: `with usage_run("baseline_A"):` (like an ambient scope)
_current_run: ContextVar[str] = ContextVar("resolveops_run_id", default="adhoc")


def current_run_id() -> str:
    return os.getenv("RESOLVEOPS_RUN_ID") or _current_run.get()


class usage_run:
    """Context manager tagging every LLM call inside it with a run id."""

    def __init__(self, run_id: str) -> None:
        self.run_id, self._token = run_id, None

    def __enter__(self) -> str:
        self._token = _current_run.set(self.run_id)
        return self.run_id

    def __exit__(self, *exc) -> None:
        _current_run.reset(self._token)


@dataclass
class UsageRecord:
    label: str
    model: str
    endpoint: str
    prompt_tokens: int
    completion_tokens: int


def append_usage(path: Path, rec: UsageRecord, run_id: str | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", newline="") as f:
        fcntl.flock(f, fcntl.LOCK_EX)           # several processes may log at once
        try:
            if f.tell() == 0:
                csv.writer(f).writerow(HEADER)
            csv.writer(f).writerow([
                datetime.now().isoformat(timespec="seconds"), run_id or current_run_id(), rec.label,
                rec.model, rec.endpoint, rec.prompt_tokens, rec.completion_tokens,
                rec.prompt_tokens + rec.completion_tokens, 1,
            ])
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)
