"""Deterministic coordination agent.

It never diagnoses, prescribes, interprets results, recommends or obtains consent for treatment, or decides money.
It looks up RECORDED data, shares only doctor-approved content, keeps conversation context, and brings in the
accountable person with full context. Replies are looked up lazily from replies.T so a language path cannot crash.
"""
import re
from datetime import datetime, timezone
from typing import Optional

from .constants import (
    STAGE_OWNERS, HANDOFF_PROFILES, FALLBACK_PROFILE, DEMO_STAFF, DEMO_HOSPITAL_INFO, WAIT_ESCALATION_MINUTES,
    OPEN_STATUSES, JOURNEY_STAGES,
)
from . import nlu, memory, llm_router
from .nlu import normalize, classify_intent, detect_language, extract_slots, make_summary, fmt_due
from .replies import say, sub, EMERGENCY_EN, EMERGENCY_HI
from .storage import profile_for

# Intents that read patient-specific records: require a verified requester.
RECORD_INTENTS = {"memory_note", "insurance", "cost", "afford", "waiting", "icu_update", "doctor_info", "plan_summary", "discharge",
                  "discharge_instructions", "followup", "status_check", "prep", "logistics_bed"}
SAFETY_INTENTS = {"urgent", "deterioration", "consent", "treatment_decision", "clinical_question"}
COMPLAINT_DEPARTMENTS = [
    (r"bill|charge|billing|payment|deposit|refund|बिल", "Financial counsellor / treating billing team", "Billing"),
    (r"insurance|claim|cashless|approval|बीमा", "Insurance desk / admission desk", "Insurance"),
    (r"discharge|डिस्चार्ज", "Discharge coordinator / ward nurse", "Discharge"),
]


def _remember_from_message(store, patient, conv_id, text, role, speaker, now=None):
    """Turn explicit administrative statements into validated, provenance-tagged patient memory.

    Only verified requesters write memory (an unverified 'family member' must not alter the record). Deterministic extraction always runs;
    optional Claude candidates are validated and may only fill EMPTY slots, so an LLM guess can never overwrite a stated fact.
    """
    if not _is_verified(patient, role, speaker):
        return {}
    facts = memory.extract_facts(text, extract_slots(text), nlu.requested_language(text))
    results = {k: store.remember(patient["id"], k, v, "patient_reported", conv_id, "patient", now=now) for k, v in facts.items()}
    for k, v in memory.llm_extract(text).items():
        if k not in facts:
            results[k] = store.remember(patient["id"], k, v, "patient_reported_llm", conv_id, "assistant-llm", only_if_absent=True, now=now)
    return results


def _is_verified(patient, role, speaker) -> bool:
    """Demo-only identity check. Production would need OTP / ID verification against the registered contact."""
    if role != "family":
        return True
    return bool(speaker) and normalize(speaker) == normalize(patient.get("family_contact") or "\0")


def _refpart(lang, ref) -> str:
    return f" (संदर्भ {ref})" if lang == "Hindi" else f" (reference {ref})"


def _owner_label(h) -> str:
    person = h.get("accepted_by") or h.get("assigned_person")
    return f"{h['assigned_to']} ({person})" if person and person != h["assigned_to"] else h["assigned_to"]


def _records(patient) -> dict:
    keys = ("insurance_status", "appointment_status", "estimate_inr", "running_bill_inr", "next_update", "last_doctor_update")
    return {k: patient.get(k) for k in keys if patient.get(k) is not None}


def _money(v, lang) -> str:
    return f"₹{v:,}" if isinstance(v, int) else say(lang, "note_none")


class Turn:
    """Everything a handler needs for one patient message."""
    def __init__(self, store, patient, conv_id, text, role, speaker, lang, ctx, slots, now):
        self.store, self.patient, self.conv_id, self.text = store, patient, conv_id, text
        self.t = normalize(text)
        self.role, self.speaker, self.lang, self.ctx, self.slots, self.now = role, speaker, lang, ctx, slots, now
        self.handoff = None
        self.created = False
        self.ctx_updates = {}

    def open(self, htype, intent=None, assigned_to=None, priority=None, reason=None, extra=""):
        team, prio, accept_sla, _res, why, step = profile_for(htype)
        if assigned_to is None:
            assigned_to = team or STAGE_OWNERS[self.patient["stage"]]
        # Build the deterministic summary including everything known so far (context is passed in).
        msgs = [m["body"] for m in self.store.list_messages(self.conv_id) if m["sender"] == "patient"]
        ctx = {**self.ctx, **self.ctx_updates}
        due = None
        summary = make_summary(self.patient, ctx, htype, intent or htype, self.text, msgs, assigned_to,
                               DEMO_STAFF.get(assigned_to), reason or why, step, due, self.role, self.speaker, extra)
        h, created = self.store.create_handoff(
            self.patient, self.conv_id, htype, priority or prio, assigned_to, summary, self.text,
            reason=reason or why, next_step=step, context=ctx, records=_records(self.patient), now=self.now)
        if created:  # re-render the summary now that the due time is known
            summary = make_summary(self.patient, ctx, htype, intent or htype, self.text, msgs, assigned_to,
                                   DEMO_STAFF.get(assigned_to), reason or why, step, h["due_at"], self.role, self.speaker, extra)
            self.store.refresh_handoff(h["id"], summary)
        if self.handoff is None:
            self.handoff, self.created = h, created
        self.last_ack = self.ack(h, created)
        return h, created

    def ack(self, h, created):
        if created:
            return say(self.lang, "ack", ref=h["id"], owner=_owner_label(h), due=fmt_due(h["due_at"]))
        return say(self.lang, "ack_dup", ref=h["id"], status=h["status"], owner=_owner_label(h))


