"""Dashboard: clickable KPI cards, department & follow-up cards, readmission trends, bed-capacity impact."""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import plotly.express as px
import streamlit as st

import ui
from readmit import capacity, interventions, store

ui.setup_page("Readmission Dashboard", "📊")

live = store.worklist_df()
tasks = store.tasks_df()
hist = store.history_df()
can_nav = ui.can("view_patients")
can_track = can_nav  # tracker is open to every role that can see patients

tab_ops, tab_trend, tab_cap = st.tabs(["Overview", "Readmission trends by department", "Bed-capacity impact"])


def card_rows(items: list[dict], per_row: int = 4, small: bool = False) -> None:
    """Render info cards in rows: items = [{title, value, lines, color}]."""
    for i in range(0, len(items), per_row):
        cols = st.columns(per_row)
        for col, it in zip(cols, items[i:i + per_row]):
            with col:
                ui.card(it["title"], it["value"], it.get("lines"), it.get("color", "#2fb98a"), small=small)


# ---------------------------------------------------------------------------------------- overview
with tab_ops:
    pre = live[live["discharge_status"] == "Pre-discharge"]
    pending_high = pre[(pre["risk_tier"] == "High") & (pre["review_status"].isin(["Pending review", "More information requested"]))]
    pending_all = live[live["review_status"].isin(["Pending review", "More information requested"])]
    t_active = tasks[tasks["status"] != "Cancelled"] if not tasks.empty else tasks
    overdue = int(t_active["overdue"].sum()) if not t_active.empty else 0
    done_rate = (t_active["status"] == "Completed").mean() if not t_active.empty else 0.0
    tier_n = live["risk_tier"].value_counts()

    st.caption(f"Live data · refreshed {datetime.now():%H:%M:%S}" + (" · click a card to open the details" if can_nav else ""))
    c = st.columns(5)
    with c[0]:
        if ui.card_button("total", len(live), "Patients · view profiles", can_nav):
            ui.open_patient(None, origin="views/dashboard.py")
    for col, tier in zip(c[1:4], ["High", "Medium", "Low"]):
        with col:
            if ui.card_button(tier.lower(), int(tier_n.get(tier, 0)), f"{tier}-risk patients · by department", can_nav):
                st.session_state["cohort_tier"] = tier
                st.switch_page("views/risk_cohort.py")
    with c[4]:
        if ui.card_button("follow", f"{done_rate:.0%}", "Follow-up completion rate", can_track):
            st.switch_page("views/tracking.py")

    st.markdown("##### Needs attention today")
    escalations = int(t_active["escalate"].sum()) if not t_active.empty else 0
    c = st.columns(5)  # same 5-column grid as the cards above
    with c[0]:
        ui.kpi("Patients awaiting discharge", len(pre))
    with c[1]:
        ui.kpi("High-risk awaiting clinician review", len(pending_high))
    with c[2]:
        ui.kpi("All flags pending review", len(pending_all))
    with c[3]:
        ui.kpi("Overdue follow-up tasks", overdue)
    with c[4]:
        ui.kpi("Need escalation (3+ failed contacts)", escalations)

    st.markdown("##### Busiest departments (risk mix)")
    g = live.groupby("department").agg(n=("patient_id", "size"), avg=("risk_prob", "mean")).sort_values("n", ascending=False).head(8)
    items = []
    for dept, r in g.iterrows():
        items.append({"title": dept, "value": f"{int(r['n'])} patients", "lines": [f"Average risk {r['avg']:.1%}"]})
    card_rows(items, small=True)

    st.markdown("##### Follow-up tasks by category")
    if t_active.empty:
        st.info("No follow-up tasks yet.")
    else:
        ta = t_active[t_active["category"] != "Reminder"]
        items = []
        for cat, grp in sorted(ta.groupby("category"), key=lambda kv: -len(kv[1]))[:8]:
            done = int((grp["status"] == "Completed").sum())
            open_n = int(grp["status"].isin(store.OPEN_STATUSES).sum())
            items.append({"title": cat, "value": f"{len(grp)} tasks",
                          "lines": [f"{done} completed, {open_n} open, {int(grp['overdue'].sum())} overdue"]})
        card_rows(items, small=True)

