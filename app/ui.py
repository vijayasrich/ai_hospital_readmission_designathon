"""Shared Streamlit UI helpers."""
from __future__ import annotations

import base64
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
import streamlit as st  # noqa: E402

from readmit import auth, store  # noqa: E402
from readmit.model import RiskModel  # noqa: E402

TIER_COLOR = {"High": "#d62728", "Medium": "#ff9f1c", "Low": "#2ca02c"}
TIER_EMOJI = {"High": "🔴", "Medium": "🟠", "Low": "🟢"}
CATEGORY_ICON = {
    "Follow-up call": "📞", "Medication review": "💊", "Home visit": "🏠", "Clinic appointment": "📅",
    "Patient education": "🎓", "Care handoff": "🤝", "Care planning": "🗂️", "Social support": "🧑‍🤝‍🧑", "Reminder": "🔔",
}
CSS = """
<style>
.block-container {padding-top: 2.6rem; padding-bottom: 2rem;}
.badge {display:inline-block; padding:2px 12px; border-radius:12px; color:white; font-weight:600; font-size:0.85rem;}
.chip {display:inline-block; padding:2px 10px; border-radius:12px; background:#eef2f7; color:#344054; font-size:0.8rem; margin-right:6px;}
.kpi, .dcard {box-sizing:border-box; height:156px; display:flex; flex-direction:column; justify-content:center;
        border:1px solid #e3eee8; border-top:4px solid #2fb98a; border-radius:16px; padding:16px 18px;
        background:#fff; box-shadow:0 6px 16px rgba(16,40,32,.06);}
.kpi .v, .dcard .v {font-size:1.85rem; font-weight:700; line-height:1.1; color:#101828; margin:0;}
.kpi .l {color:#5b6577; font-size:0.82rem; font-weight:500; line-height:1.35; margin-top:8px;}
.dcard {margin-bottom:12px;}
.dcard .t {color:#344054; font-size:0.9rem; font-weight:600; line-height:1.3;}
.dcard .s {color:#5b6577; font-size:0.78rem; line-height:1.4; margin-top:6px;}
.plaincard {box-sizing:border-box; min-height:0; height:auto; padding:10px 12px; margin:0 0 10px 0;
        border:1px solid #b7e6d4; border-top:4px solid #2fb98a; border-radius:12px;
        background:#f4fbf8; box-shadow:none;}
.plaincard, .plaincard div {font-weight:400 !important; font-style:normal !important;}
.plaincard .pc-title {font-size:13px !important; line-height:1.35; color:#101828 !important;
        font-weight:700 !important; margin:0;}
.plaincard .pc-line {font-size:13px !important; line-height:1.35; color:#475467 !important;
        font-weight:400 !important; margin:3px 0 0 0;}
.plaincard .pc-note {font-size:12px !important; line-height:1.35; color:#667085 !important;
        font-weight:400 !important; margin:3px 0 0 0;}
.rec {border-left:4px solid #2fb98a; background:#f3fbf8; padding:8px 12px; margin-bottom:8px; border-radius:4px;}
.rec .r {color:#5b6577; font-size:0.82rem;}
.pt-doc {border:1px solid #d9dee7; border-radius:10px; padding:16px 20px; background:white;}
.pt-doc h4 {margin-top:0.6rem;}
.disclaimer {font-size:0.78rem; color:#7a8497;}
/* hide the 'Press Enter to apply / submit form' hints under inputs */
[data-testid="InputInstructions"] {display:none !important;}
/* patient profile header */
.phdr {display:flex; gap:18px; align-items:center; border:1px solid #e6e9ef; border-radius:14px; padding:16px 20px;
       background:linear-gradient(135deg,#effcf8 0%,#ffffff 70%); box-shadow:0 1px 3px rgba(16,24,40,.05); margin-bottom:12px;}
.avatar {width:64px; height:64px; min-width:64px; border-radius:50%; background:#2fb98a; color:#ffffff;
         display:flex; align-items:center; justify-content:center; font-size:1.7rem; font-weight:700; line-height:1; flex:none;}
.phdr .nm {font-size:1.45rem; font-weight:700; line-height:1.2;}
.phdr .meta {color:#5b6577; font-size:0.88rem; margin-top:4px;}
/* clickable dashboard cards (st.button with key card_*) */
[class*="st-key-card_"] button {height:156px; width:100%; border-radius:16px; border:1px solid #e3eee8; background:#fff;
    box-shadow:0 6px 16px rgba(16,40,32,.06); flex-direction:column; justify-content:center; align-items:flex-start;
    text-align:left; padding:16px 18px; transition:all .15s ease;}
[class*="st-key-card_"] button > div, [class*="st-key-card_"] button [data-testid="stMarkdownContainer"] {
    width:100%; display:flex; flex-direction:column; align-items:flex-start; text-align:left; gap:8px;}
[class*="st-key-card_"] button:hover {box-shadow:0 10px 22px rgba(16,40,32,.12); border-color:#2fb98a; transform:translateY(-2px);}
[class*="st-key-card_"] button p {margin:0 !important; text-align:left; white-space:normal; line-height:1.3;}
[class*="st-key-card_"] button p:first-child {font-size:1.85rem !important; font-weight:700; color:#101828; line-height:1.1;}
[class*="st-key-card_"] button p:last-child {font-size:.82rem !important; color:#5b6577; font-weight:500; line-height:1.35;}
.st-key-card_total button {border-top:5px solid #2fb98a;}
.st-key-card_high button {border-top:5px solid #d62728;}
.st-key-card_medium button {border-top:5px solid #ff9f1c;}
.st-key-card_low button {border-top:5px solid #2ca02c;}
.st-key-card_follow button {border-top:5px solid #17a2b8;}
/* top-right profile + sign-out, vertically centered in the header bar */
.st-key-topbar {position:fixed; top:0; right:3rem; z-index:1000002; width:108px; height:3.75rem;
    display:flex; align-items:center; background:transparent;}
.st-key-topbar [data-testid="stHorizontalBlock"] {gap:0.45rem; flex-wrap:nowrap; align-items:center !important; width:100%;}
.st-key-topbar [data-testid="stColumn"] {display:flex !important; align-items:center !important; justify-content:center !important;}
.st-key-topbar button {border-radius:50% !important; width:40px !important; height:40px !important; min-height:40px !important;
    max-height:40px !important; padding:0 !important; margin:0 !important; display:flex !important;
    align-items:center !important; justify-content:center !important;}
.st-key-topbar, .st-key-topbar [data-testid="stVerticalBlock"], .st-key-topbar [data-testid="stElementContainer"] {overflow:visible !important;}
.st-key-topbar [data-testid="stPopover"] button {background:#2fb98a; color:#fff; border:2px solid #c9efe1; font-weight:700;}
.st-key-topbar [data-testid="stPopover"] button [data-testid="stIconMaterial"],
.st-key-topbar [data-testid="stPopover"] button [data-testid="stIcon"] {display:none !important;}
.st-key-topbar [data-testid="stPopover"] button [data-testid="stMarkdownContainer"] {display:flex !important; align-items:center;
    justify-content:center; width:100%; height:100%; margin:0; padding:0;}
.st-key-topbar [data-testid="stPopover"] button p {color:#fff !important; font-weight:700; font-size:0.95rem !important;
    margin:0 !important; padding:0 !important; line-height:1 !important; text-align:center; width:auto;}
/* the edit dialog stays white, not the mint page colour */
[data-testid="stDialog"], [data-testid="stDialog"] > div, [data-testid="stModal"] > div {background:#ffffff !important;}
/* Edge/IE draw their own "reveal password" eye on top of Streamlit's -> hide the browser one so only one eye shows */
input[type="password"]::-ms-reveal, input[type="password"]::-ms-clear {display:none !important;}
input[type="password"]::-webkit-credentials-auto-fill-button, input[type="password"]::-webkit-contacts-auto-fill-button {display:none !important;}
</style>
"""

