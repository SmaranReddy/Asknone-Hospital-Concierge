"""Coordination clock (ADR-016): simulation time for synthetic demonstrations, real time otherwise.

Covers: synthetic simulation time, real production time, stale and future-dated records, clock changes, and data-freshness
limits; plus the guards (production, the default demo database, malformed values, a database's timeline) and the separation of
the security clock (sessions, codes) from the coordination clock. Fixture data only (tests/synthea_fixture.py), no network.
"""
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from asknone_hospital import clock, ports
from asknone_hospital.auth import settings
from asknone_hospital.storage import Store, TimelineMismatch
from synthetic_env import build, environment, operational
from tests.test_synthetic_env import Built

A, B = "hospital-a-low-maturity", "hospital-b-advanced"
T0 = operational.AS_OF                      # 15 Dec 2026 10:00 IST, the synthetic snapshot's generation time
REAL = datetime(2027, 3, 1, 12, 0, tzinfo=timezone.utc)      # a "real" instant well after the snapshot


class Ticking:
    """A controllable real clock for SimulatedClock."""
    def __init__(self, at):
        self.at = at

    def __call__(self):
        return self.at


def sim(start=T0, real=REAL):
    tick = Ticking(real)
    return clock.SimulatedClock(start, real, real_clock=tick), tick


class ClockUnit(unittest.TestCase):
    def test_default_is_the_real_clock(self):
        c = clock.from_env({})
        self.assertFalse(c.simulated)
        self.assertLess(abs((c.now() - datetime.now(timezone.utc)).total_seconds()), 5)

    def test_simulation_starts_at_its_anchor_and_advances_at_the_real_rate(self):
        c, tick = sim()
        self.assertEqual(c.now(), T0)
        tick.at = REAL + timedelta(minutes=17, seconds=3)
        self.assertEqual(c.now(), T0 + timedelta(minutes=17, seconds=3))

    def test_two_processes_with_the_same_value_agree(self):
        spec = clock.simulation_spec(T0, REAL)
        a, b = clock.from_env({clock.ENV: spec}), clock.from_env({clock.ENV: " " + spec + " "})
        self.assertEqual(a.start, b.start)
        self.assertEqual(a.real_anchor, b.real_anchor)
        self.assertEqual(spec, f"{T0.astimezone(timezone.utc).isoformat()}@{REAL.isoformat()}")

    def test_malformed_values_are_errors_never_a_silent_real_clock(self):
        for bad in ("2026-12-15T10:00:00+05:30",                        # one time: ambiguous across processes
                    "yesterday@2027-03-01T12:00:00+00:00",
                    "2026-12-15T10:00:00@2027-03-01T12:00:00+00:00",    # no offset
                    "2026-12-15T10:00:00+05:30@soon"):
            with self.assertRaises(clock.ClockError, msg=bad):
                clock.from_env({clock.ENV: bad})


