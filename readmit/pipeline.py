"""Glue: raw patient data -> scored patients -> recommendations -> persisted worklist."""
from __future__ import annotations

import json
import random
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import interventions, staff, store
from .features import EXCLUDED_DISPOSITIONS, MODEL_FEATURES, band_from_age, exact_age_from_band, validate_raw
from .model import RiskModel

_FIRST_F = ["Aarti", "Meera", "Sunita", "Priya", "Lakshmi", "Fatima", "Anjali", "Kavya", "Deepa", "Rekha", "Nisha",
            "Sarah", "Maria", "Linda", "Grace", "Zoya", "Radha", "Pooja", "Divya", "Shalini"]
_FIRST_M = ["Rahul", "Arjun", "Vikram", "Suresh", "Ramesh", "Imran", "Karthik", "Anil", "Manoj", "Sanjay", "Rohit",
            "John", "David", "Michael", "Ravi", "Mohan", "Prakash", "Naveen", "Faisal", "Harish"]
_LAST = ["Sharma", "Reddy", "Iyer", "Nair", "Khan", "Patel", "Singh", "Das", "Menon", "Rao", "Gupta", "Joshi",
         "Verma", "Pillai", "Naidu", "Shaikh", "D'Souza", "Kulkarni", "Banerjee", "Chopra"]
_LANG_WEIGHTS = (["en"] * 40) + (["hi"] * 25) + (["ta"] * 18) + (["te"] * 17)

MAX_DEMO_AGE = 74  # demo cohort: patients under 75


def synthetic_identity(encounter_id: int, gender: str) -> dict:
    """Deterministic synthetic name / language / phone for demo patients (the dataset is de-identified)."""
    rnd = random.Random(int(encounter_id))
    first = rnd.choice(_FIRST_F if gender == "Female" else _FIRST_M if gender == "Male" else _FIRST_F + _FIRST_M)
    return {
        "name": f"{first} {rnd.choice(_LAST)}",
        "language": rnd.choice(_LANG_WEIGHTS),
        "phone": f"+91 90000 {rnd.randint(10000, 99999)}",
    }


def priority_score(risk_pct: float, discharge_date: date | None, discharge_status: str, today: date | None = None) -> float:
    """Worklist priority 0-100 = 75 % relative risk + 25 % discharge urgency (pre-discharge only)."""
    today = today or date.today()
    urgency = 0.0
    if discharge_status == "Pre-discharge" and discharge_date is not None:
        days = (discharge_date - today).days
        urgency = {0: 1.0, 1: 0.67, 2: 0.33}.get(days, 1.0 if days < 0 else 0.0)
    return round(100 * (0.75 * float(risk_pct) / 100 + 0.25 * urgency), 1)


def _py(v):
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        return None if np.isnan(v) else float(v)
    return v


def check_upload(df: pd.DataFrame) -> tuple[bool, str]:
    missing = validate_raw(df)
    if missing:
        return False, "Missing required column(s): " + ", ".join(missing)
    if df.empty:
        return False, "The file contains no rows."
    return True, ""


def exact_ages(raw: pd.DataFrame) -> pd.Series:
    """Exact age per row of a raw (banded) frame."""
    return pd.Series([exact_age_from_band(e, b) for e, b in zip(raw["encounter_id"], raw["age"])], index=raw.index)


def _raw_dict(row: pd.Series) -> dict:
    d = {}
    for k, v in row.items():
        if k == "readmitted":  # never persist the ground-truth label
            continue
        if isinstance(v, float) and np.isnan(v):
            v = None
        d[k] = _py(v) if v is not None and not pd.isna(v) else None
    return d


