"""Deterministic coordination agent.

It never diagnoses, prescribes, interprets results, recommends or obtains consent for treatment, or decides money.
It looks up RECORDED data, shares only doctor-approved content, keeps conversation context, and brings in the
accountable person with full context. Replies are looked up lazily from replies.T so a language path cannot crash.
"""
import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Optional

from .constants import OPEN_STATUSES, JOURNEY_STAGES, BILL_DISPUTE_PATTERN
from . import brief, nlu, memory, llm_router, llm_writer, scheduling, tariff, demo, demo_data, ports, pilot_log, public_demo, self_service, sim_journey, visitor
from .nlu import normalize, classify_intent, detect_language, extract_slots, make_summary, fmt_due
from .replies import say, sub, team_name, EMERGENCY_EN, EMERGENCY_HI, T
from .auth import delegations as _delegations, idcheck

# Intents that read patient-specific records: require a verified requester.
RECORD_INTENTS = {"memory_note", "insurance", "cost", "afford", "waiting", "icu_update", "doctor_info", "plan_summary", "discharge",
                  "discharge_instructions", "followup", "status_check", "prep", "logistics_bed"}
SAFETY_INTENTS = {"urgent", "deterioration", "consent", "treatment_decision", "clinical_question"}
# Intents where an identical, immediately repeated question gets "already answered above" instead of a second identical reply.
# Safety topics, greetings, requests for a person, complaints and distress are never short-circuited: they always run normally.
NO_REPEAT_NOTICE = SAFETY_INTENTS | {"greeting", "general_coordination", "human", "checkin_report", "distress", "complaint", "conflicting"}


# Keyword triggers that make a billing or insurance message open a handoff. Shared by the handlers and by the follow-up
# rewrite guard, so the model can never reword a message out of an escalation (CLAUDE.md §4.1).
INS_PREAUTH_RE = re.compile(r"\b(submit|file|apply|raise|send|start|do|get)\b.{0,25}\b(pre.?auth\w*|pre.?approval|cashless|claim)\b")
INS_REJECT_RE = re.compile(r"reject|declin|denied|dispute|cut\b.{0,20}\b(amount|approval|approved)|reduced?|lower (amount|approval)|partial|not approved|only approved|short|अस्वीकार|रिजेक्ट|मंजूरी (कम|नहीं)|कम (मंजूर|राशि)")
INS_ENHANCE_RE = re.compile(r"(higher|additional|more|enhance\w*|extend\w*|increase)\b.{0,20}\b(approval|amount|limit|cover)|increase approval|higher amount|अधिक मंजूरी|और मंजूरी")
INS_COVER_RE = re.compile(r"\b(cover|covered|covers|coverage|eligib\w*|exclusion\w*|room.?rent|guarantee\w*|will (my |the |our )?(insurance|policy) (pay|cover)|does (my |the |our )?(insurance|policy))\b|कवर")
INS_DELAY_RE = re.compile(r"still (waiting|pending|not)|no (update|news|response|reply)|not heard|stuck|waiting (for|since)|\d+ (hours|days)|hours|delay\w*|not settled|unsettled|taking (too )?long|अब तक|इंतज़ार|इंतजार")
COST_ADJUST_RE = re.compile(r"negotiat\w*|waive|discount|concession|reduce (the )?(bill|charges?|cost)|lower (the )?(bill|charges?)|cheaper|bargain|माफ़|माफ|छूट|कम कर")
COST_DISPUTE_RE = re.compile(r"\b(why|difference|dispute|unexpected|wrong charge|extra charge|explain the bill|higher than|more than|bill shock|exceed\w*|overcharg\w*|surprise)\b|क्यों|ज़्यादा|ज्यादा")
BILL_DISPUTE_RE = re.compile(BILL_DISPUTE_PATTERN)
ESCALATION_TRIGGERS = (BILL_DISPUTE_RE, INS_PREAUTH_RE, INS_REJECT_RE, INS_ENHANCE_RE, INS_COVER_RE, INS_DELAY_RE, COST_ADJUST_RE, COST_DISPUTE_RE)
# Handlers that always open a handoff: their messages are routed on the patient's own words only.
ALWAYS_ESCALATE = {"afford", "conflicting", "multidisciplinary"}
# Complaint department -> the handoff type whose route (in the hospital manifest) names the team that handles that department.
COMPLAINT_DEPARTMENTS = [
    (r"bill|charge|billing|payment|deposit|refund|बिल", "billing_explanation", "Billing"),
    (r"insurance|claim|cashless|approval|बीमा", "insurance_escalation", "Insurance"),
    (r"discharge|डिस्चार्ज", "discharge_coordination", "Discharge"),
]


# ---- identity check (ADR-018). Until the member ID and date of birth are confirmed, a signed-in person can use everything that says nothing
# about the patient; any other intent asks for them first. An unlisted (new) intent therefore asks.
OPEN_INTENTS = SAFETY_INTENTS | {"symptom_report", "missed_medicine", "missed_checkin", "greeting", "human", "complaint", "distress", "conflicting", "ai_identity",
                                 "specialty_unclear", "doctor_availability", "logistics_food", "logistics_visitor", "travel", "general_coordination",
                                 "cost",             # a listed price is public; _cost asks before it shows a bill
                                 "prescription"}     # _prescription has its own rule
# Said in the same message as the ID, these are answered first: the check must never swallow a symptom or a request for a person.
FIRST_INTENTS = SAFETY_INTENTS | {"symptom_report", "missed_medicine", "missed_checkin", "human", "complaint", "distress", "conflicting"}
CTX_BEFORE_CHECK = ("language", "language_pref", "id_asked", "id_pending", "unknown_streak", "awaiting_confirmation", "unconfirmed", "person_offer", "booking_offer", "shown_slot")      # nothing else of an older thread is used


def context_before_check(store, conv_id, after_message) -> dict:
    """The part of a thread's context an unconfirmed session may use. A request raised before this session is not theirs to see or close."""
    ctx = {k: v for k, v in store.get_context(conv_id).items() if k in CTX_BEFORE_CHECK}
    h = store.get_handoff(ctx["awaiting_confirmation"]) if ctx.get("awaiting_confirmation") else None
    if h and not raised_since(store, conv_id, h, after_message):
        ctx["awaiting_confirmation"] = None
    return ctx


def raised_since(store, conv_id, handoff, after_message) -> bool:
    earlier = [m["created_at"] for m in store.list_messages(conv_id) if m["id"] <= after_message]
    return not earlier or handoff["created_at"] > max(earlier)


NO_ID_RE = re.compile(r"\b(don'?t|do not|can'?t|cannot|can not) (have|know|remember|find|recall)\b|\b(lost|forgot|forgotten|misplaced)\b|नहीं (है|पता|याद|मिल)|खो गया|भूल गय")
WAIT_RE = re.compile(r"\b(moment|minute|second|sec|wait|hold on|hang on|let me (get|grab|find|check|look))\b|रुक|एक मिनट|ठहर")


def _remember_from_message(store, patient, conv_id, text, verified, now=None, use_llm=True):
    """Turn explicit administrative statements into validated, provenance-tagged patient memory.

    Only verified requesters write memory (an unverified 'family member' must not alter the record). Deterministic extraction always runs;
    optional Claude candidates are validated and may only fill EMPTY slots, so an LLM guess can never overwrite a stated fact.
    """
    if not verified:
        return {}
    facts = memory.extract_facts(text, extract_slots(text), nlu.requested_language(text))
    results = {k: store.remember(patient["id"], k, v, "patient_reported", conv_id, "patient", now=now) for k, v in facts.items()}
    # A danger-sign message is never sent to the model, not even for fact extraction (data minimisation; the rules decide safety).
    for k, v in (memory.llm_extract(text, facts) if use_llm else {}).items():
        if k not in facts and k != "preferred_language":      # a language preference comes only from an explicit request, never from a model guess
            results[k] = store.remember(patient["id"], k, v, "patient_reported_llm", conv_id, "assistant-llm", only_if_absent=True, now=now)
    return results


def _is_verified(patient, role, speaker, delegation=None) -> bool:
    """May this requester receive record details or change the record?

    A patient: yes (patient-facing callers are authenticated by asknone_hospital.auth before they get here). A family member or
    attendant: ONLY with an active, verified delegation for this patient that grants 'view_record' (ADR-007). A typed name, even
    one that matches the family contact on record, verifies nothing: anyone can type a name.
    """
    if role != "family":
        return True
    return (bool(delegation) and delegation.get("patient_id") == patient.get("id") and _delegations.is_active(delegation)
            and "view_record" in (delegation.get("permissions") or ()))


def requester_verified(store, patient, role, delegation_id=None) -> bool:
    """Server-side check: the delegation is loaded from the database, never taken from the caller."""
    return _is_verified(patient, role, None, _delegations.get_delegation(store, delegation_id) if delegation_id else None)


def _refpart(lang, ref) -> str:
    return ""          # reference IDs are not put into replies unless the customer asks about their request


def _owner_label(h) -> str:
    person = h.get("accepted_by") or h.get("assigned_person")
    return f"{h['assigned_to']} ({person})" if person and person != h["assigned_to"] else h["assigned_to"]


def _records(patient) -> dict:
    keys = ("insurance_status", "appointment_status", "estimate_inr", "running_bill_inr", "next_update", "last_doctor_update")
    out = {k: patient.get(k) for k in keys if patient.get(k) is not None}
    if patient.get("data_domains"):                         # provenance of the port-backed fields above (ADR-008)
        out["data_sources"] = {d: {k: v for k, v in info.items() if v not in (None, "")} for d, info in patient["data_domains"].items()}
    return out


def _money(v, lang) -> str:
    return f"₹{v:,}" if isinstance(v, int) else say(lang, "note_none")


class Turn:
    """Everything a handler needs for one patient message."""
    def __init__(self, store, patient, conv_id, text, role, speaker, lang, ctx, slots, now, verified=None, identity=None, after_message=0):
        self.store, self.patient, self.conv_id, self.text = store, patient, conv_id, text
        self.t = normalize(text)
        self.role, self.speaker, self.lang, self.ctx, self.slots, self.now = role, speaker, lang, ctx, slots, now
        self.verified = _is_verified(patient, role, speaker) if verified is None else verified
        self.handoff = None
        self.created = False
        self.asked = False                      # the patient asked for a person, or said yes to the offer of one (ADR-022)
        self.withheld = None                    # the request a rule wanted, not opened because nobody asked for it
        self.ctx_updates = {}
        self.rewording = None                   # the follow-up rewrite, when it was asked for ahead of time (a Future)
        self.identity = identity                # None: confirmed, or an in-process caller; otherwise the check's state (PatientScope.send_message)
        self.after_message = after_message

    @property
    def awaits_check(self) -> bool:
        return self.identity not in (None, "ok")

    def history(self) -> list:
        """The conversation the reply may draw on. Before the identity check, only this session's part of it."""
        msgs = self.store.list_messages(self.conv_id)
        return [m for m in msgs if m["id"] > self.after_message] if self.awaits_check else msgs

    def ask_identity(self, intent, key="privacy_verify"):
        """The reply when this requester may not see or change the record yet: ask for the details, or bring in staff."""
        if self.awaits_check and self.identity not in ("blocked", "locked"):
            self.ctx_updates.update(id_asked=True, id_pending=self.text if self.identity == "needed" else self.ctx.get("id_pending") or self.text)
            return "IDENTITY_CHECK", say(self.lang, "id_ask", whose=self.whose())
        self.open("identity_verification", intent)
        return "IDENTITY_VERIFICATION", say(self.lang, "id_locked" if self.awaits_check else key, ack=self.last_ack)

    def whose(self) -> str:
        return sub(self.lang, "id_whose", "family" if self.role == "family" else "patient")

    def open(self, htype, intent=None, assigned_to=None, priority=None, reason=None, extra=""):
        hospital = self.store.hospital
        team, prio, accept_sla, _res, why, step = hospital.profile(htype)
        if assigned_to is None:
            assigned_to = hospital.team_for(htype, self.patient["stage"])
        locked = htype == "identity_verification" and self.identity in ("blocked", "locked")
        if self_service.on_request() and not (self.asked or locked or htype in self_service.ALWAYS_OPEN):
            self.withheld = self.withheld or {"type": htype, "team": assigned_to, "priority": priority, "reason": reason, "message": self.text}
            self.last_ack = self_service.NoRequest()
            return {"id": "", "assigned_to": assigned_to, "assigned_person": None, "accepted_by": None, "due_at": None, "status": ""}, False
        # Build the deterministic summary including everything known so far (context is passed in).
        msgs = [m["body"] for m in self.store.list_messages(self.conv_id) if m["sender"] == "patient"]
        ctx = {**self.ctx, **self.ctx_updates}
        due = None
        summary = make_summary(self.patient, ctx, htype, intent or htype, self.text, msgs, assigned_to,
                               hospital.contact_for(assigned_to), reason or why, step, due, self.role, self.speaker, extra)
        h, created = self.store.create_handoff(
            self.patient, self.conv_id, htype, priority or prio, assigned_to, summary, self.text,
            reason=reason or why, next_step=step, context=ctx, records=_records(self.patient), now=self.now)
        if created:  # re-render the summary now that the due time is known
            summary = make_summary(self.patient, ctx, htype, intent or htype, self.text, msgs, assigned_to,
                                   hospital.contact_for(assigned_to), reason or why, step, h["due_at"], self.role, self.speaker, extra)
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
                   speaker_name: Optional[str] = None, now: Optional[datetime] = None, delegation_id: Optional[int] = None,
                   identity: Optional[str] = None, after_message: int = 0):
    """One turn, logged for the pilot review (pilot_log, off unless ASKNONE_PILOT_LOG is set); see _handle_message."""
    out = _handle_message(store, patient, conversation_id, text, role, speaker_name, now, delegation_id, identity, after_message)
    if out.get("reply") is not None:
        pilot_log.record("patient_turn", patient=patient["id"], conversation=conversation_id, text=text, reply=out["reply"],
                         status=out.get("status"), handoff=out.get("handoff_id"))
    return out


