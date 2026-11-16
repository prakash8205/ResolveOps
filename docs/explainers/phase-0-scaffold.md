# Phase 0 — Scaffold and core clients

## 1. What we built
We laid the foundation every later phase stands on: a folder structure, a typed configuration loader, and two "gateway" clients — one for the chat model, one for embeddings — that enforce the course's limits automatically. Every model call now goes through one door that queues requests, retries politely, refuses oversize prompts, validates JSON, logs tokens to a CSV and emits a trace. **Analogy:** an Azure API Management policy in front of a fragile backend — rate-limit, retry, validate-content, log-to-eventhub — but in-process, on the caller's side.

## 2. Why it is needed
- **Track B constraints become code, not discipline.** 1 in-flight request per shared key, 60 RPM, 8,192-token window, 1,024 output tokens. If each developer hand-rolled calls, one forgotten retry or a parallel loop would 429 the whole team.
- **"Constrained decoding, JSON schema validation and retry logic are the core engineering content of this track"** (brief). `chat_json` is exactly that.
- **Honest numbers.** Every call is logged with model and endpoint, so every reported token/cost number traces to `results/usage_log.csv`.
- **Observability** (brief §V) starts here: each call is a span in Phoenix.
Without this: random 429s, JSON parse crashes, silent budget blow-ups, unreportable costs.

## 3. How it works
```mermaid
sequenceDiagram
  participant Caller as Agent / eval code
  participant C as LLMClient.chat_json
  participant G as RequestGate
  participant Q as Course API (Qwen3-8B)
  participant L as usage_log.csv + Phoenix
  Caller->>C: messages, schema, budget
  C->>C: estimate tokens, clamp max_tokens, budget.check
  C->>G: acquire (thread lock + file lock + 1 s spacing)
  G-->>C: ok
  C->>Q: POST /chat/completions (enable_thinking=false)
  alt 429 / 5xx / timeout
    Q-->>C: error
    C->>C: release gate, sleep 2 s / 4 s / 8 s, retry
  end
  Q-->>C: text + usage
  C->>L: append tokens, set span attributes
  C->>C: strip <think>, extract JSON, Pydantic validate
  alt invalid
    C->>Q: ONE repair call ("your reply was invalid: <error>, shape: <hint>")
    C->>C: validate again, else raise MalformedModelOutput
  end
  C-->>Caller: JsonResult(value, calls, repaired)
```

## 4. Key files
**`resolveops/llm/client.py`** — the only way to reach the model.
| Line | Meaning |
|---|---|
| `max_tokens = min(max_tokens or pol.default_max_tokens, pol.max_output_tokens)` | Never ask for more than 1,024 output tokens (server would 400). |
| `room = pol.context_limit - prompt_est - 64` | How much of the 8,192 window is left after our prompt; 64 tokens of slack for template overhead. |
| `if room < MIN_OUTPUT_TOKENS: raise TokenBudgetExceeded` | Fail fast **before** spending anything if the prompt alone is too big. |
| `budget.check(prompt_est + max_tokens)` | Per-query budget (default 12,000 tokens across all calls of one user query). |
| `kwargs["extra_body"] = {"chat_template_kwargs": {"enable_thinking": False}}` | Turn off Qwen3 reasoning (server already appears to have it off — D-007). |
| `with self.gate.acquire() as waited:` | Wait our turn: one request at a time, ≥1 s apart. |
| `except (openai.RateLimitError, openai.InternalServerError, ...)` | Only *transient* errors are retried; 400/401 are bugs and fail immediately. |
| `self._sleep(delay)  # sleep OUTSIDE the gate` | While we back off, other callers can use the slot. |
| `append_usage(...)` | Ledger row: timestamp, run id, label, model, endpoint, tokens. |
| `rf = {"type": "json_schema", ...}` | Optional **constrained decoding**: the server (vLLM) only allows tokens that keep the output valid against the schema. |
| `repair_msgs = messages + [assistant: bad output, user: error + schema_hint]` | The single repair attempt shows the model its own mistake and the exact expected shape. |
| `raise MalformedModelOutput(...)` | Typed failure; callers (critic, API) handle it rather than crash. |

**`resolveops/llm/gate.py`** — `threading.Lock` (threads in one process) + `fcntl.flock` on `data/.llm_request.lock` (separate processes) + last-start timestamp in that file (≥1 s spacing).
**`resolveops/llm/json_utils.py`** — `strip_think` (also removes a `<think>` cut off by max_tokens), `extract_json` (tries fenced block → whole text → first balanced `{…}`; fixes trailing commas), `schema_hint` (compact shape like `{"component":"string","priority":"integer"}` — ~5× fewer tokens than full JSON Schema).
**`resolveops/llm/tokens.py`** — `estimate_tokens` (tiktoken × 1.15 safety), `TokenBudget`, `truncate_to_tokens` (used later to pack retrieved chunks).
**`resolveops/embeddings/client.py`** — batches ≤16, retries, SQLite cache keyed by `sha256(model + text)`, bge query prefix for queries.
**`resolveops/config.py`** — typed groups (`ChatSettings`, `LLMPolicy`, `AgentPolicy`, …); `SecretStr` hides keys; `Field(10, le=10)` makes it impossible to configure more than 10 graph steps.
**`resolveops/observability/`** — JSON logs with redaction; `span(name, kind=...)` context manager for OpenTelemetry → Phoenix.

