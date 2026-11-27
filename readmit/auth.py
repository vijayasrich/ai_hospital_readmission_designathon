"""Authentication & role-based access control for a single-hospital deployment.

* Passwords: PBKDF2-HMAC-SHA256, per-user random salt, constant-time comparison.
* Registration: requires the hospital staff access code; new accounts are 'Pending approval'
  until a Hospital Administrator approves them.  Administrator accounts cannot self-register.
* Brute-force protection: lock-out after repeated failures.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta

import pandas as pd

from . import config

ITERATIONS = 240_000

ROLES: dict[str, str] = {
    "Clinician": "Physician / consultant. Reviews every High-risk flag and intervention plan, approves discharge instructions.",
    "Care Coordinator": "Nurse care coordinator. Works the prioritized list, tracks follow-ups, manages patient communication and adds patient data.",
    "Care Team Specialist": "Pharmacist, diabetes educator, social worker, case manager or transitional-care nurse. Completes assigned intervention tasks.",
    "Hospital Administrator": "Quality / operations lead. Dashboards, user management and the audit trail (no patient-level details).",
}
SELF_REGISTER_ROLES = ["Clinician", "Care Coordinator", "Care Team Specialist"]
SPECIALTIES = ["Clinical Pharmacist", "Diabetes Educator", "Social Worker", "Case Manager", "Transitional Care Nurse",
               "Nurse Care Manager"]
STAFF_DEPARTMENTS = [
    "Internal Medicine", "Emergency Medicine", "Family Medicine", "Cardiology", "Surgery", "Nephrology & Urology",
    "Orthopedics", "Pulmonology", "Psychiatry", "Oncology & Hematology", "Neurology", "Gastroenterology", "Endocrinology",
    "Obstetrics & Gynecology", "Pediatrics", "Rehabilitation", "Care Coordination Office", "Pharmacy", "Social Work",
    "Quality & Administration",
]

# What each role may do (page access is derived from this in the app).
PERMISSIONS: dict[str, set[str]] = {
    "Clinician": {"view_patients", "review", "approve_docs", "update_tasks", "queue_messages", "intake", "manage_patients"},
    "Care Coordinator": {"view_patients", "update_tasks", "queue_messages", "intake", "manage_patients"},
    "Care Team Specialist": {"view_patients", "update_tasks"},
    "Hospital Administrator": {"view_audit", "manage_users"},
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
    user_id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, salt TEXT NOT NULL, iterations INTEGER NOT NULL,
    full_name TEXT NOT NULL, staff_id TEXT UNIQUE NOT NULL, role TEXT NOT NULL, specialty TEXT, department TEXT,
    license_no TEXT, email TEXT, phone TEXT,
    status TEXT NOT NULL DEFAULT 'Pending approval',
    created_at TEXT, approved_by TEXT, approved_at TEXT, last_login TEXT,
    failed_attempts INTEGER DEFAULT 0, locked_until TEXT
);
"""

DEMO_USERS = [
    dict(username="dr.nair", password="Clinician@123", full_name="Dr. Meera Nair", staff_id="EMP-1001", role="Clinician",
         department="Internal Medicine", license_no="MCI-45821", email="meera.nair@citygeneral.example", phone="9000010001"),
    dict(username="coord.ravi", password="Coord@1234", full_name="Ravi Kumar", staff_id="EMP-2001", role="Care Coordinator",
         department="Care Coordination Office", email="ravi.kumar@citygeneral.example", phone="9000020001"),
    dict(username="pharm.imran", password="Pharm@1234", full_name="Imran Shaikh", staff_id="EMP-3001", role="Care Team Specialist",
         specialty="Clinical Pharmacist", department="Pharmacy", email="imran.shaikh@citygeneral.example", phone="9000030001"),
    dict(username="admin", password="Admin@1234", full_name="Hospital Administrator", staff_id="EMP-9001",
         role="Hospital Administrator", department="Quality & Administration", email="admin@citygeneral.example", phone="9000090001"),
]


# ----------------------------------------------------------------------------------------
@contextmanager
def _db():
    con = sqlite3.connect(config.AUTH_DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init() -> None:
    with _db() as con:
        con.executescript(SCHEMA)


def _now() -> datetime:
    return datetime.now()


def _hash(password: str, salt: bytes, iterations: int = ITERATIONS) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations).hex()


def can(role: str | None, permission: str) -> bool:
    return permission in PERMISSIONS.get(role or "", set())


# ----------------------------------------------------------------------------------------
# Validation
# ----------------------------------------------------------------------------------------
def password_problems(pw: str) -> list[str]:
    out = []
    if len(pw) < 8:
        out.append("at least 8 characters")
    if not re.search(r"[A-Za-z]", pw):
        out.append("a letter")
    if not re.search(r"\d", pw):
        out.append("a digit")
    return out


