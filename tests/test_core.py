"""Core tests: features, scoring/explanations, interventions, discharge text, clinician-in-the-loop workflow."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from readmit import config, discharge, interventions, pipeline, store
from readmit.features import CATEGORY_LEVELS, MODEL_FEATURES, icd9_group, prepare
from readmit.i18n import LANGUAGES

pytestmark = pytest.mark.skipif(not config.MODEL_PATH.exists(), reason="run `python -m readmit.train` first")


def raw_patient(**over) -> pd.DataFrame:
    row = {"encounter_id": 990000001, "patient_nbr": 1, "race": "Caucasian", "gender": "Female", "age": "[70-80)",
           "admission_type_id": 1, "discharge_disposition_id": 3, "admission_source_id": 7, "time_in_hospital": 8,
           "payer_code": "SP", "medical_specialty": "Cardiology", "num_lab_procedures": 60, "num_procedures": 2,
           "num_medications": 22, "number_outpatient": 0, "number_emergency": 2, "number_inpatient": 3, "diag_1": "428",
           "diag_2": "250.01", "diag_3": "414", "number_diagnoses": 9, "A1Cresult": ">8", "insulin": "Up", "change": "Ch",
           "diabetesMed": "Yes"}
    row.update(over)
    return pd.DataFrame([row])


def test_icd9_grouping():
    assert icd9_group("250.83") == "Diabetes"
    assert icd9_group("428") == "Circulatory"
    assert icd9_group("486") == "Respiratory"
    assert icd9_group("V57") == "Other"
    assert icd9_group(np.nan) == "Unknown"


def test_features_fixed_schema():
    _, f = prepare(raw_patient())
    assert list(f.columns) == MODEL_FEATURES
    assert f["department"].iloc[0] == "Cardiology"
    assert set(f["discharge_group"].cat.categories) == set(CATEGORY_LEVELS["discharge_group"])
    assert f["prior_visits_total"].iloc[0] == 5


def test_missing_values_are_imputed_and_flagged():
    from readmit import impute
    row = raw_patient(medical_specialty=None, payer_code=None, admission_type_id=6, admission_source_id=17,
                      discharge_disposition_id=18)
    cleaned, f = prepare(row)
    assert impute.imputed_lists(cleaned)[0] == impute.IMPUTABLE          # all five flagged
    assert f["department"].iloc[0] != "General Ward (unassigned)"
    assert f["payer_group"].iloc[0] not in ("Unknown", "Self-pay")       # never guesses self-pay
    assert f["admission_type"].iloc[0] != "Other" and f["admission_source"].iloc[0] != "Other"
    assert f["discharge_group"].iloc[0] == "Home"
    _, f2 = prepare(row)                                                  # deterministic
    assert (f.astype(str).values == f2.astype(str).values).all()
    # complete records are untouched and unflagged
    full_cleaned, full = prepare(raw_patient())
    assert impute.imputed_lists(full_cleaned)[0] == [] and full["department"].iloc[0] == "Cardiology"


def test_score_has_drivers_and_tier():
    from readmit.model import RiskModel
    m = RiskModel.load()
    hi = m.score(raw_patient()).iloc[0]
    lo = m.score(raw_patient(time_in_hospital=1, number_inpatient=0, number_emergency=0, num_medications=4,
                             discharge_disposition_id=1, number_diagnoses=2, insulin="No", A1Cresult="None",
                             change="No", age="[40-50)", payer_code="MC", diag_1="250.01", diag_2=None, diag_3=None)).iloc[0]
    assert 0 < lo["risk_prob"] < hi["risk_prob"] < 1
    assert hi["risk_tier"] == "High"
    assert any(d["direction"] == "raises" for d in hi["drivers"])
    assert len(hi["drivers"]) >= 3


def test_interventions_follow_drivers():
    from readmit.model import RiskModel
    r = RiskModel.load().score(raw_patient()).iloc[0]
    feats = {c: r[f"f_{c}"] for c in MODEL_FEATURES}
    recs = interventions.recommend(feats, r["drivers"], "High", date.today())
    names = " ".join(x["name"] for x in recs)
    assert "follow-up call" in names.lower()
    assert any(x["category"] == "Reminder" for x in recs)
    assert 3 <= len(recs) <= 5
    low = interventions.recommend(feats, r["drivers"], "Low", date.today())
    assert [x["category"] for x in low] == ["Reminder"]
    assert 0 < interventions.combined_rrr([x["intervention_id"] for x in recs]) <= interventions.MAX_COMBINED_RRR


@pytest.mark.parametrize("lang", list(LANGUAGES))
def test_discharge_text_complete(lang):
    patient = {"name": "Test Patient", "los": 5, "features": {"primary_dx_group": "Circulatory", "insulin": "Up", "change": "Ch",
                                                              "diabetesMed": "Yes"}, "discharge_date": date.today().isoformat()}
    items = [{"category": "Follow-up call", "due_date": date.today().isoformat(), "name": "Call"},
             {"category": "Home visit", "due_date": date.today().isoformat(), "name": "Visit"}]
    doc = discharge.build_discharge_instructions(patient, items, lang)
    assert "{" not in doc["text"] and "}" not in doc["text"]
    assert "Test Patient" in doc["text"]
    msgs = discharge.build_reminders(patient, items, lang)
    assert len(msgs) >= 3 and all("{" not in m["text"] for m in msgs)


def test_clinician_in_the_loop(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    store.init_db()
    today = date.today()
    raw = pd.concat([raw_patient(encounter_id=990000001),
                     raw_patient(encounter_id=990000002, time_in_hospital=1, number_inpatient=0, number_emergency=0,
                                 num_medications=4, discharge_disposition_id=1, number_diagnoses=2, insulin="No",
                                 A1Cresult="None", change="No", age="[40-50)", payer_code="MC", diag_1="250.01",
                                 diag_2=None, diag_3=None)], ignore_index=True)
    pipeline.register_patients(raw, [today + timedelta(days=1)] * 2, "Pre-discharge", source="test")

    hi = store.get_patient(990000001)
    lo = store.get_patient(990000002)
    assert hi["risk_tier"] == "High" and hi["review_status"] == "Pending review"
    assert lo["risk_tier"] == "Low" and lo["review_status"] == "Not required"
    # no clinical tasks exist for the high-risk patient before review
    assert store.tasks_df(990000001).empty

    recs = store.recommendations_df(990000001)
    keep = list(recs["rec_id"])[:-1]
    store.review_patient(990000001, "Dr. Test", "approve", "drop last", keep)
    t = store.tasks_df(990000001)
    assert len(t) == len(keep)
    assert store.get_patient(990000001)["review_status"] == "Approved with changes"

    tid = int(t.iloc[0]["task_id"])
    for _ in range(store.MAX_ATTEMPTS):
        store.update_task(tid, "Unable to reach", "Coordinator", "no answer")
    assert bool(store.tasks_df(990000001).set_index("task_id").loc[tid, "escalate"])
    store.update_task(tid, "Completed", "Coordinator", "reached")
    assert store.tasks_df(990000001).set_index("task_id").loc[tid, "status"] == "Completed"
    assert len(store.audit_df(990000001)) >= 4


def test_override_cancels_tasks(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t2.db")
    store.init_db()
    pipeline.register_patients(raw_patient(), [date.today()], "Pre-discharge", source="test")
    store.review_patient(990000001, "Dr. Test", "override", "Stable, caregiver present", override_tier="Low")
    p = store.get_patient(990000001)
    assert p["review_status"] == "Flag overridden" and p["risk_tier"] == "Low" and p["model_tier"] == "High"
    assert (store.recommendations_df(990000001)["decision"] == "Rejected").all()
