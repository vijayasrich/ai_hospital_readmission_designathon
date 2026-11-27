"""Plain-language discharge instructions and follow-up reminder messages (template-driven)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from . import config
from .i18n import CATEGORY_KEY, T, tr


def _fmt_date(iso: str, lang: str = "en") -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d %b %Y")
    except (TypeError, ValueError):
        return str(iso)


def _shift(iso: str | None, days: int) -> str | None:
    if not iso:
        return None
    return (date.fromisoformat(iso) + timedelta(days=days)).isoformat()


def build_discharge_instructions(patient: dict, interventions: list[dict], lang: str = "en") -> dict:
    """Build a structured, patient-friendly discharge summary.

    ``interventions`` are the *approved* plan items (dicts with category + due_date).
    Returns {"title", "sections": [{"heading", "items", "bullets"}], "text"}.
    """
    feats = patient.get("features", {})
    dx_group = feats.get("primary_dx_group", "Other")
    dx_key = f"dx_{dx_group}" if f"dx_{dx_group}" in T else "dx_Other"

    sections: list[dict] = []
    sections.append({"heading": None, "items": [
        tr("greeting", lang, name=patient.get("name", "Patient")),
        tr("stay", lang, n=patient.get("los", "-"), dx=tr(dx_key, lang)),
    ]})

    med_items = [tr("meds", lang)]
    insulin = feats.get("insulin")
    if insulin in ("Up", "Down") or (insulin == "Steady" and feats.get("change") == "Ch"):
        med_items.append(tr("insulin", lang))
    sections.append({"heading": tr("meds_h", lang), "items": med_items})

    follow, seen = [], set()
    for it in sorted(interventions, key=lambda x: (x.get("category") == "Reminder", x.get("due_date", ""))):
        key = CATEGORY_KEY.get(it["category"])
        if not key:
            continue
        line = tr(f"line_{key}", lang, date=_fmt_date(it.get("due_date"), lang))
        if line not in seen:
            seen.add(line)
            follow.append(line)
    if follow:
        sections.append({"heading": tr("followup_h", lang), "items": follow})

    warn = tr("warn_general", lang).split("|")
    if f"warn_{dx_group}" in T:
        warn = tr(f"warn_{dx_group}", lang).split("|") + warn
    elif feats.get("diabetesMed") == "Yes":
        warn = tr("warn_Diabetes", lang).split("|") + warn
    sections.append({"heading": tr("warn_h", lang), "items": warn, "bullets": True})
    sections.append({"heading": None, "items": [tr("emergency", lang)]})
    sections.append({"heading": None, "items": [
        tr("contact", lang, hospital=config.HOSPITAL_NAME, phone=config.CARE_TEAM_PHONE),
        tr("footer", lang)]})

    title = tr("title", lang)
    return {"title": title, "sections": sections, "text": render_text(title, sections)}


def render_text(title: str, sections: list[dict]) -> str:
    lines = [title, "=" * len(title), ""]
    for s in sections:
        if s.get("heading"):
            lines.append(s["heading"])
        for it in s["items"]:
            lines.append(("  - " if s.get("bullets") else "") + it)
        lines.append("")
    return "\n".join(lines).strip()


def build_reminders(patient: dict, tasks: list[dict], lang: str = "en") -> list[dict]:
    """Generate (not send) the follow-up reminder messages for an approved patient plan."""
    name = (patient.get("name") or "").split(" ")[0] or "Patient"
    hello = tr("msg_hello", lang, name=name)
    help_txt = tr("msg_help", lang)
    dis = patient.get("discharge_date")

    msgs: list[dict] = [
        {"kind": "Day-1 medication reminder", "when": _shift(dis, 1),
         "text": hello + tr("msg_med", lang, hospital=config.HOSPITAL_NAME) + help_txt},
        {"kind": "Day-3 symptom check-in", "when": _shift(dis, 3),
         "text": hello + tr("msg_checkin", lang) + help_txt},
    ]
    for t in tasks:
        key = CATEGORY_KEY.get(t["category"])
        if key in ("call", "home", "clinic", "med"):
            msgs.append({"kind": f"Upcoming: {t['name']}", "when": _shift(t["due_date"], -1),
                         "text": hello + tr(f"line_{key}", lang, date=_fmt_date(t["due_date"])) + help_txt})
    return sorted(msgs, key=lambda m: m["when"] or "")
