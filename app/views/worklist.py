"""Risk-based, prioritized worklist for care coordinators."""
from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

import ui
from readmit import store

ui.setup_page("Prioritized Worklist", "📋", permission="view_patients")
st.caption("Patients ranked by **priority = 75% relative readmission risk + 25% discharge urgency** (patients leaving today rank first). "
           "**Risk %** is the model's estimated chance of readmission within 30 days.")

df = store.worklist_df()
if df.empty:
    st.info("No patients yet. Use **Add Patient Data** to add some.")
    st.stop()

today = date.today().isoformat()
f1, f2, f3, f4, f5 = st.columns([1.2, 1.2, 1.2, 1.4, 1.6])
view = f1.selectbox("Cohort", ["Awaiting discharge", "Recently discharged", "Everyone"])
tiers = f2.multiselect("Risk tier", ["High", "Medium", "Low"], default=["High", "Medium"])
status = f3.multiselect("Review status", sorted(df["review_status"].unique()), default=[])
depts = f4.multiselect("Department", sorted(df["department"].unique()), default=[])
q = f5.text_input("Search name / ID", "")

d = df.copy()
if view == "Awaiting discharge":
    d = d[d["discharge_status"] == "Pre-discharge"]
elif view == "Recently discharged":
    d = d[d["discharge_status"] == "Discharged"]
if tiers:
    d = d[d["risk_tier"].isin(tiers)]
if status:
    d = d[d["review_status"].isin(status)]
if depts:
    d = d[d["department"].isin(depts)]
if q:
    d = d[d["name"].str.contains(q, case=False, regex=False) | d["patient_id"].astype(str).str.contains(q, regex=False)]
d = d.sort_values(["priority_score", "risk_prob"], ascending=False).reset_index(drop=True)
d.insert(0, "rank", d.index + 1)

c = st.columns(4)
with c[0]:
    ui.kpi("Patients shown", len(d))
with c[1]:
    ui.kpi("High risk", int((d["risk_tier"] == "High").sum()), color="#d62728")
with c[2]:
    ui.kpi("Awaiting clinician review", int(d["review_status"].isin(["Pending review", "More information requested"]).sum()))
with c[3]:
    ui.kpi("Leaving today", int((d["discharge_date"] == today).sum()))
st.write("")

show = pd.DataFrame({
    "#": d["rank"], "Priority": d["priority_score"].round(0), "Patient": d["name"], "Age": d["age"],
    "Department": d["department"], "Doctor": d["doctor"].fillna("-"),
    "Tier": d["risk_tier"].map(lambda t: f"{ui.TIER_EMOJI[t]} {t}"), "Risk %": ui.risk_col(d),
    "Discharge": d["discharge_date"], "Main risk drivers": d["top_drivers"],
    "Suggested interventions": d["suggested_interventions"], "Clinician review": d["review_status"],
})
event = st.dataframe(
    show, hide_index=True, width="stretch", height=440, on_select="rerun", selection_mode="single-row", key="worklist_table",
    column_config={
        "Priority": st.column_config.ProgressColumn("Priority", format="%d", min_value=0, max_value=100),
        "Risk %": ui.RISK_COLUMN,
        "Age": st.column_config.NumberColumn(format="%d"),
        "Main risk drivers": st.column_config.TextColumn(width="large"),
        "Suggested interventions": st.column_config.TextColumn(width="large"),
    })
st.download_button("⬇️ Export worklist (CSV)", show.to_csv(index=False), "worklist.csv", "text/csv")

st.caption("👆 Click a patient row to open their full profile: risk details, drivers, clinical summary, follow-up tasks and communication.")
pid = ui.selected_row(event, d)
if pid is not None:
    ui.open_patient(pid, origin="views/worklist.py")
