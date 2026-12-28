"""Patients section: find a patient, read their history, see who is working on what (ADR-021). Renders only; every read goes through StaffScope.

Two kinds of information are kept visibly apart: the clinical history (a synthetic Synthea record, read-only, shown as recorded and never
judged) and AskNone's own coordination events (requests, owners, handoffs)."""
import json

import streamlit as st

from asknone_hospital.clinical_record import ClinicalRecordUnavailable
from asknone_hospital.constants import JOURNEY_STAGES, OPEN_STATUSES
from ui import components

KEY = "patients_open"
MOVES = {"handoff.created": "Request opened", "handoff.accepted": "Accepted", "human.replied": "Staff replied to the family", "handoff.reassigned": "Handed to another team",
         "handoff.reassigned_within_team": "Moved to a colleague", "handoff.sla_breached": "Target missed", "handoff.escalated": "Escalated", "handoff.resolved": "Marked resolved",
         "handoff.confirmed_by_patient": "Family confirmed", "handoff.reopened": "Reopened by the family", "handoff.returned_to_ai": "Returned to the assistant",
         "handoff.retaken": "Taken over again", "handoff.unstaffed": "Nobody on duty at that moment"}
SOURCE_NOTE = "Clinical history: a synthetic Synthea record, read-only, shown as recorded. AskNone does not interpret it. No real person is described."


def _age(x) -> str:
    return "age not recorded" if x["age"] is None else f"{x['age']} years"


def _day(value) -> str:
    return str(value)[:10] if value else "not recorded"


def _table(rows, empty, height=None):
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch", **({"height": height} if height and len(rows) > 10 else {}))
    else:
        st.info(empty)


def _open(patient_id):
    st.session_state[KEY] = patient_id


def render(staff, open_console) -> None:
    st.subheader("Patients")
    board = {x["id"]: x for x in staff.coordination_board()}
    if not board:
        st.info("You see a patient here once your team holds a request for them.")
        return
    if st.session_state.get(KEY) in board:
        _profile(staff, board[st.session_state[KEY]], open_console)
    else:
        _list(board)


# ---------------------------------------------------------------------------------------------------------------- list
def _list(board):
    query = st.text_input("Search by name, patient ID or department", key="patients_query", placeholder="For example: Waelchi, PT-1008 or Cardiology").strip().lower()
    views = {"All patients": range(1, 9), "Admissions": (5,), "On the ward": (6,), "Discharges": (7,), "Follow-up": (8,)}
    view = st.radio("Show", list(views), horizontal=True, key="patients_view")
    hits = [x for x in board.values() if x["stage"] in views[view] and all(w in f"{x['name']} {x['id']} {x['specialty']}".lower() for w in query.split())]
    st.caption(f"{len(hits)} of {len(board)} patients")
    if not hits:
        st.info("No patient matches. Check the spelling or choose “All patients”.")
        return
    for x in hits:
        with st.container(border=True):
            left, right = st.columns([4, 1], vertical_alignment="center")
            left.markdown(f"**{x['name']}** · {x['id']} · {_age(x)} · {x['specialty']}  \nStage {x['stage']} of 8: {JOURNEY_STAGES[x['stage'] - 1]} · {_work(x)}{_outstanding(x)}")
            right.button("Open", key=f"patient_open_{x['id']}", on_click=_open, args=(x["id"],), width="stretch")


def _outstanding(x) -> str:
    """Admissions, ward and discharges: what is still open, straight from the operational sources."""
    if x["stage"] == 5:
        rows = (("Admission", f"{x['appointment_status']} ({x['visit_date']})"), ("Bed", x["bed"]), ("Insurance", x["insurance_status"]))
    elif x["stage"] == 6:
        rows = (("Bed", x["bed"]), ("Insurance", x["insurance_status"]), ("Documents still needed", ", ".join(x["missing_docs"]) or "none recorded"))
    elif x["stage"] == 7:
        rows = (("Discharge summary", x["summary"]), ("Final bill", x["bill_note"]), ("Insurance claim", x["insurance_status"]), ("Bed", x["bed"]))
    else:
        return ""
    return "".join(f"  \n{k}: {v}" for k, v in rows)


def _work(x) -> str:
    if not x["open"]:
        return "no open requests"
    late = sum(1 for h in x["open"] if h.get("sla_breached"))
    return f"**{len(x['open'])} open request{'s' if len(x['open']) != 1 else ''}**" + (f", {late} past target" if late else "")


