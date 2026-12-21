"""PatientScope: the only object the patient-facing UI is given.

It can only be built from a session token, and EVERY call re-validates that session (logout, expiry or a revoked delegation take
effect on the next call). Identity comes from the session, never from an argument: methods that take a patient_id (kept so the
existing UI code can use the scope in place of the Store) only accept the signed-in patient's own ID, and methods that take a
conversation or handoff ID check that it belongs to that patient. Refusals are audited and raise AccessDenied. Staff-only Store
methods (accept, reply, resolve, reassign, corrections, other patients, the audit log) do not exist here.
"""
from .. import agent
from .delegations import get_delegation, is_active


class AuthRequired(PermissionError):
    """No live session: sign in again."""


class AccessDenied(PermissionError):
    """The object does not belong to the signed-in patient."""


HUMAN_REPLY_EVENT = "human.replied"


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
        """May this requester see record details? Patients: yes. Attendants: only with the view_record permission."""
        return self.principal.can("view_record")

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
        return p.can("view_record")

    # ------------------------------------------------------------------ patient record
    def get_patient(self, patient_id=None):
        """The patient's record as this hospital's data ports allow it (ADR-008): fields of an unavailable, stale or staff-entered
        domain are blanked, so no patient screen shows a value the assistant says it cannot see."""
        from .. import ports
        p = self._own_patient(patient_id)
        return ports.governed_view(self._store.get_patient(p.patient_id), self._store.hospital, self._store.now())   # the coordination clock (ADR-016); sessions keep the real clock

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
        return self._own_conversation(conversation_id)[1]

    def conversation_to_open(self, patient_id=None, role=None, speaker_name=None) -> str:
        p = self._own_patient(patient_id)
        return self._store.conversation_to_open(p.patient_id, p.role, p.display_name)

    def new_conversation_with_context(self, patient_id=None, role=None, speaker_name=None) -> str:
        p = self._own_patient(patient_id)
        return self._store.new_conversation_with_context(p.patient_id, p.role, p.display_name)

    def previous_conversation(self, patient_id=None, exclude_id: str = ""):
        p = self._own_patient(patient_id)
        return self._store.previous_conversation(p.patient_id, exclude_id)

    def list_messages(self, conversation_id):
        self._own_conversation(conversation_id)
        return self._store.list_messages(conversation_id)

    def get_context(self, conversation_id) -> dict:
        self._own_conversation(conversation_id)
        return self._store.get_context(conversation_id)

    def recent_intents(self, conversation_id, limit: int = 8) -> list:
        self._own_conversation(conversation_id)
        return self._store.recent_intents(conversation_id, limit)

    def conversation_audit(self, conversation_id) -> list:
        self._own_conversation(conversation_id)
        return self._store.conversation_audit(conversation_id)

    # ------------------------------------------------------------------ requests (handoffs)
    def open_handoffs_for_conversation(self, conversation_id):
        self._own_conversation(conversation_id)
        return self._store.open_handoffs_for_conversation(conversation_id)

    def get_handoff(self, handoff_id):
        p = self.principal
        h = self._store.get_handoff(handoff_id) if handoff_id else None
        if h is None:
            return None
        if h["patient_id"] != p.patient_id:
            self._deny(p, "handoff", handoff_id)
        return h

    def list_handoffs(self, statuses=None, patient_id=None):
        p = self._own_patient(patient_id)
        return self._store.list_handoffs(statuses, patient_id=p.patient_id)

    def list_audit(self, limit=100, handoff_id=None, patient_id=None):
        """Only the staff-reply events of the patient's own conversations (to name who answered). Nothing else from the audit log."""
        p = self._own_patient(patient_id)
        return [e for e in self._store.list_audit(limit, patient_id=p.patient_id)
                if e["event_type"] == HUMAN_REPLY_EVENT and (handoff_id is None or e["handoff_id"] == handoff_id)]

    # ------------------------------------------------------------------ actions
    def send_message(self, conversation_id, text: str):
        """Send a message as the signed-in requester. Role, name and verification come from the session, not from the caller."""
        p, _ = self._own_conversation(conversation_id)
        if not p.can("chat"):
            self._deny(p, "send", conversation_id)
        if p.kind == "attendant" and not is_active(get_delegation(self._store, p.delegation_id)):
            raise AuthRequired("Your access for this patient has ended.")
        patient = self._store.get_patient(p.patient_id)
        return agent.handle_message(self._store, patient, conversation_id, text, role=p.role, speaker_name=p.display_name,
                                    delegation_id=p.delegation_id)
