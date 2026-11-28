import os

import httpx
import streamlit as st

st.set_page_config(page_title="Order development platform", layout="wide")
API = os.getenv("API_URL", "http://localhost:8000")


def call(method, path, body=None):
    try:
        result = httpx.request(method, API + path, headers=headers, json=body, timeout=15)
        result.raise_for_status()
        return result.json()
    except httpx.HTTPStatusError as exc:
        st.error(f"Request failed ({exc.response.status_code}): {exc.response.text[:400]}")
    except httpx.HTTPError as exc:
        st.error(f"Backend unavailable: {exc}")
    st.stop()


headers = {}
options = call("GET", "/options")
st.sidebar.title("Development platform")
person = st.sidebar.selectbox("Synthetic identity", options["identities"])
team = st.sidebar.selectbox("Team", options["identities"][person])
headers = {"X-Identity": person, "X-Team": team}
role = options["identities"][person][team]
st.sidebar.caption(f"Role · {role}")
page = st.sidebar.radio("Workspace", ["Runs", "Submit work", "Monitoring"])
st.sidebar.button("Refresh")
if page == "Submit work":
    st.title("Submit a work item")
    items = {item["title"]: item for item in options["work_items"]}
    choice = st.selectbox("Work item", [*items, "Custom specification"])
    item = items.get(choice, {"id": "custom_order", "title": "", "risk": "normal", "description": "", "acceptance_criteria": []})
    with st.form("submit-" + choice):
        item_id = st.text_input("Work item ID", item["id"])
        title = st.text_input("Title", item["title"])
        spec = st.text_area("Specification", item["description"])
        criteria = st.text_area("Acceptance criteria, one per line", "\n".join(item["acceptance_criteria"]))
        risk = st.selectbox("Risk", ["normal", "high"], index=int(item["risk"] == "high"))
        scenario = st.selectbox("Demonstration scenario", ["normal", "repair", "missing", "security", "denied", "traversal"])
        if st.form_submit_button("Submit workflow", type="primary"):
            response = call("POST", "/runs", {"item": {"id": item_id, "title": title, "description": spec,
                            "acceptance_criteria": criteria.splitlines(), "risk": risk}, "scenario": scenario})
            st.success("Queued " + response["id"])
elif page == "Monitoring":
    st.title("Workflow monitoring")
    data = call("GET", "/monitor")
    cols = st.columns(4)
    cols[0].metric("Running", data["runs"].get("running", 0) + data["runs"].get("merging", 0))
    cols[1].metric("Queued", data["runs"].get("queued", 0))
    cols[2].metric("Available workers", sum(w["available"] for w in data["workers"]))
    rate = data["workflow_success_rate"]
    cols[3].metric("Success rate", "—" if rate is None else f"{rate:.0%}")
    st.subheader("Execution metrics")
    st.json({k: v for k, v in data.items() if k not in {"agent_times", "jobs", "workers", "workflow_success_rate"}})
    for label, key in [("Worker heartbeats", "workers"), ("Workflow jobs", "jobs"), ("Agent durations", "agent_times")]:
        st.subheader(label)
        st.dataframe(data[key], width="stretch")
else:
    st.title("Workflow runs")
    rows = call("GET", "/runs")
    if not rows:
        st.info("Submit a work item to start a run for this team.")
        st.stop()
    runs = {r["id"]: r for r in rows}
    rid = st.selectbox("Inspect run", runs, format_func=lambda r: f"{runs[r]['title']} · {runs[r]['status']} · {r[:8]}")
    d = call("GET", "/runs/" + rid)
    st.caption(f"{rid} · {d['developer']} · {team}")
    a, b, c = st.columns(3)
    a.metric("Status", d["status"])
    b.metric("Graph stage", d["stage"])
    c.metric("Repairs", d["state"].get("retry_count", 0))
    if d["worker"]:
        st.write("Executing worker", d["worker"])
    tabs = st.tabs(["Review", "Agent activity", "Tools & knowledge", "Validation & code", "Jobs & history"])
    with tabs[0]:
        gate = d.get("gate")
        if gate:
            st.subheader("Implementation plan" if gate["kind"] == "design" else "Simulated pull request")
            if gate["kind"] == "code":
                st.code(d["state"].get("diff", ""), language="diff")
            st.json(gate)
            if role == "reviewer":
                with st.form("review-" + gate["id"]):
                    action = st.radio("Decision", ["approve", "changes", "reject"], horizontal=True)
                    comment = st.text_area("Review notes or contract owner resolution")
                    if st.form_submit_button("Submit review", type="primary"):
                        call("POST", f"/runs/{rid}/review", {"interrupt_id": gate["id"], "version": gate["version"],
                             "action": action, "comment": comment})
                        st.rerun()
            else:
                st.info("Select the team reviewer identity to record a decision.")
        else:
            st.write("Current status", d["status"])
        st.json(d["item"])
        if d["status"] in {"queued", "running", "design_review", "code_review"} and (person == d["developer"] or role == "reviewer"):
            if st.button("Cancel workflow"):
                call("POST", f"/runs/{rid}/cancel")
                st.rerun()
    with tabs[1]:
        for e in d["events"]:
            if e["kind"] == "agent":
                v = e["data"]
                with st.expander(f"{v['role']} · {v['mode']} · {v['seconds']:.2f}s · event {e['id']}"):
                    st.json(v)
    with tabs[2]:
        for e in d["events"]:
            if e["kind"] == "tool":
                v = e["data"]
                with st.expander(f"{v['role']} · {v['name']} · {'allowed' if v['allowed'] else 'denied'} · {e['id']}"):
                    st.json(v)
    with tabs[3]:
        state = d["state"]
        st.write(state.get("pull_request_id", "Awaiting candidate"))
        if state.get("diff"):
            st.code(state["diff"], language="diff")
        st.json({k: state.get(k) for k in ("code_revision", "target_revision", "test_results", "security_results",
                                            "validation", "findings", "feedback", "final_approval")})
    with tabs[4]:
        st.dataframe(d["jobs"], width="stretch")
        st.json([e for e in d["events"] if e["kind"] not in {"agent", "tool"}], expanded=False)
