"""Migration 0005 on a hospital that was in use before it: what it adds, what it leaves alone, and the way back."""
import os
import unittest

import psycopg

from asknone_hospital.tenancy import permissions
from tests import pg_cluster, tenancy_helpers as th

MANAGERS = ("executive", "general_manager", "operations_manager", "department_head", "finance_head", "hr_manager")


@th.needs_postgres
class Migration(unittest.TestCase):
    def test_down_and_up_on_a_hospital_in_use(self):
        from asknone_hospital.tenancy import platform_admin
        from asknone_hospital.tenancy.db import Database
        from scripts import backend_db
        urls = pg_cluster.database(f"intel_migration_{os.getpid()}")
        db = Database(urls["app"], urls["control"], pool_size=2)
        try:
            with db.control() as con:
                platform_admin.create_tenant(con, "test", "old", "Old (synthetic)", th.NOW)
        finally:
            db.close()
        with psycopg.connect(urls["admin"], autocommit=True) as c:
            def roles():
                out = {}
                for template, perm in c.execute("SELECT r.template, p.permission FROM asknone.roles r JOIN asknone.role_permissions p ON p.tenant_id=r.tenant_id AND p.role_id=r.id").fetchall():
                    out.setdefault(template, set()).add(perm)
                return out
            wanted = {k: set(v[2]) for k, v in permissions.TEMPLATES.items()}
            self.assertEqual(roles(), wanted)
            backend_db.migrate(urls["owner"], "0004", down=True)
            self.assertEqual(roles(), {k: {x for x in v if not x.startswith("reports.")} for k, v in wanted.items() if k not in MANAGERS})
            self.assertEqual(c.execute("SELECT count(*), to_regclass('asknone.report_runs') FROM asknone.permissions").fetchone(), (35, None))
            c.execute("UPDATE asknone.roles SET name='general manager' WHERE template='nurse'")                  # the hospital uses this name already
            c.execute("DELETE FROM asknone.role_permissions p USING asknone.roles r WHERE r.id=p.role_id AND r.template='doctor' AND p.permission='clinical.view'")
            backend_db.migrate(urls["owner"], "head")
            self.assertEqual(roles(), {**wanted, "doctor": wanted["doctor"] - {"clinical.view"}})               # the same as a new hospital, and the hospital's own change stays
            self.assertEqual(c.execute("SELECT name FROM asknone.roles WHERE template='general_manager'").fetchone()[0], "General Manager (AskNone)")
            self.assertEqual(c.execute("SELECT count(*) FROM asknone.permissions WHERE category='reports' AND NOT sensitive").fetchone()[0], 9)
            for t in ("report_runs", "saved_reports", "roles", "role_permissions", "membership_roles"):
                self.assertEqual(c.execute("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid=%s::regclass", (f"asknone.{t}",)).fetchone(), (True, True), t)
            # a role somebody has is not taken away on the way back
            c.execute("INSERT INTO asknone.users(id,login,display_name,kind,created_at) VALUES('U','u','U (demo)','staff','x')")
            c.execute("INSERT INTO asknone.memberships(tenant_id,staff_id,user_id,display_name,status,created_by,created_at,updated_at) VALUES('old','ST-ABCD1234','U','U (demo)','ACTIVE','x','x','x')")
            c.execute("INSERT INTO asknone.membership_roles(tenant_id,staff_id,role_id,granted_by,granted_at) SELECT 'old','ST-ABCD1234',id,'x','x' FROM asknone.roles WHERE template='department_head'")
            backend_db.migrate(urls["owner"], "0004", down=True)
            self.assertEqual({k for k in roles() if k in MANAGERS}, {"department_head"})
            backend_db.migrate(urls["owner"], "head")                                                            # and it does not stop the way forward
            self.assertEqual(roles(), {**wanted, "doctor": wanted["doctor"] - {"clinical.view"}})


if __name__ == "__main__":
    unittest.main()
