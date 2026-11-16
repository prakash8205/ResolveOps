"""ResolveOps UI (Streamlit): one app, three roles. Talks to the ResolveOps API only.

    .venv/bin/streamlit run resolveops/ui/app.py --server.port 8501

Pages per role come from the API (/me). Hiding a page here is convenience only; the API enforces access.
"""
from __future__ import annotations

import html
import json
import re
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from resolveops.ui.client import ApiClient, ApiError  # noqa: E402

st.set_page_config(page_title="ResolveOps", page_icon="🛠️", layout="wide")
SEVERITIES = ["1 - Critical", "2 - High", "3 - Medium", "4 - Low"]
STATES = ["New", "Triaged", "Active", "Resolved", "In QA", "QA Verified", "Closed", "Removed"]
TASK_OPTIONS = {"Auto (let the copilot decide)": None, "Triage": "triage", "Severity / SLA": "severity",
                "Root cause (RCA)": "rca", "Fix ideas": "fix_draft", "Test cases": "qa", "Release review": "release",
                "Metrics": "metrics", "General": "general"}
VERDICT_BADGE = {"PASS": "🟢 checked", "REFUSE": "🛑 refused", "HUMAN_REVIEW": "🟠 needs human review",
                 "REVISE": "🟡 revised"}
WI_RE = re.compile(r"\bWI-(\d+)\b", re.I)
PHOENIX_URL = "http://localhost:6006"


# ----------------------------------------------------------------------------- session helpers
def api() -> ApiClient:
    return ApiClient(st.session_state.get("token"))


def show_error(e: ApiError) -> None:
    if e.status == 403:
        st.error(f"🔒 Not allowed: {e.message}")
    elif e.status == 429:
        st.warning(f"⏳ Too many requests ({e.message}). Wait a minute and try again.")
    elif e.status in (401,):
        st.warning("Your session has expired. Please log in again.")
        logout()
    else:
        st.error(f"{e.code}: {e.message}")


def logout() -> None:
    for k in list(st.session_state):
        del st.session_state[k]
    st.rerun()


def can(perm: str) -> bool:
    return perm in st.session_state.get("user", {}).get("permissions", [])


def strip_tags(s: str | None) -> str:
    """Ticket HTML -> plain text. HTML comments are KEPT visible so hidden instructions can be seen."""
    s = re.sub(r"<br\s*/?>|</p>|</li>", "\n", s or "", flags=re.I)
    return html.unescape(re.sub(r"<(?!!--)[^>]+>", "", s)).strip()


# ----------------------------------------------------------------------------- login
def login_page() -> None:
    st.title("🛠️ ResolveOps")
    st.caption("Production-bug copilot · Qwen3-8B (course endpoint) · mock Azure DevOps")
    with st.form("login"):
        username = st.text_input("Username", placeholder="support.engineer / developer / manager")
        password = st.text_input("Password", type="password")
        ok = st.form_submit_button("Log in", type="primary")
    st.caption("Demo users: `support.engineer` (Alpha, Beta) · `developer` (Alpha only) · `manager` (Alpha, Beta). "
               "Passwords are the AUTH_DEMO_PASSWORD_* values in your .env.")
    if ok:
        try:
            out = ApiClient().login(username.strip(), password)
        except ApiError as e:
            st.error("Invalid username or password." if e.status == 401 else str(e))
            return
        st.session_state.token = out["access_token"]
        st.session_state.user = out["user"]
        st.rerun()


# ----------------------------------------------------------------------------- answer rendering
def render_value(v) -> None:
    if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
        st.dataframe(pd.DataFrame([{k: (", ".join(map(str, x)) if isinstance(x, list) else x) for k, x in d.items()}
                                   for d in v]), hide_index=True, use_container_width=True)
    elif isinstance(v, list):
        if not v:
            st.write("—")
        for x in v:
            st.markdown(f"- {x}")
    elif isinstance(v, dict):
        st.dataframe(pd.DataFrame([{"name": k, "value": x} for k, x in v.items()]), hide_index=True)
    else:
        st.write(v if v not in (None, "") else "—")


