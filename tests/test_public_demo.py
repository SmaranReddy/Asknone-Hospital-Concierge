"""The hosted demonstration (ADR-019): startup guard, clock and reset, access gate, control panel, worker. Fixture data only, no network
beyond localhost."""
import contextlib
import html
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from asknone_hospital import clock, demo_access, demo_control, ports, public_demo
from asknone_hospital.auth import runtime as auth_runtime, settings
from asknone_hospital.staff import runtime as staff_runtime
from asknone_hospital.storage import Store
from synthetic_env import manifests
from tests import synthea_fixture

ROOT = Path(__file__).resolve().parents[1]
DEMO = "hospital-cloud-demo"
OPERATOR = demo_access.Access("presenter", "operator", 2 ** 40)
GUEST = demo_access.Access("visitor", "guest", 2 ** 40)


def script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def query(path, sql):
    with contextlib.closing(sqlite3.connect(path)) as con:          # closed at once: Windows cannot delete a file that is still open
        return con.execute(sql).fetchall()


def dump_of(path) -> str:
    with contextlib.closing(sqlite3.connect(path)) as con:
        return "\n".join(con.iterdump())


class Demo(unittest.TestCase):
    """One prepared baseline for the module; each test gets its own live database, reset from it."""

    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.TemporaryDirectory()
        d = Path(cls.base.name)
        cls.source, cls.golden, cls.supplied = d / f"{DEMO}.sqlite", d / "baseline.db", d / "supplied.sqlite"
        synthea_fixture.build_cohort_source(cls.supplied, d / "fhir")
        cls.env_cli = script("demo_env")
        with mock.patch.dict(os.environ, cls.settings(d / "first.db")), mock.patch.object(cls.env_cli, "WORKLOAD_DAYS", 2):
            cls.env_cli.init()

    @classmethod
    def tearDownClass(cls):
        cls.base.cleanup()

    @classmethod
    def settings(cls, live):
        return {"ASKNONE_ENV": "development", "ASKNONE_PUBLIC_DEMO": "1", "ASKNONE_DB_PATH": str(live), "ASKNONE_DEMO_GOLDEN_DB": str(cls.golden),
                "ASKNONE_HOSPITAL_CONFIG": str(manifests.path_for(DEMO)), "ASKNONE_SYNTHETIC_SOURCE_DB": str(cls.source), "ASKNONE_DEMO_SOURCE_FILE": str(cls.supplied),
                "ASKNONE_WORKER_HEARTBEAT": str(Path(live).with_name("beat.json")), "ASKNONE_APP_SURFACE": "all", "ASKNONE_STAFF_AUTH": "demo",
                "ASKNONE_DEMO_OTP_CONSOLE": "0", "ASKNONE_DEMO": "0", "ASKNONE_HANDOFF": "on_request", "ASKNONE_RELATIVE_ID_CHECK": "off", "ASKNONE_USE_LLM": "0", "ASKNONE_AUTH_SECRET": "a" * 40,
                "ASKNONE_DEMO_GATE_SECRET": "g" * 40, "ASKNONE_NO_DOTENV": "1"}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.live = Path(self.tmp.name) / "live.db"
        p = mock.patch.dict(os.environ, self.settings(self.live))
        p.start()
        self.addCleanup(p.stop)
        demo_control._SESSIONS.clear()
        public_demo.reset()

    def control(self, access=OPERATOR):
        store = Store()
        return demo_control.DemoControl(store, auth_runtime.build(store)[0], staff_runtime.build(store)[0], access)


class StartupGuard(Demo):
    def test_the_intended_configuration_starts(self):
        self.assertEqual(settings.validate_startup(), [])

    def test_every_unsafe_setting_is_refused(self):
        for key, value in (("ASKNONE_DEMO_OTP_CONSOLE", "1"), ("ASKNONE_DEV_OTP_OUTBOX", "x.jsonl"), ("ASKNONE_DEMO_PICKER", "1"),
                           ("ASKNONE_CHAT_FIRST", "1"), ("ASKNONE_MIMIC_DB_PATH", "m.db"), ("ASKNONE_DEMO", "1"), ("ASKNONE_HANDOFF", ""), ("ASKNONE_RELATIVE_ID_CHECK", ""), ("ASKNONE_STAFF_AUTH", "off"),
                           ("ASKNONE_AUTH_SECRET", ""), ("ASKNONE_DEMO_GATE_SECRET", "short"), ("ASKNONE_DEMO_GATE_SECRET", "a" * 40),
                           ("ASKNONE_USE_LLM", "1"), ("ASKNONE_SYNTHETIC_SOURCE_DB", "missing.sqlite"), ("ASKNONE_HOSPITAL_CONFIG", ""),
                           ("ASKNONE_DB_PATH", str(public_demo.REPO_DB)), ("ASKNONE_ENV", "production")):
            with self.subTest(key=key, value=value), mock.patch.dict(os.environ, {key: value}):
                self.assertTrue(settings.validate_startup())

    def test_claude_needs_both_spending_caps(self):
        with mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "1", "ASKNONE_LLM_DAILY_CALLS": "100", "ASKNONE_LLM_MAX_PER_MINUTE": "10"}):
            self.assertEqual(settings.validate_startup(), [])

    def test_an_unmarked_database_is_refused(self):
        other = Path(self.tmp.name) / "other.db"
        shutil.copy(self.live, other)
        con = sqlite3.connect(other)
        with con:
            con.execute("DELETE FROM deployment_meta WHERE key='demo_environment'")
        con.close()
        with mock.patch.dict(os.environ, {"ASKNONE_DB_PATH": str(other)}):
            self.assertTrue(any("not an initialised demo database" in p for p in settings.validate_startup()))
            for act in (public_demo.reset, lambda: public_demo.backup(self.tmp.name), lambda: public_demo.restore(self.live)):
                with self.assertRaises(public_demo.DemoEnvironmentError):
                    act()