def _record(row, raw_row: pd.Series, meta: dict, d_date: date, status: str, source: str, catalog, today: date):
    """Build the patients-table record and the recommendation list for one scored row."""
    feats = {c: _py(row[f"f_{c}"]) for c in MODEL_FEATURES}
    pid = int(row["encounter_id"])
    ident = synthetic_identity(pid, row["gender"])
    name = meta.get("name") or ident["name"]
    age = int(meta.get("age") if meta.get("age") is not None else exact_age_from_band(pid, row["age"]))
    doctor = meta.get("doctor") or staff.default_doctor(feats["department"], pid)
    los = int(feats["time_in_hospital"] or 1)
    tier = row["risk_tier"]
    drivers = [dict(d) for d in row["drivers"]]
    for d in drivers:
        if d.get("feature") == "age_mid":
            d["text"] = f"Age {age}"
    recs = interventions.recommend(feats, drivers, tier, d_date, catalog)
    if tier == "Low":  # low risk -> automated reminders only -> auto-approved standard care
        for r in recs:
            r["decision"] = "Approved"
    rec = {
        "patient_id": pid, "patient_nbr": str(row["patient_nbr"]), "name": name, "gender": row["gender"],
        "age_band": row["age"], "age": age, "department": feats["department"], "doctor": doctor,
        "primary_dx": feats["primary_dx_group"], "los": los,
        "admit_date": (d_date - timedelta(days=los)).isoformat(), "discharge_date": d_date.isoformat(),
        "discharge_status": status, "language": meta.get("language") or ident["language"],
        "phone": meta.get("phone") or ident["phone"],
        "risk_prob": float(row["risk_prob"]), "risk_pct": float(row["risk_pct"]), "risk_tier": tier, "model_tier": tier,
        "priority_score": priority_score(row["risk_pct"], d_date, status, today),
        "review_status": "Pending review" if tier in ("High", "Medium") else "Not required",
        "features_json": json.dumps({**feats, "_imputed": list(row["imputed"])}),
        "drivers_json": json.dumps(drivers), "raw_json": json.dumps(_raw_dict(raw_row)), "source": source,
    }
    return rec, recs


def _persist(rec: dict, recs: list[dict], actor: str) -> None:
    store.insert_patient(rec, recs, actor=actor)
    if rec["risk_tier"] == "Low":
        with store.db() as con:
            for r in con.execute("SELECT * FROM recommendations WHERE patient_id=? AND decision='Approved'",
                                 (rec["patient_id"],)).fetchall():
                store._create_task(con, rec["patient_id"], r)


def register_patients(raw: pd.DataFrame, discharge_dates: list[date] | None = None, discharge_status: str = "Pre-discharge",
                      source: str = "upload", actor: str = "system", model: RiskModel | None = None,
                      meta: list[dict] | None = None) -> pd.DataFrame:
    """Score ``raw`` rows, generate recommendations and persist them.  Returns the scored frame.

    ``meta`` optionally carries per-row ``name``, ``age`` (exact), ``doctor``, ``language``, ``phone``.
    """
    model = model or RiskModel.load()
    store.init_db()
    raw = raw.reset_index(drop=True)
    scored = model.score(raw)
    catalog = interventions.load_catalog()
    today = date.today()
    if discharge_dates is None:
        discharge_dates = [today + timedelta(days=1)] * len(scored)
    for i, (_, row) in enumerate(scored.iterrows()):
        rec, recs = _record(row, raw.iloc[i], (meta[i] if meta else {}) or {}, discharge_dates[i], discharge_status,
                            source, catalog, today)
        _persist(rec, recs, actor)
    return scored