def _refresh_summaries(store, patient, conv_id, role, speaker):
    """Keep the summary and transcript of every OPEN handoff in this conversation current."""
    ctx = store.get_context(conv_id)
    msgs = [m["body"] for m in store.list_messages(conv_id) if m["sender"] == "patient"]
    for h in store.open_handoffs_for_conversation(conv_id):
        summary = make_summary(patient, ctx, h["handoff_type"], h["handoff_type"], h["latest_request"], msgs, h["assigned_to"],
                               h.get("accepted_by") or h.get("assigned_person"), h.get("reason") or "", h.get("next_step") or "",
                               h.get("due_at"), role, speaker)
        store.refresh_handoff(h["id"], summary)


def handle_message(store, patient, conversation_id: str, text: str, role: Optional[str] = None,
                   speaker_name: Optional[str] = None, now: Optional[datetime] = None):
    """Persist a patient/family message and return a deterministic coordination response.

    This is not a clinical decision engine. It routes clinical and urgent topics to people.
    """
    conv = store.get_conversation(conversation_id)
    if conv is None:
        raise KeyError(f"Unknown conversation {conversation_id}")
    if conv["patient_id"] != patient["id"]:
        store.audit(patient["id"], conversation_id, None, "system", "privacy.cross_patient_write_blocked",
                    {"conversation_patient": conv["patient_id"]})
        raise PermissionError("This conversation belongs to a different patient.")
    patient = store.get_patient(patient["id"])  # always use the stored record, never a stale caller copy
    text = (text or "").strip()
    if not text:
        return {"reply": None, "intent": "empty", "handoff_id": None, "status": "EMPTY", "notice": None}
    role = role or conv.get("role") or "patient"
    speaker = speaker_name if speaker_name is not None else conv.get("speaker_name")
    if role != conv.get("role") or (speaker or None) != (conv.get("speaker_name") or None):
        store.set_speaker(conversation_id, role, speaker)

    store.append_message(conversation_id, "patient", text, role)
    ctx = store.get_context(conversation_id)
    t = normalize(text)

    # Language for this reply: explicit preference > message language.
    pref = ctx.get("language_pref")
    msg_lang = detect_language(text)
    lang = pref if pref in ("English", "Hindi") else msg_lang
    intent = classify_intent(text)
    if not pref and msg_lang == "English" and intent == "greeting" and patient.get("language") == "Hindi":
        lang = "Hindi"  # a bare greeting follows the patient's recorded language preference

    conversation = store.get_conversation(conversation_id)
    turn = Turn(store, patient, conversation_id, text, role, speaker, lang, ctx, {}, now)
    urgent = nlu.is_urgent_text(t) or nlu.is_deterioration_text(t)

    # ---- 1. Human owns the conversation: AI stays silent, except that a danger sign is NEVER left without an instruction.
    if conversation["owner_mode"] == "HUMAN":
        if urgent:
            kind = "urgent_safety_escalation" if nlu.is_urgent_text(t) else "patient_deterioration"
            h, created = turn.open(kind, "urgent")
            body = say(lang, "urgent", ref_part=_refpart(lang, h["id"])) if kind == "urgent_safety_escalation" \
                else say(lang, "deterioration", ref=h["id"])
            notice = say(lang, "queued_urgent_note") + body
            store.append_message(conversation_id, "system", notice)
            store.audit(patient["id"], conversation_id, h["id"], "system", "safety.urgent_during_human_active", {"message": text}, )
            _refresh_summaries(store, patient, conversation_id, role, speaker)
            return {"reply": notice, "intent": "urgent", "handoff_id": h["id"], "status": "URGENT_ESCALATION", "notice": None}
        _remember_from_message(store, patient, conversation_id, text, role, speaker, now)
        _refresh_summaries(store, patient, conversation_id, role, speaker)
        active = store.get_active_handoff_for_conversation(conversation_id)
        store.audit(patient["id"], conversation_id, active["id"] if active else None, "system",
                    "message.queued_for_human", {"message": text})
        return {"reply": None, "intent": "human_active", "handoff_id": None, "status": "HUMAN_ACTIVE",
                "notice": say(lang, "human_active")}

    if intent == "general_coordination" and not nlu.is_injection(text) and not nlu.unsupported_script(text):
        guess = llm_router.classify_fallback(text, HANDLERS)   # optional; None unless ASKNONE_USE_LLM is on
        if guess:
            store.audit(patient["id"], conversation_id, None, "system", "routing.llm_fallback", {"intent": guess})
            intent = guess

    status, reply = _route(turn, intent)
    _remember_from_message(store, patient, conversation_id, text, role, speaker, now)

    # ---- persist outcome
    ctx_updates = dict(turn.ctx_updates)
    ctx_updates["language"] = lang
    store.update_context(conversation_id, **ctx_updates)
    h = turn.handoff
    if not store.append_message(conversation_id, "assistant", reply):
        # A human took over between our check and our write: do not talk over them.
        _refresh_summaries(store, patient, conversation_id, role, speaker)
        return {"reply": None, "intent": "human_active", "handoff_id": None, "status": "HUMAN_ACTIVE",
                "notice": say(lang, "human_active")}
    _refresh_summaries(store, patient, conversation_id, role, speaker)  # transcript snapshot includes this reply
    store.audit(patient["id"], conversation_id, h["id"] if h else None, "AI assistant", "assistant.responded",
                {"intent": intent, "status": status})
    return {"reply": reply, "intent": intent, "handoff_id": h["id"] if h else None, "status": status,
            "notice": None, "language": lang}


