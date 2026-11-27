"""Patient Profile: patient list (add / edit / delete) and the full profile of one patient."""
from __future__ import annotations

import html
import re
from datetime import date, timedelta

import pandas as pd
import streamlit as st

import ui
from readmit import interventions, pipeline, staff, store
from readmit.explain import FEATURE_TITLES, describe
from readmit.i18n import LANGUAGES

SECTIONS = ["Risk details", "Clinical summary", "Follow-up tasks", "Communication"]
PENDING = ["Pending review", "More information requested"]

user = ui.current_user()
pid = st.session_state.get("selected_patient")
p = store.get_patient(pid) if pid else None
if pid and p is None:  # deleted or unknown
    st.session_state["selected_patient"] = pid = None
ui.setup_page("Patient Profile" if p else "Patients", "🧑‍⚕️", permission="view_patients")
if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))


def open_in_profile(patient_id: int, section: str = "Risk details", origin: str | None = None, review: bool = False) -> None:
    st.session_state.update(selected_patient=patient_id, profile_section=section, profile_origin=origin, profile_review=review)
    st.rerun()


# ------------------------------------------------------------------------------------------------ list mode
if p is None:
    df = store.worklist_df()
    c = st.columns([2.2, 2, 1.6, 1.5, 1.1], vertical_alignment="bottom")
    q = c[0].text_input("Search", placeholder="Name or ID")
    depts = c[1].multiselect("Department", sorted(df["department"].unique()) if not df.empty else [])
    tiers = c[2].multiselect("Risk tier", ["High", "Medium", "Low"])
    stat = c[3].selectbox("Status", ["All patients", "Awaiting discharge", "Discharged"])
    if ui.can("intake") and c[4].button("➕ Add patient", type="primary", width="stretch"):
        st.switch_page("views/intake.py")
    if df.empty:
        st.info("No patients yet. Use **Add patient** to create one.")
        st.stop()
    d = df.copy()
    if q:
        d = d[d["name"].str.contains(q, case=False, regex=False) | d["patient_id"].astype(str).str.contains(q, regex=False)]
    if depts:
        d = d[d["department"].isin(depts)]
    if tiers:
        d = d[d["risk_tier"].isin(tiers)]
    if stat == "Awaiting discharge":
        d = d[d["discharge_status"] == "Pre-discharge"]
    elif stat == "Discharged":
        d = d[d["discharge_status"] == "Discharged"]
    d = d.sort_values("name").reset_index(drop=True)
    st.caption(f"{len(d)} of {len(df)} patients · click a row to open the profile (edit and delete are inside the profile).")
    show = pd.DataFrame({
        "Patient": d["name"], "Age": d["age"], "Gender": d["gender"], "Department": d["department"], "Doctor": d["doctor"].fillna("-"),
        "Tier": d["risk_tier"].map(lambda t: f"{ui.TIER_EMOJI[t]} {t}"), "Risk %": ui.risk_col(d),
        "Discharge": d["discharge_date"], "Status": d["discharge_status"].map({"Pre-discharge": "Awaiting discharge", "Discharged": "Discharged"}),
        "Clinician review": d["review_status"]})
    ev = st.dataframe(show, hide_index=True, width="stretch", height=520, on_select="rerun", selection_mode="single-row",
                      key="patient_list", column_config={"Risk %": ui.RISK_COLUMN, "Age": st.column_config.NumberColumn(format="%d")})
    sel = ui.selected_row(ev, d)
    if sel is not None:
        open_in_profile(sel)
    st.stop()


