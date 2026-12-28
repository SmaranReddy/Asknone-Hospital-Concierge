"""One backend, several hospitals: Hospital A, Hospital B and the hosted demo imported from their SQLite databases into one PostgreSQL
database, with their existing scenarios; the worker; migrations; the import itself; configuration governance (ADR-022). Synthetic data."""
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from unittest import mock

from asknone_hospital import clock as clock_mod, hospital_config, ports
from asknone_hospital.agent import handle_message
from scripts import backend_db
from synthetic_env import environment, operational, scenarios

from tests import pg_cluster, tenancy_helpers as th
from tests.test_public_demo import DEMO, Demo
from tests.test_synthetic_env import A, B, Built

ROOT = Path(__file__).resolve().parents[1]
QUIET = {"ASKNONE_USE_LLM": "0", "ASKNONE_DEMO_OTP_CONSOLE": "0", "ASKNONE_STAFF_AUTH": "demo"}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def own_database(case, name):
    """A separate, migrated database (the imported hospitals have fixed ids)."""
    from asknone_hospital.tenancy.db import Database
    urls = pg_cluster.database(f"test_{name}_{os.getpid()}")
    db = Database(urls["app"], urls["control"], pool_size=6)
    case.addClassCleanup(db.close)
    return urls, db


class PgEnvironment(environment.Environment):
    """What the scenarios work with, on the shared backend: PgStore and TenantStaffScope."""

    def staff(self, staff_id):
        from asknone_hospital.tenancy.scope import TenantStaffScope
        return TenantStaffScope(self.staff_auth, self.store, self.staff_auth._issue_session(staff_id))


def staff_auth(db, store):
    from asknone_hospital.staff.service import DemoStaffDelivery
    from asknone_hospital.tenancy.identity import Identity, TenantStaffAuth

    class Auth(TenantStaffAuth):
        def _issue_session(self, staff_id):
            with db.control() as con:
                uid = con.execute("SELECT user_id FROM asknone.memberships WHERE tenant_id=%s AND staff_id=%s", (store.tenant_id, staff_id)).fetchone()["user_id"]
                return self.identity._issue(con, uid, "staff", store.tenant_id, staff_id)

        def list_accounts(self, active_only=True):        # the demo's scripts look people up by the old role names
            return [replace(a, roles=tuple(r.removesuffix(" (imported)") for r in a.roles)) for a in super().list_accounts(active_only)]
    return Auth(Identity(db, DemoStaffDelivery(None, console=False), b"t" * 32), store)