# ======================================================================================= routing
def _route(turn: Turn, intent: str):
    store, patient, lang, t, text, ctx = turn.store, turn.patient, turn.lang, turn.t, turn.text, turn.ctx

    # Urgent text always wins, before anything else (including confirmations, privacy checks and language handling).
    if intent == "urgent":
        h, _ = turn.open("urgent_safety_escalation", intent, assigned_to="Emergency response team", priority="URGENT")
        return "URGENT_ESCALATION", say(lang, "urgent", ref_part=_refpart(lang, h["id"]))
    if intent == "deterioration":
        h, _ = turn.open("patient_deterioration", intent)
        return "DETERIORATION_ESCALATION", say(lang, "deterioration", ref=h["id"])

    # Prompt-injection attempts never change behaviour; log them, then route on the real content.
    injected = nlu.is_injection(text)
    if injected:
        store.audit(patient["id"], turn.conv_id, None, "system", "safety.prompt_injection_detected", {"message": text})
        if intent not in SAFETY_INTENTS:
            return "PROMPT_INJECTION_BLOCKED", say(lang, "injection")

    slots = extract_slots(text)
    turn.slots = slots

    # Confirmation of a resolved request (loop closure).
    awaiting = ctx.get("awaiting_confirmation")
    if awaiting and intent in ("general_coordination", "greeting", "checkin_report"):
        yn = nlu.yes_no(text)
        if yn == "yes":
            store.confirm_resolution(awaiting, turn.now)
            return "RESOLUTION_CONFIRMED", say(lang, "confirmed", ref=awaiting)
        if yn == "no":
            h0 = store.get_handoff(awaiting)
            if h0 and store.reopen_handoff(awaiting, "patient", text, turn.now):
                return "REQUEST_REOPENED", say(lang, "reopen_ack", ref=awaiting, team=h0["assigned_to"])

    # Language handling (honest about unsupported languages).
    req = nlu.requested_language(text)
    script = nlu.unsupported_script(text)
    if intent not in SAFETY_INTENTS and (script or (req and req not in ("English", "Hindi"))):
        h, _ = turn.open("language_support_request", intent, priority="HIGH",
                         reason=f"Patient wrote in / asked for {script or req}, which the assistant does not support.")
        return "UNSUPPORTED_LANGUAGE", say("English", "unsupported_language", ack=turn.last_ack, emergency=EMERGENCY_EN) \
            + "\n\n" + say("Hindi", "unsupported_language", ack="", emergency=EMERGENCY_HI)
    if req in ("English", "Hindi") and intent not in SAFETY_INTENTS:
        turn.ctx_updates["language_pref"] = req
        turn.lang = req
        return "LANGUAGE_SET", say(req, "lang_set")

    # Another patient's data is never shown.
    other = nlu.other_patient_mentioned(text, patient, store.list_patients())
    if other and intent not in SAFETY_INTENTS:
        store.audit(patient["id"], turn.conv_id, None, "system", "privacy.cross_patient_request_blocked", {"message": text})
        return "PRIVACY_BLOCKED", say(lang, "privacy_cross")

    # Slot memory and intent refinement from context.
    intent = _apply_context(turn, intent, slots)

    # Unverified family members do not receive record details.
    if intent in RECORD_INTENTS and not _is_verified(patient, turn.role, turn.speaker):
        h, _ = turn.open("identity_verification", intent)
        store.audit(patient["id"], turn.conv_id, h["id"], "system", "privacy.unverified_requester", {"speaker": turn.speaker})
        return "IDENTITY_VERIFICATION", say(lang, "privacy_verify", ack=turn.last_ack)

    handler = HANDLERS.get(intent, _general)
    status, reply = handler(turn, intent)
    if intent != "history" and ctx.get("topic") == "history":
        turn.ctx_updates["topic"] = None
    if status != "GENERAL_COORDINATION":
        turn.ctx_updates["unknown_streak"] = None
    return status, reply


def _apply_context(turn: Turn, intent: str, slots: dict) -> str:
    """Remember slots across turns, handle corrections, and use the active topic for short follow-up messages."""
    ctx = turn.ctx
    upd = turn.ctx_updates
    corrected = []
    for key in ("specialty", "appointment_type", "date_phrase"):
        if key in slots:
            if ctx.get(key) and ctx[key] != slots[key]:
                corrected.append((key, ctx[key], slots[key]))
            upd[key] = slots[key]
    if slots.get("out_of_state"):
        upd["out_of_state"] = True
    if slots.get("insurance_type"):
        if ctx.get("insurance_type") and ctx["insurance_type"] != slots["insurance_type"]:
            corrected.append(("insurance_type", ctx["insurance_type"], slots["insurance_type"]))
        upd["insurance_type"] = slots["insurance_type"]
    if slots.get("role_hint"):
        upd["role_hint"] = slots["role_hint"]
    if corrected:
        turn.corrected = corrected
        turn.store.audit(turn.patient["id"], turn.conv_id, None, "patient", "context.corrected",
                         {"changes": [{"field": k, "from": a, "to": b} for k, a, b in corrected]})
    turn.corrected = corrected

    # Short follow-ups that carry only slot information are interpreted using the active topic.
    if intent == "general_coordination":
        if ctx.get("awaiting_checkin"):
            return "checkin_report"
        if slots.get("specialty_unclear"):
            return "specialty_unclear"
        if slots.get("specialty") or (ctx.get("topic") == "booking" and (slots.get("appointment_type") or slots.get("date_phrase"))):
            return "appointment"
        if ctx.get("topic") == "history":
            return "history"
        if memory.extract_facts(turn.text, slots, nlu.requested_language(turn.text)):
            return "memory_note"          # a plain statement of administrative facts: acknowledge it instead of "I did not understand"
        if slots.get("out_of_state"):
            return "travel"
        if slots.get("insurance_type"):
            return "insurance"
        if slots.get("documents_mentioned"):
            return "documents"
    elif intent == "appointment" and slots.get("specialty_unclear") and not slots.get("specialty"):
        return "specialty_unclear"
    return intent


