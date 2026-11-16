"""LogSource implementations. Every line is SANITISED (secrets/PII redacted) before it leaves the adapter.

mock          : data/mock_logs/<project>/<work_item_id>.log written by the mock seed
azure_monitor : stub - documented in docs/SWITCH_TO_REAL_SYSTEMS.md (Log Analytics KQL via azure-monitor-query)
"""
from __future__ import annotations

import re
from pathlib import Path

from resolveops.errors import ErrorCode, ResolveOpsError
from resolveops.integrations.base import LogLine
from resolveops.observability.redaction import redact

_LINE = re.compile(r"^(\S+)\s+(INFO|WARN|ERROR|DEBUG)\s+\[([^\]]+)\]\s+(.*)$")


def _parse(line: str) -> LogLine | None:
    m = _LINE.match(line.strip())
    if not m:
        return None
    return LogLine(timestamp=m.group(1), level=m.group(2), source=m.group(3), message=redact(m.group(4)))


class MockLogSource:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def get_logs(self, project: str, work_item_id: int, max_lines: int = 200) -> list[LogLine]:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", project):
            raise ResolveOpsError("Invalid project", code=ErrorCode.INVALID_REQUEST)
        path = self.root / project / f"{int(work_item_id)}.log"
        if not path.exists():
            return []
        lines = [x for x in (_parse(raw) for raw in path.read_text().splitlines()) if x]
        return lines[:max_lines]

    def search(self, project: str, text: str, limit: int = 50) -> list[LogLine]:
        out: list[LogLine] = []
        folder = self.root / project
        if not folder.exists():
            return out
        for path in sorted(folder.glob("*.log")):
            for raw in path.read_text().splitlines():
                if text.lower() in raw.lower():
                    parsed = _parse(raw)
                    if parsed:
                        out.append(parsed)
                        if len(out) >= limit:
                            return out
        return out


class AzureMonitorLogSource:
    """Stub for later: query Log Analytics with KQL (azure-monitor-query + DefaultAzureCredential)."""

    def __init__(self, *_args, **_kwargs) -> None:
        raise ResolveOpsError("LOG_MODE=azure_monitor is not implemented yet - see docs/SWITCH_TO_REAL_SYSTEMS.md",
                              code=ErrorCode.NOT_CONFIGURED)
