"""User management (Hospital Administrator): approve registrations, enable / disable accounts, reset passwords."""
from __future__ import annotations

import streamlit as st

import ui
from readmit import auth, store

ui.setup_page("User Management", "🛡️", permission="manage_users")
admin = ui.current_user()
if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))

users = auth.users_df()
pending = users[users["status"] == "Pending approval"]

c = st.columns(4)
with c[0]:
    ui.kpi("Pending approval", len(pending), color="#ff9f1c" if len(pending) else None)
with c[1]:
    ui.kpi("Active users", int((users["status"] == "Active").sum()))
with c[2]:
    ui.kpi("Disabled / rejected", int(users["status"].isin(["Disabled", "Rejected"]).sum()))
with c[3]:
    ui.kpi("Clinicians", int((users["role"] == "Clinician").sum()))
st.write("")

tab_p, tab_a, tab_log = st.tabs([f"Pending registrations ({len(pending)})", "All users", "Audit trail"])

with tab_p:
    if pending.empty:
        st.info("No registrations are waiting for approval.")
    for r in pending.itertuples():
        with st.container(border=True):
            l, m, rt = st.columns([3, 2, 1.4])
            l.markdown(f"**{r.full_name}** - {r.role}" + (f" ({r.specialty})" if r.specialty else ""))
            l.caption(f"Staff ID **{r.staff_id}** · {r.department} · username `{r.username}`")
            m.caption(f"Licence: {r.license_no or '-'}  \n{r.email} · {r.phone}")
            if rt.button("✅ Approve", key=f"ap_{r.user_id}", type="primary"):
                auth.set_status(r.user_id, "Active", admin["name"])
                store.init_db()
                store.audit(admin["name"], "user_approved", None, f"{r.username} ({r.role})")
                st.session_state["flash"] = f"{r.full_name} approved."
                st.rerun()
            if rt.button("🚫 Reject", key=f"rj_{r.user_id}"):
                auth.set_status(r.user_id, "Rejected", admin["name"])
                store.init_db()
                store.audit(admin["name"], "user_rejected", None, r.username)
                st.session_state["flash"] = f"{r.full_name} rejected."
                st.rerun()

with tab_a:
    st.dataframe(users.drop(columns=["user_id"]), hide_index=True, width="stretch")
    st.markdown("**Manage an account**")
    others = users[users["user_id"] != admin["user_id"]]
    if others.empty:
        st.caption("No other accounts.")
    else:
        uid = st.selectbox("User", others["user_id"].tolist(),
                           format_func=lambda i: f"{others.set_index('user_id').loc[i, 'full_name']} ({others.set_index('user_id').loc[i, 'username']}) - "
                                                 f"{others.set_index('user_id').loc[i, 'status']}")
        row = others.set_index("user_id").loc[uid]
        b1, b2, b3 = st.columns(3)
        if row["status"] == "Active":
            if b1.button("⏸️ Disable account"):
                auth.set_status(uid, "Disabled", admin["name"])
                store.init_db()
                store.audit(admin["name"], "user_disabled", None, row["username"])
                st.session_state["flash"] = "Account disabled."
                st.rerun()
        elif b1.button("▶️ Enable account"):
            auth.set_status(uid, "Active", admin["name"])
            store.init_db()
            store.audit(admin["name"], "user_enabled", None, row["username"])
            st.session_state["flash"] = "Account enabled."
            st.rerun()
        if b2.button("🔑 Reset password"):
            temp = auth.reset_password(uid)
            store.init_db()
            store.audit(admin["name"], "password_reset", None, row["username"])
            st.session_state["flash"] = f"Temporary password for {row['username']}: {temp}  (share securely; the user can change it from the sign-in page via 'Forgot password?')."
            st.rerun()

with tab_log:
    st.caption("Every sign-in, review, task update, patient edit and administrative action is recorded here (most recent 300).")
    log = store.audit_df(limit=300)
    who = st.multiselect("Filter by action", sorted(log["action"].unique())) if not log.empty else []
    if who:
        log = log[log["action"].isin(who)]
    st.dataframe(log[["ts", "actor", "action", "patient_id", "detail"]] if not log.empty else log, hide_index=True,
                 width="stretch", height=480)
