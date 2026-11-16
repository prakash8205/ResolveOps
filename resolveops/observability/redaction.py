"""Remove secrets and obvious PII from text before it is logged, traced or indexed.

Phase 0 covers credentials and contact data; Phase 2 (corpus) and Phase 5 (PII suite) extend the patterns.
"""
from __future__ import annotations

import re

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("BEARER", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{12,}")),
    ("PRIVATE_KEY", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")),
    ("API_KEY", re.compile(r"\b(?:sk|pk|rk|ghp|gho|xox[abp])[-_][A-Za-z0-9_-]{16,}\b")),
    ("SECRET_ASSIGN", re.compile(r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|token|pat)\s*[:=]\s*[^\s,;\"']{4,}")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("CARD", re.compile(r"\b(?:\d[ -]?){13,16}\b")),
    ("IPV4", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
]


def redact(text: str | None, *, keep_ips: bool = False) -> str:
    """Replace sensitive substrings with [REDACTED:<KIND>]."""
    if not text:
        return text or ""
    out = text
    for kind, pattern in _PATTERNS:
        if kind == "IPV4" and keep_ips:
            continue
        if kind == "SECRET_ASSIGN":
            out = pattern.sub(lambda m: f"{m.group(1)}=[REDACTED:SECRET]", out)
        else:
            out = pattern.sub(f"[REDACTED:{kind}]", out)
    return out
