"""Suggested next messages for the simple chat board.

Deterministic and template-only: no model call, and never the patient's own earlier wording (it may contain symptoms).
Sources, in priority order: an open request, where the previous conversation stopped, then stage suggestions.
Record-derived chips are shown only to a verified requester. Every chip text here is checked by a unit test to be
recognised by the agent (never "general_coordination"), because an unrecognised message twice in a row creates a handoff.
"""
import re

from asknone_hospital.constants import OPEN_STATUSES

STATUS_CHIP = ("What is the status of my request?", None)       # no Hindi phrase is recognised by the current Hindi NLU
MY_APPOINTMENT_CHIP = ("When is my appointment?", None)      # replaces booking chips once the patient has a booked appointment
BOOKISH = re.compile(r"book|appointment|अपॉइंटमेंट", re.I)
# shown while an appointment slot is on offer: (English, Hindi)
OFFER_CHIPS = [("Yes, book it", "हाँ, अपॉइंटमेंट बुक कर दीजिए"), ("Show me another appointment time", None)]
# last intent the assistant answered in the previous conversation -> chip that picks the topic back up
RESUME_BY_INTENT = {
    "appointment": ("Let's continue with my appointment booking", None),
    "specialty_unclear": ("Let's continue with my appointment booking", None),
    "insurance": ("What is my insurance status?", "मेरा बीमा स्टेटस क्या है"),
    "cost": ("What is the current bill?", "अभी का बिल कितना है?"),
    "afford": ("What is the current bill?", "अभी का बिल कितना है?"),
    "waiting": ("When will the doctor see us?", "कितना इंतज़ार करना होगा?"),
    "discharge": ("When will the discharge be ready?", "डिस्चार्ज कब तक होगा?"),
    "followup": ("When is my next check-in?", None),
    "plan_summary": ("Can you share the doctor-approved plan summary?", None),
}


def _pick(pair, lang):
    return pair[1] if lang == "hi" else pair[0]


def all_chip_texts():
    """Every fixed chip this module can emit (for tests)."""
    out = [STATUS_CHIP, MY_APPOINTMENT_CHIP] + list(RESUME_BY_INTENT.values()) + OFFER_CHIPS
    return [(t, "en" if i == 0 else "hi") for pair in out for i, t in enumerate(pair) if t]


def resume_suggestions(store, patient, conv_id, lang, verified, stage_chips, limit=4):
    """Return (chips, resumed). `stage_chips` are the already-vetted stage suggestions used as filler."""
    chips, resumed = [], False
    if verified:
        has_open = any(h["status"] in OPEN_STATUSES for h in store.list_handoffs(patient_id=patient["id"]))
        if has_open and (c := _pick(STATUS_CHIP, lang)):
            chips.append(c)
        prev = store.previous_conversation(patient["id"], conv_id)
        if prev:
            for intent in store.recent_intents(prev["id"]):
                c = _pick(RESUME_BY_INTENT.get(intent, (None, None)), lang)
                if c and c not in chips:
                    chips.append(c)
                    break        # one "where you left off" chip is enough; the rest is filler
        resumed = bool(chips)
    if patient.get("booked_appointments"):             # already booked: do not invite a second booking
        chips = [c for c in chips if not BOOKISH.search(c)]
    for c in stage_chips:
        if c not in chips:
            chips.append(c)
    return chips[:limit], resumed