# Photo behind signed-in pages only. The login page keeps its own artwork.
_HERO = base64.b64encode((Path(__file__).resolve().parent / "assets" / "login_hero.jpg").read_bytes()).decode()
APP_BG = f"""
<style>
[data-testid="stAppViewContainer"] {{
    background-image: linear-gradient(rgba(255,255,255,.84), rgba(239,252,248,.88)), url("data:image/jpeg;base64,{_HERO}");
    background-size: cover; background-attachment: fixed; background-position: center top;}}
[data-testid="stHeader"] {{background: rgba(255,255,255,.72);}}
[data-testid="stSidebar"] {{background-color: rgba(239,252,248,.94);}}
</style>
"""


def setup_page(title: str, icon: str = "🏥", permission: str | None = None) -> None:
    """Common page header + defence-in-depth access check (navigation already hides unauthorised pages)."""
    st.markdown(CSS + APP_BG, unsafe_allow_html=True)
    if current_user() is None:
        st.error("Please sign in to continue.")
        st.stop()
    if permission and not can(permission):
        st.error(f"🔒 Your role ({current_user()['role']}) does not have access to this page.")
        st.stop()
    st.title(f"{icon} {title}")


def current_user() -> dict | None:
    return st.session_state.get("user_obj")


def can(permission: str) -> bool:
    u = current_user()
    return bool(u) and auth.can(u["role"], permission)