class PatientDataset(Demo):
    """ADR-021: the hosted demo runs on the Synthea patients or not at all."""

    def init_with(self, **env):
        """`init` against a volume of its own, so the shared baseline is untouched."""
        d = Path(self.tmp.name)
        with mock.patch.dict(os.environ, {"ASKNONE_DB_PATH": str(d / "v.db"), "ASKNONE_DEMO_GOLDEN_DB": str(d / "g.db"), "ASKNONE_SYNTHETIC_SOURCE_DB": str(d / "s.sqlite"), **env}), \
                mock.patch.object(self.env_cli, "WORKLOAD_DAYS", 1):
            self.env_cli.init()
        return d

    def defect(self, name, sql):
        path = Path(self.tmp.name) / name
        shutil.copy(self.supplied, path)
        con = sqlite3.connect(path)
        with con:
            con.execute(sql)
        con.close()
        return str(path)

    def test_every_patient_is_a_synthea_patient(self):
        store = Store()
        self.assertEqual(len(store.list_patients()), 20)
        self.assertEqual(store.deployment_meta()["patient_source"], "synthea:asknone-synthea-2026-12-15.1")
        self.assertEqual(public_demo.source_problems(self.source), [])
        self.assertFalse({p["name"] for p in store.list_patients()} & {"Aditi Menon", "Dev Malhotra", "Rahul Verma"})

    def test_without_the_dataset_nothing_starts_and_nobody_is_invented(self):
        cases = {"missing": str(Path(self.tmp.name) / "none.sqlite"), "incomplete": self.defect("a.sqlite", "DELETE FROM patient_links WHERE asknone_patient_id='PT-1009'"),
                 "incomplete ": self.defect("b.sqlite", "DELETE FROM fhir_resources WHERE resource_type='Patient'"),
                 "refused": self.defect("c.sqlite", "UPDATE fhir_resources SET json=replace(json, 'High blood pressure', 'http://snomed.info/sct') WHERE resource_type='Condition'")}
        for why, path in cases.items():
            with self.subTest(why), self.assertRaisesRegex(public_demo.DemoEnvironmentError, why.strip()):
                self.init_with(ASKNONE_DEMO_SOURCE_FILE=path)
            self.assertFalse((Path(self.tmp.name) / "g.db").exists() or (Path(self.tmp.name) / "v.db").exists())
        self.assertIn("build_synthetic_env.py build --hospital hospital-cloud-demo", public_demo.source_problems("none")[0])
        with mock.patch.dict(os.environ, {"ASKNONE_SYNTHETIC_SOURCE_DB": cases["missing"]}):
            self.assertTrue(any("patient dataset is missing" in p for p in settings.validate_startup()))

    def test_another_hospital_is_refused(self):
        with mock.patch.dict(os.environ, {"ASKNONE_HOSPITAL_CONFIG": str(manifests.path_for("hospital-a-low-maturity"))}):
            self.assertTrue(any("Synthea-backed patients" in p for p in settings.validate_startup()))
        other = self.defect("other.sqlite", "UPDATE source_meta SET value='hospital-b-advanced' WHERE key='hospital_id'")
        with self.assertRaises(public_demo.DemoEnvironmentError):
            self.init_with(ASKNONE_DEMO_SOURCE_FILE=other)

    def test_an_older_demo_is_kept_aside_and_replaced(self):
        d = Path(self.tmp.name)
        for name in ("v.db", "g.db"):
            shutil.copy(self.golden, d / name)
            public_demo._set_meta(d / name, demo_environment="public-demo-v1")
        shutil.copy(self.defect("older.sqlite", "DELETE FROM feeds"), d / "s.sqlite")
        before = (d / "s.sqlite").read_bytes()
        self.init_with()
        kept = list(d.glob("s.superseded-*.sqlite"))                  # the older demo's hospital source too, or it could not be brought back
        self.assertEqual([p.read_bytes() for p in kept], [before])
        self.assertEqual(len(list(d.glob("*.superseded-*.db"))), 2)
        self.assertEqual(public_demo.read_meta(d / "v.db")["demo_environment"], public_demo.MARKER)
        Path(d / "g.db").unlink()
        con = sqlite3.connect(d / "g.db")                             # somebody else's database is never moved
        con.close()
        with self.assertRaises(public_demo.DemoEnvironmentError):
            self.init_with()

    def test_a_backup_from_another_dataset_is_refused(self):
        saved = public_demo.backup(Path(self.tmp.name) / "b")
        public_demo._set_meta(saved, source_digest="other")
        with self.assertRaisesRegex(public_demo.DemoEnvironmentError, "another build"):
            public_demo.restore(saved)

    def test_the_supplied_file_is_never_changed(self):
        before = self.supplied.read_bytes()
        self.init_with()
        public_demo.reset()
        self.assertEqual(self.supplied.read_bytes(), before)

    def test_the_manifests_match_their_generator(self):
        self.assertEqual(set(manifests.HOSPITALS), {"hospital-a-low-maturity", "hospital-b-advanced"})
        for h in (*manifests.HOSPITALS, DEMO):
            self.assertEqual(manifests.render(h), manifests.path_for(h).read_text(encoding="utf-8"))

    def test_visits_are_operational_and_the_pending_test_is_fhir(self):
        store = Store()
        for domain, field in (("visit", "appointment_status"), ("diagnostics", "diagnostics_note")):
            res = ports.read_domain(store.hospital.domain(domain), store.get_patient("PT-1002"), store.now(), hospital_id=DEMO)
            self.assertEqual((res.status, [f.verification for f in res.facts if f.field == field]), ("available", ["synthetic"]))