## 5. New concepts
| Concept | Plain English | .NET / Azure comparison |
|---|---|---|
| pydantic `BaseModel` | Class whose fields are validated on construction (types, enums, ranges) | DataAnnotations + `System.Text.Json` deserialisation that throws on bad data |
| pydantic-settings | Binds env vars / `.env` to a typed class | `services.Configure<T>(config.GetSection(...))` |
| `SecretStr` | String that prints as `**********` | `SecureString` / Key Vault reference |
| context manager (`with ...:`) | Setup/teardown block | `using (...) { }` |
| `@contextmanager` + `yield` | Write a `using`-able object as a function | implementing `IDisposable` |
| `ContextVar` | Value that flows with the current logical call | `AsyncLocal<T>` |
| `fcntl.flock` | OS-level file lock across processes | named `Mutex` |
| respx | Fake HTTP server for tests | mocking `HttpMessageHandler` |
| pytest fixture | Reusable test setup injected by parameter name | xUnit class fixture / constructor injection |
| Constrained decoding | Server masks tokens so output must match a JSON schema | — (like a schema-validating serializer *during* generation) |
| OpenTelemetry span | Timed unit of work with attributes, nested in a trace | App Insights dependency/request telemetry |
| Phoenix | Local trace UI specialised for LLM apps | App Insights transaction search, for LLM calls |

## 6. Design decisions and trade-offs
- **Own retry loop, SDK retries off (`max_retries=0`)** — the 2/4/8 s policy is a course instruction; making it explicit makes it testable (`test_retries_429_with_backoff_then_succeeds`). Rejected: tenacity decorators (less readable for beginners).
- **File-lock gate instead of Redis** — no extra service on 8 GB; works across our API, UI and eval processes on one machine. Limitation: teammates on other laptops are not coordinated — their collisions surface as 429 and are retried.
- **Token estimates with tiktoken ×1.15** — Qwen's tokenizer is not available offline; over-estimating is the safe direction. Actual accounting uses server-reported usage.
- **One repair, then typed failure** — PRD §5.2. Unlimited repairs would hide model weakness and burn the shared quota.
- **Constrained decoding optional per call** — the server supports it (smoke test), but we keep the prompt-only path so Week 1 can *measure* the difference rather than assume it.
- **SQLite for the embedding cache** — zero setup, one file, safe across processes; Postgres would couple the cache to DB resets during experiments.
- **Plain OTel SDK + OTLP exporter, not a vendor SDK** — the same code can export to Langfuse/App Insights later.

## 7. Results so far
From `results/phase0_smoke.json` and `results/usage_log.csv` (model `Qwen/Qwen3-8B`, official course endpoint):
| Check | Outcome | Tokens | Latency |
|---|---|---|---|
| Prompted JSON (allowed values *not* listed in prompt) | Valid only after 1 repair: model wrote `"component": "Payment Gateway"` instead of the enum value `payments` | 394 (2 calls) | 2.26 s |
| Constrained decoding (`response_format=json_schema`) | Valid first try, enum respected | 138 | 1.21 s |
| `response_format=json_object` | Valid JSON syntax but same invented label `"Payment Gateway"` | 138 | — |
| Embeddings | 384-d, repeat request served from cache | 15 embed tokens | — |

**What it means:** this is our first observed small-model failure — *vocabulary drift* (inventing labels instead of using the allowed set). JSON *syntax* was fine; the *schema* was violated. Constrained decoding fixed it at ~⅓ of the token cost. Caveat: the prompt did not list allowed values, so this is a single anecdote, not a measurement — Week 1 measures it on 80 queries.
Total spend so far: 1,592 tokens in 15 calls (all course endpoint).

## 8. How to explain this to others
**Talk track (2 min):** "Every model call in ResolveOps goes through one client. It queues requests so our team never has two in flight, spaces them a second apart, refuses prompts that would overflow the 8K window, retries 429s with 2-4-8 second backoff, strips Qwen's thinking tags, and validates the answer against a Pydantic schema. If the JSON is wrong, it gives the model exactly one chance to fix it — showing the error and the expected shape — and otherwise raises a typed error the agent can handle. Every call writes a row to a token ledger and a span to Phoenix. In our first live test the model invented a component name; schema-constrained decoding prevented that at a third of the tokens."

**Examiner questions**
1. *Why not let the OpenAI SDK retry?* — Its policy differs from the course's; ours is explicit, logged and unit-tested, and releases the queue while waiting.
2. *How do you guarantee only one model is used?* — `LLMClient` is the single construction point of an OpenAI client in the app; provider and model come from config and are written on every ledger row.
3. *What happens when JSON is invalid twice?* — `MalformedModelOutput` (code `MALFORMED_MODEL_OUTPUT`); the critic/API returns a typed failure instead of a fabricated answer; the event is counted in JSON-validity metrics.
4. *Why estimate tokens if the server reports them?* — Reports come *after* the call; estimates prevent sending an over-window request (400) or blowing the per-query budget.
5. *Doesn't constrained decoding make the repair step pointless?* — It guarantees shape, not truth, and depends on server support; repair also covers semantic validators (e.g. cross-field rules) that JSON Schema can't express.

## 9. Try it yourself
```bash
cd ~/dev/resolveops && .venv/bin/pytest -q
```
```bash
cd ~/dev/resolveops && .venv/bin/python -c "from resolveops.llm.json_utils import extract_json; print(extract_json('Sure! ```json\n{\"a\": [1,2,],}\n```'))"
```
```bash
cd ~/dev/resolveops && .venv/bin/phoenix serve
```
(then open http://localhost:6006 → project *resolveops* to see the smoke-test traces; press Ctrl-C to stop it and free ~420 MB.)
