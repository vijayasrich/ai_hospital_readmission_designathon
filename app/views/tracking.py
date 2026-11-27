"""Post-discharge follow-up tracking: task board + 30-day patient monitoring.  Click a row -> that patient's follow-up tasks."""
from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

import ui
from readmit import store

ui.setup_page("Follow-up Tracker", "✅", permission="view_patients")
user = ui.current_user()
if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))

tab_tasks, tab_patients = st.tabs(["Task board", "30-day patient monitoring"])

# ------------------------------------------------------------------------------------------------ tasks
with tab_tasks:
    tasks = store.tasks_df()
    if tasks.empty:
        st.info("No follow-up tasks yet - tasks are created when a clinician approves an intervention plan.")
        st.stop()
    live = tasks[tasks["status"] != "Cancelled"]
    open_t = live[live["status"].isin(store.OPEN_STATUSES)]
    c = st.columns(5)
    with c[0]:
        ui.kpi("Open tasks", len(open_t))
    with c[1]:
        ui.kpi("Overdue", int(open_t["overdue"].sum()), color="#d62728" if open_t["overdue"].any() else None)
    with c[2]:
        ui.kpi("Need escalation (3+ failed contacts)", int(live["escalate"].sum()), color="#d62728" if live["escalate"].any() else None)
    with c[3]:
        ui.kpi("Completion rate", f"{(live['status'] == 'Completed').mean():.0%}")
    with c[4]:
        due_today = int((open_t["due_date"] == date.today().isoformat()).sum())
        ui.kpi("Due today", due_today)
    st.write("")

    f1, f2, f3, f4, f5 = st.columns([1.5, 1.3, 1.3, 1.3, 1])
    stat = f1.multiselect("Status", store.TASK_STATUSES[:-1], default=list(store.OPEN_STATUSES))
    cats = f2.multiselect("Category", sorted(live["category"].unique()))
    who = f3.multiselect("Assignee", sorted(live["assignee"].unique()))
    tier = f4.multiselect("Risk tier", ["High", "Medium", "Low"])
    only_over = f5.checkbox("Overdue only")
    t = live.copy()
    if user.get("role") == "Care Team Specialist" and user.get("specialty"):
        if st.checkbox(f"Only tasks for my role ({user['specialty']})", value=True):
            t = t[t["owner_role"] == user["specialty"]]
    if stat:
        t = t[t["status"].isin(stat)]
    if cats:
        t = t[t["category"].isin(cats)]
    if who:
        t = t[t["assignee"].isin(who)]
    if tier:
        t = t[t["risk_tier"].isin(tier)]
    if only_over:
        t = t[t["overdue"]]
    t = t[t["category"] != "Reminder"] if not cats else t
    t = t.sort_values(["escalate", "overdue", "due_date"], ascending=[False, False, True]).reset_index(drop=True)
    flag = t.apply(lambda r: "🚨 Escalate" if r["escalate"] else ("⏰ Overdue" if r["overdue"] else ""), axis=1)
    show = pd.DataFrame({
        "Flag": flag, "Task ID": t["task_id"], "Patient": t["patient_name"], "Tier": t["risk_tier"].map(lambda x: f"{ui.TIER_EMOJI[x]} {x}"),
        "Task": t["name"], "Assignee": t["assignee"], "Due": t["due_date"], "Status": t["status"], "Attempts": t["attempts"],
        "Outcome": t["outcome"].fillna("")})
    st.caption(f"{len(show)} tasks (automated reminder tasks hidden unless filtered by category). "
               "👆 Click a row to open that patient's follow-up tasks.")
    ev = st.dataframe(show, hide_index=True, width="stretch", height=420, on_select="rerun", selection_mode="single-row", key="task_table")
    pid = ui.selected_row(ev, t)
    if pid is not None:
        ui.open_patient(pid, origin="views/tracking.py", view="Follow-up tasks")

# ------------------------------------------------------------------------------------------------ patients
with tab_patients:
    pts = store.worklist_df()
    pts = pts[pts["discharge_status"] == "Discharged"].copy()
    tasks = store.tasks_df()
    if pts.empty:
        st.info("No discharged patients yet.")
    else:
        today = date.today()
        pts["day"] = pts["discharge_date"].map(lambda d: (today - date.fromisoformat(d)).days)
        if not tasks.empty:
            act = tasks[(tasks["status"] != "Cancelled") & (tasks["category"] != "Reminder")]
            agg = act.groupby("patient_id").agg(total=("task_id", "size"), done=("status", lambda s: (s == "Completed").sum()),
                                                overdue=("overdue", "sum"), escalate=("escalate", "sum"))
            pts = pts.join(agg, on="patient_id")
        for col in ("total", "done", "overdue", "escalate"):
            pts[col] = pts.get(col, 0)
            pts[col] = pts[col].fillna(0).astype(int)

        known = pts[pts["outcome_30d"] != "Monitoring"]
        c = st.columns(4)
        with c[0]:
            ui.kpi("Discharged patients tracked", len(pts))
        with c[1]:
            ui.kpi("Needing attention", int(((pts["overdue"] > 0) | (pts["escalate"] > 0)).sum()), color="#d62728")
        with c[2]:
            ui.kpi("30-day outcomes recorded", len(known))
        with c[3]:
            rate = (known["outcome_30d"].str.startswith("Readmitted")).mean() if len(known) else 0
            ui.kpi("Readmitted (of recorded)", f"{rate:.0%}")
        st.write("")
        only_att = st.checkbox("Show only patients needing attention (overdue task or escalation)", value=True)
        v = pts[(pts["overdue"] > 0) | (pts["escalate"] > 0)] if only_att else pts
        v = v.sort_values(["escalate", "overdue", "risk_prob"], ascending=False).reset_index(drop=True)
        show = pd.DataFrame({
            "Patient": v["name"], "Tier": v["risk_tier"].map(lambda x: f"{ui.TIER_EMOJI[x]} {x}"), "Department": v["department"],
            "Discharged": v["discharge_date"], "Day of 30": v["day"].clip(upper=30),
            "Tasks done": v["done"].astype(str) + " / " + v["total"].astype(str), "Overdue": v["overdue"],
            "Escalations": v["escalate"], "30-day outcome": v["outcome_30d"]})
        st.caption("👆 Click a row to open that patient's follow-up tasks.")
        ev2 = st.dataframe(show, hide_index=True, width="stretch", height=400, on_select="rerun", selection_mode="single-row",
                           key="pt_track_table", column_config={"Day of 30": st.column_config.ProgressColumn(min_value=0, max_value=30, format="%d")})
        pid2 = ui.selected_row(ev2, v)
        if pid2 is not None:
            ui.open_patient(pid2, origin="views/tracking.py", view="Follow-up tasks")