def validate_registration(f: dict) -> list[str]:
    errs: list[str] = []
    if not f.get("full_name", "").strip() or len(f["full_name"].strip()) < 3:
        errs.append("Full name is required.")
    if not re.fullmatch(r"[A-Za-z0-9\-]{4,16}", f.get("staff_id", "").strip()):
        errs.append("Staff / employee ID must be 4-16 letters, digits or hyphens (e.g. EMP-1234).")
    if f.get("role") not in SELF_REGISTER_ROLES:
        errs.append("Please choose a valid role.")
    if f.get("role") == "Care Team Specialist" and f.get("specialty") not in SPECIALTIES:
        errs.append("Please choose your specialty.")
    if f.get("role") == "Clinician" and not re.fullmatch(r"[A-Za-z0-9/\-]{5,20}", f.get("license_no", "").strip()):
        errs.append("Clinicians must provide a valid medical registration / licence number.")
    if not f.get("department"):
        errs.append("Department is required.")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", f.get("email", "").strip()):
        errs.append("A valid email address is required.")
    if not re.fullmatch(r"\+?\d{10,13}", re.sub(r"[\s\-]", "", f.get("phone", ""))):
        errs.append("Phone must be 10-13 digits.")
    if not re.fullmatch(r"[a-z0-9._]{4,20}", f.get("username", "").strip().lower()):
        errs.append("Username must be 4-20 characters: letters, digits, '.' or '_'.")
    probs = password_problems(f.get("password", ""))
    if probs:
        errs.append("Password needs " + ", ".join(probs) + ".")
    if f.get("password") != f.get("confirm"):
        errs.append("Passwords do not match.")
    if not hmac.compare_digest(f.get("access_code", "").strip().encode(), config.HOSPITAL_ACCESS_CODE.encode()):
        errs.append("Invalid hospital staff access code.")
    return errs


# ----------------------------------------------------------------------------------------
# Account operations
# ----------------------------------------------------------------------------------------
def _insert(f: dict, status: str, approved_by: str | None = None) -> None:
    salt = secrets.token_bytes(16)
    now = _now().isoformat(timespec="seconds")
    with _db() as con:
        con.execute(
            "INSERT INTO users(username,password_hash,salt,iterations,full_name,staff_id,role,specialty,department,license_no,email,phone,"
            "status,created_at,approved_by,approved_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f["username"].strip().lower(), _hash(f["password"], salt), salt.hex(), ITERATIONS, f["full_name"].strip(),
             f["staff_id"].strip().upper(), f["role"], f.get("specialty"), f.get("department"), (f.get("license_no") or "").strip() or None,
             f.get("email", "").strip(), re.sub(r"[\s\-]", "", f.get("phone", "")), status, now, approved_by,
             now if approved_by else None))


def register(f: dict) -> tuple[bool, list[str]]:
    """Self-registration. Returns (ok, error messages)."""
    init()
    errs = validate_registration(f)
    if errs:
        return False, errs
    try:
        _insert(f, "Pending approval")
    except sqlite3.IntegrityError as e:
        msg = str(e).lower()
        if "username" in msg:
            return False, ["That username is already taken."]
        if "staff_id" in msg:
            return False, ["An account already exists for this staff ID."]
        return False, ["Could not create the account."]
    return True, []


def ensure_demo_users() -> None:
    init()
    with _db() as con:
        n = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if n == 0:
        for u in DEMO_USERS:
            _insert(u, "Active", approved_by="system")


