"""Synthetic intervention catalogue and the rule engine that maps risk drivers -> interventions.

The catalogue (``data/intervention_catalog.csv``) is a *synthetic* table.  Effect sizes
(``relative_risk_reduction``) and costs are illustrative planning assumptions, to be replaced
by the hospital's own outcome data; they are used only for the bed-capacity estimate.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable

import pandas as pd

from . import config

CATALOG_ROWS = [
    # id, name, category, owner_role, due_hours, rrr, cost_usd, minutes, rule, description
    ("I01", "Post-discharge follow-up call (48-72 h)", "Follow-up call", "Care Coordinator (RN)", 72, 0.08, 15, 15,
     "universal_call", "Structured call: symptoms, medicines, appointments, red-flag check."),
    ("I02", "Medication reconciliation & pharmacist review", "Medication review", "Clinical Pharmacist", 72, 0.14, 45, 40,
     "polypharmacy", "Reconcile discharge vs. home medicines, remove duplicates, check interactions & adherence barriers."),
    ("I03", "Nurse home visit within 72 h", "Home visit", "Transitional Care Nurse", 72, 0.20, 140, 60,
     "high_utilizer", "In-home assessment of medicines, home safety, equipment and caregiver support."),
    ("I04", "Insulin & glucose self-management teaching", "Patient education", "Diabetes Educator", 72, 0.10, 60, 45,
     "insulin_change", "Teach-back on insulin dosing, glucose monitoring and hypo/hyperglycaemia response."),
    ("I05", "Endocrinology / diabetes clinic visit within 14 days", "Clinic appointment", "Scheduler", 336, 0.10, 120, 20,
     "poor_glycemic", "Book and confirm an outpatient visit to review glycaemic control and regimen."),
    ("I06", "Warm handoff to receiving facility / home-health agency", "Care handoff", "Care Coordinator (RN)", 24, 0.08, 25, 20,
     "facility_discharge", "Clinician-to-clinician handoff of problem list, medication changes and red flags."),
    ("I07", "Discharge-readiness & home-safety assessment", "Care planning", "Case Manager", 24, 0.07, 35, 30,
     "long_stay", "Confirm the patient is functionally ready, home supports are in place and equipment arranged."),
    ("I08", "Cardiology / PCP visit within 7 days + weight & BP monitoring plan", "Clinic appointment", "Scheduler", 168, 0.12, 120, 20,
     "cardio_dx", "Early review for cardiovascular conditions; daily weight / blood-pressure log."),
    ("I09", "Pulmonary follow-up & inhaler-technique review", "Clinic appointment", "Scheduler", 168, 0.11, 110, 20,
     "resp_dx", "Early respiratory review; check inhaler technique and action plan."),
    ("I10", "Enrol in nurse-led care-management programme", "Care planning", "Nurse Care Manager", 120, 0.15, 90, 30,
     "multimorbidity", "Ongoing proactive outreach for patients with several active conditions."),
    ("I11", "Caregiver engagement & fall-risk screening", "Patient education", "Case Manager", 72, 0.07, 30, 30,
     "elderly", "Involve family/caregiver in teach-back and screen for fall and frailty risk."),
    ("I12", "Social-work referral: coverage, transport, medicine affordability", "Social support", "Social Worker", 96, 0.08, 55, 30,
     "payer_risk", "Address insurance gaps, transport to appointments and cost barriers to medicines."),
    ("I13", "ED-diversion plan & 24/7 nurse-line enrolment", "Patient education", "Care Coordinator (RN)", 72, 0.09, 20, 20,
     "frequent_ed", "Give a clear 'who to call before the ED' plan and nurse-line number."),
    ("I14", "Urgent outreach after leaving against medical advice", "Follow-up call", "Care Coordinator (RN)", 24, 0.10, 20, 20,
     "left_ama", "Same-day call to assess symptoms and offer a safe return / follow-up plan."),
    ("I15", "Primary-care visit within 7 days", "Clinic appointment", "Scheduler", 168, 0.10, 100, 20,
     "universal_pcp", "Book and confirm a post-discharge primary-care visit."),
    ("I16", "Automated reminder messages (SMS / WhatsApp)", "Reminder", "Automated", 24, 0.03, 1, 0,
     "universal_reminder", "Medication, appointment and symptom check-in reminders in the patient's language."),
]
CATALOG_COLUMNS = ["intervention_id", "name", "category", "owner_role", "due_hours",
                   "relative_risk_reduction", "est_cost_usd", "effort_minutes", "trigger_rule", "description"]

MAX_COMBINED_RRR = 0.45  # diminishing returns cap


def build_catalog(force: bool = False) -> pd.DataFrame:
    if force or not config.INTERVENTION_CSV.exists():
        pd.DataFrame(CATALOG_ROWS, columns=CATALOG_COLUMNS).to_csv(config.INTERVENTION_CSV, index=False)
    return pd.read_csv(config.INTERVENTION_CSV)


def load_catalog() -> pd.DataFrame:
    return build_catalog()


def combined_rrr(ids: list[str], catalog: pd.DataFrame | None = None) -> float:
    """Combined relative risk reduction of several interventions (multiplicative, capped)."""
    cat = (catalog if catalog is not None else load_catalog()).set_index("intervention_id")
    keep = 1.0
    for i in ids:
        if i in cat.index:
            keep *= 1 - float(cat.loc[i, "relative_risk_reduction"])
    return min(1 - keep, MAX_COMBINED_RRR)


# ----------------------------------------------------------------------------------------
# Rule engine
# ----------------------------------------------------------------------------------------
@dataclass
class Rule:
    key: str
    applies: Callable[[dict, str], bool]          # (features, tier) -> bool
    rationale: Callable[[dict], str]
    linked_features: tuple[str, ...] = ()


def _n(f, k):  # numeric accessor
    v = f.get(k)
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


RULES: dict[str, Rule] = {r.key: r for r in [
    Rule("universal_call", lambda f, t: t in ("High", "Medium"),
         lambda f: "All High / Medium-risk patients receive an early structured follow-up call."),
    Rule("universal_reminder", lambda f, t: True,
         lambda f: "Low-cost reminders support adherence for every patient."),
    Rule("universal_pcp", lambda f, t: t == "High",
         lambda f: "High-risk patients need a primary-care visit within 7 days of discharge."),
    Rule("polypharmacy", lambda f, t: _n(f, "num_medications") >= 15 or _n(f, "n_med_changes") >= 2,
         lambda f: f"{int(_n(f, 'num_medications'))} medications and {int(_n(f, 'n_med_changes'))} dose changes -> high medication-error risk.",
         ("num_medications", "n_med_changes", "n_active_diabetes_meds")),
    Rule("high_utilizer", lambda f, t: _n(f, "number_inpatient") >= 2 or (t == "High" and _n(f, "prior_visits_total") >= 4),
         lambda f: f"{int(_n(f, 'number_inpatient'))} inpatient admissions and {int(_n(f, 'prior_visits_total'))} hospital contacts in the past year.",
         ("number_inpatient", "prior_visits_total")),
    Rule("frequent_ed", lambda f, t: _n(f, "number_emergency") >= 2,
         lambda f: f"{int(_n(f, 'number_emergency'))} emergency visits in the past year.",
         ("number_emergency",)),
    Rule("insulin_change", lambda f, t: f.get("insulin") in ("Up", "Down") or (f.get("insulin") == "Steady" and f.get("change") == "Ch"),
         lambda f: f"Insulin regimen changed during the stay ({f.get('insulin')}).",
         ("insulin", "change")),
    Rule("poor_glycemic", lambda f, t: f.get("A1Cresult") == ">8" or f.get("max_glu_serum") in (">200", ">300"),
         lambda f: "Poor glycaemic control (HbA1c > 8 % or serum glucose > 200 mg/dL).",
         ("A1Cresult", "max_glu_serum")),
    Rule("facility_discharge", lambda f, t: f.get("discharge_group") in ("Home with home health", "Skilled nursing / rehab / long-term care", "Other facility / hospital"),
         lambda f: f"Discharged to: {f.get('discharge_group')} -> information-handoff risk.",
         ("discharge_group",)),
    Rule("long_stay", lambda f, t: _n(f, "time_in_hospital") >= 7,
         lambda f: f"Long stay ({int(_n(f, 'time_in_hospital'))} days) suggests higher acuity / deconditioning.",
         ("time_in_hospital",)),
    Rule("cardio_dx", lambda f, t: f.get("primary_dx_group") == "Circulatory",
         lambda f: "Primary diagnosis is cardiovascular.", ("primary_dx_group",)),
    Rule("resp_dx", lambda f, t: f.get("primary_dx_group") == "Respiratory",
         lambda f: "Primary diagnosis is respiratory.", ("primary_dx_group",)),
    Rule("multimorbidity", lambda f, t: _n(f, "number_diagnoses") >= 8 or _n(f, "n_dx_groups") >= 3,
         lambda f: f"{int(_n(f, 'number_diagnoses'))} diagnoses across {int(_n(f, 'n_dx_groups'))} body systems.",
         ("number_diagnoses", "n_dx_groups")),
    Rule("elderly", lambda f, t: _n(f, "age_mid") >= 75,
         lambda f: f"Age {int(_n(f, 'age_mid') - 5)}-{int(_n(f, 'age_mid') + 5)} -> frailty / caregiver considerations.",
         ("age_mid",)),
    Rule("payer_risk", lambda f, t: f.get("payer_group") in ("Self-pay", "Unknown") and t != "Low",
         lambda f: f"Payer: {f.get('payer_group')} -> possible access / affordability barrier.",
         ("payer_group",)),
    Rule("left_ama", lambda f, t: f.get("discharge_group") == "Left against medical advice",
         lambda f: "Patient left against medical advice.", ("discharge_group",)),
]}

# Fixed ordering weight for universal / safety-critical rules so they stay near the top.
_PRIORITY_BOOST = {"left_ama": 100.0, "universal_call": 50.0, "universal_pcp": 5.0, "universal_reminder": -100.0}
_MAX_BY_TIER = {"High": 5, "Medium": 3, "Low": 1}


def recommend(features: dict, drivers: list[dict], tier: str, discharge_date: date | None = None,
              catalog: pd.DataFrame | None = None) -> list[dict]:
    """Return an ordered list of recommended interventions with rationale and due dates."""
    cat = catalog if catalog is not None else load_catalog()
    contrib = {d["feature"]: d["contribution"] for d in drivers if d["direction"] == "raises"}
    discharge_date = discharge_date or date.today()

    cands = []
    for _, row in cat.iterrows():
        rule = RULES.get(row["trigger_rule"])
        if rule is None or not rule.applies(features, tier):
            continue
        linked = sum(contrib.get(f, 0.0) for f in rule.linked_features)
        score = _PRIORITY_BOOST.get(rule.key, 0.0) + linked * 10 + float(row["relative_risk_reduction"]) * 10
        linked_txt = [d["text"] for d in drivers if d["feature"] in rule.linked_features and d["direction"] == "raises"]
        rationale = rule.rationale(features)
        if linked_txt:
            rationale += " (model driver: " + "; ".join(linked_txt) + ")"
        cands.append({
            "intervention_id": row["intervention_id"], "name": row["name"], "category": row["category"],
            "owner_role": row["owner_role"], "rationale": rationale, "score": score,
            "due_date": (discharge_date + timedelta(days=max(1, -(-int(row["due_hours"]) // 24)))).isoformat(),
        })
    cands.sort(key=lambda c: -c["score"])

    limit = _MAX_BY_TIER.get(tier, 1)
    chosen = [c for c in cands if c["intervention_id"] != "I16"][: max(limit - 1, 0) if tier != "Low" else 0]
    reminder = [c for c in cands if c["intervention_id"] == "I16"]
    chosen += reminder  # reminders are always included (cheap, automated)
    for rank, c in enumerate(chosen, 1):
        c["rank"] = rank
        c.pop("score", None)
    return chosen
