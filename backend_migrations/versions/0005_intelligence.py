"""AskNone Intelligence: report permissions, stored reports, management roles (ADR-027).

Revision ID: 0005
Revises: 0004

- Nine `reports.*` permissions. They open FIGURES, never a patient record, so they need no approval by a second person; the records behind a figure
  still need the patient permissions, which do.
- `report_runs` keeps every generated report exactly as it was shown (an export renders this row), `saved_reports` only what was asked for.
- Hospitals that exist get the six management roles, without members, and the new permissions on their copies of the built-in roles.

Downgrade removes the tables with their contents, the permissions, and those of the six roles that nobody has.
"""
import re

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

T = "tenant_id TEXT NOT NULL DEFAULT asknone.current_tenant() REFERENCES asknone.tenants(id)"
OWNER = "FOREIGN KEY (tenant_id, staff_id) REFERENCES asknone.memberships(tenant_id, staff_id)"
TABLES = (
    f"""CREATE TABLE asknone.report_runs ({T}, id TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('report','overview')), staff_id TEXT NOT NULL, title TEXT NOT NULL,
        question TEXT, spec_json TEXT NOT NULL, scope_json TEXT NOT NULL, result_json TEXT NOT NULL, records_json TEXT NOT NULL, created_at TEXT NOT NULL,
        seq BIGINT GENERATED ALWAYS AS IDENTITY, PRIMARY KEY (tenant_id, id), {OWNER})""",
    "CREATE INDEX ON asknone.report_runs (tenant_id, staff_id, kind, seq)",
    f"""CREATE TABLE asknone.saved_reports ({T}, id TEXT NOT NULL, staff_id TEXT NOT NULL, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', spec_json TEXT NOT NULL,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY (tenant_id, id), {OWNER})""",
    "CREATE INDEX ON asknone.saved_reports (tenant_id, staff_id)")
RIGHTS = {"report_runs": "SELECT, INSERT, DELETE", "saved_reports": "SELECT, INSERT, DELETE, UPDATE (name, description, spec_json, updated_at)"}      # a generated report never changes
PERMISSIONS = (
    ("reports.hospital", "Request and SLA figures of the whole hospital"), ("reports.team", "Request, SLA and appointment figures of the own departments"),
    ("reports.own", "Figures about the own work"), ("reports.flow", "Appointment, visit, registration and queue figures of the whole hospital"),
    ("reports.finance", "Billing figures; without the right to bill details by complete months only"), ("reports.workforce", "Workload figures by employee, within the figures the person may see"),
    ("reports.staffing", "Employee and duty roster figures"), ("reports.admin", "Figures on administrative actions, access and configuration changes"),
    ("reports.export", "Download reports as PDF, Excel or CSV"))
# Frozen here: a migration must not change when tenancy/permissions.py does.
_WHOLE, _TEAM = ("reports.hospital", "reports.flow", "reports.export"), ("reports.own", "reports.team")
ADD = {"receptionist": ("reports.own", "reports.flow"), "doctor": ("reports.own",), "nurse": _TEAM, "care_coordinator": _TEAM, "insurance": _TEAM,
       "department_supervisor": (*_TEAM, *_WHOLE, "reports.workforce", "reports.staffing"), "billing": (*_TEAM, "reports.finance", "reports.export"),
       "hospital_super_admin": (*_WHOLE, "reports.staffing", "reports.admin")}
NEW = {
    "executive": ("Executive", "Hospital-wide figures and reports: requests, SLA, patient flow, billing by month, employees. No patient records and no names of employees in reports.",
                  (*_WHOLE, "reports.finance", "reports.staffing")),
    "general_manager": ("General Manager", "Hospital-wide figures and reports, including workload by employee and billing by month. No patient records.",
                        (*_WHOLE, "reports.finance", "reports.staffing", "reports.workforce")),
    "operations_manager": ("Operations Manager", "Hospital-wide figures on requests, SLA, patient flow and workload by employee. No billing and no patient records.",
                           (*_WHOLE, "reports.workforce", "reports.staffing")),
    "department_head": ("Department Head", "Figures and requests of the own departments, with workload by employee. Nothing of other departments.",
                        (*_TEAM, "reports.workforce", "reports.export", "handoff.view_team")),
    "finance_head": ("Finance Head", "Billing figures and the bills behind them. No clinical records.", ("reports.finance", "reports.export", "patient.view_financial", "patient.lookup")),
    "hr_manager": ("HR Manager", "Employees by status, role and department, the duty roster and administrative activity. No patient records and no requests.",
                   ("reports.staffing", "reports.admin", "reports.export")),
}
FORCED = ("roles", "role_permissions", "membership_roles")