# ------------------------------------------------------------------------------------------------ dialogs
@st.dialog("Edit patient")
def edit_dialog(p: dict) -> None:
    name = st.text_input("Patient name *", p["name"])
    a, b = st.columns(2)
    age = a.number_input("Age (years) *", 0, 120, int(p["age"]), step=1)
    gender = b.selectbox("Gender", ["Female", "Male"], index=["Female", "Male"].index(p["gender"]) if p["gender"] in ("Female", "Male") else 0)
    a, b = st.columns(2)
    dept_opts = staff.DEPARTMENTS if p["department"] in staff.DEPARTMENTS else [p["department"], *staff.DEPARTMENTS]
    dept = a.selectbox("Department", dept_opts, index=dept_opts.index(p["department"]))
    docs = staff.doctors_for(dept)
    if p["doctor"] and p["doctor"] not in docs:
        docs = [p["doctor"], *docs]
    doctor = b.selectbox("Attending doctor", docs, index=docs.index(p["doctor"]) if p["doctor"] in docs else 0)
    a, b, c = st.columns(3)
    dd = a.date_input("Planned discharge date" if p["discharge_status"] == "Pre-discharge" else "Discharge date",
                      value=date.fromisoformat(p["discharge_date"]))
    lang_keys = list(LANGUAGES.keys())
    lang = b.selectbox("Patient's language", lang_keys, index=lang_keys.index(p["language"]) if p["language"] in lang_keys else 0,
                       format_func=lambda k: LANGUAGES[k])
    phone = c.text_input("Phone", p["phone"] or "")
    if (age != p["age"] or gender != p["gender"] or dept != p["department"]) and p.get("raw"):
        st.info("Changing age, gender or department re-scores the readmission risk.", icon="🔁")
    if st.button("💾 Save changes", type="primary", width="stretch"):
        if len(name.strip()) < 3:
            st.error("Patient name is required.")
        elif not re.fullmatch(r"\+?[\d\s\-]{8,16}", phone.strip()):
            st.error("Enter a valid phone number.")
        else:
            msg = pipeline.update_patient_details(p["patient_id"], user["name"], name=name, age=int(age), gender=gender,
                                                  department=dept, doctor=doctor, discharge_date=dd, language=lang,
                                                  phone=phone.strip(), model=ui.get_model())
            st.session_state["flash"] = f"Saved changes for {name.strip()}. {msg}"
            st.rerun()


@st.dialog("Delete patient")
def delete_dialog(p: dict) -> None:
    st.warning(f"This permanently removes **{p['name']}** with their recommendations, follow-up tasks, reviews and messages. "
               "The deletion is recorded in the audit trail.", icon="⚠️")
    ok = st.checkbox("Yes, delete this patient")
    a, b = st.columns(2)
    if a.button("🗑️ Delete", type="primary", disabled=not ok, width="stretch"):
        store.delete_patient(p["patient_id"], user["name"])
        st.session_state.update(selected_patient=None, profile_origin=None, profile_review=False,
                                flash=f"Deleted patient {p['name']}.")
        st.rerun()
    if b.button("Cancel", width="stretch"):
        st.rerun()


# ------------------------------------------------------------------------------------------------ top bar
origin = st.session_state.get("profile_origin")
can_edit = ui.can("manage_patients")
bar = st.columns([1.3, 1, 1, 4])
if bar[0].button("👥 All patients", width="stretch"):
    st.session_state.update(selected_patient=None, profile_origin=None, profile_review=False)
    st.rerun()
if can_edit and bar[1].button("✏️ Edit", width="stretch"):
    edit_dialog(p)
if can_edit and bar[2].button("🗑️ Delete", width="stretch"):
    delete_dialog(p)

f = p["features"]
imputed = set(f.get("_imputed", []))
model = ui.get_model()
status_txt = "Awaiting discharge" if p["discharge_status"] == "Pre-discharge" else "Discharged"

# ------------------------------------------------------------------------------------------------ header card
st.markdown(
    f'<div class="phdr"><div class="avatar">{html.escape(ui.first_letter(p["name"]))}</div><div>'
    f'<div class="nm">{html.escape(p["name"])}</div>'
    f'<div style="margin:6px 0">{ui.badge(p["risk_tier"])} <span class="chip">{html.escape(p["review_status"])}</span>'
    f'<span class="chip">{status_txt}</span></div>'
    f'<div class="meta">🎂 <b>{p["age"]} years</b> · {p["gender"]} · 🏥 {html.escape(p["department"])} · '
    f'🩺 Attending: <b>{html.escape(p["doctor"] or "Not assigned")}</b></div>'
    f'<div class="meta">ID {p["patient_id"]} · Patient no. {p["patient_nbr"]} · Language {p["language"].upper()} · 📱 {html.escape(p["phone"] or "-")}</div>'
    f'</div></div>', unsafe_allow_html=True)

c = st.columns(4)
with c[0]:
    ui.kpi("30-day readmission risk", f"{p['risk_prob']:.1%}", color=ui.TIER_COLOR[p["risk_tier"]])
with c[1]:
    ui.kpi("Worklist priority", f"{p['priority_score']:.0f} / 100")
with c[2]:
    ui.kpi("Planned discharge" if p["discharge_status"] == "Pre-discharge" else "Discharged on", p["discharge_date"])