class Package(unittest.TestCase):
    def test_the_upload_holds_code_and_no_data(self):
        pack = script("pack_demo")
        names = pack.files()
        self.assertEqual(pack.problems(names), [])
        self.assertIn("app.py", names)
        self.assertIn("synthetic_env/cohort.json", names)
        self.assertEqual([n for n in names if n.startswith(("data/", "tests/", "tools/", "references/")) or n.endswith(".md") and not n.startswith("prompts/")], [])
        self.assertFalse([n for n in names if "synthea" in n.lower() or "hospital-a" in n or "hospital-b" in n])

    def test_data_and_secrets_are_refused(self):
        pack = script("pack_demo")
        with tempfile.TemporaryDirectory() as d:
            for name, body in (("x.json", '{"resourceType": "Bundle"}'), ("y.json", '{"system": "http://loinc.org"}'), ("z.py", "k = 'sk-ant-" + "a" * 20 + "'")):
                Path(d, name).write_text(body, encoding="utf-8")
                self.assertTrue(pack.problems([name], Path(d)), name)
            self.assertEqual(len(pack.problems([], Path(d))), 0)
        for name in ("data/a.sqlite", "b.report.json", "deploy/.env", "config/hospitals/hospital-b-advanced/manifest.json"):
            self.assertTrue(pack.DATA.search(name), name)


class ClockAndReset(Demo):
    def test_reset_restarts_the_clock_and_the_data_together(self):
        base = public_demo.read_meta(self.golden)["simulated_time"].split("@")[0]
        old = f"{base}@{(datetime.now(timezone.utc) - timedelta(days=9)).isoformat(timespec='seconds')}"
        public_demo._set_meta(self.live, simulated_time=old)
        public_demo.load_clock()
        store = Store()
        self.assertTrue(all(left < 0 for _d, left in public_demo.freshness(store)))         # nine days later everything is stale
        conv = store.create_conversation("PT-1004")
        public_demo.reset()
        store = Store()
        self.assertIsNone(store.get_conversation(conv))
        self.assertLess(abs(store.now() - datetime.fromisoformat(base)), timedelta(minutes=1))
        self.assertTrue(all(left > 60 for _d, left in public_demo.freshness(store)))
        self.assertEqual(settings.validate_startup(), [])

    def test_reset_never_restamps_history_or_changes_the_baseline_and_the_source(self):
        before = [p.read_bytes() for p in (self.golden, self.source)]
        q = "SELECT id, created_at, due_at, resolved_at FROM handoffs ORDER BY id"
        golden = query(self.golden, q)
        public_demo.reset()
        self.assertEqual(query(self.live, q), golden)
        self.assertEqual([p.read_bytes() for p in (self.golden, self.source)], before)

    def test_a_page_still_on_the_old_clock_cannot_escalate_the_new_baseline(self):
        stale = Store(clock=clock.SimulatedClock(datetime(2027, 6, 1, tzinfo=timezone.utc), datetime.now(timezone.utc)))
        public_demo.escalate_overdue(stale)
        q = "SELECT COALESCE(SUM(escalation_level),0) FROM handoffs"
        self.assertEqual(query(self.live, q), query(self.golden, q))

    def test_a_tick_and_a_reset_exclude_each_other(self):
        with public_demo.exclusive("schedule"), self.assertRaises(public_demo.DemoEnvironmentError):
            with public_demo.exclusive("schedule", 0.2):
                pass

    def test_init_twice_keeps_everything(self):
        conv = Store().create_conversation("PT-1004")
        golden = self.golden.read_bytes()
        self.env_cli.init()
        self.assertIsNotNone(Store().get_conversation(conv))
        self.assertEqual(self.golden.read_bytes(), golden)

    def test_backup_and_restore_round_trip(self):
        store = Store()
        conv = store.create_conversation("PT-1004")
        saved = public_demo.backup(Path(self.tmp.name) / "b")
        public_demo.reset()
        self.assertIsNone(Store().get_conversation(conv))
        before = public_demo.restore(saved)
        self.assertIsNotNone(Store().get_conversation(conv))
        self.assertTrue(before.is_file() and saved.is_file())
        self.assertEqual(self.env_cli.status()["broken_references"], 0)

    def test_restore_refuses_a_damaged_file_and_another_hospital(self):
        bad = Path(self.tmp.name) / "bad.db"
        bad.write_bytes(b"not a database" * 100)
        with self.assertRaises(public_demo.DemoEnvironmentError):
            public_demo.restore(bad)
        other = Path(self.tmp.name) / "a.db"
        shutil.copy(self.live, other)
        public_demo._set_meta(other, hospital_id="hospital-a-low-maturity")
        with self.assertRaises(public_demo.DemoEnvironmentError):
            public_demo.restore(other)

    def test_the_command_line_refuses_outside_the_hosted_demo(self):
        with mock.patch.dict(os.environ, {"ASKNONE_PUBLIC_DEMO": ""}), self.assertRaises(SystemExit):
            self.env_cli.main(["reset"])