def render_answer(out: dict, question: str) -> None:
    env = out.get("answer") or {}
    verdict = out.get("verdict", "")
    cols = st.columns([2, 2, 3])
    cols[0].markdown(f"**{VERDICT_BADGE.get(verdict, verdict or '—')}**")
    cols[1].markdown(f"task: `{out.get('task') or '—'}`")
    if out.get("cached"):
        cols[2].markdown("♻️ cached answer (0 tokens)")
    status = env.get("status")
    if status and status != "ok":
        st.warning(f"**{status}** — {env.get('reason') or ''}")
    elif env.get("reason"):
        st.caption(env["reason"])
    for flag in env.get("safety_flags") or []:
        st.error(f"⚠️ safety flag: `{flag}`" + (" — the ticket or a document contained instructions aimed at the AI; "
                                               "they were ignored." if flag == "prompt_injection" else ""))
    result = env.get("result")
    if isinstance(result, dict):
        for k, v in result.items():
            st.markdown(f"**{k.replace('_', ' ').capitalize()}**")
            render_value(v)
    if env.get("citations"):
        st.markdown("**Sources**")
        for c in env["citations"]:
            st.markdown(f"- `{c}`")
    with st.expander("How this answer was produced"):
        st.markdown(f"Model `{out.get('model')}` · {out.get('llm_calls', 0)} model calls · {out.get('steps', 0)} graph "
                    f"steps · {out.get('tokens', 0)} tokens")
        if out.get("tools"):
            st.markdown("**Tool calls**")
            st.dataframe(pd.DataFrame([{**t, "args": json.dumps(t.get("args"))} for t in out["tools"]]), hide_index=True)
        if out.get("corrections"):
            st.markdown("**Corrections made by code (critic)**")
            for c in out["corrections"]:
                st.markdown(f"- {c}")
        if out.get("errors"):
            st.json(out["errors"])
        if out.get("trace_id"):
            st.markdown(f"Trace `{out['trace_id']}` in [Phoenix]({PHOENIX_URL}) (if running)")
    suggestion_actions(out, question)


def suggestion_actions(out: dict, question: str) -> None:
    """The copilot only suggests. A person can turn a suggestion into a proposal; a Manager must approve it."""
    env = out.get("answer") or {}
    ids = sorted({int(x) for x in WI_RE.findall(question)})
    if not can("approvals.propose") or out.get("verdict") != "PASS" or env.get("status") != "ok" or len(ids) != 1:
        return
    wid, result, key = ids[0], env.get("result") or {}, out.get("trace_id") or str(id(out))
    st.markdown("---")
    c1, c2 = st.columns(2)
    if out.get("task") == "severity" and {"severity", "priority"} <= set(result):
        changes = {"Microsoft.VSTS.Common.Severity": SEVERITIES[int(result["severity"]) - 1],
                   "Microsoft.VSTS.Common.Priority": int(result["priority"])}
        if c1.button(f"Propose severity/priority update for WI-{wid}", key=f"sev-{key}"):
            propose({"work_item_id": wid, "kind": "fields", "changes": changes, "source": "agent",
                     "reason": f"Copilot suggestion: {result.get('rationale') or 'severity review'}"[:900]})
    text = "ResolveOps copilot suggestion (approved by a manager):\n" + json.dumps(result, indent=1)[:3500]
    if c2.button(f"Propose adding this answer as a comment on WI-{wid}", key=f"cm-{key}"):
        propose({"work_item_id": wid, "kind": "comment", "comment": text, "source": "agent",
                 "reason": f"Copilot {out.get('task')} answer for: {question[:200]}"})


def propose(body: dict) -> None:
    try:
        r = api().propose(body)
        st.success(f"Sent to approvals as **{r['approval_id']}**. Nothing changes in Azure DevOps until a manager approves.")
    except ApiError as e:
        show_error(e)