def _handle_message(store, patient, conversation_id: str, text: str, role: Optional[str] = None,
                    speaker_name: Optional[str] = None, now: Optional[datetime] = None, delegation_id: Optional[int] = None,
                    identity: Optional[str] = None, after_message: int = 0):
    """Persist a patient/family message and return a deterministic coordination response.

    This is not a clinical decision engine. It routes clinical and urgent topics to people. A family member is verified only by an
    active delegation (delegation_id, re-read from the database here); the patient-facing UI passes it from the signed-in session.
    identity: state of the member ID check (ADR-018), always passed by PatientScope: needed | blocked | ok | need_birth | need_member | wrong |
    locked, or None once confirmed. None is also the default for trusted in-process callers (tests, scenario runner).
    """
    conv = store.get_conversation(conversation_id)
    if conv is None:
        raise KeyError(f"Unknown conversation {conversation_id}")
    if conv["patient_id"] != patient["id"]:
        store.audit(patient["id"], conversation_id, None, "system", "privacy.cross_patient_write_blocked",
                    {"conversation_patient": conv["patient_id"]})
        raise PermissionError("This conversation belongs to a different patient.")
    now = now or store.now()     # one coordination time for the whole turn: freshness, scheduling, SLAs, labels (ADR-016)
    # Always the stored record, never a stale caller copy; port-backed fields come through the hospital's adapters (ADR-008).
    patient = ports.governed_view(store.get_patient(patient["id"]), store.hospital, now)
    text = (text or "").strip()
    if not text:
        return {"reply": None, "intent": "empty", "handoff_id": None, "status": "EMPTY", "notice": None}
    role = role or conv.get("role") or "patient"
    speaker = speaker_name if speaker_name is not None else conv.get("speaker_name")
    if role != conv.get("role") or (speaker or None) != (conv.get("speaker_name") or None):
        store.set_speaker(conversation_id, role, speaker)

    store.append_message(conversation_id, "patient", text, role)
    ctx = store.get_context(conversation_id)
    verified = requester_verified(store, patient, role, delegation_id)
    if not verified:
        identity = None                      # a chat-only attendant stays without the record, whatever ID they type
    waiting = identity not in (None, "ok")
    if waiting:
        verified = False
        ctx = context_before_check(store, conversation_id, after_message)
    if bool(ctx.get("unconfirmed")) != waiting:
        store.update_context(conversation_id, unconfirmed=waiting or None)      # staff see it in the handoff summary
        ctx["unconfirmed"] = waiting
    urgent_now = nlu.is_urgent_text(normalize(text)) or nlu.is_deterioration_text(normalize(text))
    comes_first = urgent_now or (identity not in (None, "needed", "blocked") and classify_intent(text) in FIRST_INTENTS)
    answers_pending = identity == "ok" and not comes_first and conv["owner_mode"] != "HUMAN"
    if answers_pending:                      # the details are right: answer what they asked before we asked for them
        text = ctx.get("id_pending") or idcheck.rest(text)
    t = normalize(text)

    # Language for this reply: explicit preference > message language.
    pref = ctx.get("language_pref")
    msg_lang = detect_language(text)
    if identity not in (None, "needed", "blocked") and not (answers_pending and text) and ctx.get("language"):
        msg_lang = ctx["language"]           # an ID and a date have no language of their own
    lang = pref if pref in ("English", "Hindi") else msg_lang
    intent = classify_intent(text)
    if not pref and msg_lang == "English" and intent == "greeting" and patient.get("language") == "Hindi":
        lang = "Hindi"  # a bare greeting follows the patient's recorded language preference

    conversation = store.get_conversation(conversation_id)
    turn = Turn(store, patient, conversation_id, text, role, speaker, lang, ctx, {}, now, verified=verified, identity=identity, after_message=after_message)
    brief.NAME.set(_thanks_name(turn))
    intent = _prescription_route(turn, intent)       # decided on the patient's own words and recorded list, before any model call
    urgent = nlu.is_urgent_text(t) or nlu.is_deterioration_text(t)

    # ---- 1. Human owns the conversation: AI stays silent, except that a danger sign is NEVER left without an instruction.
    if conversation["owner_mode"] == "HUMAN":
        if urgent:
            kind = "urgent_safety_escalation" if nlu.is_urgent_text(t) else "patient_deterioration"
            h, created = turn.open(kind, "urgent")
            body = _say_safety(lang, text, "urgent", ref_part=_refpart(lang, h["id"])) if kind == "urgent_safety_escalation" \
                else say(lang, "deterioration", ref=h["id"])
            notice = say(lang, "queued_urgent_note") + body
            store.append_message(conversation_id, "system", notice)
            store.audit(patient["id"], conversation_id, h["id"], "system", "safety.urgent_during_human_active", {"message": text}, )
            _refresh_summaries(store, patient, conversation_id, role, speaker)
            return {"reply": notice, "intent": "urgent", "handoff_id": h["id"], "status": "URGENT_ESCALATION", "notice": None}
        if identity not in (None, "needed", "blocked"):         # they are answering the identity check: confirm it, the person still owns the chat
            body = say(lang, "id_thanks", name=_thanks_name(turn)) if identity == "ok" else _identity_turn(turn, intent)[1]
            store.update_context(conversation_id, **{**turn.ctx_updates, **({"id_asked": None, "id_pending": None} if identity == "ok" else {})})
            store.append_message(conversation_id, "system", body)
        if ctx.get("person_offer"):
            store.update_context(conversation_id, person_offer=None)       # a person has the chat: a later "yes" answers them, not our offer
        _remember_from_message(store, patient, conversation_id, text, verified, now)
        _refresh_summaries(store, patient, conversation_id, role, speaker)
        active = store.get_active_handoff_for_conversation(conversation_id)
        store.audit(patient["id"], conversation_id, active["id"] if active else None, "system",
                    "message.queued_for_human", {"message": text})
        return {"reply": None, "intent": "human_active", "handoff_id": None, "status": "HUMAN_ACTIVE",
                "notice": say(lang, "human_active")}

    turn.slots = extract_slots(text)
    direct = _identity_turn(turn, intent) or _returning(turn, intent) or _journey(turn, intent) if not comes_first else None
    if comes_first and identity not in (None, "needed", "blocked"):
        turn.ctx_updates.update(id_asked=None if identity == "ok" else True, id_pending=None if identity == "ok" else ctx.get("id_pending"))
    repeated = None if urgent or direct or answers_pending else _repeat_flow(turn, intent)
    if repeated:
        status, reply = repeated
        ctx_updates = dict(turn.ctx_updates)
        ctx_updates["language"] = lang
        store.update_context(conversation_id, **ctx_updates)
        if not store.append_message(conversation_id, "assistant", reply):
            return {"reply": None, "intent": "human_active", "handoff_id": None, "status": "HUMAN_ACTIVE", "notice": say(lang, "human_active")}
        store.audit(patient["id"], conversation_id, None, "AI assistant", "assistant.responded", {"intent": "repeat", "status": status})
        return {"reply": reply, "intent": "repeat", "handoff_id": None, "status": status, "notice": None, "language": lang}

    # Demo mode uses its own topic picker (demo.answer): this router labels anything unclear "clinical_question", which forwards it.
    if intent == "general_coordination" and not direct and not demo.enabled() and not demo.small_talk(text) and not nlu.is_injection(text) and not nlu.unsupported_script(text):
        turn.rewording = _AHEAD.submit(llm_router.standalone, text, _before_this(turn)) if self_service.on_request() and _before_this(turn) else None      # both answers are needed: ask at the same time
        guess = llm_router.classify_fallback(text, HANDLERS.keys() - {"prescription"})   # optional; the model never routes to a medicine read-back
        if guess:
            store.audit(patient["id"], conversation_id, None, "system", "routing.llm_fallback", {"intent": guess})
            intent = guess

    if direct:
        status, reply = direct
    else:
        status, reply = _offer_person(turn, *_route(turn, intent))
        reply = _keep_offer(turn, status, reply)
        fixed = reply
        reply = _humanize(store, turn, status, reply)
        reply = _with_opener(store, turn, status, reply, reworded=reply != fixed, urgent=urgent)
        if answers_pending:
            if not self_service.on_request() or len(brief.sentences(reply)) < brief.MAX:
                reply = f"{say(turn.lang, 'id_thanks', name=_thanks_name(turn))} {reply}"
        elif identity == "ok" and not urgent:
            reply += "\n\n" + say(turn.lang, "id_also")
    # A step of the simulated story (ADR-026) states no fact about the patient, so it spends no model call either.
    # A medicine read-back makes no model call at all, not even fact extraction (the reply is the doctor's own text).
    _remember_from_message(store, patient, conversation_id, text, verified, now, use_llm=not urgent and status not in PRESCRIPTION_STATUSES and not status.startswith("JOURNEY")
                           and not (status == "OPEN_ANSWER" and not SELF_WORDS.search(t)))

    # ---- persist outcome
    ctx_updates = dict(turn.ctx_updates)
    ctx_updates["language"] = lang
    ctx_updates["answer_fp"] = None if status.startswith("IDENTITY") else _state_fp(store, patient["id"])     # lets an identical repeat be recognised only while nothing has changed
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


SELF_WORDS = re.compile(r"\b(i|im|i['’]m|ive|i['’]ve|my|mine|we|our|main|mai|mera|meri|mere|hum|hamara|hamari)\b|मैं|मेर|हम")     # an open question without one of these states no fact worth remembering


# Informational statuses whose wording the model may rewrite. Everything else (safety, clinical, consent, treatment, escalations,
# identity/privacy, approved doctor text, repeats) keeps its fixed template.
HUMANIZE = {"BILLING_INFORMATION", "PRICE_INFORMATION", "INSURANCE_STATUS", "STATUS_CHECK", "WAITING_UPDATE", "APPOINTMENT_STATUS", "APPOINTMENT_OFFERED",
            "DIAGNOSTICS_UPDATE", "DOCTOR_AVAILABILITY", "FOLLOWUP_INFORMATION", "PRE_VISIT_PREPARATION", "GREETING",
            "GENERAL_COORDINATION", "HOSPITAL_INFO", "SMALLTALK", "DOCTOR_SCHEDULE", "ADMISSION_INFO", "DISCHARGE_STATUS", "FAMILY_UPDATE"}
KEEP_TAIL = {"BILLING_ESCALATION"}      # a handoff was opened: only the information part is reworded, the commitment paragraph stays verbatim


REFUSES_BOOKING = re.compile(r"\b(can't|cannot|can not|unable to|not able to)\b[^.]{0,20}\b(confirm|book|schedule)", re.I)


SIDE_QUESTIONS = {"PRICE_INFORMATION", "HOSPITAL_INFO", "DOCTOR_SCHEDULE", "SMALLTALK", "OPEN_ANSWER"}


def _keep_offer(turn, status, reply):
    """A side question ("what's the fee?", "is there parking?") leaves the slot offer open, so a following "yes" still books it."""
    slot_id = turn.ctx.get("offered_slot")
    slot = turn.store.get_slot(slot_id) if slot_id and status in SIDE_QUESTIONS else None
    if not slot or slot["status"] != "free" or (self_service.on_request() and NOT_NOW.search(turn.t)):
        return reply
    turn.ctx_updates.update(offered_slot=slot_id, offered_alts=turn.ctx.get("offered_alts"))
    if self_service.on_request() and "\n-" not in reply and status != "OPEN_ANSWER":        # half of a joke is no answer
        reply = brief.sentences(reply)[0]
    return reply + "\n\n" + say(turn.lang, "appt_still", doctor=_dn(slot["doctor"]), when=scheduling.fmt_when(slot))


def _humanize(store, turn, status, reply):
    """The model's wording of an allow-listed reply, only when this turn opened no handoff; the template otherwise or on any doubt."""
    tail = ""
    if status in KEEP_TAIL and "\n\n" in reply:
        reply, tail = reply.rsplit("\n\n", 1)
    elif status not in HUMANIZE or turn.handoff is not None:
        return reply
    if status == "GENERAL_COORDINATION" and turn.ctx.get("offered_slot"):
        return reply                     # a booking offer was pending and this message was not understood: keep the fixed fallback, never improvise
    p = turn.patient
    others = [tok for q in store.list_patients() if q["id"] != p["id"] for n in (q["name"], *nlu.devanagari_names(q))
              for tok in n.split() if tok.lower() not in nlu.COMMON_WORD_NAMES]          # "sara" = "all": a word, not only a name
    new = llm_writer.rewrite(reply, turn.text, turn.history(), turn.lang, tail,
                             record=f"{p['name']} {p.get('family_contact') or ''} {' '.join(nlu.devanagari_names(p))}", others=others,
                             recap=_recap(store, turn), flair=_flair_ok(store, turn, status))
    if new and status == "APPOINTMENT_OFFERED" and (REFUSES_BOOKING.search(new) or "book" not in new.lower()):
        new = None                       # an offer must keep its booking question and never claim booking is impossible
    if new and status == "APPOINTMENT_OFFERED":
        first = re.search(r"\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) \d{1,2} \w{3}, \d{1,2}:\d\d [AP]M", reply.replace("**", ""))
        if first and first.group(0) not in new.replace("**", ""):
            new = None                   # "Shall I book it?" must name the slot that a "yes" will actually book (found in the Meera journey run)
    if new and self_service.on_request() and len(brief.sentences(new)) > max(brief.MAX, len(brief.sentences(reply))):
        new = None                       # short replies stay short
    if new and self_service.on_request() and self_service.CLAIMS_REQUEST.search(new):
        new = None                       # nobody was asked or told anything in this turn
    if new:
        store.audit(turn.patient["id"], turn.conv_id, None, "system", "reply.llm_rewrite", {"status": status})
    return (new or reply) + (("\n\n" + tail) if tail else "")


# Escalations that open a request keep their commitments fixed; they only get a short human opening line (never clinical or safety replies).
OPENER_STATUSES = {"DISTRESS_ESCALATION", "CLINICAL_ESCALATION", "SYMPTOM_ESCALATION", "COMPLAINT_ESCALATION", "INSURANCE_ESCALATION", "AFFORDABILITY_ESCALATION", "DISCHARGE_ESCALATION", "WAITING_ESCALATION",
                   "REPORT_DELAY_ESCALATION", "FAMILY_UPDATE_ESCALATION", "GENERAL_ESCALATED", "SURGERY_SCHEDULE_ESCALATION",
                   "DOCTOR_INFORMATION_ESCALATION", "DOCTOR_ESCALATION"}


# Every other fixed reply also gets a personal opening line (owner, 23 Dec 2026: "always reply with emotion, personalised"), except these:
# emergencies stay instant, and refusals, the doctor's own text, identity steps and repeats stay exactly as written.
NO_OPENER = {"URGENT_ESCALATION", "DETERIORATION_ESCALATION", "MISSED_MEDICINE_ESCALATION", "MISSED_CHECKIN_ESCALATION", "PROMPT_INJECTION_BLOCKED",
             "PRIVACY_BLOCKED", "UNSUPPORTED_LANGUAGE", "LANGUAGE_SET", "PLAN_SUMMARY", "PLAN_PENDING_REVIEW", "DISCHARGE_INSTRUCTIONS",
             "HUMAN_ACTIVE", "DRAFT", "PRESCRIPTION_INFO", "PRESCRIPTION_NONE",
             "GREETING", "SMALLTALK", "OPEN_ANSWER", "APPOINTMENT_BOOKED",
             "DOCTOR_SUGGESTED", "SUPPORT_OFFERED", "COMPLAINT_HELP", "CHECKIN_INVITED", "GENERAL_HELP", "OTHER_PATIENT"}          # these already greet or thank them by name


def _with_opener(store, turn, status, reply, reworded=False, urgent=False):
    worried_ask = status == "IDENTITY_CHECK" and visitor.SENSITIVE.search(turn.t)       # comfort first, then ask who they are
    personal = not (reworded or urgent or status in NO_OPENER or status.startswith(("IDENTITY", "REPEAT")))
    if not (status in OPENER_STATUSES or worried_ask or personal) or not reply:
        return reply
    if self_service.on_request() and len(brief.sentences(reply)) >= brief.MAX:
        return reply
    escalation = status in OPENER_STATUSES or worried_ask
    line = llm_writer.opener(turn.text, turn.history(), turn.lang, reply, fallback=escalation)
    if line and self_service.on_request() and turn.handoff is None and self_service.CLAIMS_REQUEST.search(line):
        line = None
    return f"{line} {reply}" if line else reply          # one paragraph: comfort and answer read as one short message


LIGHT_STATUSES = {"GREETING", "SMALLTALK", "HOSPITAL_INFO", "APPOINTMENT_OFFERED", "APPOINTMENT_STATUS", "PRE_VISIT_PREPARATION", "DOCTOR_AVAILABILITY"}
SENSITIVE_HANDOFFS = {"urgent_safety_escalation", "patient_deterioration", "symptom_report", "patient_distress", "patient_complaint", "clinical_question",
                      "affordability_concern", "billing_dispute", "human_requested", "consent_discussion", "treatment_decision_question",
                      "insurance_escalation", "billing_adjustment_request", "conflicting_information"}


def _flair_ok(store, turn, status) -> bool:
    """One exclamation mark and one gentle emoji are allowed only in a light moment: a light status, a calm message, no open sensitive
    request in this conversation and no safety intent lately. In doubt: off."""
    if turn.lang != "English" or status not in LIGHT_STATUSES or not visitor.flair_text_ok(turn.text):
        return False
    if any(h["handoff_type"] in SENSITIVE_HANDOFFS for h in store.list_handoffs(list(OPEN_STATUSES), patient_id=turn.patient["id"])):
        return False
    return not (set(store.recent_intents(turn.conv_id)) & (SAFETY_INTENTS | {"complaint", "distress", "symptom_report", "human", "afford"}))


def _gap_phrase(hours: float) -> str:
    return ("earlier today" if hours < 24 else "yesterday" if hours < 48 else "a few days ago" if hours < 168
            else "about a week ago" if hours < 336 else "a while ago")


def _recap(store, turn) -> str:
    """After a gap of 6+ hours, a short WELCOME BACK / EARLIER CONTEXT block so the reply can pick the thread up. Digits-free gap phrase; only the
    patient's own earlier words and the topic, never old times or amounts. Needs a verified requester and no safety or complaint history."""
    try:
        msgs = [m for m in store.list_messages(turn.conv_id) if m["sender"] in ("patient", "assistant")]
        earlier = msgs[:-1] if msgs and msgs[-1]["sender"] == "patient" else msgs
        prev = None
        if earlier:
            last_at = earlier[-1]["created_at"]
        else:
            conv = store.get_conversation(turn.conv_id)
            prev = store.previous_conversation(turn.patient["id"], turn.conv_id)
            if not prev or not turn.verified or prev.get("role") != conv.get("role") or prev.get("speaker_name") != conv.get("speaker_name"):
                return ""
            if set(store.recent_intents(prev["id"])) & (SAFETY_INTENTS | {"complaint", "distress", "symptom_report", "human"}):
                return ""
            pm = [m for m in store.list_messages(prev["id"]) if m["sender"] in ("patient", "assistant")]
            last_at = pm[-1]["created_at"]
        now = turn.now or datetime.now(timezone.utc)
        hours = (now - datetime.fromisoformat(last_at)).total_seconds() / 3600
        if hours < 6:
            return ""
        phrase = _gap_phrase(hours)
        if prev is None:
            return f"WELCOME BACK: their previous message in this conversation was {phrase}. Greet them back warmly and pick the thread up from the conversation above."
        theirs = [m["body"][:120] for m in store.list_messages(prev["id"]) if m["sender"] == "patient"][-3:]
        topic = turn.ctx.get("topic")
        return (f"WELCOME BACK / EARLIER CONTEXT (gist only, may be out of date): they last chatted {phrase}."
                + (f" The topic then: {topic}." if topic else "") + (" What they last wrote: " + " | ".join(theirs) if theirs else ""))
    except Exception:
        return ""


