"""The hospital's own website and chat for patients (ADR-024).

Public part (no sign-in): approved website text, doctors with their recorded hours, free times, and answers to general questions. It holds no
patient information and stores nothing.

Signed-in part (`PatientSite`): built on PatientScope, so the patient is always the one of the session. Buttons and typed messages end in the same
operations as the hospital's desk (bookings.py). The order for every typed message is fixed: danger signs first, then anything clinical or
unclear goes to the coordination assistant (agent.py), and only a plain wish to book, move, see reports and so on opens a guided step.
"""
import re

from .. import nlu, visitor
from ..auth import idcheck
from ..auth.scope import AccessDenied
from ..constants import OPEN_STATUSES
from ..replies import EMERGENCY_EN, EMERGENCY_HI
from . import bookings, desk
from .access import Conflict
from .profiles import open_demo
from .scope import NotFound

GENERAL = ("general_coordination", "logistics_bed", "logistics_food", "logistics_visitor", "travel")      # an approved answer may meet these
_CHANGE = re.compile(r"\b(cancel|reschedul\w*|re-schedul\w*|postpone|move|change|shift)\b")
_BOOKING = re.compile(r"\b(appointment|booking|slot|visit|consultation)s?\b")
_REPORTS = re.compile(r"\b(reports?|test results?|lab results?|scan results?)\b")
_FOLLOWUP = re.compile(r"\bfollow[- ]?ups?\b")
_WANTS = re.compile(r"\b(book|schedule|arrange|make|need|want|like)\b")
_DOCTORS = re.compile(r"\b(doctors?|consultants?|specialists?)\b.{0,40}\b(available|availability|free|timings?|hours|schedule|on duty)\b|\b(which|what|who)\b.{0,20}\bdoctors?\b|\b(availability|available)\b.{0,30}\bdoctors?\b")
_MINE = re.compile(r"\bmy (next |upcoming )?(appointments?|bookings?|token)\b|\bappointment status\b|\bstatus of my\b")
_BAD_NEWS = re.compile(r"\b(meaning|mean|means|explain|normal|abnormal|serious|cancer|worried|worse)\b")

NO_ANSWER = ("I don't have an approved answer to that. The front desk can help you, or I can pass your question to the right person.")
CLINICAL = "I can't advise on symptoms, medicines or results. A doctor is the right person for that. I can help you book an appointment."
LINES = {
    "book": "Sure! I can help you book an appointment.\nPlease confirm the patient details.",
    "followup": "Sure! I can help you book a follow-up.\nPlease confirm the patient details.",
    "manage": "Here are your appointments. You can move or cancel an upcoming one.",
    "reports": "Here are your reports. I can show you what your doctor has released. I can't interpret a report.",
    "doctors": "Here is when our doctors have free times.",
    "faq": "Here are the questions I can answer.",
}


def site(store):
    """Everything the public website shows. Nothing here is about a patient."""
    w = store.hospital.website
    if not w:
        raise NotFound("this hospital has no website")
    return {"hospital_id": store.tenant_id, "now": store.now().isoformat(timespec="seconds"), "synthetic": store.synthetic, "open_demo": open_demo(store), "brand": w["brand"], "theme": w["theme"], "hero": w["hero"], "notice": w["notice"],
            "specialities": w["specialities"], "faqs": [{"question": f["question"], "answer": f["answer"]} for f in w["faqs"]], "doctors": doctors(store)}


def doctors(store):
    days = bookings.free_days(store)
    return [{**{k: d[k] for k in ("id", "name", "title", "qualification", "focus", "about", "languages", "hours")}, "days": days[d["id"]]} for d in bookings.doctors(store)]


def intent(text):
    """The guided step a plain message asks for, or None. Never for a message with a danger sign, a symptom or a clinical question."""
    if in_danger(text):
        return None
    t = nlu.normalize(text or "")
    kind = nlu.classify_intent(text or "")
    if kind in ("urgent", "deterioration", "consent", "treatment_decision", "clinical_question", "symptom_report", "human", "complaint", "distress") or nlu.is_injection(text or ""):
        return None
    if _REPORTS.search(t):
        return None if _BAD_NEWS.search(t) else "reports"
    if _MINE.search(t) or (_CHANGE.search(t) and _BOOKING.search(t)):
        return "manage"
    if _DOCTORS.search(t):
        return "doctors"
    if _FOLLOWUP.search(t):
        return "followup"
    if _WANTS.search(t) and _BOOKING.search(t):
        return "book"
    return None


def in_danger(text):
    t = nlu.normalize(text or "")
    return nlu.is_urgent_text(t) or nlu.is_deterioration_text(t) or bool(nlu.hindi_safety_cues(text or ""))