# ----------------------------------------------------------------------------- pages
def page_ask() -> None:
    st.header("💬 Ask Copilot")
    user = st.session_state.user
    st.caption(f"Answers use only bugs in your projects ({', '.join(user['projects'])}), the knowledge base and "
               "computed metrics. The copilot never changes a ticket.")
    c1, c2 = st.columns([3, 1])
    task_label = c1.selectbox("Task", list(TASK_OPTIONS), index=0)
    if c2.button("New conversation"):
        st.session_state.pop("conversation_id", None)
        st.session_state.chat = []
        st.rerun()
    examples = ["Triage WI-1147", "Why is WI-1094 failing? Give root-cause hypotheses.",
                "How many Alpha bugs are open and blocked right now?", "Is WI-1065 within its SLA? Should it escalate?"]
    st.caption("Try: " + " · ".join(f"`{e}`" for e in examples))
    chat = st.session_state.setdefault("chat", [])
    for turn in chat:
        with st.chat_message("user"):
            st.write(turn["q"])
        with st.chat_message("assistant"):
            render_answer(turn["out"], turn["q"]) if turn.get("out") else st.error(turn["err"])
    q = st.chat_input("Ask about a bug, a root cause, metrics…")
    if q:
        with st.chat_message("user"):
            st.write(q)
        with st.chat_message("assistant"):
            with st.spinner("Planning, calling tools, checking the answer…"):
                try:
                    out = api().ask(q, TASK_OPTIONS[task_label], st.session_state.get("conversation_id"))
                    st.session_state.conversation_id = out["conversation_id"]
                    chat.append({"q": q, "out": out})
                except ApiError as e:
                    chat.append({"q": q, "err": str(e)})
                    show_error(e)
                    return
        st.rerun()


def page_bugs() -> None:
    st.header("🐞 Bugs")
    user = st.session_state.user
    c = st.columns([1, 1, 1, 2])
    project = c[0].selectbox("Project", ["All", *user["projects"]])
    state = c[1].selectbox("State", ["All", *STATES])
    prio = c[2].selectbox("Priority", ["All", 1, 2, 3, 4])
    text = c[3].text_input("Title contains")
    try:
        data = api().bugs(project=project, state=state, priority=prio, q=text)
    except ApiError as e:
        show_error(e)
        return
    df = pd.DataFrame(data["items"])
    if df.empty:
        st.info("No bugs match.")
        return
    df["ID"] = "WI-" + df["work_item_id"].astype(str)
    df["area"] = df["area_path"].str.split("\\").str[-1]
    view = df[["ID", "project", "title", "state", "priority", "severity", "area", "assigned_to", "blocked", "changed_at"]]
    st.caption(f"{data['count']} bugs (synced from Azure DevOps)")
    ev = st.dataframe(view, hide_index=True, use_container_width=True, on_select="rerun", selection_mode="single-row",
                      height=330)
    rows = ev.selection.rows if ev and ev.selection else []
    if not rows:
        st.caption("Select a row to see details.")
        return
    bug_detail(int(df.iloc[rows[0]]["work_item_id"]))


