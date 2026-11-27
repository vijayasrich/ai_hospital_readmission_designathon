"""Patient communication: plain-language discharge instructions (multi-language) + follow-up reminders."""
from __future__ import annotations

import html
from datetime import date

import pandas as pd
import streamlit as st

import ui
from readmit import store
from readmit.discharge import build_discharge_instructions, build_reminders
from readmit.i18n import LANGUAGES

ui.setup_page("Patient Discharge Summary", "💬", permission="view_patients")
user = ui.current_user()
if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))

st.caption("Instructions are assembled from pre-written, clinician-reviewable phrases (no free-text AI generation), in plain language "
           "at roughly a 6th-grade reading level. Translations must be verified by a qualified medical translator before production use.")

df = store.worklist_df()
ok_status = ["Approved", "Approved with changes", "Not required"]
show_pending = st.checkbox("Also list patients whose plan is still awaiting clinician review (preview only)", value=False)
elig = df[df["review_status"].isin(ok_status + (["Pending review", "More information requested"] if show_pending else []))]
elig = elig.sort_values(["discharge_status", "priority_score"], ascending=[False, False])
elig = elig[elig["risk_tier"].isin(["High", "Medium"])] if st.checkbox("High / Medium risk only", value=True) else elig
sel_pid = st.session_state.get("selected_patient")
if sel_pid in set(df["patient_id"]) and sel_pid not in set(elig["patient_id"]):  # opened from a patient profile
    elig = pd.concat([df[df["patient_id"] == sel_pid], elig])
if elig.empty:
    st.info("No patients available.")
    st.stop()

ids = elig["patient_id"].tolist()
lab = {r.patient_id: f"{ui.TIER_EMOJI[r.risk_tier]} {r.name} · {r.department} · {r.discharge_date} · {r.review_status}" for r in elig.itertuples()}
default = ids.index(st.session_state["selected_patient"]) if st.session_state.get("selected_patient") in ids else 0
pid = st.selectbox("Patient", ids, index=default, format_func=lambda i: lab[i])
p = store.get_patient(pid)
recs = store.recommendations_df(pid)
plan_ok = p["review_status"] in ok_status
plan = recs[recs["decision"] == "Approved"] if plan_ok else recs[recs["decision"] != "Rejected"]
plan_items = plan.to_dict("records")

c1, c2 = st.columns([1, 2])
lang = c1.selectbox("Patient's language", list(LANGUAGES.keys()), index=list(LANGUAGES.keys()).index(p["language"]),
                    format_func=lambda k: LANGUAGES[k])
c2.markdown(f"<br>{ui.badge(p['risk_tier'])} &nbsp; Plan status: **{p['review_status']}**", unsafe_allow_html=True)
if not plan_ok:
    st.warning("The intervention plan has **not been approved by a clinician** - this is a draft preview and cannot be released.")

tab_doc, tab_msg = st.tabs(["Discharge summary", "Follow-up reminders"])


def doc_html(doc: dict) -> str:
    out = [f'<div class="pt-doc"><h3>{html.escape(doc["title"])}</h3>']
    for s in doc["sections"]:
        if s.get("heading"):
            out.append(f"<h4>{html.escape(s['heading'])}</h4>")
        if s.get("bullets"):
            out.append("<ul>" + "".join(f"<li>{html.escape(i)}</li>" for i in s["items"]) + "</ul>")
        else:
            out.extend(f"<p>{html.escape(i)}</p>" for i in s["items"])
    out.append("</div>")
    return "".join(out)


with tab_doc:
    en = build_discharge_instructions(p, plan_items, "en")
    loc = build_discharge_instructions(p, plan_items, lang) if lang != "en" else None
    cols = st.columns(2) if loc else st.columns(1)
    with cols[0]:
        st.markdown("**English**")
        st.markdown(doc_html(en), unsafe_allow_html=True)
    if loc:
        with cols[1]:
            st.markdown(f"**{LANGUAGES[lang]}**")
            st.markdown(doc_html(loc), unsafe_allow_html=True)

    status = store.discharge_doc_status(pid, lang)
    st.write("")
    if status:
        st.success(f"✅ Approved for release by {status['approved_by']} on {status['approved_at'][:16].replace('T', ' ')}")
    b1, b2, b3 = st.columns([1.3, 1.3, 1.5])
    if b1.button("✅ Approve instructions for release", disabled=not (ui.can("approve_docs") and plan_ok), type="primary",
                 help="Clinician only; requires an approved intervention plan."):
        store.approve_discharge_doc(pid, lang, user["name"])
        st.session_state["flash"] = "Discharge instructions approved."
        st.rerun()
    if b2.button("📨 Release to patient (simulated)", disabled=not (status and ui.can("queue_messages"))):
        store.queue_messages(pid, lang, [{"kind": "Discharge instructions", "when": date.today().isoformat(),
                                          "text": (loc or en)["text"]}], "Print / patient portal", user["name"])
        st.session_state["flash"] = "Discharge instructions released to the patient (simulated)."
        st.rerun()
    b3.download_button("⬇️ Download as text", (loc or en)["text"], f"discharge_{pid}_{lang}.txt", "text/plain")
    if not ui.can("approve_docs"):
        st.caption("Only a clinician can approve discharge instructions.")

with tab_msg:
    tasks = store.tasks_df(pid)
    task_items = tasks[tasks["status"] != "Cancelled"].to_dict("records") if not tasks.empty else []
    msgs = build_reminders(p, task_items, lang)
    st.markdown(f"**Reminder schedule** ({LANGUAGES[lang]})")
    for m in msgs:
        with st.container(border=True):
            st.caption(f"{m['when']} · {m['kind']}")
            st.write(m["text"])
    channel = st.radio("Channel", ["WhatsApp", "SMS"], horizontal=True)
    if st.button("🔔 Queue all reminders (simulated)", disabled=not (plan_ok and ui.can("queue_messages"))):
        n = store.queue_messages(pid, lang, msgs, channel, user["name"])
        st.session_state["flash"] = f"{n} reminders queued via {channel} to {p['phone']} (simulated - nothing is actually sent)."
        st.rerun()
    if not plan_ok:
        st.caption("Reminders can be queued once a clinician has approved the plan.")
    log = store.messages_df(pid)
    if not log.empty:
        st.markdown("**Message log**")
        st.dataframe(log[["ts", "channel", "language", "kind", "scheduled_for", "status"]], hide_index=True, width="stretch")
