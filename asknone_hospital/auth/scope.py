"""PatientScope: the only object the patient-facing UI is given.

It can only be built from a session token, and EVERY call re-validates that session (logout, expiry or a revoked delegation take
effect on the next call). Identity comes from the session, never from an argument: methods that take a patient_id (kept so the
existing UI code can use the scope in place of the Store) only accept the signed-in patient's own ID, and methods that take a
conversation or handoff ID check that it belongs to that patient. Refusals are audited and raise AccessDenied. Staff-only Store
methods (accept, reply, resolve, reassign, corrections, other patients, the audit log) do not exist here.
"""
import json

from .. import agent
from ..scheduling import to_local
from . import idcheck
from .delegations import get_delegation, is_active


class AuthRequired(PermissionError):
    """No live session: sign in again."""


class AccessDenied(PermissionError):
    """The object does not belong to the signed-in patient."""


HUMAN_REPLY_EVENT = "human.replied"
# What an unconfirmed session may see of a request it raised itself: progress, never the summary or the team (it gives away the stage).
REQUEST_FIELDS = {"id", "patient_id", "conversation_id", "handoff_type", "status", "priority", "accepted_by", "accepted_at", "first_response_at",
                  "due_at", "due_kind", "escalation_level", "created_at", "updated_at", "resolved_by", "resolved_at", "confirmed_at", "reopened_count"}
# All a screen may show about the patient before the identity check. Every other field, a new one included, is blank until then.
BEFORE_CHECK_FIELDS = {"id", "name", "language", "hospital"}