# ---------------------------------------------------------------------------------------- trends
with tab_trend:
    if hist.empty:
        st.info("No historical data loaded. Run the demo seeding step.")
    else:
        st.caption("Historical cohort = held-out patients (under 75) from the UCI dataset, never used to train the model. "
                   "The dataset has no calendar dates, so discharge dates are **simulated** purely to demonstrate trend reporting.")
        hist["month"] = hist["discharge_date"].dt.to_period("M").dt.to_timestamp()
        overall = hist["readmitted_30d"].mean()
        dept = (hist.groupby("department").agg(discharges=("encounter_id", "size"), readmit_rate=("readmitted_30d", "mean"),
                                               predicted=("risk_prob", "mean")).reset_index())
        dept = dept[dept["discharges"] >= 60].sort_values("readmit_rate", ascending=False)

        c = st.columns(4)
        with c[0]:
            ui.kpi("Historical discharges", f"{len(hist):,}")
        with c[1]:
            ui.kpi("30-day readmission rate", f"{overall:.1%}")
        with c[2]:
            ui.kpi("Highest-rate department", f"{dept.iloc[0]['department']}", color="#d62728")
        with c[3]:
            hi = hist[hist["risk_tier"] == "High"]["readmitted_30d"].mean()
            ui.kpi("Readmission rate in model's High tier", f"{hi:.1%}")

        st.markdown("##### Readmission rate by department (observed vs. model-predicted)")
        items = []
        for r in dept.sort_values("discharges", ascending=False).head(8).itertuples():
            items.append({"title": r.department, "value": f"{r.readmit_rate:.1%}", "color": "#d62728" if r.readmit_rate > overall else "#2ca02c",
                          "lines": [f"Observed 30-day rate · {r.discharges:,} discharges", f"Model predicted {r.predicted:.1%} · hospital avg {overall:.1%}"]})
        card_rows(items)

        st.markdown("##### Does the risk tier work? Observed readmission rate by tier")
        tr_ = hist.groupby("risk_tier").agg(rate=("readmitted_30d", "mean"), n=("encounter_id", "size")).reindex(["High", "Medium", "Low"])
        c = st.columns(3)
        for col, (tier, r) in zip(c, tr_.iterrows()):
            with col:
                ui.card(f"{ui.TIER_EMOJI[tier]} {tier} tier", f"{r['rate']:.1%}", [f"{int(r['n']):,} patients · observed 30-day readmission rate"],
                        ui.TIER_COLOR[tier])

        st.markdown("##### 30-day readmission rate by month")
        sel = st.multiselect("Departments", dept["department"].tolist(),
                             default=dept.sort_values("discharges", ascending=False)["department"].head(4).tolist())
        m = hist[hist["department"].isin(sel)].groupby(["month", "department"]).agg(rate=("readmitted_30d", "mean")).reset_index()
        tot = hist.groupby("month").agg(rate=("readmitted_30d", "mean")).reset_index().assign(department="All departments")
        fig = px.line(pd.concat([m, tot]), x="month", y="rate", color="department", markers=True)
        fig.update_traces(selector=dict(name="All departments"), line=dict(color="black", width=4, dash="dot"))
        fig.update_layout(height=360, yaxis_tickformat=".0%", margin=dict(l=0, r=0, t=10, b=0), legend_title=None,
                          yaxis_title="Readmitted within 30 days", xaxis_title=None)
        st.plotly_chart(fig, width="stretch")
        with st.expander("All departments (table)"):
            st.dataframe(dept.rename(columns={"department": "Department", "discharges": "Discharges", "readmit_rate": "Observed 30-day rate",
                                              "predicted": "Mean predicted risk"}),
                         hide_index=True, width="stretch",
                         column_config={"Observed 30-day rate": st.column_config.NumberColumn(format="percent"),
                                        "Mean predicted risk": st.column_config.NumberColumn(format="percent")})

