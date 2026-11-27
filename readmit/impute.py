"""Principled handling of missing / non-informative values in the UCI dataset.

Large gaps in the source data (medical specialty 49 % missing, payer code 40 %, "unknown / not mapped"
admission and discharge codes 4-11 %) would otherwise show up as "Unknown" categories on the dashboards and
as spurious model drivers.  Rules are *fitted on the training split only* and applied identically at scoring time.

Strategy
--------
department        sampled from the department mix observed for patients with the same primary-diagnosis group
                  (deterministic per encounter id) -> keeps the department dashboards realistic instead of piling
                  everyone into one 'most common' department.
payer             most common payer for the patient's age band (never 'Self-pay', so no referrals are triggered by a guess)
admission type    most common type given the admission source
admission source  most common source given the admission type
discharge dest.   most common destination ('Home')
race / gender     NOT imputed - shown as 'Unknown / not recorded' (we do not invent demographics)
HbA1c / glucose   'None' means *test not performed* - a legitimate clinical category, kept as 'Not measured'
weight            97 % missing - not used
Every imputed field is flagged per patient (``flags``) and shown in the patient profile.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from . import config

RULES_PATH = config.ARTIFACTS / "imputation_rules.json"
_CACHE: dict = {}

UNKNOWN_TYPE_IDS = {5, 6, 8}          # Not available / NULL / Not mapped
UNKNOWN_SOURCE_IDS = {9, 15, 17, 20, 21}   # Not available / NULL / Not mapped / Unknown
UNKNOWN_DISPO_IDS = {18, 25, 26}      # NULL / Not mapped / Unknown
IMPUTABLE = ["department", "payer_group", "admission_type", "admission_source", "discharge_group"]

HANDLING_TABLE = [
    # field, how it is missing, treatment
    ("Medical specialty -> Department", "missing", "Imputed from primary-diagnosis group (sampled from observed department mix)"),
    ("Payer code", "missing / 'UN'", "Imputed: most common payer for the age band (never Self-pay)"),
    ("Admission type", "'Not available' / NULL / 'Not mapped'", "Imputed: most common type for the admission source"),
    ("Admission source", "'Not available' / NULL / unknown codes", "Imputed: most common source for the admission type"),
    ("Discharge disposition", "NULL / 'Not mapped' / 'Unknown'", "Imputed: most common destination (Home)"),
    ("Race", "'?'", "Not imputed - shown as 'Unknown' (demographics are never invented)"),
    ("HbA1c, max glucose", "'None' = test not performed", "Kept as a clinical category: 'Not measured'"),
    ("Weight", "97% missing", "Dropped - not used by the model"),
    ("Diagnosis codes 2-3", "missing", "Treated as 'no additional diagnosis'"),
]


def _int_series(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


def flags(cleaned: pd.DataFrame) -> pd.DataFrame:
    """Boolean frame: which of the imputable fields are missing / non-informative in each row."""
    payer = cleaned["payer_code"]
    return pd.DataFrame({
        "department": cleaned["medical_specialty"].isna(),
        "payer_group": payer.isna() | payer.astype(str).isin(["UN", "?", "nan"]),
        "admission_type": _int_series(cleaned["admission_type_id"]).isna() | _int_series(cleaned["admission_type_id"]).isin(UNKNOWN_TYPE_IDS),
        "admission_source": _int_series(cleaned["admission_source_id"]).isna() | _int_series(cleaned["admission_source_id"]).isin(UNKNOWN_SOURCE_IDS),
        "discharge_group": _int_series(cleaned["discharge_disposition_id"]).isna() | _int_series(cleaned["discharge_disposition_id"]).isin(UNKNOWN_DISPO_IDS),
    }, index=cleaned.index)


def imputed_lists(cleaned: pd.DataFrame) -> list[list[str]]:
    fl = flags(cleaned)
    return [[c for c in IMPUTABLE if row[c]] for _, row in fl.iterrows()]


def missing_summary(cleaned: pd.DataFrame) -> dict[str, float]:
    return {c: float(v) for c, v in flags(cleaned).mean().items()}


# ----------------------------------------------------------------------------------------
def _mode(s: pd.Series, default: str) -> str:
    return str(s.mode().iloc[0]) if len(s) else default


def fit(cleaned: pd.DataFrame) -> dict:
    """Learn the imputation rules from (training) rows."""
    from .features import (DX_GROUPS, _admission_source, _admission_type, _department, _discharge_group, _payer_group,
                           icd9_group)
    fl = flags(cleaned)
    dx = cleaned["diag_1"].map(icd9_group)
    dept = cleaned["medical_specialty"].map(_department)
    known = ~fl["department"]

    def dist(s: pd.Series) -> list[list]:
        return [[str(k), float(v)] for k, v in s.value_counts(normalize=True).items()]

    rules: dict = {"department_global": dist(dept[known]), "department_by_dx": {}}
    for g in DX_GROUPS:
        sub = dept[known & (dx == g)]
        if len(sub) >= 30:
            rules["department_by_dx"][g] = dist(sub)

    payer = cleaned["payer_code"].map(_payer_group)
    pk = ~fl["payer_group"]
    rules["payer_global"] = _mode(payer[pk], "Commercial / other")
    rules["payer_by_age"] = {a: _mode(payer[pk & (cleaned["age"] == a)], rules["payer_global"])
                             for a in cleaned["age"].dropna().unique() if (pk & (cleaned["age"] == a)).sum() >= 30}

    atype = cleaned["admission_type_id"].map(_admission_type)
    asrc = cleaned["admission_source_id"].map(_admission_source)
    tk, sk = ~fl["admission_type"], ~fl["admission_source"]
    rules["type_global"] = _mode(atype[tk], "Emergency")
    rules["source_global"] = _mode(asrc[sk], "Emergency Room")
    rules["type_by_source"] = {s: _mode(atype[tk & sk & (asrc == s)], rules["type_global"]) for s in asrc[sk].unique()}
    rules["source_by_type"] = {t: _mode(asrc[tk & sk & (atype == t)], rules["source_global"]) for t in atype[tk].unique()}

    disp = cleaned["discharge_disposition_id"].map(_discharge_group)
    rules["discharge_global"] = _mode(disp[~fl["discharge_group"]], "Home")
    return rules


def save_rules(rules: dict) -> None:
    RULES_PATH.write_text(json.dumps(rules, indent=1))
    _CACHE["rules"] = rules


def load_rules() -> dict | None:
    if "rules" not in _CACHE:
        _CACHE["rules"] = json.loads(RULES_PATH.read_text()) if RULES_PATH.exists() else None
    return _CACHE["rules"]


def _unit(eid) -> float:
    """Deterministic pseudo-uniform number in [0, 1) from an encounter id (so re-scoring is reproducible)."""
    try:
        n = int(float(eid))
    except (TypeError, ValueError):
        n = 0
    return ((n * 2654435761) % 4294967296) / 4294967296.0


def _draw(dist: list[list], u: float) -> str:
    acc = 0.0
    for name, p in dist:
        acc += p
        if u < acc:
            return name
    return dist[-1][0]


def apply(cleaned: pd.DataFrame, cat: pd.DataFrame, rules: dict) -> pd.DataFrame:
    """Return a copy of the categorical frame with missing fields filled according to ``rules``."""
    fl = flags(cleaned)
    out = cat.copy()
    src_known = ~fl["admission_source"]

    # admission type (uses source when known)
    m = fl["admission_type"]
    out.loc[m, "admission_type"] = [rules["type_by_source"].get(s, rules["type_global"]) if k else rules["type_global"]
                                    for s, k in zip(out.loc[m, "admission_source"], src_known[m])]
    # admission source (uses the now-complete type)
    m = fl["admission_source"]
    out.loc[m, "admission_source"] = [rules["source_by_type"].get(t, rules["source_global"]) for t in out.loc[m, "admission_type"]]
    # discharge destination
    out.loc[fl["discharge_group"], "discharge_group"] = rules["discharge_global"]
    # payer by age band
    m = fl["payer_group"]
    out.loc[m, "payer_group"] = [rules["payer_by_age"].get(a, rules["payer_global"]) for a in cleaned.loc[m, "age"]]
    # department by primary-diagnosis group (deterministic sampling from observed mix)
    m = fl["department"]
    out.loc[m, "department"] = [_draw(rules["department_by_dx"].get(g, rules["department_global"]), _unit(e))
                                for g, e in zip(out.loc[m, "primary_dx_group"], cleaned.loc[m, "encounter_id"])]
    return out