with c[3]:
    ui.kpi("30-day outcome", p["outcome_30d"])
st.write("")

if p["risk_tier"] != p["model_tier"]:
    st.info(f"A clinician overrode the model's **{p['model_tier']}** tier to **{p['risk_tier']}**.", icon="✍️")

# ------------------------------------------------------------------------------------------------ clinician decision
pending = p["review_status"] in PENDING
review_mode = bool(st.session_state.get("profile_review")) and ui.can("review")
if pending and ui.can("review") and not review_mode:
    a, b = st.columns([3, 1], vertical_alignment="center")
    a.warning("This flag has **not yet been reviewed by a clinician** - interventions remain *proposed* until approved.", icon="⏳")
    if b.button("🩺 Review now", type="primary", width="stretch"):
        st.session_state["profile_review"] = True
        st.rerun()
elif pending and not ui.can("review"):
    st.warning("Awaiting clinician review - interventions remain *proposed* until approved.", icon="⏳")

if review_mode:
    recs = store.recommendations_df(pid)
    catalog = interventions.load_catalog()
    with st.container(border=True):
        st.markdown(f"### 🩺 Clinician decision - {p['name']}")
        if not pending:
            st.success(f"Already reviewed: **{p['review_status']}**.")
            for r in recs.itertuples():
                mark = {"Approved": "✅ Approved", "Rejected": "🚫 Rejected"}.get(r.decision, r.decision)
                st.markdown(f"- {ui.CATEGORY_ICON.get(r.category, '•')} **{r.name}** - {mark}")
            rv = store.reviews_df(pid)
            if not rv.empty:
                st.dataframe(rv[["ts", "reviewer", "decision", "original_tier", "final_tier", "note"]], hide_index=True, width="stretch")
        else:
            st.caption("Tick the interventions you approve (**Approve plan**), or disagree with the model (**Override risk flag**).")
            with st.form(f"review_form_{pid}"):
                approved = {}
                for r in recs.itertuples():
                    approved[r.rec_id] = st.checkbox(
                        f"{ui.CATEGORY_ICON.get(r.category, '•')} **{r.name}** - {r.owner_role}, due {r.due_date}",
                        value=True, key=f"chk_{r.rec_id}")
                    st.caption(f"↳ {r.rationale}")
                have = set(recs["intervention_id"])
                extra_opts = catalog[~catalog["intervention_id"].isin(have)]
                extra = st.multiselect("Add intervention(s) the model did not suggest", extra_opts["intervention_id"].tolist(),
                                       format_func=lambda i: catalog.set_index("intervention_id").loc[i, "name"])
                note = st.text_area("Clinical note (required if you change the plan, override the flag or request information)",
                                    placeholder="e.g. Patient lives with daughter who manages medicines - home visit not needed.")
                ov_tier = st.selectbox("If overriding the flag, set final risk tier to", ["Medium", "Low"], index=1)
                b1, b2, b3, _ = st.columns([1, 1.2, 1, 1.6])
                approve = b1.form_submit_button("✅ Approve plan", type="primary")
                override = b2.form_submit_button("⚠️ Override risk flag")
                info = b3.form_submit_button("❓ Need info")
            if approve or override or info:
                chosen = [rid for rid, v in approved.items() if v]
                changed = len(chosen) != len(approved) or bool(extra)
                if (override or info or changed) and not note.strip():
                    st.error("Please add a clinical note explaining this decision.")
                else:
                    if approve:
                        dd = date.fromisoformat(p["discharge_date"])
                        added = []
                        for i in extra:
                            row = catalog.set_index("intervention_id").loc[i]
                            added.append({"intervention_id": i, "name": row["name"], "category": row["category"],
                                          "owner_role": row["owner_role"],
                                          "due_date": (dd + timedelta(days=max(1, -(-int(row["due_hours"]) // 24)))).isoformat()})
                        store.review_patient(pid, user["name"], "approve", note.strip(), chosen, added)
                        msg = f"Plan approved for {p['name']}: {len(chosen) + len(added)} follow-up task(s) created."
                    elif override:
                        store.review_patient(pid, user["name"], "override", note.strip(), override_tier=ov_tier)
                        msg = f"Risk flag overridden for {p['name']} (final tier: {ov_tier}). Logged in the audit trail."
                    else:
                        store.review_patient(pid, user["name"], "info", note.strip())
                        msg = f"Information requested for {p['name']}."
                    st.session_state["flash"] = msg
                    st.session_state["profile_review"] = False
                    if origin == "views/review.py":
                        st.switch_page("views/review.py")
                    st.rerun()
    st.write("")

# ------------------------------------------------------------------------------------------------ sections
st.session_state.setdefault("profile_section", SECTIONS[0])
section = st.segmented_control("Section", SECTIONS, key="profile_section", label_visibility="collapsed") or SECTIONS[0]

if section == "Risk details":
    g, d = st.columns([1, 1.7], gap="large")
    with g:
        st.plotly_chart(ui.gauge(p["risk_prob"], p["model_tier"]), width="stretch", key=f"g_{pid}")
        st.markdown(f"**Model tier: {p['model_tier']}**  \nScore **{p['risk_prob']:.1%}** · Medium ≥ {model.med_thr:.1%}, "
                    f"High ≥ {model.high_thr:.1%}.  \nThis patient is in the **top {max(100 - p['risk_pct'], 1):.0f}%** of risk scores.")
    with d:
        st.markdown("**Why is this patient at risk?**")
        st.plotly_chart(ui.driver_chart(p["drivers"]), width="stretch", key=f"d_{pid}")
        st.caption("Red raises predicted risk, green lowers it. Contributions are exact TreeSHAP values from the model, shown as approximate "
                   "percentage points. They describe associations in the data, not causes.")
    drivers = pd.DataFrame(p["drivers"])
    if not drivers.empty:
        st.dataframe(pd.DataFrame({
            "Driver": drivers["title"], "Patient's value": drivers["text"],
            "Effect": drivers["direction"].map({"raises": "⬆️ raises risk", "lowers": "⬇️ lowers risk"}),
            "Approx. impact (pts)": drivers["impact_pts"]}),
            hide_index=True, width="stretch", column_config={"Approx. impact (pts)": st.column_config.NumberColumn(format="%+.1f")})

elif section == "Clinical summary":
    def line(key: str, text: str | None = None) -> str:
        val = text if text is not None else describe(key, f.get(key))
        mark = " †" if key in imputed else ""
        return f"- **{FEATURE_TITLES.get(key, key)}:** {val}{mark}"

    cols = st.columns(3, gap="large")
    with cols[0]:
        st.markdown("##### Admission")
        st.markdown("\n".join([
            line("department", f.get("department")), f"- **Attending doctor:** {p['doctor'] or 'Not assigned'}",
            f"- **Admitted:** {p['admit_date']}",
            f"- **{'Planned discharge' if p['discharge_status'] == 'Pre-discharge' else 'Discharged'}:** {p['discharge_date']}",
            f"- **Length of stay:** {describe('time_in_hospital', f.get('time_in_hospital'))}",
            line("admission_type", f.get("admission_type")), line("admission_source", f.get("admission_source")),
            line("discharge_group", f.get("discharge_group"))]))
        st.markdown("##### Demographics & coverage")
        st.markdown("\n".join([
            f"- **Age:** {p['age']} years", f"- **Gender:** {f.get('gender')}", f"- **Race:** {f.get('race')}",
            line("payer_group", f.get("payer_group"))]))
    with cols[1]:
        st.markdown("##### Diagnoses & tests")
        st.markdown("\n".join([
            line("primary_dx_group"), line("number_diagnoses"), line("n_dx_groups"),
            line("A1Cresult"), line("max_glu_serum"), line("num_lab_procedures"), line("num_procedures")]))
        st.markdown("##### Medications")
        st.markdown("\n".join([
            line("num_medications"), line("n_active_diabetes_meds"), line("insulin"), line("n_med_changes"), line("change")]))
    with cols[2]:
        st.markdown("##### Prior hospital use (past year)")
        st.markdown("\n".join([
            line("number_inpatient"), line("number_emergency"), line("number_outpatient"), line("prior_visits_total")]))
        if imputed:
            st.markdown("##### Data quality")
            names = ", ".join(FEATURE_TITLES.get(k, k).lower() for k in sorted(imputed))
            st.info(f"† The source record had no usable value for: **{names}**. A value was estimated from similar patients. "
                    "Treat these fields with caution.", icon="🧩")
        else:
            st.success("All key fields were present in the source record.", icon="✅")

elif section == "Follow-up tasks":
    tasks = store.tasks_df(pid)
    tasks = tasks[tasks["status"] != "Cancelled"].reset_index(drop=True) if not tasks.empty else tasks
    if tasks.empty:
        st.info("No follow-up tasks yet - they are created once a clinician approves the plan.")
    else:
        done = int((tasks["status"] == "Completed").sum())
        st.markdown(f"**{done} of {len(tasks)} tasks completed** · {int(tasks['overdue'].sum())} overdue · "
                    f"{int(tasks['escalate'].sum())} needing escalation")
        t_show = pd.DataFrame({
            "Task": tasks["name"], "Type": tasks["category"], "Assignee": tasks["assignee"], "Due": tasks["due_date"],
            "Status": tasks["status"], "Attempts": tasks["attempts"], "Outcome": tasks["outcome"].fillna(""),
            "Overdue": tasks["overdue"].map({True: "⏰ Overdue", False: ""})})
        ev = st.dataframe(t_show, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row", key=f"pt_tasks_{pid}")
        rows = ev.selection.rows if ev is not None and hasattr(ev, "selection") else []
        if not rows:
            st.caption("👆 Select a task to log a call, update its status or record the outcome.")
        else:
            row = tasks.iloc[rows[0]]
            tid = int(row["task_id"])
            l, r = st.columns([1.3, 1])
            with l:
                st.markdown(f"#### {ui.CATEGORY_ICON.get(row['category'], '')} {row['name']}")
                st.caption(f"Assignee **{row['assignee']}** · due **{row['due_date']}**")
                with st.form(f"task_form_{tid}"):
                    new_status = st.selectbox("New status", store.TASK_STATUSES, index=store.TASK_STATUSES.index(row["status"]))
                    outcome = st.selectbox("Outcome", ["", "Patient stable", "Symptoms escalated to clinician", "Medication issue resolved",
                                                       "Appointment booked", "Appointment attended", "Patient declined", "Wrong number / unreachable"])
                    note = st.text_input("Note", placeholder="What happened? Who was spoken to?")
                    save = st.form_submit_button("💾 Save update", type="primary", disabled=not ui.can("update_tasks"))
                if save:
                    if new_status == row["status"] and not note:
                        st.warning("Nothing to update.")
                    else:
                        store.update_task(tid, new_status, user["name"], note, outcome or None)
                        st.session_state["flash"] = ("Task updated - 3 failed contact attempts: escalated to the clinical team."
                                                     if new_status == "Unable to reach" and row["attempts"] + 1 >= store.MAX_ATTEMPTS
                                                     else "Task updated.")
                        st.rerun()
            with r:
                st.markdown("**Task history**")
                st.dataframe(store.task_events_df(tid), hide_index=True, width="stretch")
    if p["discharge_status"] == "Discharged":
        with st.expander("Record 30-day outcome"):
            opts = ["Monitoring", "No readmission", "Readmitted within 30 days"]
            new = st.selectbox("30-day outcome", opts, index=opts.index(p["outcome_30d"]) if p["outcome_30d"] in opts else 0, key=f"oc_{pid}")
            if st.button("Save outcome", disabled=not ui.can("update_tasks")):
                store.set_outcome(pid, new, user["name"])
                st.session_state["flash"] = "Outcome recorded."
                st.rerun()
    ev_df = store.patient_task_events_df(pid)
    if not ev_df.empty:
        with st.expander("Task activity"):
            st.dataframe(ev_df, hide_index=True, width="stretch", height=260)

else:  # Communication
    langs = sorted(LANGUAGES.items(), key=lambda kv: (kv[0] != p["language"], kv[1]))
    st.markdown("##### Discharge summary languages (patient's language first)")
    st.dataframe(pd.DataFrame({"Rank": range(1, len(langs) + 1),
                               "Language": [n + (" · patient's language" if k == p["language"] else "") for k, n in langs]}),
                 hide_index=True, width="stretch")
    st.markdown("##### Messages")
    msgs = store.messages_df(pid)
    if msgs.empty:
        st.caption("No messages queued yet.")
    else:
        m = msgs.sort_values("scheduled_for").reset_index(drop=True)
        st.dataframe(pd.DataFrame({"Rank": range(1, len(m) + 1), "Scheduled": m["scheduled_for"], "Type": m["kind"],
                                   "Channel": m["channel"], "Language": m["language"].map(lambda k: LANGUAGES.get(k, k))}),
                     hide_index=True, width="stretch")
    if ui.can("view_patients") and ui.can("queue_messages"):
        if st.button("📄 Open Patient Discharge Summary", type="primary"):
            st.switch_page("views/comms.py")