# ---------------------------------------------------------------------------------------- capacity
with tab_cap:
    st.markdown("Estimate how many readmissions - and how many **bed-days** - the intervention programme could avoid "
                "for the current cohort. Effect sizes come from the synthetic intervention table (illustrative assumptions).")
    scope = st.radio("Cohort", ["Patients awaiting discharge", "All patients on the worklist"], horizontal=True)
    with st.expander("Assumptions", expanded=True):
        a1, a2, a3 = st.columns(3)
        los = a1.number_input("Avg readmission length of stay (days)", 1.0, 20.0, 5.0, 0.5)
        cost = a2.number_input("Cost per bed-day (USD)", 200, 10000, 2000, 100)
        adh = a3.slider("Programme delivery & adherence", 0.2, 1.0, 0.7, 0.05)
        b1, b2, b3 = st.columns(3)
        beds = b1.number_input("Total staffed beds", 50, 5000, 400, 10)
        occ = b2.slider("Average occupancy", 0.5, 1.0, 0.85, 0.01)
        period = b3.number_input("Planning window (days)", 7, 365, 30, 1)

    cohort = live[live["discharge_status"] == "Pre-discharge"] if scope.startswith("Patients awaiting") else live
    catalog = interventions.load_catalog()
    cost_map = catalog.set_index("intervention_id")["est_cost_usd"].to_dict()
    recs = store.all_recommendations_df()
    by_pt = recs.groupby("patient_id")["intervention_id"].apply(list).to_dict()
    plans = []
    for r in cohort.itertuples():
        ids = by_pt.get(r.patient_id, [])
        plans.append({"risk_prob": r.risk_prob, "rrr": interventions.combined_rrr(ids, catalog),
                      "programme_cost": sum(cost_map.get(i, 0) for i in ids), "tier": r.risk_tier})
    if not plans:
        st.info("No patients in this cohort.")
    else:
        res = capacity.estimate(plans, capacity.CapacityAssumptions(los, float(cost), adh, int(beds), occ, int(period)))
        c = st.columns(4)
        with c[0]:
            ui.kpi("Expected readmissions (no programme)", f"{res['expected_readmissions_baseline']:.1f}")
        with c[1]:
            ui.kpi("Expected readmissions (with programme)", f"{res['expected_readmissions_with_programme']:.1f}")
        with c[2]:
            ui.kpi("Readmissions avoided", f"{res['avoided_readmissions']:.1f}  ({res['relative_reduction']:.0%})", color="#2ca02c")
        with c[3]:
            ui.kpi("Bed-days freed", f"{res['bed_days_freed']:.0f}  (≈{res['beds_equivalent_freed']:.1f} beds)", color="#2ca02c")
        st.write("")
        c = st.columns(4)
        with c[0]:
            ui.kpi("Share of occupied bed-days freed", f"{res['pct_of_occupied_bed_days']:.2%}")
        with c[1]:
            ui.kpi("Programme cost", f"${res['programme_cost_usd']:,.0f}")
        with c[2]:
            ui.kpi("Gross saving", f"${res['gross_saving_usd']:,.0f}")
        with c[3]:
            ui.kpi("Return on programme spend", f"{res['roi']:.1f}x")

        pdf = pd.DataFrame(plans)
        pdf["with"] = pdf["risk_prob"] * (1 - pdf["rrr"] * adh)
        by_tier = pdf.groupby("tier").agg(n=("risk_prob", "size"), baseline=("risk_prob", "sum"),
                                          with_programme=("with", "sum")).reindex(["High", "Medium", "Low"]).fillna(0)
        st.markdown("##### Expected readmissions by risk tier")
        c = st.columns(3)
        for col, (tier, r) in zip(c, by_tier.iterrows()):
            with col:
                ui.card(f"{ui.TIER_EMOJI[tier]} {tier} tier", f"{r['baseline'] - r['with_programme']:.1f} avoided",
                        [f"{int(r['n'])} patients", f"{r['baseline']:.1f} expected without programme → {r['with_programme']:.1f} with it"],
                        ui.TIER_COLOR[tier])
        st.caption("Method: expected readmissions = sum of patient risk; each patient's interventions combine multiplicatively "
                   f"(capped at {int(interventions.MAX_COMBINED_RRR * 100)}%), scaled by adherence. Bed-days freed = avoided readmissions x "
                   "average readmission LOS. These are planning estimates, not forecasts.")
