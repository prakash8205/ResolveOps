"""CodeRepoSource implementations.

mock : reads hand-written, synthetic source files under data/mock_repo/<component>/ (read-only)
git  : reads a LOCAL clone (GIT_REPO_PATH) read-only. Remote APIs (Azure Repos/GitHub) are a later
       extension; the agent only ever needs read access to authorised paths.
"""
from __future__ import annotations

from pathlib import Path

from resolveops.errors import ErrorCode, ResolveOpsError
from resolveops.integrations.base import CodeFile
from resolveops.observability.redaction import redact

ALLOWED_SUFFIXES = {".py", ".cs", ".java", ".ts", ".js", ".sql", ".yaml", ".yml", ".json", ".md", ".kt", ".cfg"}


class LocalFolderCodeRepo:
    """Shared by mock and git modes: both are a folder on disk; git mode adds no write capability."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        if not self.root.exists():
            raise ResolveOpsError(f"Code repository path not found: {self.root}", code=ErrorCode.NOT_CONFIGURED)

    def _safe(self, rel: str) -> Path:
        p = (self.root / rel).resolve()
        if self.root not in p.parents and p != self.root:          # block ../ path traversal
            raise ResolveOpsError("Path outside repository", code=ErrorCode.FORBIDDEN)
        if any(part.startswith(".") for part in p.relative_to(self.root).parts):
            raise ResolveOpsError("Hidden files are not readable", code=ErrorCode.FORBIDDEN)
        return p

    def list_files(self, component: str | None = None) -> list[str]:
        base = self._safe(component) if component else self.root
        if not base.exists():
            return []
        return sorted(str(p.relative_to(self.root)) for p in base.rglob("*")
                      if p.is_file() and p.suffix in ALLOWED_SUFFIXES
                      and not any(x.startswith(".") for x in p.relative_to(self.root).parts))

    def read_file(self, path: str, max_chars: int = 6000) -> CodeFile:
        p = self._safe(path)
        if not p.is_file() or p.suffix not in ALLOWED_SUFFIXES:
            raise ResolveOpsError(f"File not found: {path}", code=ErrorCode.NOT_FOUND)
        text = redact(p.read_text(errors="replace")[:max_chars], keep_ips=True)
        return CodeFile(path=path, content=text, component=Path(path).parts[0] if Path(path).parts else None)

    def search(self, text: str, limit: int = 10) -> list[tuple[str, int, str]]:
        hits: list[tuple[str, int, str]] = []
        needle = text.lower()
        for rel in self.list_files():
            for i, line in enumerate(self._safe(rel).read_text(errors="replace").splitlines(), 1):
                if needle in line.lower():
                    hits.append((rel, i, redact(line.strip(), keep_ips=True)[:200]))
                    if len(hits) >= limit:
                        return hits
        return hits