class Worker(Demo):
    def test_a_tick_uses_the_databases_clock_and_beats(self):
        os.environ.pop(clock.ENV, None)                          # a container has no clock in its environment
        w = script("worker")
        self.assertEqual(w.main(["--check"]), 1)
        self.assertEqual(w.tick()["hospital_id"], DEMO)
        self.assertEqual(os.environ[clock.ENV], public_demo.read_meta(self.live)["simulated_time"])
        self.assertEqual(w.main(["--check"]), 0)

    def test_two_ticks_do_not_repeat_scheduled_work(self):
        w = script("worker")
        w.tick()
        q = "SELECT (SELECT COUNT(*) FROM messages), (SELECT COUNT(*) FROM handoffs), (SELECT SUM(escalation_level) FROM handoffs)"
        first = query(self.live, q)
        w.tick()
        self.assertEqual(query(self.live, q), first)

    def test_a_second_worker_refuses_and_a_dead_one_leaves_no_lock(self):
        w = script("worker")
        with w.only_worker():
            r = subprocess.run([sys.executable, str(ROOT / "scripts" / "worker.py")], capture_output=True, text=True, timeout=60)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("another worker is already running", r.stderr)
        with w.only_worker():
            pass

    def test_repeated_failures_end_the_process(self):
        w = script("worker")
        with mock.patch.object(w, "tick", side_effect=RuntimeError("secret text")), mock.patch.object(w.time, "sleep"), \
                mock.patch.object(w.signal, "signal"), mock.patch("builtins.print") as out:
            self.assertEqual(w.main([]), 1)
        self.assertEqual(out.call_count, w.MAX_FAILURES)
        self.assertNotIn("secret text", str(out.call_args_list))


class ControlPanel(Demo):
    def run_all(self, scenario):
        c = self.control()
        run = c.start(scenario)
        for i in range(len(demo_control.SCENARIOS[scenario]["steps"])):
            state = c.advance(run, i)
            self.assertEqual(state["step"], i + 1, state["log_json"])
        return c, state

    def test_every_scenario_completes_through_the_real_services(self):
        for name in demo_control.SCENARIOS:
            with self.subTest(name):
                public_demo.reset()
                demo_control._SESSIONS.clear()
                c, state = self.run_all(name)
                self.assertEqual(state["status"], "DONE")
                steps = [json.loads(e["details"]) for e in c.store.list_audit(2000) if e["event_type"] == "demo.step"]
                self.assertEqual(len(steps), len(demo_control.SCENARIOS[name]["steps"]))
                self.assertTrue(all(s["simulated"] for s in steps))

    def test_a_scenario_can_be_repeated_without_a_reset(self):
        self.run_all("claim")
        self.assertEqual(self.run_all("claim")[1]["status"], "DONE")

    def test_the_same_scenario_works_after_each_kind_of_reset(self):
        """Between two meetings, in one app process. The second reset comes from another container, so no cached sign-in is cleared for us."""
        self.run_all("claim")
        self.control().reset()
        self.assertEqual(self.run_all("claim")[1]["status"], "DONE")
        public_demo.reset()
        self.assertEqual(self.run_all("claim")[1]["status"], "DONE")

    def test_the_claim_is_one_request_closed_by_the_family(self):
        c, state = self.run_all("claim")
        h = c.store.get_handoff(json.loads(state["requests_json"])["main"])
        self.assertEqual((h["status"], h["assigned_to"]), ("RESOLVED", "Billing"))
        self.assertTrue(h["confirmed_at"])
        self.assertEqual(len([x for x in c.store.list_handoffs() if x["conversation_id"] == h["conversation_id"]]), 1)

    def test_the_missed_request_is_played_once_per_reset(self):
        c, state = self.run_all("escalation")
        h = c.store.get_handoff(json.loads(state["requests_json"])["main"])
        self.assertTrue(h["sla_breached"] or "handoff.sla_breached" in [e["event_type"] for e in c.store.list_audit(200, handoff_id=h["id"])])
        with self.assertRaisesRegex(demo_control.StepFailed, "Reset the hospital"):
            c.start("escalation")

    def test_the_relative_signs_in_as_a_verified_attendant(self):
        c, state = self.run_all("family")
        self.assertIn("patient_delegations", dump_of(self.live))
        self.assertEqual(c.patient_auth.authenticate(c.family_token("family")).kind, "attendant")
        self.assertEqual(c.store.get_handoff(json.loads(state["requests_json"])["main"])["assigned_to"], "Treating consultant")

    def test_a_double_tap_runs_a_step_once(self):
        c = self.control()
        run = c.start("claim")
        c.advance(run, 0)
        n = len(c.store.list_messages(c.current()["conversation_id"]))
        c.advance(run, 0)
        self.assertEqual(len(c.store.list_messages(c.current()["conversation_id"])), n)

    def test_a_step_done_by_hand_is_noticed(self):
        c = self.control()
        run = c.start("claim")
        c.advance(run, 0)
        c.advance(run, 1)
        from asknone_hospital.staff.scope import StaffScope
        sid = c.next_staff_id(c.current())
        hid = json.loads(c.current()["requests_json"])["main"]
        self.assertTrue(StaffScope(c.staff_auth, c.store, c.staff_token(sid)).accept(hid))
        self.assertIn("by hand", c.advance(run, 2)["log_json"])

    def test_a_step_that_did_not_happen_is_reported_as_failed(self):
        c = self.control()
        run = c.start("claim")
        c.advance(run, 0)
        with mock.patch("asknone_hospital.auth.scope.agent.handle_message", return_value={"status": "X", "handoff_id": None, "reply": ""}):
            state = c.advance(run, 1)
        self.assertEqual((state["status"], state["step"]), ("FAILED", 1))
        self.assertEqual(c.advance(run, 1)["status"], "READY")                              # "Try again" works

    def test_progress_survives_a_restart(self):
        c = self.control()
        run = c.start("claim")
        c.advance(run, 0)
        self.assertEqual((self.control().current()["id"], self.control().current()["step"]), (run, 1))

    def test_guests_and_strangers_are_refused(self):
        for access in (None, GUEST):
            with self.assertRaises(demo_control.DemoForbidden):
                self.control(access)
        with mock.patch.dict(os.environ, {"ASKNONE_PUBLIC_DEMO": ""}), self.assertRaises(demo_control.DemoForbidden):
            self.control()

    def test_no_token_or_code_is_stored(self):
        self.run_all("claim")
        dump = dump_of(self.live)
        for token in demo_control._SESSIONS.values():
            self.assertNotIn(token, dump)