def update_patient_details(patient_id: int, actor: str, *, name: str | None = None, age: int | None = None,
                           gender: str | None = None, department: str | None = None, doctor: str | None = None,
                           discharge_date: date | None = None, language: str | None = None, phone: str | None = None,
                           model: RiskModel | None = None) -> str:
    """Edit a patient.  Changing age / gender / department re-scores the risk; returns a short summary."""
    p = store.get_patient(patient_id)
    if p is None:
        raise ValueError("Unknown patient")
    today = date.today()
    old_dd = date.fromisoformat(p["discharge_date"]) if p["discharge_date"] else today
    new_dd = discharge_date or old_dd
    new = {"name": (name or p["name"]).strip(), "age": int(age if age is not None else p["age"]),
           "gender": gender or p["gender"], "department": department or p["department"],
           "doctor": doctor or p["doctor"], "language": language or p["language"], "phone": phone or p["phone"]}
    clinical = (new["age"] != p["age"] or new["gender"] != p["gender"] or new["department"] != p["department"])
    reviewed = p["review_status"] in ("Approved", "Approved with changes", "Flag overridden")
    notes = []

    if clinical and p.get("raw"):
        raw = dict(p["raw"])
        raw["age"] = band_from_age(new["age"])
        raw["gender"] = new["gender"]
        raw["medical_specialty"] = staff.DEPT_TO_SPECIALTY.get(new["department"], raw.get("medical_specialty"))
        model = model or RiskModel.load()
        raw_df = pd.DataFrame([raw])
        row = model.score(raw_df).iloc[0]
        if not reviewed:
            # not yet signed off by a clinician -> rebuild the plan from the new risk profile
            store.purge_tasks(patient_id)
            rec, recs = _record(row, raw_df.iloc[0], new, new_dd, p["discharge_status"], p.get("source") or "edit",
                                interventions.load_catalog(), today)
            rec["outcome_30d"] = p["outcome_30d"]
            _persist(rec, recs, actor)
            notes.append(f"risk re-scored: {rec['risk_pct']:.0f}th percentile, {rec['risk_tier']} tier")
        else:
            drivers = [dict(d) for d in row["drivers"]]
            for d in drivers:
                if d.get("feature") == "age_mid":
                    d["text"] = f"Age {new['age']}"
            feats = {c: _py(row[f"f_{c}"]) for c in MODEL_FEATURES}
            store.update_patient(
                patient_id, age=new["age"], age_band=row["age"], gender=new["gender"], department=new["department"],
                risk_prob=float(row["risk_prob"]), risk_pct=float(row["risk_pct"]), model_tier=row["risk_tier"],
                drivers_json=json.dumps(drivers), features_json=json.dumps({**feats, "_imputed": list(row["imputed"])}),
                raw_json=json.dumps(_raw_dict(raw_df.iloc[0])), primary_dx=feats["primary_dx_group"])
            notes.append("risk re-scored (clinician decision and approved plan kept)")
    elif clinical:
        notes.append("risk not re-scored (no stored clinical record)")

    if not (clinical and not reviewed and p.get("raw")):
        store.update_patient(patient_id, name=new["name"], age=new["age"], gender=new["gender"],
                             department=new["department"], doctor=new["doctor"], language=new["language"],
                             phone=new["phone"])
        if new_dd != old_dd:
            store.shift_due_dates(patient_id, (new_dd - old_dd).days)
            store.update_patient(patient_id, discharge_date=new_dd.isoformat(),
                                 admit_date=(new_dd - timedelta(days=int(p["los"] or 1))).isoformat())
    cur = store.get_patient(patient_id)
    store.update_patient(patient_id, priority_score=priority_score(
        cur["risk_pct"], date.fromisoformat(cur["discharge_date"]), cur["discharge_status"], today))
    store.audit(actor, "patient_edited", patient_id, "; ".join(notes) or "details updated")
    return "; ".join(notes) or "Details updated."


def refresh_priorities() -> None:
    """Recompute worklist priority (urgency changes as days pass)."""
    df = store.patients_df()
    today = date.today()
    for r in df.itertuples():
        d = date.fromisoformat(r.discharge_date) if r.discharge_date else None
        store.update_patient(r.patient_id, priority_score=priority_score(r.risk_pct, d, r.discharge_status, today))


def excluded_mask(raw: pd.DataFrame) -> pd.Series:
    """Rows whose disposition makes 30-day readmission inapplicable (expired / hospice)."""
    if "discharge_disposition_id" not in raw.columns:
        return pd.Series(False, index=raw.index)
    return pd.to_numeric(raw["discharge_disposition_id"], errors="coerce").isin(EXCLUDED_DISPOSITIONS)