def is_clinician() -> bool:
    return can("review")


def badge(tier: str) -> str:
    return f'<span class="badge" style="background:{TIER_COLOR.get(tier, "#888")}">{tier} risk</span>'


def first_letter(name: str) -> str:
    """First letter of the person's name, skipping a title such as Dr."""
    parts = [p for p in name.replace(".", " ").split() if p.lower() not in ("dr", "mr", "mrs", "ms", "nurse", "pharm", "sw")]
    parts = parts or name.split() or ["?"]
    return parts[0][0].upper()


def kpi(label: str, value, help_text: str | None = None, color: str | None = None) -> None:
    accent = color or "#2fb98a"
    value_color = color or "#101828"
    st.markdown(f'<div class="kpi" style="border-top-color:{accent}"><div class="v" style="color:{value_color}">{value}</div>'
                f'<div class="l">{label}</div></div>', unsafe_allow_html=True)


def card(title: str, value, lines: list[str] | None = None, color: str = "#2fb98a", small: bool = False) -> None:
    sub = "<br>".join(lines or [])
    if small:
        note = " ".join(lines or [])
        st.markdown(
            f'<div class="plaincard"><div class="pc-title">{title}</div>'
            f'<div class="pc-line">{value}</div><div class="pc-note">{note}</div></div>',
            unsafe_allow_html=True)
        return
    st.markdown(f'<div class="dcard" style="border-top-color:{color}"><div class="t">{title}</div>'
                f'<div class="v">{value}</div><div class="s">{sub}</div></div>', unsafe_allow_html=True)


def card_button(key: str, value, label: str, enabled: bool = True) -> bool:
    """A big clickable KPI card (a styled button).  Falls back to a static card when not permitted."""
    if not enabled:
        kpi(label, value)
        return False
    return st.button(f"**{value}**\n\n{label}", key=f"card_{key}", width="stretch")


# ----------------------------------------------------------------------------------------
# Navigation helpers
# ----------------------------------------------------------------------------------------
def open_patient(patient_id: int | None, origin: str | None = None, view: str | None = None,
                 review: bool = False) -> None:
    """Go to the Patient Profile page (``patient_id=None`` -> patient list)."""
    st.session_state["selected_patient"] = patient_id
    st.session_state["profile_origin"] = origin
    st.session_state["profile_section"] = view or "Risk details"
    st.session_state["profile_review"] = review
    st.switch_page("views/patient.py")


