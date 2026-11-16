"""Helpers that turn a small model's messy text into validated JSON.

Small models often wrap JSON in ```fences```, add a sentence before it, emit <think> blocks,
use trailing commas or single quotes. We clean the common cases deterministically before
spending a token on a repair call.
"""
from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel

_THINK = re.compile(r"<think>.*?(?:</think>|$)", re.S | re.I)
_FENCE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.S)
_TRAILING_COMMA = re.compile(r",\s*([}\]])")


def strip_think(text: str | None) -> str:
    """Remove Qwen3 <think>...</think> reasoning (also an unterminated one cut by max_tokens)."""
    return _THINK.sub("", text or "").strip()


def _balanced_span(text: str) -> str | None:
    """Return the first balanced {...} or [...] substring, respecting strings."""
    start = next((i for i, ch in enumerate(text) if ch in "{["), None)
    if start is None:
        return None
    opener = text[start]
    closer = "}" if opener == "{" else "]"
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


def extract_json(text: str) -> Any:
    """Best-effort parse of the JSON value in a model reply. Raises ValueError if none found."""
    cleaned = strip_think(text)
    candidates: list[str] = []
    fence = _FENCE.search(cleaned)
    if fence:
        candidates.append(fence.group(1).strip())
    candidates.append(cleaned)
    span = _balanced_span(cleaned)
    if span:
        candidates.append(span)
    last_err: Exception | None = None
    for cand in candidates:
        for variant in (cand, _TRAILING_COMMA.sub(r"\1", cand)):
            try:
                return json.loads(variant)
            except json.JSONDecodeError as e:
                last_err = e
    raise ValueError(f"No valid JSON found: {last_err}")


def schema_hint(model: type[BaseModel]) -> str:
    """Compact JSON-schema text for prompts (fewer tokens than the full pydantic schema)."""
    schema = model.model_json_schema()
    defs = schema.get("$defs", {})

    def render(node: dict) -> Any:
        if "$ref" in node:
            return render(defs[node["$ref"].split("/")[-1]])
        if "enum" in node:
            return "|".join(map(str, node["enum"]))
        if "anyOf" in node:
            return " or ".join(str(render(n)) for n in node["anyOf"])
        t = node.get("type")
        if t == "object" and "properties" in node:
            return {k: render(v) for k, v in node["properties"].items()}
        if t == "array":
            return [render(node.get("items", {}))]
        return t or "any"

    return json.dumps(render(schema), separators=(",", ":"))
