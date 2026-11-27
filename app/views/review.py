"""Clinician-in-the-loop review queue: pick a patient to open their profile and approve / override."""
from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

import ui
from readmit import store

ui.setup_page("Clinician Review", "🩺", permission="review")

if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))

st.markdown("Every **High**- and **Medium**-risk flag needs a clinician decision before its interventions are released to the "
            "care team. Approved items automatically become follow-up tasks; anything you reject is never actioned.")
if not ui.is_clinician():
    st.warning("You are signed in as a **Care Coordinator** - this screen is read-only. Sign in with a clinician account to approve plans.", icon="🔒")

df = store.worklist_df()
pending_status = ["Pending review", "More information requested"]
mode = st.radio("Queue", ["Awaiting review", "Already reviewed"], horizontal=True)
if mode == "Awaiting review":
    q = df[df["review_status"].isin(pending_status)]
    # patients still in hospital first, then by priority
    q = q.assign(_pre=(q["discharge_status"] == "Pre-discharge")).sort_values(["_pre", "priority_score"], ascending=False)
else:
    q = df[df["review_status"].isin(["Approved", "Approved with changes", "Flag overridden"])].sort_values("priority_score", ascending=False).head(200)

if q.empty:
    st.success("🎉 Nothing in this queue.")
    st.stop()

c = st.columns(3)
with c[0]:
    ui.kpi("In this queue", len(q))
with c[1]:
    ui.kpi("High-risk (mandatory review)", int((q["risk_tier"] == "High").sum()), color="#d62728")
with c[2]:
    ui.kpi("Leaving today / overdue", int((q["discharge_date"] <= date.today().isoformat()).sum()))
st.write("")

q = q.reset_index(drop=True)
show = pd.DataFrame({
    "Patient": q["name"], "Age": q["age"], "Department": q["department"], "Doctor": q["doctor"].fillna("-"),
    "Tier": q["risk_tier"].map(lambda t: f"{ui.TIER_EMOJI[t]} {t}"), "Risk %": ui.risk_col(q),
    "Discharge": q["discharge_date"], "Review status": q["review_status"]})
st.caption("Select a patient (radio button) to open their profile and review the plan." if mode == "Awaiting review"
           else "Select a patient to open their profile and see the decision.")
ev = st.dataframe(show, hide_index=True, width="stretch", height=460, on_select="rerun", selection_mode="single-row",
                  key=f"review_queue_{mode}", column_config={"Risk %": ui.RISK_COLUMN, "Age": st.column_config.NumberColumn(format="%d")})
pid = ui.selected_row(ev, q)
if pid is not None:
    ui.open_patient(pid, origin="views/review.py", review=True)