def authenticate(username: str, password: str) -> tuple[dict | None, str]:
    """Return (user, message). ``user`` is None unless the login is fully allowed."""
    init()
    username = (username or "").strip().lower()
    generic = "Invalid username or password."
    with _db() as con:
        row = con.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row is None:
            _hash(password or "", b"0" * 16)  # equalise timing
            return None, generic
        if row["locked_until"] and datetime.fromisoformat(row["locked_until"]) > _now():
            mins = int((datetime.fromisoformat(row["locked_until"]) - _now()).total_seconds() // 60) + 1
            return None, f"Too many failed attempts. Try again in about {mins} minute(s)."
        ok = hmac.compare_digest(_hash(password or "", bytes.fromhex(row["salt"]), row["iterations"]), row["password_hash"])
        if not ok:
            fails = (row["failed_attempts"] or 0) + 1
            locked = (_now() + timedelta(minutes=config.LOCKOUT_MINUTES)).isoformat() if fails >= config.MAX_FAILED_LOGINS else None
            con.execute("UPDATE users SET failed_attempts=?, locked_until=? WHERE user_id=?",
                        (0 if locked else fails, locked, row["user_id"]))
            return None, generic if not locked else f"Too many failed attempts. Account locked for {config.LOCKOUT_MINUTES} minutes."
        if row["status"] != "Active":
            return None, {"Pending approval": "Your registration is awaiting approval by the Hospital Administrator.",
                          "Rejected": "Your registration was not approved. Please contact the Hospital Administrator.",
                          "Disabled": "This account has been disabled. Please contact the Hospital Administrator."}.get(row["status"], generic)
        con.execute("UPDATE users SET failed_attempts=0, locked_until=NULL, last_login=? WHERE user_id=?",
                    (_now().isoformat(timespec="seconds"), row["user_id"]))
    return public_user(dict(row)), "ok"


def public_user(row: dict) -> dict:
    """The session-safe view of a user (never contains hash / salt)."""
    return {"user_id": row["user_id"], "username": row["username"], "name": row["full_name"], "staff_id": row["staff_id"],
            "role": row["role"], "specialty": row.get("specialty"), "department": row.get("department"),
            "license_no": row.get("license_no"), "email": row.get("email"), "phone": row.get("phone")}


def get_user(user_id: int) -> dict | None:
    with _db() as con:
        row = con.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
    return dict(row) if row else None


def users_df() -> pd.DataFrame:
    init()
    with _db() as con:
        return pd.read_sql_query(
            "SELECT user_id, username, full_name, staff_id, role, specialty, department, license_no, email, phone, status, "
            "created_at, approved_by, approved_at, last_login FROM users ORDER BY "
            "CASE status WHEN 'Pending approval' THEN 0 ELSE 1 END, user_id", con)


def set_status(user_id: int, status: str, actor: str) -> None:
    with _db() as con:
        con.execute("UPDATE users SET status=?, approved_by=?, approved_at=?, failed_attempts=0, locked_until=NULL WHERE user_id=?",
                    (status, actor, _now().isoformat(timespec="seconds"), user_id))


def change_password(user_id: int, current: str, new: str, confirm: str) -> tuple[bool, str]:
    u = get_user(user_id)
    if u is None or not hmac.compare_digest(_hash(current, bytes.fromhex(u["salt"]), u["iterations"]), u["password_hash"]):
        return False, "Current password is incorrect."
    probs = password_problems(new)
    if probs:
        return False, "New password needs " + ", ".join(probs) + "."
    if new != confirm:
        return False, "New passwords do not match."
    _set_password(user_id, new)
    return True, "Password changed."


def forgot_password(username: str, staff_id: str, email: str, new: str, confirm: str) -> tuple[bool, str]:
    """Reset a forgotten password by proving identity with staff ID + registered email."""
    init()
    generic = "The details you entered do not match our records."
    username = (username or "").strip().lower()
    with _db() as con:
        row = con.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row is None:
            return False, generic
        if row["locked_until"] and datetime.fromisoformat(row["locked_until"]) > _now():
            return False, "Too many failed attempts. Please try again in a few minutes."
        match = (hmac.compare_digest((staff_id or "").strip().upper().encode(), row["staff_id"].encode())
                 and hmac.compare_digest((email or "").strip().lower().encode(), (row["email"] or "").lower().encode()))
        if not match:
            fails = (row["failed_attempts"] or 0) + 1
            locked = (_now() + timedelta(minutes=config.LOCKOUT_MINUTES)).isoformat() if fails >= config.MAX_FAILED_LOGINS else None
            con.execute("UPDATE users SET failed_attempts=?, locked_until=? WHERE user_id=?",
                        (0 if locked else fails, locked, row["user_id"]))
            return False, generic
        if row["status"] != "Active":
            return False, "This account is not active. Please contact the Hospital Administrator."
    probs = password_problems(new)
    if probs:
        return False, "New password needs " + ", ".join(probs) + "."
    if new != confirm:
        return False, "New passwords do not match."
    _set_password(row["user_id"], new)
    with _db() as con:
        con.execute("UPDATE users SET failed_attempts=0, locked_until=NULL WHERE user_id=?", (row["user_id"],))
    return True, "Password reset. You can now sign in."


def reset_password(user_id: int) -> str:
    """Administrator reset: returns a one-time temporary password."""
    temp = "Tmp" + secrets.token_urlsafe(6) + "9"
    _set_password(user_id, temp)
    with _db() as con:
        con.execute("UPDATE users SET failed_attempts=0, locked_until=NULL WHERE user_id=?", (user_id,))
    return temp


def _set_password(user_id: int, pw: str) -> None:
    salt = secrets.token_bytes(16)
    with _db() as con:
        con.execute("UPDATE users SET password_hash=?, salt=?, iterations=? WHERE user_id=?", (_hash(pw, salt), salt.hex(), ITERATIONS, user_id))