# ---------------------------------------------------------------------------------------------------------------- one patient
def _profile(staff, x, open_console):
    st.button("← All patients", key="patients_back", on_click=_open, args=(None,))
    staff.get_patient(x["id"])                                     # opening a record is audited
    record, why = None, "This hospital's source does not provide clinical records."
    if staff.has_clinical_records():
        try:
            record = staff.clinical_record(x["id"])
        except ClinicalRecordUnavailable as exc:
            why = f"The clinical history cannot be shown: {exc}."
    st.markdown(f"### {x['name']}")
    st.markdown(f"{x['id']} · {_age(x)}" + (f" · {record.sex} · born {record.birth_date}" if record else "") + f" · {x['specialty']} · family contact: {x['family_contact'] or 'not recorded'}")
    if not record:
        st.error(why)
    tabs = st.tabs(["Coordination"] + (["Overview", "Visits", "Conditions", "Medicines and allergies", "Measurements", "Reports", "Procedures", "Vaccines"] if record else []))
    with tabs[0]:
        _coordination(staff, x, open_console)
    if record:
        for tab, draw in zip(tabs[1:], (_overview, _visits, _conditions, _medicines, _measurements, _reports, _procedures, _vaccines)):
            with tab:
                st.caption(SOURCE_NOTE)
                draw(record)


def _coordination(staff, x, open_console):
    st.caption("AskNone coordination events and the hospital's operational data (both synthetic). Not part of the clinical history.")
    a, b = st.columns(2)
    a.markdown(f"**Journey stage:** {x['stage']} of 8, {JOURNEY_STAGES[x['stage'] - 1]}  \n**Accountable team:** {x['stage_owner']}  \n"
               f"**Visit:** {x['appointment_status']} ({x['visit_date']})  \n**Bed:** {x['bed']}")
    b.markdown(f"**Insurance:** {x['insurance_status']}  \n**Documents still needed:** {', '.join(x['missing_docs']) or 'none recorded'}  \n**Bill:** {x['bill_note']}"
               + (f"  \n**Discharge summary:** {x['summary']}" if x["stage"] in (7, 8) else ""))
    requests = staff.patient_requests(x["id"])
    waiting = [h for h in requests if h["status"] in OPEN_STATUSES]
    st.markdown(f"**Open requests ({len(waiting)})**")
    for h in waiting:
        owner = h["accepted_by"] or f"{h['assigned_to']} ({h['assigned_person'] or 'nobody rostered now'}), not accepted yet"
        with st.container(border=True):
            st.markdown(f"**{h['handoff_type'].replace('_', ' ').capitalize()}** · {h['priority'].lower()} priority · {h['id']}" + (" · **past target**" if h.get("sla_breached") else "")
                        + f"  \nWith: {owner}  \nDue: {components.fmt_local(h['due_at']) or 'not set'}")
            st.button("Work on this in the staff console", key=f"patient_console_{h['id']}", on_click=open_console)
    if not waiting:
        st.info("Nothing is waiting for this patient.")
    st.markdown("**Request history**")
    _table([{"Reference": h["id"], "Request": h["handoff_type"].replace("_", " "), "Opened": components.fmt_local(h["created_at"]), "Team": h["assigned_to"],
             "Handled by": h["resolved_by"] or h["accepted_by"] or "—", "Status": h["status"].replace("_", " ").lower(),
             "Family confirmed": components.fmt_local(h["confirmed_at"]) or "—"} for h in requests], "No requests yet.", 320)
    if requests:
        pick = st.selectbox("Follow one request step by step", [h["id"] for h in requests], key=f"patient_trace_{x['id']}",
                            format_func=lambda i: next(f"{i} · {h['handoff_type'].replace('_', ' ')}" for h in requests if h["id"] == i))
        _table([{"Time": components.fmt_local(e["created_at"]), "What happened": MOVES[e["event_type"]], "By": e["actor"], "Detail": _move(e)}
                for e in reversed(staff.handoff_audit(pick)) if e["event_type"] in MOVES], "No steps recorded.")


def _move(e) -> str:
    d = json.loads(e["details"] or "{}")
    return " → ".join(str(d[k]) for k in ("from", "from_team", "to", "to_team", "team", "assigned_to") if d.get(k)) or str(d.get("note") or "")


