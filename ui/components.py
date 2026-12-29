"""Small, reusable HTML building blocks for the concierge. Pure functions: data in, escaped HTML out.

Every dynamic value passes through ``esc`` before it reaches HTML. Message bodies are NEVER rendered through these helpers;
they are rendered with plain ``st.markdown`` (no unsafe HTML) because they contain patient-typed text.
HTML is emitted without blank lines or indentation so Streamlit's markdown parser keeps it as one HTML block.
"""
import html
from datetime import date, datetime, time, timezone
from typing import Iterable, Optional

from asknone_hospital import public_demo
from asknone_hospital.scheduling import IST, to_local

from .i18n import t

# Times are STORED in UTC and SHOWN in hospital local time. AskNone has one local time zone today, the one its scheduling already
# uses (scheduling.IST, which the simulation banner also shows). Both demo hospitals are Indian. A per-hospital time-zone setting is
# not in the manifest yet: a hospital outside IST needs one before go-live (IMPLEMENTATION_STATUS.md, known gaps).
DISPLAY_TZ = IST.tzname(None)            # "IST": the label shown next to every displayed time


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def parse_ts(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def local(value: Optional[str]) -> Optional[datetime]:
    """A stored timestamp (UTC; a naive value counts as UTC, as everywhere in storage) in hospital local time."""
    d = parse_ts(value)
    return to_local(d) if d else None


def local_day(value: Optional[str]) -> str:
    """The hospital-local calendar day of a timestamp (a message at 19:00 UTC belongs to the NEXT day in IST)."""
    d = local(value)
    return d.date().isoformat() if d else ""


def fmt_local(value: Optional[str]) -> str:
    """'2026-12-15 10:00' in hospital local time: the staff console's format (pair it with DISPLAY_TZ)."""
    d = local(value)
    return d.strftime("%Y-%m-%d %H:%M") if d else ""


def local_to_utc(day: date, at: time) -> datetime:
    """A date and time typed in hospital local time (e.g. the scheduler tick fields) as a UTC instant."""
    return datetime.combine(day, at.replace(tzinfo=None), tzinfo=IST).astimezone(timezone.utc)


def hhmm(value: Optional[str]) -> str:
    d = local(value)
    return d.strftime("%H:%M") if d else ""


def day_label(value: Optional[str]) -> str:
    d = local(value)
    return d.strftime("%a, %d %b %Y").replace(" 0", " ") if d else ""


def short_dt(value: Optional[str]) -> str:
    d = local(value)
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
    who = [f"<span>{esc(t('h_team', lang))}: <b>{esc(h.get('assigned_to'))}</b></span>"] if h.get("assigned_to") else []      # hidden until the identity check
    if status == "HUMAN_ACTIVE" and staff:
        who.append(f"<span>{esc(t('h_with', lang))}: <b>{esc(staff)}</b></span>")
    elif h.get("assigned_person"):
        who.append(f"<span>{esc(t('h_person', lang))}: <b>{esc(h.get('assigned_person'))}</b></span>")
    if h.get("due_at") and status in ("PENDING", "RETURNED_TO_AI", "HUMAN_ACTIVE"):
        who.append(f"<span>{esc(t('h_due', lang))}: <b>{esc(short_dt(h['due_at']))} {DISPLAY_TZ}</b></span>")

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
    return f"<div class='an-day'>{esc(day_label(ts))} · {esc(t('times_local', lang, tz=DISPLAY_TZ))}</div>"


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


# ---------------------------------------------------------------- scheduler tick (staff console)
def describe_tick(res: dict, before: dict, after: dict, names: dict, ran_at: datetime) -> list:
    """The result of one scheduler tick in plain words, for a hospital administrator. Built ONLY from what the tick returned and the
    requests' state before and after it (`before`/`after`: handoff id -> handoff dict; `names`: patient id -> name). Every change is
    visible inside AskNone only: nothing here is sent by SMS, pager or phone, and the text never says it was."""
    def who(h):
        return f"{h['id']} ({names.get(h['patient_id'], h['patient_id'])}, {h['handoff_type'].replace('_', ' ')})"

    def person(h):
        return h.get("assigned_person") or "nobody named: waiting in the team queue"

    lines = [f"Scheduler tick run for {to_local(ran_at):%d %b %Y, %H:%M} {DISPLAY_TZ}."]
    for hid in res.get("escalated") or []:
        b, a = before.get(hid), after.get(hid)
        if not a:
            lines.append(f"Request {hid} was past its deadline and was escalated.")
            continue
        if b and (a.get("escalation_level") or 0) > (b.get("escalation_level") or 0):
            lines.append(f"Escalated up the chain: {who(a)} moved from {b['assigned_to']} to {a['assigned_to']}, now {person(a)}.")
        elif b and a.get("assigned_staff_id") != b.get("assigned_staff_id") and a["assigned_to"] == b["assigned_to"]:
            lines.append(f"Moved to a colleague in the same team: {who(a)} from {person(b)} to {person(a)} ({a['assigned_to']}).")
        else:
            lines.append(f"Deadline passed again: {who(a)} stays with {a['assigned_to']} ({person(a)}); marked as an SLA breach.")
    for pid, days in _group(res.get("prompted") or []).items():
        lines.append(f"Check-in message posted in {names.get(pid, pid)}'s AskNone chat (day {', '.join(map(str, days))}).")
    for pid, days in _group(res.get("missed") or []).items():
        lines.append(f"Check-in not answered for over a day: {names.get(pid, pid)} (day {', '.join(map(str, days))}). "
                     "A missed check-in request was opened for the care team.")
    for pid in res.get("bill_overruns") or []:
        lines.append(f"Running bill above the estimate: {names.get(pid, pid)}. A request was opened for the billing team.")
    if len(lines) == 1:
        lines.append("Nothing was due: no request was past its deadline, no check-in was due and no bill was over its estimate.")
    unnamed = [h for h in after.values() if not h.get("assigned_person") and not h.get("accepted_by")]
    if unnamed:
        lines.append(f"Open requests with no named person (waiting in a team queue): {len(unnamed)}.")
    lines.append("Every change above is shown in the AskNone staff console and, where stated, in the family's chat. "
                 "No SMS, pager or phone alert is sent.")
    return lines


def _group(pairs) -> dict:
    out = {}
    for pid, day in pairs:
        out.setdefault(pid, []).append(day)
    return out


# ---------------------------------------------------------------- AI state for the presenter (staff console)
def ai_status(llm: dict) -> tuple:
    """(level, text) describing whether Claude is really in use, from llm_client.status(). level: off | idle | ok | degraded.

    Each part says only what it knows:
    - red ("degraded") = the most recent CALL failed (network, timeout, HTTP error, malformed response). It names the call site and does
      not claim what the family received, because another site (e.g. the reply writer) may have succeeded in the same turn;
    - whether the latest reply was AI-worded comes from the reply writer's OWN last outcome;
    - an output that arrived but was not used (failed AskNone's checks; the rules decided) is a neutral note, never red."""
    if not llm.get("enabled"):
        return "off", ("Claude AI is off" if public_demo.requested() else "Claude AI is OFF (ASKNONE_USE_LLM is not 1)") + ": every reply is a fixed, rule-decided template."
    models = f"understanding: {llm.get('fast_model')} · wording: {llm.get('model')}"
    if not llm.get("ok") and not llm.get("failed") and not llm.get("rejected"):
        return "idle", f"Claude AI is ON ({models}). No call yet in this server process."
    writer = (llm.get("by_site") or {}).get("llm_writer.rewrite") or {}
    wording = {"ok": " Latest reply wording: written by Claude from AskNone's facts.",
               "rejected": " Latest reply wording: Claude's version failed AskNone's checks, so the rule template was sent.",
               "failed": " Latest reply wording: Claude did not answer, so the rule template was sent."}.get(writer.get("last"), "")
    counts = (f" Since this server started: {llm.get('ok', 0)} successful calls · {llm.get('failed', 0)} failed calls · "
              f"{llm.get('rejected', 0)} outputs not used (rules decided).")
    unused = f" Last output not used: {llm.get('last_rejected')}." if llm.get("last_rejected") else ""
    last_ok, last_failed = llm.get("last_ok_at") or "", llm.get("last_failed_at") or ""
    if last_failed and last_failed >= last_ok:
        return "degraded", (f"Claude AI is ON but its most recent call failed ({llm.get('last_failed')}). While calls fail, AskNone uses its "
                            f"rule-based replies; ownership, routing and escalation are not affected.{wording}{counts}")
    return "ok", f"Claude AI is ON and answering ({models}).{wording}{counts}{unused}"
