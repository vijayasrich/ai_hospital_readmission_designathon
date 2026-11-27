"""Friendly patient-intake format (CSV + form) -> the model's raw schema, plus a correct sample file.

One row = one patient.  Plain-language columns (exact age, department, doctor, Yes/No ...) are converted
to the UCI-style raw schema that the risk model was trained on.
"""
from __future__ import annotations

import functools
import re
from datetime import date, timedelta

import pandas as pd

from . import config, staff
from .features import EXCLUDED_DISPOSITIONS, band_from_age, exact_age_from_band

# ----- option lists shared by the form and the CSV validator --------------------------------------------
ADMISSION_TYPE = {"Emergency": 1, "Urgent": 2, "Elective": 3}
ADMISSION_SOURCE = {"Physician referral": 1, "Emergency room": 7, "Transfer from hospital": 4}
DISCHARGE_TO = {"Home": 1, "Home with home health": 6, "Skilled nursing facility": 3, "Rehab facility": 22,
                "Long-term care hospital": 23, "Another short-term hospital": 2, "Left against medical advice": 7}
PAYER = {"Medicare": "MC", "Medicaid": "MD", "Self-pay": "SP", "Commercial": "BC", "HMO": "HM", "Unknown": "?"}
DX = {"250.01 Diabetes mellitus (type 1)": "250.01", "250.8 Diabetes with other complications": "250.8",
      "428 Heart failure": "428", "414 Coronary atherosclerosis": "414", "410 Acute myocardial infarction": "410",
      "401 Hypertension": "401", "486 Pneumonia": "486", "491 Chronic bronchitis": "491", "585 Chronic kidney disease": "585",
      "578 GI haemorrhage": "578", "820 Hip fracture": "820", "038 Septicaemia": "038"}
A1C = ["None", "Norm", ">7", ">8"]
GLUCOSE = ["None", "Norm", ">200", ">300"]
DRUG_DOSE = ["No", "Steady", "Up", "Down"]
YES_NO = ["Yes", "No"]
GENDERS = ["Female", "Male"]

# CSV layout: (column, required?, description / allowed values)
TEMPLATE_COLUMNS = [
    ("patient_name", True, "Full name"),
    ("age", True, "Exact age in years, whole number (e.g. 58)"),
    ("gender", True, "Female or Male"),
    ("department", True, "One of: " + ", ".join(staff.DEPARTMENTS)),
    ("attending_doctor", False, "Doctor name; if blank, a doctor from the department is assigned"),
    ("planned_discharge_date", True, "YYYY-MM-DD"),
    ("length_of_stay_days", True, "Whole number 1-60"),
    ("admission_type", False, "Emergency / Urgent / Elective (default Emergency)"),
    ("admission_source", False, "Physician referral / Emergency room / Transfer from hospital (default Emergency room)"),
    ("discharge_destination", False, "Home / Home with home health / Skilled nursing facility / Rehab facility / "
                                     "Long-term care hospital / Another short-term hospital / Left against medical advice (default Home)"),
    ("payer", False, "Medicare / Medicaid / Self-pay / Commercial / HMO / Unknown (default Unknown)"),
    ("lab_procedures", False, "Number of lab tests, 0-200 (default 40)"),
    ("other_procedures", False, "Number of procedures, 0-10 (default 0)"),
    ("medications", True, "Number of medications given, 1-100"),
    ("outpatient_visits_past_year", False, "0-100 (default 0)"),
    ("emergency_visits_past_year", False, "0-100 (default 0)"),
    ("inpatient_admissions_past_year", False, "0-50 (default 0)"),
    ("number_of_diagnoses", False, "1-16 (default 5)"),
    ("primary_diagnosis", True, "ICD-9 code, e.g. 428 (heart failure)"),
    ("secondary_diagnosis", False, "ICD-9 code, different from the primary; blank if none"),
    ("additional_diagnosis", False, "ICD-9 code, different from the others; blank if none"),
    ("hba1c", False, "None / Norm / >7 / >8 (default None = not measured)"),
    ("max_glucose", False, "None / Norm / >200 / >300 (default None = not measured)"),
    ("insulin", False, "No / Steady / Up / Down (default No)"),
    ("metformin", False, "No / Steady / Up / Down (default No)"),
    ("diabetes_medication_changed", False, "Yes / No (default No)"),
    ("on_diabetes_medication", False, "Yes / No (default Yes)"),
]
TEMPLATE_NAMES = [c for c, _, _ in TEMPLATE_COLUMNS]
REQUIRED = [c for c, req, _ in TEMPLATE_COLUMNS if req]


