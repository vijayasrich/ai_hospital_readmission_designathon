"""Add Patient Data: CSV upload (plain-language template) or a single patient -> scored & added to the worklist."""
from __future__ import annotations

import re
from datetime import date, timedelta

import pandas as pd
import streamlit as st

import ui
from readmit import intake_schema as sch
from readmit import pipeline, staff, store

ui.setup_page("Add Patient Data", "➕", permission="intake")
st.caption("Bring patients into the system: upload a CSV from the hospital record system, or add one patient manually. "
           "Each patient is scored for readmission risk and added to the Prioritized Worklist.")
user = ui.current_user()
if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))

tab_up, tab_one = st.tabs(["Upload CSV", "Add a single patient"])
MAX_ROWS = 1000
NAME_RE = re.compile(r"[A-Za-z][A-Za-z .'\-]{2,}")


def existing_keys() -> set[tuple]:
    p = store.patients_df()
    return {(str(n).strip().lower(), int(a), d) for n, a, d in zip(p["name"], p["age"], p["department"])}


def result_table(scored: pd.DataFrame, key: str) -> None:
    """Scored patients summary; clicking a row opens the profile."""
    c = st.columns(3)
    for col, t in zip(c, ["High", "Medium", "Low"]):
        with col:
            ui.kpi(f"{t} risk", int((scored["risk_tier"] == t).sum()), color=ui.TIER_COLOR[t])
    st.write("")
    out = scored.sort_values("risk_prob", ascending=False).reset_index(drop=True)
    pts = store.patients_df().set_index("patient_id")
    show = pd.DataFrame({
        "Patient": [pts.loc[int(i), "name"] if int(i) in pts.index else "" for i in out["encounter_id"]],
        "Age": [pts.loc[int(i), "age"] if int(i) in pts.index else None for i in out["encounter_id"]],
        "Department": out["f_department"].astype(str), "Doctor": [pts.loc[int(i), "doctor"] if int(i) in pts.index else "" for i in out["encounter_id"]],
        "Tier": out["risk_tier"].map(lambda t: f"{ui.TIER_EMOJI[t]} {t}"), "Risk %": ui.risk_col(out)})
    st.caption("👆 Click a patient to open the profile.")
    ev = st.dataframe(show, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row", key=key,
                      column_config={"Risk %": ui.RISK_COLUMN, "Age": st.column_config.NumberColumn(format="%d")})
    pid = ui.selected_row(ev, out.assign(patient_id=out["encounter_id"].astype(int)))
    if pid is not None:
        ui.open_patient(pid, origin="views/intake.py")


# ------------------------------------------------------------------------------------------------ upload
def upload_section() -> None:
    st.markdown("Upload a CSV with **one row per patient** using the plain-language template below "
                "(exact age, department, attending doctor, Yes/No fields).")
    with st.expander("Template columns"):
        st.dataframe(pd.DataFrame([{"Column": c, "Required": "Yes" if r else "", "What to enter": d} for c, r, d in sch.TEMPLATE_COLUMNS]),
                     hide_index=True, width="stretch")
    used = set(store.patients_df()["patient_id"])
    sample = sch.make_sample(25, used)
    st.download_button("⬇️ Download sample file (25 patients, ready to upload)", sample.to_csv(index=False), "sample_patients.csv", "text/csv")

    up = st.file_uploader("CSV file", type=["csv"], key=f"csv_upload_{st.session_state.get('up_gen', 0)}")
    if up is not None:
        try:
            raw_in = pd.read_csv(up, dtype=str, keep_default_na=False)
        except Exception as e:  # noqa: BLE001
            st.error(f"Could not read the file: {e}")
            return
        if raw_in.empty:
            st.error("The file contains no rows.")
            return
        missing = sch.missing_template_columns(raw_in)
        if missing:
            st.error("Missing required column(s): " + ", ".join(missing) + ". Download the sample file for the correct layout.")
            return
        if len(raw_in) > MAX_ROWS:
            st.warning(f"Only the first {MAX_ROWS} rows will be processed in this demo.")
            raw_in = raw_in.head(MAX_ROWS)
        raw, metas, dates, errors = sch.convert_csv(raw_in)
        if errors:
            with st.expander(f"⚠️ {len(errors)} row(s) have problems and will be skipped", expanded=True):
                for e in errors[:25]:
                    st.write("• " + e)
                if len(errors) > 25:
                    st.caption(f"... and {len(errors) - 25} more.")
        if len(raw):
            have = existing_keys()
            keep = [i for i, m in enumerate(metas) if (m["name"].strip().lower(), m["age"], m["department"]) not in have]
            if len(keep) < len(raw):
                st.warning(f"{len(raw) - len(keep)} row(s) match patients that already exist (same name, age and department) and are skipped.")
            raw = raw.iloc[keep].reset_index(drop=True)
            metas = [metas[i] for i in keep]
            dates = [dates[i] for i in keep]
        if len(raw):
            st.write(f"**{len(raw)} patients ready to score.** Preview:")
            st.dataframe(pd.DataFrame({"Patient": [m["name"] for m in metas], "Age": [m["age"] for m in metas],
                                       "Doctor": [m["doctor"] for m in metas], "Department": [m["department"] for m in metas],
                                       "Discharge": dates}).head(10), hide_index=True, width="stretch")
            if st.button("🧮 Score & add to worklist", type="primary"):
                with st.spinner("Scoring patients and generating recommendations ..."):
                    scored = pipeline.register_patients(raw, dates, "Pre-discharge", source=f"upload:{up.name}",
                                                        actor=user["name"], model=ui.get_model(), meta=metas)
                st.session_state["upload_result"] = scored
                st.session_state["up_gen"] = st.session_state.get("up_gen", 0) + 1
                st.session_state["flash"] = f"Scored {len(scored)} patients and added them to the worklist."
                st.rerun()
        elif not errors:
            st.info("Nothing new to add.")
    if st.session_state.get("upload_result") is not None:
        st.markdown("**Result summary**")
        result_table(st.session_state["upload_result"], "upload_result_table")