def _run(sql):
    op.get_bind().exec_driver_sql(sql)


def _force(on):                                           # the owner has no policy: under FORCE it would see, and change, nothing
    for t in FORCED:
        _run(f"ALTER TABLE asknone.{t} {'FORCE' if on else 'NO FORCE'} ROW LEVEL SECURITY")


def upgrade():
    for sql in TABLES:
        _run(re.sub(r"\bTEXT\b", 'TEXT COLLATE "C"', sql))
    for t, rights in RIGHTS.items():
        _run(f"ALTER TABLE asknone.{t} ENABLE ROW LEVEL SECURITY")
        _run(f"ALTER TABLE asknone.{t} FORCE ROW LEVEL SECURITY")
        _run(f"CREATE POLICY tenant_isolation ON asknone.{t} FOR ALL TO asknone_app USING (tenant_id = (SELECT asknone.current_tenant())) "
             f"WITH CHECK (tenant_id = (SELECT asknone.current_tenant()))")
        _run(f"GRANT {rights} ON asknone.{t} TO asknone_app")
    for key, description in PERMISSIONS:
        _run(f"INSERT INTO asknone.permissions(key, category, administrative, description, sensitive) VALUES ('{key}', 'reports', FALSE, '{description}', FALSE)")
    _force(False)
    for template, perms in ADD.items():
        for perm in perms:
            _run(f"INSERT INTO asknone.role_permissions(tenant_id, role_id, permission) SELECT tenant_id, id, '{perm}' FROM asknone.roles WHERE template = '{template}' ON CONFLICT DO NOTHING")
    stamp = "to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS') || '+00:00'"
    for key, (name, description, perms) in NEW.items():     # a hospital that already has a role of this name keeps it; ours says where it comes from
        _run(f"INSERT INTO asknone.roles(tenant_id, id, name, description, template, updated_at) SELECT t.id, 'ROLE-' || upper(substr(md5(t.id || '{key}'), 1, 8)), "
             f"CASE WHEN EXISTS (SELECT 1 FROM asknone.roles r WHERE r.tenant_id = t.id AND lower(r.name) = lower('{name}')) THEN '{name} (AskNone)' ELSE '{name}' END, "
             f"'{description}', '{key}', {stamp} FROM asknone.tenants t WHERE NOT EXISTS (SELECT 1 FROM asknone.roles r WHERE r.tenant_id = t.id AND r.template = '{key}')")
        for perm in perms:
            _run(f"INSERT INTO asknone.role_permissions(tenant_id, role_id, permission) SELECT tenant_id, id, '{perm}' FROM asknone.roles WHERE template = '{key}' ON CONFLICT DO NOTHING")
    _force(True)


def downgrade():
    for t in ("saved_reports", "report_runs"):
        _run(f"DROP TABLE asknone.{t}")
    keys, new = ", ".join(f"'{k}'" for k, _d in PERMISSIONS), ", ".join(f"'{k}'" for k in NEW)
    _force(False)
    _run(f"DELETE FROM asknone.role_permissions WHERE permission IN ({keys})")
    unused = f"template IN ({new}) AND NOT EXISTS (SELECT 1 FROM asknone.membership_roles m WHERE m.tenant_id = r.tenant_id AND m.role_id = r.id)"
    _run(f"DELETE FROM asknone.role_permissions p USING asknone.roles r WHERE p.tenant_id = r.tenant_id AND p.role_id = r.id AND r.{unused}")
    _run(f"DELETE FROM asknone.roles r WHERE r.{unused}")
    _force(True)
    _run(f"DELETE FROM asknone.permissions WHERE key IN ({keys})")
