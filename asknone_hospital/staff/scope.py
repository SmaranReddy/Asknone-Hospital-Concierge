"""StaffScope: the ONLY way staff screens read patient data or act on requests (ADR-009).

The staff equivalent of PatientScope. Identity comes from the server-side staff session; every call re-authenticates it, checks
the permission and the assignment, acts through Store with the authenticated identity, and audits. Staff UI code must not
call the Store's acting methods directly (tests/test_staff_scope_static.py).

Assignment rules (default matrix, directory.ROLE_PERMISSIONS):
- a request is visible to its team's members, its owner, and roles with handoff.view_all;
- accepting needs handoff.act and the request's team (or handoff.act_any_team);
- reply / return / resolve: the owner only, checked by staff id inside the Store's transaction;
- reassigning: the request's team or owner, or handoff.reassign_any; the target must be a manifest team;
- patient records: patients of visible requests, or patient.view_all. Opening one is audited (staff.viewed_patient).
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

READ_AUDIT_WINDOW = timedelta(minutes=15)       # one read event per person, object and window (pages re-render constantly)


class StaffAuthRequired(PermissionError):
    pass


class StaffForbidden(PermissionError):
    pass


class StaffScope:
    def __init__(self, auth, store, token: str):
        self._auth, self._store, self._token = auth, store, token
        self.last_error = ""
        self.principal                                     # fail now if the session is not live

    # ------------------------------------------------------------------ identity
    @property
    def principal(self):
        p = self._auth.authenticate(self._token, touch=False) if self._auth else None
        if p is None:
            raise StaffAuthRequired("Your staff session has ended. Please sign in again.")
        return p

    @property
    def hospital(self):
        return self._store.hospital

    def can(self, permission: str) -> bool:
        return self.principal.can(permission)

    def _deny(self, p, what: str, ref=None):
        self._store.audit(None, None, ref if str(ref or "").startswith("HN-") else None, p.label, "staff.denied",
                          {"staff_id": p.staff_id, "session": p.session_ref, "action": what, "ref": ref})
        raise StaffForbidden(f"Not permitted: {what}.")

    def require(self, permission: str):
        p = self.principal
        if not p.can(permission):
            self._deny(p, permission)
        return p

    def _audit_read(self, p, event, patient_id=None, handoff_id=None):
        since = (self._store.now() - READ_AUDIT_WINDOW).isoformat(timespec="seconds")
        with self._store.connect() as con:
            seen = con.execute("""SELECT 1 FROM audit_events WHERE actor=? AND event_type=? AND COALESCE(patient_id,'')=?
                AND COALESCE(handoff_id,'')=? AND created_at>=? LIMIT 1""",
                               (p.label, event, patient_id or "", handoff_id or "", since)).fetchone()
        if not seen:
            self._store.audit(patient_id, None, handoff_id, p.label, event, {"staff_id": p.staff_id, "session": p.session_ref})

    def _act(self, p, ok: bool, what: str, handoff_id=None, patient_id=None):
        """Attribute every staff action to the authenticated person and session (beside the Store's own audit event)."""
        if ok:
            self._store.audit(patient_id, None, handoff_id, p.label, "staff.action",
                              {"staff_id": p.staff_id, "session": p.session_ref, "action": what})
        else:
            self.last_error = self._store.last_error or f"Could not {what}."
        return ok

    # ------------------------------------------------------------------ requests (handoffs)
    def _visible(self, p, h) -> bool:
        return (p.can("handoff.view_all") or (p.can("handoff.view_team") and h["assigned_to"] in p.teams)
                or (h.get("accepted_by_id") is not None and h.get("accepted_by_id") == p.staff_id))

    def _handoff(self, p, handoff_id):
        h = self._store.get_handoff(handoff_id)
        if not h or not self._visible(p, h):
            self._deny(p, "open this request", handoff_id)
        return h

    def list_handoffs(self, statuses=None) -> list:
        p = self.principal
        return [h for h in self._store.list_handoffs(statuses) if self._visible(p, h)]

    def get_handoff(self, handoff_id):
        p = self.principal
        h = self._handoff(p, handoff_id)
        self._audit_read(p, "staff.viewed_request", h["patient_id"], handoff_id)
        return h

    def handoff_audit(self, handoff_id, limit: int = 200) -> list:
        p = self.principal
        self._handoff(p, handoff_id)
        return self._store.list_audit(limit, handoff_id=handoff_id)

    def can_accept(self, h) -> bool:
        p = self.principal
        return p.can("handoff.act") and (p.can("handoff.act_any_team") or h["assigned_to"] in p.teams)

    def is_owner(self, h) -> bool:
        return h.get("accepted_by_id") is not None and h.get("accepted_by_id") == self.principal.staff_id

    def accept(self, handoff_id, now: Optional[datetime] = None) -> bool:
        p = self.require("handoff.act")
        h = self._handoff(p, handoff_id)
        if not (p.can("handoff.act_any_team") or h["assigned_to"] in p.teams):
            self._deny(p, "accept a request for another team", handoff_id)
        return self._act(p, self._store.accept_handoff(handoff_id, p.display_name, now, reviewer_id=p.staff_id), "accept",
                         handoff_id, h["patient_id"])

    def _owned(self, p, handoff_id, what):
        h = self._handoff(p, handoff_id)
        if h.get("accepted_by_id") != p.staff_id:
            self._deny(p, f"{what} a request owned by someone else", handoff_id)
        return h

    def reply(self, handoff_id, body: str, now: Optional[datetime] = None) -> bool:
        p = self.require("handoff.act")
        h = self._owned(p, handoff_id, "reply to")
        return self._act(p, self._store.human_reply(handoff_id, p.display_name, body, now, reviewer_id=p.staff_id), "reply",
                         handoff_id, h["patient_id"])

    def return_to_ai(self, handoff_id, note: str = "", now: Optional[datetime] = None) -> bool:
        p = self.require("handoff.act")
        h = self._owned(p, handoff_id, "return")
        return self._act(p, self._store.return_to_ai(handoff_id, p.display_name, note, now, reviewer_id=p.staff_id),
                         "return_to_ai", handoff_id, h["patient_id"])

    def resolve(self, handoff_id, note: str = "", now: Optional[datetime] = None) -> bool:
        p = self.require("handoff.act")
        h = self._owned(p, handoff_id, "resolve")
        return self._act(p, self._store.resolve_handoff(handoff_id, p.display_name, note, now, reviewer_id=p.staff_id), "resolve",
                         handoff_id, h["patient_id"])

    def reassign(self, handoff_id, team: str, note: str = "", now: Optional[datetime] = None) -> bool:
        p = self.principal
        h = self._handoff(p, handoff_id)
        mine = p.can("handoff.act") and (h["assigned_to"] in p.teams or h.get("accepted_by_id") == p.staff_id)
        if not (p.can("handoff.reassign_any") or mine):
            self._deny(p, "reassign this request", handoff_id)
        return self._act(p, self._store.reassign_handoff(handoff_id, team, p.label, note, now), "reassign", handoff_id, h["patient_id"])

    # ------------------------------------------------------------------ clinical content (doctor review)
    def list_drafts(self) -> list:
        self.require("content.review")
        return self._store.list_content(status="DRAFT")

    def review_content(self, content_id: int, action: str, edited_body: Optional[str] = None) -> bool:
        """Only a doctor approves what families see (CLAUDE.md §4.4); the approval carries the authenticated identity."""
        p = self.require("content.review")
        ok = self._store.review_content(content_id, p.label, action, edited_body)
        return self._act(p, ok, f"content.{action}:{content_id}")

    # ------------------------------------------------------------------ prescriptions (only a doctor records medicines)
    # shortcut: this prototype has no treating-doctor assignment, so a doctor (prescriptions.write) may record for any patient of
    # this hospital; bind it to the HIS treating-doctor/encounter relationship before a real pilot. Every write and read is audited.
    def _rx_allowed(self, p, patient_id) -> bool:
        return p.can("prescriptions.write") or (p.can("prescriptions.read") and self._patient_allowed(p, patient_id))

    def prescribable_patients(self) -> list:
        self.require("prescriptions.write")
        return self._store.list_patients()

    def list_prescriptions(self, patient_id) -> list:
        p = self.principal
        if not self._rx_allowed(p, patient_id):
            self._deny(p, "view this patient's prescriptions", patient_id)
        self._audit_read(p, "staff.viewed_prescriptions", patient_id)
        return self._store.list_prescriptions(patient_id)

    def prescribe(self, patient_id, medicine: str, instructions: str) -> int:
        """Record a prescription as the authenticated doctor. Raises ValueError on empty/oversized text or an unknown patient."""
        p = self.require("prescriptions.write")
        rx_id = self._store.add_prescription(patient_id, medicine, instructions, p.staff_id, p.display_name)
        self._act(p, True, f"prescription.record:{rx_id}", patient_id=patient_id)
        return rx_id

    def stop_prescription(self, rx_id: int) -> bool:
        p = self.require("prescriptions.write")
        rx = self._store.get_prescription(rx_id)
        if not rx:
            self.last_error = "No such prescription."
            return False
        return self._act(p, self._store.stop_prescription(rx_id, p.staff_id), f"prescription.stop:{rx_id}", patient_id=rx["patient_id"])

    # ------------------------------------------------------------------ patients
    def _patient_allowed(self, p, patient_id) -> bool:
        if p.can("patient.view_all"):
            return True
        return p.can("patient.view_assigned") and any(h["patient_id"] == patient_id for h in self.list_handoffs())

    def list_patients(self) -> list:
        p = self.principal
        if p.can("patient.view_all"):
            return self._store.list_patients()
        ids = {h["patient_id"] for h in self.list_handoffs()} if p.can("patient.view_assigned") else set()
        return [x for x in self._store.list_patients() if x["id"] in ids]

    def get_patient(self, patient_id):
        p = self.principal
        if not self._patient_allowed(p, patient_id):
            self._deny(p, "open this patient's record", patient_id)
        self._audit_read(p, "staff.viewed_patient", patient_id)
        return self._store.get_patient(patient_id)

    def has_clinical_records(self) -> bool:
        from .. import clinical_record
        return clinical_record.available(self._store)

    def clinical_record(self, patient_id):
        """The patient's synthetic clinical history from the hospital source (ADR-021), read-only. Same rule as the patient record: staff who hold
        one of the patient's requests, or may see every patient. Raises ClinicalRecordUnavailable, never a substitute."""
        from .. import clinical_record
        p = self.principal
        if not self._patient_allowed(p, patient_id):
            self._deny(p, "open this patient's clinical history", patient_id)
        self._audit_read(p, "staff.viewed_clinical_record", patient_id)
        return clinical_record.read(self._store.hospital.hospital_id, patient_id)

    def coordination_board(self) -> list:
        """One line per patient this person may see: journey stage, what the operational sources say about the visit, bed, insurance and bill, the
        state of the discharge summary, and the open requests. No clinical history. A source that is down reads as "not available"."""
        from .. import ports
        p, now, out = self.principal, self._store.now(), []
        waiting = {}
        for h in self.list_handoffs(["PENDING", "HUMAN_ACTIVE", "RETURNED_TO_AI"]):
            waiting.setdefault(h["patient_id"], []).append(h)
        for x in self.list_patients():
            v = ports.governed_view(x, self._store.hospital, now)
            facts, sources = v.get("facts") or {}, v["data_domains"]

            def say(domain, value):
                return value or ("nothing recorded" if sources[domain]["status"] == "available" else "not available")
            approved = self._store.get_approved_content(x["id"], "discharge_summary") or self._store.get_approved_content(x["id"], "discharge_instructions")
            out.append({"id": x["id"], "name": x["name"], "age": x["age"], "specialty": x["specialty"], "stage": x["stage"], "stage_owner": x["stage_owner"],
                        "family_contact": x["family_contact"] or "nothing recorded", "visit_date": say("visit", v.get("visit_date")),
                        "appointment_status": say("visit", v.get("appointment_status")), "insurance_status": say("insurance", v.get("insurance_status")),
                        "bill_note": say("billing", v.get("bill_note")), "bed": say("inpatient", facts.get("bed_note")),
                        "missing_docs": list(facts.get("insurance_missing_docs") or []), "open": waiting.get(x["id"], []),
                        "summary": "approved" if approved else "waiting for the doctor's approval" if self._store.list_content(x["id"], "discharge_summary", "DRAFT") else "not started"})
        self._audit_read(p, "staff.viewed_patient_board")
        return out

    def patient_requests(self, patient_id) -> list:
        """This patient's requests that this person may see, newest first."""
        p = self.principal
        if not self._patient_allowed(p, patient_id):
            self._deny(p, "open this patient's requests", patient_id)
        return [h for h in self._store.list_handoffs(patient_id=patient_id) if self._visible(p, h)]

    # ------------------------------------------------------------------ operations
    def list_audit(self, limit: int = 100) -> list:
        p = self.require("audit.view")
        self._audit_read(p, "staff.viewed_audit")
        return self._store.list_audit(limit)

    def list_schedule(self, now=None) -> list:
        p = self.principal
        if not (p.can("handoff.view_team") or p.can("handoff.view_all")):
            self._deny(p, "view the doctor schedule")
        return self._store.list_schedule(now)

    def run_scheduler(self, now: Optional[datetime] = None) -> dict:
        from ..workflow import run_all
        p = self.require("scheduler.run")
        res = run_all(self._store, now)
        self._act(p, True, "scheduler.run")
        return res

    def raise_system_event(self, patient_id, kind, detail="", minutes=None):
        """Simulated hospital-system events exist for development only: no real system is connected (CLAUDE.md §3)."""
        from ..auth import settings
        from ..workflow import raise_system_event
        p = self.require("events.simulate")
        if settings.is_production():
            self._deny(p, "simulate a hospital event in production")
        out = raise_system_event(self._store, patient_id, kind, detail, minutes=minutes)
        self._act(p, True, f"event.simulated:{kind}", out[0]["id"] if out else None, patient_id)
        return out

    # ------------------------------------------------------------------ operational metrics (ADR-013)
    def _adapter_health(self) -> dict:
        from .. import metrics
        return metrics.adapter_health()

    def ops_report(self, now=None, since=None) -> dict:
        """Outcome metrics for this hospital: counts, durations, teams and staff ids only (no patient text)."""
        from .. import metrics
        p = self.require("ops.view")
        report = metrics.operational(self._store, now, since)
        report["adapter_health"] = self._adapter_health()
        self._act(p, True, "ops.viewed_report")
        return report

    def staff_names(self) -> dict:
        self.require("ops.view")
        return {a.staff_id: a.display_name for a in self._auth.list_accounts()}

    # ------------------------------------------------------------------ Insights (ADR-017)
    def insights(self, filters=None, now=None) -> dict:
        """Aggregated coordination analytics for THIS hospital (the database's bound tenant): counts, rates, durations, team and
        category names only. Read-only. Needs ops.view (supervisor, auditor); the read is audited once per window."""
        from .. import insights
        p = self.require("ops.view")
        now = now or self._store.now()
        f = insights.validate_filters(filters or insights.default_filters(now), self._store.hospital)
        report = insights.cached_build(self._store, f, now, adapter_health=self._adapter_health())
        self._audit_read(p, "staff.viewed_insights")
        return report

    def ask_insights(self, question: str, filters=None, now=None) -> dict:
        """Answer an administrator's question from the Insights aggregates (insights_ask). Read-only; Claude, when enabled, sees
        aggregates only. Audited without the question text (it is free text typed by a person)."""
        from .. import insights_ask
        p = self.require("ops.view")
        names = [x["name"] for x in self._store.list_patients()]       # server-side only: to refuse questions naming a patient
        res = insights_ask.answer(self._store, question, filters, now, patient_names=names, adapter_health=self._adapter_health())
        self._store.audit(None, None, None, p.label, "staff.asked_insights",
                          {"staff_id": p.staff_id, "session": p.session_ref, "topics": res["topics"], "source": res["source"],
                           "ai": res["ai"], "question_chars": len(question or "")})
        return res

    # ------------------------------------------------------------------ roster (ADR-012)
    def now(self):
        """Coordination time (ADR-016): what roster coverage, SLA and the scheduler tick are judged on. Not a session clock."""
        return self._store.now()

    def roster_coverage(self, now=None) -> list:
        from .. import roster
        p = self.principal
        if not (p.can("roster.manage") or p.can("ops.view")):
            self._deny(p, "view the roster")
        with self._store.connect(write=False) as con:
            return roster.coverage(con, self._store.hospital, now or self._store.now())

    def roster_shifts(self, now=None, hours: int = 24) -> list:
        from .. import roster
        p = self.principal
        if not (p.can("roster.manage") or p.can("ops.view")):
            self._deny(p, "view the roster")
        return roster.list_shifts(self._store, now or self._store.now(), hours)

    def add_shift(self, staff_id, team, starts, ends, role="primary") -> int:
        from .. import roster
        return roster.add_shift(self._store, self, staff_id, team, starts, ends, role)

    def cancel_shift(self, shift_id, reason) -> bool:
        from .. import roster
        return roster.cancel_shift(self._store, self, shift_id, reason)

    def seed_demo_roster(self, day=None) -> int:
        """Fabricated demo shifts (development only)."""
        from .. import roster
        from ..auth import settings
        p = self.require("roster.manage")
        if settings.is_production() or self._auth.provider != "demo":
            self._deny(p, "seed demo shifts outside a demo")
        n = roster.seed_demo_roster(self._store, day or self._store.now())
        self._act(p, True, f"roster.demo_seeded:{n}")
        return n

    def logout(self) -> bool:
        return self._auth.logout(self._token)