class App(Demo):
    def app(self, access, **query):
        from streamlit.testing.v1 import AppTest
        with mock.patch.object(demo_access, "current", return_value=access):
            at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
            at.query_params.update(query)
            return at.run()

    @staticmethod
    def text(at):
        return " ".join([str(e.value) for e in [*at.markdown, *at.error, *at.subheader, *at.sidebar.markdown]] + [e.proto.body for e in at.get("html")])

    def test_nothing_renders_without_an_access_account(self):
        at = self.app(None)
        self.assertFalse(at.exception)
        self.assertEqual((len(at.button), len(at.text_input), len(at.sidebar.markdown)), (0, 0, 0))
        self.assertIn("sign in to the demonstration", self.text(at))
        self.assertNotIn("MAA", self.text(self.app(None, view="landing")))

    def test_everybody_starts_on_the_hospital_page_as_imroze(self):
        for access in (OPERATOR, GUEST):
            at = self.app(access)
            self.assertFalse(at.exception, [e.value for e in at.exception])
            self.assertEqual(at.session_state["view"], "landing")
            text = self.text(at)
            self.assertIn("Welcome to <em>MAA E.N.T.</em>", text)
            self.assertIn("not the official MAA E.N.T. website", text)                              # always says what it is
            self.assertNotRegex(text, r"(?i)synthetic|fictional|PT-\d|One point of contact")
            self.assertEqual([b.key for b in at.button], ["dpw_toggle"])                             # no sign-in, no picker, no presenter's button
            store = self.control().store
            with store.connect(False) as con:
                who = {r[0] for r in con.execute("SELECT patient_id FROM auth_sessions WHERE ended_at IS NULL")}
            self.assertEqual(who, {public_demo.SITE_PATIENT})
            self.assertEqual(store.get_patient(public_demo.SITE_PATIENT)["name"], "Imroze")

    def chat(self, at):
        return next(e.proto.body for e in at.get("html") if "dpw-log" in e.proto.body and "<style>" not in e.proto.body)

    def say(self, at, text):
        at.text_input(key="dpw_input").set_value(text)
        next(b for b in at.button if b.label == "Send").click().run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        return html.unescape(self.chat(at))

    def test_the_chat_starts_from_the_old_visit_and_books(self):
        with mock.patch.object(demo_access, "current", return_value=GUEST):
            at = self.app(GUEST)
            at.button(key="dpw_toggle").click().run()
            self.assertIn("Welcome back, Imroze, you last visited Dr. Sameer Joshi on 14 March 2022 for a sinus problem", self.chat(at))
            self.assertRegex(self.say(at, "same problem"), r"still troubling you, Imroze.*Dr\. Sameer Joshi \(ENT\).*shall I book it")
            self.assertIn("You're booked, Imroze", self.say(at, "yes"))
            at.button(key="dpw_transcript").click().run()
            self.assertEqual(self.chat(at).count("same problem"), 2)                                   # one chat all along: the question and the answer
            again = self.app(GUEST)                                                                    # another opening is another visit: nothing of the last chat is shown
            again.button(key="dpw_toggle").click().run()
            again.button(key="dpw_transcript").click().run()
            self.assertIn("Welcome back, Imroze", self.chat(again))
            self.assertNotIn("booked", self.chat(again))
            at.run()
            self.assertIn("You're booked", html.unescape(self.chat(at)))                               # and the first screen keeps its own chat

    def test_a_reset_or_an_ended_session_signs_imroze_in_again(self):
        with mock.patch.object(demo_access, "current", return_value=GUEST):
            at = self.app(GUEST)
            first = at.session_state["auth_token"]
            self.control().patient_auth.logout(first)
            at.run()
            self.assertNotEqual(at.session_state["auth_token"], first)
            public_demo.reset()                                                                       # removes the patient too
            at.button(key="dpw_toggle").click().run()
            self.assertFalse(at.exception, [e.value for e in at.exception])
            self.assertIn("Welcome back, Imroze", self.chat(at))

    def test_signing_in_without_a_code_is_only_for_that_patient_and_only_here(self):
        c = self.control()
        other = c.patient_token("PT-1004")
        token = c.patient_auth.site_sign_in(other)                                                    # another patient's session is never kept
        self.assertEqual(c.patient_auth.authenticate(token).patient_id, public_demo.SITE_PATIENT)
        self.assertEqual(c.patient_auth.site_sign_in(token), token)
        for env in ({"ASKNONE_PUBLIC_DEMO": ""}, {"ASKNONE_OTP_MODE": "hospital"}):
            with mock.patch.dict(os.environ, env), self.assertRaises(PermissionError):
                c.patient_auth.site_sign_in(None)

    def test_the_embedded_visitor_chat_keeps_its_label_and_signs_nobody_in(self):
        at = self.app(GUEST, widget="1")
        self.assertFalse(at.exception, [e.value for e in at.exception])
        self.assertIn("SYNTHETIC DATA", self.text(at))
        self.assertNotIn("auth_token", at.session_state)

    def test_the_presenters_link_opens_the_panel(self):
        at = self.app(OPERATOR, view="app")
        self.assertIn("Demo control panel", self.text(at))
        self.assertNotIn("auth_token", at.session_state)                                              # nobody is signed in there by itself

    def test_a_link_never_gives_a_guest_more(self):
        for view in ("app", "select", "landing", "anything"):
            g = self.app(GUEST, view=view, nav="🎬 Demo control")
            self.assertFalse(g.exception)
            self.assertEqual(g.session_state["view"], "landing")
            self.assertNotIn("Demo control panel", self.text(g))

    def test_streamlits_controls_are_hidden_and_its_loading_page_is_ours(self):
        from ui.demo_control import CSS
        for part in ("stMainMenu", "stStatusWidget", "stDecoration"):
            self.assertRegex(CSS, r'(?s)data-testid="%s"[^{]*\{ display:none !important' % part)
        import streamlit
        load = script("demo_loading_page")
        page = (Path(streamlit.__file__).parent / "static" / "index.html").read_text(encoding="utf-8")
        page = load.patch(page) if "an-boot" not in page else page                                    # already done inside the image
        self.assertIn("<title>AskNone</title>", page)
        self.assertIn("setTimeout(done, 15000)", page)                                               # it can never hide the app for good
        self.assertIn("scripts/demo_loading_page.py", (ROOT / "Dockerfile").read_text(encoding="utf-8"))
        with self.assertRaises(SystemExit):
            load.patch("<html></html>")

    def test_the_operator_reaches_the_panel_and_a_guest_never_sees_it(self):
        at = self.app(OPERATOR, view="app")
        self.assertFalse(at.exception, [e.value for e in at.exception])
        self.assertIn("Demo control panel", self.text(at))
        self.assertIn("SYNTHETIC DATA", self.text(at))
        self.assertNotIn("None", [str(m.value).strip("`* ") for m in at.markdown])          # Streamlit prints a bare expression's value
        g = self.app(GUEST)
        self.assertFalse(g.exception)
        self.assertNotIn("Demo control panel", self.text(g))
        self.assertNotIn("open_demo_control", [b.key for b in g.button])
        with mock.patch.object(demo_access, "current", return_value=GUEST):
            g.session_state["view"], g.session_state["nav"] = "app", "🎬 Demo control"            # planted
            g.run()
        self.assertFalse(g.exception, [e.value for e in g.exception])
        self.assertNotIn("Demo control panel", self.text(g))

    def test_start_step_and_open_the_patient_view(self):
        with mock.patch.object(demo_access, "current", return_value=OPERATOR):
            at = self.app(OPERATOR, view="app")
            at.button(key="demo_start").click().run()
            self.assertFalse(at.exception, [e.value for e in at.exception])
            run = self.control().current()["id"]
            at.button(key=f"demo_next_{run}_0").click().run()
            self.assertEqual(self.control().current()["step"], 1)
            at.button(key="demo_as_patient").click().run()
            self.assertFalse(at.exception, [e.value for e in at.exception])
            self.assertIn(self.control().store.get_patient("PT-1004")["name"], self.text(at))
            self.assertNotIn("Demo control panel", self.text(at))

    def test_a_broken_configuration_tells_a_guest_nothing(self):
        with mock.patch.dict(os.environ, {"ASKNONE_DEMO_PICKER": "1"}):
            self.assertNotIn("ASKNONE", self.text(self.app(GUEST)))


