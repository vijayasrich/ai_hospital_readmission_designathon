"""SQLite persistence: patients, recommendations, clinician reviews, follow-up tasks, messages, audit log."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta

import pandas as pd

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS patients(
    patient_id INTEGER PRIMARY KEY,
    patient_nbr TEXT, name TEXT, gender TEXT, age_band TEXT, age INTEGER, department TEXT,
    primary_dx TEXT, los INTEGER, admit_date TEXT, discharge_date TEXT,
    discharge_status TEXT DEFAULT 'Pre-discharge',
    language TEXT DEFAULT 'en', phone TEXT, doctor TEXT, raw_json TEXT,
    risk_prob REAL, risk_pct REAL, risk_tier TEXT, model_tier TEXT, priority_score REAL,
    review_status TEXT DEFAULT 'Pending review',
    outcome_30d TEXT DEFAULT 'Monitoring',
    features_json TEXT, drivers_json TEXT, source TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS recommendations(
    rec_id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER, intervention_id TEXT, name TEXT, category TEXT, owner_role TEXT,
    rationale TEXT, due_date TEXT, rank INTEGER,
    decision TEXT DEFAULT 'Proposed', clinician_note TEXT, added_by_clinician INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tasks(
    task_id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER, rec_id INTEGER, intervention_id TEXT, name TEXT, category TEXT,
    owner_role TEXT, assignee TEXT, due_date TEXT,
    status TEXT DEFAULT 'Open', attempts INTEGER DEFAULT 0, outcome TEXT,
    created_at TEXT, updated_at TEXT, completed_at TEXT
);
CREATE TABLE IF NOT EXISTS task_events(
    id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER, ts TEXT, actor TEXT, event TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS reviews(
    id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER, ts TEXT, reviewer TEXT,
    decision TEXT, note TEXT, original_tier TEXT, final_tier TEXT
);
CREATE TABLE IF NOT EXISTS discharge_docs(
    patient_id INTEGER, language TEXT, status TEXT, approved_by TEXT, approved_at TEXT,
    PRIMARY KEY(patient_id, language)
);
CREATE TABLE IF NOT EXISTS messages(
    id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER, ts TEXT, channel TEXT,
    language TEXT, kind TEXT, scheduled_for TEXT, text TEXT, status TEXT
);
CREATE TABLE IF NOT EXISTS audit_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, action TEXT, patient_id INTEGER, detail TEXT
);
CREATE INDEX IF NOT EXISTS ix_tasks_patient ON tasks(patient_id);
CREATE INDEX IF NOT EXISTS ix_recs_patient ON recommendations(patient_id);
"""

OPEN_STATUSES = ("Open", "In progress", "Unable to reach")
TASK_STATUSES = ["Open", "In progress", "Completed", "Unable to reach", "Cancelled"]
MAX_ATTEMPTS = 3