def _ci(options, value, default=None):
    """Case-insensitive lookup of ``value`` in ``options``; returns the canonical option or None."""
    if value is None or (isinstance(value, float) and pd.isna(value)) or str(value).strip() == "":
        return default
    v = str(value).strip().lower()
    for o in options:
        if str(o).lower() == v:
            return o
    return None


def _int(value, lo, hi, default=None):
    if value is None or (isinstance(value, float) and pd.isna(value)) or str(value).strip() == "":
        return default
    try:
        f = float(str(value).strip())
    except ValueError:
        return None
    if f != int(f) or not (lo <= f <= hi):
        return None
    return int(f)


def _code(value):
    if value is None or (isinstance(value, float) and pd.isna(value)) or str(value).strip() == "":
        return None
    v = str(value).strip()
    return DX.get(v, v.split(" ")[0])


def row_to_raw(fr: dict, encounter_id: int) -> tuple[dict | None, dict, date | None, list[str]]:
    """Convert one friendly row -> (raw row, meta, planned discharge date, errors)."""
    errs: list[str] = []

    name = str(fr.get("patient_name") or "").strip()
    if not name or name.lower() == "nan":
        errs.append("patient_name is required")
    age = _int(fr.get("age"), 0, 120)
    if age is None:
        errs.append("age must be a whole number between 0 and 120")
    gender = _ci(GENDERS, fr.get("gender"))
    if gender is None:
        errs.append("gender must be Female or Male")
    dept = _ci(staff.DEPARTMENTS, fr.get("department"))
    if dept is None:
        errs.append("department is not one of the hospital departments")
    try:
        dd = pd.to_datetime(fr.get("planned_discharge_date"), errors="raise").date()
    except Exception:  # noqa: BLE001
        dd = None
        errs.append("planned_discharge_date must be a date like 2026-01-31")
    los = _int(fr.get("length_of_stay_days"), 1, 60)
    if los is None:
        errs.append("length_of_stay_days must be a whole number 1-60")
    nmed = _int(fr.get("medications"), 1, 100)
    if nmed is None:
        errs.append("medications must be a whole number 1-100")

    adm = _ci(ADMISSION_TYPE, fr.get("admission_type"), "Emergency")
    src = _ci(ADMISSION_SOURCE, fr.get("admission_source"), "Emergency room")
    dis = _ci(DISCHARGE_TO, fr.get("discharge_destination"), "Home")
    pay = _ci(PAYER, fr.get("payer"), "Unknown")
    for label, val in (("admission_type", adm), ("admission_source", src), ("discharge_destination", dis), ("payer", pay)):
        if val is None:
            errs.append(f"{label} has an unrecognised value")

    nlab = _int(fr.get("lab_procedures"), 0, 200, 40)
    nproc = _int(fr.get("other_procedures"), 0, 10, 0)
    nout = _int(fr.get("outpatient_visits_past_year"), 0, 100, 0)
    nem = _int(fr.get("emergency_visits_past_year"), 0, 100, 0)
    ninp = _int(fr.get("inpatient_admissions_past_year"), 0, 50, 0)
    ndx = _int(fr.get("number_of_diagnoses"), 1, 16, 5)
    for label, val in (("lab_procedures", nlab), ("other_procedures", nproc), ("outpatient_visits_past_year", nout),
                       ("emergency_visits_past_year", nem), ("inpatient_admissions_past_year", ninp),
                       ("number_of_diagnoses", ndx)):
        if val is None:
            errs.append(f"{label} is out of range or not a whole number")

    d1, d2, d3 = _code(fr.get("primary_diagnosis")), _code(fr.get("secondary_diagnosis")), _code(fr.get("additional_diagnosis"))
    if not d1:
        errs.append("primary_diagnosis is required")
    codes = [c for c in (d1, d2, d3) if c]
    if len(codes) != len(set(codes)):
        errs.append("primary, secondary and additional diagnoses must all be different")

    a1c = _ci(A1C, fr.get("hba1c"), "None")
    glu = _ci(GLUCOSE, fr.get("max_glucose"), "None")
    ins = _ci(DRUG_DOSE, fr.get("insulin"), "No")
    met = _ci(DRUG_DOSE, fr.get("metformin"), "No")
    chg = _ci(YES_NO, fr.get("diabetes_medication_changed"), "No")
    dmed = _ci(YES_NO, fr.get("on_diabetes_medication"), "Yes")
    for label, val in (("hba1c", a1c), ("max_glucose", glu), ("insulin", ins), ("metformin", met),
                       ("diabetes_medication_changed", chg), ("on_diabetes_medication", dmed)):
        if val is None:
            errs.append(f"{label} has an unrecognised value")
    if errs:
        return None, {}, None, errs

    doctor = str(fr.get("attending_doctor") or "").strip()
    if not doctor or doctor.lower() == "nan":
        doctor = staff.default_doctor(dept, encounter_id)
    raw = {
        "encounter_id": encounter_id, "patient_nbr": encounter_id, "race": "Unknown", "gender": gender,
        "age": band_from_age(age), "admission_type_id": ADMISSION_TYPE[adm], "discharge_disposition_id": DISCHARGE_TO[dis],
        "admission_source_id": ADMISSION_SOURCE[src], "time_in_hospital": los,
        "payer_code": PAYER[pay], "medical_specialty": staff.DEPT_TO_SPECIALTY[dept],
        "num_lab_procedures": nlab, "num_procedures": nproc, "num_medications": nmed,
        "number_outpatient": nout, "number_emergency": nem, "number_inpatient": ninp,
        "diag_1": d1, "diag_2": d2, "diag_3": d3, "number_diagnoses": ndx, "max_glu_serum": glu, "A1Cresult": a1c,
        "insulin": ins, "metformin": met, "change": "Ch" if chg == "Yes" else "No", "diabetesMed": dmed,
    }
    return raw, {"name": name, "age": age, "doctor": doctor, "department": dept}, dd, []