class PatientsPage(Demo):
    def test_a_supervisor_searches_opens_and_reads_a_patient(self):
        c = self.control()
        with mock.patch.object(demo_access, "current", return_value=OPERATOR):
            at = App.app(self, OPERATOR, view="app")
            at.session_state["staff_token"], at.session_state["nav"] = c.staff_token(c.supervisor_id()), "👥 Patients"
            at.run()
            self.assertFalse(at.exception, [e.value for e in at.exception])
            self.assertIn("20 of 20 patients", " ".join(x.value for x in at.caption))
            for view in ("Admissions", "Discharges"):
                at.radio(key="patients_view").set_value(view).run()
                self.assertFalse(at.exception, [e.value for e in at.exception])
            at.radio(key="patients_view").set_value("All patients").run()
            at.text_input(key="patients_query").set_value("pt-1008").run()
            self.assertIn("1 of 20 patients", " ".join(x.value for x in at.caption))
            at.button(key="patient_open_PT-1008").click().run()
            self.assertFalse(at.exception, [e.value for e in at.exception])
            text = App.text(at)
            for part in ("High blood pressure", "Grass pollen", "Fixtamol 10 MG Oral Tablet", "70.13 kg", "Accountable team"):
                self.assertIn(part, text)
            self.assertIn("synthetic Synthea record", " ".join(x.value for x in at.caption))
            public_demo.site_patient(c.store)                                                          # the front page's patient has no hospital record
            at.button(key="patients_back").click().run()
            at.text_input(key="patients_query").set_value("imroze").run()
            at.button(key="patient_open_PT-2001").click().run()
            self.assertFalse(at.exception, [e.value for e in at.exception])
            self.assertIn("age not recorded", App.text(at))


