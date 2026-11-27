"""Central configuration: paths and tunable constants."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
ARTIFACTS = ROOT / "artifacts"
ARTIFACTS.mkdir(exist_ok=True)
DATA_DIR.mkdir(exist_ok=True)


def _find(name: str) -> Path:
    for base in (ROOT, DATA_DIR):
        p = base / name
        if p.exists():
            return p
    return ROOT / name


RAW_CSV = _find("diabetic_data.csv")
IDS_CSV = _find("IDS_mapping.csv")
INTERVENTION_CSV = DATA_DIR / "intervention_catalog.csv"

MODEL_PATH = ARTIFACTS / "risk_model.joblib"
METRICS_PATH = ARTIFACTS / "metrics.json"
HOLDOUT_IDS_PATH = ARTIFACTS / "holdout_encounter_ids.csv"
DB_PATH = ARTIFACTS / "care_coordination.db"

# Risk tiers are defined on the *validation* score distribution:
#   High   = top 20 % of scores, Medium = next 30 %, Low = the rest.
HIGH_TIER_QUANTILE = 0.80
MEDIUM_TIER_QUANTILE = 0.50

RANDOM_STATE = 42

# --- authentication (single-hospital deployment) ---
import os  # noqa: E402

AUTH_DB_PATH = ARTIFACTS / "users.db"           # kept separate so re-seeding demo data never wipes accounts
HOSPITAL_ACCESS_CODE = os.environ.get("READMIT_ACCESS_CODE", "CGH-STAFF-2026")  # staff must know this to self-register
SESSION_TIMEOUT_MIN = 30
MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 5
SHOW_DEMO_CREDENTIALS = True                    # set False in production

HOSPITAL_NAME = "City General Hospital"
CARE_TEAM_PHONE = "1800-000-0000"