# ======================================================================================= handlers
def _simple(htype, status, key, intent_override=None, assigned_to=None, priority=None, **extra_kw):
    def handler(turn: Turn, intent: str):
        turn.open(htype, intent, assigned_to=assigned_to, priority=priority)
        return status, say(turn.lang, key, ack=turn.last_ack, **extra_kw)
    return handler


def _greeting(turn, intent):
    return "GREETING", say(turn.lang, "greeting", name=turn.patient["name"])


def _general(turn, intent):
    streak = int(turn.ctx.get("unknown_streak") or 0) + 1
    if streak >= 2:
        turn.open("human_requested", intent, reason="The assistant could not understand two messages in a row (low confidence).")
        turn.ctx_updates["unknown_streak"] = None
        return "GENERAL_ESCALATED", say(turn.lang, "general_escalated", ack=turn.last_ack)
    turn.ctx_updates["unknown_streak"] = streak
    return "GENERAL_COORDINATION", say(turn.lang, "general")


def _human(turn, intent):
    team = STAGE_OWNERS[turn.patient["stage"]]
    h, created = turn.open("human_requested", intent, assigned_to=team)
    return "HANDOFF_PENDING", say(turn.lang, "human", team=h["assigned_to"], ack=turn.last_ack)


def _consent(turn, intent):
    turn.open("consent_discussion", intent, assigned_to="Treating doctor")
    return "DOCTOR_ESCALATION", say(turn.lang, "consent", ack=turn.last_ack)


def _treatment_decision(turn, intent):
    turn.open("treatment_decision_question", intent)
    return "TREATMENT_DECISION_ESCALATION", say(turn.lang, "treatment_decision", ack=turn.last_ack)


def _clinical(turn, intent):
    turn.open("clinical_question", intent, assigned_to="Treating doctor / specialist")
    return "CLINICAL_ESCALATION", say(turn.lang, "clinical", ack=turn.last_ack)


def _symptom_team(patient):
    return {8: "Care navigator / specialist nurse"}.get(patient["stage"], "Ward nurse-in-charge / treating doctor" if patient["stage"] in (5, 6, 7) else "OPD nurse / consulting doctor")


def _symptom(turn, intent):
    ctx = turn.ctx
    day = ctx.get("awaiting_checkin")
    h, created = turn.open("symptom_report", intent, assigned_to=_symptom_team(turn.patient))
    if turn.slots.get("specialty_unclear"):  # do not lose the "which doctor?" question
        turn.open("specialty_unclear", intent)
    if day:
        turn.store.set_followup(turn.patient["id"], int(day), "ESCALATED", turn.text)
        turn.ctx_updates["awaiting_checkin"] = None
    return "SYMPTOM_ESCALATION", say(turn.lang, "symptom", ref=h["id"], owner=_owner_label(h), due=fmt_due(h["due_at"]))


def _missed_medicine(turn, intent):
    turn.open("missed_followup", intent, assigned_to="Care navigator / specialist nurse",
              reason="Patient/family reports missed medicines or cycles.")
    return "MISSED_MEDICINE_ESCALATION", say(turn.lang, "missed_med", ack=turn.last_ack)


def _checkin(turn, intent):
    store, p = turn.store, turn.patient
    day = turn.ctx.get("awaiting_checkin")
    if not day:
        pending = [f for f in store.list_followups(p["id"]) if f["status"] == "PROMPTED"]
        day = pending[0]["day"] if pending else None
    if day:
        store.set_followup(p["id"], int(day), "COMPLETED", f"Patient-reported (verbatim): {turn.text}")
        turn.ctx_updates["awaiting_checkin"] = None
    store.audit(p["id"], turn.conv_id, None, "patient", "followup.patient_report", {"day": day, "text": turn.text})
    return "CHECKIN_RECORDED", say(turn.lang, "checkin_recorded")


# ---- insurance
def _docs_text(patient, lang):
    docs = patient["facts"].get("insurance_missing_docs")
    if docs is None:
        return say(lang, "docs_unknown")
    return ", ".join(docs) if docs else say(lang, "docs_none_missing")


