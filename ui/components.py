"""Small, reusable HTML building blocks for the concierge. Pure functions: data in, escaped HTML out.

Every dynamic value passes through ``esc`` before it reaches HTML. Message bodies are NEVER rendered through these helpers;
they are rendered with plain ``st.markdown`` (no unsafe HTML) because they contain patient-typed text.
HTML is emitted without blank lines or indentation so Streamlit's markdown parser keeps it as one HTML block.
"""
import html
from datetime import datetime
from typing import Iterable, Optional

from .i18n import t


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def parse_ts(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def hhmm(value: Optional[str]) -> str:
    d = parse_ts(value)
    return d.strftime("%H:%M") if d else ""


def day_label(value: Optional[str]) -> str:
    d = parse_ts(value)
    return d.strftime("%a, %d %b %Y").replace(" 0", " ") if d else ""


def short_dt(value: Optional[str]) -> str:
    d = parse_ts(value)
    return d.strftime("%d %b, %H:%M").lstrip("0") if d else ""


# ---------------------------------------------------------------- header
def brand_bar(notice: str) -> str:
    head, _, rest = notice.partition("—")
    note = f"<b>{esc(head.strip())}</b> · {esc(rest.strip())}" if rest else esc(notice)
    return ("<div class='an-brandbar'><div class='an-brand'><div class='an-mark'>A</div>"
            "<div class='an-wordmark'>AskNone<span>Hospital Concierge</span></div></div>"
            f"<div class='an-demo'>{note}</div></div>")


def identity_strip(items: Iterable[tuple]) -> str:
    cells = "".join(f"<div><div class='k'>{esc(k)}</div><div class='v'>{v}</div></div>" for k, v in items)
    return f"<div class='an-ident'>{cells}</div>"


def status_line(kind: str, text: str, right: str = "") -> str:
    cls = {"ai": "", "pending": " pending", "human": " human"}.get(kind, "")
    return (f"<div class='an-status-row'><span class='an-status{cls}'><span class='dot'></span>{esc(text)}</span>"
            f"<span class='an-meta'>{esc(right)}</span></div>")


# ---------------------------------------------------------------- handoff
def handoff_card(h: dict, lang: str, awaiting: bool = False) -> str:
    """Status card for one request in this conversation. Every step shown is backed by a stored timestamp."""
    status = h["status"]
    staff = h.get("accepted_by") or ""
    if status == "PENDING":
        kind, title, body = "", t("h_pending_t", lang), t("h_pending_b", lang)
    elif status == "HUMAN_ACTIVE":
        kind, title, body = " human", t("h_human_t", lang, who=staff or t("staff", lang)), t("h_human_b", lang)
    elif status == "RETURNED_TO_AI":
        kind, title, body = "", t("h_returned_t", lang), t("h_returned_b", lang, who=staff or t("staff", lang))
    else:  # RESOLVED, awaiting patient confirmation
        kind, title, body = "", t("h_resolved_t", lang), t("h_resolved_b", lang, who=h.get("resolved_by") or t("staff", lang), ref=h["id"])
    urgent = h.get("priority") == "URGENT"
    tag = f" <span class='an-tag urgent'>{esc(t('urgent', lang))}</span>" if urgent else ""
    who = [f"<span>{esc(t('h_team', lang))}: <b>{esc(h.get('assigned_to'))}</b></span>"]
    if status == "HUMAN_ACTIVE" and staff:
        who.append(f"<span>{esc(t('h_with', lang))}: <b>{esc(staff)}</b></span>")
    elif h.get("assigned_person"):
        who.append(f"<span>{esc(t('h_person', lang))}: <b>{esc(h.get('assigned_person'))}</b></span>")
    if h.get("due_at") and status in ("PENDING", "RETURNED_TO_AI", "HUMAN_ACTIVE"):
        who.append(f"<span>{esc(t('h_due', lang))}: <b>{esc(short_dt(h['due_at']))} UTC</b></span>")

    last = t("step_resolved", lang) if status == "RESOLVED" else (t("step_back", lang) if status == "RETURNED_TO_AI" else t("step_resolved", lang))
    last_ts = h.get("resolved_at") if status == "RESOLVED" else None
    steps = [
        (t("step_sent", lang), h.get("created_at"), True),
        (t("step_accepted", lang), h.get("accepted_at") if h.get("accepted_by") else None, bool(h.get("accepted_by"))),
        (t("step_replied", lang), h.get("first_response_at"), bool(h.get("first_response_at"))),
        (last, last_ts, status in ("RESOLVED", "RETURNED_TO_AI")),
    ]
    step_html = ""
    for i, (label, ts, done) in enumerate(steps):
        now = status == "HUMAN_ACTIVE" and i == 2 and not done
        cls = "done" if done else ("now" if now else "")
        step_html += f"<div class='an-step {cls}'>{esc(label)}<span class='t'>{esc(short_dt(ts)) if ts else '&nbsp;'}</span></div>"
    return (f"<div class='an-handoff{kind}{' urgent' if urgent else ''}'><div class='top'><div class='title'>{esc(title)}{tag}</div>"
            f"<div class='ref'>{esc(h['id'])} · {esc(h.get('handoff_type', '').replace('_', ' '))}</div></div>"
            f"<div class='body'>{esc(body)}</div><div class='who'>{''.join(who)}</div><div class='an-steps'>{step_html}</div></div>")


# ---------------------------------------------------------------- conversation
def msg_meta(kind: str, label: str, ts: Optional[str], extra: str = "") -> str:
    extra_html = f" · {esc(extra)}" if extra else ""
    time_html = f" · {esc(hhmm(ts))}" if ts else ""
    return f"<div class='an-meta an-m-{kind}'><b>{esc(label)}</b>{extra_html}{time_html}</div>"


def day_separator(ts: str, lang: str) -> str:
    return f"<div class='an-day'>{esc(day_label(ts))} · {esc(t('times_utc', lang))}</div>"


def typing_indicator(lang: str) -> str:
    return f"<div class='an-typing' role='status' aria-live='polite'><i></i><i></i><i></i><span class='an-typing-label'>{esc(t('typing', lang))}</span></div>"


def empty_state(lang: str) -> str:
    items = "".join(f"<li>{esc(i)}</li>" for i in t("empty_items", lang))
    return (f"<div class='an-empty'><div class='h'>{esc(t('empty_h', lang))}</div><div class='p'>{esc(t('empty_p', lang))}</div>"
            f"<ul>{items}</ul></div>")


# ---------------------------------------------------------------- rail
SRC_CLASS = {"hospital_record": "verified", "staff_entered": "staff", "patient_reported": "reported", "patient_reported_llm": "reported"}
SRC_KEY = {"hospital_record": "src_verified", "staff_entered": "src_staff", "patient_reported": "src_reported", "patient_reported_llm": "src_unconfirmed"}


def source_badge(source: str, lang: str) -> str:
    return f"<span class='an-src {SRC_CLASS.get(source, '')}'>{esc(t(SRC_KEY.get(source, 'src_reported'), lang))}</span>"


def row(label: str, value: str, source: Optional[str] = None, detail: str = "", lang: str = "en") -> str:
    """One fact: label on the left; value, optional detail and its provenance badge on the right."""
    badge = source_badge(source, lang) if source else ""
    det = f"<span class='d'>{esc(detail)}</span>" if detail else ""
    return (f"<div class='an-row'><div class='l'>{esc(label)}</div>"
            f"<div class='r'><span class='v'>{esc(value)}</span>{badge}{det}</div></div>")


def section(title: str, rows_html: Iterable[str]) -> str:
    body = "".join(rows_html)
    return f"<div class='an-sec'><div class='an-sec-h'>{esc(title)}</div>{body}</div>" if body else ""


def journey(stages: list, current: int, lang: str) -> str:
    items = ""
    for i, name in enumerate(stages, start=1):
        state = "current" if i == current else ("earlier" if i < current else "ahead")
        k = t("j_now", lang) if state == "current" else (t("j_earlier", lang) if state == "earlier" else t("j_ahead", lang))
        aria = " aria-current='step'" if state == "current" else ""
        items += f"<li class='{state}'{aria}><span class='n'></span><div class='k'>{i} · {esc(k)}</div><div class='s'>{esc(name)}</div></li>"
    return f"<ol class='an-journey'>{items}</ol>"


def definition_list(pairs: Iterable[tuple]) -> str:
    body = "".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in pairs if v)
    return f"<dl class='an-now'>{body}</dl>" if body else ""


def bullet_list(items: Iterable[str]) -> str:
    return "<ul class='an-helps'>" + "".join(f"<li>{esc(i)}</li>" for i in items) + "</ul>"