def next_encounter_id(n: int = 1) -> int:
    from . import store
    with store.db() as con:
        top = con.execute("SELECT COALESCE(MAX(patient_id), 0) FROM patients").fetchone()[0]
    return max(top, 900_000_000) + 1


def convert_csv(df: pd.DataFrame) -> tuple[pd.DataFrame, list[dict], list[date], list[str]]:
    """Validate and convert an uploaded friendly CSV. Returns (raw rows, meta, dates, row errors)."""
    df = df.rename(columns={c: re.sub(r"\s+", "_", str(c).strip().lower()) for c in df.columns})
    start = next_encounter_id()
    rows, metas, dates, errors = [], [], [], []
    for i, rec in enumerate(df.to_dict("records")):
        raw, meta, dd, errs = row_to_raw(rec, start + len(rows))
        if errs:
            errors.append(f"Row {i + 2}: " + "; ".join(errs))
            continue
        rows.append(raw)
        metas.append(meta)
        dates.append(dd)
    return pd.DataFrame(rows), metas, dates, errors


def missing_template_columns(df: pd.DataFrame) -> list[str]:
    have = {re.sub(r"\s+", "_", str(c).strip().lower()) for c in df.columns}
    return [c for c in REQUIRED if c not in have]


# ----- sample file ------------------------------------------------------------------------------------------
_TYPE_BACK = {1: "Emergency", 2: "Urgent", 3: "Elective"}
_SRC_BACK = {1: "Physician referral", 2: "Physician referral", 3: "Physician referral", 4: "Transfer from hospital",
             5: "Transfer from hospital", 6: "Transfer from hospital", 7: "Emergency room"}
_DIS_BACK = {1: "Home", 6: "Home with home health", 8: "Home with home health", 3: "Skilled nursing facility",
             4: "Skilled nursing facility", 24: "Skilled nursing facility", 22: "Rehab facility",
             23: "Long-term care hospital", 2: "Another short-term hospital", 5: "Another short-term hospital",
             7: "Left against medical advice"}
