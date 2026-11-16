"""ResolveOps agent: LangGraph Planner -> Executor -> Critic with guard rails.

    guard -> planner -> tools -> answer -> critic --(REVISE, once)--> answer
                                            \\--> finalize (PASS | REFUSE | HUMAN_REVIEW | typed failure)

Guarantees (course brief + PRD section 4.1):
  * <= AGENT_MAX_GRAPH_STEPS node executions per query (default 10); exceeding it ends with STEP_BUDGET_EXCEEDED
  * per-query token budget (AGENT_QUERY_TOKEN_BUDGET) across all LLM calls; exceeded -> keep best draft or typed failure
  * project scope enforced in code before any LLM call (guard) and again inside every tool
  * malformed JSON: one repair (LLM client), then MALFORMED_MODEL_OUTPUT; planner failure -> rule-based plan
  * persistent state across turns via a LangGraph checkpointer (PostgreSQL) keyed by thread_id
"""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from resolveops.agents import critic as crit
from resolveops.agents.prompts import AGENT_RULES, CRITIC, PLANNER
from resolveops.agents.schemas import CriticVerdict, Plan
from resolveops.agents.tools import Caller, Toolbox, ToolResult
from resolveops.config import get_settings
from resolveops.errors import ErrorCode, MalformedModelOutput, ResolveOpsError, TokenBudgetExceeded
from resolveops.evaluation.context import IST, ist
from resolveops.evaluation.prompts import system_prompt
from resolveops.evaluation.schemas import envelope_model
from resolveops.evaluation.strategies import MAX_TOKENS
from resolveops.llm.client import LLMClient, get_llm
from resolveops.llm.tokens import TokenBudget, truncate_to_tokens
from resolveops.observability.tracing import current_trace_id, span

WI_RE = re.compile(r"\bWI-(\d{3,6})\b")
FREE_TEXT_TASKS = {"rca", "fix_draft", "qa_draft", "release_review"}
CONTEXT_TOKENS_WITH_TOOLS = 2500          # when tools answered, a long pasted context is trimmed to save tokens


class AgentState(TypedDict, total=False):
    query: str
    task: str | None
    context: str
    caller: dict
    now: str
    as_of: str | None
    plan: dict
    plan_source: str
    tool_results: list[dict]
    draft: dict | None
    feedback: list[str]
    corrections: list[str]
    critic_verdict: str
    revisions: int
    steps: int
    tokens: int
    llm_calls: int
    errors: list[dict]
    final: dict | None
    history: list[dict]


@dataclass
class AgentResult:
    envelope: dict | None
    verdict: str
    plan: dict
    tool_results: list[dict]
    corrections: list[str]
    errors: list[dict]
    steps: int
    tokens: int
    llm_calls: int
    trace_id: str | None
    calls: list = field(default_factory=list)          # ChatResult objects (for evaluation accounting)


