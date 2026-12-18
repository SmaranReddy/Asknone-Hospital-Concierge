"""SYNTHETIC coordination scenarios - fabricated messages for the parts of the AskNone experience that MIMIC-IV does not cover
(appointments, OPD waits, insurance/TPA, billing, documents, family communication, staff handoffs, complaints, SLA escalation).

Every message here is invented and contains no real or MIMIC-derived information. They are kept apart from the MIMIC data:
they run against the synthetic demo patients (PT-10xx) or against a linked MIMIC *test case*, whose record fields are empty.
They are also the only text that may be used to exercise live Claude calls (scripts/llm_smoke.py uses its own synthetic text).

`expect` is the handoff type the deterministic pipeline must open (None = answered without a handoff). Tests enforce it
(tests/test_synthetic_scenarios.py). `KNOWN_GAPS` lists fabricated messages that the deterministic understanding does NOT yet
handle; they are documented, not hidden.
"""
from datetime import timedelta

from .agent import handle_message

LABEL = "SYNTHETIC scenario - fabricated text, not a real or MIMIC record"

SCENARIOS = [
    {"key": "appointment_request", "category": "Appointment requests", "patient_id": "PT-1005",
     "steps": [{"text": "I would like to book an appointment with a cardiologist next week", "intent": "appointment", "expect": None}],
     "note": "Offers real free slots from the demo schedule; nothing is booked until the family confirms."},
    {"key": "opd_wait", "category": "OPD waiting updates", "patient_id": "PT-1002",
     "steps": [{"text": "How long is the wait in OPD? We have been waiting for an hour", "intent": "waiting", "expect": None}],
     "note": "Answers from the recorded queue status only."},
    {"key": "insurance_tpa_followup", "category": "Insurance and TPA follow-ups", "patient_id": "PT-1006",
     "steps": [{"text": "Is any document still pending for my pre-authorisation?", "intent": "insurance", "expect": "insurance_followup"}]},
    {"key": "insurance_rejection", "category": "Insurance and TPA follow-ups", "patient_id": "PT-1001",
     "steps": [{"text": "Insurance company rejected the claim, please follow up with the TPA", "intent": "insurance",
                "expect": "insurance_escalation"}]},
    {"key": "billing_question", "category": "Billing questions", "patient_id": "PT-1003",
     "steps": [{"text": "Why is the bill higher than the estimate?", "intent": "cost", "expect": "billing_explanation"}]},
    {"key": "missing_document", "category": "Missing documents", "patient_id": "PT-1006",
     "steps": [{"text": "pre-visit checklist status", "intent": "prep", "expect": None}],
     "note": "Lists the recorded checklist. See KNOWN_GAPS for phrasings that are not understood yet."},
    {"key": "family_update_verified", "category": "Family communication", "patient_id": "PT-1003",
     "role": "family", "speaker_name": "Vikram Iyer (demo)", "delegated": True,
     "steps": [{"text": "I need an update on the patient's condition", "intent": "icu_update", "expect": "family_update_request"}],
     "note": "An attendant with a hospital-verified delegation (chat + view_record). Only doctor-approved updates are shared; "
             "the request goes to the ward nurse / treating doctor."},
    {"key": "family_update_unverified", "category": "Family communication", "patient_id": "PT-1003",
     "role": "family", "speaker_name": "Unknown Caller",
     "steps": [{"text": "Any update on the patient?", "intent": "icu_update", "expect": "identity_verification"}],
     "note": "A family member without a verified delegation sees no record data (a typed name verifies nothing)."},
    {"key": "staff_handoff", "category": "Staff handoffs", "patient_id": "PT-1004",
     "steps": [{"text": "I want to speak to a person please", "intent": "human", "expect": "human_requested"}],
     "staff": ["accept", "reply", "resolve"],
     "note": "Staff accept pauses the AI, reply in the same thread, resolve asks the family to confirm."},
    {"key": "complaint", "category": "Complaints", "patient_id": "PT-1007",
     "steps": [{"text": "I want to make a complaint, the staff at the billing counter were rude", "intent": "complaint",
                "expect": "patient_complaint"}]},
    {"key": "sla_escalation", "category": "SLA escalation and follow-up", "patient_id": "PT-1002",
     "steps": [{"text": "We have waited 2 hours, this is unacceptable, I want to complain", "intent": "complaint",
                "expect": "patient_complaint"}],
     "sla": True, "note": "Nobody accepts in time: the SLA check escalates the issue to the next person."},
]

KNOWN_GAPS = [
    {"category": "Missing documents", "text": "What documents do I need to bring for admission?",
     "current": "not understood (generic help menu, no handoff)"},
    {"category": "Family communication", "text": "Can you give me an update on how my wife is doing?",
     "current": "not understood (generic help menu, no handoff)"},
]


def run(store, scenario, now, patient_id=None, staff_name="Staff (synthetic)"):
    """Run one scenario through the real pipeline. Returns a list of step results (dicts). Uses the synthetic text only."""
    pid = patient_id or scenario["patient_id"]
    role, speaker = scenario.get("role", "patient"), scenario.get("speaker_name")
    delegation_id = _scenario_delegation(store, pid, speaker, staff_name, now) if scenario.get("delegated") else None
    conv = store.create_conversation(pid, role, speaker)
    out = []
    for i, step in enumerate(scenario["steps"]):
        r = handle_message(store, store.get_patient(pid), conv, step["text"], role=role, speaker_name=speaker,
                           delegation_id=delegation_id, now=now + timedelta(minutes=i))
        h = store.get_handoff(r["handoff_id"]) if r.get("handoff_id") else None
        out.append({"intent": r.get("intent"), "handoff_type": h["handoff_type"] if h else None,
                    "handoff_id": h["id"] if h else None, "conversation_id": conv})
    return out


SCENARIO_ATTENDANT_PHONE = "+12025550190"     # fabricated (555-01XX); used only by this scenario runner


def _scenario_delegation(store, patient_id, attendant_name, verified_by, now):
    """The verified-family scenario needs an attendant the hospital has verified (ADR-007): reuse this patient's active
    scenario delegation, or record one through the normal delegation service (validated and audited)."""
    from .auth import delegations
    for d in delegations.list_delegations(store, patient_id):
        if d["attendant_phone"] == SCENARIO_ATTENDANT_PHONE and delegations.is_active(d, now):
            return d["id"]
    return delegations.create_delegation(store, patient_id, SCENARIO_ATTENDANT_PHONE, attendant_name, ("chat", "view_record"),
                                         verified_by=verified_by, relationship="family (synthetic scenario)",
                                         verification_note="synthetic scenario, no real verification", now=now)