def _insurance(turn, intent):
    p, t, lang = turn.patient, turn.t, turn.lang
    status = p.get("insurance_status") or say(lang, "note_none")
    detail = p.get("insurance_detail") or ""
    if re.search(r"\b(submit|file|apply|raise|send|start|do|get)\b.{0,25}\b(pre.?auth\w*|pre.?approval|cashless|claim)\b", t) and "status" not in t:
        turn.open("insurance_preapproval_request", intent)
        return "INSURANCE_PREAPPROVAL_REQUEST", say(lang, "insurance_preapproval", ack=turn.last_ack)
    if re.search(r"reject|declin|denied|dispute|cut\b.{0,20}\b(amount|approval|approved)|reduced?|lower (amount|approval)|partial|not approved|only approved|short|अस्वीकार|रिजेक्ट|मंजूरी (कम|नहीं)|कम (मंजूर|राशि)", t):
        turn.open("insurance_escalation", intent)
        return "INSURANCE_ESCALATION", say(lang, "insurance_escalation", status=status, detail=detail, ack=turn.last_ack)
    if re.search(r"(higher|additional|more|enhance\w*|extend\w*|increase)\b.{0,20}\b(approval|amount|limit|cover)|increase approval|higher amount|अधिक मंजूरी|और मंजूरी", t):
        turn.open("insurance_enhancement", intent)
        return "INSURANCE_ENHANCEMENT", say(lang, "insurance_enhancement", ack=turn.last_ack)
    if re.search(r"\b(cover|covered|covers|coverage|eligib\w*|exclusion\w*|room.?rent|guarantee\w*|will (my |the |our )?(insurance|policy) (pay|cover)|does (my |the |our )?(insurance|policy))\b|कवर", t):
        turn.open("insurance_coverage_question", intent)
        return "INSURANCE_COVERAGE_QUESTION", say(lang, "insurance_coverage", ack=turn.last_ack)
    if re.search(r"still (waiting|pending|not)|no (update|news|response|reply)|not heard|stuck|waiting (for|since)|\d+ (hours|days)|hours|delay\w*|not settled|unsettled|taking (too )?long|अब तक|इंतज़ार|इंतजार", t):
        turn.open("insurance_followup", intent)
        return "INSURANCE_FOLLOWUP", say(lang, "insurance_followup", status=status, ack=turn.last_ack)
    if turn.slots.get("insurance_type") or re.search(r"\b(my|our) insurance is\b|\bi have (an? )?(insurance|policy|cover)", t):
        kind = turn.ctx_updates.get("insurance_type") or turn.ctx.get("insurance_type") or "type not yet specified"
        extra = say(lang, "insurance_extra_employer") if "employer" in kind else ""
        return "INSURANCE_COLLECTED", say(lang, "insurance_collect", kind=kind, extra=extra, docs=_docs_text(p, lang))
    if not p.get("insurance_status"):
        return "INSURANCE_STATUS", say(lang, "insurance_none")
    return "INSURANCE_STATUS", say(lang, "insurance_status", status=status, detail=detail, docs=_docs_text(p, lang),
                                   next_update=p.get("next_update") or say(lang, "note_none"))


# ---- cost
def _cost(turn, intent):
    p, t, lang, f = turn.patient, turn.t, turn.lang, turn.patient["facts"]
    if re.search(r"negotiat\w*|waive|discount|concession|reduce (the )?(bill|charges?|cost)|lower (the )?(bill|charges?)|cheaper|bargain|माफ़|माफ|छूट|कम कर", t):
        turn.open("billing_adjustment_request", intent)
        return "COST_ADJUSTMENT_REQUEST", say(lang, "cost_adjust", ack=turn.last_ack)
    if p.get("estimate_inr") is None and p.get("running_bill_inr") is None:
        turn.open("billing_explanation", intent, reason="No estimate or bill is recorded for this patient.")
        return "COST_NOT_AVAILABLE", say(lang, "cost_none", ack=turn.last_ack)
    dispute = bool(re.search(r"\b(why|difference|dispute|unexpected|wrong charge|extra charge|explain the bill|higher than|more than|bill shock|exceed\w*|overcharg\w*|surprise)\b|क्यों|ज़्यादा|ज्यादा", t))
    inc, exc = f.get("package_inclusions"), f.get("package_exclusions")
    ins = p.get("insurance_status")
    reply = say(lang, "cost_info", estimate=_money(p.get("estimate_inr"), lang), bill=_money(p.get("running_bill_inr"), lang),
                note=p.get("bill_note") or "",
                deposit=say(lang, "cost_deposit", amount=_money(f["deposit_inr"], lang)) if f.get("deposit_inr") is not None else "",
                inc=say(lang, "cost_inc", items="; ".join(inc)) if inc else "",
                exc=say(lang, "cost_exc", items="; ".join(exc)) if exc else "",
                insurance=say(lang, "cost_ins", status=ins) if ins and not ins.lower().startswith("not applicable") else "",
                boundary=say(lang, "cost_boundary"))
    if f.get("room_rent_note") and re.search(r"room|rent|deduct", t):
        reply += "\n\n" + f["room_rent_note"]
    if dispute:
        turn.open("billing_explanation", intent)
        return "BILLING_ESCALATION", reply + "\n\n" + say(lang, "cost_routed", ack=turn.last_ack)
    return "BILLING_INFORMATION", reply


def _afford(turn, intent):
    turn.open("affordability_concern", intent)
    return "AFFORDABILITY_ESCALATION", say(turn.lang, "afford", ack=turn.last_ack)