_PAY_BACK = {"MC": "Medicare", "MD": "Medicaid", "SP": "Self-pay", "HM": "HMO"}
_SPEC_BACK = {v: k for k, v in staff.DEPT_TO_SPECIALTY.items()}


@functools.lru_cache(maxsize=1)
def _holdout_raw() -> pd.DataFrame:
    ids = set(pd.read_csv(config.HOLDOUT_IDS_PATH)["encounter_id"])
    raw = pd.read_csv(config.RAW_CSV, low_memory=False)
    return raw[raw["encounter_id"].isin(ids)].reset_index(drop=True)


def make_sample(n: int = 25, used_ids: set[int] | None = None, seed: int | None = None) -> pd.DataFrame:
    """Sample CSV in the friendly format built from unseen held-out patients (all rows are valid)."""
    from .pipeline import MAX_DEMO_AGE, synthetic_identity

    pool = _holdout_raw()
    pool = pool[~pool["discharge_disposition_id"].isin(EXCLUDED_DISPOSITIONS)
                & pool["admission_type_id"].isin(_TYPE_BACK) & pool["admission_source_id"].isin(_SRC_BACK)
                & pool["discharge_disposition_id"].isin(_DIS_BACK) & pool["medical_specialty"].isin(_SPEC_BACK)
                & pool["payer_code"].notna() & pool["diag_1"].notna() & pool["gender"].isin(GENDERS)]
    if used_ids:
        pool = pool[~pool["encounter_id"].isin(used_ids)]
    ages = [exact_age_from_band(e, b) for e, b in zip(pool["encounter_id"], pool["age"])]
    pool = pool[[a <= MAX_DEMO_AGE for a in ages]]
    pool = pool.sample(min(n, len(pool)), random_state=seed if seed is not None else int(date.today().strftime("%j")))
    out = []
    discharge = date.today() + timedelta(days=1)
    for _, r in pool.iterrows():
        dept = _SPEC_BACK[r["medical_specialty"]]
        eid = int(r["encounter_id"])
        d2 = r["diag_2"] if pd.notna(r["diag_2"]) and r["diag_2"] != r["diag_1"] else ""
        d3 = r["diag_3"] if pd.notna(r["diag_3"]) and r["diag_3"] not in (r["diag_1"], d2) else ""
        out.append({
            "patient_name": synthetic_identity(eid, r["gender"])["name"],
            "age": exact_age_from_band(eid, r["age"]), "gender": r["gender"], "department": dept,
            "attending_doctor": staff.default_doctor(dept, eid), "planned_discharge_date": discharge.isoformat(),
            "length_of_stay_days": int(r["time_in_hospital"]), "admission_type": _TYPE_BACK[int(r["admission_type_id"])],
            "admission_source": _SRC_BACK[int(r["admission_source_id"])],
            "discharge_destination": _DIS_BACK[int(r["discharge_disposition_id"])],
            "payer": _PAY_BACK.get(r["payer_code"], "Commercial"),
            "lab_procedures": int(r["num_lab_procedures"]), "other_procedures": int(r["num_procedures"]),
            "medications": int(r["num_medications"]), "outpatient_visits_past_year": int(r["number_outpatient"]),
            "emergency_visits_past_year": int(r["number_emergency"]), "inpatient_admissions_past_year": int(r["number_inpatient"]),
            "number_of_diagnoses": int(r["number_diagnoses"]), "primary_diagnosis": r["diag_1"],
            "secondary_diagnosis": d2, "additional_diagnosis": d3,
            "hba1c": r["A1Cresult"] if pd.notna(r["A1Cresult"]) else "None",
            "max_glucose": r["max_glu_serum"] if pd.notna(r["max_glu_serum"]) else "None",
            "insulin": r["insulin"], "metformin": r["metformin"],
            "diabetes_medication_changed": "Yes" if r["change"] == "Ch" else "No",
            "on_diabetes_medication": r["diabetesMed"],
        })
    return pd.DataFrame(out, columns=TEMPLATE_NAMES)