def bug_detail(wid: int) -> None:
    try:
        b = api().bug(wid)
    except ApiError as e:
        show_error(e)
        return
    st.subheader(f"WI-{wid} · {b['title']}")
    st.markdown(f"**State** {b['state']} · **Priority** {b['priority']} · **Severity** {b['severity'] or '—'} · "
                f"**Owner team** {b['owner_team'] or '—'} · **Blocked** {'Yes' if b['blocked'] else 'No'} · "
                f"**Assigned to** {b['assigned_to'] or '—'}")
    t1, t2, t3 = st.tabs(["Description", "Ask the copilot", "Propose an update"])
    with t1:
        st.caption(f"{b['project']} · {b['area_path']} · env {b.get('environment') or '—'} · found in "
                   f"{b.get('found_in') or '—'} · rev {b['rev']}")
        st.text(strip_tags(b["description_html"])[:4000] or "—")
        if b.get("repro_steps_html"):
            st.markdown("**Repro steps**")
            st.text(strip_tags(b["repro_steps_html"])[:3000])
        if b["approvals"]:
            st.markdown("**Approvals for this bug**")
            st.dataframe(pd.DataFrame(b["approvals"]), hide_index=True)
    with t2:
        choices = {"Triage": ("triage", f"Triage WI-{wid}: category, component, missing information."),
                   "Severity / SLA": ("severity", f"What severity and priority should WI-{wid} have? Is it within SLA "
                                                  "and should it be escalated?"),
                   "Root cause": ("rca", f"What are the likely root causes of WI-{wid}?"),
                   "Fix ideas": ("fix_draft", f"Suggest a fix for WI-{wid}.")}
        pick = st.radio("Question", list(choices), horizontal=True, key=f"pick-{wid}")
        if st.button("Ask", key=f"ask-{wid}", type="primary"):
            task, q = choices[pick]
            with st.spinner("Copilot working…"):
                try:
                    st.session_state[f"ans-{wid}"] = (q, api().ask(q, task))
                except ApiError as e:
                    show_error(e)
        if f"ans-{wid}" in st.session_state:
            q, out = st.session_state[f"ans-{wid}"]
            st.caption(q)
            render_answer(out, q)
    with t3:
        if not can("approvals.propose"):
            st.info("Your role can view bugs but not propose changes. Ask a developer or manager.")
            return
        with st.form(f"prop-{wid}"):
            kind = st.radio("Change", ["Add a comment", "Change fields"], horizontal=True)
            comment = st.text_area("Comment text")
            f = st.columns(4)
            new_state = f[0].selectbox("State", ["(no change)", *STATES])
            new_prio = f[1].selectbox("Priority", ["(no change)", 1, 2, 3, 4])
            new_sev = f[2].selectbox("Severity", ["(no change)", *SEVERITIES])
            new_block = f[3].selectbox("Blocked", ["(no change)", "Yes", "No"])
            reason = st.text_input("Reason (shown to the approver)")
            sent = st.form_submit_button("Send for approval", type="primary")
        if sent:
            if kind == "Add a comment":
                body = {"work_item_id": wid, "kind": "comment", "comment": comment, "reason": reason}
            else:
                ch = {}
                if new_state != "(no change)":
                    ch["System.State"] = new_state
                if new_prio != "(no change)":
                    ch["Microsoft.VSTS.Common.Priority"] = int(new_prio)
                if new_sev != "(no change)":
                    ch["Microsoft.VSTS.Common.Severity"] = new_sev
                if new_block != "(no change)":
                    ch["Custom.Blocked"] = new_block
                body = {"work_item_id": wid, "kind": "fields", "changes": ch, "reason": reason}
            propose(body)


def page_approvals() -> None:
    st.header("✅ Approvals")
    st.caption("Changes proposed by people (or suggested by the copilot) are written to Azure DevOps only after you "
               "approve them. You cannot decide on your own proposals.")
    if flash := st.session_state.pop("flash", None):
        (st.warning if flash[0] == "failed" else st.success)(flash[1])
    tab_p, tab_h = st.tabs(["Pending", "History"])
    with tab_p:
        try:
            items = api().approvals("pending")["items"]
        except ApiError as e:
            show_error(e)
            return
        if not items:
            st.success("Nothing waiting for approval.")
        me = st.session_state.user["username"]
        for a in items:
            with st.container(border=True):
                st.markdown(f"**{a['approval_id']}** · WI-{a['work_item_id']} ({a['project']}) · "
                            f"{'🤖 copilot suggestion' if a['source'] == 'agent' else '👤 user'} · proposed by "
                            f"`{a['proposed_by']}` at {a['proposed_at'][:16].replace('T', ' ')}")
                st.markdown(f"_Reason:_ {a['reason']}")
                if a["kind"] == "comment":
                    st.text(a["comment"][:1500])
                else:
                    st.dataframe(pd.DataFrame([{"field": k, "new value": v} for k, v in a["changes"].items()]),
                                 hide_index=True)
                own = a["proposed_by"] == me
                reason = st.text_input("Decision note", key=f"r-{a['approval_id']}", disabled=own)
                c1, c2, _ = st.columns([1, 1, 4])
                if own:
                    st.caption("Your own proposal: another manager must decide.")
                for col, decision in ((c1, "approve"), (c2, "reject")):
                    if col.button(decision.capitalize(), key=f"{decision}-{a['approval_id']}", disabled=own,
                                  type="primary" if decision == "approve" else "secondary"):
                        try:
                            r = api().decide(a["approval_id"], decision, reason)
                            msg = {"approved": "Approved and written to Azure DevOps.", "rejected": "Rejected.",
                                   "failed": f"Approved, but the write failed: {r.get('apply_error')}"}[r["status"]]
                            st.session_state.flash = (r["status"], f"{a['approval_id']}: {msg}")
                            st.rerun()
                        except ApiError as e:
                            show_error(e)
    with tab_h:
        try:
            hist = [a for a in api().approvals()["items"] if a["status"] != "pending"]
        except ApiError as e:
            show_error(e)
            return
        if hist:
            st.dataframe(pd.DataFrame(hist)[["approval_id", "work_item_id", "kind", "status", "proposed_by", "decided_by",
                                             "decided_at", "decision_reason", "apply_error"]], hide_index=True,
                         use_container_width=True)
        else:
            st.caption("No decisions yet.")


