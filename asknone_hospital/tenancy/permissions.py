"""The permission catalogue and the built-in role templates (ADR-022).

Authorisation asks for a PERMISSION, never for a role name. The catalogue is seeded by the migrations (table asknone.permissions) and is
the same for every hospital. Roles are rows a hospital owns: a new hospital gets a copy of each template and may change every copy, or
create its own roles, without a code change. No role gets a permission that is not listed here: everything else is denied.
"""

_REQUESTS = {"handoff.view_team", "handoff.create", "handoff.act", "patient.view_assigned"}
_DESK = {"patient.lookup", "appointments.manage", "visits.manage"}

TEMPLATES = {   # template key -> (role name, description, permissions)
    "receptionist": ("Receptionist", "Front desk: finds and registers patients, appointments, visits and the queue. No clinical, admission or bill details.",
                     _REQUESTS | _DESK | {"patient.register"}),
    "doctor": ("Doctor", "Patients in care: clinical history, prescriptions, appointments and approval of clinical content. No administration.",
               _REQUESTS | {"patient.view_placed", "patient.view_admissions", "clinical.view", "prescriptions.read", "prescriptions.write",
                            "content.review", "visits.manage", "appointments.manage"}),
    "nurse": ("Nurse", "Patients in care: clinical history and admission details, prescriptions read-only.",
              _REQUESTS | {"patient.view_placed", "patient.view_admissions", "clinical.view", "prescriptions.read", "visits.manage"}),
    "care_coordinator": ("Care Coordinator", "Follows families through the journey, including admission and bill status.",
                         _REQUESTS | {"patient.view_placed", "patient.view_admissions", "patient.view_financial", "patient.register", "patient.place",
                                      "appointments.manage"}),
    "department_supervisor": ("Department Supervisor", "Sees and reassigns every request, manages the roster, views analytics.",
                              _REQUESTS | _DESK | {"handoff.view_all", "handoff.act_any_team", "handoff.reassign_any", "patient.view_placed",
                                           "patient.view_admissions", "patient.place", "roster.manage", "scheduler.run", "ops.view"}),
    "billing": ("Billing Staff", "Bills of every patient, and bill and estimate questions of its own team.", _REQUESTS | {"patient.view_financial", "patient.lookup"}),
    "insurance": ("Insurance Staff", "Insurance questions of its own team, with admission details.",
                  _REQUESTS | {"patient.view_financial", "patient.view_admissions"}),
    "hospital_super_admin": ("Hospital Super Admin", "Employees, departments, roles, configuration, dashboards and audit of this hospital. "
                                                     "No patient records.",
                             {"staff.manage", "departments.manage", "roles.manage", "roster.manage", "config.view", "config.propose", "config.approve",
                              "config.activate", "ops.view", "audit.view", "audit.export", "elevation.approve"}),
    # Kept apart from the administrator on purpose: who hands out roles is not who approves patient access (access.py).
    "access_approver": ("Access Approver", "Approves or rejects patient access that an administrator requested. No patient records and no administration.",
                        {"grants.approve"}),
}
ADMIN_TEMPLATE = "hospital_super_admin"
APPROVER_TEMPLATE = "access_approver"
# A hospital must always keep somebody who can do both: otherwise nobody could repair its access.
ADMIN_CORE = frozenset({"staff.manage", "roles.manage"})

# What a patient record shows without any further permission, and what each permission adds. A field listed nowhere is not shown.
PROFILE_FIELDS = {"id", "name", "age", "language", "hospital", "specialty", "stage", "stage_name", "stage_owner", "owner", "family_contact", "visit_date",
                  "appointment_status", "next_update", "booked_appointments", "updated_at"}
PROFILE_FACTS = {"queue_note", "delay_minutes"}
FIELD_PERMISSIONS = {
    "clinical.view": ({"last_doctor_update", "journey_note"}, {"diagnostics_note", "pharmacy_note"}),
    "patient.view_admissions": (set(), {"bed_note", "surgery_note"}),
    "patient.view_financial": ({"insurance_status", "insurance_detail", "estimate_inr", "running_bill_inr", "bill_note"},
                               {"insurance_missing_docs", "deposit_inr", "package_inclusions", "package_exclusions", "room_rent_note"}),
}


def redact(patient, can):
    """The patient record as this person may see it. Hidden fields are named in `withheld`, so a screen can say so."""
    if patient is None:
        return None
    fields, facts = set(PROFILE_FIELDS), set(PROFILE_FACTS)
    withheld = []
    for permission, (more_fields, more_facts) in FIELD_PERMISSIONS.items():
        if can(permission):
            fields |= more_fields
            facts |= more_facts
        else:
            withheld.append(permission)
    out = {k: v for k, v in patient.items() if k in fields}
    out["facts"] = {k: v for k, v in (patient.get("facts") or {}).items() if k in facts}
    if "data_domains" in patient:                         # status and source of each hospital feed: no values
        out["data_domains"] = patient["data_domains"]
    out["withheld"] = withheld
    return out