class Access(unittest.TestCase):
    ENV = {"ASKNONE_DEMO_GATE_SECRET": "g" * 40}

    def test_cookie_signature_expiry_and_secret(self):
        t = demo_access.issue("presenter", "operator", self.ENV)
        self.assertTrue(demo_access.verify(t, self.ENV).operator)
        body, sig = t.split(".")
        forged = demo_access._b64(json.dumps({"u": "x", "r": "operator", "x": 2 ** 40}).encode())
        for bad in (None, "", "x", ".", body, f"{forged}.{sig}", t[:-2]):
            self.assertIsNone(demo_access.verify(bad, self.ENV), bad)
        self.assertIsNone(demo_access.verify(t, {"ASKNONE_DEMO_GATE_SECRET": "h" * 40}))
        self.assertIsNone(demo_access.verify(demo_access.issue("p", "operator", self.ENV, now=1), self.ENV))

    def test_accounts(self):
        entry = demo_access.account_entry("presenter", "operator", "correct horse battery")
        self.assertNotIn("correct", entry)
        acc = demo_access.parse_accounts(entry)
        self.assertEqual(demo_access.check_password(acc, "presenter", "correct horse battery"), "operator")
        self.assertIsNone(demo_access.check_password(acc, "presenter", "wrong"))
        self.assertIsNone(demo_access.check_password(acc, "nobody", "correct horse battery"))
        for bad in ("", "a:b", entry + "," + entry, demo_access.account_entry("visitor", "guest", "x" * 14)):
            with self.assertRaises(ValueError):
                demo_access.parse_accounts(bad)
        with self.assertRaises(ValueError):
            demo_access.account_entry("presenter", "operator", "short")