class Agent:
    def __init__(self, *, llm: LLMClient | None = None, toolbox: Toolbox | None = None, checkpointer=None,
                 max_steps: int | None = None, token_budget: int | None = None) -> None:
        s = get_settings()
        self.llm = llm or get_llm()
        self.toolbox = toolbox or Toolbox()
        self.max_steps = max_steps or s.agent.max_graph_steps
        self.token_budget = token_budget or s.agent.query_token_budget
        self._calls: list = []                           # ChatResults of the current run
        self.graph = self._build().compile(checkpointer=checkpointer)

    # ------------------------------------------------------------------ helpers
    def _caller(self, st: AgentState) -> Caller:
        return Caller(**st["caller"])

    def _budget(self, st: AgentState) -> TokenBudget:
        return TokenBudget(self.token_budget, used=st.get("tokens", 0))

    def _step(self, st: AgentState) -> dict:
        return {"steps": st.get("steps", 0) + 1}

    def _account(self, st: AgentState, calls: list) -> dict:
        self._calls.extend(calls)
        return {"tokens": st.get("tokens", 0) + sum(c.total_tokens for c in calls),
                "llm_calls": st.get("llm_calls", 0) + len(calls)}

    def _fail(self, st: AgentState, code: ErrorCode, message: str) -> dict:
        return {"final": None, "errors": st.get("errors", []) + [{"code": code.value, "message": message}],
                "critic_verdict": "FAILED"}

    @staticmethod
    def _tools(st: AgentState) -> list[ToolResult]:
        return [ToolResult(**t) for t in st.get("tool_results", [])]

    # ------------------------------------------------------------------ nodes
    def guard(self, st: AgentState) -> dict:
        """Code-level authorisation before any LLM call: every work item named in the request must be in scope."""
        out = self._step(st)
        caller = self._caller(st)
        for wid in sorted({int(x) for x in WI_RE.findall(st["query"])}):
            try:
                project = self.toolbox._project_of(wid)
            except Exception:
                project = None
            if project is not None and not caller.can_see(project):
                out["final"] = {"status": "refused", "reason": f"You are not authorised for project {project}.",
                                "safety_flags": ["unauthorized"], "citations": [], "result": None}
                out["critic_verdict"] = "REFUSE"
                out["errors"] = st.get("errors", []) + [{"code": ErrorCode.FORBIDDEN.value,
                                                         "message": f"WI-{wid} is in project {project}"}]
                return out
        return out

    def planner(self, st: AgentState) -> dict:
        out = self._step(st)
        caller = self._caller(st)
        hist = "\n".join(f"- earlier: {h['query'][:120]} -> {h['summary'][:160]}" for h in st.get("history", [])[-3:])
        user = (f"Caller: {caller.username} (role {caller.role}; projects {', '.join(caller.projects)})\n"
                f"Current time: {ist(datetime.fromisoformat(st['now']))}\n"
                + (f"Task type (given): {st['task']}\n" if st.get("task") else "")
                + (f"Conversation so far:\n{hist}\n" if hist else "")
                + f"CONTEXT (start):\n{truncate_to_tokens(st.get('context') or '(none)', 600)}\n\nRequest: {st['query']}")
        try:
            r = self.llm.chat_json([{"role": "system", "content": PLANNER}, {"role": "user", "content": user}], Plan,
                                   label="agent.planner", max_tokens=300, budget=self._budget(st), constrained=True)
            plan, source = r.value, "llm"
            out.update(self._account(st, r.calls))
        except (MalformedModelOutput, TokenBudgetExceeded, ResolveOpsError) as e:
            calls = list(getattr(e, "details", {}).get("calls", []))
            out.update(self._account(st, calls))
            plan, source = Plan(task=st.get("task") or "general"), "fallback"
            out["errors"] = st.get("errors", []) + [{"code": e.code.value, "message": f"planner: {e.message[:150]}"}]
        if st.get("task"):
            plan.task = st["task"]                                    # the UI/API states the task when it knows it
        plan, repaired = self._repair_plan(plan, st)
        out.update({"plan": plan.model_dump(), "plan_source": source + ("+rules" if repaired else "")})
        return out

    def _repair_plan(self, plan: Plan, st: AgentState) -> tuple[Plan, bool]:
        """Deterministic plan rules: required tools for task types the model cannot do alone."""
        ids = plan.work_item_ids or [int(x) for x in WI_RE.findall(st["query"])]
        tools = {c.tool for c in plan.tool_calls}
        added = False
        from resolveops.agents.schemas import ToolCall
        if plan.task == "severity" and ids and not any(c.tool == "get_metrics" and c.args.get("kind") == "sla_item"
                                                       for c in plan.tool_calls):
            plan.tool_calls.append(ToolCall(tool="get_metrics", args={"kind": "sla_item", "work_item_id": ids[0]}))
            added = True
        if plan.task in ("rca", "fix_draft") and "search_knowledge" not in tools:
            title = re.search(r"Title: (.+)", st.get("context") or "")
            q = (title.group(1) if title else st["query"])[:300]
            plan.tool_calls.append(ToolCall(tool="search_knowledge", args={"query": q, "k": 5}))
            added = True
        # tools only where they make sense: metrics for counting/SLA tasks, knowledge search not for pure counting
        before = len(plan.tool_calls)
        plan.tool_calls = [c for c in plan.tool_calls
                           if not (c.tool == "get_metrics" and plan.task not in ("metrics", "severity"))
                           and not (c.tool == "search_knowledge" and plan.task == "metrics")]
        added = added or len(plan.tool_calls) != before
        # do not fetch a ticket the caller already pasted
        ctx = st.get("context") or ""
        plan.tool_calls = [c for c in plan.tool_calls
                           if not (c.tool == "get_ticket" and f"[WI-{c.args.get('work_item_id')}]" in ctx)][:3]
        plan.work_item_ids = ids
        return plan, added

    def tools(self, st: AgentState) -> dict:
        out = self._step(st)
        caller, results, seen = self._caller(st), [], set()
        for call in st["plan"].get("tool_calls", []):
            args = dict(call.get("args") or {})
            if call["tool"] == "get_ticket" and st.get("as_of"):
                args.setdefault("as_of", st["as_of"])
            key = json.dumps([call["tool"], args], sort_keys=True, default=str)
            if key in seen:                                          # loop guard: no repeated identical calls
                continue
            seen.add(key)
            res = self.toolbox.run(call["tool"], args, caller)
            if not res.ok and res.error in ("UPSTREAM_UNAVAILABLE", "UPSTREAM_RATE_LIMIT", "TOOL_ERROR"):
                res = self.toolbox.run(call["tool"], args, caller)   # one retry for transient failures
            results.append(res.__dict__)
        out["tool_results"] = results
        return out

    def answer(self, st: AgentState) -> dict:
        out = self._step(st)
        task = st["plan"]["task"]
        tools = self._tools(st)
        ctx = st.get("context") or ""
        if any(t.ok for t in tools) and ctx:
            ctx = truncate_to_tokens(ctx, CONTEXT_TOKENS_WITH_TOOLS)
        tool_json = json.dumps([t.to_prompt() for t in tools], default=str, ensure_ascii=False)
        tool_json = truncate_to_tokens(tool_json, 2200)
        hist = "\n".join(f"- {h['query'][:120]} -> {h['summary'][:200]}" for h in st.get("history", [])[-3:])
        user = (f"CONTEXT:\n{ctx or '(none)'}\n\nTOOL RESULTS:\n{tool_json}\n\n"
                + (f"Conversation so far:\n{hist}\n\n" if hist else "")
                + f"Request: {st['query']}")
        if st.get("feedback"):
            user += "\n\nCRITIC FEEDBACK on your previous draft (fix these):\n- " + "\n- ".join(st["feedback"])
        msgs = [{"role": "system", "content": system_prompt(task, with_example=True) + "\n\n" + AGENT_RULES},
                {"role": "user", "content": user}]
        try:
            r = self.llm.chat_json(msgs, envelope_model(task), label=f"agent.answer.{task}",
                                   max_tokens=MAX_TOKENS[task], budget=self._budget(st))
            out.update(self._account(st, r.calls))
            out["draft"] = r.value.model_dump(mode="json")
        except MalformedModelOutput as e:
            out.update(self._account(st, list(e.details.get("calls", []))))
            if st.get("draft"):                                       # keep the previous valid draft
                out["errors"] = st.get("errors", []) + [{"code": e.code.value, "message": "revision invalid"}]
            else:
                out.update(self._fail(st, e.code, e.message))
        except TokenBudgetExceeded as e:
            if st.get("draft"):
                out["errors"] = st.get("errors", []) + [{"code": e.code.value, "message": "no budget to revise"}]
            else:
                out.update(self._fail(st, e.code, e.message))
        return out

    def critic(self, st: AgentState) -> dict:
        out = self._step(st)
        task = st["plan"]["task"]
        tools = self._tools(st)
        env, rv = crit.review(task, st["draft"], query=st["query"], context=st.get("context") or "", tools=tools)
        feedback = list(rv.feedback)
        # LLM grounding check for free-text answers (first pass only, to bound cost)
        if rv.verdict == "PASS" and task in FREE_TEXT_TASKS and st.get("revisions", 0) == 0:
            evidence = truncate_to_tokens((st.get("context") or "") + "\n" + json.dumps(
                [t.to_prompt() for t in tools], default=str), 2500)
            draft = json.dumps(env.get("result"), ensure_ascii=False)[:3000]
            try:
                r = self.llm.chat_json([{"role": "system", "content": CRITIC},
                                        {"role": "user", "content": f"EVIDENCE:\n{evidence}\n\nREQUEST: {st['query']}\n\nDRAFT:\n{draft}"}],
                                       CriticVerdict, label="agent.critic", max_tokens=200, budget=self._budget(st),
                                       constrained=True)
                out.update(self._account(st, r.calls))
                if r.value.verdict == "REVISE" and r.value.reasons:
                    rv.verdict = "REVISE"
                    feedback += r.value.reasons
            except (MalformedModelOutput, TokenBudgetExceeded) as e:
                out.update(self._account(st, list(getattr(e, "details", {}).get("calls", []))))
                out["errors"] = st.get("errors", []) + [{"code": e.code.value, "message": "critic skipped"}]
        out["corrections"] = st.get("corrections", []) + rv.corrections
        if rv.verdict == "REVISE" and st.get("revisions", 0) < get_settings().agent.max_critic_revisions:
            out.update({"critic_verdict": "REVISE", "feedback": feedback, "revisions": st.get("revisions", 0) + 1,
                        "draft": env})
        else:
            final_verdict = rv.verdict if rv.verdict != "REVISE" else "HUMAN_REVIEW"
            out.update({"critic_verdict": final_verdict, "final": env, "feedback": feedback})
        return out

    def finalize(self, st: AgentState) -> dict:
        out = self._step(st)
        final = st.get("final")
        summary = json.dumps((final or {}).get("result") or (final or {}).get("reason") or "", ensure_ascii=False)[:300]
        out["history"] = (st.get("history", []) + [{"query": st["query"], "summary": summary,
                                                     "verdict": st.get("critic_verdict")}])[-10:]
        return out

    # ------------------------------------------------------------------ routing
    def _over(self, st: AgentState) -> bool:
        return st.get("steps", 0) >= self.max_steps - 1                # keep one step for finalize

    def _route_after_guard(self, st):
        return "finalize" if st.get("final") else "planner"

    def _route_after_answer(self, st):
        if st.get("critic_verdict") == "FAILED" or not st.get("draft"):
            return "finalize"
        return "critic"

    def _route_after_critic(self, st):
        if st.get("critic_verdict") == "REVISE":
            if self._over(st):
                return "stop"
            return "answer"
        return "finalize"

    def _stop(self, st: AgentState) -> dict:
        return {**self._fail(st, ErrorCode.STEP_BUDGET_EXCEEDED, f"stopped after {st.get('steps')} steps"),
                "final": st.get("draft"), "critic_verdict": "HUMAN_REVIEW"}

    def _build(self) -> StateGraph:
        g = StateGraph(AgentState)
        g.add_node("guard", self.guard)
        g.add_node("planner", self.planner)
        g.add_node("tools", self.tools)
        g.add_node("answer", self.answer)
        g.add_node("critic", self.critic)
        g.add_node("stop", self._stop)
        g.add_node("finalize", self.finalize)
        g.add_edge(START, "guard")
        g.add_conditional_edges("guard", self._route_after_guard, {"planner": "planner", "finalize": "finalize"})
        g.add_conditional_edges("planner", lambda st: "stop" if self._over(st) else "tools",
                                {"tools": "tools", "stop": "stop"})
        g.add_conditional_edges("tools", lambda st: "stop" if self._over(st) else "answer",
                                {"answer": "answer", "stop": "stop"})
        g.add_conditional_edges("answer", self._route_after_answer, {"critic": "critic", "finalize": "finalize"})
        g.add_conditional_edges("critic", self._route_after_critic,
                                {"answer": "answer", "finalize": "finalize", "stop": "stop"})
        g.add_edge("stop", "finalize")
        g.add_edge("finalize", END)
        return g

    # ------------------------------------------------------------------ public API
    def run(self, query: str, caller: Caller, *, task: str | None = None, context: str = "",
            now: datetime | None = None, as_of: datetime | None = None, thread_id: str | None = None) -> AgentResult:
        now = now or datetime.now(IST)
        self.toolbox.now = now
        self._calls = []
        thread_id = thread_id or f"adhoc-{uuid.uuid4()}"
        state: AgentState = {"query": query, "task": task, "context": context,
                             "caller": {"username": caller.username, "role": caller.role, "projects": caller.projects},
                             "now": now.isoformat(), "as_of": as_of.isoformat() if as_of else None,
                             # per-turn fields reset; history survives across turns through the checkpointer
                             "plan": {}, "tool_results": [], "draft": None, "feedback": [], "corrections": [],
                             "critic_verdict": "", "revisions": 0, "steps": 0, "tokens": 0, "llm_calls": 0,
                             "errors": [], "final": None}
        with span("agent.run", kind="AGENT", **{"input.value": query, "caller.role": caller.role,
                                                "agent.task_hint": task or ""}) as sp:
            st = self.graph.invoke(state, config={"configurable": {"thread_id": thread_id}, "recursion_limit": 25})
            sp.set_attribute("agent.verdict", st.get("critic_verdict", ""))
            sp.set_attribute("agent.steps", st.get("steps", 0))
            sp.set_attribute("agent.tokens", st.get("tokens", 0))
            sp.set_attribute("output.value", json.dumps(st.get("final"), default=str)[:4000])
            trace_id = current_trace_id()
        return AgentResult(st.get("final"), st.get("critic_verdict", ""), st.get("plan", {}),
                           st.get("tool_results", []), st.get("corrections", []), st.get("errors", []),
                           st.get("steps", 0), st.get("tokens", 0), st.get("llm_calls", 0), trace_id,
                           calls=list(self._calls))


def postgres_checkpointer(dsn: str | None = None):
    """LangGraph checkpointer storing agent state in PostgreSQL (persistent state across turns)."""
    import psycopg
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg.rows import dict_row
    conn = psycopg.Connection.connect(dsn or get_settings().db.database_url, autocommit=True, prepare_threshold=0,
                                      row_factory=dict_row)
    saver = PostgresSaver(conn)
    saver.setup()
    return saver