class PatientScope:
    def __init__(self, auth, store, token: str):
        self._auth = auth
        self._store = store
        self._token = token
        self.principal                                    # fail now if the token is not a live session

    # ------------------------------------------------------------------ identity
    @property
    def principal(self):
        p = self._auth.authenticate(self._token, touch=False)
        if p is None:
            raise AuthRequired("Your session has ended. Please sign in again.")
        return p

    @property
    def patient_id(self) -> str:
        return self.principal.patient_id

    def requester_verified(self) -> bool:
        """May this requester see record details? Only after the member ID and date of birth were confirmed in this session (ADR-018), and
        an attendant also needs the view_record permission."""
        return self._record_allowed(self.principal)

    def _deny(self, p, what: str, ref):
        self._store.audit(p.patient_id, None, None, f"{p.kind} session {p.session_ref}", "privacy.patient_scope_denied",
                          {"object": what, "ref": str(ref)[:64]})
        raise AccessDenied("That record does not belong to the signed-in patient.")

    def _own_patient(self, patient_id=None):
        p = self.principal
        if patient_id is not None and patient_id != p.patient_id:
            self._deny(p, "patient", patient_id)
        return p

    def _own_conversation(self, conversation_id):
        p = self.principal
        conv = self._store.get_conversation(conversation_id) if conversation_id else None
        if conv is None or conv["patient_id"] != p.patient_id:
            self._deny(p, "conversation", conversation_id)
        return p, conv

    def _record_allowed(self, p) -> bool:
        return p.can("view_record") and p.confirmed

    @staticmethod
    def _awaits_check(p) -> bool:
        return p.can("view_record") and not p.confirmed

    # ------------------------------------------------------------------ patient record
    def get_patient(self, patient_id=None):
        """The patient's record as this hospital's data ports allow it (ADR-008): fields of an unavailable, stale or staff-entered
        domain are blanked, so no patient screen shows a value the assistant says it cannot see."""
        from .. import ports
        p = self._own_patient(patient_id)
        view = ports.governed_view(self._store.get_patient(p.patient_id), self._store.hospital, self._store.now())   # the coordination clock (ADR-016); sessions keep the real clock
        if not self._awaits_check(p):
            return view
        return {**{k: v if k in BEFORE_CHECK_FIELDS else None for k, v in view.items()}, "facts": {}, "reported": {}, "booked_appointments": []}

    def get_memory(self, patient_id=None) -> dict:
        p = self._own_patient(patient_id)
        return self._store.get_memory(p.patient_id) if self._record_allowed(p) else {}

    def get_prep(self, patient_id=None) -> list:
        p = self._own_patient(patient_id)
        return self._store.get_prep(p.patient_id) if self._record_allowed(p) else []

    def list_followups(self, patient_id=None) -> list:
        p = self._own_patient(patient_id)
        return self._store.list_followups(p.patient_id) if self._record_allowed(p) else []

    def list_prescriptions(self, patient_id=None) -> list:
        """The signed-in patient's own doctor-recorded prescriptions (ACTIVE first). Read-only: patients never write them."""
        p = self._own_patient(patient_id)
        return self._store.list_prescriptions(p.patient_id) if self._record_allowed(p) else []

    def patient_bookings(self, patient_id=None, now=None, upcoming_only=True) -> list:
        p = self._own_patient(patient_id)
        return self._store.patient_bookings(p.patient_id, now, upcoming_only) if self._record_allowed(p) else []

    # ------------------------------------------------------------------ conversations
    def get_conversation(self, conversation_id):
        p, conv = self._own_conversation(conversation_id)
        return {**conv, "context": self.get_context(conversation_id)} if self._awaits_check(p) else conv

    def conversation_to_open(self, patient_id=None, role=None, speaker_name=None, reuse_empty=True) -> str:
        p = self._own_patient(patient_id)
        return self._store.conversation_to_open(p.patient_id, p.role, p.display_name, reuse_empty)

    def new_conversation_with_context(self, patient_id=None, role=None, speaker_name=None) -> str:
        p = self._own_patient(patient_id)
        return self._store.new_conversation_with_context(p.patient_id, p.role, p.display_name)

    def previous_conversation(self, patient_id=None, exclude_id: str = ""):
        p = self._own_patient(patient_id)
        return None if self._awaits_check(p) else self._store.previous_conversation(p.patient_id, exclude_id)

    def list_messages(self, conversation_id):
        """Before the identity check, only what was said in this session: an older thread can hold bills and appointments."""
        p, _ = self._own_conversation(conversation_id)
        return [m for m in self._store.list_messages(conversation_id) if not self._awaits_check(p) or m["id"] > p.after_message]

    def earlier_hidden(self, conversation_id) -> bool:
        """True while older messages of this thread are held back until the identity check."""
        p, _ = self._own_conversation(conversation_id)
        return self._awaits_check(p) and any(m["id"] <= p.after_message for m in self._store.list_messages(conversation_id))

    def get_context(self, conversation_id) -> dict:
        p, _ = self._own_conversation(conversation_id)
        return agent.context_before_check(self._store, conversation_id, p.after_message) if self._awaits_check(p) else self._store.get_context(conversation_id)

    def recent_intents(self, conversation_id, limit: int = 8) -> list:
        p, _ = self._own_conversation(conversation_id)
        return [] if self._awaits_check(p) else self._store.recent_intents(conversation_id, limit)

    def conversation_audit(self, conversation_id) -> list:
        p, _ = self._own_conversation(conversation_id)
        return [] if self._awaits_check(p) else self._store.conversation_audit(conversation_id)

    # ------------------------------------------------------------------ requests (handoffs)
    def open_handoffs_for_conversation(self, conversation_id):
        p, _ = self._own_conversation(conversation_id)
        return [v for v in (self._visible(p, h) for h in self._store.open_handoffs_for_conversation(conversation_id)) if v]

    def _visible(self, p, h):
        if not self._awaits_check(p):
            return h
        if not agent.raised_since(self._store, h["conversation_id"], h, p.after_message):
            return None
        return {k: v if k in REQUEST_FIELDS else None for k, v in h.items()}

    def get_handoff(self, handoff_id):
        p = self.principal
        h = self._store.get_handoff(handoff_id) if handoff_id else None
        if h is None:
            return None
        if h["patient_id"] != p.patient_id:
            self._deny(p, "handoff", handoff_id)
        return self._visible(p, h)

    def list_handoffs(self, statuses=None, patient_id=None):
        p = self._own_patient(patient_id)
        return [] if self._awaits_check(p) else self._store.list_handoffs(statuses, patient_id=p.patient_id)

    def list_audit(self, limit=100, handoff_id=None, patient_id=None):
        """Only the staff-reply events of the patient's own conversations (to name who answered). Nothing else from the audit log."""
        p = self._own_patient(patient_id)
        events = [e for e in self._store.list_audit(limit, patient_id=p.patient_id)
                  if e["event_type"] == HUMAN_REPLY_EVENT and (handoff_id is None or e["handoff_id"] == handoff_id)]
        if not self._awaits_check(p):
            return events
        seen = {(c, m["body"]) for c in {e["conversation_id"] for e in events} for m in self.list_messages(c)}
        return [e for e in events if (e["conversation_id"], json.loads(e["details"] or "{}").get("message")) in seen]

    # ------------------------------------------------------------------ actions
    def greet(self, conversation_id):
        """The assistant's greeting at the start of a new, empty session (nothing if the chat already has messages)."""
        p, _ = self._own_conversation(conversation_id)
        if not p.can("chat"):
            return None
        return agent.greet(self._store, self._store.get_patient(p.patient_id), conversation_id,
                           verified=not self._awaits_check(p) and self._record_allowed(p))

    def send_message(self, conversation_id, text: str):
        """Send a message as the signed-in requester. Role, name and verification come from the session, not from the caller."""
        p, _ = self._own_conversation(conversation_id)
        if not p.can("chat"):
            self._deny(p, "send", conversation_id)
        if p.kind == "attendant" and not is_active(get_delegation(self._store, p.delegation_id)):
            raise AuthRequired("Your access for this patient has ended.")
        # The member ID and date of birth are read and masked here, so the raw values are never stored, logged or sent to a model.
        asked = bool(self._store.get_context(conversation_id).get("id_asked")) and self._awaits_check(p)
        found = idcheck.find(text, asked, to_local(self._store.now()).date())
        identity = None
        if self._awaits_check(p):
            if found.member_digits or found.birth:
                identity = self._auth.confirm_identity(self._token, found.member_digits, found.birth)
            else:
                identity = "blocked" if self._auth.identity_blocked(self._token) else "needed"
        patient = self._store.get_patient(p.patient_id)
        return agent.handle_message(self._store, patient, conversation_id, found.masked, role=p.role, speaker_name=p.display_name,
                                    delegation_id=p.delegation_id, identity=identity, after_message=p.after_message)