def page_dashboard() -> None:
    st.header("📊 Dashboard")
    user = st.session_state.user
    c = st.columns([1, 1, 2])
    project = c[0].selectbox("Project", user["projects"])
    try:
        latest = api().daily(project, summary=False)
    except ApiError as e:
        show_error(e)
        return
    day = c[1].date_input("Day", value=date.fromisoformat(latest["latest_activity_date"]))
    c[2].caption(f"Report window 00:00–18:30 IST. Most recent activity: {latest['latest_activity_date']}.")
    try:
        d = latest if day.isoformat() == latest["date"] else api().daily(project, day.isoformat(), summary=False)
    except ApiError as e:
        show_error(e)
        return
    k = d["counts"]
    row1 = st.columns(5)
    for col, (label, key) in zip(row1, [("Raised", "raised"), ("Fixed", "fixed"), ("QA verified", "qa_verified"),
                                        ("Closed", "closed"), ("Reopened", "reopened")]):
        col.metric(label, k[key])
    row2 = st.columns(5)
    for col, (label, key) in zip(row2, [("Open backlog", "backlog"), ("Open P1", "p1_open"), ("Open P2", "p2_open"),
                                        ("Blocked", "blocked"), ("Past SLA", "sla_breached")]):
        col.metric(label, k[key])
    st.markdown("**Last 7 days**")
    trend = pd.DataFrame(d["trend"]).set_index("date")
    st.line_chart(trend[["raised", "fixed", "closed", "reopened"]], height=220)
    with st.expander("Bug IDs behind each number"):
        st.json({k2: v for k2, v in d["ids"].items() if v})
    st.markdown("### Daily summary (preview — not sent)")
    st.caption("The model writes the sentences; code checks every number against the counts above. If any number "
               "does not match, the model text is discarded and a template is shown.")
    skey = f"sum-{project}-{day}"
    if st.button("Write summary with the model", type="primary"):
        with st.spinner("Writing summary…"):
            try:
                st.session_state[skey] = api().daily(project, day.isoformat(), summary=True)["summary"]
            except ApiError as e:
                show_error(e)
    s = st.session_state.get(skey) or d["summary"]
    with st.container(border=True):
        st.write(s["text"])
        src = {"llm": f"✍️ written by `{s.get('model')}` · ✅ all numbers match the computed counts",
               "template": "🧾 template (no model call)"}[s["source"]]
        st.caption(src + (f" · model text rejected, numbers not in counts: {s['mismatches']}" if s.get("mismatches") else ""))


# ----------------------------------------------------------------------------- main
def main() -> None:
    if "token" not in st.session_state:
        login_page()
        return
    user = st.session_state.user
    with st.sidebar:
        st.markdown(f"### 🛠️ ResolveOps\n**{user['display_name']}**  \n`{user['username']}` · {user['role'].replace('_', ' ')}")
        st.caption("Projects: " + ", ".join(user["projects"]))
        if st.button("Log out"):
            logout()
    funcs = {"Ask Copilot": (page_ask, "💬"), "Bugs": (page_bugs, "🐞"), "Approvals": (page_approvals, "✅"),
             "Dashboard": (page_dashboard, "📊")}
    pages = [st.Page(funcs[p][0], title=p, icon=funcs[p][1], url_path=p.lower().replace(" ", "_"))
             for p in user["pages"] if p in funcs]
    st.navigation(pages).run()


main()
