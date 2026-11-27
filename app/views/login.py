"""Single entry page: sign in, register as new staff, or forgot password (no sidebar, no page links)."""
from __future__ import annotations

import base64
from datetime import datetime
from pathlib import Path

import streamlit as st

import ui
from readmit import auth, config, store

st.markdown(ui.CSS, unsafe_allow_html=True)
# Hide the sidebar completely while signed out
st.markdown("""<style>
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"], [data-testid="collapsedControl"] {display:none !important;}
[data-testid="stHeaderActionElements"] {display:none !important;}
</style>""", unsafe_allow_html=True)

mode = st.session_state.setdefault("auth_mode", "signin")


def go(new_mode: str) -> None:
    st.session_state["auth_mode"] = new_mode


HERO = base64.b64encode((Path(__file__).resolve().parents[1] / "assets" / "login_hero.jpg").read_bytes()).decode()
LOGO = ('<svg width="38" height="38" viewBox="0 0 64 64"><circle cx="32" cy="32" r="32" fill="#2fb98a"/>'
        '<path d="M32 50c-9-7-15-12-15-19 0-5 4-9 9-9 3 0 5 1 6 3 1-2 3-3 6-3 5 0 9 4 9 9 0 7-6 12-15 19z" fill="#fff"/></svg>')

LOGIN_CSS = """
/* keep this page's own artwork: white page, green corners, photo only inside the card */
[data-testid="stApp"], [data-testid="stAppViewContainer"] {background:#ffffff !important; background-image:none !important;}
[data-testid="stHeader"] {background: transparent !important;}
[data-testid="stApp"]::before {content:""; position:fixed; top:0; right:0; width:46%; height:84px; background:#34b98b;
    clip-path:polygon(16% 0,100% 0,100% 100%,0 100%); z-index:0;}
[data-testid="stApp"]::after {content:""; position:fixed; bottom:0; left:0; width:22%; height:56px; background:#34b98b;
    clip-path:polygon(0 0,60% 100%,0 100%); z-index:0;}
.block-container {max-width:1020px; padding-top:3.2rem;}
.st-key-login_shell {border-radius:18px; overflow:hidden; background:#effcf8; padding:0; box-shadow:0 10px 30px rgba(16,24,40,.12);}
.st-key-login_shell [data-testid="stHorizontalBlock"] {gap:0;}
.lg-art {height:600px; margin:0; background-size:cover; background-position:center top;}
.st-key-login_shell [data-testid="stMarkdownContainer"]:has(.lg-art), .st-key-login_shell [data-testid="stElementContainer"]:has(.lg-art) {margin:0; padding:0;}
.st-key-login_panel {background:#effcf8; height:600px; padding:34px 38px; border-radius:0; overflow:auto;}
.st-key-forgot_link, .st-key-forgot_link [data-testid="stButton"] {display:flex !important; justify-content:flex-end !important; width:100%;}
.st-key-forgot_link button {width:auto !important; margin-left:auto; padding-right:0;}
.lg-brand {display:flex; align-items:center; gap:10px; font-size:1.35rem; font-weight:700; color:#1f9d78;}
.lg-sub {color:#5b6577; font-size:.82rem; margin:4px 0 18px 48px;}
.lg-title {font-size:1.6rem; font-weight:700; color:#0f3d33; margin:6px 0 10px;}
.st-key-login_panel input {background:#ffffff !important; border-radius:4px;}
.st-key-login_panel label p {font-size:.8rem; color:#6b7280;}
.st-key-login_panel [data-testid="stFormSubmitButton"] button {background:#2fb98a; border-color:#2fb98a; color:#fff; border-radius:4px; font-weight:600;}
.st-key-login_panel [data-testid="stFormSubmitButton"] button:hover {background:#26a07a; border-color:#26a07a;}
.st-key-login_panel [data-testid="stBaseButton-tertiary"] {color:#1f9d78;}
"""


def header() -> None:
    st.markdown(f'<div class="lg-brand">{LOGO}<span>{config.HOSPITAL_NAME}</span></div>'
                '<div class="lg-sub">Readmission Risk &amp; Care Coordination</div>', unsafe_allow_html=True)