def answer(store, text):
    """A general question from somebody who has not signed in: {reply, kind, action}. Rules only, nothing is stored."""
    text = (text or "").strip()
    t = nlu.normalize(text)
    if in_danger(text):
        hindi = visitor._hindi(text) or nlu.hindi_safety_cues(text)
        return {"reply": f"{EMERGENCY_HI}\n\n{EMERGENCY_EN}" if hindi else EMERGENCY_EN, "kind": "emergency", "action": None}
    if nlu.has_strong_clinical_text(t) or nlu.has_weak_clinical_text(t) or nlu.is_consent_text(t) or nlu.is_treatment_decision_text(t) or nlu.has_symptom_text(t) or (
            _REPORTS.search(t) and _BAD_NEWS.search(t)):
        return {"reply": CLINICAL, "kind": "clinical", "action": None}
    if nlu.is_injection(text):
        return {"reply": visitor.INJECTION, "kind": "refused", "action": None}
    step = intent(text)
    if step:
        return {"reply": LINES[step], "kind": "step", "action": step}
    w = store.hospital.website
    words = set(re.findall(r"[a-z]+", t))
    scored = sorted(((sum(1 for k in f["keywords"] if (k in t if " " in k else k in words)), -i, f) for i, f in enumerate((w or {}).get("faqs", []))), key=lambda x: x[:2], reverse=True)
    if scored and scored[0][0]:
        return {"reply": scored[0][2]["answer"], "kind": "faq", "action": None}
    return {"reply": NO_ANSWER, "kind": "unknown", "action": None}


MINE = ("id", "doctor_id", "doctor", "specialty", "room", "start_at", "type", "type_label", "status", "replaced_by", "token", "token_status", "can_change")


def mine(a):
    """An appointment as the patient sees it: not who at the hospital booked it, and none of the desk's own notes."""
    return {k: a[k] for k in MINE}


