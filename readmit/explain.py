"""Turn raw model contributions into clinician-readable risk drivers."""
from __future__ import annotations

import numpy as np

from .features import DX_PLAIN

FEATURE_TITLES = {
    "age_mid": "Age",
    "time_in_hospital": "Length of stay",
    "num_lab_procedures": "Lab tests",
    "num_procedures": "Procedures",
    "num_medications": "Medication burden",
    "number_outpatient": "Outpatient visits (past year)",
    "number_emergency": "Emergency visits (past year)",
    "number_inpatient": "Prior inpatient admissions (past year)",
    "number_diagnoses": "Number of diagnoses",
    "prior_visits_total": "Total prior hospital contacts",
    "n_active_diabetes_meds": "Active diabetes medications",
    "n_med_changes": "Diabetes medication dose changes",
    "n_dx_groups": "Distinct diagnosis groups (comorbidity)",
    "gender": "Gender",
    "race": "Race",
    "admission_type": "Admission type",
    "admission_source": "Admission source",
    "discharge_group": "Discharge destination",
    "department": "Department",
    "primary_dx_group": "Primary diagnosis",
    "payer_group": "Payer",
    "A1Cresult": "HbA1c result",
    "max_glu_serum": "Max glucose (serum)",
    "insulin": "Insulin",
    "change": "Medication change this stay",
    "diabetesMed": "On diabetes medication",
}

# Demographic attributes are shown to the clinician but never used to drive interventions.
SENSITIVE_FEATURES = {"gender", "race"}


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def describe(feature: str, value) -> str:
    """Short human-readable statement of a feature value, e.g. '3 prior inpatient admissions'."""
    try:
        if feature == "age_mid":
            lo = int(value - 5)
            return f"Age {lo}-{lo + 10}"
        if feature == "time_in_hospital":
            return f"{_plural(int(value), 'day')} in hospital"
        if feature == "num_lab_procedures":
            return f"{int(value)} lab tests"
        if feature == "num_procedures":
            return _plural(int(value), "procedure")
        if feature == "num_medications":
            return f"{int(value)} medications during stay"
        if feature == "number_outpatient":
            return _plural(int(value), "outpatient visit")
        if feature == "number_emergency":
            return _plural(int(value), "emergency visit")
        if feature == "number_inpatient":
            return _plural(int(value), "prior inpatient admission")
        if feature == "number_diagnoses":
            return _plural(int(value), "diagnosis") if int(value) == 1 else f"{int(value)} diagnoses"
        if feature == "prior_visits_total":
            return _plural(int(value), "prior hospital contact")
        if feature == "n_active_diabetes_meds":
            return _plural(int(value), "active diabetes medication")
        if feature == "n_med_changes":
            return _plural(int(value), "dose change")
        if feature == "n_dx_groups":
            return _plural(int(value), "diagnosis group")
    except (TypeError, ValueError):
        return str(value)

    v = str(value)
    if feature == "primary_dx_group":
        return f"{v} ({DX_PLAIN.get(v, v)})"
    if feature == "A1Cresult":
        return {"None": "HbA1c not measured", "Norm": "HbA1c normal", ">7": "HbA1c above 7%", ">8": "HbA1c above 8%"}.get(v, v)
    if feature == "max_glu_serum":
        return {"None": "Glucose not measured", "Norm": "Glucose normal", ">200": "Glucose above 200 mg/dL",
                ">300": "Glucose above 300 mg/dL"}.get(v, v)
    if feature == "insulin":
        return {"No": "No insulin", "Steady": "Insulin, dose steady", "Up": "Insulin dose increased",
                "Down": "Insulin dose decreased"}.get(v, v)
    if feature == "change":
        return "Diabetes medication changed" if v == "Ch" else "No medication change"
    if feature == "diabetesMed":
        return "On diabetes medication" if v == "Yes" else "Not on diabetes medication"
    if feature == "discharge_group":
        return f"Discharged to: {v}"
    return f"{FEATURE_TITLES.get(feature, feature)}: {v}"


def build_drivers(feature_row, contributions, feature_names, top_pos: int = 5, top_neg: int = 3) -> list[dict]:
    """Build the driver list for one patient.

    ``contributions`` are per-feature SHAP-style log-odds contributions (bias excluded).
    Returns risk-raising drivers first (largest first) followed by protective ones.
    """
    contrib = np.asarray(contributions, dtype=float)
    order = np.argsort(-contrib)
    out: list[dict] = []

    def make(i: int) -> dict:
        name = feature_names[i]
        value = feature_row[name]
        return {
            "feature": name,
            "title": FEATURE_TITLES.get(name, name),
            "text": describe(name, value),
            "contribution": round(float(contrib[i]), 4),
            "direction": "raises" if contrib[i] > 0 else "lowers",
        }

    pos = [i for i in order if contrib[i] > 0.01][:top_pos]
    neg = [i for i in order[::-1] if contrib[i] < -0.01][:top_neg]
    out.extend(make(i) for i in pos)
    out.extend(make(i) for i in neg)
    return out


def attach_impact(drivers: list[dict], prob: float) -> list[dict]:
    """Approximate each driver's effect in percentage points of absolute risk.

    Uses the local linearisation d(p) ~= p * (1 - p) * d(logit), which is a good
    approximation for the small contributions seen here.
    """
    for d in drivers:
        d["impact_pts"] = round(float(prob * (1 - prob) * d["contribution"] * 100), 2)
    return drivers