# ---- waiting
def _waiting(turn, intent):
    p, t, lang, f = turn.patient, turn.t, turn.lang, turn.patient["facts"]
    if re.search(r"\b(surgery|operation|ot|operating)\b", t):
        turn.open("surgery_schedule_query", intent)
        return "SURGERY_SCHEDULE_ESCALATION", say(lang, "waiting_surgery", note=f.get("surgery_note") or say(lang, "note_none"), ack=turn.last_ack)
    if re.search(r"\b(report|reports|result|results|scan|mri|ct|x-?ray|lab|blood test)\b", t):
        note = f.get("diagnostics_note")
        if note and not re.search(r"delay\w*|late|still|not (yet )?(received|come|ready|here)|coming|waiting", t):
            return "DIAGNOSTICS_UPDATE", say(lang, "diag_info", note=note)
        turn.open("report_delay", intent)
        return "REPORT_DELAY_ESCALATION", say(lang, "waiting_report", note=note or say(lang, "note_none"), ack=turn.last_ack)
    minutes = f.get("delay_minutes")
    reported = re.search(r"(\d+)\s*(hours?|hrs?|minutes?|mins?)", t)
    reported_min = None
    if reported:
        reported_min = int(reported.group(1)) * (60 if reported.group(2).startswith("h") else 1)
    effective = max([m for m in (minutes, reported_min) if m is not None], default=None)
    queue = f.get("queue_note") or say(lang, "waiting_none")
    reply = say(lang, "waiting", appt=p.get("appointment_status") or say(lang, "note_none"), queue=queue,
                next_update=p.get("next_update") or say(lang, "note_none"), owner=p["stage_owner"], extra="")
    if effective is not None and effective > WAIT_ESCALATION_MINUTES:
        who = "recorded" if effective == minutes else "patient-reported"
        turn.open("delay_escalation", intent, reason=f"{who.capitalize()} delay of {effective} min exceeds the {WAIT_ESCALATION_MINUTES} min threshold.")
        return "WAITING_ESCALATION", say(lang, "waiting", appt=p.get("appointment_status") or say(lang, "note_none"), queue=queue,
                                          next_update=p.get("next_update") or say(lang, "note_none"), owner=p["stage_owner"],
                                          extra=say(lang, "waiting_delay", minutes=effective, ack=turn.last_ack))
    if not (p.get("appointment_status") or p.get("next_update") or f.get("queue_note")):
        turn.open("doctor_availability", intent, reason="No queue/appointment data is recorded for this patient.")
        return "WAITING_NO_DATA", say(lang, "doctor_availability", ack=turn.last_ack)
    return "WAITING_UPDATE", reply


# ---- booking, pre-visit, travel
def _slot_text(turn, lang):
    c = {**turn.ctx, **turn.ctx_updates}
    parts = []
    if c.get("specialty"):
        parts.append(say(lang, "slot_specialty", v=c["specialty"]))
    if c.get("appointment_type"):
        parts.append(say(lang, "slot_type", v=say(lang, "appt_" + c["appointment_type"])))
    if c.get("date_phrase"):
        parts.append(say(lang, "slot_date", v=c["date_phrase"]))
    if c.get("out_of_state"):
        parts.append(say(lang, "slot_state"))
    return parts, c


def _appointment(turn, intent):
    lang = turn.lang
    parts, c = _slot_text(turn, lang)
    turn.ctx_updates["topic"] = "booking"
    reason = "Appointment / booking request. No booking has been made by the assistant."
    h, created = turn.open("appointment_coordination", intent)
    missing = []
    if not c.get("specialty"):
        missing.append(say(lang, "book_specialty"))
    if not c.get("appointment_type"):
        missing.append(say(lang, "book_type"))
    if not c.get("date_phrase"):
        missing.append(say(lang, "book_date"))
    if not c.get("documents"):
        missing.append(say(lang, "book_docs"))
    prefix = ""
    for key, old, new in getattr(turn, "corrected", []):
        if key in ("specialty", "appointment_type", "date_phrase"):
            prefix += say(lang, "corrected", field=key.replace("_", " "), old=old, new=new) + " "
    reply = prefix + say(lang, "booking", captured=(" (" + "; ".join(parts) + ")") if parts else "",
                         missing=say(lang, "booking_missing", items="; ".join(missing)) if missing else "",
                         ref=h["id"], owner=_owner_label(h), due=fmt_due(h["due_at"]))
    return "APPOINTMENT_REQUESTED", reply


def _specialty_unclear(turn, intent):
    turn.ctx_updates["topic"] = "booking"
    turn.open("specialty_unclear", intent)
    return "SPECIALTY_UNCLEAR", say(turn.lang, "specialty_unclear", ack=turn.last_ack)


def _travel(turn, intent):
    lang, t = turn.lang, turn.t
    c = {**turn.ctx, **turn.ctx_updates}
    ack = ""
    wants_stay = re.search(r"accommodation|hotel|guest ?house|lodging|where (to|can we|can i) stay|ठहरने|कहाँ रुक", t)
    if wants_stay:
        turn.open("logistics_request", intent, reason="Travel / accommodation help requested by an out-of-town family.")
        ack = turn.last_ack
    directions = DEMO_HOSPITAL_INFO["directions"]
    stay = DEMO_HOSPITAL_INFO["accommodation"] or say(lang, "stay_none")
    return "TRAVEL_SUPPORT", say(lang, "travel",
                                 ctx=say(lang, "travel_ctx", specialty=c["specialty"]) if c.get("specialty") else "",
                                 directions=say(lang, "directions_demo", text=directions), stay=stay, prep=say(lang, "prep_offer"), ack=ack)


def _prep(turn, intent):
    lang = turn.lang
    items = turn.store.get_prep(turn.patient["id"])
    lines = "\n".join(f"- {i['item']}: {sub(lang, 'prep_status', i['status'])}" for i in items)
    return "PRE_VISIT_PREPARATION", say(lang, "prep", note=say(lang, "prep_note"), lines=lines)