def selected_row(event, df: pd.DataFrame, id_col: str = "patient_id") -> int | None:
    """Patient id of the row picked in a ``st.dataframe(on_select='rerun')`` event, if any."""
    rows = event.selection.rows if event is not None and hasattr(event, "selection") else []
    return int(df.iloc[rows[0]][id_col]) if rows else None


def render_topbar(user: dict, on_signout) -> None:
    """Circular profile avatar (top right) with profile details, and a sign-out icon beside it."""
    with st.container(key="topbar"):
        a, b = st.columns(2, vertical_alignment="center")
        with a:
            with st.popover(first_letter(user["name"]), help="My profile"):
                st.markdown(f"**{user['name']}**")
                st.caption(f"{user['role']}" + (f" · {user['specialty']}" if user.get("specialty") else ""))
                st.markdown(
                    f"🆔 **Staff ID:** {user['staff_id']}  \n"
                    f"🏥 **Department:** {user.get('department') or '-'}  \n"
                    f"✉️ {user.get('email') or '-'}  \n"
                    f"📱 {user.get('phone') or '-'}"
                    + (f"  \n🪪 **Licence:** {user['license_no']}" if user.get("license_no") else ""))
                st.caption("Forgot your password? Sign out and use *Forgot password?* on the sign-in page.")
        with b:
            if st.button(":material/logout:", key="signout_btn", help="Sign out"):
                on_signout()


@st.cache_resource(show_spinner=False)
def get_model() -> RiskModel:
    return RiskModel.load()


# ----------------------------------------------------------------------------------------
# Charts
# ----------------------------------------------------------------------------------------
def gauge(prob: float, tier: str) -> go.Figure:
    m = get_model()
    fig = go.Figure(go.Indicator(
        mode="gauge+number", value=prob * 100, number={"suffix": "%", "valueformat": ".1f"},
        title={"text": "30-day readmission risk"},
        gauge={"axis": {"range": [0, max(40, prob * 100 * 1.2)]}, "bar": {"color": TIER_COLOR.get(tier, "#888")},
               "steps": [{"range": [0, m.med_thr * 100], "color": "#e8f5e9"},
                         {"range": [m.med_thr * 100, m.high_thr * 100], "color": "#fff3e0"},
                         {"range": [m.high_thr * 100, 100], "color": "#fdecea"}]}))
    fig.update_layout(height=230, margin=dict(l=20, r=20, t=50, b=10))
    return fig


def driver_chart(drivers: list[dict]) -> go.Figure:
    d = pd.DataFrame(drivers)
    if d.empty:
        return go.Figure()
    d = d.sort_values("impact_pts")
    fig = go.Figure(go.Bar(
        x=d["impact_pts"], y=d["text"], orientation="h",
        marker_color=["#d62728" if v > 0 else "#2ca02c" for v in d["impact_pts"]],
        text=[f"{v:+.1f} pts" for v in d["impact_pts"]], textposition="outside",
        hovertemplate="%{y}<br>%{x:+.2f} percentage points<extra></extra>"))
    fig.update_layout(height=max(240, 38 * len(d) + 80), margin=dict(l=10, r=40, t=10, b=30),
                      xaxis_title="Approx. effect on risk (percentage points)", yaxis_title=None)
    return fig


def risk_col(df: pd.DataFrame, prob_col: str = "risk_prob") -> pd.Series:
    """Risk as a percentage number (0-100) for display, e.g. 0.123 -> 12.3."""
    return (df[prob_col].astype(float) * 100).round(1)


RISK_COLUMN = st.column_config.ProgressColumn("Risk %", format="%.1f%%", min_value=0, max_value=50,
                                              help="Model-estimated probability of readmission within 30 days (bar capped at 50%).")


def fmt_pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def today_iso() -> str:
    return date.today().isoformat()