ASSIGNEES = {
    "Care Coordinator (RN)": ["Ravi Kumar", "Anita Joseph", "Sunita Rao"],
    "Clinical Pharmacist": ["Pharm. Imran Shaikh", "Pharm. Divya Menon"],
    "Transitional Care Nurse": ["Nurse Lakshmi Iyer", "Nurse Joseph D'Souza"],
    "Diabetes Educator": ["Educator Farah Khan"],
    "Scheduler": ["Scheduling Desk"],
    "Case Manager": ["Case Mgr. Arjun Verma", "Case Mgr. Neha Gupta"],
    "Nurse Care Manager": ["Nurse Mgr. Priya Nair"],
    "Social Worker": ["SW. Kavita Desai"],
    "Automated": ["Reminder Service"],
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


@contextmanager
def db():
    con = sqlite3.connect(config.DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init_db() -> None:
    with db() as con:
        con.executescript(SCHEMA)
        cols = {r["name"] for r in con.execute("PRAGMA table_info(patients)")}
        for c in ("doctor", "raw_json"):  # lightweight migration for databases created by older versions
            if c not in cols:
                con.execute(f"ALTER TABLE patients ADD COLUMN {c} TEXT")


def reset_db() -> None:
    if config.DB_PATH.exists():
        config.DB_PATH.unlink()
    init_db()


def _df(sql: str, params: tuple = ()) -> pd.DataFrame:
    with db() as con:
        return pd.read_sql_query(sql, con, params=params)


def audit(actor: str, action: str, patient_id: int | None = None, detail: str = "") -> None:
    with db() as con:
        con.execute("INSERT INTO audit_log(ts,actor,action,patient_id,detail) VALUES(?,?,?,?,?)",
                    (_now(), actor, action, patient_id, detail))


# ----------------------------------------------------------------------------------------
# Patients & recommendations
# ----------------------------------------------------------------------------------------
PATIENT_COLS = ["patient_id", "patient_nbr", "name", "gender", "age_band", "age", "department", "primary_dx", "los",
                "admit_date", "discharge_date", "discharge_status", "language", "phone", "doctor", "raw_json", "risk_prob", "risk_pct",
                "risk_tier", "model_tier", "priority_score", "review_status", "outcome_30d", "features_json",
                "drivers_json", "source", "created_at"]


def insert_patient(rec: dict, recommendations: list[dict], actor: str = "system") -> None:
    rec = {**rec, "created_at": _now()}
    cols = [c for c in PATIENT_COLS if c in rec]
    with db() as con:
        con.execute(f"INSERT OR REPLACE INTO patients({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                    [rec[c] for c in cols])
        con.execute("DELETE FROM recommendations WHERE patient_id=?", (rec["patient_id"],))
        for r in recommendations:
            con.execute(
                "INSERT INTO recommendations(patient_id,intervention_id,name,category,owner_role,rationale,due_date,rank,decision)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (rec["patient_id"], r["intervention_id"], r["name"], r["category"], r["owner_role"],
                 r["rationale"], r["due_date"], r["rank"], r.get("decision", "Proposed")))
    audit(actor, "patient_scored", rec["patient_id"],
          f"tier={rec['risk_tier']} prob={rec['risk_prob']:.3f} source={rec.get('source')}")


def patients_df() -> pd.DataFrame:
    return _df("SELECT patient_id,patient_nbr,name,gender,age_band,age,department,doctor,primary_dx,los,admit_date,discharge_date,"
               "discharge_status,language,phone,risk_prob,risk_pct,risk_tier,model_tier,priority_score,review_status,"
               "outcome_30d,source FROM patients")


def worklist_df() -> pd.DataFrame:
    """Patients plus top driver text and a short list of suggested interventions (for the worklist table)."""
    pts = _df("SELECT patient_id,name,gender,age_band,age,department,doctor,primary_dx,los,discharge_date,discharge_status,language,"
              "risk_prob,risk_pct,risk_tier,priority_score,review_status,outcome_30d,drivers_json FROM patients")
    if pts.empty:
        return pts
    recs = _df("SELECT patient_id, name, category, decision, rank FROM recommendations WHERE decision!='Rejected' ORDER BY rank")
    sugg = recs[recs["category"] != "Reminder"].groupby("patient_id")["name"].apply(lambda s: " | ".join(s.head(3)))
    pts["suggested_interventions"] = pts["patient_id"].map(sugg).fillna("Automated reminders only")

    def top(js: str) -> str:
        d = [x for x in json.loads(js or "[]") if x["direction"] == "raises"][:2]
        return "; ".join(x["text"] for x in d)

    pts["top_drivers"] = pts["drivers_json"].map(top)
    return pts.drop(columns=["drivers_json"])


def get_patient(patient_id: int) -> dict | None:
    with db() as con:
        row = con.execute("SELECT * FROM patients WHERE patient_id=?", (int(patient_id),)).fetchone()
    if row is None:
        return None
    d = dict(row)
    d["features"] = json.loads(d.pop("features_json") or "{}")
    d["drivers"] = json.loads(d.pop("drivers_json") or "[]")
    d["raw"] = json.loads(d.pop("raw_json") or "null")
    return d


def recommendations_df(patient_id: int) -> pd.DataFrame:
    return _df("SELECT * FROM recommendations WHERE patient_id=? ORDER BY rank", (int(patient_id),))


def all_recommendations_df() -> pd.DataFrame:
    return _df("SELECT patient_id, intervention_id, decision FROM recommendations WHERE decision!='Rejected'")


def reviews_df(patient_id: int) -> pd.DataFrame:
    return _df("SELECT * FROM reviews WHERE patient_id=? ORDER BY id DESC", (int(patient_id),))


def audit_df(patient_id: int | None = None, limit: int = 300) -> pd.DataFrame:
    if patient_id is None:
        return _df("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))
    return _df("SELECT * FROM audit_log WHERE patient_id=? ORDER BY id DESC LIMIT ?", (int(patient_id), limit))


def update_patient(patient_id: int, **fields) -> None:
    if not fields:
        return
    with db() as con:
        con.execute(f"UPDATE patients SET {','.join(k + '=?' for k in fields)} WHERE patient_id=?",
                    [*fields.values(), int(patient_id)])


def purge_tasks(patient_id: int) -> None:
    """Remove all follow-up tasks (and their events) for a patient."""
    with db() as con:
        con.execute("DELETE FROM task_events WHERE task_id IN (SELECT task_id FROM tasks WHERE patient_id=?)", (patient_id,))
        con.execute("DELETE FROM tasks WHERE patient_id=?", (patient_id,))


def shift_due_dates(patient_id: int, days: int) -> None:
    """Move recommendation / task due dates when the planned discharge date changes."""
    if not days:
        return
    with db() as con:
        for table in ("recommendations", "tasks"):
            rows = con.execute(f"SELECT rowid AS rid, due_date FROM {table} WHERE patient_id=?", (patient_id,)).fetchall()
            for r in rows:
                if r["due_date"]:
                    new = (date.fromisoformat(r["due_date"]) + timedelta(days=days)).isoformat()
                    con.execute(f"UPDATE {table} SET due_date=? WHERE rowid=?", (new, r["rid"]))


def delete_patient(patient_id: int, actor: str) -> None:
    """Delete a patient and everything attached to them (the audit trail keeps a record)."""
    p = get_patient(patient_id)
    if p is None:
        return
    purge_tasks(patient_id)
    with db() as con:
        for table in ("recommendations", "reviews", "discharge_docs", "messages", "patients"):
            con.execute(f"DELETE FROM {table} WHERE patient_id=?", (int(patient_id),))
    audit(actor, "patient_deleted", patient_id, f"{p['name']} ({p['department']})")


# ----------------------------------------------------------------------------------------
# Clinician review
# ----------------------------------------------------------------------------------------
def _assignee(role: str, patient_id: int) -> str:
    pool = ASSIGNEES.get(role, ["Care Team"])
    return pool[int(patient_id) % len(pool)]


def _create_task(con, patient_id: int, rec) -> None:
    exists = con.execute("SELECT 1 FROM tasks WHERE rec_id=?", (rec["rec_id"],)).fetchone()
    if exists:
        return
    now = _now()
    cur = con.execute(
        "INSERT INTO tasks(patient_id,rec_id,intervention_id,name,category,owner_role,assignee,due_date,status,created_at,updated_at)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (patient_id, rec["rec_id"], rec["intervention_id"], rec["name"], rec["category"], rec["owner_role"],
         _assignee(rec["owner_role"], patient_id), rec["due_date"], "Open", now, now))
    con.execute("INSERT INTO task_events(task_id,ts,actor,event,note) VALUES(?,?,?,?,?)",
                (cur.lastrowid, now, "system", "Task created", "Created after clinician approval"))


def review_patient(patient_id: int, reviewer: str, decision: str, note: str = "",
                   approved_rec_ids: list[int] | None = None, added: list[dict] | None = None,
                   override_tier: str | None = None) -> None:
    """Record a clinician review.

    decision: 'approve'  - approve selected recommendations (others rejected)
              'override' - clinician disagrees with the risk flag (needs ``override_tier`` + note)
              'info'     - request more information (patient stays in queue)
    Only approved recommendations become follow-up tasks.
    """
    patient = get_patient(patient_id)
    if patient is None:
        raise ValueError("Unknown patient")
    approved_rec_ids = approved_rec_ids or []
    added = added or []
    now = _now()

    with db() as con:
        recs = con.execute("SELECT * FROM recommendations WHERE patient_id=? ORDER BY rank", (patient_id,)).fetchall()
        final_tier = patient["risk_tier"]

        if decision == "approve":
            n_rejected = 0
            for r in recs:
                if r["rec_id"] in approved_rec_ids:
                    con.execute("UPDATE recommendations SET decision='Approved' WHERE rec_id=?", (r["rec_id"],))
                else:
                    con.execute("UPDATE recommendations SET decision='Rejected' WHERE rec_id=?", (r["rec_id"],))
                    n_rejected += 1
            for a in added:
                con.execute(
                    "INSERT INTO recommendations(patient_id,intervention_id,name,category,owner_role,rationale,due_date,rank,decision,added_by_clinician)"
                    " VALUES(?,?,?,?,?,?,?,?,?,1)",
                    (patient_id, a["intervention_id"], a["name"], a["category"], a["owner_role"],
                     "Added by clinician" + (f": {note}" if note else ""), a["due_date"], 99, "Approved"))
            for r in con.execute("SELECT * FROM recommendations WHERE patient_id=? AND decision='Approved'", (patient_id,)):
                _create_task(con, patient_id, r)
            status = "Approved with changes" if (n_rejected or added) else "Approved"
            con.execute("UPDATE patients SET review_status=? WHERE patient_id=?", (status, patient_id))

        elif decision == "override":
            final_tier = override_tier or "Low"
            con.execute("UPDATE recommendations SET decision='Rejected' WHERE patient_id=? AND decision='Proposed'", (patient_id,))
            con.execute("UPDATE tasks SET status='Cancelled', updated_at=? WHERE patient_id=? AND status IN ('Open','In progress')",
                        (now, patient_id))
            con.execute("UPDATE patients SET review_status='Flag overridden', risk_tier=? WHERE patient_id=?",
                        (final_tier, patient_id))

        elif decision == "info":
            con.execute("UPDATE patients SET review_status='More information requested' WHERE patient_id=?", (patient_id,))
        else:
            raise ValueError(f"Unknown decision {decision}")

        con.execute("INSERT INTO reviews(patient_id,ts,reviewer,decision,note,original_tier,final_tier) VALUES(?,?,?,?,?,?,?)",
                    (patient_id, now, reviewer, decision, note, patient["risk_tier"], final_tier))
    audit(reviewer, f"clinician_review:{decision}", patient_id, note)


def approve_discharge_doc(patient_id: int, language: str, approver: str) -> None:
    with db() as con:
        con.execute("INSERT OR REPLACE INTO discharge_docs VALUES(?,?,?,?,?)",
                    (patient_id, language, "Approved", approver, _now()))
    audit(approver, "discharge_instructions_approved", patient_id, f"language={language}")


def discharge_doc_status(patient_id: int, language: str) -> dict | None:
    with db() as con:
        row = con.execute("SELECT * FROM discharge_docs WHERE patient_id=? AND language=?", (patient_id, language)).fetchone()
    return dict(row) if row else None


# ----------------------------------------------------------------------------------------
# Follow-up tasks
# ----------------------------------------------------------------------------------------
def tasks_df(patient_id: int | None = None) -> pd.DataFrame:
    base = ("SELECT t.*, p.name AS patient_name, p.department, p.risk_tier, p.risk_prob, p.discharge_date, p.discharge_status "
            "FROM tasks t JOIN patients p ON p.patient_id=t.patient_id")
    df = _df(base + (" WHERE t.patient_id=?" if patient_id is not None else "") + " ORDER BY t.due_date",
             (int(patient_id),) if patient_id is not None else ())
    if df.empty:
        df["overdue"] = []
        return df
    today = date.today().isoformat()
    df["overdue"] = df["status"].isin(OPEN_STATUSES) & (df["due_date"] < today)
    df["escalate"] = (df["status"] == "Unable to reach") & (df["attempts"] >= MAX_ATTEMPTS)
    return df


def update_task(task_id: int, status: str, actor: str, note: str = "", outcome: str | None = None) -> None:
    now = _now()
    with db() as con:
        row = con.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown task")
        attempts = row["attempts"] + (1 if status == "Unable to reach" else 0)
        completed_at = now if status == "Completed" else None
        con.execute("UPDATE tasks SET status=?, attempts=?, outcome=COALESCE(?, outcome), updated_at=?, completed_at=? WHERE task_id=?",
                    (status, attempts, outcome, now, completed_at, task_id))
        con.execute("INSERT INTO task_events(task_id,ts,actor,event,note) VALUES(?,?,?,?,?)",
                    (task_id, now, actor, f"Status -> {status}", note))
    audit(actor, f"task:{status}", row["patient_id"], f"{row['name']} {note}".strip())


def patient_task_events_df(patient_id: int) -> pd.DataFrame:
    """All task events for a patient (newest first) with the task name."""
    return _df("SELECT e.ts, t.name AS task, e.actor, e.event, e.note FROM task_events e JOIN tasks t ON t.task_id=e.task_id "
               "WHERE t.patient_id=? ORDER BY e.id DESC", (int(patient_id),))


def task_events_df(task_id: int) -> pd.DataFrame:
    return _df("SELECT ts, actor, event, note FROM task_events WHERE task_id=? ORDER BY id DESC", (int(task_id),))


def set_outcome(patient_id: int, outcome: str, actor: str) -> None:
    update_patient(patient_id, outcome_30d=outcome)
    audit(actor, "outcome_recorded", patient_id, outcome)


def mark_discharged(patient_id: int, actor: str) -> None:
    update_patient(patient_id, discharge_status="Discharged")
    audit(actor, "marked_discharged", patient_id)


# ----------------------------------------------------------------------------------------
# Messages
# ----------------------------------------------------------------------------------------
def queue_messages(patient_id: int, language: str, msgs: list[dict], channel: str, actor: str) -> int:
    now = _now()
    with db() as con:
        for m in msgs:
            con.execute("INSERT INTO messages(patient_id,ts,channel,language,kind,scheduled_for,text,status) VALUES(?,?,?,?,?,?,?,?)",
                        (patient_id, now, channel, language, m["kind"], m["when"], m["text"], "Queued (simulated - not sent)"))
    audit(actor, "reminders_queued", patient_id, f"{len(msgs)} via {channel} ({language})")
    return len(msgs)


def messages_df(patient_id: int | None = None) -> pd.DataFrame:
    if patient_id is None:
        return _df("SELECT m.*, p.name AS patient_name FROM messages m JOIN patients p USING(patient_id) ORDER BY m.id DESC LIMIT 500")
    return _df("SELECT * FROM messages WHERE patient_id=? ORDER BY scheduled_for", (int(patient_id),))


# ----------------------------------------------------------------------------------------
# Historical cohort (for dashboard trends)
# ----------------------------------------------------------------------------------------
def save_history(df: pd.DataFrame) -> None:
    with db() as con:
        df.to_sql("history", con, if_exists="replace", index=False)


def history_df() -> pd.DataFrame:
    try:
        df = _df("SELECT * FROM history")
    except Exception:
        return pd.DataFrame()
    if not df.empty:
        df["discharge_date"] = pd.to_datetime(df["discharge_date"])
    return df