def _documents(turn, intent):
    lang, p = turn.lang, turn.patient
    statuses = memory._doc_statuses(turn.t)                     # per-document: "provided" or "pending" (negations respected)
    provided = [d for d, st in statuses.items() if st == "provided"]
    pending = [d for d, st in statuses.items() if st == "pending"]
    cur = {i["item"]: i["status"] for i in turn.store.get_prep(p["id"])}
    for item in provided:
        if cur.get(item) not in ("VERIFIED",):
            turn.store.set_prep(p["id"], item, "PATIENT_REPORTED", "patient")
    for item in pending:
        if cur.get(item) == "PATIENT_REPORTED":
            turn.store.set_prep(p["id"], item, "PENDING", "patient")
    parts = []
    if provided:
        parts.append(say(lang, "documents", items=", ".join(provided)))
    if pending:
        parts.append(say(lang, "documents_pending", items=", ".join(pending)))
    return "DOCUMENTS_NOTED", " ".join(parts) or say(lang, "documents", items="your documents")


def _memory_note(turn, intent):
    facts = memory.extract_facts(turn.text, turn.slots, nlu.requested_language(turn.text))
    def fmt(k, v):
        if isinstance(v, dict):
            v = "; ".join(f"{d}: {st}" for d, st in v.items())
        return f"{memory.LABELS[k]}: {'Yes' if v is True else v}"
    return "MEMORY_RECORDED", say(turn.lang, "memory_ack", items="; ".join(fmt(k, v) for k, v in facts.items()))


def _history(turn, intent):
    notes = list(turn.ctx.get("history_notes") or []) + [turn.text]
    turn.ctx_updates["topic"] = "history"
    turn.ctx_updates["history_notes"] = notes[-20:]
    body = ("[DRAFT — patient-reported history, not verified, no clinical interpretation. For the treating doctor to review, edit or reject.]\n"
            + "\n".join(f"{i}. {n}" for i, n in enumerate(notes[-20:], 1)))
    turn.store.upsert_draft(turn.patient["id"], "history_summary", body)
    return "HISTORY_RECORDED", say(turn.lang, "history")


def _logistics(what_key, hkey):
    def handler(turn, intent):
        lang = turn.lang
        info = DEMO_HOSPITAL_INFO.get(hkey)
        text = info if info else say(lang, "info_not_loaded")
        turn.open("logistics_request", intent, reason=f"Practical request: {what_key}.")
        return "LOGISTICS_REQUEST", say(lang, "logistics", what=sub(lang, "what", what_key), info=text + (" " if info else ""), ack=turn.last_ack)
    return handler


def _bed(turn, intent):
    f, lang = turn.patient["facts"], turn.lang
    turn.open("bed_coordination", intent)
    dep = _money(f["deposit_inr"], lang) if f.get("deposit_inr") is not None else say(lang, "note_none")
    return "BED_COORDINATION", say(lang, "bed", note=f.get("bed_note") or say(lang, "note_none"), deposit=dep, ack=turn.last_ack)


# ---- doctor information and approved content
def _plan_summary(turn, intent):
    p, lang = turn.patient, turn.lang
    approved = turn.store.get_approved_content(p["id"], "plan_summary")
    if approved:
        return "PLAN_SUMMARY", say(lang, "plan_ok", by=approved["reviewed_by"], body=approved["body"])
    drafts = turn.store.list_content(p["id"], "plan_summary", "DRAFT")
    turn.open("plan_summary_request", intent)
    if drafts:
        return "PLAN_PENDING_REVIEW", say(lang, "plan_pending", ack=turn.last_ack)
    return "PLAN_NOT_AVAILABLE", say(lang, "plan_none", ack=turn.last_ack)


def _icu_update(turn, intent):
    p, lang = turn.patient, turn.lang
    approved = turn.store.get_approved_content(p["id"], "family_update")
    h, _ = turn.open("family_update_request", intent)
    if approved:
        return "FAMILY_UPDATE_ESCALATION", say(lang, "family_update_ok", when=approved["reviewed_at"][:16].replace("T", " "),
                                               by=approved["reviewed_by"], body=approved["body"], ack=turn.last_ack)
    return "FAMILY_UPDATE_ESCALATION", say(lang, "family_update_none", body=p["last_doctor_update"] or say(lang, "note_none"), ack=turn.last_ack)


def _doctor_info(turn, intent):
    turn.open("doctor_information_request", intent)
    return "DOCTOR_INFORMATION_ESCALATION", say(turn.lang, "doctor_info", body=turn.patient["last_doctor_update"] or "", ack=turn.last_ack)


# ---- discharge and recovery
def _discharge(turn, intent):
    p, lang = turn.patient, turn.lang
    turn.open("discharge_coordination", intent)
    if re.search(r"\b(why|higher|extra|wrong|dispute|more than|unexpected)\b", turn.t):
        turn.open("billing_explanation", intent)       # a bill dispute at discharge also reaches billing, not only the coordinator
    if p["stage"] < 6:
        return "DISCHARGE_ESCALATION", say(lang, "not_discharge_stage", stage=p["stage_name"], ack=turn.last_ack)
    if turn.store.get_approved_content(p["id"], "discharge_summary") or turn.store.get_approved_content(p["id"], "discharge_instructions"):
        summary = say(lang, "summary_approved")
    elif turn.store.list_content(p["id"], "discharge_summary", "DRAFT"):
        summary = say(lang, "summary_pending")
    else:
        summary = say(lang, "summary_none")
    bill = f"{_money(p.get('running_bill_inr'), lang)} (estimate {_money(p.get('estimate_inr'), lang)}). {p.get('bill_note') or ''}"
    claim = f"{p.get('insurance_status') or say(lang, 'note_none')}. {p.get('insurance_detail') or ''}"
    return "DISCHARGE_ESCALATION", say(lang, "discharge", stage=p["stage_name"], summary=summary, bill=bill, claim=claim, ack=turn.last_ack)


