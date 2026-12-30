"""The permission catalogue and the built-in role templates (ADR-022).

Authorisation asks for a PERMISSION, never for a role name. The catalogue is seeded by the migrations (table asknone.permissions) and is
the same for every hospital. Roles are rows a hospital owns: a new hospital gets a copy of each template and may change every copy, or
create its own roles, without a code change. No role gets a permission that is not listed here: everything else is denied.
"""

_REQUESTS = {"handoff.view_team", "handoff.create", "handoff.act", "patient.view_assigned"}
_DESK = {"patient.lookup", "appointments.manage", "visits.manage"}
_OWN, _TEAM = {"reports.own"}, {"reports.own", "reports.team"}     # REPORT_PERMISSION_MATRIX.md
_WHOLE = {"reports.hospital", "reports.flow", "reports.export"}

TEMPLATES = {   # template key -> (role name, description, permissions)
    "receptionist": ("Receptionist", "Front desk: finds and registers patients, appointments, visits and the queue. No clinical, admission or bill details.",
                     _REQUESTS | _DESK | _OWN | {"patient.register", "reports.flow"}),
    "doctor": ("Doctor", "Patients in care: clinical history, prescriptions, appointments and approval of clinical content. No administration.",
               _REQUESTS | _OWN | {"patient.view_placed", "patient.view_admissions", "clinical.view", "prescriptions.read", "prescriptions.write",
                            "content.review", "visits.manage", "appointments.manage"}),
    "nurse": ("Nurse", "Patients in care: clinical history and admission details, prescriptions read-only.",
              _REQUESTS | _TEAM | {"patient.view_placed", "patient.view_admissions", "clinical.view", "prescriptions.read", "visits.manage"}),
    "care_coordinator": ("Care Coordinator", "Follows families through the journey, including admission and bill status.",
                         _REQUESTS | _TEAM | {"patient.view_placed", "patient.view_admissions", "patient.view_financial", "patient.register", "patient.place",
                                      "appointments.manage"}),
    "department_supervisor": ("Department Supervisor", "Sees and reassigns every request, manages the roster, views analytics.",
                              _REQUESTS | _DESK | _TEAM | _WHOLE | {"reports.workforce", "reports.staffing", "handoff.view_all", "handoff.act_any_team", "handoff.reassign_any", "patient.view_placed",
                                           "patient.view_admissions", "patient.place", "roster.manage", "scheduler.run", "ops.view"}),
    "billing": ("Billing Staff", "Bills of every patient, and bill and estimate questions of its own team.", _REQUESTS | _TEAM | {"patient.view_financial", "patient.lookup", "reports.finance", "reports.export"}),
    "insurance": ("Insurance Staff", "Insurance questions of its own team, with admission details.",
                  _REQUESTS | _TEAM | {"patient.view_financial", "patient.view_admissions"}),
    "hospital_super_admin": ("Hospital Super Admin", "Employees, departments, roles, configuration, dashboards and audit of this hospital. "
                                                     "No patient records.",
                             {"staff.manage", "departments.manage", "roles.manage", "roster.manage", "config.view", "config.propose", "config.approve",
                              "config.activate", "ops.view", "audit.view", "audit.export", "elevation.approve", "reports.staffing", "reports.admin"} | _WHOLE),
    # Kept apart from the administrator on purpose: who hands out roles is not who approves patient access (access.py).
    "access_approver": ("Access Approver", "Approves or rejects patient access that an administrator requested. No patient records and no administration.",
                        {"grants.approve"}),
    # Management: figures, no patient record. What a manager may open behind a figure needs the patient permissions, which are approved one by one.
    "executive": ("Executive", "Hospital-wide figures and reports: requests, SLA, patient flow, billing by month, employees. No patient records and no names of employees in reports.",
                  _WHOLE | {"reports.finance", "reports.staffing"}),
    "general_manager": ("General Manager", "Hospital-wide figures and reports, including workload by employee and billing by month. No patient records.",
                        _WHOLE | {"reports.finance", "reports.staffing", "reports.workforce"}),
    "operations_manager": ("Operations Manager", "Hospital-wide figures on requests, SLA, patient flow and workload by employee. No billing and no patient records.",
                           _WHOLE | {"reports.workforce", "reports.staffing"}),
    "department_head": ("Department Head", "Figures and requests of the own departments, with workload by employee. Nothing of other departments.",
                        _TEAM | {"reports.workforce", "reports.export", "handoff.view_team"}),
    "finance_head": ("Finance Head", "Billing figures and the bills behind them. No clinical records.",
                     {"reports.finance", "reports.export", "patient.view_financial", "patient.lookup"}),
    "hr_manager": ("HR Manager", "Employees by status, role and department, the duty roster and administrative activity. No patient records and no requests.",
                   {"reports.staffing", "reports.admin", "reports.export"}),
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
