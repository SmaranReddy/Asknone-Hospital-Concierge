"""TenantStaffScope: StaffScope for the shared backend. Every rule of StaffScope still applies; this adds (ADR-022):

- attributes: a patient is visible through an assigned request, a care-team relationship or a shared site / department / ward placement;
- field-level access: clinical, admission and financial details need their own permissions, on patient records and on requests;
  The conversation itself is never cut: whoever may open a request reads what the family and the assistant wrote (CLAUDE.md section 5);
- a doctor prescribes only for patients they may open.
"""
from .. import metrics, ports
from ..auth.identity import DEMO_ACCOUNTS
from ..hospital_config import CORE_HANDOFF_TYPES
from ..nlu import make_summary
from ..staff.scope import StaffForbidden, StaffScope
from . import permissions

RECORD_PERMISSIONS = {"insurance_status": "patient.view_financial", "estimate_inr": "patient.view_financial", "running_bill_inr": "patient.view_financial",
                      "last_doctor_update": "clinical.view", "appointment_status": None, "next_update": None, "data_sources": None}


class NotFound(LookupError):
    pass


class TenantStaffScope(StaffScope):
    def _adapter_health(self):
        return metrics.adapter_health(self._store.hospital.hospital_id)

    def _visible(self, p, h):
        """Owning a request does not outlive the right to handle requests: a revoked permission closes it at once."""
        return super()._visible(p, h) and (p.can("handoff.act") or p.can("handoff.view_team") or p.can("handoff.view_all"))

    # ------------------------------------------------------------------ requests, without the details this person may not see
    def _shape(self, p, h):
        h = dict(h, patient=permissions.redact(h.get("patient"), p.can))
        h["records"] = {k: v for k, v in (h.get("records") or {}).items()
                        if k in RECORD_PERMISSIONS and (RECORD_PERMISSIONS[k] is None or p.can(RECORD_PERMISSIONS[k]))}
        if not p.can("patient.view_financial"):           # the generated summary quotes insurance, estimate and bill on one line
            h["summary"] = "\n".join("Records on file: withheld (insurance and bill details)" if line.startswith("Records on file:") else line
                                     for line in (h.get("summary") or "").split("\n"))
        return h

    def list_handoffs(self, statuses=None):
        p = self.principal
        return [self._shape(p, h) for h in super().list_handoffs(statuses)]

    def get_handoff(self, handoff_id):
        return self._shape(self.principal, super().get_handoff(handoff_id))

    def patient_requests(self, patient_id):
        p = self.principal
        return [self._shape(p, h) for h in super().patient_requests(patient_id)]

    def create_request(self, patient_id, handoff_type, note, reached=False):
        """A staff member raises a request for a patient they may open. Routing, priority and SLA come from the hospital's configuration.
        `reached`: the patient desk has already checked that this person may see who the patient is (desk.py)."""
        p = self.require("handoff.create")
        if handoff_type not in CORE_HANDOFF_TYPES:
            raise ValueError("unknown request type")
        note = " ".join((note or "").split())
        if not note:
            raise ValueError("say what is needed")
        store, hospital = self._store, self._store.hospital
        patient = ports.governed_view(store.get_patient(patient_id), hospital, store.now()) if reached else self._open(p, patient_id)
        conv = store.get_latest_conversation(patient_id)
        conv_id = conv["id"] if conv else store.create_conversation(patient_id)
        _team, priority, _a, _r, reason, step = hospital.profile(handoff_type)
        team = hospital.team_for(handoff_type, patient["stage"])
        ctx = store.get_context(conv_id)
        summary = make_summary(patient, ctx, handoff_type, handoff_type, note, [], team, hospital.contact_for(team), reason, step, None,
                               extra=f"Raised by staff: {p.label}.")
        h, created = store.create_handoff(patient, conv_id, handoff_type, priority, team, summary, note, reason=reason, next_step=step, context=ctx)
        self._act(p, True, "request.created" if created else "request.already_open", h["id"], patient_id)
        return self._shape(p, h), created

    # ------------------------------------------------------------------ patients
    def _open(self, p, patient_id):
        patient = self._store.get_patient(patient_id) if isinstance(patient_id, str) else None
        if patient is None or not self._patient_allowed(p, patient_id):
            self._deny(p, "open this patient's record", patient_id)
        return ports.governed_view(patient, self._store.hospital, self._store.now())

    def _reachable(self, p):
        """Patient ids this person reaches through a relationship or a placement."""
        ids = set()
        with self._store.connect(False) as con:
            if p.can("patient.view_assigned"):
                ids |= {r["patient_id"] for r in con.execute("SELECT patient_id FROM care_team WHERE staff_id=?", (p.staff_id,)).fetchall()}
                ids |= {r["patient_id"] for r in con.execute("SELECT patient_id FROM handoffs WHERE accepted_by_id=?", (p.staff_id,)).fetchall()}
                if p.can("handoff.view_all"):
                    ids |= {r["patient_id"] for r in con.execute("SELECT DISTINCT patient_id FROM handoffs").fetchall()}
                elif p.can("handoff.view_team") and p.teams:
                    ids |= {r["patient_id"] for r in con.execute(f"SELECT DISTINCT patient_id FROM handoffs WHERE assigned_to IN "
                                                                f"({','.join('?' * len(p.teams))})", tuple(p.teams)).fetchall()}
            if p.can("patient.view_placed"):              # an empty department or ward on the staff side means the whole site or department
                ids |= {r["patient_id"] for r in con.execute(
                    "SELECT pp.patient_id FROM patient_placements pp JOIN effective_placements sp ON sp.site_id=pp.site_id "
                    "AND (sp.department_id IS NULL OR sp.department_id=pp.department_id) AND (sp.ward_id IS NULL OR sp.ward_id=pp.ward_id) "
                    "WHERE sp.staff_id=?", (p.staff_id,)).fetchall()}
        return ids

    def _patient_allowed(self, p, patient_id):
        return p.can("patient.view_all") or patient_id in self._reachable(p)

    def list_patients(self):
        p = self.principal
        ids = None if p.can("patient.view_all") else self._reachable(p)
        now = self._store.now()
        return [permissions.redact(ports.governed_view(x, self._store.hospital, now), p.can)
                for x in self._store.list_patients() if ids is None or x["id"] in ids]

    def get_patient(self, patient_id):
        p = self.principal
        patient = self._open(p, patient_id)
        self._audit_read(p, "staff.viewed_patient", patient_id)
        return permissions.redact(patient, p.can)

    def clinical_record(self, patient_id):
        self.require("clinical.view")
        if not self.has_clinical_records():
            self._open(self.principal, patient_id)        # who may not open the patient is refused first
            raise NotFound("this hospital has no clinical history connected")
        try:
            return super().clinical_record(patient_id)
        except RuntimeError as exc:                       # unavailable for this patient: said so, never a substitute
            if type(exc).__name__ != "ClinicalRecordUnavailable":       # by name: only staff/scope.py may import that module (static test)
                raise
            raise NotFound(str(exc)) from None

    def register_patient(self, name, age=None, language="English", specialty=None, family_contact=None):
        p = self.require("patient.register")
        name = " ".join((name or "").split())
        if not name or len(name) > 120:
            raise ValueError("a patient needs a name of at most 120 characters")
        hospital, now = self._store.hospital, self._store._ts()
        if language not in hospital.languages:
            raise ValueError(f"language must be one of {', '.join(hospital.languages)}")
        with self._store.connect() as con:
            used = [int(r["id"][3:]) for r in con.execute("SELECT id FROM patients").fetchall() if r["id"].startswith("PT-") and r["id"][3:].isdigit()]
            # Never a number a demo phone account signs in to: a stranger with a demo number would open this patient's record.
            pid = f"PT-{max([*used, *(int(a['patient_id'][3:]) for a in DEMO_ACCOUNTS)]) + 1}"
            con.execute("INSERT INTO patients(id,name,age,language,hospital,specialty,stage,owner,family_contact,updated_at) VALUES(?,?,?,?,?,?,1,?,?,?)",
                        (pid, name, age, language, hospital.hospital_name, specialty, hospital.stage_owners[1], family_contact, now))
            con.execute("INSERT INTO care_team(patient_id,staff_id,relationship,added_by,added_at) VALUES(?,?,?,?,?)",
                        (pid, p.staff_id, "registered the patient", p.staff_id, now))
            self._store._audit(con, pid, None, None, p.label, "patient.registered", {"staff_id": p.staff_id, "session": p.session_ref})
        return self.get_patient(pid)

    def place_patient(self, patient_id, site_id, department_id=None, ward_id=None):
        p = self.require("patient.place")
        self._open(p, patient_id)
        with self._store.connect() as con:
            check_place(con, site_id, department_id, ward_id)
            con.execute("INSERT OR REPLACE INTO patient_placements(patient_id,site_id,department_id,ward_id,updated_by,updated_at) VALUES(?,?,?,?,?,?)",
                        (patient_id, site_id, department_id, ward_id, p.staff_id, self._store._ts()))
        return self._act(p, True, "patient.placed", patient_id=patient_id)

    def set_care_team(self, patient_id, staff_id, relationship):
        """Add an employee to the patient's care team, or remove them (relationship None)."""
        p = self.require("patient.place")
        self._open(p, patient_id)
        if staff_id == p.staff_id and relationship:       # everybody reaches a new patient through somebody else's decision
            self._deny(p, "add oneself to a care team", patient_id)
        with self._store.connect() as con:
            con.execute("DELETE FROM care_team WHERE patient_id=? AND staff_id=?", (patient_id, staff_id))
            if relationship:
                if not con.execute("SELECT 1 FROM staff_accounts WHERE staff_id=? AND active=1", (staff_id,)).fetchone():
                    raise NotFound("no such active employee")
                con.execute("INSERT INTO care_team(patient_id,staff_id,relationship,added_by,added_at) VALUES(?,?,?,?,?)",
                            (patient_id, staff_id, relationship.strip(), p.staff_id, self._store._ts()))
        return self._act(p, True, "patient.care_team_changed", patient_id=patient_id)

    # ------------------------------------------------------------------ prescriptions: only for patients this doctor may open
    def _rx_allowed(self, p, patient_id):
        return (p.can("prescriptions.write") or p.can("prescriptions.read")) and self._patient_allowed(p, patient_id)

    def prescribable_patients(self):
        self.require("prescriptions.write")
        return self.list_patients()

    def prescribe(self, patient_id, medicine, instructions):
        self._open(self.require("prescriptions.write"), patient_id)
        return super().prescribe(patient_id, medicine, instructions)

    def stop_prescription(self, rx_id):
        rx = self._store.get_prescription(rx_id)
        self._open(self.require("prescriptions.write"), rx["patient_id"] if rx else None)
        return super().stop_prescription(rx_id)

    # ------------------------------------------------------------------ clinical drafts: of patients this doctor may open
    def list_drafts(self):
        p = self.require("content.review")
        ids = None if p.can("patient.view_all") else self._reachable(p)
        return [d for d in super().list_drafts() if ids is None or d["patient_id"] in ids]

    def review_content(self, content_id, action, edited_body=None):
        if content_id not in {d["id"] for d in self.list_drafts()}:
            self._deny(self.principal, "review this content", content_id)
        return super().review_content(content_id, action, edited_body)

    # ------------------------------------------------------------------ operations
    def list_audit(self, limit=100):
        """Audit events. Their details can quote a family's words, so somebody who may not open every patient sees who did what and when, only."""
        full = self.principal.can("patient.view_all")
        return [e if full or not e["patient_id"] else {**e, "details": '"withheld: patient information"'} for e in super().list_audit(limit)]

    def raise_system_event(self, *args, **kw):
        if not self._store.synthetic:
            self._deny(self.require("events.simulate"), "simulate an event in a real hospital")
        return super().raise_system_event(*args, **kw)


def check_place(con, site_id, department_id=None, ward_id=None):
    """The place exists in THIS hospital, is active, and its parts belong together."""
    if ward_id and not department_id:
        raise ValueError("a ward needs its department")
    ok = con.execute("SELECT 1 FROM sites WHERE id=? AND active", (site_id,)).fetchone()
    if ok and department_id:
        ok = con.execute("SELECT 1 FROM departments WHERE id=? AND site_id=? AND active", (department_id, site_id)).fetchone()
    if ok and ward_id:
        ok = con.execute("SELECT 1 FROM wards WHERE id=? AND department_id=? AND active", (ward_id, department_id)).fetchone()
    if not ok:
        raise NotFound("no such site, department or ward")


__all__ = ["NotFound", "StaffForbidden", "TenantStaffScope", "check_place"]