class StartupGuards(unittest.TestCase):
    def env(self, **kw):
        tmp = tempfile.mkdtemp()
        base = {"ASKNONE_DB_PATH": str(Path(tmp) / "scratch.db"), clock.ENV: clock.simulation_spec(T0)}
        base.update(kw)
        return {k: v for k, v in base.items() if v is not None}

    def test_a_scratch_database_may_run_a_simulation(self):
        self.assertEqual(settings.coordination_clock(self.env()), "simulated")
        self.assertEqual(settings.coordination_clock({}), "system")

    def test_production_refuses_simulation_time(self):
        with self.assertRaises(settings.StartupError) as cm:
            settings.coordination_clock(self.env(ASKNONE_ENV="production"))
        self.assertIn("production", str(cm.exception))
        problems = settings.validate_startup(self.env(ASKNONE_ENV="production"))
        self.assertTrue(any(clock.ENV in p for p in problems), problems)

    def test_the_default_demo_database_is_never_put_on_simulation_time(self):
        demo = Path(settings.__file__).resolve().parents[2] / "data" / "asknone_demo.db"
        for db in (None, str(demo)):
            with self.assertRaises(settings.StartupError):
                settings.coordination_clock(self.env(ASKNONE_DB_PATH=db))

    def test_a_malformed_value_refuses_to_start(self):
        problems = settings.validate_startup(self.env(**{clock.ENV: "2026-12-15T10:00:00+05:30"}))
        self.assertTrue(any("ambiguous" in p for p in problems), problems)

    def test_the_worker_refuses_what_the_app_refuses(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("worker", Path(__file__).resolve().parents[1] / "scripts" / "worker.py")
        worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(worker)
        with mock.patch.dict(os.environ, self.env(ASKNONE_ENV="production"), clear=False):
            with self.assertRaises(SystemExit) as cm:
                worker.tick()
        self.assertIn("refused", str(cm.exception))


class Timeline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = str(Path(self.tmp.name) / "t.db")

    def test_a_simulated_database_refuses_the_real_clock_and_back(self):
        c, _ = sim()
        s = Store(self.db, clock=c)
        self.assertEqual(s.deployment_meta()["timeline"], "simulated")
        self.assertTrue(any(e["event_type"] == "clock.simulated" for e in s.list_audit(limit=50)))
        with self.assertRaises(TimelineMismatch):
            Store(self.db)                                   # real clock on simulated records
        Store(self.db, clock=sim(start=T0 + timedelta(hours=1))[0])   # another simulation on the same timeline is fine

    def test_a_used_real_time_database_never_becomes_a_simulation(self):
        s = Store(self.db)
        s.create_conversation("PT-1001")
        self.assertEqual(s.deployment_meta()["timeline"], "system")
        with self.assertRaises(TimelineMismatch):
            Store(self.db, clock=sim()[0])

    def test_a_pre_adr016_database_with_records_is_bound_to_real_time(self):
        s = Store(self.db)
        with s.connect() as con:
            con.execute("DELETE FROM deployment_meta WHERE key='timeline'")      # as written before ADR-016
        with self.assertRaises(TimelineMismatch):
            Store(self.db, clock=sim()[0])
        self.assertEqual(Store(self.db).deployment_meta()["timeline"], "system")


class Freshness(unittest.TestCase):
    """Data-freshness limits judged on the coordination clock. The freshness rules themselves are unchanged."""

    @classmethod
    def setUpClass(cls):
        Built.build_all()

    @classmethod
    def tearDownClass(cls):
        Built.cleanup()

    def setUp(self):
        p = mock.patch.dict(os.environ, {})
        p.start()
        self.addCleanup(p.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def env(self, h, c, name="env"):
        src = Built.copy(h, f"{name}-{h}")
        return environment.prepare(h, Path(self.tmp.name) / f"{name}.db", src) if c is None else \
            self._prepare(h, src, c, name)

    def _prepare(self, h, src, c, name):
        with mock.patch.object(clock, "from_env", return_value=c):
            return environment.prepare(h, Path(self.tmp.name) / f"{name}.db", src)

    def status(self, store, domain, pid="PT-1001", now=None):
        view = ports.governed_view(store.get_patient(pid), store.hospital, now or store.now())
        return view["data_domains"][domain]["status"]

    def test_simulation_time_reads_the_snapshot_as_it_was_generated(self):
        c, _ = sim()
        env = self.env(B, c)
        for d in ("insurance", "billing", "inpatient"):
            self.assertEqual(self.status(env.store, d), ports.AVAILABLE, d)

    def test_real_time_after_the_snapshot_makes_it_stale_never_fresh(self):
        env = self.env(B, None)                          # real clock (no simulation configured)
        self.assertFalse(env.store.clock.simulated)
        for d in ("insurance", "billing", "inpatient"):
            self.assertEqual(self.status(env.store, d), ports.STALE, d)
            self.assertEqual(self.status(env.store, d, now=REAL), ports.STALE, d)

    def test_records_go_stale_in_simulation_time_exactly_at_the_limit(self):
        c, tick = sim()
        env = self.env(B, c)
        oldest = datetime.fromisoformat(ports.read_domain(env.hospital.domain("billing"), {"id": "PT-1001", "facts": {}}, T0,
                                                          hospital_id=B).observed_at)
        limit = timedelta(minutes=env.hospital.domain("billing").max_age_minutes)
        tick.at = REAL + (oldest + limit - T0)           # simulation now = oldest observation + limit: still fresh
        self.assertEqual(self.status(env.store, "billing"), ports.AVAILABLE)
        tick.at += timedelta(minutes=1)                  # one minute past the limit: stale
        self.assertEqual(self.status(env.store, "billing"), ports.STALE)

    def test_future_dated_records_are_stale_in_simulation_time_too(self):
        c, tick = sim(start=T0 - timedelta(hours=6))     # a simulation started before the snapshot was taken
        env = self.env(B, c)
        self.assertEqual(self.status(env.store, "insurance"), ports.STALE)
        tick.at = REAL + timedelta(hours=6)              # the clock reaches the snapshot time: fresh
        self.assertEqual(self.status(env.store, "insurance"), ports.AVAILABLE)

    def test_hospital_a_nightly_export_respects_its_24_hour_limit(self):
        c, tick = sim()
        env = self.env(A, c)
        self.assertEqual(self.status(env.store, "billing", "PT-1001"), ports.AVAILABLE)
        self.assertEqual(self.status(env.store, "billing", "PT-1003"), ports.STALE)    # its row was not refreshed (2 days old)
        tick.at = REAL + timedelta(hours=24)
        self.assertEqual(self.status(env.store, "billing", "PT-1001"), ports.STALE)

    def test_the_patient_screen_uses_the_coordination_clock_not_the_session_clock(self):
        from asknone_hospital.auth.scope import PatientScope
        c, _ = sim()
        env = self.env(B, c)
        auth = mock.Mock()
        auth.now.return_value = REAL                     # the (real) session clock: must not judge freshness
        auth.authenticate.return_value = mock.Mock(patient_id="PT-1001")
        view = PatientScope(auth, env.store, "token").get_patient()
        self.assertEqual(view["data_domains"]["billing"]["status"], ports.AVAILABLE)


class CoordinationTime(unittest.TestCase):
    """SLA, escalation and roster run on the same clock as freshness, so a simulation is coherent."""

    @classmethod
    def setUpClass(cls):
        Built.build_all()

    @classmethod
    def tearDownClass(cls):
        Built.cleanup()

    def setUp(self):
        p = mock.patch.dict(os.environ, {})
        p.start()
        self.addCleanup(p.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def prepare(self, h, c):
        with mock.patch.object(clock, "from_env", return_value=c):
            return environment.prepare(h, Path(self.tmp.name) / "c.db", Built.copy(h, f"c-{h}"))

    def test_sla_due_times_and_escalation_follow_the_simulation_clock(self):
        c, tick = sim()
        env = self.prepare(B, c)
        s = env.store
        conv = s.create_conversation("PT-1001")
        from asknone_hospital.agent import handle_message
        res = handle_message(s, s.get_patient("PT-1001"), conv, "I want to talk to a person about my discharge")
        h = s.get_handoff(res["handoff_id"])
        due = datetime.fromisoformat(h["due_at"])
        self.assertGreater(due, T0)
        self.assertLess(due, T0 + timedelta(hours=2))    # due in simulation time, not in real time
        self.assertEqual(s.escalate_overdue(), [])       # default clock = simulation: not overdue yet
        tick.at = REAL + (due - T0) + timedelta(minutes=1)
        self.assertEqual(s.escalate_overdue(), [h["id"]])

    def test_the_roster_is_judged_on_the_simulation_clock(self):
        c, tick = sim()
        env = self.prepare(B, c)
        with env.store.connect() as con:
            from asknone_hospital import roster
            on = {r["team"]: r["basis"] for r in roster.coverage(con, env.hospital, env.store.now())}
            later = {r["team"]: r["basis"] for r in roster.coverage(con, env.hospital, REAL)}
        self.assertTrue(any(b == "roster" for b in on.values()))
        self.assertFalse(any(b == "roster" for b in later.values()))     # the generated roster ends on 17 Dec 2026

    def test_booking_and_the_patient_record_use_simulation_time_not_the_wall_clock(self):
        """The assistant's whole turn (slot search, 'today' labels, the record's upcoming bookings) runs on the coordination clock."""
        from asknone_hospital import scheduling
        from asknone_hospital.agent import handle_message
        from asknone_hospital import storage

        class Wall(datetime):                            # the WALL clock is 1 Mar 2027: any wall-clock fallback is caught
            @classmethod
            def now(cls, tz=None):
                return REAL.astimezone(tz) if tz else REAL.replace(tzinfo=None)

        c, _ = sim()                                     # simulation 15 Dec 2026 (its real anchor is the same 1 Mar 2027)
        env = self.prepare(B, c)
        s = env.store
        with mock.patch.object(scheduling, "datetime", Wall), mock.patch.object(storage, "datetime", Wall):
            conv = s.create_conversation("PT-1005")
            handle_message(s, s.get_patient("PT-1005"), conv, "book a cardiology appointment")
            self.assertEqual(handle_message(s, s.get_patient("PT-1005"), conv, "yes")["status"], "APPOINTMENT_BOOKED")
            booking = s.patient_bookings("PT-1005")[0]
            record = s.get_patient("PT-1005")
        day = datetime.fromisoformat(booking["start_at"]).date()
        sim_day = scheduling.to_local(T0).date()
        self.assertTrue(sim_day <= day <= sim_day + timedelta(days=7), (day, sim_day))      # offered in the simulated week
        self.assertTrue(record["booked_appointments"])                                     # and still "upcoming" on the record

    def test_a_clock_change_between_processes_is_a_new_anchor_not_a_rewrite(self):
        c1, _ = sim()
        env = self.prepare(B, c1)
        before = env.store.get_patient("PT-1001")
        c2, _ = sim(start=T0 + timedelta(days=3))
        later = Store(env.store.db_path, hospital=env.hospital, clock=c2)
        self.assertEqual(later.get_patient("PT-1001")["updated_at"], before["updated_at"])     # nothing re-stamped
        status = ports.governed_view(later.get_patient("PT-1001"), later.hospital, later.now())["data_domains"]["billing"]["status"]
        self.assertEqual(status, ports.STALE)


if __name__ == "__main__":
    unittest.main()
