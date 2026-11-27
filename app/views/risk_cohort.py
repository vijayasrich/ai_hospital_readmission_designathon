"""Risk cohort: patients of one risk tier, grouped department by department (opened from the dashboard cards)."""
from __future__ import annotations

import pandas as pd
import streamlit as st

import ui
from readmit import store

TIERS = ["High", "Medium", "Low"]
ui.setup_page("Risk cohort", "🎯", permission="view_patients")

tier = st.session_state.get("cohort_tier", "High")
if tier not in TIERS:
    tier = "High"
top = st.columns([1.2, 3, 3], vertical_alignment="center")
if top[0].button("← Dashboard"):
    st.switch_page("views/dashboard.py")
scope = top[1].selectbox("Patients", ["All patients", "Awaiting discharge", "Discharged"], label_visibility="collapsed")

df = store.worklist_df()
d = df[df["risk_tier"] == tier]
if scope == "Awaiting discharge":
    d = d[d["discharge_status"] == "Pre-discharge"]
elif scope == "Discharged":
    d = d[d["discharge_status"] == "Discharged"]

color = ui.TIER_COLOR[tier]
st.markdown(f"### {ui.TIER_EMOJI[tier]} {tier}-risk patients by department")
if d.empty:
    st.info(f"No {tier.lower()}-risk patients in this view.")
    st.stop()

pending = d["review_status"].isin(["Pending review", "More information requested"])
c = st.columns(4)
with c[0]:
    ui.kpi(f"{tier}-risk patients", len(d), color=color)
with c[1]:
    ui.kpi("Departments involved", d["department"].nunique())
with c[2]:
    ui.kpi("Average risk", f"{d['risk_prob'].mean():.1%}")
with c[3]:
    ui.kpi("Awaiting clinician review", int(pending.sum()))
st.write("")

by_dept = (d.groupby("department").agg(n=("patient_id", "size"), avg=("risk_prob", "mean"),
                                       waiting=("review_status", lambda s: int(s.isin(["Pending review", "More information requested"]).sum())))
           .sort_values("n", ascending=False))

st.markdown("##### Department summary")
items = list(by_dept.iterrows())
for i in range(0, len(items), 4):
    cols = st.columns(4)
    for col, (dept, r) in zip(cols, items[i:i + 4]):
        with col:
            ui.card(dept, f"{int(r['n'])} patients", [f"Average risk {r['avg']:.1%}", f"{int(r['waiting'])} awaiting clinician review"], color)

st.markdown("##### Patients (click a row to open the profile)")
chosen = None
for k, (dept, r) in enumerate(items):
    sub = d[d["department"] == dept].sort_values("risk_prob", ascending=False).reset_index(drop=True)
    with st.expander(f"{dept} · {len(sub)} patient(s)", expanded=(k == 0)):
        show = pd.DataFrame({
            "Patient": sub["name"], "Age": sub["age"], "Doctor": sub["doctor"].fillna("-"), "Risk %": ui.risk_col(sub),
            "Discharge": sub["discharge_date"], "Status": sub["discharge_status"].map({"Pre-discharge": "Awaiting discharge", "Discharged": "Discharged"}),
            "Clinician review": sub["review_status"], "Main risk drivers": sub["top_drivers"]})
        ev = st.dataframe(show, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                          key=f"cohort_{tier}_{dept}", height=min(400, 38 * len(show) + 40),
                          column_config={"Risk %": ui.RISK_COLUMN, "Age": st.column_config.NumberColumn(format="%d"),
                                         "Main risk drivers": st.column_config.TextColumn(width="large")})
        sel = ui.selected_row(ev, sub)
        if sel is not None and chosen is None:
            chosen = sel
if chosen is not None:
    ui.open_patient(chosen, origin="views/risk_cohort.py")
