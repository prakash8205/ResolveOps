"""The ONLY way application code talks to a chat model.

Guarantees for every call:
  1. Goes to the configured single endpoint (course Qwen3-8B; Ollama only as a labelled fallback).
  2. Passes through the global RequestGate (1 in flight, <= 60/min).
  3. Fits the 8,192-token window and max_tokens <= 1,024; respects the caller's TokenBudget.
  4. Retries 429/5xx/timeouts with 2/4/8 s backoff, then raises a typed error.
  5. Strips <think> blocks; logs tokens to results/usage_log.csv; emits an OpenTelemetry span.
`chat_json` adds: Pydantic validation -> one repair call -> MalformedModelOutput.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Generic, TypeVar

import httpx
import openai
from openai import OpenAI
from pydantic import BaseModel, ValidationError

from resolveops.config import Settings, get_settings
from resolveops.errors import (ErrorCode, MalformedModelOutput, ResolveOpsError, TokenBudgetExceeded,
                               UpstreamRateLimited, UpstreamUnavailable)
from resolveops.llm.gate import RequestGate
from resolveops.llm.json_utils import extract_json, schema_hint, strip_think
from resolveops.llm.tokens import TokenBudget, estimate_messages
from resolveops.llm.usage import UsageRecord, append_usage
from resolveops.observability.logging import get_logger, log_event
from resolveops.observability.tracing import span

T = TypeVar("T", bound=BaseModel)
log = get_logger(__name__)
MIN_OUTPUT_TOKENS = 32


@dataclass
class ChatResult:
    text: str                    # cleaned answer (think-stripped)
    raw_text: str
    prompt_tokens: int
    completion_tokens: int
    latency_s: float
    model: str
    endpoint: str
    retries: int = 0
    finish_reason: str | None = None
    label: str = ""

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass
class JsonResult(Generic[T]):
    value: T
    calls: list[ChatResult] = field(default_factory=list)
    repaired: bool = False

    @property
    def valid_first_try(self) -> bool:
        return not self.repaired

    @property
    def total_tokens(self) -> int:
        return sum(c.total_tokens for c in self.calls)


class LLMClient:
    def __init__(self, settings: Settings | None = None, *, gate: RequestGate | None = None,
                 sleep: Callable[[float], None] = time.sleep, http_client: httpx.Client | None = None) -> None:
        self.s = settings or get_settings()
        self._sleep = sleep
        self.gate = gate or RequestGate(self.s.llm.lock_file, self.s.llm.min_interval_s)
        if self.s.llm.provider == "course":
            self.model, self.endpoint = self.s.chat.model, "course_endpoint"
            base_url, key = self.s.chat.base_url, self.s.chat.api_key.get_secret_value()
            http = http_client or httpx.Client(verify=str(self.s.chat.ca_cert), timeout=self.s.llm.timeout_s)
        else:
            self.model, self.endpoint = self.s.ollama.model, "ollama_fallback"
            base_url, key = self.s.ollama.base_url, "ollama"
            http = http_client or httpx.Client(timeout=self.s.llm.timeout_s)
            log_event(log, "llm_fallback_active", level=30, model=self.model,
                      note="numbers from this provider must NOT be reported")
        # max_retries=0: we own the retry policy (2/4/8 s) so it is visible and testable
        self._client = OpenAI(base_url=base_url, api_key=key, http_client=http, max_retries=0)

    # ------------------------------------------------------------------ core call
    def chat(self, messages: list[dict], *, label: str = "chat", max_tokens: int | None = None,
             temperature: float | None = None, budget: TokenBudget | None = None,
             response_format: dict | None = None, seed: int | None = None,
             stop: list[str] | None = None) -> ChatResult:
        pol = self.s.llm
        max_tokens = min(max_tokens or pol.default_max_tokens, pol.max_output_tokens)
        prompt_est = estimate_messages(messages)
        room = pol.context_limit - prompt_est - 64
        if room < MIN_OUTPUT_TOKENS:
            raise TokenBudgetExceeded(f"Prompt (~{prompt_est} tokens) leaves no room in the "
                                      f"{pol.context_limit}-token window", details={"prompt_est": prompt_est})
        max_tokens = min(max_tokens, room)
        if budget is not None:
            budget.check(prompt_est + max_tokens)

        kwargs: dict = {"model": self.model, "messages": messages, "max_tokens": max_tokens,
                        "temperature": pol.temperature if temperature is None else temperature}
        if seed is not None:
            kwargs["seed"] = seed
        if stop:
            kwargs["stop"] = stop
        if response_format:
            kwargs["response_format"] = response_format
        if pol.disable_thinking and self.endpoint == "course_endpoint":
            kwargs["extra_body"] = {"chat_template_kwargs": {"enable_thinking": False}}

        with span("llm.chat", kind="LLM", **{"llm.model_name": self.model, "llm.label": label,
                                             "llm.invocation_parameters.max_tokens": max_tokens,
                                             "input.value": messages[-1].get("content", "")}) as sp:
            retries = 0
            while True:
                try:
                    with self.gate.acquire() as waited:
                        t0 = time.perf_counter()
                        resp = self._client.chat.completions.create(**kwargs)
                        latency = time.perf_counter() - t0
                    break
                except (openai.RateLimitError, openai.InternalServerError, openai.APIConnectionError,
                        openai.APITimeoutError) as e:
                    status = getattr(e, "status_code", None)
                    if retries >= len(pol.retry_delays_s):
                        sp.set_attribute("error.type", type(e).__name__)
                        cls = UpstreamRateLimited if status == 429 else UpstreamUnavailable
                        raise cls(f"Chat endpoint failed after {retries} retries ({status or type(e).__name__})",
                                  details={"status": status}) from e
                    delay = pol.retry_delays_s[retries]
                    retries += 1
                    log_event(log, "llm_retry", level=30, status=status, delay_s=delay, attempt=retries, label=label)
                    self._sleep(delay)                     # sleep OUTSIDE the gate so others may proceed
                except openai.APIStatusError as e:         # 400/401/404...: not retryable
                    raise ResolveOpsError(f"Chat endpoint rejected request: HTTP {e.status_code}",
                                          code=ErrorCode.INVALID_REQUEST, details={"status": e.status_code}) from e

            choice = resp.choices[0]
            raw = choice.message.content or ""
            usage = resp.usage
            p_tok = usage.prompt_tokens if usage else prompt_est
            c_tok = usage.completion_tokens if usage else 0
            result = ChatResult(text=strip_think(raw), raw_text=raw, prompt_tokens=p_tok, completion_tokens=c_tok,
                                latency_s=latency, model=self.model, endpoint=self.endpoint, retries=retries,
                                finish_reason=choice.finish_reason, label=label)
            sp.set_attribute("llm.token_count.prompt", p_tok)
            sp.set_attribute("llm.token_count.completion", c_tok)
            sp.set_attribute("llm.latency_s", round(latency, 3))
            sp.set_attribute("llm.gate_wait_s", round(waited, 3))
            sp.set_attribute("output.value", result.text[:4000])

        if budget is not None:
            budget.consume(result.total_tokens)
        append_usage(self.s.obs.usage_log_path, UsageRecord(label, self.model, self.endpoint, p_tok, c_tok))
        log_event(log, "llm_call", label=label, prompt_tokens=p_tok, completion_tokens=c_tok,
                  latency_s=round(latency, 2), retries=retries, finish=choice.finish_reason)
        return result

    # ------------------------------------------------------------- structured call
    def chat_json(self, messages: list[dict], schema: type[T], *, label: str = "chat_json",
                  max_tokens: int | None = None, temperature: float | None = None,
                  budget: TokenBudget | None = None, constrained: bool = False,
                  seed: int | None = None) -> JsonResult[T]:
        """Call the model, validate against `schema`; on failure make ONE repair call, then raise.

        constrained=True asks the server for schema-guided decoding (vLLM `response_format=json_schema`);
        it is optional because support depends on the server version.
        """
        rf = None
        if constrained:
            rf = {"type": "json_schema",
                  "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()}}
        first = self.chat(messages, label=label, max_tokens=max_tokens, temperature=temperature,
                          budget=budget, response_format=rf, seed=seed)
        calls = [first]
        try:
            return JsonResult(self._parse(first.text, schema), calls, repaired=False)
        except (ValueError, ValidationError) as err:
            first_error = _short_error(err)

        repair_msgs = messages + [
            {"role": "assistant", "content": first.text[:3000]},
            {"role": "user", "content": (
                f"Your reply was not valid: {first_error}\n"
                f"Reply again with ONLY a JSON object matching this shape, no prose:\n{schema_hint(schema)}")},
        ]
        try:
            second = self.chat(repair_msgs, label=f"{label}:repair", max_tokens=max_tokens, temperature=0.0,
                               budget=budget, response_format=rf)
        except TokenBudgetExceeded as e:
            raise MalformedModelOutput(f"Invalid JSON and no budget left to repair: {first_error}",
                                       details={"raw": first.text[:2000], "calls": calls}) from e
        calls.append(second)
        try:
            return JsonResult(self._parse(second.text, schema), calls, repaired=True)
        except (ValueError, ValidationError) as err:
            raise MalformedModelOutput(
                f"Model output failed {schema.__name__} validation after one repair: {_short_error(err)}",
                details={"raw_first": first.text[:2000], "raw_repair": second.text[:2000], "calls": calls}) from err

    @staticmethod
    def _parse(text: str, schema: type[T]) -> T:
        return schema.model_validate(extract_json(text))


def _short_error(err: Exception) -> str:
    if isinstance(err, ValidationError):
        parts = [f"{'.'.join(map(str, e['loc'])) or 'root'}: {e['msg']}" for e in err.errors()[:5]]
        return "; ".join(parts)
    return str(err)[:300]


_default: LLMClient | None = None


def get_llm() -> LLMClient:
    """Process-wide client (one gate, one connection pool)."""
    global _default
    if _default is None:
        _default = LLMClient()
    return _default
