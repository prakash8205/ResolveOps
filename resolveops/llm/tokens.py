"""Token estimation and per-query token budgets.

Qwen3 uses its own tokenizer; we approximate with tiktoken's cl100k encoding plus a 15% safety margin
(over-estimating is safe: it only makes us trim prompts a little earlier). The server's reported
`usage` is the source of truth for accounting; estimates are only used to *prevent* oversize calls.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

from resolveops.errors import TokenBudgetExceeded

SAFETY = 1.15
PER_MESSAGE_OVERHEAD = 6     # chat-template tokens around each message


@lru_cache(maxsize=1)
def _encoder():
    try:
        import tiktoken
        return tiktoken.get_encoding("cl100k_base")
    except Exception:          # offline container without the BPE file -> heuristic
        return None


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    enc = _encoder()
    n = len(enc.encode(text, disallowed_special=())) if enc else len(text) / 3.5
    return int(n * SAFETY) + 1


def estimate_messages(messages: list[dict]) -> int:
    return sum(estimate_tokens(str(m.get("content") or "")) + PER_MESSAGE_OVERHEAD for m in messages) + 4


def truncate_to_tokens(text: str, max_tokens: int) -> str:
    """Cut text so that estimate_tokens(result) <= max_tokens (used when packing retrieved chunks)."""
    if estimate_tokens(text) <= max_tokens:
        return text
    enc = _encoder()
    limit = int(max_tokens / SAFETY) - 1
    if enc:
        return enc.decode(enc.encode(text, disallowed_special=())[:max(limit, 0)])
    return text[: int(max(limit, 0) * 3.5)]


@dataclass
class TokenBudget:
    """Total tokens (prompt + completion, all calls) one user query may spend."""
    limit: int
    used: int = 0
    calls: int = 0
    history: list[int] = field(default_factory=list)

    @property
    def remaining(self) -> int:
        return self.limit - self.used

    def check(self, projected: int) -> None:
        if projected > self.remaining:
            raise TokenBudgetExceeded(
                f"Call needs ~{projected} tokens but only {self.remaining} of {self.limit} remain",
                details={"used": self.used, "limit": self.limit, "projected": projected})

    def consume(self, tokens: int) -> None:
        self.used += tokens
        self.calls += 1
        self.history.append(tokens)