def _bullets(title, lines, empty):
    st.markdown(f"**{title}**\n\n" + ("\n".join(f"- {x}" for x in lines) or empty))


def _allergies(r):
    return [f"{a['name']} ({a['category']}), recorded {_day(a['date'])}" for a in r.allergies]


NO_ALLERGY = "None recorded in this source. That does not mean the patient has no allergies: ask."


def _overview(r):
    st.markdown(f"{len(r.encounters)} visits · {len(r.conditions)} conditions · {len(r.medications)} prescriptions · {len(r.observations)} measurements · "
                f"{len(r.reports)} reports · {len(r.procedures)} procedures · {len(r.immunizations)} vaccines")
    a, b = st.columns(2)
    with a:
        _bullets("Active conditions", [f"{c['name']}, since {_day(c['date'])}" for c in r.conditions if c["status"] == "active"], "None recorded as active.")
        _bullets("Allergies", _allergies(r), NO_ALLERGY)
    with b:
        _bullets("Medicines recorded as active", [f"{m['name']}: {m['dose']}, from {_day(m['date'])}" for m in r.medications if m["status"] == "active"], "None recorded as active.")
        latest = {}
        for o in r.observations:
            if o["kind"] == "Vital sign":
                latest.setdefault(o["name"], o)
        _bullets("Latest vital signs", [f"{o['name']}: {o['value']} ({_day(o['date'])})" for o in latest.values()], "None recorded.")
    _bullets("Last visits", [f"{_day(e['date'])}: {e['type']}, {e['class'].lower()}" + (f" ({e['reason']})" if e["reason"] else "") for e in r.encounters[:5]], "None recorded.")
    st.caption(f"Source: {r.dataset}, {r.source_ref}")


def _visits(r):
    _table([{"Date": _day(e["date"]), "Until": _day(e["end"]), "Visit": e["type"], "Setting": e["class"], "Reason": e["reason"] or "not recorded", "Status": e["status"]} for e in r.encounters],
           "No visits recorded.", 420)


def _conditions(r):
    _table([{"Condition": c["name"], "Since": _day(c["date"]), "Until": _day(c["end"]) if c["end"] else "—", "Status": c["status"], "Recorded at": c["visit"] or "not recorded"}
            for c in r.conditions], "No conditions recorded.", 420)


def _medicines(r):
    _bullets("Allergies", _allergies(r), NO_ALLERGY)
    st.markdown("**Medicines**")
    _table([{"Medicine": m["name"], "How to take it (as recorded)": m["dose"], "Date": _day(m["date"]), "Status": m["status"], "For": m["reason"] or "not recorded"} for m in r.medications],
           "No medicines recorded.", 420)
    st.caption("Medicines in the historical record. They are not AskNone prescriptions and are never sent to the family.")


def _measurements(r):
    names = sorted({o["name"] for o in r.observations})
    pick = st.selectbox("Measurement", ["All measurements", *names], key=f"patient_obs_{r.patient_id}")
    _table([{"Date": _day(o["date"]), "Measurement": o["name"], "Value": o["value"], "Kind": o["kind"], "Recorded at": o["visit"] or "not recorded"}
            for o in r.observations if pick in ("All measurements", o["name"])], "No measurements recorded.", 420)
    st.caption("Values as recorded. AskNone does not mark a value as high, low or normal; the treating team interprets results.")


def _reports(r):
    if not r.reports:
        st.info("No laboratory reports recorded.")
        return
    i = st.selectbox("Report", range(len(r.reports)), key=f"patient_report_{r.patient_id}",
                     format_func=lambda n: f"{_day(r.reports[n]['date'])} · {r.reports[n]['name']} · {r.reports[n]['status']}")
    _table([{"Test": o["name"], "Value": o["value"], "Status": o["status"]} for o in r.reports[i]["results"]], "This report lists no results.", 420)


def _procedures(r):
    _table([{"Date": _day(p["date"]), "Procedure": p["name"], "Status": p["status"], "During": p["visit"] or "not recorded"} for p in r.procedures], "No procedures recorded.", 420)


def _vaccines(r):
    _table([{"Date": _day(v["date"]), "Vaccine": v["name"], "Status": v["status"]} for v in r.immunizations], "No vaccines recorded.", 420)