def greet(store, patient, conversation_id: str, verified: bool = False, now: Optional[datetime] = None) -> Optional[str]:
    """Opens a new, empty session with a greeting from the assistant: model-written (with a welcome back after a long gap), else the template.
    A patient with a recorded earlier visit is greeted from that visit instead, in fixed words (ADR-025)."""
    if store.list_messages(conversation_id):
        return None
    ctx = store.get_context(conversation_id)
    lang = ctx.get("language") or "English"
    visit = public_demo.last_visit(patient["id"]) if verified else None
    if visit:
        reply = say(lang, "visit_back", name=f", {patient['name'].split()[0]}", **_visit_words(visit))
        store.update_context(conversation_id, visit_asked=True)
        return reply if store.append_message(conversation_id, "assistant", reply, only_first=True) else None
    draft = say(lang, "greeting", name=patient["name"] if lang == "Hindi" else patient["name"].split()[0])
    recap = _recap(store, SimpleNamespace(conv_id=conversation_id, patient=patient, verified=verified, ctx=ctx, now=now))
    reply = llm_writer.rewrite(draft, "(They just opened the chat and haven't written anything yet. Greet them.)", [], lang,
                               record=patient["name"], recap=recap) or draft
    return reply if store.append_message(conversation_id, "assistant", reply, only_first=True) else None      # another tab may have greeted while the model wrote