class PatientSite:
    def __init__(self, scope):
        self.scope, self.store = scope, scope._store

    def _patient(self):
        """The session's patient; only after the identity check, and only with the right to see the record (a verified attendant)."""
        if not self.scope.requester_verified():
            raise AccessDenied("Please confirm the patient's identity in the chat first.")
        return self.scope.patient_id

    def _actor(self):
        p = self.scope.principal
        return f"{p.kind} session {p.session_ref}"

    def open(self):
        """The thread of a new sign-in, without the assistant's own greeting: the chat window greets with the hospital's name. A new session starts
        a fresh thread (or the one a member of staff is in); `previous` is the last one, which the patient may choose to continue."""
        self._patient()
        cid = self.scope.conversation_to_open()
        return {"id": cid, "messages": self.scope.list_messages(cid), "previous": self.scope.previous_conversation(exclude_id=cid)}

    def home(self):
        """What the chat's cards are drawn from. Read again after every step, so a card always shows what is stored."""
        pid = self._patient()
        with self.store.connect(False) as con:
            who = desk.people(self.store, con, "WHERE p.id=?", (pid,))
            if not who:
                raise NotFound("this patient has no registration details at this hospital")
            reports = desk.report_rows(con, "WHERE r.patient_id=?", (pid,))
            plan = con.execute("SELECT e.on_date, e.doctor_id, d.name AS doctor FROM clinical_entries e LEFT JOIN doctors d ON d.id=e.doctor_id WHERE e.patient_id=? AND e.kind='followup' "
                               "AND e.status='PLANNED' ORDER BY e.on_date LIMIT 1", (pid,)).fetchone()
            usual = con.execute("SELECT doctor_id FROM patient_profiles WHERE patient_id=?", (pid,)).fetchone()["doctor_id"]
        waiting = [h for h in self.store.list_handoffs(patient_id=pid) if h["handoff_type"] == "followup_scheduling" and h["status"] in OPEN_STATUSES]
        return {"patient": {k: who[0][k] for k in ("uhid", "name", "age", "sex", "mobile")}, "usual_doctor": usual, "appointments": [mine(a) for a in bookings.of_patient(self.store, pid)[:12]],
                "followup": plan and dict(plan), "followup_request": waiting[0]["id"] if waiting else None,
                "reports": [{k: r[k] for k in ("id", "title", "category", "report_date", "doctor")} for r in reports if r["status"] == "RELEASED"],
                "reports_not_released": sum(r["status"] != "RELEASED" for r in reports)}

    # ------------------------------------------------------------------ the conversation keeps a record of every step
    def _note(self, conversation, asked, reply):
        """The person's choice and its result, in the family's thread. While a member of staff owns the chat the assistant stays silent, so the
        result is written as a system line."""
        _p, conv = self.scope._own_conversation(conversation)
        with self.store.connect() as con:
            self.store._append(con, conversation, "patient", asked, _p.role)
            owner = con.execute("SELECT owner_mode FROM conversations WHERE id=?", (conv["id"],)).fetchone()["owner_mode"]
            self.store._append(con, conversation, "system" if owner == "HUMAN" else "assistant", reply)

    @staticmethod
    def _say(a):
        return f"{a['doctor'].replace(' (demo)', '')}, {bookings.scheduling.fmt_when(a)}"

    def book(self, conversation, slot_id, kind, reason=""):
        pid = self._patient()
        self.scope._own_conversation(conversation)
        if in_danger(reason):                             # emergency first, wherever it is typed: the instruction and the escalation, not a slot
            self.scope.send_message(conversation, reason)
            return {"emergency": True}
        a = bookings.book(self.store, slot_id, pid, kind, reason, self._actor(), "website")
        self._note(conversation, f"Book {self._say(a)}", f"Your appointment is booked: {self._say(a)}. Your booking reference is {a['id']}.")
        return mine(a)

    def move(self, conversation, appointment_id, slot_id):
        pid = self._patient()
        self.scope._own_conversation(conversation)
        a = bookings.move(self.store, appointment_id, slot_id, self._actor(), "website", patient_id=pid)
        self._note(conversation, f"Move appointment {appointment_id} to {self._say(a)}", f"Your appointment has moved to {self._say(a)}. Your new booking reference is {a['id']}.")
        return mine(a)

    def cancel(self, conversation, appointment_id):
        pid = self._patient()
        self.scope._own_conversation(conversation)
        a = bookings.cancel(self.store, appointment_id, "cancelled by the patient on the website", self._actor(), "website", patient_id=pid)
        self._note(conversation, f"Cancel appointment {appointment_id}", f"Your appointment {a['id']} with {self._say(a)} is cancelled.")
        return mine(a)

    def request_followup(self, conversation, when):
        """A follow-up the online calendar does not reach yet: an owned task for the team that schedules follow-ups, not a booking."""
        pid = self._patient()
        self.scope._own_conversation(conversation)
        when = bookings.datetime.fromisoformat(when).date()
        if when <= bookings.today(self.store):
            raise ValueError("choose a day in the future")
        hospital, patient = self.store.hospital, self.scope.get_patient()
        kind = "followup_scheduling"
        _team, priority, _a, _r, why, step = hospital.profile(kind)
        team, note = hospital.team_for(kind, patient["stage"]), f"Follow-up requested around {when:%d %b %Y}."
        ctx = self.store.get_context(conversation)
        summary = nlu.make_summary(patient, ctx, kind, kind, note, [], team, hospital.contact_for(team), why, step, None, extra="Requested on the hospital website.")
        h, created = self.store.create_handoff(patient, conversation, kind, priority, team, summary, note, reason=why, next_step=step, context=ctx)
        if not created:
            raise Conflict(f"your follow-up request {h['id']} is already with the {team} team")
        self._note(conversation, f"Request a follow-up around {when:%d %b %Y}",
                   f"I've passed your request to the {team} team (reference {h['id']}). This is a request, not a booking: they will confirm a time with you.")
        self.store.refresh_handoff(h["id"])
        return {"id": h["id"], "team": team}

    def report_file(self, report_id):
        pid = self._patient()
        with self.store.connect(False) as con:
            r = con.execute("SELECT * FROM reports WHERE id=? AND patient_id=? AND status='RELEASED'", (report_id, pid)).fetchone()
        if r is None:                                     # another patient's, not released and unknown are the same answer
            raise NotFound("no such report")
        self.store.audit(pid, None, None, self._actor(), "patient.viewed_report", {"report": report_id})
        return desk.report_pdf(self.store, r)

    def send(self, conversation, text):
        """A typed message. {messages, action}: the action opens a guided step in the chat window."""
        _p, conv = self.scope._own_conversation(conversation)
        ctx = self.store.get_context(conversation)
        # A person owns the chat, or the assistant is waiting for a yes or no: the message belongs to that, never to a guided step.
        free = self.scope.requester_verified() and conv["owner_mode"] != "HUMAN" and not ctx.get("offered_slot") and not ctx.get("awaiting_confirmation")
        guided = intent(text) if free else None
        if guided:
            self._note(conversation, idcheck.find(text, False).masked, LINES[guided])
        elif free and nlu.classify_intent(text) in GENERAL and (known := answer(self.store, text))["kind"] == "faq":
            self._note(conversation, idcheck.find(text, False).masked, known["reply"])
        else:
            self.scope.send_message(conversation, text)
        return {"messages": self.scope.list_messages(conversation), "action": guided}