# ------------------------------------------------------------------------------------------------ sign in
if mode == "signin":
    st.markdown(f"<style>{LOGIN_CSS}</style>", unsafe_allow_html=True)
    with st.container(key="login_shell"):
        art, panel = st.columns([1.15, 1], gap="small")
        with art:
            st.markdown(f'<div class="lg-art" style="background-image:url(data:image/jpeg;base64,{HERO})"></div>', unsafe_allow_html=True)
        with panel:
            with st.container(key="login_panel"):
                header()
                st.markdown('<div class="lg-title">Login</div>', unsafe_allow_html=True)
                if st.session_state.pop("just_registered", False):
                    st.success("Registration submitted. You can sign in once the Hospital Administrator approves your account.")
                if st.session_state.pop("password_done", None):
                    st.success(st.session_state.pop("password_done_msg", "Password updated. Please sign in."))
                if st.session_state.pop("timed_out", False):
                    st.warning(f"You were signed out after {config.SESSION_TIMEOUT_MIN} minutes of inactivity.")

                with st.form("login_form", border=False):
                    username = st.text_input("Username", autocomplete="username")
                    password = st.text_input("Password", type="password", autocomplete="current-password")
                    submitted = st.form_submit_button("Login", type="primary", width="stretch")

                if submitted:
                    user, msg = auth.authenticate(username, password)
                    store.init_db()
                    if user is None:
                        store.audit(username.strip().lower() or "unknown", "login_failed", None, msg)
                        st.error(msg)
                    else:
                        store.audit(user["name"], "login", None, f"role={user['role']}")
                        st.session_state["user_obj"] = user
                        st.session_state["last_active"] = datetime.now()
                        st.rerun()

                a, b = st.columns(2)
                a.button("New user?", type="tertiary", key="new_user_link", on_click=go, args=("register",))
                b.button("Forgot password?", type="tertiary", key="forgot_link", on_click=go, args=("password",))

                if config.SHOW_DEMO_CREDENTIALS:
                    with st.expander("Demo accounts (hackathon build only)"):
                        st.markdown("| Role | Username | Password |\n|---|---|---|\n"
                                    + "\n".join(f"| {u['role']} | `{u['username']}` | `{u['password']}` |" for u in auth.DEMO_USERS))

# ------------------------------------------------------------------------------------------------ password help
elif mode == "password":
    _, mid, _ = st.columns([1, 1.4, 1])
    with mid:
        header()
        st.markdown("##### Forgot your password?")
        tab_forgot = st.container()

        with tab_forgot:
            st.caption("Confirm your identity with your staff ID and the work email you registered with.")
            with st.form("forgot_form"):
                fu = st.text_input("Username", key="fp_user")
                fs = st.text_input("Staff / employee ID", placeholder="EMP-1234", key="fp_staff")
                fe = st.text_input("Registered work email", key="fp_email")
                n1 = st.text_input("New password", type="password", key="fp_new",
                                   help="Minimum 8 characters with at least one letter and one digit")
                n2 = st.text_input("Confirm new password", type="password", key="fp_new2")
                go_forgot = st.form_submit_button("Reset password", type="primary", width="stretch")
            if go_forgot:
                ok, msg = auth.forgot_password(fu, fs, fe, n1, n2)
                store.init_db()
                store.audit(fu.strip().lower() or "unknown", "password_reset_" + ("ok" if ok else "failed"))
                if ok:
                    st.session_state.update(password_done=True, password_done_msg=msg, auth_mode="signin")
                    st.rerun()
                else:
                    st.error(msg)

        st.button("← Back to sign in", type="tertiary", on_click=go, args=("signin",))

# ------------------------------------------------------------------------------------------------ register
else:
    _, mid, _ = st.columns([0.6, 2, 0.6])
    with mid:
        header()
        st.markdown("##### New staff registration")
        st.caption("Registration needs the hospital staff access code. Your account becomes active after the "
                   "Hospital Administrator verifies your details.")

        role = st.selectbox("Role *", auth.SELF_REGISTER_ROLES)
        st.info(auth.ROLES[role], icon="ℹ️")

        with st.form("register_form"):
            a, b = st.columns(2)
            full_name = a.text_input("Full name *")
            staff_id = b.text_input("Staff / employee ID *", placeholder="EMP-1234")
            a, b = st.columns(2)
            department = a.selectbox("Department *", auth.STAFF_DEPARTMENTS)
            specialty = b.selectbox("Specialty (specialists only)", auth.SPECIALTIES, index=None, placeholder="Select",
                                    disabled=role != "Care Team Specialist")
            license_no = st.text_input("Medical registration / licence number" + (" *" if role == "Clinician" else " (optional)"),
                                       placeholder="e.g. MCI-45821")
            a, b = st.columns(2)
            email = a.text_input("Work email *")
            phone = b.text_input("Mobile number *", placeholder="Enter mobile number", autocomplete="off")
            a, b = st.columns(2)
            username = a.text_input("Choose a username *", help="4-20 characters: letters, digits, '.' or '_'")
            access = b.text_input("Hospital staff access code *", type="password")
            a, b = st.columns(2)
            password = a.text_input("Password *", type="password", help="Minimum 8 characters with at least one letter and one digit")
            confirm = b.text_input("Confirm password *", type="password")
            agree = st.checkbox("I will use patient data only for treatment and care coordination, and understand my actions are audit-logged.")
            submitted = st.form_submit_button("Submit registration", type="primary")

        if submitted:
            if not agree:
                st.error("Please accept the data-use statement.")
            else:
                ok, errs = auth.register({
                    "full_name": full_name, "staff_id": staff_id, "role": role, "department": department,
                    "specialty": specialty if role == "Care Team Specialist" else None, "license_no": license_no,
                    "email": email, "phone": phone, "username": username, "password": password, "confirm": confirm,
                    "access_code": access})
                if not ok:
                    for e in errs:
                        st.error(e)
                else:
                    store.init_db()
                    store.audit(username.strip().lower(), "registration_submitted", None,
                                f"role={role} staff_id={staff_id.strip().upper()}")
                    st.session_state["just_registered"] = True
                    st.session_state["auth_mode"] = "signin"
                    st.rerun()

        st.button("← Already registered? Back to sign in", type="tertiary", on_click=go, args=("signin",))