with tab_up:
    upload_section()

# ------------------------------------------------------------------------------------------------ single
def _blank(v):
    return "" if v is None else v


with tab_one:
    gen = st.session_state.setdefault("sp_gen", 0)  # bumping this clears every field after a successful save

    def k(name: str) -> str:
        return f"sp_{name}_{gen}"

    def pick(col, label, options, name, **kw):
        return col.selectbox(label, options, index=None, placeholder="Select", key=k(name), **kw)

    st.caption("Fields marked * are required. Optional fields left blank use standard values.")
    r = st.columns(4)
    name = r[0].text_input("Patient name *", key=k("name"), placeholder="Full name")
    age = r[1].number_input("Age (years) *", 0, 120, value=None, step=1, placeholder="e.g. 58", key=k("age"))
    gender = pick(r[2], "Gender *", sch.GENDERS, "gender")
    dd = r[3].date_input("Planned discharge date *", value=None, min_value=date.today() - timedelta(days=30),
                         max_value=date.today() + timedelta(days=60), key=k("dd"))

    r = st.columns(4)
    dept = pick(r[0], "Department *", staff.DEPARTMENTS, "dept")
    doctor = r[1].selectbox("Attending doctor *", staff.doctors_for(dept) if dept else [], index=None,
                            placeholder="Select" if dept else "Select department first", disabled=not dept, key=k(f"doc_{dept}"))
    adm_type = pick(r[2], "Admission type *", list(sch.ADMISSION_TYPE), "adm_type")
    adm_src = pick(r[3], "Admission source *", list(sch.ADMISSION_SOURCE), "adm_src")

    r = st.columns(4)
    dispo = pick(r[0], "Discharge destination *", list(sch.DISCHARGE_TO), "dispo")
    payer = pick(r[1], "Payer", list(sch.PAYER), "payer")
    los = r[2].number_input("Length of stay (days) *", 1, 60, value=None, step=1, placeholder="Days", key=k("los"))
    n_med = r[3].number_input("Medications *", 1, 100, value=None, step=1, placeholder="Count", key=k("med"))

    r = st.columns(4)
    n_lab = r[0].number_input("Lab procedures", 0, 200, value=None, step=1, placeholder="Count", key=k("lab"))
    n_proc = r[1].number_input("Other procedures", 0, 10, value=None, step=1, placeholder="Count", key=k("proc"))
    n_dx = r[2].number_input("Number of diagnoses", 1, 16, value=None, step=1, placeholder="Count", key=k("ndx"))
    n_out = r[3].number_input("Outpatient visits (past year)", 0, 100, value=None, step=1, placeholder="Count", key=k("out"))

    # The three diagnosis lists never repeat a choice made in an earlier list.
    dx_all = list(sch.DX)
    r = st.columns(4)
    n_em = r[0].number_input("Emergency visits (past year)", 0, 100, value=None, step=1, placeholder="Count", key=k("em"))
    n_inp = r[1].number_input("Inpatient admissions (past year)", 0, 50, value=None, step=1, placeholder="Count", key=k("inp"))
    dx1 = pick(r[2], "Primary diagnosis *", dx_all, "dx1")
    dx2 = r[3].selectbox("Secondary diagnosis", [x for x in dx_all if x != dx1], index=None,
                         placeholder="None" if dx1 else "Select primary first", disabled=not dx1, key=k(f"dx2_{dx1}"))

    r = st.columns(4)
    dx3 = r[0].selectbox("Additional diagnosis", [x for x in dx_all if x not in (dx1, dx2)], index=None,
                         placeholder="None" if dx1 else "Select primary first", disabled=not dx1, key=k(f"dx3_{dx1}_{dx2}"))
    a1c = pick(r[1], "HbA1c", sch.A1C, "a1c")
    glu = pick(r[2], "Max serum glucose", sch.GLUCOSE, "glu")
    insulin = pick(r[3], "Insulin", sch.DRUG_DOSE, "ins")

    r = st.columns(4)
    metformin = pick(r[0], "Metformin", sch.DRUG_DOSE, "met")
    change = pick(r[1], "Diabetes medication changed this stay", sch.YES_NO, "chg")
    dmed = pick(r[2], "On diabetes medication", sch.YES_NO, "dmed")

    if st.button("🧮 Score patient", type="primary"):
        required = {"Patient name": name.strip(), "Age": age, "Gender": gender, "Planned discharge date": dd, "Department": dept,
                    "Attending doctor": doctor, "Admission type": adm_type, "Admission source": adm_src,
                    "Discharge destination": dispo, "Length of stay": los, "Medications": n_med, "Primary diagnosis": dx1}
        missing = [label for label, v in required.items() if v is None or v == ""]
        if missing:
            st.error("Please fill in: " + ", ".join(missing) + ".")
        elif not NAME_RE.fullmatch(name.strip()):
            st.error("Patient name must use letters, spaces, . ' - and be at least 3 characters.")
        elif (name.strip().lower(), int(age), dept) in existing_keys():
            st.error("A patient with the same name, age and department already exists.")
        else:
            nxt = sch.next_encounter_id()
            row = {"patient_name": name.strip(), "age": int(age), "gender": gender, "department": dept, "attending_doctor": doctor,
                   "planned_discharge_date": dd.isoformat(), "length_of_stay_days": int(los), "admission_type": adm_type,
                   "admission_source": adm_src, "discharge_destination": dispo, "payer": _blank(payer),
                   "lab_procedures": _blank(n_lab), "other_procedures": _blank(n_proc), "medications": int(n_med),
                   "outpatient_visits_past_year": _blank(n_out), "emergency_visits_past_year": _blank(n_em),
                   "inpatient_admissions_past_year": _blank(n_inp), "number_of_diagnoses": _blank(n_dx),
                   "primary_diagnosis": sch.DX[dx1], "secondary_diagnosis": sch.DX.get(dx2, ""), "additional_diagnosis": sch.DX.get(dx3, ""),
                   "hba1c": _blank(a1c), "max_glucose": _blank(glu), "insulin": _blank(insulin), "metformin": _blank(metformin),
                   "diabetes_medication_changed": _blank(change), "on_diabetes_medication": _blank(dmed)}
            raw, meta, ddate, errs = sch.row_to_raw(row, nxt)
            if errs:
                for e in errs:
                    st.error(e)
            else:
                pipeline.register_patients(pd.DataFrame([raw]), [ddate], "Pre-discharge", source="manual-entry",
                                           actor=user["name"], model=ui.get_model(), meta=[meta])
                st.session_state["last_manual"] = nxt
                st.session_state["sp_gen"] = gen + 1  # fresh, empty form
                st.session_state["flash"] = f"{meta['name']} was scored and added to the worklist. The form has been cleared for the next patient."
                st.rerun()

    lm = st.session_state.get("last_manual")
    if lm and store.get_patient(lm):
        p = store.get_patient(lm)
        st.divider()
        st.markdown(f"**Last added:** {p['name']} · {p['age']} yrs · {p['department']} · {p['doctor']} — "
                    f"{ui.badge(p['risk_tier'])} &nbsp; risk **{p['risk_prob']:.1%}**", unsafe_allow_html=True)
        if st.button("🧑‍⚕️ Open patient profile", type="primary"):
            ui.open_patient(lm, origin="views/intake.py")
