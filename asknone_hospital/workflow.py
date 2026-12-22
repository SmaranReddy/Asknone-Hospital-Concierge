"""Proactive workflow: simulated hospital-system events, SLA escalation and follow-up check-ins.

Nothing here runs by itself in the background. The staff console calls run_all() (a demo "scheduler tick") with an
injectable clock so behaviour is deterministic and testable. No real HIS, lab, nurse-call or messaging integration exists.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

from . import ports
from .nlu import make_summary
from .replies import say, EMERGENCY_EN, EMERGENCY_HI

EVENT_TYPES = {
    "critical_result": "critical_result",
    "abnormal_preop_result": "critical_result",
    "icu_transfer": "patient_deterioration",
    "delay_exceeded": "delay_escalation",
    "missed_followup": "missed_followup",
    "bill_overrun": "bill_overrun",
}


def _conversation_for(store, patient_id):
    conv = store.get_latest_conversation(patient_id)
    return conv["id"] if conv else store.create_conversation(patient_id)


def raise_system_event(store, patient_id: str, kind: str, detail: str = "", now: Optional[datetime] = None,
                       minutes: Optional[int] = None):
    """A (simulated) hospital system reports an event. Creates an accountable handoff; clinical content is NOT sent to the family.

    Returns (handoff, created) or None when no escalation is warranted (delay under the configured threshold).
    """
    if kind not in EVENT_TYPES:
        raise ValueError(f"Unknown event kind {kind!r}")
    hospital = store.hospital
    limit = hospital.wait_escalation_minutes
    if kind == "delay_exceeded" and (minutes is None or minutes <= limit):
        return None
    patient = store.get_patient(patient_id)
    if patient is None:
        raise KeyError(patient_id)
    patient = ports.governed_view(patient, hospital, now or store.now())
    htype = EVENT_TYPES[kind]
    team, prio, _a, _r, reason, step = hospital.profile(htype)
    team = hospital.team_for(htype, patient["stage"])
    if kind == "abnormal_preop_result":
        reason = "Abnormal pre-op result flagged by a (simulated) hospital system."
    if kind == "delay_exceeded":
        reason = f"Recorded delay of {minutes} min exceeds the {limit} min threshold."
    conv_id = _conversation_for(store, patient_id)
    text = f"[System event: {kind.replace('_', ' ')}] {detail}".strip()
    ctx = store.get_context(conv_id)
    summary = make_summary(patient, ctx, htype, kind, text, [], team, hospital.contact_for(team), reason, step, None,
                           extra="Source: simulated system event (no real lab/HIS connected). The assistant has not interpreted this result.")
    h, created = store.create_handoff(patient, conv_id, htype, prio, team, summary, text, reason=reason, next_step=step,
                                      context=ctx, now=now)
    store.audit(patient_id, conv_id, h["id"], "system", f"event.{kind}", {"detail": detail, "created_handoff": created})
    return h, created


def _prompted_day(f: dict, due):
    """The day a PROMPTED check-in was sent (its row is stamped when the status changes), or the due date if unknown."""
    try:
        return datetime.fromisoformat(f["updated_at"]).date() if f.get("updated_at") else due
    except (TypeError, ValueError):
        return due


def run_followups(store, now: Optional[datetime] = None) -> dict:
    """Prompt due day-1/3/7/30 check-ins and detect missed ones. Idempotent for a given date."""
    now = now or store.now()
    today = now.date()
    prompted, missed = [], []
    for patient in store.list_patients():
        for f in store.list_followups(patient["id"]):
            due = datetime.fromisoformat(f["due_date"]).date()
            if f["status"] == "SCHEDULED" and due <= today:
                conv_id = _conversation_for(store, patient["id"])
                conv = store.get_conversation(conv_id)
                if conv["owner_mode"] == "HUMAN":
                    continue  # never talk over a human; try again next tick
                lang = store.get_context(conv_id).get("language") or patient.get("language") or "English"
                text = say("Hindi" if lang == "Hindi" else "English", "checkin_prompt", day=f["day"],
                           emergency=EMERGENCY_HI if lang == "Hindi" else EMERGENCY_EN)
                if store.append_message(conv_id, "assistant", text):
                    store.update_context(conv_id, awaiting_checkin=f["day"])
                    store.set_followup(patient["id"], f["day"], "PROMPTED", now=now)
                    prompted.append((patient["id"], f["day"]))
            elif f["status"] == "PROMPTED" and max(due, _prompted_day(f, due)) + timedelta(days=1) < today:
                # "Missed" = no answer for more than a day AFTER the family was asked. Measured from the due date alone, an overdue
                # check-in prompted on one tick was reported missed on the next (minutes later), before the family could reply.
                store.set_followup(patient["id"], f["day"], "MISSED", now=now)
                raise_system_event(store, patient["id"], "missed_followup",
                                   f"Day {f['day']} check-in (due {f['due_date']}) was not answered.", now)
                missed.append((patient["id"], f["day"]))
    return {"prompted": prompted, "missed": missed}


def check_bill_overruns(store, now: Optional[datetime] = None, percent: Optional[float] = None) -> list:
    """Early warning: for admitted/discharging patients, flag a running bill that exceeds the estimate by more than `percent`
    (default: the manifest's threshold). Billing is read through its port: no available billing data, no comparison (never a guess)."""
    percent = store.hospital.bill_overrun_percent if percent is None else percent
    flagged = []
    for raw in store.list_patients():
        p = ports.governed_view(raw, store.hospital, now or store.now())
        if ports.domain_status(p, "billing") != ports.AVAILABLE:
            continue
        est, bill = p.get("estimate_inr"), p.get("running_bill_inr")
        if p["stage"] in (5, 6, 7) and est and bill is not None and bill > est * (1 + percent / 100.0):
            out = raise_system_event(store, p["id"], "bill_overrun",
                                     f"Recorded running bill ₹{bill:,} vs estimate ₹{est:,} (+{(bill - est) * 100 / est:.1f}%, limit {percent:g}%).", now)
            if out and out[1]:
                flagged.append(p["id"])
    return flagged


def run_all(store, now: Optional[datetime] = None) -> dict:
    """One scheduler tick: escalate overdue handoffs, prompt follow-ups, flag missed follow-ups and bill overruns."""
    now = now or store.now()                 # one coordination time for the whole tick (ADR-016)
    escalated = store.escalate_overdue(now)
    result = run_followups(store, now)
    result["escalated"] = escalated
    result["bill_overruns"] = check_bill_overruns(store, now)
    return result