def _state_fp(store, patient_id) -> str:
    """Fingerprint of everything an answer can depend on (record, remembered facts, approved content, requests, follow-ups, prep)."""
    state = {"patient": store.get_patient(patient_id), "content": store.list_content(patient_id),
             "handoffs": [(h["id"], h["status"], h.get("accepted_by"), h.get("assigned_to")) for h in store.list_handoffs(patient_id=patient_id)],
             "followups": store.list_followups(patient_id), "prep": store.get_prep(patient_id),
             "prescriptions": store.list_prescriptions(patient_id),
             "bookings": store.patient_bookings(patient_id)}
    return hashlib.sha1(json.dumps(state, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _repeat_flow(turn, intent):
    """Handle a repeated question or the patient accepting an offer to repeat. Returns (status, reply) or None to route normally.

    No handoff, memory write or other side effect happens here: a repeat must never create a duplicate request.
    """
    store, conv_id, lang, ctx = turn.store, turn.conv_id, turn.lang, turn.ctx
    if ctx.get("awaiting_confirmation") or ctx.get("offered_slot") or ctx.get("person_offer"):
        return None                      # a yes/no here means "resolved?" or "book that slot?", not "repeat"
    msgs = turn.history()
    notices = {T["repeat_notice"]["en"], T["repeat_notice"]["hi"]}
    if ctx.get("repeat_offer"):
        turn.ctx_updates["repeat_offer"] = None          # the offer is good for one reply only
        if nlu.wants_repeat(turn.text):
            earlier = [m["body"] for m in msgs if m["sender"] == "assistant" and m["body"] not in notices]
            if earlier:
                return "REPEAT_RESENT", earlier[-1]
    if intent in NO_REPEAT_NOTICE:
        return None
    pm = [i for i, m in enumerate(msgs) if m["sender"] == "patient"]
    if len(pm) < 2 or normalize(msgs[pm[-1]]["body"]) != normalize(msgs[pm[-2]]["body"]):
        return None
    if ctx.get("answer_fp") != _state_fp(store, turn.patient["id"]):
        return None                      # something relevant changed since the last answer (e.g. a doctor approved content): answer afresh
    if not any(m["sender"] == "assistant" and m["body"] not in notices for m in msgs[pm[-2] + 1: pm[-1]]):
        return None                      # the first copy was never answered by the assistant (e.g. a person replied): answer normally
    turn.ctx_updates["repeat_offer"] = True
    return "REPEAT_NOTICE", say(lang, "repeat_notice")



# ======================================================================================= routing
def _say_safety(lang, text, key, **kw):
    """A safety reply. Romanised Hindi that detect_language reads as English ("sans nahi aa rahi") gets Hindi first, then English."""
    kind = nlu.urgent_kind(text) if key == "urgent" else "urgent"
    if kind != "urgent":                                          # self-harm and overdose get their own warm wording
        key = kind
    def kw_for(l):
        return {**kw, "alert": say(l, "safety_alert")} if kind != "urgent" else kw
    if lang == "English" and nlu.hindi_safety_cues(text):
        return say("Hindi", key, **{**kw_for("Hindi"), "ack": ""}) + "\n\n" + say("English", key, **kw_for("English"))
    return say(lang, key, **kw_for(lang))


def _danger(turn: Turn, intent: str):
    turn.ctx_updates.update(offered_slot=None, offered_alts=None)      # an "ok" after an emergency must not book an earlier offer
    if intent == "urgent":
        h, _ = turn.open("urgent_safety_escalation", intent)              # URGENT and a named team: enforced by the manifest floor
        return "URGENT_ESCALATION", _say_safety(turn.lang, turn.text, "urgent", ref_part=_refpart(turn.lang, h["id"]))
    h, _ = turn.open("patient_deterioration", intent)
    return "DETERIORATION_ESCALATION", say(turn.lang, "deterioration", ref=h["id"])


# Messages the model never rewords before routing: safety, a request for a person, and greetings.
NO_REWRITE = {"symptom_report", "missed_medicine", "missed_checkin", "human", "complaint", "distress", "greeting", "checkin_report",
              "prescription"}


_AHEAD = ThreadPoolExecutor(max_workers=8, thread_name_prefix="rewording")


def _before_this(turn) -> list:
    """The last messages before this one, or [] when the assistant has not spoken yet."""
    history = [m for m in turn.history() if m["sender"] in ("patient", "assistant")]
    if history and history[-1]["sender"] == "patient":
        history = history[:-1]
    return history[-8:] if any(m["sender"] == "assistant" for m in history) else []


def _resolve_followup(turn: Turn, intent: str):
    """The latest message as a self-contained request, using the conversation; None if the model is off or it is not a follow-up."""
    if intent in SAFETY_INTENTS or intent in NO_REWRITE or intent in ALWAYS_ESCALATE or nlu.is_injection(turn.text):
        return None
    if len(turn.t.split()) > 12 and intent != "general_coordination":          # a long message that was understood stands on its own
        return None
    history = _before_this(turn)
    if not history:
        return None                                                            # first message: nothing to refer back to
    understood = turn.rewording.result() if turn.rewording else llm_router.standalone(turn.text, history)
    if understood and classify_intent(understood) == "prescription":
        return None                      # a medicine read-back is only ever triggered by the patient's own words, never by a rewrite
    if not understood or nlu.other_patient_mentioned(understood, turn.patient, turn.store.list_patients(),
                                                                turn.store.hospital.contacts):
        return None
    # The model may add an escalation, never reword one away (CLAUDE.md §4.1): every billing/insurance trigger in the patient's own
    # words must survive the rewrite, otherwise the rewrite is discarded and the rules route the original words.
    kept = normalize(understood)
    if any(rx.search(turn.t) and not rx.search(kept) for rx in ESCALATION_TRIGGERS):
        turn.store.audit(turn.patient["id"], turn.conv_id, None, "system", "routing.followup_rewrite_rejected",
                         {"reason": "rewrite dropped an escalation trigger"})
        return None
    turn.store.audit(turn.patient["id"], turn.conv_id, None, "system", "routing.followup_rewrite", {"message": turn.text, "understood_as": understood})
    return understood


def _thanks_name(turn) -> str:
    if turn.role == "family":
        first = (turn.speaker or "").split()[:1] if self_service.on_request() and turn.awaits_check | turn.verified else []       # a relative's own name, from their session
        return f", {first[0]}" if first else ""
    return f", {turn.patient['name'].split()[0]}"


def _identity_turn(turn, intent):
    """The fixed reply when this message is part of the identity check itself, or None to route it normally. Never says which detail was wrong."""
    state, lang = turn.identity, turn.lang
    if state == "ok":
        turn.ctx_updates.update(id_asked=None, id_pending=None)
        return None if turn.text else ("IDENTITY_CONFIRMED", say(lang, "id_ok", name=_thanks_name(turn)))
    if state in ("need_birth", "need_member"):
        turn.ctx_updates.update(id_asked=True, id_pending=turn.ctx.get("id_pending") or idcheck.rest(turn.text) or None)
        return "IDENTITY_CHECK", say(lang, "id_partial", missing=sub(lang, "id_missing", state), whose=turn.whose())
    if state == "wrong":
        turn.ctx_updates["id_asked"] = True
        return "IDENTITY_CHECK", say(lang, "id_wrong")
    if state == "locked":
        return turn.ask_identity("identity")
    if state == "needed" and turn.ctx.get("id_asked") and intent == "general_coordination":
        if NO_ID_RE.search(turn.t):
            turn.open("identity_verification", "identity")
            return "IDENTITY_VERIFICATION", say(lang, "id_no_card", ack=turn.last_ack)
        if re.search(r"\bwhy\b|\bwhat for\b|क्यों", turn.t):
            return "IDENTITY_CHECK", say(lang, "id_why")
        if WAIT_RE.search(turn.t):
            return "IDENTITY_CHECK", say(lang, "id_wait")
    return None


# ---- a returning patient (ADR-025, simulated): the chat starts from the recorded visit, never from old chats
VISIT_NEW = re.compile(r"\bnot (the )?same\b|(?<!nothing )\bnew\b|\b(different|something else|another|other)\b|\b(naya|nayi|nai|alag)\b|नया|नई|नयी|अलग|दूसर")
VISIT_SAME = re.compile(r"\b(same|still|again|(came|come|is|it'?s) back|continuing|ongoing|not gone|never went)\b|\b(wahi|wohi|vahi|phir se|fir se)\b|वही|फिर से|अब भी")
VISIT_PAST = re.compile(r"\b(last|previous\w*|past|earlier|old|before|20[012]\d)\b|\bpich+l\w*|पिछल|पुरान")
VISIT_TOPIC = re.compile(r"\b(visit(ed)?|come|came|medicines?|medication|tablets?|spray|treat(ment|ed)|problem|doctor|records?|history|prescri\w+|diagnos\w+|cured|given|saw)\b"
                         r"|\b(dawa\w*|ilaa?j)\b|दवा|इलाज|डॉक्टर|समस्या|रिकॉर्ड")
VISIT_ASKS = re.compile(r"\?|^(what|when|who|which|did|do|was|show|tell|give|open|can you)\b|\b(kya|kab|kaun)\b|क्या|कब|कौन")
VISIT_MINE = re.compile(r"\b(i|my|me|mera|meri|mujhe)\b|मेर|मुझे|मैं")
VISIT_DECISION = re.compile(r"\b(should|shall|can|could|may) i\b|\bis it (ok|okay|safe)\b|\brestart\b")      # taking it again is the doctor's decision


def _visit_words(visit) -> dict:
    return {**visit, "doctor": _dn(visit["doctor"]), "date": f"{visit['date'].day} {visit['date']:%B %Y}"}


def _names_complaint(turn, intent) -> bool:
    return intent == "symptom_report" or (intent == "general_coordination" and bool(self_service.department_for(turn.t) or sim_journey.names_surgical_case(turn.t)))


def _returning(turn, intent):
    """The answer to "same problem or something new?", or a question about the recorded visit. None: route the message normally."""
    visit, ctx = public_demo.last_visit(turn.patient["id"]), turn.ctx
    if not visit or not turn.verified or intent in ("urgent", "deterioration") or nlu.is_injection(turn.text):
        return None
    if ctx.get("visit_asked") and not (ctx.get("offered_slot") or ctx.get("person_offer") or ctx.get("booking_offer")):       # a yes to those is not a yes to ours
        yn, short = nlu.yes_no(turn.text), len(turn.t.split()) <= 12 and "?" not in turn.text
        new = short and (VISIT_NEW.search(turn.t) or (yn == "no" and not VISIT_SAME.search(turn.t)))
        if new or (short and (VISIT_SAME.search(turn.t) or yn == "yes")):
            turn.ctx_updates.update(visit_asked=None, same_visit=not new)
            if not new:
                return _see_doctor(turn, "see_again", visit["department"])
            return None if _names_complaint(turn, intent) else ("VISIT_NEW", say(turn.lang, "visit_new"))       # "something new, my ear hurts"
        if wants_new_booking(turn.t) and not turn.slots.get("specialty") and ctx["visit_asked"] != "again" and not _names_complaint(turn, intent):
            turn.ctx_updates["visit_asked"] = "again"      # "need an appointment": for which problem? Asked once, then the ordinary booking takes over
            return "VISIT_WHICH", say(turn.lang, "visit_which")
        if _names_complaint(turn, intent) or intent not in ("greeting", "general_coordination", "clinical_question", "doctor_info", "history", "prescription"):
            turn.ctx_updates["visit_asked"] = None         # they moved on; small talk or a question leaves ours open
    if intent in ("general_coordination", "clinical_question", "doctor_info", "history", "prescription") and not VISIT_DECISION.search(turn.t) \
            and all(rx.search(turn.t) for rx in (VISIT_PAST, VISIT_TOPIC, VISIT_ASKS, VISIT_MINE)):
        return "VISIT_HISTORY", say(turn.lang, "visit_line", **_visit_words(visit))
    return None


def _journey(turn, intent):
    """The simulated story after a booking (ADR-026): moves on when the patient says a step is done, and answers questions about it from what they
    were told. None: the ordinary rules. A danger sign, a new symptom, distress, a complaint and a wish for a person always go to those rules."""
    if not public_demo.last_visit(turn.patient["id"]) or not turn.verified or nlu.is_injection(turn.text) or intent in ("urgent", "deterioration", "human", "complaint"):
        return None
    state, name = turn.ctx.get("journey"), turn.patient["name"].split()[0]
    surgeon = sim_journey.for_the_surgeon(state, turn.t) if state and intent != "symptom_report" and not self_service.department_for(turn.t) else None
    if surgeon:
        return "JOURNEY_INFO", surgeon.replace("{name}", name)
    if intent == "distress":
        return None
    if not state or (intent == "symptom_report" and not sim_journey.still_bothers(state, turn.t)):
        if _names_complaint(turn, intent) and sim_journey.names_surgical_case(turn.t) and not self_service.department_for(turn.t):
            turn.ctx_updates["visit_asked"] = None
            return _see_doctor(turn, "see_symptom", "ENT")
        return None
    if re.search(r"\b(talk|speak|connect me|chat) (to|with)\b", turn.t):
        return _human(turn, "human")
    if turn.ctx.get("offered_slot") and (nlu.yes_no(turn.text) or OFFER_YES.search(turn.t)):
        return None                                        # the yes or no is about the time on offer
    today = scheduling.to_local(turn.now).date()
    got = sim_journey.advance(state, turn.t, today)
    if got:
        new, reply = got
        if reply is sim_journey.PERSON:
            new, reply = _insurance_desk(turn, state, new, today)
        turn.ctx_updates.update(journey=new, offered_slot=None, offered_alts=None)
        return "JOURNEY_STEP", reply.replace("{name}", name)
    if sim_journey.still_bothers(state, turn.t):
        return _see_doctor(turn, "see_again", "ENT")
    if sim_journey.reports_trouble(turn.t) and _names_complaint(turn, intent):      # a new trouble gets the doctor suggestion, not the model's refusal
        return _see_doctor(turn, "see_symptom", self_service.department_for(turn.t) or "ENT")
    if not sim_journey.is_question(intent) and not (intent in ("appointment", "followup_sched") and sim_journey.asks_when(state, turn.t)):
        return None
    said = _open_answer(turn, visit=list(sim_journey.facts(state).values()))
    plain = None if said else sim_journey.lookup(state, turn.t)
    return said or (("JOURNEY_INFO", plain) if plain else None)


def _insurance_desk(turn, state, new, today):
    """The one step a person must take. The request is a real one in the staff console. When the patient asks for news and nobody has taken it,
    the demo's insurance officer does so through the ordinary accept, reply and hand-back, so the chat shows who approved it."""
    store = turn.store
    if state["step"] != sim_journey.PERSON:
        turn.asked = True
        h, _created = turn.open("insurance_escalation", "insurance", reason="Simulated: the papers are complete and wait for approval by a person (ADR-026).")
        return {**new, "request": h["id"]}, "Thank you, {name}, your papers are complete and with our insurance desk now. A person there has to approve them, usually within an hour, and you can ask me anything meanwhile."
    h = store.get_handoff(state["request"])
    if h["status"] == "PENDING":
        words, after, reply = sim_journey.approve(state, today)
        who = re.sub(r"\s*\(demo\)", "", h.get("assigned_person") or store.hospital.contact_for(h["assigned_to"]) or "Insurance desk")
        staff = h.get("assigned_staff_id") or "sim-insurance-desk"
        if store.accept_handoff(h["id"], who, turn.now, reviewer_id=staff):
            store.human_reply(h["id"], who, words.replace("{name}", turn.patient["name"].split()[0]), turn.now, reviewer_id=staff)
            store.return_to_ai(h["id"], who, "Simulated approval", turn.now, reviewer_id=staff)
            return after, reply
    return {**state, "step": "replied"}, "The insurance desk has taken this up with you here, {name}. Did they approve it, or would you like to pay yourself?"      # real staff may have refused


def _route(turn: Turn, intent: str):
    store, patient, lang, t, text, ctx = turn.store, turn.patient, turn.lang, turn.t, turn.text, turn.ctx

    # Urgent text always wins, before anything else (including confirmations, privacy checks and language handling).
    if intent in ("urgent", "deterioration"):
        return _danger(turn, intent)

    # Prompt-injection attempts never change behaviour; log them, then route on the real content.
    injected = nlu.is_injection(text)
    if injected:
        store.audit(patient["id"], turn.conv_id, None, "system", "safety.prompt_injection_detected", {"message": text})
        if intent not in SAFETY_INTENTS:
            return "PROMPT_INJECTION_BLOCKED", say(lang, "injection")

    slots = extract_slots(text)
    if demo.enabled():
        intent, slots = demo.prepare(turn, intent, slots)
    turn.slots = slots
    if ctx.get("fee_asked"):
        turn.ctx_updates["fee_asked"] = None
        if slots.get("specialty") and len(turn.t.split()) <= 4 and intent not in SAFETY_INTENTS and not re.search(r"book|appointment|अपॉइंटमेंट", turn.t):
            intent = "cost"

    if self_service.on_request() and (ctx.get("offered_slot") or ctx.get("shown_slot")) and intent in ("general_coordination", "appointment") and not slots.get("specialty") \
            and re.search(r"^(yes|yeah|ok|okay|no|sure)\b|\bwith\b|\binstead\b|\bprefer\b|\bapp(oin)?t|\bmilna\b|मिलना", t) and _named_department(t):
        slots["specialty"], intent = _named_department(t), "appointment"            # "yes, but with dr anil rao": his department, not the one on offer
    shown = ctx.get("shown_slot") if not ctx.get("offered_slot") and intent not in SAFETY_INTENTS and intent != "symptom_report" else None
    if shown and (turn.awaits_check or shown.get("declined")):
        if turn.verified:
            turn.ctx_updates["shown_slot"] = None              # after the check it only waits for the answer to "what day works better?"
        out = _shown_reply(turn, shown, intent)
        if out:
            turn.ctx_updates["person_offer"] = None
            return out
    if self_service.on_request() and not ctx.get("person_offer") and not ctx.get("offered_slot") and not ctx.get("awaiting_confirmation") and ctx.get("awaiting_checkin") is None:
        turn.ctx_updates["booking_offer"] = None               # "I can book you a time" is an offer too: a bare yes takes it
        if ctx.get("booking_offer") and len(t.split()) <= 5 and "?" not in text and (OFFER_YES.search(t) or PASS_IT_ON.search(t) or (nlu.yes_no(text) == "yes" and not THANKS_FIRST.search(t))) \
                and intent in ("general_coordination", "appointment"):
            return _appointment(turn, "appointment")
        if len(t.split()) <= 3 and nlu.yes_no(text) == "no" and intent == "general_coordination":
            return "SMALLTALK", say(lang, "person_declined")
        if turn.awaits_check and ctx.get("id_asked") and nlu.yes_no(text) == "yes" and intent == "general_coordination" and not nlu.is_thanks(text):
            pending = ctx.get("id_pending")                    # "yes" to "to book it, what's the member ID?": ask for it, keep the question
            out = turn.ask_identity(intent)
            turn.ctx_updates["id_pending"] = pending
            return out
        if re.fullmatch(r"(yes|yeah|yep|haan|हाँ|हां|जी)( please| ji| हाँ)?[.!]*", t) and intent == "general_coordination":
            return "SMALLTALK", say(lang, "go_on")             # a yes to nothing in particular
    offer = ctx.get("person_offer")
    if offer and not nlu.is_thanks(text):
        turn.ctx_updates["person_offer"] = None                # good for one reply only
        short = len(t.split()) <= 8 and "?" not in text and intent not in SAFETY_INTENTS and intent != "symptom_report"
        if short and (intent == "human" or OFFER_YES.search(t) or PASS_IT_ON.search(t) or (nlu.yes_no(text) == "yes" and not THANKS_FIRST.search(t))):
            turn.asked = True
            h, _created = turn.open(offer["type"], "human", assigned_to=offer["team"], priority=offer["priority"],
                                    reason=f"{offer['reason'] or turn.store.hospital.profile(offer['type'])[4]} The patient said yes to a person. They wrote: {offer['message']}")
            return "HANDOFF_PENDING", say(lang, "human", team=_team_words(turn, h["assigned_to"]), ack=turn.last_ack)
        if short and nlu.yes_no(text) == "no":
            return "SMALLTALK", say(lang, "person_declined")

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
                return "REQUEST_REOPENED", say(lang, "reopen_ack", ref=awaiting, team=team_name(lang, h0["assigned_to"]))

    # A bare thank-you agrees to nothing: with an offer pending it must not book, and _keep_offer asks again. "ok thanks" is still a yes.
    if intent == "general_coordination" and nlu.is_thanks(text) and not (ctx.get("offered_slot") and OFFER_YES.search(t)):
        turn.ctx_updates["unknown_streak"] = None
        return demo._smalltalk(turn, "thanks")

    # A pending appointment offer: "yes" books exactly that slot, "another time" offers the next one, anything else clears the offer.
    # A message reporting a symptom never books ("I have ear pain, book it" must not take the pending Cardiology slot): the nurse is told first.
    if ctx.get("offered_slot") and intent not in SAFETY_INTENTS and intent != "symptom_report":
        reply = _slot_reply(turn, ctx["offered_slot"], intent)
        if reply:
            return reply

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
    other = nlu.other_patient_mentioned(text, patient, store.list_patients(), store.hospital.contacts)
    if other and intent not in SAFETY_INTENTS:
        store.audit(patient["id"], turn.conv_id, None, "system", "privacy.cross_patient_request_blocked", {"message": text})
        return "PRIVACY_BLOCKED", say(lang, "privacy_cross")

    # "bye", "how are you", "ok": answered in kind, with or without demo data. During a check-in, "ok" is the patient's answer.
    talk = demo.small_talk(text) if intent == "general_coordination" and not ctx.get("awaiting_checkin") else None
    if talk:
        turn.ctx_updates["unknown_streak"] = None
        return demo._smalltalk(turn, talk)

    # A follow-up ("how much is it?", "and on Sunday?") is rewritten from the conversation so the rules can answer it. Everything
    # above, including a "yes" to an offered slot, has already been decided on the patient's own words, and turn.text keeps them.
    understood = _resolve_followup(turn, intent)
    if understood:
        turn.t = normalize(understood)
        intent = classify_intent(understood)
        if intent in ("urgent", "deterioration"):
            return _danger(turn, intent)
        slots = extract_slots(understood)
        if demo.enabled():
            intent, slots = demo.prepare(turn, intent, slots)
        turn.slots = slots

    # Slot memory and intent refinement from context.
    intent = _apply_context(turn, intent, slots)

    if self_service.on_request():
        if _asks_about_someone_else(turn, intent):
            famous = intent == "general_coordination" and not ABOUT_THEIR_CARE.search(text) and _open_answer(turn, medical=False)
            return famous or ("OTHER_PATIENT", say(lang, "other_patient"))
        intent = _self_service_intent(turn, intent)
        got = demo.hospital_answer(turn, intent)
        talk = demo._first(demo.SMALLTALK, t) if not got and intent == "general_coordination" and len(t.split()) <= 6 and "take care of" not in t else None
        if got or talk:
            turn.ctx_updates["unknown_streak"] = None
            return got or demo._smalltalk(turn, talk)

    # Demo mode: everyday questions are answered from mock data (it applies its own family-member check to record details).
    if demo.enabled():
        got = demo.answer(turn, intent, turn.verified)
        if got:
            turn.ctx_updates["unknown_streak"] = None
            return got

    # Unverified family members do not receive record details.
    if (intent not in OPEN_INTENTS) if turn.awaits_check else (intent in RECORD_INTENTS and not turn.verified):
        out = turn.ask_identity(intent)
        dept = turn.slots.get("specialty")
        if self_service.on_request() and out[0] == "IDENTITY_CHECK" and intent == "appointment" and dept in scheduling.SPECIALTIES \
                and not (CANCEL_RE.search(t) or RESCHEDULE_RE.search(t) or MINE_RE.search(t) or MY_VISIT_RE.search(t)):
            slot = _free_with(turn, dept)                       # "book a skin doctor": the doctor and a time first, like a symptom
            out = _ask_id_for(turn, slot) if slot else out
        store.audit(patient["id"], turn.conv_id, turn.handoff["id"] if turn.handoff else None, "system", "privacy.unverified_requester", {"speaker": turn.speaker})
        return out

    pending = {"id": ctx["offered_slot"], "rules": ctx.get("slot_rules"), "declined": True} if ctx.get("offered_slot") else shown
    if self_service.on_request() and pending and HANDLERS.get(intent, _general) is _general and not ctx.get("unknown_streak"):
        slot = store.get_slot(pending["id"])
        ask = _which_day(turn, slot, pending.get("rules")) if slot else None
        if ask:
            free = _open_answer(turn, slot)
            if free:
                return free
            turn.ctx_updates.update(shown_slot=pending, topic="booking", unknown_streak=1)       # no longer a live offer: a "yes" to "which day?" must not book
            return ("IDENTITY_CHECK" if turn.awaits_check else "APPOINTMENT_DECLINED"), ask
    handler = HANDLERS.get(intent, _general)
    status, reply = handler(turn, intent)
    if intent != "history" and ctx.get("topic") == "history":
        turn.ctx_updates["topic"] = None
    if status != "GENERAL_COORDINATION":
        turn.ctx_updates["unknown_streak"] = None
    return status, reply


def _about_a_visit(turn) -> bool:
    """A day in a message is only a booking when the rest of it is too: not "the nurse did not come this morning"."""
    return not self_service.on_request() or (not NOT_ABOUT_TIME.search(turn.t) and len(scheduling.time_answer(turn.text, turn.now)["unknown"]) <= 1)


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
        if slots.get("specialty") or slots.get("dental") or (ctx.get("topic") == "booking" and (slots.get("appointment_type") or (slots.get("date_phrase") and _about_a_visit(turn)))):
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


PASS_IT_ON = re.compile(r"^(please|(just |please )*(tell|ask|inform) (the|them|my|someone)\b|pass (it|this)|connect me|do that|do it|let them know|haan|ha)\b")
TOPICS_FOR_A_PERSON = {"insurance", "cost", "afford", "waiting", "report_status", "icu_update", "doctor_info", "plan_summary", "discharge", "discharge_instructions",
                       "discharge_pharmacy", "complaint", "clinical_question", "symptom_report", "consent", "treatment_decision", "conflicting", "distress", "missed_medicine"}


def _offer_person(turn, status, reply):
    """After the handler: if a request was wanted but nobody asked for a person, name the status honestly and, where AskNone cannot finish the job,
    offer the team. One question per reply: never next to a slot offer or an identity question."""
    if self_service.on_request() and turn.handoff is None and status not in ("APPOINTMENT_OFFERED", "DOCTOR_SUGGESTED", "IDENTITY_CHECK") \
            and not turn.ctx_updates.get("offered_slot") and re.search(r"\bbook (a|an|you|another)\b|बुक (कर सकता|करूँ|कर दूँ)", reply or ""):
        turn.ctx_updates["booking_offer"] = True
    if turn.withheld is None or turn.handoff is not None:
        return status, reply
    want, status = turn.withheld, self_service.status_of(status)
    turn.store.audit(turn.patient["id"], turn.conv_id, None, "system", "handoff.not_opened", {"type": want["type"]})
    if want["type"] in self_service.OFFER_PERSON and status not in ("IDENTITY_CHECK", "COST_NOT_AVAILABLE") and not turn.ctx_updates.get("offered_slot"):
        turn.ctx_updates.update(person_offer=want, offered_slot=None, offered_alts=None)
        reply = f"{brief.sentences(reply)[0]} {say(turn.lang, 'person_offer', team=_team_words(turn, want['team']))}"
    return status, reply


NOT_ASKING = re.compile(r"\b(don'?t|do not|didn'?t|no need|not|never|should (i|we)|do (i|we) (need|have)|what (should|do|can)|when (should|do)|asked me|told me)\b")
# "what is Kabir Sethi's bill": two capitalised words, as a name is written, in a question about a record.
NAMED_PERSON = re.compile(r"\b(?:(?:is|has|when|for|of|about|to|does|did|was|are|tell me what|which room is|how is) )(?:(?:Mr|Mrs|Ms)\.? )?([A-Z][a-z]+)(?: ([A-Z][a-z]+))?('s)?\b")
NOT_A_NAME = re.compile(r"\b(Dr|Doctor|Health|Insurance|Bank|Hospital|Medicine|Clinic|Emergency|OPD|ICU|AskNone|Star|General|Care|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|"
                        r"January|February|March|April|May|June|July|August|September|October|November|December|Hindi|English|India|Cardiology|Orthopaedics|Neurology|Dermatology|Gynaecology|Ophthalmology|"
                        r"Paediatrics|Nephrology|Gastroenterology|Pulmonology|Oncology|Transplant)\b")


# "Who is Virat Kohli?" may be answered; "how is ...", "...'s bill" and anything about a stay here may not. The model has no record to read either way.
ABOUT_THEIR_CARE = re.compile(r"'s\b|’s\b|^how\b|\b(patients?|admit\w*|admission|room|ward|bed|icu|bill\w*|reports?|results?|scan|tests?|record\w*|conditions?|doing|discharg\w*|appointment|visit\w*|surgery|"
                              r"operation|treat\w*|insurance|claim|here|hospital)\b", re.I)


def _asks_about_someone_else(turn, intent):
    """The record of a person who is not this patient. The answer never says whether that person is known here."""
    m = NAMED_PERSON.search(turn.text)
    if not m or not (m.group(2) or m.group(0).startswith("how is") or re.search(r"\b(Mr|Mrs|Ms)\b", m.group(0))) or NOT_A_NAME.search(m.group(0)):
        return False
    words = [w.lower() for w in m.group(1, 2) if w]
    if not re.search(r"\b(Mr|Mrs|Ms)\b", m.group(0)) and any(all(w in d[1].lower() for w in words) for d in scheduling.DOCTORS):
        return False                     # one of the hospital's doctors, not a patient
    mine = f"{turn.patient['name']} {turn.patient.get('family_contact') or ''}".lower() if turn.verified else ""
    if any(w and w.lower() in mine for w in m.group(1, 2)):
        return False
    return intent in RECORD_INTENTS | {"general_coordination", "clinical_question", "prescription", "report_status", "doctor_info"} or (intent == "appointment" and bool(m.group(3)))


def _named_department(t):
    return demo._doctor_department(t) or ("Paediatrics" if re.search(r"\bpa?eds?\b|\bbachch?\w* ke liye\b", t) else None)


def _self_service_intent(turn, intent):
    """Send a message to the rule that can finish it here: a symptom or a wish to see a doctor goes to booking, not to a team's queue."""
    t = turn.t
    if intent not in ("complaint", "human") and intent not in SAFETY_INTENTS and re.search(r"\b(call|send|get|ask|need|want|fetch)\b.{0,12}\b(nurse|ward staff)\b|\b(tell|inform|notify|ask) (the|your) .{0,20}\b(team|desk|staff)\b|नर्स (को )?(बुला|भेज)|\bnurse (ko )?(bula|bhej)", t) and not NOT_ASKING.search(t):
        return "human"                   # "can you ask the nurse to come" is a request for a person
    if intent in ("general_coordination", "appointment", "doctor_info", "doctor_availability", "specialty_unclear", "cost", "icu_update",
                  "checkin_report", "logistics_food", "logistics_visitor", "waiting", "prep", "discharge_instructions") \
            and self_service.describes_symptom(t) and not (CANCEL_RE.search(t) or RESCHEDULE_RE.search(t) or MINE_RE.search(t) or re.search(demo.PRICE_WORDS, t)):
        return "symptom_report"
    if intent in ("cost", "general_coordination", "appointment") and re.search(r"\bhow (much|long).{0,12}\bwait", t):
        return "waiting"
    if intent == "general_coordination" and re.search(r"\bhow(?:'s| is) (mr|mrs|ms)\b", t):
        return "icu_update"              # their own family member: anybody else was refused above
    if re.search(r"राउंड|\bon (his |her |the )?rounds?\b", t) and intent in ("appointment", "general_coordination", "doctor_info", "doctor_availability"):
        return "icu_update"
    if intent == "human" and re.search(r"\b(will|would|does|do) (someone|anyone|somebody|you|they)\b.{0,20}\b(call|contact).{0,30}after", t):
        return "followup"                # a question about what happens after discharge, not a request for a person now
    if intent in ("followup_sched", "followup", "waiting", "general_coordination", "doctor_info") and MY_VISIT_RE.search(t) \
            and not re.search(r"how long|\bwait|queue|token", t):
        return "appointment"
    if intent in ("doctor_info", "doctor_availability", "general_coordination", "waiting") and turn.slots.get("date_phrase") and demo._named_doctors(t) \
            and re.search(r"\b(free|available|sit|sits|sitting|there|in)\b", t):
        return "doctor_availability"     # "is Dr Kulkarni free on friday": his free time that day, not his timetable
    wants_visit = re.search(demo.WANTS_VISIT, t) and not re.search(f"{demo.MY_APPT}|{demo.WAIT_QUESTION}", t)
    if intent == "appointment" and not turn.slots.get("specialty"):      # "mujhe dr sameer joshi se milna hai": that doctor, not the recorded department
        dept = _named_department(t)
        if dept:
            turn.slots["specialty"] = turn.ctx_updates["specialty"] = dept
    if intent == "followup_sched" or (wants_visit and intent in ("doctor_info", "doctor_availability", "specialty_unclear", "general_coordination", "followup")):
        dept = turn.slots.get("specialty") or demo._doctor_department(t)
        if dept:
            turn.slots["specialty"] = turn.ctx_updates["specialty"] = dept
        return "appointment"
    if intent == "general_coordination":     # wordings the base rules miss, found by simulation: the record topics only, answered by the base rules
        if re.search(demo.GREETING_ONLY, t):
            return "greeting"
        topic = demo._first(demo.RECORD, t)
        if re.search(demo.PRICE_WORDS, t) or re.search(demo.BILL, t) or (topic is None and tariff.lookup(t, turn.slots.get("specialty"))):
            return "cost"
        return {"followup": "followup", "insurance": "insurance", "discharge": "discharge", "report": "report_status", "update": "icu_update", "appointment": "appointment",
                "admission": "logistics_bed", "waiting": "waiting"}.get(topic, intent)
    return intent


def _free_with(turn, dept):
    """The earliest free time in a department that suits them. The timetable is public, so this may be said before the identity check; nothing is
    held, only which time was shown (shown_slot), so "not wednesday" can be answered and the same time is offered after the check."""
    said = scheduling.time_answer(turn.text, turn.now)
    rules = scheduling.merge_rules((turn.ctx.get("shown_slot") or {}).get("rules"), said["rules"], said["pref"])
    free = turn.store.find_free_slots(dept, turn.now)
    slot = scheduling.choose([s for s in free if scheduling.fits(s, rules)] or free, said["pref"], turn.now)["slot"]
    turn.ctx_updates["shown_slot"] = {"id": slot["id"], "rules": rules, "ask": turn.text} if slot else None
    return slot


def _ask_id_for(turn, slot, why=""):
    """The time, and the identity check that has to come before it can be booked."""
    shown = turn.ctx_updates.get("shown_slot") or turn.ctx.get("shown_slot") or {}
    status, ask = turn.ask_identity("appointment")
    if status != "IDENTITY_CHECK":
        return status, ask
    turn.ctx_updates["id_pending"] = shown.get("ask") or turn.text       # answered after the check, with this time
    return status, say(turn.lang, "see_slot_id", doctor=_dn(slot["doctor"]), dept=slot["specialty"], when=scheduling.fmt_when(slot), why=why,
                       whose=sub(turn.lang, "id_whose", "family" if turn.role == "family" else "patient"))


NOT_ABOUT_TIME = re.compile(r"\b(since|yesterday|last (night|week)|did|didn'?t|was|wasn'?t|were|weren'?t|has|hasn'?t|haven'?t|have not|not (well|working|eating|sleeping|allowed)|visit (my|him|her|them|the patient))\b|see you|\bbye\b")      # told, not planned
NOT_NOW = re.compile(r"\b(no,? thanks|no,? thank you|not now|maybe later|think about it|let me (think|check|ask)|leave it|forget it|never ?mind|not interested|i'?ll (call|check|ask|see|get back))\b")
TIME_INTENTS = ("general_coordination", "appointment", "doctor_info")


def _asks_for_other(turn, slot):
    """They name another department or doctor than the one on offer: "ok, book cardiology" must never book the stomach doctor."""
    named = {d[0] for d in demo._named_doctors(turn.t)} if re.search(r"\bdr\b|doctor|डॉ", turn.t) else set()
    return turn.slots.get("specialty") not in (None, slot["specialty"]) or bool(named and slot["doctor_id"] not in named)


def _change_time(turn, slot, rules, intent):
    """The reply when the message refuses or changes the time on offer ("wed is not possible", "after 11", "friday is better"), or None.

    Only another time is ever offered here: nothing is booked, and a day or time they refused is not offered again in this chat."""
    store, lang, t = turn.store, turn.lang, turn.t
    if intent not in TIME_INTENTS or CANCEL_RE.search(t) or MINE_RE.search(t) or MY_VISIT_RE.search(t) or _asks_for_other(turn, slot) \
            or (RESCHEDULE_RE.search(t) and turn.verified and store.patient_bookings(turn.patient["id"], turn.now)):
        return None
    if NOT_ABOUT_TIME.search(t):
        return None
    said = scheduling.time_answer(turn.text, turn.now, slot)
    pref, step = said["pref"], said["step"]
    wants = any(pref.values()) or step or any(v for v in said["rules"].values())
    # "is parking open on friday" is another question; one other word is fine when they refuse the very time on offer ("my wife can't do wednesday")
    hits = said["refuses"] and (step or not scheduling.fits(slot, said["rules"]))
    if not wants or len(said["unknown"]) > (1 if hits else 0):
        return None
    rules = scheduling.merge_rules(rules, said["rules"], pref)
    free = scheduling.to_come(store.find_free_slots(slot["specialty"], turn.now), turn.now)
    allowed = [s for s in free if not any(a and not scheduling.fits(s, {"avoid": [a]}) for a in rules["avoid"])]       # refused is refused; limits can bend
    pool = [s for s in allowed if scheduling.fits(s, rules)]
    if step:
        start = scheduling._dt(slot)
        pool = [s for s in pool if (scheduling._dt(s) < start if step == "earlier" else scheduling._dt(s) >= start + timedelta(hours=1))]
        if not pool and scheduling.fits(slot, rules):                    # nothing earlier (or later): say so and keep this one on offer
            return _keep_time(turn, slot, rules, say(lang, "appt_no_" + step, doctor=_dn(slot["doctor"]), when=scheduling.fmt_when(slot)))
    if not pool and any(a.get("doctor") for a in said["rules"]["avoid"]):
        rules["avoid"] = [a for a in rules["avoid"] if not a.get("doctor")]
        return _keep_time(turn, slot, rules, say(lang, "appt_only_doctor", doctor=_dn(slot["doctor"]), dept=slot["specialty"], when=scheduling.fmt_when(slot)))
    bent = not pool
    res = scheduling.choose(pool or allowed, pref, turn.now)
    new = res["slot"]
    if not new:
        turn.ctx_updates.update(offered_slot=None, offered_alts=None, topic="booking", shown_slot={"id": slot["id"], "rules": rules, "ask": _ask_again(turn), "declined": True})
        return ("IDENTITY_CHECK" if turn.awaits_check else "APPOINTMENT_DECLINED"), say(lang, "appt_none_fit", doctor=_dn(slot["doctor"]))
    why = say(lang, "appt_why_outside") if res["outside_window"] else say(lang, "appt_why_nearest") if bent or res["match"] == "nearest" else ""
    turn.ctx_updates["unknown_streak"] = None
    if turn.awaits_check:
        turn.ctx_updates["shown_slot"] = {"id": new["id"], "rules": rules, "ask": _ask_again(turn)}
        return _ask_id_for(turn, new, "" if res["outside_window"] else why)
    alts = _alts_for(res["alternatives"], pref)
    turn.ctx_updates.update(offered_slot=new["id"], offered_alts=[a["id"] for a in alts], slot_rules=rules, repeat_offer=None, topic="booking", specialty=new["specialty"], date_phrase=None if said["refuses"] else turn.slots.get("date_phrase"))
    return "APPOINTMENT_OFFERED", say(lang, "appt_offer", doctor=_dn(new["doctor"]), specialty=new["specialty"], when=scheduling.fmt_when(new), why=why, alts="")


def _ask_again(turn):
    return (turn.ctx.get("shown_slot") or {}).get("ask") or ("अपॉइंटमेंट बुक करें" if turn.lang == "Hindi" else "book an appointment")


def _keep_time(turn, slot, rules, text):
    if turn.awaits_check:
        turn.ctx_updates.update(shown_slot={"id": slot["id"], "rules": rules, "ask": _ask_again(turn)}, unknown_streak=None)
        return "IDENTITY_CHECK", text
    turn.ctx_updates.update(offered_slot=slot["id"], offered_alts=turn.ctx.get("offered_alts"), slot_rules=rules, topic="booking", unknown_streak=None)
    return "APPOINTMENT_OFFERED", text


def _shown_reply(turn, shown, intent):
    """An answer to a time that was named but is not a live offer: before the identity check, or just after a plain "no"."""
    slot = turn.store.get_slot(shown["id"])
    if not slot or _asks_for_other(turn, slot):
        return None
    yes = len(turn.t.split()) <= 8 and "?" not in turn.text and not nlu.is_thanks(turn.text) and not OFFER_OTHER.search(turn.t) and (nlu.yes_no(turn.text) == "yes" or bool(OFFER_YES.search(turn.t)))
    if intent in TIME_INTENTS and NOT_NOW.search(turn.t):
        turn.ctx_updates["shown_slot"] = None
        return "SMALLTALK", say(turn.lang, "person_declined")
    changed = _change_time(turn, slot, shown.get("rules"), intent)
    if changed and not (yes and (turn.ctx_updates.get("shown_slot") or {}).get("id") == slot["id"]):
        return changed
    if intent not in TIME_INTENTS:
        return None
    if yes and turn.awaits_check and not shown.get("declined"):
        turn.ctx_updates["shown_slot"] = shown
        return _ask_id_for(turn, slot)
    if (yes and shown.get("declined")) or (nlu.yes_no(turn.text) == "no" and len(turn.t.split()) <= 3):       # a yes to "which day?" names none
        turn.ctx_updates["shown_slot"] = {**shown, "declined": True}
        return ("IDENTITY_CHECK" if turn.awaits_check else "APPOINTMENT_DECLINED"), say(turn.lang, "appt_declined")
    if OFFER_OTHER.search(turn.t) and not NOT_ABOUT_TIME.search(turn.t) and len(turn.t.split()) <= 10:         # "not possible", "what other times do you have"
        free = [s for s in turn.store.find_free_slots(slot["specialty"], turn.now) if scheduling.fits(s, shown.get("rules") or {})]
        new = next(iter(scheduling.choose(free, {"date": scheduling._dt(slot).date(), "time": scheduling._dt(slot).time()}, turn.now)["alternatives"]), None)
        if new and turn.awaits_check:
            turn.ctx_updates["shown_slot"] = {**shown, "id": new["id"], "declined": None}
            return _ask_id_for(turn, new)
    return None


def _which_day(turn, slot, rules):
    """The message was not understood while a time was being agreed: ask about that, with two real days, instead of starting over."""
    free = [s for s in scheduling.to_come(turn.store.find_free_slots(slot["specialty"], turn.now), turn.now) if scheduling.fits(s, rules or {})]
    days = list(dict.fromkeys(scheduling.fmt_when(s).split(",")[0] for s in free))[:2]
    if not days:
        return None
    return say(turn.lang, "appt_which_day", doctor=_dn(slot["doctor"]), items=(" या " if turn.lang == "Hindi" else " or ").join(days))


def _see_doctor(turn, key, dept):
    """What to do instead of a nurse callback: the department that sees this, and a free time with its doctor. Never a cause, never advice."""
    lang, p = "Hindi" if nlu.hindi_safety_cues(turn.text) else turn.lang, turn.patient
    turn.withheld = turn.withheld or {"type": "symptom_report", "team": "", "priority": None, "reason": None, "message": turn.text}
    turn.ctx_updates.update(offered_slot=None, offered_alts=None, date_phrase=None)
    what = brief.complaint(turn.t, lang == "Hindi")
    kind = key
    if key == "see_symptom":
        # they were just sent to Emergency and name no other complaint ("I still feel bad"): a visit must not replace that
        kind = "see_hurting" if brief.their_own_pain(turn.t, what) else key if what else "see_after_danger" if "urgent" in turn.store.recent_intents(turn.conv_id) else "see_unwell"
    text = say(lang, kind, what=what)
    on_ward = turn.verified and not turn.awaits_check and p["stage"] == 6
    if on_ward and (turn.role == "family" or re.search(r"\bappointment\b|\bappt\b|\bbook\b|अपॉइंटमेंट", turn.t)):
        # they asked for a visit, or a relative may mean themselves: the ward first, and still the time that was offered before the check
        if key == "see_symptom":
            text = say(lang, "see_ward_first_family" if turn.role == "family" else "see_ward_first", what=what or ("तकलीफ़" if lang == "Hindi" else "trouble"), patient=p["name"].split()[0])
    elif on_ward:                                    # on the ward already: an outpatient visit makes no sense
        return "DOCTOR_SUGGESTED", text + " " + say(lang, "see_ward_doctor" if key.startswith("self_") else "see_inpatient")
    if turn.awaits_check:
        status, ask = turn.ask_identity("symptom_report")
        slot = _free_with(turn, dept)
        if status == "IDENTITY_CHECK" and slot:
            turn.lang, before = lang, turn.lang
            _s, ask = _ask_id_for(turn, slot)
            turn.lang = before
        return status, text + " " + ask
    if not turn.verified:
        return "DOCTOR_SUGGESTED", text + " " + say(lang, "see_department", dept=dept)
    turn.ctx_updates["specialty"] = dept
    pref = scheduling.parse_preference(turn.text, None, turn.now)
    status, offer = _offer(turn, dept, turn.slots.get("appointment_type") or "opd", pref)
    if status == "APPOINTMENT_OFFERED":
        slot = turn.store.get_slot(turn.ctx_updates["offered_slot"])
        status, offer = "DOCTOR_SUGGESTED", say(lang, "see_slot", doctor=_dn(slot["doctor"]), dept=dept, when=scheduling.fmt_near(slot, turn.now, lang))
    return status, text + " " + offer


def _complaint_department(turn, default):
    """From this message's words, else the complaint already being discussed ("what could be causing it?"), else `default`."""
    dept = self_service.department_for(turn.t, turn.slots.get("specialty"), _own_department(turn) if turn.verified else None)
    if dept:
        turn.ctx_updates["complaint_dept"] = dept
    return dept or turn.ctx.get("complaint_dept") or default


def _team_words(turn, team):
    """The team's name for a reply. Before the identity check only "care team": some names give away the patient's stage ("Discharge coordination")."""
    if self_service.on_request() and turn.awaits_check:
        return "केयर टीम" if turn.lang == "Hindi" else "care team"
    return team_name(turn.lang, team)


def _own_department(turn):
    """The treating department on the record; General Medicine for someone not verified, so their reply cannot reveal it."""
    own = turn.patient.get("specialty") or (public_demo.last_visit(turn.patient["id"]) or {}).get("department")
    return (scheduling.record_specialty(own) if turn.verified else None) or "General Medicine"


def _greeting(turn, intent):
    name = turn.patient["name"] if turn.lang == "Hindi" else turn.patient["name"].split()[0]     # English: first name only (house style)
    return "GREETING", say(turn.lang, "greeting", name=name)


def _open_answer(turn, slot=None, medical=True, visit=()):
    """Claude's own answer to a message no rule understood (ADR-024), or None: model off, unusable, or the message is about the visit on offer."""
    if not self_service.on_request():
        return None
    facts = []
    if demo.facts_on(turn.store.hospital):
        facts = demo.all_hospital_facts() + ["Doctors here: " + "; ".join(f"{_dn(d[1])} ({d[2]})" for d in scheduling.DOCTORS) + "."]
    others = [tok for q in turn.store.list_patients() if q["id"] != turn.patient["id"] for n in (q["name"], *nlu.devanagari_names(q))
              for tok in n.split() if tok.lower() not in nlu.COMMON_WORD_NAMES]
    got = llm_writer.answer(turn.text, turn.history(), turn.lang, _thanks_name(turn).strip(", "), facts, f"{turn.now:%A %d %B %Y}", others,
                            offer=f"{_dn(slot['doctor'])}, {scheduling.fmt_when(slot)}" if slot else "", visit=visit)
    if got == llm_writer.MEDICAL:
        return _clinical(turn, "clinical_question") if medical else None
    if not got or got == llm_writer.BOOKING:
        return None
    turn.store.audit(turn.patient["id"], turn.conv_id, None, "system", "reply.llm_answer", {"pending_visit": bool(slot)})
    return "OPEN_ANSWER", got


def _general(turn, intent):
    free = _open_answer(turn)
    if free:
        return free
    streak = int(turn.ctx.get("unknown_streak") or 0) + 1
    if streak >= 2:
        turn.open("human_requested", intent, assigned_to=demo.FRONT_DESK if demo.enabled() else None,
                  reason="The assistant could not understand two messages in a row (low confidence).")
        turn.ctx_updates["unknown_streak"] = None
        return "GENERAL_ESCALATED", say(turn.lang, "general_escalated", ack=turn.last_ack)
    turn.ctx_updates["unknown_streak"] = streak
    return "GENERAL_COORDINATION", say(turn.lang, "general")


def _human(turn, intent):
    if BILL_DISPUTE_RE.search(turn.t) and re.search(r"\b(bill|estimate|billing|charges?)\b|बिल", turn.t):
        turn.asked = True
        return _cost(turn, "cost")         # "the bill has gone over the estimate, I want someone from billing": the billing team, with the figures
    turn.asked = True
    if self_service.on_request():          # "talk to someone about my claim": the insurance desk, with the facts, not the general queue
        rest = turn.t
        for p in nlu.INTENT_PATTERNS["human"]:
            rest = re.sub(p, " ", rest)
        topic = classify_intent(rest)
        if topic in TOPICS_FOR_A_PERSON and (turn.verified or topic not in RECORD_INTENTS):
            status, reply = HANDLERS[topic](turn, topic)
            if turn.handoff is not None:   # a short reply may leave out that a request was opened: then say so
                return (status, reply) if self_service.CLAIMS_REQUEST.search(reply) else ("HANDOFF_PENDING", say(turn.lang, "human", team=_team_words(turn, turn.handoff["assigned_to"]), ack=turn.last_ack))
            about = {"cost": "billing_explanation", "afford": "billing_explanation", "insurance": "insurance_escalation"}.get(topic)
            if about:                      # the figures alone opened nothing, but they asked for a person: that desk, not the general queue
                h, _created = turn.open(about, intent)
                return "HANDOFF_PENDING", say(turn.lang, "human", team=_team_words(turn, h["assigned_to"]), ack=turn.last_ack)
    team = demo.FRONT_DESK if demo.enabled() else turn.patient["stage_owner"]
    h, created = turn.open("human_requested", intent, assigned_to=team)
    return "HANDOFF_PENDING", say(turn.lang, "human", team=_team_words(turn, h["assigned_to"]), ack=turn.last_ack)


def _consent(turn, intent):
    if self_service.on_request() and not turn.asked:
        return _see_doctor(turn, "self_consent", _complaint_department(turn, _own_department(turn)))
    turn.open("consent_discussion", intent)
    return "DOCTOR_ESCALATION", say(turn.lang, "consent", ack=turn.last_ack)


def _treatment_decision(turn, intent):
    if self_service.on_request() and not turn.asked:
        return _see_doctor(turn, "self_treatment_decision", _complaint_department(turn, _own_department(turn)))
    turn.open("treatment_decision_question", intent)
    return "TREATMENT_DECISION_ESCALATION", say(turn.lang, "treatment_decision", ack=turn.last_ack)


def _clinical(turn, intent):
    if self_service.on_request() and not turn.asked:
        return _see_doctor(turn, "see_clinical", _complaint_department(turn, _own_department(turn)))
    turn.open("clinical_question", intent)
    return "CLINICAL_ESCALATION", _say_safety(turn.lang, turn.text, "clinical" if nlu.asks_advice(turn.text) else "clinical_note", ack=turn.last_ack)


def _symptom(turn, intent):
    ctx = turn.ctx
    day = ctx.get("awaiting_checkin")
    if self_service.on_request() and not turn.asked:
        if day:                            # nobody was called, so it is not ESCALATED: their own words are kept for the care team to read
            turn.store.set_followup(turn.patient["id"], int(day), "COMPLETED", f"Patient-reported (verbatim): {turn.text}")
            turn.ctx_updates["awaiting_checkin"] = None
        if turn.slots.get("dental"):
            turn.ctx_updates.update(offered_slot=None, offered_alts=None)
            return "DOCTOR_SUGGESTED", say(turn.lang, "see_dental")
        return _see_doctor(turn, "see_symptom", _complaint_department(turn, "General Medicine"))
    h, created = turn.open("symptom_report", intent)                      # team by journey stage: the manifest's team_by_stage
    if turn.slots.get("specialty_unclear"):  # do not lose the "which doctor?" question
        turn.open("specialty_unclear", intent)
    if day:
        turn.store.set_followup(turn.patient["id"], int(day), "ESCALATED", turn.text)
        turn.ctx_updates["awaiting_checkin"] = None
    turn.ctx_updates.update(offered_slot=None, offered_alts=None)      # a later "ok" must not book an offer made before the symptom was reported
    reply = say(turn.lang, "symptom", ref=h["id"], owner=_owner_label(h), due=fmt_due(h["due_at"]))
    if wants_new_booking(turn.t):          # they also asked for an appointment: the nurse callback stays, and the right department's slots are offered
        if not turn.slots.get("specialty"):
            turn.slots["complaint_unmapped"] = True      # no department named here: ask which one, never the record's or an earlier one
        status, offer = _appointment(turn, "appointment")
        return (status if status == "APPOINTMENT_OFFERED" else "SYMPTOM_ESCALATION"), reply + "\n\n" + offer
    return "SYMPTOM_ESCALATION", reply


BOOKING_ASK = re.compile(r"\b(appointment|appt|book|booking|consultation|checkup|check-up)\b|\b(see|need|want|get) (a|the) (doctor|specialist)\b|अपॉइंटमेंट|dikhana|दिखाना")


def wants_new_booking(t: str) -> bool:
    """An explicit request for a NEW appointment (not cancelling, moving or asking about an existing one)."""
    return bool(BOOKING_ASK.search(t)) and not (CANCEL_RE.search(t) or RESCHEDULE_RE.search(t) or MINE_RE.search(t))


def _missed_checkin(turn, intent):
    turn.open("missed_followup", intent, reason="Patient/family reports a missed recovery check-in.")
    return "MISSED_CHECKIN_ESCALATION", say(turn.lang, "missed_checkin", ack=turn.last_ack)


def _missed_medicine(turn, intent):
    if self_service.on_request() and not turn.asked:
        return _see_doctor(turn, "see_missed_med", _own_department(turn))
    turn.open("missed_followup", intent, reason="Patient/family reports missed medicines or cycles.")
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


def _domain_gate(turn, domain: str, intent: str):
    """None when this hospital's adapter for `domain` gave usable facts. Otherwise AskNone must not answer from data: it says it
    cannot see the information (or that staff provide it), and opens an owned request to the domain's owner team (ADR-008)."""
    info = (turn.patient.get("data_domains") or {}).get(domain)
    if not info or info["status"] == ports.AVAILABLE:
        return None
    staff = info["status"] == ports.STAFF_TASK
    reason = (f"{domain.capitalize()} information is provided by staff at this hospital (staff_entered): a person must reply." if staff
              else f"{domain.capitalize()} information is not available to AskNone ({info['status']}: {info['reason']}).")
    h, _created = turn.open(f"{domain}_information_request", intent, assigned_to=info["owner_team"], reason=reason)
    key = "info_staff_task" if staff else "info_unavailable"
    return ("DATA_STAFF_TASK" if staff else "DATA_UNAVAILABLE",
            say(turn.lang, key, what=sub(turn.lang, "what_domain", domain), team=team_name(turn.lang, h["assigned_to"]), ack=turn.last_ack))


def _status_text(turn, domain, value):
    if ports.domain_status(turn.patient, domain) != ports.AVAILABLE:
        return say(turn.lang, "status_unavailable")
    return value or say(turn.lang, "note_none")


def _insurance(turn, intent):
    p, t, lang = turn.patient, turn.t, turn.lang
    status = _status_text(turn, "insurance", p.get("insurance_status"))
    detail = p.get("insurance_detail") or ""
    if INS_PREAUTH_RE.search(t) and "status" not in t:
        turn.open("insurance_preapproval_request", intent)
        return "INSURANCE_PREAPPROVAL_REQUEST", say(lang, "insurance_preapproval", ack=turn.last_ack)
    if INS_REJECT_RE.search(t):
        turn.open("insurance_escalation", intent)
        return "INSURANCE_ESCALATION", say(lang, "insurance_escalation", status=status, detail=detail, ack=turn.last_ack)
    if INS_ENHANCE_RE.search(t):
        turn.open("insurance_enhancement", intent)
        return "INSURANCE_ENHANCEMENT", say(lang, "insurance_enhancement", ack=turn.last_ack)
    if INS_COVER_RE.search(t) and not (self_service.on_request() and re.search(r"\b(documents?|papers?)\b", t)):
        turn.open("insurance_coverage_question", intent)
        return "INSURANCE_COVERAGE_QUESTION", say(lang, "insurance_coverage", ack=turn.last_ack)
    if INS_DELAY_RE.search(t):
        turn.open("insurance_followup", intent)
        return "INSURANCE_FOLLOWUP", say(lang, "insurance_followup", status=status, ack=turn.last_ack)
    if turn.slots.get("insurance_type") or re.search(r"\b(my|our) insurance is\b|\bi have (an? )?(insurance|policy|cover)", t):
        kind = turn.ctx_updates.get("insurance_type") or turn.ctx.get("insurance_type") or "type not yet specified"
        extra = say(lang, "insurance_extra_employer") if "employer" in kind else ""
        return "INSURANCE_COLLECTED", say(lang, "insurance_collect", kind=kind, extra=extra, docs=_docs_text(p, lang))
    gated = _domain_gate(turn, "insurance", intent)
    if gated:
        return gated
    if not p.get("insurance_status"):
        return "INSURANCE_STATUS", say(lang, "insurance_none")
    missing = p["facts"].get("insurance_missing_docs") or []
    if self_service.on_request():
        return "INSURANCE_STATUS", say(lang, "ins_status", status=str(status).rstrip("."), tail=say(lang, "ins_needed", docs=", ".join(missing)) if missing else say(lang, "ins_decides"))
    docs_part = f" Still needed: {', '.join(missing)}." if missing else ""      # only mention documents when something is missing
    return "INSURANCE_STATUS", say(lang, "insurance_status", status=str(status).rstrip("."), detail=detail, detail_part="",
                                   docs=_docs_text(p, lang), docs_part=docs_part,
                                   next_update=str(_status_text(turn, "visit", p.get("next_update"))).rstrip("."))


# ---- cost
def _price(turn) -> str:
    """Listed hospital rates for a priced item or a consultation the patient names (or for the department of a slot just offered).

    Empty when the question is about the patient's own bill. Opens no request: it is general price information.
    """
    lang, t = turn.lang, turn.t
    q = tariff.lookup(t, nlu.extract_slots(t).get("specialty"))
    offered = turn.store.get_slot(turn.ctx["offered_slot"]) if turn.ctx.get("offered_slot") else None
    dept = (offered or {}).get("specialty") or turn.ctx.get("specialty")        # the department being discussed
    unnamed = (q is None and offered and not re.search(tariff.OWN_BILL, t)) or (q and q["generic_opd"])
    if unnamed and dept in tariff.CONSULT:
        q = {"items": [], "consult": (dept, *tariff.CONSULT[dept]), "generic_opd": False}
    if q is None:
        return ""
    if q["generic_opd"]:
        turn.ctx_updates["fee_asked"] = True             # we ask "which department?": a bare department name next is that answer
    return tariff.quote_text(lang, q)


def _brief_bill(turn):
    """The figures on record in one sentence, and the one detail the question asked for."""
    p, lang, f, t = turn.patient, turn.lang, turn.patient["facts"], turn.t
    bill, est = p.get("running_bill_inr"), p.get("estimate_inr")
    head = say(lang, "bill_both" if bill is not None and est is not None else "bill_only" if bill is not None else "bill_estimate", bill=_money(bill, lang), estimate=_money(est, lang))
    if f.get("deposit_inr") is not None and re.search(r"deposit|advance|जमा|डिपॉज़िट|एडवांस", t):
        return say(lang, "bill_deposit", amount=_money(f["deposit_inr"], lang)) + " " + head
    if f.get("package_inclusions") and re.search(r"includ|cover|package|शामिल|पैकेज", t):
        return head + " " + say(lang, "bill_includes", items=", ".join(f["package_inclusions"]))
    if f.get("room_rent_note") and re.search(r"room|rent|deduct", t):
        return head + " " + brief.sentences(f["room_rent_note"])[0]
    return head + " " + say(lang, "bill_note")


def _cost(turn, intent):
    p, t, lang, f = turn.patient, turn.t, turn.lang, turn.patient["facts"]
    if COST_ADJUST_RE.search(t):
        turn.open("billing_adjustment_request", intent)
        return "COST_ADJUSTMENT_REQUEST", say(lang, "cost_adjust", ack=turn.last_ack)
    priced = "" if BILL_DISPUTE_RE.search(t) else _price(turn)      # "I dispute this package price" disputes it, it does not ask it
    if priced:
        return "PRICE_INFORMATION", priced
    if turn.awaits_check:                  # also reached from _human: "the bill is over the estimate, I want someone"
        return turn.ask_identity(intent)
    gated = _domain_gate(turn, "billing", intent)
    if gated:
        return gated
    if p.get("estimate_inr") is None and p.get("running_bill_inr") is None:
        turn.open("billing_explanation", intent, reason="No estimate or bill is recorded for this patient.")
        return "COST_NOT_AVAILABLE", say(lang, "cost_none", ack=turn.last_ack)
    dispute = bool(COST_DISPUTE_RE.search(t) or BILL_DISPUTE_RE.search(t))
    if self_service.on_request():
        reply = _brief_bill(turn)
        if dispute:
            turn.open("billing_explanation", intent)
            return "BILLING_ESCALATION", reply if turn.withheld else brief.sentences(reply)[0] + " " + say(lang, "cost_routed", ack=turn.last_ack)
        return "BILLING_INFORMATION", reply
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
    reply = say(turn.lang, "afford", ack=turn.last_ack)
    if demo.enabled():          # the hospital's own cost-help facts (EMI, schemes, financial counsellor) go with the handoff
        reply += "\n\n" + demo_data.HOSPITAL["payment_help"][1 if turn.lang == "Hindi" else 0]
    return "AFFORDABILITY_ESCALATION", reply


# ---- waiting
def _waiting(turn, intent):
    p, t, lang, f = turn.patient, turn.t, turn.lang, turn.patient["facts"]
    # Each branch reads one data domain (ADR-008/011). A domain the hospital cannot provide is stated as not available and the
    # request still goes to a person; a blank value is never presented as "none" or "no delay".
    if re.search(r"\b(surgery|operation|ot|operating)\b", t):
        turn.open("surgery_schedule_query", intent)
        return "SURGERY_SCHEDULE_ESCALATION", say(lang, "waiting_surgery", note=_status_text(turn, "inpatient", f.get("surgery_note")),
                                                  ack=turn.last_ack)
    if re.search(r"\b(report|reports|result|results|scan|mri|ct|x-?ray|lab|blood test)\b", t) or (self_service.on_request() and re.search(r"रिपोर्ट|जांच|टेस्ट", t)):
        note = f.get("diagnostics_note")
        if note and not re.search(r"delay\w*|late|still|not (yet )?(received|come|ready|here)|coming|waiting", t):
            return "DIAGNOSTICS_UPDATE", say(lang, "diag_info", note=note)
        turn.open("report_delay", intent)
        return "REPORT_DELAY_ESCALATION", say(lang, "waiting_report", note=_status_text(turn, "diagnostics", note), ack=turn.last_ack)
    visit_ok = ports.domain_status(p, "visit") == ports.AVAILABLE
    minutes = f.get("delay_minutes")
    reported = re.search(r"(\d+)\s*(hours?|hrs?|minutes?|mins?)", t)
    reported_min = None
    if reported:
        reported_min = int(reported.group(1)) * (60 if reported.group(2).startswith("h") else 1)
    effective = max([m for m in (minutes, reported_min) if m is not None], default=None)
    queue = (f.get("queue_note") or say(lang, "waiting_none")) if visit_ok else say(lang, "status_unavailable")
    if self_service.on_request():
        queue = brief.sentences(queue)[0].rstrip(".")
    appt, nxt = _status_text(turn, "visit", p.get("appointment_status")), _status_text(turn, "visit", p.get("next_update"))
    reply = say(lang, "waiting", appt=appt, queue=queue, next_update=nxt, owner=p["stage_owner"], extra="")
    limit = turn.store.hospital.wait_escalation_minutes
    if effective is not None and effective > limit:
        who = "recorded" if effective == minutes else "patient-reported"
        turn.open("delay_escalation", intent, reason=f"{who.capitalize()} delay of {effective} min exceeds the {limit} min threshold.")
        return "WAITING_ESCALATION", say(lang, "waiting", appt=appt, queue=queue, next_update=nxt, owner=p["stage_owner"],
                                          extra=say(lang, "waiting_delay", minutes=effective, ack=turn.last_ack))
    if not visit_ok:                       # no visit data from this hospital: state it and route to the visit desk (not "no delay")
        return _domain_gate(turn, "visit", intent)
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


OFFER_YES = re.compile(r"^(yes|yeah|yep|yup|sure|ok|okay|please do|go ahead|book it|confirm|that works|sounds good|haan|han|theek hai|thik hai|book kar)\b|ठीक है|कन्फर्म|कन्फ़र्म|बुक कर|\b(book (it|that|this)|confirm (it|that|this)|that works|sounds good|go ahead)\b|(?<!\S)(?:हाँ|हां)")          # a word of its own: कहाँ ("where") also contains it
OFFER_OTHER = re.compile(r"^(no|nope|nah)\b|\b(another|other|different|new) (time|slot|day|date|appointment|doctor)s?\b|\b(something|anything) else\b|\b(later|earlier)\b|\b(not that|doesn'?t work|doesnt work|won'?t work)\b|\b(can'?t|cannot|can not) (make it|come|do)\b|\b(not available|unavailable|busy)\b|\bnot (possible|free|convenient|suitable)\b|\bwon'?t be possible\b|\bdoesn'?t suit\b|\bother (times?|slots?)\b|^नहीं")
THANKS_FIRST = re.compile(r"^(thanks|thank you|धन्यवाद|शुक्रिया)")
MINE_RE = re.compile(r"\b(when|what time|what day|which doctor|do i have|what'?s|whats|show|check|view|list)\b.{0,30}\bappointments?\b|\bmy (next |upcoming )?appointments?\b.{0,20}\b(time|date|details|status|confirmed|with)\b|\bmy (next |upcoming )?appointments?\b\s*\??$")
CANCEL_RE = re.compile(r"\bcancel\b")
# "what time is my visit", "whats my appt date": wider than MINE_RE, used only with self-service on
MY_VISIT_RE = re.compile(r"\b(did|have) i (already )?book(ed)?\b|\btime of my .{0,20}(visit|appointment|appt)\b|\bmy (next |upcoming |current )?(appointment|appointmnt|appt|visit|booking)\b|\bam i booked\b|\b(which|what) doctor (am i|do i|will i)\b|मेर[ाी] (विज़िट|विजिट|अपॉइंटमेंट|बुकिंग)|\bmer[ai] (visit|appointment|booking)\b")
RESCHEDULE_RE = re.compile(r"\b(reschedule|re-schedule|postpone|move|change|shift)\b")


def _dn(name: str) -> str:
    return name.replace(" (demo)", "")


def _clear_booking_context(turn):
    for k in ("offered_slot", "offered_alts", "offered_type", "reschedule_of", "topic", "specialty", "date_phrase", "appointment_type", "slot_rules", "shown_slot"):
        turn.ctx_updates[k] = None


SHOWN_ALTERNATIVES = 2      # at most two other times in a reply; the rest stay available for "another time"


def _alts_for(alternatives, pref):
    """Alternatives on or after the requested day come first (stable); earlier days only after them."""
    ref = pref.get("date") or (pref.get("range") or (None,))[0]
    if not ref:
        return list(alternatives)
    return [a for a in alternatives if scheduling._dt(a).date() >= ref] + [a for a in alternatives if scheduling._dt(a).date() < ref]


def _shown_alts(ordered, pref):
    """At most SHOWN_ALTERNATIVES; when the patient asked for a day, earlier days are shown only if nothing on/after it is free."""
    ref = pref.get("date") or (pref.get("range") or (None,))[0]
    later = [a for a in ordered if not ref or scheduling._dt(a).date() >= ref]
    return (later or ordered)[:SHOWN_ALTERNATIVES]


def _alts_text(alternatives, offered, lang):
    """'Thu 10 Dec, 9:30 AM or Fri 11 Dec, 9:00 AM': the doctor is named only when it differs from the offered slot's doctor."""
    parts = [scheduling.fmt_when(a) + ("" if a["doctor"] == offered["doctor"] else f" ({_dn(a['doctor'])})") for a in alternatives]
    if lang != "Hindi" and len(parts) == 2:
        return " or ".join(parts)
    return ", ".join(parts)


def _offer(turn, specialty, appt_type, pref, prefix=""):
    """Offer the best free slot (never book it). The offer is remembered in the conversation context until the patient answers."""
    store, lang = turn.store, turn.lang
    free = store.find_free_slots(specialty, turn.now)
    named = {d[0] for d in demo._named_doctors(turn.t) if d[2] == specialty} if re.search(r"\bdr\b|doctor|डॉ", turn.t) else set()
    free = [s for s in free if s["doctor_id"] in named] or free       # "with Dr Anil Rao": his slots, not a colleague's earlier one
    shown = turn.ctx.get("shown_slot") if turn.identity == "ok" else None
    said = scheduling.time_answer(turn.text, turn.now)
    if said["refuses"]:                                               # "a skin doctor, but not on wednesday"
        pref, turn.ctx_updates["date_phrase"] = said["pref"], None
    rules = scheduling.merge_rules((shown or {}).get("rules") or turn.ctx.get("slot_rules"), said["rules"], pref)
    free = [s for s in free if scheduling.fits(s, rules)] or free
    res = scheduling.choose(free, pref, turn.now)
    turn.ctx_updates.update(slot_rules=rules, shown_slot=None)
    held = next((s for s in free if shown and not shown.get("declined") and s["id"] == shown["id"]), None)
    if held:                                                          # the time they chose before the identity check
        at = scheduling._dt(held)
        res = {**scheduling.choose(free, {"date": at.date(), "time": at.time()}, turn.now), "slot": held, "match": "exact"}
    if not res["slot"]:
        turn.open("appointment_coordination", "appointment", reason=f"No free {specialty} slot in the next {scheduling.WINDOW_DAYS} days; scheduling team to find a time.")
        for k in ("offered_slot", "offered_alts"):
            turn.ctx_updates[k] = None
        return "APPOINTMENT_NO_SLOT", prefix + say(lang, "appt_none", specialty=specialty, ack=turn.last_ack)
    slot = res["slot"]
    why = say(lang, "appt_why_outside") if res["outside_window"] else (
        say(lang, "appt_why_earliest") if res["match"] == "earliest" else say(lang, "appt_why_nearest") if res["match"] == "nearest" else "")
    ordered = _alts_for(res["alternatives"], pref)       # remembered, but shown only once the patient says this time doesn't suit them
    first = _shown_alts(ordered, pref)                   # times on or after the day they asked for come first
    ordered = first + [a for a in ordered if a not in first]
    turn.ctx_updates.update(offered_slot=slot["id"], offered_alts=[a["id"] for a in ordered], offered_type=appt_type, repeat_offer=None, topic="booking")
    return "APPOINTMENT_OFFERED", prefix + say(lang, "appt_offer", doctor=_dn(slot["doctor"]), specialty=slot["specialty"], when=scheduling.fmt_when(slot), why=why, alts="")


def _appointment(turn, intent):
    """Find a free slot with the right doctor and offer it; a "yes" (handled in _slot_reply) books it. Only a verified requester can book."""
    store, p, lang, t = turn.store, turn.patient, turn.lang, turn.t
    _slot_text(turn, lang)
    c = {**turn.ctx, **turn.ctx_updates}
    turn.ctx_updates["topic"] = "booking"
    if not turn.verified:
        return turn.ask_identity(intent, "appt_verify")
    bookings = store.patient_bookings(p["id"], turn.now)
    pref = scheduling.parse_preference(turn.text, c.get("date_phrase"), turn.now)

    if CANCEL_RE.search(t):
        turn.ctx_updates["topic"] = None
        if not bookings:
            return "APPOINTMENT_CANCEL", say(lang, "appt_cancel_none")
        pick = [b for b in bookings if pref["date"] and scheduling._dt(b).date() == pref["date"]] if len(bookings) > 1 else bookings
        if len(pick) != 1:
            lines = "\n".join(say(lang, "appt_mine_line", doctor=_dn(b["doctor"]), specialty=b["specialty"], when=scheduling.fmt_when(b)) for b in bookings)
            return "APPOINTMENT_CANCEL", say(lang, "appt_cancel_which", lines=lines)
        store.cancel_booking(pick[0]["id"], p["id"], turn.now)
        return "APPOINTMENT_CANCEL", say(lang, "appt_cancelled", doctor=_dn(pick[0]["doctor"]), when=scheduling.fmt_when(pick[0]))

    if self_service.on_request() and lang != "Hindi" and (MINE_RE.search(t) or MY_VISIT_RE.search(t)) and not (scheduling_wants_new(t) or RESCHEDULE_RE.search(t)):
        got = demo._my_appointment(turn)               # the bookings, else the visit on the record
        if got:
            return got
    if (MINE_RE.search(t) or (self_service.on_request() and MY_VISIT_RE.search(t) and not RESCHEDULE_RE.search(t))) and not scheduling_wants_new(t):
        if not bookings:
            return "APPOINTMENT_STATUS", say(lang, "appt_mine_none")
        lines = "\n".join(say(lang, "appt_mine_line", doctor=_dn(b["doctor"]), specialty=b["specialty"], when=scheduling.fmt_when(b)) for b in bookings)
        return "APPOINTMENT_STATUS", say(lang, "appt_mine", lines=lines)
    old = None
    if RESCHEDULE_RE.search(t) and bookings:
        old = bookings[0]
        turn.ctx_updates["reschedule_of"] = old["id"]
    if turn.slots.get("complaint_unmapped") and not turn.slots.get("specialty"):
        turn.ctx_updates["specialty"] = None          # the new complaint beats any specialty remembered from earlier or from the record
        return "APPOINTMENT_NEEDS_SPECIALTY", (say(lang, "appt_no_dental") if turn.slots.get("dental") else "") + say(lang, "appt_ask_specialty")
    specialty = c.get("specialty") if c.get("specialty") in scheduling.SPECIALTIES else None
    prefix = ""      # corrections (e.g. a new day) are not announced: the new offer itself shows the change (still audited above)
    if not specialty and old:
        specialty = old["specialty"]
    if not specialty:
        specialty = scheduling.record_specialty(p.get("specialty"))
        if specialty:
            prefix += say(lang, "appt_from_record", specialty=specialty)
            turn.ctx_updates["specialty"] = specialty
    if not specialty:
        return "APPOINTMENT_NEEDS_SPECIALTY", prefix + say(lang, "appt_ask_specialty")
    return _offer(turn, specialty, c.get("appointment_type") or "opd", pref, prefix)


def scheduling_wants_new(t: str) -> bool:
    return bool(re.search(r"\b(book|schedule|arrange|rebook)\b|\b(want|need|like|looking) (to (see|meet|consult)|an? (new |another )?appointment)", t))


ORDINALS = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2}


def _model_picked_slot(turn, slot_id):
    cands = [s for s in (turn.store.get_slot(i) for i in [slot_id] + list(turn.ctx.get("offered_alts") or [])) if s and s["status"] == "free"]
    labels = [f"{_dn(s['doctor'])}, {scheduling.fmt_when(s)}" for s in cands]
    n = llm_router.pick_option(turn.text, labels)
    return cands[n - 1]["id"] if n else None


def _extreme_slot(turn, slot_id):
    """"the later one" / "the earlier one": the latest or earliest of the slots shown (checked before OFFER_OTHER, where "later" means "another time")."""
    m = re.search(r"\bthe (later|latest|earlier|earliest) (one|slot|option)\b", turn.t)
    cands = [s for s in (turn.store.get_slot(i) for i in [slot_id] + list(turn.ctx.get("offered_alts") or [])) if s and s["status"] == "free"]
    if not m or len(turn.t.split()) > 10 or "?" in turn.text or not cands:
        return None
    pick = max if m.group(1).startswith("late") else min
    return pick(cands, key=lambda s: s["start_at"])["id"]


def _picked_slot(turn, slot_id):
    """The pending slot the patient is accepting by clock time or position ("book 2:30", "2:30 pm please", "the second one"), or None.

    Candidates are only the slot just offered and its listed alternatives, in the order shown, and each must still be free.
    A clock time or position that matches several or none of them returns None (the caller then asks or lets the model choose).
    """
    store, t = turn.store, turn.t
    cands = [s for s in (store.get_slot(i) for i in [slot_id] + list(turn.ctx.get("offered_alts") or [])) if s and s["status"] == "free"]
    if len(t.split()) > 10 or "?" in turn.text or not cands:
        return None
    hh = mm = None
    pref = scheduling.parse_preference(turn.text, None, turn.now)
    if pref["time"]:
        hh, mm = pref["time"].hour, pref["time"].minute
    elif (m := re.search(r"\b(\d{1,2}):(\d{2})\b", t)):
        hh, mm = int(m.group(1)), int(m.group(2))
        hh += 12 if 1 <= hh <= 6 else 0                       # in a clinic "2:30" means 2:30 pm
    if hh is not None:
        hit = [s for s in cands if s["start_at"][11:16] == f"{hh:02d}:{mm:02d}" and (not pref["date"] or s["start_at"][:10] == pref["date"].isoformat())]
        return hit[0]["id"] if len(hit) == 1 else None
    # "first time here" and "a second opinion" are not picks: the ordinal must name the option ("the second one") or be the whole message
    m = re.search(r"\b(first|1st|second|2nd|third|3rd)\s+(one|slot|option|time slot)\b|^(?:the )?(first|1st|second|2nd|third|3rd)(?: please| one)?[.! ]*$", t)
    if m:
        k = ORDINALS[m.group(1) or m.group(3)]
        return cands[k]["id"] if k < len(cands) else None
    return None


ACCEPT_LONG = re.compile(r"\b(book|confirm) (it|that|this|the (slot|appointment))\b|\bgo ahead\b|\bplease book\b|\bbook (it|that) (please|for me)\b")
NEG_BOOK = re.compile(r"\b(don'?t|do not|not|never)\s+(book|confirm)\b")


def _long_yes(turn, slot_id):
    """A long message that clearly accepts the offered slot ("Tuesday morning works, ... so I'd rather not rush. Please book it.").
    Only when it names no other day, part of day or clock time than the slot on offer, asks nothing and negates nothing."""
    t, text = turn.t, turn.text
    slot = turn.store.get_slot(slot_id)
    if not slot or "?" in text or not ACCEPT_LONG.search(t) or OFFER_OTHER.search(t) or NEG_BOOK.search(t):
        return False
    pref = scheduling.parse_preference(text, None, turn.now)
    start = slot["start_at"]
    hour = int(start[11:13])
    if pref["date"] and pref["date"].isoformat() != start[:10]:
        return False
    if pref["time"] and start[11:16] != pref["time"].strftime("%H:%M"):
        return False
    part = pref["part"]
    if part and not ((part == "morning" and hour < 13) or (part == "afternoon" and 14 <= hour < 16) or (part == "evening" and hour >= 16)):
        return False
    return True


def _slot_reply(turn, slot_id, intent="general_coordination"):
    """Answer to a pending offer. Returns (status, reply), or None to let the message be routed normally (the offer is then dropped)."""
    store, p, lang, text, t = turn.store, turn.patient, turn.lang, turn.text, turn.t
    short = len(t.split()) <= 8 and "?" not in text
    slot = store.get_slot(slot_id)
    if slot and _asks_for_other(turn, slot):
        turn.ctx_updates.update(offered_slot=None, offered_alts=None)
        return None
    # yes_no counts "thanks" as "resolved"; it is not a yes to a booking ("thank you but Friday is better")
    is_yes = short and ((nlu.yes_no(text) == "yes" and not THANKS_FIRST.search(t)) or bool(OFFER_YES.search(t))) and not OFFER_OTHER.search(t)
    is_yes = is_yes or (not short and _long_yes(turn, slot_id))
    picked = _extreme_slot(turn, slot_id) or (None if OFFER_OTHER.search(t) else _picked_slot(turn, slot_id))
    if picked is None and not is_yes and short and not OFFER_OTHER.search(t):
        picked = _model_picked_slot(turn, slot_id)         # optional: the model may only choose among the pending slots, never invent one
    if picked is not None:
        slot_id, is_yes = picked, True
    said = scheduling.time_answer(text, turn.now, slot) if slot else None
    other = said and (said["refuses"] or (is_yes and picked is None and not _same_time(slot, said)) or (not is_yes and picked is None))
    if other and self_service.on_request() and NOT_NOW.search(t) and not said["refuses"]:
        turn.ctx_updates.update(offered_slot=None, offered_alts=None, topic=None)
        return "SMALLTALK", say(lang, "person_declined")
    changed = _change_time(turn, slot, turn.ctx.get("slot_rules"), intent) if other and turn.verified else None
    if changed:
        return changed
    if is_yes:
        if not turn.verified:
            return turn.ask_identity("appointment", "appt_verify")
        return _confirm_booking(turn, slot_id)
    if short and OFFER_OTHER.search(t) and not NOT_ABOUT_TIME.search(t):
        wants_other = bool(re.search(r"\b(another|other|different|new|something|anything|later|earlier|not that|doesn'?t|doesnt|won'?t|can'?t|cannot|can not|unavailable|not available|not possible|not free|not convenient|not suitable|busy)\b", t))
        alts = list(turn.ctx.get("offered_alts") or []) if wants_other else []     # a plain "no" asks for a preference instead
        free = [s for s in (store.get_slot(i) for i in alts) if s and s["status"] == "free" and scheduling.fits(s, turn.ctx.get("slot_rules") or {})]
        if free and self_service.on_request():         # the same in two short sentences
            nxt, rest = free[0], free[1:]
            shown = _alts_text(rest[:SHOWN_ALTERNATIVES], nxt, lang)
            turn.ctx_updates.update(offered_slot=nxt["id"], offered_alts=[r["id"] for r in rest], repeat_offer=None, topic="booking")
            return "APPOINTMENT_OFFERED", say(lang, "appt_offer_alts" if shown else "appt_offer", doctor=_dn(nxt["doctor"]), specialty=nxt["specialty"], when=scheduling.fmt_when(nxt), why="", alts=shown)
        if free:                         # they can't make it: now offer the next time and show the other free ones
            nxt, rest = free[0], free[1:]
            shown = _alts_text(rest[:SHOWN_ALTERNATIVES], nxt, lang)
            turn.ctx_updates.update(offered_slot=nxt["id"], offered_alts=[r["id"] for r in rest], repeat_offer=None, topic="booking")
            return "APPOINTMENT_OFFERED", say(lang, "appt_offer", doctor=_dn(nxt["doctor"]), specialty=nxt["specialty"], when=scheduling.fmt_when(nxt), why="",
                                              alts=say(lang, "appt_alts", items=shown) if shown else "")
        turn.ctx_updates.update(offered_slot=None, offered_alts=None, topic="booking", shown_slot={"id": slot_id, "rules": turn.ctx.get("slot_rules"), "declined": True})
        return "APPOINTMENT_DECLINED", say(lang, "appt_declined")
    turn.ctx_updates.update(offered_slot=None, offered_alts=None)       # anything else: drop the offer and route the message normally
    return None


def _same_time(slot, said):
    """A yes that names a day or time only counts for the time on offer ("yes, friday" must not book Wednesday)."""
    at, pref = scheduling._dt(slot), said["pref"]
    return not said["step"] and (not pref["date"] or pref["date"] == at.date()) and (not pref["time"] or pref["time"] == at.time()) and not pref["range"] and scheduling.fits(slot, said["rules"])


def _confirm_booking(turn, slot_id):
    store, p, lang, ctx = turn.store, turn.patient, turn.lang, turn.ctx
    slot = store.get_slot(slot_id)
    if slot and store.book_slot(slot_id, p["id"], ctx.get("offered_type") or "opd", turn.now):
        old = ctx.get("reschedule_of")
        if old:
            store.cancel_booking(old, p["id"], turn.now)
        _clear_booking_context(turn)
        if public_demo.last_visit(p["id"]):                     # the hosted demo tells what happens after this visit (ADR-026)
            texts = [normalize(m["body"]) for m in turn.history() if m["sender"] == "patient"]
            turn.ctx_updates.update(visit_asked=None, journey=sim_journey.start(texts, bool(ctx.get("same_visit")), slot["specialty"], _dn(slot["doctor"]), scheduling.fmt_when(slot), slot["start_at"][:10], ctx.get("journey")))
        key = "appt_moved" if old else "appt_booked"
        return "APPOINTMENT_BOOKED", say(lang, key, doctor=_dn(slot["doctor"]), specialty=slot["specialty"], when=scheduling.fmt_when(slot), name=_thanks_name(turn))
    # lost the race: someone else took it. Offer the next free slot instead of ever claiming a booking.
    specialty = (slot or {}).get("specialty") or scheduling.record_specialty(p.get("specialty"))
    res = scheduling.choose(store.find_free_slots(specialty, turn.now), {"date": None, "range": None, "part": None, "time": None}, turn.now) if specialty else {"slot": None}
    if res["slot"]:
        nxt = res["slot"]
        turn.ctx_updates.update(offered_slot=nxt["id"], offered_alts=[a["id"] for a in res["alternatives"]], repeat_offer=None)
        return "APPOINTMENT_OFFERED", say(lang, "appt_taken", doctor=_dn(nxt["doctor"]), when=scheduling.fmt_when(nxt))
    turn.ctx_updates.update(offered_slot=None, offered_alts=None)
    turn.open("appointment_coordination", "appointment", reason="Offered slot was taken and no other slot is free; scheduling team to find a time.")
    return "APPOINTMENT_NO_SLOT", say(lang, "appt_none", specialty=specialty or "", ack=turn.last_ack)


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
    info = turn.store.hospital.hospital_info
    directions = info["directions"] or say(lang, "info_not_loaded")
    stay = info["accommodation"] or say(lang, "stay_none")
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
        info = turn.store.hospital.hospital_info.get(hkey)
        text = info if info else say(lang, "info_not_loaded")
        turn.open("logistics_request", intent, reason=f"Practical request: {what_key}.")
        return "LOGISTICS_REQUEST", say(lang, "logistics", what=sub(lang, "what", what_key), info=text + (" " if info else ""), ack=turn.last_ack)
    return handler


def _bed(turn, intent):
    f, lang = turn.patient["facts"], turn.lang
    turn.open("bed_coordination", intent)
    # The deposit belongs to the billing domain: when this hospital cannot provide billing, say so; never "none recorded".
    dep = _status_text(turn, "billing", _money(f["deposit_inr"], lang) if f.get("deposit_inr") is not None else None)
    return "BED_COORDINATION", say(lang, "bed", note=_status_text(turn, "inpatient", f.get("bed_note")), deposit=dep, ack=turn.last_ack)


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
    if self_service.on_request() and not turn.asked:
        return _waiting(turn, intent) if re.search(r"\b(report|reports|results?|scan|mri|ct|x-?ray|lab|blood test)\b|रिपोर्ट", turn.t) else _icu_update(turn, intent)
    turn.open("doctor_information_request", intent)
    return "DOCTOR_INFORMATION_ESCALATION", say(turn.lang, "doctor_info", body=turn.patient["last_doctor_update"] or "", ack=turn.last_ack)


# ---- doctor-recorded prescriptions: a verbatim read-back, never advice (only a doctor records them, StaffScope.prescribe)
PRESCRIPTION_STATUSES = {"PRESCRIPTION_INFO", "PRESCRIPTION_NONE"}


def _rx_named(rx, t: str) -> bool:
    """The recorded medicine's first word ("atorvastatin" of "Atorvastatin 20 mg") is in the message. Never matched by what it is for."""
    word = re.sub(r"[^a-z]", "", (rx["medicine"].split() or [""])[0].lower())
    return len(word) >= 4 and re.search(rf"\b{word}\b", t) is not None


def _prescription_route(turn, intent):
    """'prescription' for a read-back of a medicine on the patient's own ACTIVE list, 'clinical_question' for a question about any
    other medicine (or a decision about one on the list), otherwise the intent unchanged. Only an unclear message, a clinical question
    or a list read-back is ever re-routed: a request for a person, a complaint, conflicting advice or distress keeps its own route."""
    if intent not in ("general_coordination", "clinical_question", "prescription"):
        return intent
    t = turn.t
    kind = nlu.prescription_question(t)
    if kind is None and intent != "general_coordination":
        return intent
    rows = turn.store.list_prescriptions(turn.patient["id"])
    own = [r for r in rows if _rx_named(r, t)]
    active_words = {re.sub(r"[^a-z]", "", r["medicine"].split()[0].lower()) for r in own if r["status"] == "ACTIVE"}
    other_drug = bool(nlu.named_drugs(t) - active_words)       # "when do I take aspirin with ibuprofen": not a read-back
    if kind == "list":
        return "clinical_question" if other_drug else intent
    if kind == "instruction":
        if active_words and not other_drug:
            return "prescription"
        return "clinical_question" if own or other_drug else intent
    if own or other_drug:
        return "clinical_question"       # "can I skip atorvastatin", "is aspirin safe": a decision about a medicine goes to the clinician
    return intent


def _rx_when(value) -> str:
    try:
        return datetime.fromisoformat(str(value)[:10]).strftime("%d %b %Y")
    except ValueError:
        return str(value or "")


def _prescription(turn, intent):
    p, lang, t = turn.patient, turn.lang, turn.t
    kind = nlu.prescription_question(t)
    if not turn.verified:                # same rule as approved content: no record details without a verified delegation
        if kind == "instruction":
            return _clinical(turn, "clinical_question")
        out = turn.ask_identity(intent)
        turn.store.audit(p["id"], turn.conv_id, turn.handoff["id"] if turn.handoff else None, "system", "privacy.unverified_requester", {"speaker": turn.speaker})
        return out
    rows = [r for r in turn.store.list_prescriptions(p["id"]) if r["status"] == "ACTIVE"]
    if kind == "instruction":
        rows = [r for r in rows if _rx_named(r, t)]
        if not rows:
            return _clinical(turn, "clinical_question")
    if not rows:
        return "PRESCRIPTION_NONE", say(lang, "rx_none")
    lines = "\n".join(say(lang, "rx_line", medicine=r["medicine"], instructions=r["instructions"], by=r["prescribed_by_name"],
                          when=_rx_when(r["prescribed_at"])) for r in rows)
    return "PRESCRIPTION_INFO", say(lang, "rx_instruction" if kind == "instruction" else "rx_list", lines=lines, tail=say(lang, "rx_tail"))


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
    if self_service.on_request():
        bill = _money(p.get("running_bill_inr"), lang)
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
    if ports.domain_status(turn.patient, "discharge") != ports.AVAILABLE:     # say so, rather than silently omitting it
        note = f"{sub(turn.lang, 'what_domain', 'discharge').capitalize()}: {say(turn.lang, 'status_unavailable')}."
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
REQUEST_LABELS = {
    "en": {"insurance": "Insurance question", "billing": "Bill question", "appointment": "Appointment help", "doctor": "Question for the doctor",
           "wait": "Waiting-time question", "discharge": "Discharge help", "complaint": "Your complaint", "person": "Request to talk to a person",
           "identity": "Identity check", "language": "Language support", "practical": "Practical help (food, stay or travel)",
           "checkin": "Check-in follow-up", "admission": "Admission help", "support": "Support request", "other": "Your request"},
    "hi": {"insurance": "बीमा का सवाल", "billing": "बिल का सवाल", "appointment": "अपॉइंटमेंट में मदद", "doctor": "डॉक्टर के लिए सवाल",
           "wait": "प्रतीक्षा का सवाल", "discharge": "डिस्चार्ज में मदद", "complaint": "आपकी शिकायत", "person": "किसी से बात करने का अनुरोध",
           "identity": "पहचान की जाँच", "language": "भाषा सहायता", "practical": "व्यावहारिक मदद (भोजन, ठहरना या यात्रा)",
           "checkin": "चेक-इन फॉलो-अप", "admission": "भर्ती में मदद", "support": "सहायता अनुरोध", "other": "आपका अनुरोध"},
}
REQUEST_KIND = [
    (("insurance_",), "insurance"), (("billing_", "affordability_", "bill_overrun"), "billing"),
    (("appointment_", "specialty_unclear", "doctor_availability", "followup_scheduling", "multidisciplinary_"), "appointment"),
    (("doctor_information", "family_update", "plan_summary", "clinical_question", "conflicting_", "consent_", "treatment_decision", "critical_result"), "doctor"),
    (("delay_escalation", "report_delay", "surgery_schedule"), "wait"), (("discharge_", "pharmacy_transport"), "discharge"),
    (("patient_complaint",), "complaint"), (("human_requested",), "person"), (("identity_verification",), "identity"),
    (("language_support",), "language"), (("logistics_request",), "practical"), (("symptom_report", "recovery_followup", "missed_followup"), "checkin"),
    (("bed_coordination",), "admission"), (("patient_distress",), "support"),
]


def _request_kind(handoff_type: str) -> str:
    return next((k for prefixes, k in REQUEST_KIND if handoff_type.startswith(prefixes)), "other")


def _plain_team(assigned_to: str) -> str:
    """'OPD nurse / consulting doctor' -> 'OPD nurse' (first role only, no person names, no titles in brackets)."""
    first = re.split(r" / | \+ ", assigned_to or "hospital team")[0].strip()
    first = {"Patient-relations executive": "patient relations team", "Ward nurse-in-charge": "ward nurse",
             "Insurance desk": "insurance desk"}.get(first, first)
    return first if first[:3].isupper() else first[:1].lower() + first[1:]


def _friendly_when(iso, now=None) -> str:
    """'today, 6:16 PM' / 'Mon 07 Dec, 6:16 PM' in hospital time (not UTC)."""
    try:
        d = scheduling.to_local(datetime.fromisoformat(iso))
    except (TypeError, ValueError):
        return ""
    clock = d.strftime("%I:%M %p").lstrip("0")
    return f"today, {clock}" if d.date() == scheduling.to_local(now).date() else f"{d:%a %d %b}, {clock}"


def _status_check(turn, intent):
    """Plain-language list of the customer's open requests: no IDs, job titles, staff names or UTC times; look-alikes are merged."""
    lang, p = turn.lang, turn.patient
    hs = turn.store.list_handoffs(patient_id=p["id"])
    rows = [h for h in hs if h["status"] in OPEN_STATUSES] + [h for h in hs if h["status"] == "RESOLVED" and not h["confirmed_at"]]
    if not rows:
        return "STATUS_CHECK", say(lang, "status_none")
    groups: dict = {}
    for h in rows:
        key = (_request_kind(h["handoff_type"]), _plain_team(h["assigned_to"]), h["status"])
        g = groups.setdefault(key, {"n": 0, "due": None})
        g["n"] += 1
        if h.get("due_at") and (g["due"] is None or h["due_at"] < g["due"]):
            g["due"] = h["due_at"]                              # the soonest promised time for that group
    state_key = {"PENDING": "st_pending", "HUMAN_ACTIVE": "st_active", "RETURNED_TO_AI": "st_returned", "RESOLVED": "st_resolved"}
    lines = []
    for (kind, team, status), g in groups.items():
        state = say(lang, state_key.get(status, "st_pending"), team=team if lang == "Hindi" else team_name(lang, team))
        if g["due"] and status != "RESOLVED":
            state += say(lang, "st_by", when=_friendly_when(g["due"], turn.now))
        lines.append(say(lang, "status_line", what=REQUEST_LABELS["hi" if lang == "Hindi" else "en"][kind], state=state,
                         group=say(lang, "st_group", n=g["n"]) if g["n"] > 1 else ""))
    total = len(rows)
    return "STATUS_CHECK", say(lang, "status_head", n=total, s="" if total == 1 else "s") + "\n" + "\n".join(lines) + "\n\n" + say(lang, "status_tail")


def _complaint(turn, intent):
    p, lang, t = turn.patient, turn.lang, turn.t
    team, dept = None, "Patient relations"                                 # None = the manifest's patient_complaint route
    for pat, routed_as, dp in COMPLAINT_DEPARTMENTS:
        if re.search(pat, t):
            team, dept = turn.store.hospital.team_for(routed_as, p["stage"]), dp
            break
    h, created = turn.open("patient_complaint", intent, assigned_to=team)
    if turn.withheld:
        return "COMPLAINT_ESCALATION", say(lang, "self_complaint")
    if lang != "Hindi":
        dept = dept[:1].lower() + dept[1:]                     # "the billing team will respond", not "the Billing team"
    return "COMPLAINT_ESCALATION", say(lang, "complaint", owner=_owner_label(h), dept=dept, ref=h["id"],
                                       due=fmt_due(h["due_at"]), status=h["status"])


def _ai_identity(turn, intent):
    """Honest, fixed answer: an AI, not a person. No handoff opens; a staff member is one message away."""
    return "AI_IDENTITY", say(turn.lang, "ai_identity")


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
    if self_service.on_request() and not turn.asked:
        named = demo._named_doctors(turn.t)
        if named and turn.slots.get("date_phrase"):       # "is Dr Kulkarni free tomorrow": his free time that day
            turn.slots["specialty"] = turn.ctx_updates["specialty"] = named[0][2]
            return _appointment(turn, "appointment")
        if named or turn.slots.get("specialty") or demo._doctor_department(turn.t):
            return demo._doctors(turn)     # the timetable the booking uses
        return _appointment(turn, "appointment")
    turn.open("doctor_availability", intent)
    return "DOCTOR_AVAILABILITY", say(turn.lang, "doctor_availability", ack=turn.last_ack)


HANDLERS = {
    "greeting": _greeting, "human": _human, "consent": _consent, "treatment_decision": _treatment_decision,
    "clinical_question": _clinical, "symptom_report": _symptom, "missed_medicine": _missed_medicine, "missed_checkin": _missed_checkin,
    "checkin_report": _checkin, "insurance": _insurance, "cost": _cost, "afford": _afford, "waiting": _waiting,
    "appointment": _appointment, "specialty_unclear": _specialty_unclear, "travel": _travel, "prep": _prep,
    "documents": _documents, "memory_note": _memory_note, "history": _history, "report_status": _waiting, "logistics_food": _logistics("food", "food"),
    "logistics_visitor": _logistics("visitor", "visiting_rules"), "logistics_bed": _bed,
    "plan_summary": _plan_summary, "icu_update": _icu_update, "doctor_info": _doctor_info, "discharge": _discharge,
    "discharge_instructions": _discharge_instructions, "discharge_pharmacy": _pharmacy_transport,
    "followup": _followup_info, "followup_sched": _followup_sched, "status_check": _status_check,
    "complaint": _complaint, "distress": _distress, "conflicting": _conflicting, "ai_identity": _ai_identity,
    "multidisciplinary": _multidisciplinary, "doctor_availability": _doctor_availability, "prescription": _prescription,
}
