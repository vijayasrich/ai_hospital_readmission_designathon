"""Data cleaning and feature engineering for the UCI "Diabetes 130-US Hospitals" schema.

The same code path is used for training and for scoring newly ingested patients, so the
model always sees identically-encoded inputs.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import impute

# ----------------------------------------------------------------------------------------
# Raw schema
# ----------------------------------------------------------------------------------------
MED_COLS = [
    "metformin", "repaglinide", "nateglinide", "chlorpropamide", "glimepiride",
    "acetohexamide", "glipizide", "glyburide", "tolbutamide", "pioglitazone",
    "rosiglitazone", "acarbose", "miglitol", "troglitazone", "tolazamide", "examide",
    "citoglipton", "insulin", "glyburide-metformin", "glipizide-metformin",
    "glimepiride-pioglitazone", "metformin-rosiglitazone", "metformin-pioglitazone",
]

# Columns that must be present in an uploaded file.
REQUIRED_RAW_COLUMNS = [
    "age", "gender", "time_in_hospital", "num_lab_procedures", "num_procedures",
    "num_medications", "number_outpatient", "number_emergency", "number_inpatient",
    "number_diagnoses", "diag_1", "admission_type_id", "discharge_disposition_id",
    "admission_source_id",
]

# Optional columns: filled with a neutral default when missing.
OPTIONAL_RAW_DEFAULTS = {
    "encounter_id": None,
    "patient_nbr": None,
    "race": "Unknown",
    "payer_code": None,
    "medical_specialty": None,
    "diag_2": None,
    "diag_3": None,
    "max_glu_serum": "None",
    "A1Cresult": "None",
    "change": "No",
    "diabetesMed": "No",
    **{c: "No" for c in MED_COLS},
}

# Discharge dispositions after which a 30-day readmission is not possible / not applicable
# (expired, hospice).  Removed from training; flagged at scoring time.
EXCLUDED_DISPOSITIONS = {11, 13, 14, 19, 20, 21}

# ----------------------------------------------------------------------------------------
# Categorical levels (fixed so train / inference encodings always match)
# ----------------------------------------------------------------------------------------
DX_GROUPS = [
    "Diabetes", "Circulatory", "Respiratory", "Digestive", "Injury", "Musculoskeletal",
    "Genitourinary", "Neoplasms", "Other", "Unknown",
]
DX_PLAIN = {
    "Diabetes": "diabetes-related problem",
    "Circulatory": "heart or circulation problem",
    "Respiratory": "lung or breathing problem",
    "Digestive": "stomach or digestive problem",
    "Injury": "injury or fracture",
    "Musculoskeletal": "bone or joint problem",
    "Genitourinary": "kidney or urinary problem",
    "Neoplasms": "tumour or cancer care",
    "Other": "general health problem",
    "Unknown": "general health problem",
}

CATEGORY_LEVELS: dict[str, list[str]] = {
    "gender": ["Female", "Male", "Unknown"],
    "race": ["Caucasian", "AfricanAmerican", "Hispanic", "Asian", "Other", "Unknown"],
    "admission_type": ["Emergency", "Urgent", "Elective", "Other"],
    "admission_source": ["Referral", "Emergency Room", "Transfer", "Other"],
    "discharge_group": [
        "Home", "Home with home health", "Skilled nursing / rehab / long-term care",
        "Other facility / hospital", "Left against medical advice", "Other",
    ],
    "department": [
        "Internal Medicine", "Emergency Medicine", "Family Medicine", "Cardiology",
        "Surgery", "Nephrology & Urology", "Orthopedics", "Pulmonology", "Psychiatry",
        "Oncology & Hematology", "Neurology", "Gastroenterology", "Endocrinology",
        "Obstetrics & Gynecology", "Pediatrics", "Rehabilitation",
        "General Ward (unassigned)", "Other Specialties",
    ],
    "primary_dx_group": DX_GROUPS,
    "payer_group": ["Medicare", "Medicaid", "Self-pay", "Commercial / other", "Unknown"],
    "A1Cresult": ["None", "Norm", ">7", ">8"],
    "max_glu_serum": ["None", "Norm", ">200", ">300"],
    "insulin": ["No", "Steady", "Up", "Down"],
    "change": ["No", "Ch"],
    "diabetesMed": ["No", "Yes"],
}

NUMERIC_FEATURES = [
    "age_mid", "time_in_hospital", "num_lab_procedures", "num_procedures", "num_medications",
    "number_outpatient", "number_emergency", "number_inpatient", "number_diagnoses",
    "prior_visits_total", "n_active_diabetes_meds", "n_med_changes", "n_dx_groups",
]
CATEGORICAL_FEATURES = list(CATEGORY_LEVELS.keys())
MODEL_FEATURES = NUMERIC_FEATURES + CATEGORICAL_FEATURES


# ----------------------------------------------------------------------------------------
# Mapping helpers
# ----------------------------------------------------------------------------------------
def icd9_group(code) -> str:
    """Map an ICD-9 code to a broad diagnosis group (Strack et al., 2014 grouping)."""
    if code is None or (isinstance(code, float) and np.isnan(code)) or str(code).strip() in ("", "?", "nan"):
        return "Unknown"
    s = str(code).strip()
    if s[0] in "VvEe":
        return "Other"
    try:
        v = float(s)
    except ValueError:
        return "Other"
    if 250 <= v < 251:
        return "Diabetes"
    if 390 <= v <= 459 or int(v) == 785:
        return "Circulatory"
    if 460 <= v <= 519 or int(v) == 786:
        return "Respiratory"
    if 520 <= v <= 579 or int(v) == 787:
        return "Digestive"
    if 800 <= v <= 999:
        return "Injury"
    if 710 <= v <= 739:
        return "Musculoskeletal"
    if 580 <= v <= 629 or int(v) == 788:
        return "Genitourinary"
    if 140 <= v <= 239:
        return "Neoplasms"
    return "Other"


def _department(spec) -> str:
    if spec is None or (isinstance(spec, float) and np.isnan(spec)) or str(spec) in ("?", ""):
        return "General Ward (unassigned)"
    s = str(spec)
    low = s.lower()
    if low.startswith("cardiology"):
        return "Cardiology"
    if low == "internalmedicine" or low == "hospitalist":
        return "Internal Medicine"
    if low.startswith("emergency"):
        return "Emergency Medicine"
    if low.startswith("family"):
        return "Family Medicine"
    if low.startswith("surgery") or low in ("surgeon",):
        return "Surgery"
    if low.startswith("orthopedics") or low == "sportsmedicine":
        return "Orthopedics"
    if low in ("nephrology", "urology"):
        return "Nephrology & Urology"
    if low.startswith("pulmonology"):
        return "Pulmonology"
    if low.startswith("psych"):
        return "Psychiatry"
    if "oncology" in low or low.startswith("hematology"):
        return "Oncology & Hematology"
    if low.startswith("neurology"):
        return "Neurology"
    if low.startswith("gastro"):
        return "Gastroenterology"
    if "endocrin" in low:
        return "Endocrinology"
    if low.startswith("obsterics") or low.startswith("obstetrics") or low.startswith("gynecology"):
        return "Obstetrics & Gynecology"
    if low.startswith("pediatrics"):
        return "Pediatrics"
    if low.startswith("physicalmedicine"):
        return "Rehabilitation"
    return "Other Specialties"


def _admission_type(i) -> str:
    return {1: "Emergency", 2: "Urgent", 3: "Elective"}.get(_to_int(i), "Other")


def _admission_source(i) -> str:
    i = _to_int(i)
    if i in (1, 2, 3):
        return "Referral"
    if i == 7:
        return "Emergency Room"
    if i in (4, 5, 6, 10, 18, 19, 22, 25, 26):
        return "Transfer"
    return "Other"


def _discharge_group(i) -> str:
    i = _to_int(i)
    if i == 1:
        return "Home"
    if i in (6, 8):
        return "Home with home health"
    if i in (3, 4, 15, 22, 23, 24):
        return "Skilled nursing / rehab / long-term care"
    if i in (2, 5, 9, 10, 12, 16, 17, 27, 28, 29, 30):
        return "Other facility / hospital"
    if i == 7:
        return "Left against medical advice"
    return "Other"


def _payer_group(p) -> str:
    if p is None or (isinstance(p, float) and np.isnan(p)) or str(p) in ("?", "", "UN"):
        return "Unknown"
    p = str(p)
    if p == "MC":
        return "Medicare"
    if p == "MD":
        return "Medicaid"
    if p == "SP":
        return "Self-pay"
    return "Commercial / other"


def _to_int(x) -> int:
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return -1


def band_from_age(age) -> str:
    """Exact age -> dataset age band, e.g. 73 -> '[70-80)' (ages over 99 fall in the last band)."""
    a = max(0, min(int(age), 99))
    return f"[{a // 10 * 10}-{a // 10 * 10 + 10})"


def exact_age_from_band(encounter_id, band) -> int:
    """Deterministic exact age inside a band (the source data only holds 10-year bands)."""
    try:
        lo = int(str(band).strip("[)").split("-")[0])
    except (ValueError, IndexError):
        return 60
    try:
        n = int(float(encounter_id))
    except (TypeError, ValueError):
        n = 0
    return lo + ((n * 2654435761) % 4294967296) % 10


def age_mid(age_band) -> float:
    """'[70-80)' -> 75.0"""
    try:
        lo, hi = str(age_band).strip("[)").split("-")
        return (float(lo) + float(hi)) / 2.0
    except Exception:
        return np.nan


# ----------------------------------------------------------------------------------------
# Public API
# ----------------------------------------------------------------------------------------
def validate_raw(df: pd.DataFrame) -> list[str]:
    """Return a list of required columns missing from ``df`` (empty list == valid)."""
    return [c for c in REQUIRED_RAW_COLUMNS if c not in df.columns]


def clean_raw(df: pd.DataFrame) -> pd.DataFrame:
    """Normalise a raw frame: '?' -> NaN, add missing optional columns."""
    out = df.copy()
    out = out.replace("?", np.nan)
    for col, default in OPTIONAL_RAW_DEFAULTS.items():
        if col not in out.columns:
            out[col] = default
    if out["encounter_id"].isna().all():
        out["encounter_id"] = np.arange(1, len(out) + 1) + 900_000_000
    if out["patient_nbr"].isna().all():
        out["patient_nbr"] = out["encounter_id"]
    return out


def build_features(raw: pd.DataFrame) -> pd.DataFrame:
    """Turn a *cleaned* raw frame into the model feature frame (index preserved)."""
    r = raw
    f = pd.DataFrame(index=r.index)
    f["age_mid"] = r["age"].map(age_mid)
    for c in ["time_in_hospital", "num_lab_procedures", "num_procedures", "num_medications",
              "number_outpatient", "number_emergency", "number_inpatient", "number_diagnoses"]:
        f[c] = pd.to_numeric(r[c], errors="coerce")
    f["prior_visits_total"] = f["number_outpatient"] + f["number_emergency"] + f["number_inpatient"]

    meds = r[MED_COLS].fillna("No").astype(str)
    f["n_active_diabetes_meds"] = (meds != "No").sum(axis=1)
    f["n_med_changes"] = meds.isin(["Up", "Down"]).sum(axis=1)

    dx = pd.DataFrame({k: r[k].map(icd9_group) for k in ("diag_1", "diag_2", "diag_3")})
    f["n_dx_groups"] = dx.apply(lambda row: len({v for v in row if v != "Unknown"}), axis=1)

    cat = pd.DataFrame(index=r.index)
    cat["gender"] = r["gender"].where(r["gender"].isin(["Female", "Male"]), "Unknown")
    race = r["race"].fillna("Unknown").astype(str)
    cat["race"] = race.where(race.isin(CATEGORY_LEVELS["race"]), "Other")
    cat["admission_type"] = r["admission_type_id"].map(_admission_type)
    cat["admission_source"] = r["admission_source_id"].map(_admission_source)
    cat["discharge_group"] = r["discharge_disposition_id"].map(_discharge_group)
    cat["department"] = r["medical_specialty"].map(_department)
    cat["primary_dx_group"] = dx["diag_1"]
    cat["payer_group"] = r["payer_code"].map(_payer_group)
    cat["A1Cresult"] = r["A1Cresult"].fillna("None").astype(str)
    cat["max_glu_serum"] = r["max_glu_serum"].fillna("None").astype(str)
    cat["insulin"] = r["insulin"].fillna("No").astype(str)
    cat["change"] = r["change"].fillna("No").astype(str)
    cat["diabetesMed"] = r["diabetesMed"].fillna("No").astype(str)

    rules = impute.load_rules()
    if rules:  # fill missing / 'not mapped' values (see readmit/impute.py)
        cat = impute.apply(r, cat, rules)

    for c in CATEGORICAL_FEATURES:
        f[c] = pd.Categorical(cat[c], categories=CATEGORY_LEVELS[c])
    return f[MODEL_FEATURES]


def prepare(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Convenience: raw frame -> (cleaned raw, features)."""
    cleaned = clean_raw(df)
    return cleaned, build_features(cleaned)
