"""Live smoke test of the Phase 0 clients (3 small chat calls + 1 embeddings batch).

    .venv/bin/python scripts/smoke_clients.py            # results -> results/phase0_smoke.json
Spends ~600 tokens on the course endpoint; logged under run_id=phase0_smoke.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from resolveops.config import get_settings  # noqa: E402
from resolveops.embeddings import get_embedder  # noqa: E402
from resolveops.errors import ResolveOpsError  # noqa: E402
from resolveops.llm import TokenBudget, get_llm  # noqa: E402
from resolveops.llm.usage import usage_run  # noqa: E402
from resolveops.observability.tracing import setup_from_settings, span  # noqa: E402


class TriageMini(BaseModel):
    component: Literal["payments", "auth", "search", "reporting"]
    severity: Literal["S1", "S2", "S3", "S4"]
    reason: str


TICKET = ("Bug 4711: After Friday's release, card payments fail with HTTP 504 for ~30% of EU customers. "
          "Checkout shows 'gateway timeout'. No workaround.")
SYSTEM = "You are a bug triage assistant. Reply with JSON only."


def main() -> None:
    setup_from_settings()
    s = get_settings()
    llm, out = get_llm(), {"model": llm_model(s), "endpoint": "course_endpoint" if s.llm.provider == "course"
                            else "ollama_fallback", "started": datetime.now().isoformat(timespec="seconds"),
                            "checks": {}}
    budget = TokenBudget(limit=4000)
    user = f"Ticket: {TICKET}\nReturn JSON with keys component, severity (S1 highest), reason (one sentence)."
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]

    with usage_run("phase0_smoke"), span("smoke.phase0", kind="CHAIN"):
        for name, constrained in (("prompted_json", False), ("constrained_json_schema", True)):
            t0 = time.perf_counter()
            try:
                r = llm.chat_json(msgs, TriageMini, label=f"smoke_{name}", max_tokens=120,
                                  budget=budget, constrained=constrained)
                out["checks"][name] = {"ok": True, "value": r.value.model_dump(), "repaired": r.repaired,
                                       "tokens": r.total_tokens, "latency_s": round(time.perf_counter() - t0, 2),
                                       "raw_per_call": [c.raw_text for c in r.calls]}
            except ResolveOpsError as e:
                out["checks"][name] = {"ok": False, "code": e.code.value, "message": e.message}

        # Does the server honour response_format=json_object (cheaper than a full schema)?
        try:
            r = llm.chat(msgs, label="smoke_json_object", max_tokens=120, budget=budget,
                         response_format={"type": "json_object"})
            out["checks"]["json_object_mode"] = {"ok": True, "raw": r.raw_text, "tokens": r.total_tokens}
        except ResolveOpsError as e:
            out["checks"]["json_object_mode"] = {"ok": False, "code": e.code.value, "message": e.message}

        emb = get_embedder()
        vecs = emb.embed(["payment gateway timeout after release", "password reset email not sent"])
        cached = emb.embed(["payment gateway timeout after release"])
        out["checks"]["embeddings"] = {"ok": len(vecs[0]) == 384, "dims": len(vecs[0]),
                                       "cache_hit_on_repeat": cached[0] == vecs[0], "stats": emb.stats}

    out["budget"] = {"limit": budget.limit, "used": budget.used, "calls": budget.calls}
    path = Path(s.obs.usage_log_path).parent / "phase0_smoke.json"
    path.write_text(json.dumps(out, indent=2))
    print(json.dumps(out["checks"], indent=1))
    print("budget:", out["budget"], "->", path)


def llm_model(s) -> str:
    return s.chat.model if s.llm.provider == "course" else s.ollama.model


if __name__ == "__main__":
    main()