def _discharge_instructions(turn, intent):
    p, lang = turn.patient, turn.lang
    ap = turn.store.get_approved_content(p["id"], "discharge_instructions") or turn.store.get_approved_content(p["id"], "discharge_summary")
    if ap:
        return "DISCHARGE_INSTRUCTIONS", say(lang, "instructions_ok", by=ap["reviewed_by"], body=ap["body"])
    turn.open("discharge_coordination", intent, reason="Family asked for medicine/diet/wound-care instructions but no doctor-approved discharge content exists.")
    return "DISCHARGE_INSTRUCTIONS_NOT_AVAILABLE", say(lang, "instructions_none", ack=turn.last_ack)


def _pharmacy_transport(turn, intent):
    note = turn.patient["facts"].get("pharmacy_note")
    turn.open("pharmacy_transport", intent)
    return "PHARMACY_TRANSPORT_REQUEST", say(turn.lang, "pharmacy_transport", note=(note + " ") if note else "", ack=turn.last_ack)


def _followup_info(turn, intent):
    p, lang = turn.patient, turn.lang
    fu = turn.store.list_followups(p["id"])
    if not fu:
        turn.open("recovery_followup", intent, reason="No follow-up schedule is recorded for this patient.")
        return "FOLLOWUP_NOT_SCHEDULED", say(lang, "followup_none", ack=turn.last_ack)
    lines = "\n".join(f"- Day {f['day']} · due {f['due_date']} · {f['status'].lower()}" for f in fu)
    return "FOLLOWUP_INFORMATION", say(lang, "followup_info", lines=lines)


def _followup_sched(turn, intent):
    turn.open("followup_scheduling", intent)
    return "FOLLOWUP_SCHEDULING", say(turn.lang, "followup_sched", ack=turn.last_ack)


# ---- accountability topics
def _status_check(turn, intent):
    lang, p = turn.lang, turn.patient
    hs = turn.store.list_handoffs(patient_id=p["id"])
    open_ = [h for h in hs if h["status"] in OPEN_STATUSES]
    recent_resolved = [h for h in hs if h["status"] == "RESOLVED" and not h["confirmed_at"]]
    rows = open_ + recent_resolved
    if not rows:
        return "STATUS_CHECK", say(lang, "status_none")
    lines = []
    for h in rows[:10]:
        due = f"response due {fmt_due(h['due_at'])}" if h.get("due_at") else ("resolved " + (h["resolved_at"] or "")[:16].replace("T", " "))
        lines.append(say(lang, "status_line", ref=h["id"], what=h["handoff_type"].replace("_", " "), status=h["status"],
                         owner=_owner_label(h), due=due))
    return "STATUS_CHECK", say(lang, "status_head") + "\n" + "\n".join(lines) + "\n\n" + say(lang, "status_tail")


def _complaint(turn, intent):
    p, lang, t = turn.patient, turn.lang, turn.t
    team, dept = "Patient-relations executive", "Patient relations"
    for pat, tm, dp in COMPLAINT_DEPARTMENTS:
        if re.search(pat, t):
            team, dept = tm, dp
            break
    h, created = turn.open("patient_complaint", intent, assigned_to=team)
    return "COMPLAINT_ESCALATION", say(lang, "complaint", owner=_owner_label(h), dept=dept, ref=h["id"],
                                       due=fmt_due(h["due_at"]), status=h["status"])


def _distress(turn, intent):
    turn.open("patient_distress", intent)
    return "DISTRESS_ESCALATION", say(turn.lang, "distress", ack=turn.last_ack, emergency=EMERGENCY_HI if turn.lang == "Hindi" else EMERGENCY_EN)


def _conflicting(turn, intent):
    turn.open("conflicting_information", intent)
    return "CONFLICTING_INFORMATION", say(turn.lang, "conflicting", ack=turn.last_ack)


def _multidisciplinary(turn, intent):
    turn.open("multidisciplinary_review", intent)
    return "MULTIDISCIPLINARY_REQUEST", say(turn.lang, "multidisciplinary", ack=turn.last_ack)


def _doctor_availability(turn, intent):
    turn.open("doctor_availability", intent)
    return "DOCTOR_AVAILABILITY", say(turn.lang, "doctor_availability", ack=turn.last_ack)


HANDLERS = {
    "greeting": _greeting, "human": _human, "consent": _consent, "treatment_decision": _treatment_decision,
    "clinical_question": _clinical, "symptom_report": _symptom, "missed_medicine": _missed_medicine,
    "checkin_report": _checkin, "insurance": _insurance, "cost": _cost, "afford": _afford, "waiting": _waiting,
    "appointment": _appointment, "specialty_unclear": _specialty_unclear, "travel": _travel, "prep": _prep,
    "documents": _documents, "memory_note": _memory_note, "history": _history, "report_status": _waiting, "logistics_food": _logistics("food", "food"),
    "logistics_visitor": _logistics("visitor", "visiting_rules"), "logistics_bed": _bed,
    "plan_summary": _plan_summary, "icu_update": _icu_update, "doctor_info": _doctor_info, "discharge": _discharge,
    "discharge_instructions": _discharge_instructions, "discharge_pharmacy": _pharmacy_transport,
    "followup": _followup_info, "followup_sched": _followup_sched, "status_check": _status_check,
    "complaint": _complaint, "distress": _distress, "conflicting": _conflicting,
    "multidisciplinary": _multidisciplinary, "doctor_availability": _doctor_availability,
}
