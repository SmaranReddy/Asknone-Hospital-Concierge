"""Service Journey trace: what the assistant did in a conversation, as journeys and the system steps behind each.

Built read-only from the audit log (one 'assistant.responded' event per answered turn), so it only ever shows things that
really happened. Nothing here calls a model or a hospital system.
"""
import json
from typing import Optional

SYSTEM, KNOWLEDGE, HUMAN = "Systems Integration", "Knowledge Engine", "Human handoff"
RECORD = (SYSTEM, "Patient Record Lookup")

# (status prefixes/names, journey title, steps). First match wins.
RULES = [
    (("GREETING", "LANGUAGE_SET", "UNSUPPORTED_LANGUAGE"), "Welcome", []),
    (("PRIVACY_BLOCKED", "PROMPT_INJECTION_BLOCKED", "IDENTITY_VERIFICATION", "IDENTITY_CHECK", "IDENTITY_CONFIRMED"), "Privacy Check", [(SYSTEM, "Verify Requester")]),
    (("URGENT", "DETERIORATION", "SYMPTOM", "DISTRESS", "MISSED_MEDICINE"), "Safety Escalation", [(SYSTEM, "Raise Urgent Handoff")]),
    (("DOCTOR_SUGGESTED",), "Find the Right Doctor", [(SYSTEM, "Doctor Schedule Lookup")]),      # self-service (ADR-022): nobody was alerted
    (("SUPPORT_OFFERED",), "Support", []),
    (("OPEN_ANSWER",), "Conversation", []),        # Claude's own words (ADR-024): no record was read
    (("APPOINTMENT_BOOKED",), "Book Appointment", [RECORD, (SYSTEM, "Doctor Schedule Lookup"), (SYSTEM, "Book Slot")]),
    (("APPOINTMENT_CANCEL",), "Book Appointment", [RECORD, (SYSTEM, "Cancel Slot")]),
    (("APPOINTMENT_STATUS",), "Appointment Status", [RECORD]),
    (("APPOINTMENT", "DOCTOR_AVAILABILITY", "SPECIALTY_UNCLEAR"), "Book Appointment", [RECORD, (SYSTEM, "Doctor Schedule Lookup")]),
    (("INSURANCE", "AFFORDABILITY", "COST", "BILLING"), "Insurance and Billing", [RECORD]),
    (("PRE_VISIT", "DOCUMENTS", "HISTORY", "TRAVEL"), "Pre-visit Preparation", [(KNOWLEDGE, "Preparation Checklist")]),
    (("PLAN", "DISCHARGE", "DIAGNOSTICS"), "Care Plan and Discharge", [RECORD, (KNOWLEDGE, "Approved Content")]),
    (("PRESCRIPTION",), "Doctor-recorded Medicines", [RECORD, (SYSTEM, "Prescription Lookup")]),
    (("FOLLOWUP", "CHECKIN"), "Follow-up", [RECORD]),
    (("MEMORY_RECORDED",), "Remember Details", [(SYSTEM, "Save to Memory")]),
    (("REPEAT",), "Repeat Answer", []),
    (("RESOLUTION", "REQUEST_REOPENED"), "Request Update", [(SYSTEM, "Update Handoff")]),
    (("WAITING", "STATUS_CHECK", "REPORT_DELAY", "LOGISTICS", "BED", "PHARMACY"), "Status and Logistics", [RECORD]),
    (("HUMAN",), "Talk to a Person", []),       # front-door visitor only: the patient chat reports HANDOFF_* instead
]


def _title(status: str) -> str:
    return status.replace("_", " ").title()


def _rule(status: str):
    for names, journey, steps in RULES:
        if any(status == n or status.startswith(n + "_") for n in names):
            return journey, list(steps)
    return _title(status) if status else "General Coordination", [RECORD]


def build_trace(store, conversation_id: str) -> list:
    """[{'title', 'steps': [{'kind', 'label'}], 'current': bool, 'msg_id': int|None}], oldest first; consecutive turns on one topic merge."""
    journeys = [{"title": "Welcome", "steps": [], "msg_id": None}]
    patient_msgs = [(m["created_at"] or "", m["id"]) for m in store.list_messages(conversation_id) if m["sender"] == "patient"]
    for ev in store.conversation_audit(conversation_id):
        if ev["event_type"] != "assistant.responded":
            continue
        try:
            status = (json.loads(ev["details"]) or {}).get("status") or ""
        except (ValueError, TypeError, AttributeError):
            status = ""
        title, steps = _rule(status)
        if ev.get("handoff_id"):
            h: Optional[dict] = store.get_handoff(ev["handoff_id"])
            steps.append((HUMAN, f"Handoff to {h['assigned_to']}" if h and h.get("assigned_to") else "Handoff to team"))
        if title == "Welcome" and journeys[-1]["title"] != "Welcome":
            continue                      # a stray greeting mid-chat does not restart the journey
        if journeys[-1]["title"] != title:
            # the journey starts at the patient's message that triggered it: the latest one sent at or before this answer
            started = [mid for at, mid in patient_msgs if at <= (ev.get("created_at") or "")]
            journeys.append({"title": title, "steps": [], "msg_id": started[-1] if started else None})
        have = {(s["kind"], s["label"]) for s in journeys[-1]["steps"]}
        for kind, label in steps:
            if (kind, label) not in have:
                journeys[-1]["steps"].append({"kind": kind, "label": label})
    journeys[-1]["current"] = True
    return journeys


def build_visitor_trace(chat: list) -> list:
    """The same journeys for the front-door visitor chat (session messages, no record): one per topic change, from the status
    visitor.answer gave each reply. Titles only: a visitor's chat looks nothing up and hands nothing over, so no steps are claimed."""
    journeys = [{"title": "Welcome", "steps": [], "msg_id": None}]
    for i, m in enumerate(chat):
        title = _rule(m["status"])[0] if m.get("status") else "Welcome"
        if title not in ("Welcome", journeys[-1]["title"]):
            journeys.append({"title": title, "steps": [], "msg_id": i - 1})   # starts at the visitor's message just before this reply
    journeys[-1]["current"] = True
    return journeys
