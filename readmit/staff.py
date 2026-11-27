"""Hospital departments and the attending-doctor roster (single hospital)."""
from __future__ import annotations

from .features import CATEGORY_LEVELS

DEPARTMENTS = [d for d in CATEGORY_LEVELS["department"] if d != "General Ward (unassigned)"]

DOCTORS: dict[str, list[str]] = {
    "Internal Medicine": ["Dr. Meera Nair", "Dr. Anil Kapoor"],
    "Emergency Medicine": ["Dr. Rahul Bose", "Dr. Farah Siddiqui"],
    "Family Medicine": ["Dr. Kavita Sharma", "Dr. Naveen Reddy"],
    "Cardiology": ["Dr. Vikram Iyer", "Dr. Shalini Rao"],
    "Surgery": ["Dr. Arjun Mehta", "Dr. Deepa Pillai"],
    "Nephrology & Urology": ["Dr. Suresh Gupta", "Dr. Anjali Joshi"],
    "Orthopedics": ["Dr. Manoj Verma", "Dr. Priya Das"],
    "Pulmonology": ["Dr. Imran Khan", "Dr. Lakshmi Narayan"],
    "Psychiatry": ["Dr. Rohit Banerjee", "Dr. Nisha Chopra"],
    "Oncology & Hematology": ["Dr. Ramesh Naidu", "Dr. Radha Kulkarni"],
    "Neurology": ["Dr. Karthik Subramanian", "Dr. Pooja Desai"],
    "Gastroenterology": ["Dr. Sanjay Patel", "Dr. Divya Menon"],
    "Endocrinology": ["Dr. Harish Rao", "Dr. Zoya Ahmed"],
    "Obstetrics & Gynecology": ["Dr. Rekha Singh", "Dr. Maria Fernandes"],
    "Pediatrics": ["Dr. Prakash Shetty", "Dr. Grace Thomas"],
    "Rehabilitation": ["Dr. Mohan Das", "Dr. Aarti Kulkarni"],
    "Other Specialties": ["Dr. Faisal Sheikh", "Dr. Sarah D'Souza"],
}

# Department -> a representative medical-specialty string in the source schema.
DEPT_TO_SPECIALTY = {
    "Internal Medicine": "InternalMedicine", "Emergency Medicine": "Emergency/Trauma",
    "Family Medicine": "Family/GeneralPractice", "Cardiology": "Cardiology", "Surgery": "Surgery-General",
    "Nephrology & Urology": "Nephrology", "Orthopedics": "Orthopedics", "Pulmonology": "Pulmonology",
    "Psychiatry": "Psychiatry", "Oncology & Hematology": "Oncology", "Neurology": "Neurology",
    "Gastroenterology": "Gastroenterology", "Endocrinology": "Endocrinology",
    "Obstetrics & Gynecology": "ObstetricsandGynecology", "Pediatrics": "Pediatrics",
    "Rehabilitation": "PhysicalMedicineandRehabilitation", "Other Specialties": "Radiologist",
}


def default_doctor(department: str, key: int = 0) -> str:
    pool = DOCTORS.get(department) or DOCTORS["Internal Medicine"]
    return pool[int(key) % len(pool)]


def doctors_for(department: str | None = None) -> list[str]:
    """Roster doctors for a department plus any active registered clinicians in that department."""
    names = list(DOCTORS.get(department, [])) if department else [n for v in DOCTORS.values() for n in v]
    try:
        from . import auth
        u = auth.users_df()
        u = u[(u["role"] == "Clinician") & (u["status"] == "Active")]
        if department:
            u = u[u["department"] == department]
        for n in u["full_name"]:
            if n not in names:
                names.append(n)
    except Exception:  # noqa: BLE001 - roster must never break a page
        pass
    return names or [n for v in DOCTORS.values() for n in v]
