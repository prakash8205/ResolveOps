"""Daily summary for the Manager dashboard (preview only - nothing is sent).

Counts come from deterministic code (`metrics.daily_metrics`, `metrics.sla_report`). The model only writes
2-3 sentences around them. Then CODE checks that every number in the text is one of the computed numbers
(or part of the date/time). If any number is not, the model text is discarded and a template sentence is
used instead, and the mismatch is reported. So the summary can never show a number the metrics did not produce.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta

from pydantic import BaseModel, Field

from resolveops.evaluation.context import IST
from resolveops.reports.metrics import daily_metrics, sla_report, window

NUM_RE = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.]*\d)")
LABELS = {"raised": "raised", "fixed": "fixed", "qa_verified": "QA-verified", "closed": "closed",
          "reopened": "reopened", "backlog": "open (backlog)", "p1_open": "open P1", "p2_open": "open P2",
          "blocked": "blocked"}


class SummaryText(BaseModel):
    summary: str = Field(min_length=10, max_length=900)


def latest_activity_date(conn, projects: list[str]) -> date:
    row = conn.execute("select max(occurred_at) as t from resolveops.bug_events where project = any(%s)",
                       (list(projects),)).fetchone()
    t = row["t"] if row else None
    return t.astimezone(IST).date() if t else datetime.now(IST).date()


def compute(conn, project: str, day: date, trend_days: int = 7) -> dict:
    wm = daily_metrics(conn, project, day)
    _start, end = window(day)
    sla = sla_report(conn, project, end)
    trend = []
    for d in (day - timedelta(days=i) for i in range(trend_days - 1, -1, -1)):
        c = daily_metrics(conn, project, d).counts()
        trend.append({"date": d.isoformat(), **{k: c[k] for k in ("raised", "fixed", "closed", "reopened", "backlog")}})
    return {"project": project, "date": day.isoformat(), "window": {"start": wm.start.isoformat(), "end": wm.end.isoformat()},
            "counts": {**wm.counts(), "sla_breached": len(sla.get("breached", [])), "sla_at_risk": len(sla.get("at_risk", []))},
            "ids": {k: getattr(wm, k) for k in LABELS} | {"sla_breached": sla.get("breached", []),
                                                         "sla_at_risk": sla.get("at_risk", [])},
            "trend": trend}


def template_summary(m: dict) -> str:
    c = m["counts"]
    return (f"{m['project']} on {m['date']} (to 18:30 IST): {c['raised']} raised, {c['fixed']} fixed, "
            f"{c['closed']} closed and {c['reopened']} reopened. Backlog {c['backlog']} open, of which {c['p1_open']} P1 "
            f"and {c['blocked']} blocked; {c['sla_breached']} past SLA and {c['sla_at_risk']} at risk.")


def allowed_numbers(m: dict) -> set[str]:
    d = date.fromisoformat(m["date"])
    nums = {str(v) for v in m["counts"].values()}
    nums |= {str(d.day), f"{d.day:02d}", str(d.month), f"{d.month:02d}", str(d.year), "18", "30", "18:30"}
    return nums


def check_numbers(text: str, m: dict) -> list[str]:
    """Numbers in `text` that are not computed counts or date/time parts ("P1" is not a number: the regex skips it)."""
    allowed = allowed_numbers(m)
    return sorted({n for n in NUM_RE.findall(text.replace("18:30", "")) if n not in allowed})


SYSTEM = ("You write a short daily bug summary for a delivery manager. Use ONLY the numbers in COUNTS; do not add, "
          "subtract or compare numbers, and do not invent trends. 2-3 plain sentences, no lists. "
          'Return JSON: {"summary": "..."}')


def summarise(m: dict, llm=None, *, use_llm: bool = True) -> dict:
    base = {"text": template_summary(m), "source": "template", "numbers_checked": True, "mismatches": [],
            "tokens": 0, "model": None}
    if not use_llm:
        return base
    from resolveops.llm.client import get_llm
    llm = llm or get_llm()
    user = (f"PROJECT: {m['project']}\nDATE: {m['date']} (window 00:00-18:30 IST)\n"
            f"COUNTS: {json.dumps({LABELS.get(k, k.replace('_', ' ')): v for k, v in m['counts'].items()})}")
    try:
        res = llm.chat_json([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
                            SummaryText, label="daily_summary", max_tokens=300)
    except Exception as e:                                      # model down / bad JSON -> template
        return base | {"error": f"{type(e).__name__}"}
    text = res.value.summary.strip()
    tokens = sum(c.total_tokens for c in res.calls)
    bad = check_numbers(text, m)
    if bad:
        return base | {"mismatches": bad, "rejected_text": text, "tokens": tokens, "model": llm.model}
    return {"text": text, "source": "llm", "numbers_checked": True, "mismatches": [], "tokens": tokens,
            "model": llm.model}