@th.needs_postgres
class HospitalsAandB(unittest.TestCase):
    """The existing seven scenarios, in pairs: one hospital of each kind in the same database and process, each with its own source."""

    @classmethod
    def setUpClass(cls):
        Built.build_all()
        cls.addClassCleanup(Built.cleanup)

    def run_pair(self, *pairs, misfiled=False):
        from asknone_hospital.tenancy.db import PgStore
        tmp = Path(tempfile.mkdtemp(prefix="asknone-pair-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        sources = tmp / "sources"
        sources.mkdir()
        for h in (A, B):
            shutil.copyfile(Built.src[h], sources / f"{h}.sqlite")
        urls, db = own_database(type(self), "ab_" + pairs[0][1].__name__[:12].lower())
        with mock.patch.dict(os.environ, {**QUIET, "ASKNONE_SYNTHETIC_SOURCE_DIR": str(sources)}):
            os.environ.pop("ASKNONE_SYNTHETIC_SOURCE_DB", None)
            backend_db.load_demo(db, urls["owner"], tmp / "work", (A, B), sources)
            stores = {h: PgStore(db, h) for h in (A, B)}
            if misfiled:                                   # B's source under A's name: its own label must still refuse it
                shutil.copyfile(sources / f"{B}.sqlite", sources / f"{A}.sqlite")
            for h, fn in pairs:
                other = stores[A if h == B else B]
                before = th.dump(other)
                directory = json.loads((ROOT / "config" / "hospitals" / h / "staff_directory.json").read_text(encoding="utf-8"))
                env = PgEnvironment(h, stores[h], staff_auth(db, stores[h]), sources / f"{h}.sqlite", directory, operational.roster(h, directory))
                for step in fn(env):
                    with self.subTest(hospital=h, scenario=fn.__name__, step=step.name):
                        self.assertTrue(step.ok, step.detail)
                self.assertEqual(before, th.dump(other), "the scenario changed the other hospital")
        return db, stores

    def test_admission_to_discharge_beside_manual_insurance(self):
        db, stores = self.run_pair((B, scenarios.b_inpatient_admission_to_discharge), (A, scenarios.a_manual_insurance_missed_accept_reopen))
        self.assertNotEqual(stores[A].get_patient("PT-1001")["hospital"], stores[B].get_patient("PT-1001")["hospital"])
        self.assertNotEqual(set(stores[A].hospital.teams), set(stores[B].hospital.teams))
        # Feed health is per hospital: B reads synthetic feeds all day, none of it shows at A
        from asknone_hospital import metrics
        self.assertTrue(metrics.adapter_health(B))
        self.assertNotEqual(metrics.adapter_health(A), metrics.adapter_health(B))

    def test_shift_change_beside_unavailable_data(self):
        self.run_pair((B, scenarios.b_shift_transition), (A, scenarios.a_unavailable_and_stale))

    def test_feed_failure_beside_an_unstaffed_night(self):
        self.run_pair((B, scenarios.b_feed_down_and_recovery), (A, scenarios.a_night_unstaffed))

    def test_isolation_and_bad_records(self):
        self.run_pair((B, scenarios.b_isolation_and_bad_records), misfiled=True)


@th.needs_postgres
class HostedDemo(Demo):
    """The hosted demo's database with its Synthea-backed patients, imported, and its five presentation scenarios on the shared backend."""

    def test_the_import_keeps_everything_and_the_five_scenarios_run(self):
        from asknone_hospital import clinical_record, demo_control
        from asknone_hospital.auth import otp, runtime
        from asknone_hospital.auth.scope import PatientScope
        from asknone_hospital.tenancy.db import PgStore
        from asknone_hospital.tenancy.scope import TenantStaffScope
        urls, db = own_database(type(self), "hosted")
        spec, before = os.environ.get(clock_mod.ENV), digest(self.live)
        with contextlib_closing(sqlite3.connect(self.live)) as con:
            meta = dict(con.execute("SELECT key, value FROM deployment_meta"))
            sessions = con.execute("SELECT count(*) FROM auth_sessions").fetchone()[0]
        spec = spec or next(v for v in meta.values() if "@" in str(v))
        os.environ["ASKNONE_PUBLIC_DEMO"] = ""
        out = backend_db.import_sqlite(db, urls["owner"], self.live, Path(self.tmp.name) / "backups", clock_spec=spec, admin=("admin@demo.example", "Admin (demo)"))
        self.assertEqual(out["counts"]["patients"], 20)
        self.assertGreater(out["counts"]["handoffs"], 5)
        self.assertEqual(digest(self.live), before)                       # the original is untouched
        self.assertNotIn("auth_sessions", out["counts"], sessions)

        store = PgStore(db, DEMO)
        with self.assertRaises(clinical_record.ClinicalRecordUnavailable):    # the same file never answers for another hospital
            clinical_record.read("some-other-hospital", "PT-1001")
        auths = runtime.build(store)[0], staff_auth(db, store)
        tokens = {}

        class Hands:
            patient_auth, staff_auth = auths

            def family_token(self, name):
                sc = demo_control.SCENARIOS[name]
                phone = sc.get("phone") or demo_control.PHONES[sc["patient_id"]]
                if phone not in tokens:
                    assert self.patient_auth.request_code(phone).status == "sent"
                    tokens[phone] = self.patient_auth.verify_code(phone, otp.dev_last_code(phone)).token
                return tokens[phone]

            def staff_token(self, sid):
                return self.staff_auth._issue_session(sid)

            def supervisor_id(self):
                return next(a.staff_id for a in self.staff_auth.list_accounts() if "supervisor" in a.roles)
        hands = Hands()
        hands.store = store
        doctor = next(a.staff_id for a in hands.staff_auth.list_accounts() if "doctor" in a.roles)
        self.assertTrue(TenantStaffScope(hands.staff_auth, store, hands.staff_token(doctor)).has_clinical_records())
        with mock.patch.object(demo_control, "StaffScope", TenantStaffScope):
            for name in ("escalation", "claim", "family", "discharge", "emergency"):
                sc = demo_control.SCENARIOS[name]
                ids = {}
                if sc.get("existing"):
                    with store.connect(False) as con:
                        h = con.execute("SELECT h.id, h.conversation_id FROM audit_events a JOIN handoffs h ON h.id=a.handoff_id WHERE a.event_type=?", (sc["existing"],)).fetchone()
                    ids, conv = {"main": h["id"]}, h["conversation_id"]
                else:
                    conv = PatientScope(hands.patient_auth, store, hands.family_token(name)).new_conversation_with_context()
                run = demo_control._Run(hands, {"patient_id": sc["patient_id"], "conversation_id": conv, "requests_json": json.dumps(ids), "scenario": name})
                for _who, title, act in sc["steps"]:
                    with self.subTest(scenario=name, step=title):
                        self.assertTrue(act(run))


def contextlib_closing(x):
    import contextlib
    return contextlib.closing(x)


@th.needs_postgres
class Worker(unittest.TestCase):
    """11: jobs process one hospital, in its own context, and cannot reach another."""

    def setUp(self):
        from asknone_hospital.tenancy.db import PgStore
        self.db = th.db()
        self.stores = [PgStore(self.db, th.new_hospital(p)) for p in ("wa", "wb")]
        self.requests = []
        for s in self.stores:
            conv = s.create_conversation("PT-1001")
            self.requests.append(handle_message(s, s.get_patient("PT-1001"), conv, "I'd like to talk to a human")["handoff_id"])
        self.late = self.stores[0].now() + timedelta(days=2)

    def level(self, i):
        return self.stores[i].get_handoff(self.requests[i])["escalation_level"]

    def test_a_tick_changes_its_own_hospital_only(self):
        from asknone_hospital.tenancy import worker
        a, b = self.stores
        before = th.dump(b)
        out = worker.tick(self.db, a.tenant_id, self.late)
        self.assertEqual((out["escalated"], self.level(0), self.level(1)), (1, 1, 0))
        self.assertEqual(before, th.dump(b))
        with self.assertRaises(PermissionError):
            worker.tick(self.db, "no-such-hospital", self.late)

    def test_a_job_that_names_another_hospitals_records_finds_nothing(self):
        """A job with a foreign id in its payload: the context decides, not the payload."""
        a, b = self.stores
        before = th.dump(b)
        self.assertIsNone(a.get_handoff(self.requests[1]))
        self.assertFalse(a.reassign_handoff(self.requests[1], "Billing", "worker", ""))
        with a.connect() as con:
            for sql in ("UPDATE handoffs SET status='RESOLVED' WHERE id=?", "DELETE FROM patient_facts WHERE patient_id IN (SELECT patient_id FROM handoffs WHERE id=?)"):
                self.assertEqual(con.execute(sql, (self.requests[1],)).rowcount, 0)
        self.assertEqual(before, th.dump(b))
        from asknone_hospital.tenancy.db import BackendError
        with a.connect() as _con, self.assertRaises(BackendError):     # nor can it change hospital inside its transaction
            b.list_patients()

    def test_failures_suspension_and_a_second_worker(self):
        from asknone_hospital import workflow
        from asknone_hospital.tenancy import worker
        from tests.test_tenancy_isolation import in_threads
        a, b = (s.tenant_id for s in self.stores)
        real = workflow.run_all

        def run_all(store, now):
            if store.tenant_id == a:
                raise ValueError("PT-1001 private text")
            return real(store, now)
        with mock.patch.object(worker, "active_hospitals", lambda _db: [a, b]):
            with mock.patch.object(workflow, "run_all", run_all):
                out = worker.run_once(self.db, self.late)
            self.assertEqual([r.get("error") for r in out], ["ValueError", None])
            self.assertNotIn("private", json.dumps(out))
            self.assertEqual((self.level(0), self.level(1)), (0, 1))
            in_threads(*[lambda: worker.run_once(self.db, self.late)] * 3)       # several workers at once: one escalation, not three
        self.assertEqual(self.level(0), 1)
        with self.db.control() as con:
            con.execute("UPDATE asknone.tenants SET status='SUSPENDED' WHERE id=%s", (a,))
        self.assertNotIn(a, worker.active_hospitals(self.db))
        self.assertIn(b, worker.active_hospitals(self.db))


@th.needs_postgres
class MigrationAndImport(unittest.TestCase):
    def test_the_migration_goes_down_and_up_again(self):
        urls = pg_cluster.database(f"test_mig_{os.getpid()}")

        def shape():
            with pg_cluster.superuser(urls) as con:
                return con.execute("SELECT c.relname, c.relkind::text, c.relrowsecurity, c.relforcerowsecurity, c.relacl::text, (SELECT string_agg(polname||polroles::text||"
                                   "pg_get_expr(polqual,polrelid), ',' ORDER BY polname) FROM pg_policy WHERE polrelid=c.oid) FROM pg_class c JOIN pg_namespace n "
                                   "ON n.oid=c.relnamespace WHERE n.nspname='asknone' ORDER BY 1, 2").fetchall()
        first = shape()
        self.assertGreater(len(first), 60)
        backend_db.migrate(urls["owner"], "base", down=True)
        self.assertEqual(shape(), [])
        backend_db.migrate(urls["owner"], "head")
        self.assertEqual(shape(), first)

    def test_existing_access_is_kept_for_synthetic_hospitals_only_and_the_way_back_works(self):
        """0001 with data -> 0002 -> 0001 -> 0002. The owner is bound by forced RLS: a data step that forgets it would silently change nothing."""
        a = pg_cluster.access()
        urls = backend_db.bootstrap(a["admin_url"], f"test_data_{os.getpid()}", a["roles"])
        backend_db.migrate(urls["owner"], "0001")
        with pg_cluster.superuser(urls) as con:
            for t, synthetic in (("syn", True), ("real", False)):
                con.execute("INSERT INTO asknone.tenants(id,name,synthetic,created_by,created_at,updated_at) VALUES(%s,%s,%s,'t','t','t')", (t, t, synthetic))
                con.execute("INSERT INTO asknone.sites(tenant_id,id,name) VALUES(%s,'S1','Main')", (t,))
                con.execute("INSERT INTO asknone.departments(tenant_id,id,site_id,name,team) VALUES(%s,'D1','S1','Dept','Billing')", (t,))
                con.execute("INSERT INTO asknone.roles(tenant_id,id,name,updated_at) VALUES(%s,'R1','access approver','t')", (t,))      # the new role's name is taken
                for p in ("clinical.view", "ops.view"):
                    con.execute("INSERT INTO asknone.role_permissions(tenant_id,role_id,permission) VALUES(%s,'R1',%s)", (t, p))
                for staff, status in (("ST-ON", "ACTIVE"), ("ST-OFF", "DEACTIVATED")):
                    uid = f"U-{t}-{staff}"
                    con.execute("INSERT INTO asknone.users(id,login,display_name,kind,created_at) VALUES(%s,%s,'x','staff','t')", (uid, uid.lower()))
                    con.execute("INSERT INTO asknone.memberships(tenant_id,staff_id,user_id,display_name,status,created_by,created_at,updated_at) VALUES(%s,%s,%s,'x',%s,'t','t','t')", (t, staff, uid, status))
                    con.execute("INSERT INTO asknone.membership_roles(tenant_id,staff_id,role_id,granted_by,granted_at) VALUES(%s,%s,'R1','t','t')", (t, staff))
                    con.execute("INSERT INTO asknone.staff_placements(tenant_id,staff_id,site_id,department_id) VALUES(%s,%s,'S1','D1')", (t, staff))

        def grants():
            with pg_cluster.superuser(urls) as con:
                return con.execute("SELECT tenant_id, staff_id, item, origin FROM asknone.access_grants ORDER BY item").fetchall()
        kept = [("syn", "ST-ON", "clinical.view", "migration"), ("syn", "ST-ON", "place:S1/D1//Billing", "migration")]
        backend_db.migrate(urls["owner"], "0002")
        self.assertEqual(grants(), kept)
        backend_db.migrate(urls["owner"], "0001", down=True)
        with pg_cluster.superuser(urls) as con:
            self.assertEqual([con.execute(f"SELECT count(*) FROM asknone.{t}").fetchone()[0] for t in ("roles", "membership_roles", "memberships", "permissions")], [2, 4, 4, 31])
            self.assertEqual(con.execute("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE nspname='asknone' AND relrowsecurity AND NOT relforcerowsecurity").fetchone()[0], 0)
        backend_db.migrate(urls["owner"], "0002")
        self.assertEqual(grants(), kept)
        with pg_cluster.superuser(urls) as con:
            self.assertEqual(con.execute("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE nspname='asknone' AND relrowsecurity AND NOT relforcerowsecurity").fetchone()[0], 0)

    def test_a_failed_import_leaves_nothing_and_a_second_import_is_refused(self):
        from asknone_hospital.storage import Store
        from asknone_hospital.tenancy.db import PgStore
        from asknone_hospital.tenancy.hospital_admin import Conflict
        urls, db = own_database(type(self), "imp")
        tmp = Path(tempfile.mkdtemp(prefix="asknone-imp-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        with mock.patch.dict(os.environ, QUIET):
            src = Store(str(tmp / "demo.db"))
            conv = src.create_conversation("PT-1001")
            old = handle_message(src, src.get_patient("PT-1001"), conv, "I'd like to talk to a human")["handoff_id"]
            with contextlib_closing(sqlite3.connect(tmp / "demo.db")) as con:
                shutil.copyfile(tmp / "demo.db", tmp / "broken.db")
                top = con.execute("SELECT max(id) FROM messages").fetchone()[0]
            with contextlib_closing(sqlite3.connect(tmp / "broken.db")) as con:
                con.execute("ALTER TABLE slots ADD COLUMN surprise TEXT")
                con.commit()
            before = digest(tmp / "demo.db")
            for bad in ("", urls["app"]):                      # no owner connection: refused before anything is written
                with self.assertRaises((SystemExit, Exception)):
                    backend_db.import_sqlite(db, bad, tmp / "demo.db", tmp / "backups")
            with self.assertRaisesRegex(SystemExit, "surprise"):
                backend_db.import_sqlite(db, urls["owner"], tmp / "broken.db", tmp / "backups")
            with pg_cluster.superuser(urls) as con:
                for t in ("tenants", "users", "patients", "memberships", "roles", "config_versions"):
                    self.assertEqual(con.execute(f"SELECT count(*) FROM asknone.{t}").fetchone()[0], 0, t)
            out = backend_db.import_sqlite(db, urls["owner"], tmp / "demo.db", tmp / "backups", admin=("admin@demo.example", "Admin (demo)"))
            with self.assertRaises(Conflict):
                backend_db.import_sqlite(db, urls["owner"], tmp / "demo.db", tmp / "backups")
            self.assertEqual(digest(tmp / "demo.db"), before)
            self.assertTrue(Path(out["backup"]).is_file())
            store = PgStore(db, out["hospital_id"])
            self.assertEqual([(m["id"], m["body"]) for m in store.list_messages(conv)], [(m["id"], m["body"]) for m in src.list_messages(conv)])
            self.assertTrue(store.accept_handoff(old, "Somebody (demo)"))       # an open request goes on where it was
            store.append_message(conv, "human", "Hello")
            self.assertGreater(store.list_messages(conv)[-1]["id"], top)        # new numbers continue after the imported ones


@th.needs_postgres
class Configuration(unittest.TestCase):
    def test_the_starter_configuration_passes_the_conformance_gate(self):
        """Every new hospital starts with it, so it is checked here once instead of on every onboarding."""
        from asknone_hospital import conformance
        from asknone_hospital.tenancy.platform_admin import starter_manifest
        cfg = hospital_config.from_dict(starter_manifest("starter-check", "Starter (synthetic)"), "test")
        failed = [c for c in conformance.run(cfg) if not (c["passed"] if isinstance(c, dict) else c.passed)]
        self.assertEqual(failed, [])
        self.assertTrue(all(cfg.domain(d).adapter == "unavailable" for d in ports.DATA_DOMAINS))

    def test_a_change_needs_a_second_person_and_stays_in_its_hospital(self):
        from asknone_hospital import config_registry
        from asknone_hospital.tenancy.db import PgStore
        from asknone_hospital.tenancy.identity import TenantStaffAuth
        from asknone_hospital.tenancy.scope import TenantStaffScope
        db, ident = th.db(), th.service()
        hid, other = th.new_hospital("cfg"), th.new_hospital("cfg")
        store, scopes = PgStore(db, hid), []
        for i in range(2):
            login = f"cfg{i}@{hid}.example"
            th.employ(hid, login, "hospital_super_admin")
            scopes.append(TenantStaffScope(TenantStaffAuth(ident, store), store, th.sign_in(ident, login, hid)))
        raw = json.loads(json.dumps(store.hospital.raw))
        raw["config_version"], raw["thresholds"] = "second", raw["thresholds"]
        reg = config_registry.Registry(store)
        with mock.patch("asknone_hospital.conformance.run", return_value=[]):
            with self.assertRaises(Exception):
                reg.propose(scopes[0], {**raw, "hospital": {"id": other, "name": "x"}}, "foreign")
            reg.propose(scopes[0], raw, "a change")
        fp = hospital_config.from_dict(raw, "t").fingerprint
        with self.assertRaises(Exception):
            reg.approve(scopes[0], fp, "my own proposal")
        reg.approve(scopes[1], fp, "reviewed")
        reg.activate(scopes[1], fp, "go")
        self.assertEqual(PgStore(db, hid).hospital.config_version, "second")
        first = store.hospital.fingerprint
        reg.activate(scopes[0], first, "roll back")
        self.assertEqual(PgStore(db, hid).hospital.fingerprint, first)
        with self.assertRaises(hospital_config.ConfigError):       # the safety floor holds here too
            unsafe = json.loads(json.dumps(raw))
            unsafe["routing"]["handoff_types"]["critical_result"]["priority"] = "NORMAL"
            reg.propose(scopes[0], unsafe)
        self.assertEqual(len(reg.versions(scopes[0])), 2)          # neither the foreign nor the unsafe one was stored
        with store.connect() as con:                               # somebody edits the stored configuration behind the registry's back
            con.execute("UPDATE config_versions SET content_json=? WHERE fingerprint=?", (json.dumps(raw), first))
        with self.assertRaisesRegex(Exception, "fingerprint"):
            PgStore(db, hid)
        self.assertEqual(PgStore(db, other).hospital.config_version, "starter-1")


del Demo                                                  # imported as a base class only; its own module runs it

if __name__ == "__main__":
    unittest.main()