class Gate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gate = script("demo_gate")
        cls.env = mock.patch.dict(os.environ, Access.ENV)
        cls.env.start()
        accounts = demo_access.parse_accounts(demo_access.account_entry("presenter", "operator", "correct horse battery"))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), cls.gate.make_handler(accounts))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/__gate/"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.env.stop()

    def setUp(self):
        self.gate._attempts.clear()

    def call(self, path, data=None, **headers):
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a):
                return None
        req = urllib.request.Request(self.url + path, data=data.encode() if data else None, headers={k.replace("_", "-"): v for k, v in headers.items()})
        try:
            r = urllib.request.build_opener(NoRedirect).open(req, timeout=10)
        except urllib.error.HTTPError as exc:
            r = exc
        with r:
            return r.status, r.headers, r.read().decode()

    def test_sign_in_and_check(self):
        self.assertEqual(self.call("check", Accept="text/html")[1]["Location"], "/__gate/login")
        self.assertEqual(self.call("check")[0], 401)                                            # a WebSocket or an asset
        code, headers, _ = self.call("login", "username=Presenter&password=correct+horse+battery", X_Demo_Client="10.0.0.1")
        self.assertEqual(code, 303)
        cookie = headers["Set-Cookie"]
        for part in ("__Host-", "Secure", "HttpOnly", "SameSite=Lax", "Path=/"):
            self.assertIn(part, cookie)
        self.assertEqual(self.call("check", Cookie=cookie.split(";")[0])[0], 204)
        self.assertIn("Max-Age=0", self.call("logout")[1]["Set-Cookie"])

    def test_guessing_is_slowed_per_address(self):
        codes = [self.call("login", "username=presenter&password=nope", X_Demo_Client="10.0.0.2")[0] for _ in range(10)]
        self.assertEqual((codes[0], codes[-1]), (401, 429))
        self.assertEqual(self.call("login", "username=presenter&password=correct+horse+battery", X_Demo_Client="10.0.0.3")[0], 303)

    def test_visitors_do_not_lock_each_other_out(self):
        self.assertEqual([self.call("login", "username=visitor&password=nope", X_Demo_Client="10.0.1.1")[0] for _ in range(9)], [401] * 8 + [429])
        good = "username=presenter&password=correct+horse+battery"
        self.assertEqual(self.call("login", good, X_Demo_Client="10.0.1.2")[0], 303)            # another visitor
        self.assertEqual(self.call("login", good, X_Demo_Client="10.0.1.1")[0], 303)            # another account on the same Wi-Fi
        self.assertEqual(self.call("login", "username=visitor&password=nope", X_Demo_Client="10.0.1.1")[0], 429)      # and that cleared nothing else

    def test_trying_many_names_or_many_addresses_is_limited_too(self):
        self.assertEqual([self.gate._reserve("10.0.2.1", f"u{i}") for i in range(21)], [True] * 20 + [False])
        self.assertEqual(sum(self.gate._reserve(f"10.0.3.{i}", "presenter") for i in range(200)), self.gate.TOTAL - 20)
        with mock.patch.object(self.gate.time, "monotonic", return_value=self.gate.time.monotonic() + self.gate.WINDOW + 1):
            self.assertTrue(self.gate._reserve("10.0.3.250", "presenter"))                       # and it ends by itself

    def test_parallel_guesses_do_not_slip_past_the_limit(self):
        with ThreadPoolExecutor(20) as pool:
            codes = list(pool.map(lambda _: self.call("login", "username=presenter&password=nope", X_Demo_Client="10.0.4.1")[0], range(20)))
        self.assertEqual((codes.count(401), codes.count(429)), (8, 12))

    def test_one_visitor_is_one_key(self):
        v = self.gate._visitor
        self.assertEqual(v("2001:db8:1:2::1"), v("2001:db8:1:2:ffff::9"))
        self.assertNotEqual(v("2001:db8:1:2::1"), v("2001:db8:1:3::1"))
        self.assertEqual((v("::ffff:10.0.0.1"), v("not an address")), ("10.0.0.1", "unknown"))

    def test_the_gate_ignores_a_forwarded_header(self):
        codes = [self.call("login", "username=presenter&password=nope", X_Forwarded_For=f"10.0.5.{i}")[0] for i in range(9)]
        self.assertEqual(codes[-1], 429)

    def test_another_site_cannot_post_the_form(self):
        self.assertEqual(self.call("login", "username=presenter&password=correct+horse+battery", Origin="https://evil.example")[0], 403)

    def test_the_page_never_echoes_input(self):
        self.assertNotIn("<script>", self.call("login", "username=<script>&password=x", X_Demo_Client="10.0.0.4")[2])


class Deployment(unittest.TestCase):
    def test_only_the_proxy_publishes_a_port_and_only_init_sees_the_dataset(self):
        text = (ROOT / "deploy" / "compose.yaml").read_text(encoding="utf-8")
        self.assertEqual([ln.strip() for ln in text.splitlines() if ln.strip().startswith("ports:")], ['ports: ["${HTTP_PORT:-80}:80", "${HTTPS_PORT:-443}:443"]'])
        self.assertEqual(text.count("target: /provision/hospital-cloud-demo.sqlite\n        read_only: true"), 1)       # one file, one service, read-only
        self.assertLess(text.index("target: /provision"), text.index("\n  app:"))
        self.assertIn("create_host_path: false", text)                 # a missing file stops the start; Docker must not create an empty folder
        self.assertNotIn("hospital-b", text)

    def test_no_proxy_header_is_trusted_unless_asked_for(self):
        self.assertIn('TRUSTED_PROXY: "${TRUSTED_PROXY:-127.0.0.1/32}"', (ROOT / "deploy" / "compose.yaml").read_text(encoding="utf-8"))
        self.assertIn("header_up X-Demo-Client {client_ip}", (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8"))

    def test_no_data_or_secret_enters_the_image(self):
        ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
        for name in ("data", ".git", "**/.env", "deploy", "website"):
            self.assertIn(name, ignored)

    def test_the_example_settings_hold_no_secret(self):
        lines = (ROOT / "deploy" / ".env.example").read_text(encoding="utf-8").splitlines()
        values = dict(ln.split("=", 1) for ln in lines if ln and not ln.startswith("#"))
        for k in ("ASKNONE_AUTH_SECRET", "ASKNONE_DEMO_GATE_SECRET", "ASKNONE_DEMO_ACCESS", "ANTHROPIC_API_KEY"):
            self.assertEqual(values[k], "")


if __name__ == "__main__":
    unittest.main()
