"""Mock Azure DevOps portal (Streamlit). Talks to the mock REST API only.

    .venv/bin/streamlit run devops_mock/portal/app.py --server.port 8502
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from devops_mock.portal.client import PortalClient  # noqa: E402
from devops_mock.process import OPEN_STATES, SEVERITIES, STATES, TRANSITIONS  # noqa: E402

st.set_page_config(page_title="Mock Azure DevOps", page_icon="🗂️", layout="wide")
STATE_COLOURS = {"New": "#8a8886", "Triaged": "#ca5010", "Active": "#0078d4", "Resolved": "#8764b8",
                 "In QA": "#c239b3", "QA Verified": "#498205", "Closed": "#107c10", "Removed": "#a19f9d"}


@st.cache_resource
def client() -> PortalClient:
    return PortalClient()


@st.cache_data(ttl=10, show_spinner=False)
def load_bugs(project: str) -> pd.DataFrame:
    c = client()
    ids = c.wiql(project, "SELECT [System.Id] FROM WorkItems WHERE [System.TeamProject] = @project "
                          "AND [System.WorkItemType] = 'Bug' ORDER BY [System.ChangedDate] DESC")
    rows = []
    for it in c.items(project, ids):
        f = it["fields"]
        rows.append({"ID": it["id"], "Title": f.get("System.Title"), "State": f.get("System.State"),
                     "Priority": f.get("Microsoft.VSTS.Common.Priority"),
                     "Severity": f.get("Microsoft.VSTS.Common.Severity"),
                     "Area": f.get("System.AreaPath", "").split("\\")[-1],
                     "Assigned To": (f.get("System.AssignedTo") or {}).get("displayName", ""),
                     "Blocked": f.get("Custom.Blocked") == "Yes", "Tags": f.get("System.Tags", ""),
                     "Created": pd.to_datetime(f.get("System.CreatedDate")),
                     "Changed": pd.to_datetime(f.get("System.ChangedDate"))})
    return pd.DataFrame(rows)


@st.cache_data(ttl=300, show_spinner=False)
def people() -> list[dict]:
    return client().identities()


def open_item(wid: int) -> None:
    st.session_state["wid"] = int(wid)
    st.switch_page(item_page)


def chip(state: str) -> str:
    return (f"<span style='background:{STATE_COLOURS.get(state, '#666')};color:white;border-radius:10px;"
            f"padding:2px 8px;font-size:0.8em'>{state}</span>")


# ----------------------------------------------------------------------------- pages
def bugs_page() -> None:
    project = st.session_state["project"]
    st.title(f"{project} · Bugs")
    df = load_bugs(project)
    c1, c2, c3, c4, c5 = st.columns([2, 2, 1, 2, 3])
    states = c1.multiselect("State", STATES, default=[s for s in STATES if s in OPEN_STATES])
    areas = c2.multiselect("Area", sorted(df["Area"].unique()))
    prio = c3.multiselect("Priority", [1, 2, 3, 4])
    who = c4.multiselect("Assigned to", sorted(x for x in df["Assigned To"].unique() if x))
    text = c5.text_input("Title contains")
    view = df
    if states:
        view = view[view["State"].isin(states)]
    if areas:
        view = view[view["Area"].isin(areas)]
    if prio:
        view = view[view["Priority"].isin(prio)]
    if who:
        view = view[view["Assigned To"].isin(who)]
    if text:
        view = view[view["Title"].str.contains(text, case=False, na=False)]
    st.caption(f"{len(view)} of {len(df)} bugs")
    event = st.dataframe(view, hide_index=True, use_container_width=True, on_select="rerun",
                         selection_mode="single-row",
                         column_config={"Created": st.column_config.DatetimeColumn(format="DD MMM HH:mm"),
                                        "Changed": st.column_config.DatetimeColumn(format="DD MMM HH:mm")})
    if event.selection.rows:
        open_item(view.iloc[event.selection.rows[0]]["ID"])


def board_page() -> None:
    project = st.session_state["project"]
    st.title(f"{project} · Board")
    df = load_bugs(project)
    c1, c2 = st.columns([3, 1])
    area = c1.selectbox("Area", ["All"] + sorted(df["Area"].unique()))
    show_closed = c2.toggle("Show Closed", value=False)
    if area != "All":
        df = df[df["Area"] == area]
    counts = df["State"].value_counts()
    st.caption(" · ".join(f"{s}: {counts.get(s, 0)}" for s in STATES))
    # only columns that have cards (keeps cards readable on narrow screens); Closed behind a toggle
    lanes = [s for s in STATES if s not in ("Removed", "Closed") and counts.get(s, 0)] + (["Closed"] if show_closed else [])
    if not lanes:
        st.info("No open bugs for this filter.")
        return
    for col, state in zip(st.columns(len(lanes)), lanes):
        items = df[df["State"] == state].sort_values(["Priority", "Changed"], ascending=[True, False])
        col.markdown(f"{chip(state)} &nbsp;**{len(items)}**", unsafe_allow_html=True)
        for _, r in items.head(20).iterrows():
            with col.container(border=True):
                st.markdown(f"<small>#{r['ID']} · P{r['Priority']}{' · ⛔ blocked' if r['Blocked'] else ''}"
                            f"<br/>{r['Area']}</small>", unsafe_allow_html=True)
                st.markdown(f"<span style='font-size:0.85em'>{r['Title'][:80]}</span>", unsafe_allow_html=True)
                if st.button("Open", key=f"open-{r['ID']}", use_container_width=True):
                    open_item(r["ID"])
        if len(items) > 20:
            col.caption(f"+{len(items) - 20} more")


def item_view() -> None:
    project = st.session_state["project"]
    wid = st.number_input("Work item ID", min_value=1, step=1, value=int(st.session_state.get("wid", 1001)))
    try:
        it = client().item(project, int(wid))
    except RuntimeError as e:
        st.error(str(e))
        return
    f = it["fields"]
    if f.get("System.TeamProject") != project:
        st.warning(f"#{wid} belongs to project {f.get('System.TeamProject')}. Switch project in the sidebar.")
    st.markdown(f"### Bug {it['id']}: {f.get('System.Title')}")
    st.markdown(chip(f.get("System.State", "")) + f"&nbsp; rev {it['rev']} · {f.get('System.AreaPath')} · "
                f"{f.get('System.IterationPath')}", unsafe_allow_html=True)

    left, right = st.columns([3, 2])
    with left:
        st.subheader("Description")
        st.html(f.get("System.Description") or "<i>(empty)</i>")
        st.subheader("Repro steps")
        st.html(f.get("Microsoft.VSTS.TCM.ReproSteps") or "<i>(missing)</i>")
        st.subheader("System info")
        st.write(f.get("Microsoft.VSTS.TCM.SystemInfo") or "_(missing)_")
        st.subheader("Attachments")
        atts = [r for r in it.get("relations", []) if r.get("rel") == "AttachedFile"]
        if atts:
            st.dataframe(pd.DataFrame([{"Name": a["attributes"].get("name"), "Comment": a["attributes"].get("comment"),
                                        "Added": a["attributes"].get("authorizedDate")} for a in atts]),
                         hide_index=True)
        else:
            st.caption("No attachments")
    with right:
        st.subheader("Details")
        details = {"Priority": f.get("Microsoft.VSTS.Common.Priority"), "Severity": f.get("Microsoft.VSTS.Common.Severity"),
                   "Assigned To": (f.get("System.AssignedTo") or {}).get("displayName", "—"),
                   "Reason": f.get("System.Reason"), "Found in": f.get("Microsoft.VSTS.Build.FoundIn"),
                   "Fixed in": f.get("Microsoft.VSTS.Build.IntegrationBuild"),
                   "Environment": f.get("Custom.Environment"), "Customer impact": f.get("Custom.CustomerImpact"),
                   "Blocked": f.get("Custom.Blocked"), "Tags": f.get("System.Tags"),
                   "Created": f"{f.get('System.CreatedDate')} by {(f.get('System.CreatedBy') or {}).get('displayName')}",
                   "Changed": f"{f.get('System.ChangedDate')} by {(f.get('System.ChangedBy') or {}).get('displayName')}"}
        st.table(pd.DataFrame({"Field": list(details), "Value": [str(v) if v is not None else "—"
                                                                  for v in details.values()]}).set_index("Field"))
        with st.form("edit"):
            st.markdown("**Update**")
            cur = f.get("System.State")
            next_states = [cur] + sorted(TRANSITIONS.get(cur, set()))
            new_state = st.selectbox("State", next_states)
            ppl = people()
            names = ["(unassigned)"] + [p["unique_name"] for p in ppl if p["role"] in ("developer", "qa")]
            cur_a = (f.get("System.AssignedTo") or {}).get("uniqueName", "(unassigned)")
            new_a = st.selectbox("Assigned to", names, index=names.index(cur_a) if cur_a in names else 0)
            new_p = st.selectbox("Priority", [1, 2, 3, 4], index=[1, 2, 3, 4].index(f.get("Microsoft.VSTS.Common.Priority", 2)))
            new_b = st.checkbox("Blocked", value=f.get("Custom.Blocked") == "Yes")
            if st.form_submit_button("Save"):
                changes = {}
                if new_state != cur:
                    changes["System.State"] = new_state
                if new_a != cur_a:
                    changes["System.AssignedTo"] = "" if new_a == "(unassigned)" else new_a
                if new_p != f.get("Microsoft.VSTS.Common.Priority"):
                    changes["Microsoft.VSTS.Common.Priority"] = new_p
                if new_b != (f.get("Custom.Blocked") == "Yes"):
                    changes["Custom.Blocked"] = "Yes" if new_b else "No"
                if changes:
                    try:
                        client().patch(project, int(wid), changes, it["rev"])
                        load_bugs.clear()
                        st.success(f"Saved {', '.join(changes)}")
                        st.rerun()
                    except RuntimeError as e:
                        st.error(str(e))

    tab_c, tab_h = st.tabs(["Comments", "History"])
    with tab_c:
        with st.form("comment", clear_on_submit=True):
            txt = st.text_area("Add a comment")
            if st.form_submit_button("Post") and txt.strip():
                client().add_comment(project, int(wid), txt)
                st.rerun()
        for c in client().comments(project, int(wid)):
            with st.container(border=True):
                st.caption(f"{c['createdBy']['displayName']} · {c['createdDate']}")
                st.html(c["text"])
    with tab_h:
        for u in reversed(client().updates(project, int(wid))):
            fields = u.get("fields", {})
            when = (fields.get("System.ChangedDate") or {}).get("newValue", "")
            shown = {k: v for k, v in fields.items() if k not in ("System.ChangedDate", "System.Rev", "System.ChangedBy",
                                                                   "System.Description", "Microsoft.VSTS.TCM.ReproSteps")}
            with st.expander(f"rev {u['rev']} · {u['revisedBy']['displayName']} · {when}", expanded=u["rev"] <= 2 and False):
                st.dataframe(pd.DataFrame([{"Field": k, "Old": str(v.get("oldValue", "")), "New": str(v.get("newValue", ""))}
                                           for k, v in shown.items()]), hide_index=True, use_container_width=True)


def create_page() -> None:
    project = st.session_state["project"]
    st.title(f"{project} · New bug")
    areas = {"Alpha": ["Payments Gateway", "Checkout", "Notifications", "Ledger"],
             "Beta": ["Identity", "Search", "Reporting", "Mobile API"]}[project]
    with st.form("create"):
        title = st.text_input("Title *")
        area = st.selectbox("Area", areas)
        c1, c2, c3 = st.columns(3)
        prio = c1.selectbox("Priority", [1, 2, 3, 4], index=1)
        sev = c2.selectbox("Severity", SEVERITIES, index=2)
        env = c3.selectbox("Environment", ["Production", "Staging"])
        desc = st.text_area("Description")
        repro = st.text_area("Repro steps")
        sysinfo = st.text_input("System info (browser / app version / region)")
        tags = st.text_input("Tags (separate with ;)")
        if st.form_submit_button("Create"):
            if not title.strip():
                st.error("Title is required")
                return
            try:
                it = client().create(project, {
                    "System.Title": title, "System.AreaPath": f"{project}\\{area}",
                    "Microsoft.VSTS.Common.Priority": prio, "Microsoft.VSTS.Common.Severity": sev,
                    "Custom.Environment": env, "System.Description": f"<p>{desc}</p>" if desc else "",
                    "Microsoft.VSTS.TCM.ReproSteps": f"<div>{repro}</div>" if repro else "",
                    "Microsoft.VSTS.TCM.SystemInfo": sysinfo, "System.Tags": tags, "Custom.Blocked": "No"})
                load_bugs.clear()
                st.success(f"Created bug #{it['id']}")
                st.session_state["wid"] = it["id"]
            except RuntimeError as e:
                st.error(str(e))


# ----------------------------------------------------------------------------- shell
with st.sidebar:
    st.markdown("### 🗂️ Azure DevOps *(mock)*")
    st.caption("resolveops-demo organisation · system of record until real ADO access")
    try:
        projects = client().projects()
    except Exception as e:                      # mock API not running
        st.error(f"Mock API not reachable: {e}")
        st.stop()
    st.session_state.setdefault("project", projects[0])
    st.session_state["project"] = st.selectbox("Project", projects, index=projects.index(st.session_state["project"]))

bugs_pg = st.Page(bugs_page, title="Bugs", icon="🐞", default=True)
board_pg = st.Page(board_page, title="Board", icon="🗂️")
item_page = st.Page(item_view, title="Work item", icon="📄", url_path="item")
create_pg = st.Page(create_page, title="New bug", icon="➕")
st.navigation([bugs_pg, board_pg, item_page, create_pg]).run()
