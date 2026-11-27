"""Build a realistic demo environment.

Usage:  python -m readmit.seed_demo

* Uses ONLY held-out patients (never seen in training).
* ``history`` table: the whole held-out cohort with *synthetic* discharge dates spread over the
  last 12 months (ordered by encounter_id, a proxy for time) -> department trend dashboard.
  The UCI dataset has no calendar dates, so dates are simulated and labelled as such in the UI.
* Demo worklist: ~100 patients awaiting discharge (today..+3 days) + ~120 patients already
  discharged with clinician-approved plans and partly-completed follow-up tasks.
"""
from __future__ import annotations

import random
from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import config, interventions, pipeline, store
from .features import EXCLUDED_DISPOSITIONS
from .model import RiskModel

N_PRE, N_POST = 140, 120
REVIEWER = "Dr. Meera Nair"


def _load_holdout() -> pd.DataFrame:
    ids = set(pd.read_csv(config.HOLDOUT_IDS_PATH)["encounter_id"])
    raw = pd.read_csv(config.RAW_CSV, low_memory=False)
    raw = raw[raw["encounter_id"].isin(ids) & ~raw["discharge_disposition_id"].isin(EXCLUDED_DISPOSITIONS)]
    raw = raw.sort_values("encounter_id").reset_index(drop=True)
    # Demo cohort: patients under 75, each with a deterministic exact age inside their 10-year band.
    return raw[pipeline.exact_ages(raw) <= pipeline.MAX_DEMO_AGE].reset_index(drop=True)


def build_history(model: RiskModel, hold: pd.DataFrame, exclude_ids: set[int]) -> pd.DataFrame:
    h = hold[~hold["encounter_id"].isin(exclude_ids)].reset_index(drop=True)
    scored = model.score(h, with_drivers=False)
    end = date.today() - timedelta(days=31)
    start = end - timedelta(days=365)
    n = len(scored)
    # evenly spread across the window in encounter-id order (+ a little jitter for realism)
    rng = np.random.default_rng(7)
    offsets = (np.arange(n) / n * 365 + rng.uniform(-3, 3, n)).clip(0, 364).astype(int)
    out = pd.DataFrame({
        "encounter_id": scored["encounter_id"].astype(int),
        "discharge_date": [(start + timedelta(days=int(o))).isoformat() for o in offsets],
        "department": scored["f_department"].astype(str),
        "primary_dx": scored["f_primary_dx_group"].astype(str),
        "age_band": scored["age"].astype(str),
        "los": scored["f_time_in_hospital"].astype(int),
        "risk_prob": scored["risk_prob"].astype(float),
        "risk_tier": scored["risk_tier"],
        "readmitted_30d": (h["readmitted"] == "<30").astype(int).to_numpy(),
    })
    return out


def _simulate_progress(rng: random.Random) -> None:
    """Move discharged patients' tasks through realistic statuses."""
    today = date.today().isoformat()
    tasks = store.tasks_df()
    for t in tasks.itertuples():
        if t.discharge_status != "Discharged" or t.status != "Open":
            continue
        actor = t.assignee
        due_passed = t.due_date < today
        r = rng.random()
        if t.category == "Reminder":
            store.update_task(t.task_id, "Completed", "Reminder Service", "Reminder messages scheduled", "Delivered")
        elif due_passed:
            if r < 0.72:
                store.update_task(t.task_id, "Completed", actor, "Completed as planned",
                                  rng.choice(["Patient stable", "Patient reassured", "Issue resolved", "Appointment attended"]))
            elif r < 0.84:
                for _ in range(rng.choice([1, 2, 3])):
                    store.update_task(t.task_id, "Unable to reach", actor, "No answer on phone")
            elif r < 0.92:
                store.update_task(t.task_id, "In progress", actor, "Rescheduling with patient")
            # else: leave Open and overdue
        else:
            if r < 0.3:
                store.update_task(t.task_id, "In progress", actor, "Started")


def main() -> None:
    model = RiskModel.load()
    hold = _load_holdout()
    rng = random.Random(11)
    today = date.today()

    sample = hold.sample(N_PRE + N_POST, random_state=5).reset_index(drop=True)
    pre, post = sample.iloc[:N_PRE].reset_index(drop=True), sample.iloc[N_PRE:].reset_index(drop=True)

    store.reset_db()
    interventions.build_catalog(force=True)

    print("Building historical cohort ...")
    history = build_history(model, hold, set(sample["encounter_id"].astype(int)))
    store.save_history(history)
    print(f"  {len(history):,} historical discharges")

    print("Registering pre-discharge patients ...")
    offsets = [0] * 45 + [1] * 45 + [2] * 30 + [3] * 20
    rng.shuffle(offsets)
    pipeline.register_patients(pre, [today + timedelta(days=o) for o in offsets], "Pre-discharge",
                               source="demo-feed", actor="EHR feed", model=model)

    print("Registering discharged patients ...")
    back = [rng.randint(1, 24) for _ in range(len(post))]
    pipeline.register_patients(post, [today - timedelta(days=b) for b in back], "Discharged",
                               source="demo-feed", actor="EHR feed", model=model)

    # Clinician has already reviewed the discharged cohort (and a handful of pre-discharge patients).
    pdf = store.patients_df()
    pending = pdf[(pdf["review_status"] == "Pending review")]
    to_review = list(pending[pending["discharge_status"] == "Discharged"]["patient_id"])
    pre_pending = pending[pending["discharge_status"] == "Pre-discharge"].sort_values("priority_score", ascending=False)
    to_review += list(pre_pending["patient_id"].iloc[2:10])  # leave the very top ones for the live demo

    for pid in to_review:
        recs = store.recommendations_df(pid)
        ids = list(recs["rec_id"])
        if len(ids) > 2 and rng.random() < 0.25:
            drop = rng.choice(ids[1:])
            ids.remove(drop)
            store.review_patient(pid, REVIEWER, "approve", "Dropped one item - not clinically needed.", ids)
        else:
            store.review_patient(pid, REVIEWER, "approve", "Plan reviewed and agreed.", ids)
    _simulate_progress(rng)

    # Record 30-day outcomes for the oldest discharges (monitoring window nearly closed).
    for r in store.patients_df().itertuples():
        if r.discharge_status == "Discharged" and r.discharge_date <= (today - timedelta(days=22)).isoformat():
            prob = {"High": 0.16, "Medium": 0.10, "Low": 0.05}[r.risk_tier]
            store.set_outcome(r.patient_id, "Readmitted within 30 days" if rng.random() < prob else "No readmission", "EHR feed")

    store.audit("system", "demo_seeded", None, f"pre={len(pre)} post={len(post)} history={len(history)}")
    final = store.patients_df()
    print(final.groupby(["discharge_status", "risk_tier"]).size().unstack(fill_value=0))
    print("Review status:", final["review_status"].value_counts().to_dict())
    print("Tasks:", store.tasks_df()["status"].value_counts().to_dict())


if __name__ == "__main__":
    main()
