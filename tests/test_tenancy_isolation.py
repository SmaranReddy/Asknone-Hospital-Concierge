"""Tenant isolation in the database and in the storage layer (ADR-022). Real PostgreSQL, as the application's own role; synthetic data.

The two layers are tested separately: row-level security with the application's filtering bypassed (raw SQL), and the application's filtering
with row-level security bypassed (a superuser connection).
"""
import threading
import unittest

import psycopg
from psycopg.rows import dict_row

from asknone_hospital.agent import handle_message
from asknone_hospital.tenancy import permissions, sql

from tests import pg_cluster, tenancy_helpers as th

SCHEMA_ONLY = {"staff_accounts", "effective_placements"}


def in_threads(*jobs):
    """Run the jobs at the same moment. Returns [(result, exception)]."""
    out, barrier = [None] * len(jobs), threading.Barrier(len(jobs))

    def run(i, job):
        barrier.wait()
        try:
            out[i] = (job(), None)
        except Exception as exc:
            out[i] = (None, exc)
    threads = [threading.Thread(target=run, args=(i, j)) for i, j in enumerate(jobs)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return out


@th.needs_postgres
class TwoHospitals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from asknone_hospital.tenancy.db import PgStore
        cls.urls, cls.db = pg_cluster.database(), th.db()
        cls.a, cls.b = th.new_hospital("a"), th.new_hospital("b")
        cls.store_a, cls.store_b = PgStore(cls.db, cls.a), PgStore(cls.db, cls.b)
        cls.requests = {}
        for store in (cls.store_a, cls.store_b):
            conv = store.create_conversation("PT-1001")
            cls.requests[store.tenant_id] = handle_message(store, store.get_patient("PT-1001"), conv, "I'd like to talk to a human")["handoff_id"]

    def raw(self, tenant=None):
        """asknone_app with NO application layer: exactly what an SQL injection or a forgotten filter would have."""
        con = psycopg.connect(self.urls["app"], row_factory=dict_row)
        self.addCleanup(con.close)
        if tenant:
            con.execute("SELECT set_config('app.tenant_id', %s, false)", (tenant,))
            con.commit()
        return con


class RowLevelSecurity(TwoHospitals):
    def test_every_table_with_hospital_data_has_forced_row_level_security(self):
        with pg_cluster.superuser(self.urls) as con:
            rows = con.execute("SELECT c.relname, c.relrowsecurity AND c.relforcerowsecurity, "
                               "(SELECT count(*) FROM pg_policy p WHERE p.polrelid=c.oid AND 'asknone_app'::regrole = ANY(p.polroles)), "
                               "has_table_privilege('asknone_app', c.oid, 'SELECT') FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                               "JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname='tenant_id' WHERE n.nspname='asknone' AND c.relkind='r'").fetchall()
        names = {r[0] for r in rows}
        self.assertEqual(names - {"staff_sessions", "platform_audit"}, sql.TABLES - SCHEMA_ONLY)
        for name, forced, policies, readable in rows:
            with self.subTest(name):
                self.assertTrue((forced and policies == 1) or not readable)

    def test_without_a_hospital_every_table_refuses(self):
        con = self.raw()
        for table in sorted(sql.TABLES):
            with self.subTest(table), self.assertRaisesRegex(psycopg.errors.InsufficientPrivilege, "no tenant context"):
                con.execute(f"SELECT * FROM asknone.{table}")
            con.rollback()

    def test_raw_sql_without_any_filter_sees_only_the_own_hospital(self):
        filled = set()
        for own, other in ((self.a, self.b), (self.b, self.a)):
            con = self.raw(own)
            for table in sorted(sql.TABLES):
                with self.subTest(table=table, hospital=own):
                    self.assertEqual({r["tenant_id"] for r in con.execute(f"SELECT DISTINCT tenant_id FROM asknone.{table}")} - {own}, set())
                    if con.execute(f"SELECT 1 FROM asknone.{table} LIMIT 1").fetchone():
                        filled.add(table)
                    self.assertEqual(con.execute(f"SELECT count(*) AS n FROM asknone.{table} WHERE tenant_id=%s", (other,)).fetchone()["n"], 0)
        self.assertGreaterEqual(filled, {"patients", "conversations", "messages", "handoffs", "audit_events", "roles"})     # not empty by accident

    def test_raw_writes_to_another_hospital_do_nothing_or_are_refused(self):
        con = self.raw(self.a)
        self.assertEqual(con.execute("UPDATE asknone.patients SET name='x' WHERE tenant_id=%s", (self.b,)).rowcount, 0)
        self.assertEqual(con.execute("DELETE FROM asknone.patient_facts WHERE tenant_id=%s", (self.b,)).rowcount, 0)
        self.assertGreater(con.execute("UPDATE asknone.patients SET name=name").rowcount, 0)          # its own rows: the statement does work
        con.commit()
        for statement in ("INSERT INTO asknone.patients(tenant_id,id,name,stage,updated_at) VALUES(%s,'PT-9','x',1,'x')",
                          "UPDATE asknone.patients SET tenant_id=%s"):
            with self.subTest(statement), self.assertRaisesRegex(psycopg.errors.InsufficientPrivilege, "row-level security"):
                con.execute(statement, (self.b,))
            con.rollback()

    def test_a_row_cannot_refer_to_another_hospitals_row(self):
        """Foreign-key checks ignore row-level security, so the key itself must carry the hospital."""
        with self.store_b.connect() as con:
            conv = con.execute("SELECT id FROM conversations").fetchone()["id"]
        con = self.raw(self.a)
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            con.execute("INSERT INTO asknone.messages(conversation_id,sender,body,created_at) VALUES(%s,'human','x','x')", (conv,))

    def test_the_application_roles_have_only_their_own_rights(self):
        with pg_cluster.superuser(self.urls) as con:
            def can(role, table):
                return [p for p in ("SELECT", "INSERT", "UPDATE", "DELETE") if con.execute(
                    "SELECT has_table_privilege(%s, %s, %s) OR (%s <> 'DELETE' AND has_any_column_privilege(%s, %s, %s))",
                    (role, f"asknone.{table}", p, p, role, f"asknone.{table}", p if p != "DELETE" else "SELECT")).fetchone()[0]]
            for t in ("tenants", "users", "staff_sessions", "user_passwords", "login_attempts", "platform_settings", "platform_audit"):
                self.assertEqual(can("asknone_app", t), [], t)
            patient_data = {"patients", "patient_facts", "patient_placements", "care_team", "conversations", "messages", "handoffs", "audit_events",
                            "clinical_content", "followups", "prep_items", "prescriptions", "doctors", "slots", "otp_challenges", "patient_delegations",
                            "auth_sessions", "deployment_meta", "roster_shifts"}
            for t in patient_data:                         # the platform's connection: nothing at all about patients
                self.assertEqual(can("asknone_control", t), [], t)
            self.assertEqual(can("asknone_app", "audit_events"), ["SELECT", "INSERT"])
            self.assertFalse(con.execute("SELECT bool_or(rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb) FROM pg_roles WHERE rolname LIKE 'asknone_%'")
                             .fetchone()[0])
            self.assertEqual(con.execute("SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname LIKE 'asknone_%'").fetchone()[0], 0)

    def test_the_server_refuses_connections_that_row_level_security_does_not_bind(self):
        from asknone_hospital.tenancy.db import BackendError, Database
        for app, control in ((self.urls["admin"], self.urls["control"]), (self.urls["owner"], self.urls["control"]),
                             (self.urls["control"], self.urls["control"]), (self.urls["app"], self.urls["app"])):
            with self.assertRaises(BackendError):
                Database(app, control, pool_size=1)

    def test_the_catalogue_in_the_code_matches_the_database(self):
        with self.db.control() as con:
            known = {r["key"] for r in con.execute("SELECT key FROM asknone.permissions")}
        used = set().union(*(p for _n, _d, p in permissions.TEMPLATES.values())) | set(permissions.FIELD_PERMISSIONS) | permissions.ADMIN_CORE
        self.assertLessEqual(used, known)
        from asknone_hospital.staff.directory import ROLE_PERMISSIONS
        self.assertLessEqual(set().union(*ROLE_PERMISSIONS.values()), known)


class ApplicationLayer(TwoHospitals):
    def test_the_translation_alone_isolates_when_row_level_security_is_bypassed(self):
        """A superuser connection ignores RLS. The application's own scoping must still hold: two independent layers."""
        with psycopg.connect(self.urls["admin"], cursor_factory=psycopg.ClientCursor) as con:
            con.execute("SELECT set_config('app.tenant_id', %s, true)", (self.a,))
            both = con.execute("SELECT count(DISTINCT tenant_id) FROM asknone.patients WHERE id='PT-1001'").fetchone()[0]
            self.assertGreaterEqual(both, 2)               # this connection really sees everybody
            t = sql.TenantConnection(con, self.a)
            for table in sorted(sql.TABLES):
                with self.subTest(table):                  # TenantLeak would be raised for a foreign row
                    got = len(t.execute(f"SELECT * FROM {table}").fetchall())
                    self.assertEqual(got, con.execute(f"SELECT count(*) FROM asknone.{table} WHERE tenant_id=%s", (self.a,)).fetchone()[0])
            self.assertEqual(t.execute("UPDATE patients SET name=name WHERE id=? OR 1=1", ("PT-1001",)).rowcount, 8)
            self.assertEqual(t.execute("SELECT COUNT(*) AS n FROM handoffs h JOIN patients p ON p.id=h.patient_id").fetchone()["n"], 1)
            con.rollback()

    def test_a_foreign_row_raises_instead_of_being_returned(self):
        with psycopg.connect(self.urls["admin"], row_factory=sql.row_factory(self.a)) as con:
            with self.assertRaises(sql.TenantLeak):
                con.execute("SELECT * FROM asknone.patients WHERE tenant_id=%s", (self.b,)).fetchall()

    def test_statements_it_does_not_understand_are_refused(self):
        for bad in ("SELECT * FROM pg_roles", "SELECT * FROM asknone.patients", "SELECT * FROM users", "SELECT * FROM patients, handoffs",
                    "SELECT 1; SELECT 2", "SELECT 1 -- x", "SET app.tenant_id='b'", "UPDATE patients SET tenant_id='b'", "DROP TABLE patients",
                    "INSERT INTO patients(tenant_id,id) VALUES('b','x')", "INSERT INTO patients VALUES('x')", 'SELECT * FROM "patients"',
                    "TRUNCATE patients", "CREATE TABLE IF NOT EXISTS extra(id TEXT)"):
            with self.subTest(bad), self.assertRaises(sql.UnsupportedSQL):
                sql.translate(bad, self.a)
        for bad in (None, "", "a' OR '1'='1", "A", "../b"):
            with self.subTest(tenant=bad), self.assertRaises(sql.UnsupportedSQL):
                sql.translate("SELECT * FROM patients", bad)

    def test_a_missing_unknown_or_suspended_hospital_is_refused(self):
        from asknone_hospital.tenancy.db import PgStore, TenantUnavailable
        gone = th.new_hospital("s")
        store = PgStore(self.db, gone)
        self.assertTrue(store.list_patients())
        with self.db.control() as con:
            con.execute("UPDATE asknone.tenants SET status='SUSPENDED' WHERE id=%s", (gone,))
        with self.assertRaises(TenantUnavailable):         # also for an object that was made before
            store.list_patients()
        for bad in (None, "", "no-such-hospital", gone, "a' OR '1'='1"):
            with self.subTest(bad), self.assertRaises(TenantUnavailable):
                PgStore(self.db, bad)

    def test_the_same_ids_are_different_records(self):
        self.store_a.update_patient("PT-1001", next_update="only in A")
        self.assertNotEqual(self.store_b.get_patient("PT-1001")["next_update"], "only in A")
        self.assertIsNone(self.store_a.get_handoff(self.requests[self.b]))
        self.assertFalse(self.store_a.accept_handoff(self.requests[self.b], "X"))
        self.assertEqual(self.store_b.get_handoff(self.requests[self.b])["status"], "PENDING")

    def test_text_with_a_nul_character_does_not_lose_the_message(self):
        conv = self.store_a.create_conversation("PT-1002")
        self.store_a.append_message(conv, "patient", "a\x00b '; DROP TABLE patients; --")
        self.assertEqual(self.store_a.list_messages(conv)[-1]["body"], "a\ufffdb '; DROP TABLE patients; --")


class Concurrency(TwoHospitals):
    def test_one_pooled_connection_never_carries_a_hospital_over(self):
        from asknone_hospital.tenancy.db import Database
        db = Database(self.urls["app"], self.urls["control"], pool_size=1)
        self.addCleanup(db.close)
        pids = set()
        for i in range(30):
            own = (self.a, self.b)[i % 2]
            try:
                with db.tenant(own, write=bool(i % 3)) as con:
                    seen = {r["id"] for r in con.execute("SELECT id FROM handoffs").fetchall()}
                    self.assertEqual(seen & set(self.requests.values()), {self.requests[own]})
                    pids.add(con._con.info.backend_pid)
                    if i % 5 == 0:
                        con.execute("SELECT nonsense FROM patients")
            except psycopg.errors.UndefinedColumn:
                pass
            with db.app.connection() as con:               # the same connection, handed out again: no hospital
                self.assertIn(con.execute("SELECT current_setting('app.tenant_id', true)").fetchone()[0], (None, ""))
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    con.execute("SELECT * FROM asknone.patients")
        self.assertEqual(len(pids), 1)                     # it really was one connection

    def test_parallel_requests_of_two_hospitals_do_not_mix(self):
        def work(store, n):
            def run():
                for i in range(15):
                    conv = store.create_conversation("PT-1003")
                    store.append_message(conv, "patient", f"{store.tenant_id} {n} {i}")
                    bodies = [m["body"] for m in store.list_messages(conv)]
                    assert bodies == [f"{store.tenant_id} {n} {i}"], bodies
                return True
            return run
        out = in_threads(*(work(s, n) for s in (self.store_a, self.store_b) for n in range(3)))
        self.assertEqual([e for _r, e in out if e], [])
        for own in (self.store_a, self.store_b):
            with own.connect(False) as con:
                mine = [r["body"] for r in con.execute("SELECT body FROM messages WHERE body LIKE ?", ("% _ %",)).fetchall() if r["body"][:2] in ("a-", "b-")]
            self.assertEqual({b.split()[0] for b in mine}, {own.tenant_id})

    def test_exactly_one_of_many_simultaneous_accepts_wins(self):
        from asknone_hospital.tenancy.db import PgStore
        conv = self.store_a.create_conversation("PT-1004")
        hid = handle_message(self.store_a, self.store_a.get_patient("PT-1004"), conv, "I'd like to talk to a human")["handoff_id"]
        out = in_threads(*((lambda n=n: PgStore(self.db, self.a).accept_handoff(hid, f"P{n}")) for n in range(6)))
        self.assertEqual([e for _r, e in out if e], [])
        self.assertEqual(sum(bool(r) for r, _e in out), 1)

    def test_simultaneous_identical_requests_become_one(self):
        from asknone_hospital.tenancy.db import PgStore
        conv = self.store_a.create_conversation("PT-1005")
        p = self.store_a.get_patient("PT-1005")
        out = in_threads(*((lambda: handle_message(PgStore(self.db, self.a), p, conv, "I'd like to talk to a human")) for _ in range(4)))
        self.assertEqual([e for _r, e in out if e], [])
        self.assertEqual(len([h for h in self.store_a.list_handoffs(patient_id="PT-1005") if h["conversation_id"] == conv]), 1)


if __name__ == "__main__":
    unittest.main()
