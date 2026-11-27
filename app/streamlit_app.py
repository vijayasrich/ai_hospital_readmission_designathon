"""Entry point:  streamlit run app/streamlit_app.py"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for p in (str(HERE), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

import streamlit as st  # noqa: E402

from readmit import auth, config, pipeline, store  # noqa: E402

st.set_page_config(page_title="Readmission Risk & Care Coordination", page_icon="🏥", layout="wide")

import ui  # noqa: E402


def bootstrap() -> None:
    """First run: train the model, seed the demo database and create demo accounts if missing."""
    if not config.MODEL_PATH.exists():
        with st.spinner("First run: training the readmission model on the UCI dataset (about 30 s) ..."):
            from readmit import train
            train.main()
    if not config.DB_PATH.exists():
        with st.spinner("Preparing demo patients, worklist and follow-up tasks ..."):
            from readmit import seed_demo
            seed_demo.main()
    auth.ensure_demo_users()


bootstrap()
store.init_db()

SESSION_KEYS = ("user_obj", "last_active", "selected_patient", "last_manual", "priorities_refreshed", "profile_origin",
                "profile_section", "profile_review", "cohort_tier")

# ---------------------------------------------------------------- session / idle timeout
user = st.session_state.get("user_obj")
if user is not None:
    last = st.session_state.get("last_active", datetime.now())
    if (datetime.now() - last).total_seconds() > config.SESSION_TIMEOUT_MIN * 60:
        store.audit(user["name"], "session_timeout")
        for k in SESSION_KEYS:
            st.session_state.pop(k, None)
        st.session_state["timed_out"] = True
        user = None
    else:
        st.session_state["last_active"] = datetime.now()

# ---------------------------------------------------------------- pages by role
P = {
    "dashboard": st.Page("views/dashboard.py", title="Dashboard", icon="📊", default=True),
    "worklist": st.Page("views/worklist.py", title="Prioritized Worklist", icon="📋"),
    "review": st.Page("views/review.py", title="Clinician Review", icon="🩺"),
    "tracking": st.Page("views/tracking.py", title="Follow-up Tracker", icon="✅"),
    "comms": st.Page("views/comms.py", title="Patient Discharge Summary", icon="💬"),
    "intake": st.Page("views/intake.py", title="Add Patient Data", icon="➕"),
    "users": st.Page("views/users_admin.py", title="User Management", icon="🛡️"),
    # reachable only by clicking through from cards / tables (not listed in the sidebar)
    "patient": st.Page("views/patient.py", title="Patient Profile", icon="🧑‍⚕️"),
    "cohort": st.Page("views/risk_cohort.py", title="Risk Cohort", icon="🎯"),
}
SIDEBAR_PAGES = {
    "Clinician": ["dashboard", "worklist", "review", "tracking", "comms"],
    "Care Coordinator": ["dashboard", "worklist", "tracking", "comms"],
    "Care Team Specialist": ["dashboard", "worklist", "tracking"],
    "Hospital Administrator": ["dashboard", "users"],
}
HIDDEN_PAGES = ["patient", "cohort"]


def sign_out() -> None:
    u = st.session_state.get("user_obj")
    if u:
        store.audit(u["name"], "logout")
    for k in list(st.session_state.keys()):
        del st.session_state[k]
    st.rerun()


if user is None:
    # Signed out: one page (sign-in / registration / password help), no sidebar, no navigation links.
    st.navigation([st.Page("views/login.py", title="Sign in", icon="🔐", default=True)], position="hidden").run()
    st.stop()

visible = SIDEBAR_PAGES[user["role"]]
hidden = (HIDDEN_PAGES if auth.can(user["role"], "view_patients") else []) + (
    ["intake"] if auth.can(user["role"], "intake") else [])
if "priorities_refreshed" not in st.session_state:
    pipeline.refresh_priorities()
    st.session_state["priorities_refreshed"] = True

nav = st.navigation([P[k] for k in visible + hidden], position="hidden")

with st.sidebar:
    st.markdown("### 🏥 " + config.HOSPITAL_NAME)
    st.caption("Readmission Risk & Care Coordination")
    for k in visible:
        st.page_link(P[k])
    if auth.can(user["role"], "manage_users"):
        st.divider()
        with st.expander("Demo tools"):
            st.caption("Re-generates the demo patients relative to today's date (~30 s). User accounts are kept.")
            if st.button("Reset demo data"):
                with st.spinner("Re-seeding ..."):
                    from readmit import seed_demo
                    seed_demo.main()
                st.session_state.pop("priorities_refreshed", None)
                st.rerun()
ui.render_topbar(user, sign_out)
nav.run()
