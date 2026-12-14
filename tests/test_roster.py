"""Roster, shifts and accountable assignment (ADR-012). Fabricated "(demo)" staff and synthetic patients; no network."""
import os
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone

from asknone_hospital import roster
from asknone_hospital.agent import handle_message
from asknone_hospital.staff import runtime as staff_runtime
from asknone_hospital.staff.scope import StaffForbidden, StaffScope
from asknone_hospital.storage import Store

T0 = datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc)       # inside the 08:00-20:00 demo day shift
NIGHT = datetime(2026, 12, 3, 23, 0, tzinfo=timezone.utc)   # outside it
PID = "PT-1001"            # stage 5: "talk to a human" -> Insurance desk / admission desk (ST-005 Sunil Pillai)
DESK = "Insurance desk / admission desk"


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "r.db"))
        self.auth, err = staff_runtime.build(self.store, {})
        self.assertIsNotNone(self.auth, err)
        self.sup = StaffScope(self.auth, self.store, self.auth._issue_session("ST-012"))

    def tearDown(self):
        self.tmp.cleanup()

    def request(self, text="I'd like to talk to a human", now=T0):
        conv = self.store.create_conversation(PID)
        r = handle_message(self.store, self.store.get_patient(PID), conv, text, now=now)
        return self.store.get_handoff(r["handoff_id"])

    def shift(self, staff_id, team=DESK, start=T0 - timedelta(hours=1), hours=12, role="primary"):
        return self.sup.add_shift(staff_id, team, start, start + timedelta(hours=hours), role)

    def events(self, hid):
        return [e["event_type"] for e in reversed(self.store.list_audit(500, handoff_id=hid))]


class Assignment(_Base):
    def test_without_roster_data_the_configured_contact_is_kept(self):
        h = self.request()
        self.assertEqual((h["assigned_to"], h["assigned_person"], h["assignment_basis"]), (DESK, "Sunil Pillai (demo)", "configured_contact"))

    def test_the_on_duty_primary_is_assigned_deterministically(self):
        self.shift("ST-005")
        h = self.request()
        self.assertEqual((h["assigned_staff_id"], h["assignment_basis"]), ("ST-005", "roster"))
        with self.store.connect(False) as con:
            again = roster.assign(con, self.store.hospital, DESK, T0)
        self.assertEqual(again.staff_id, "ST-005")

    def test_nobody_on_duty_keeps_the_team_accountable_and_is_audited(self):
        self.shift("ST-005")
        h = self.request(now=NIGHT)
        self.assertEqual((h["assigned_to"], h["assigned_person"], h["assignment_basis"]), (DESK, None, "nobody_on_duty"))
        self.assertIn("handoff.unstaffed", self.events(h["id"]))

    def test_an_urgent_request_with_nobody_on_duty_escalates_at_once(self):
        team = "Emergency response team"
        self.shift("ST-010", team=team)
        h = self.request("my father has chest pain and is sweating", now=NIGHT)
        self.assertEqual((h["priority"], h["assignment_basis"]), ("URGENT", "nobody_on_duty"))
        self.store.escalate_overdue(NIGHT + timedelta(minutes=1))
        h = self.store.get_handoff(h["id"])
        self.assertEqual(h["assigned_to"], self.store.hospital.escalation_chain[0])
        self.assertEqual(h["escalation_level"], 1)

    def test_a_missed_accept_goes_to_the_backup_then_up_the_chain(self):
        self.shift("ST-005")
        self.shift("ST-002", team="Department coordinator / insurance desk")    # another desk: never this desk's backup
        # A second member of the desk as backup, via the directory (ST-005 is the only member): give the duty manager a shift
        # on the chain team so the chain step is rostered too.
        self.shift("ST-012", team="Duty manager (patient experience)")
        h = self.request()
        self.store.escalate_overdue(T0 + timedelta(hours=3))
        h = self.store.get_handoff(h["id"])
        # no other desk member on duty -> straight to the chain, assigned to the on-duty duty manager
        self.assertEqual((h["assigned_to"], h["assigned_staff_id"], h["assignment_basis"]),
                         ("Duty manager (patient experience)", "ST-012", "roster"))

    def test_a_backup_on_the_same_team_is_tried_before_the_chain(self):
        team = "Ward nurse-in-charge / treating doctor"           # ST-006 (Latha) and ST-011 (Rekha) are both members
        self.shift("ST-006", team=team)
        self.shift("ST-011", team=team, role="backup")
        conv = self.store.create_conversation("PT-1003")
        h, _ = self.store.create_handoff(self.store.get_patient("PT-1003"), conv, "family_update_request", "NORMAL", team,
                                         "summary", "update please", now=T0)
        self.assertEqual(h["assigned_staff_id"], "ST-006")
        self.store.escalate_overdue(T0 + timedelta(hours=5))
        h = self.store.get_handoff(h["id"])
        self.assertEqual((h["assigned_to"], h["assigned_staff_id"], h["escalation_level"]), (team, "ST-011", 0))
        self.assertIn("handoff.reassigned_within_team", self.events(h["id"]))
        self.store.escalate_overdue(T0 + timedelta(hours=8))
        self.assertEqual(self.store.get_handoff(h["id"])["escalation_level"], 1)

    def test_a_cancelled_shift_or_inactive_account_is_never_assigned(self):
        sid = self.shift("ST-005")
        self.assertTrue(self.sup.cancel_shift(sid, "called in sick"))
        self.assertEqual(self.request()["assignment_basis"], "nobody_on_duty")
        self.shift("ST-005")
        self.auth.sync_accounts([a for a in self.auth.list_accounts() if a.staff_id != "ST-005"])
        with self.store.connect(False) as con:
            self.assertEqual(roster.assign(con, self.store.hospital, DESK, T0).basis, "nobody_on_duty")

    def test_a_lapsed_roster_falls_back_to_the_configured_contact(self):
        self.shift("ST-005")
        with self.store.connect(False) as con:
            self.assertEqual(roster.assign(con, self.store.hospital, DESK, T0 + timedelta(days=3)).basis, "nobody_on_duty")
            self.assertEqual(roster.assign(con, self.store.hospital, DESK, T0 + timedelta(days=9)).basis, "configured_contact")

    def test_reassigning_uses_the_roster_of_the_new_team(self):
        self.shift("ST-009", team="Treating doctor")
        h = self.request()
        self.assertTrue(self.sup.reassign(h["id"], "Treating doctor", now=T0))
        self.assertEqual(self.store.get_handoff(h["id"])["assigned_staff_id"], "ST-009")


class Changes(_Base):
    def test_shift_rules(self):
        with self.assertRaises(roster.RosterError):
            self.shift("ST-002")                                     # not a member of the desk
        with self.assertRaises(roster.RosterError):
            self.shift("ST-005", hours=30)
        with self.assertRaises(roster.RosterError):
            self.sup.add_shift("ST-005", DESK, T0.replace(tzinfo=None), (T0 + timedelta(hours=1)).replace(tzinfo=None))
        coord = StaffScope(self.auth, self.store, self.auth._issue_session("ST-005"))
        with self.assertRaises(StaffForbidden):
            coord.add_shift("ST-005", DESK, T0, T0 + timedelta(hours=8))

    def test_demo_seed_covers_the_day_and_leaves_the_night_uncovered(self):
        self.assertGreater(self.sup.seed_demo_roster(T0), 0)
        cov = {c["team"]: c for c in self.sup.roster_coverage(T0)}
        self.assertEqual(cov[DESK]["basis"], "roster")
        self.assertEqual({c["basis"] for c in self.sup.roster_coverage(NIGHT)}, {"nobody_on_duty"})


class UrgentAndConcurrency(_Base):
    def test_an_urgent_missed_accept_skips_the_backup_and_goes_up_the_chain(self):
        team = "Emergency response team"
        members = [a.staff_id for a in self.auth.list_accounts() if team in a.teams]
        for i, sid in enumerate(members):
            self.shift(sid, team=team, role="primary" if i == 0 else "backup")
        h = self.request("my father has chest pain and is sweating")
        self.assertEqual((h["priority"], h["assignment_basis"]), ("URGENT", "roster"))
        self.store.escalate_overdue(T0 + timedelta(minutes=20))
        h = self.store.get_handoff(h["id"])
        self.assertEqual((h["assigned_to"], h["escalation_level"]), (self.store.hospital.escalation_chain[0], 1))
        self.assertNotIn("handoff.reassigned_within_team", self.events(h["id"]))

    def test_two_concurrent_escalation_runs_escalate_once(self):
        """The worker and a page render may run escalate_overdue at the same moment (ADR-013)."""
        import threading
        hid = self.request()["id"]
        later = T0 + timedelta(hours=3)
        stores = [Store(self.store.db_path) for _ in range(2)]
        barrier = threading.Barrier(2)

        def run(st):
            barrier.wait()
            st.escalate_overdue(later)
        threads = [threading.Thread(target=run, args=(st,)) for st in stores]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(self.store.get_handoff(hid)["escalation_level"], 1)
        self.assertEqual(self.events(hid).count("handoff.escalated"), 1)


class Pages(unittest.TestCase):
    """The Roster and Operations staff pages render for the roles that may see them, and refuse the others."""

    def render(self, staff_id, nav):
        from streamlit.testing.v1 import AppTest
        from tests.auth_helpers import mint_staff_token
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "ui.db")
            with mock.patch.dict(os.environ, {"ASKNONE_DB_PATH": db, "ASKNONE_USE_LLM": "0"}):
                token = mint_staff_token(staff_id, db)
                at = AppTest.from_file(os.path.join(os.path.dirname(__file__), "..", "app.py"), default_timeout=60)
                at.session_state["view"] = "app"
                at.session_state["nav"] = nav
                at.session_state["staff_token"] = token
                at.run()
                self.assertFalse(at.exception, [e.value for e in at.exception])
                return at

    def test_supervisor_sees_roster_and_operations(self):
        at = self.render("ST-012", "🗓️ Roster")
        self.assertTrue(any("Roster" in h.value for h in at.subheader))
        at.button(key="roster_seed").click().run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        at = self.render("ST-012", "📈 Operations")
        self.assertTrue(any("Operations" in h.value for h in at.subheader))

    def test_auditor_sees_operations_and_a_coordinator_does_not(self):
        at = self.render("ST-015", "📈 Operations")
        self.assertTrue(any("Operations" in h.value for h in at.subheader))
        at = self.render("ST-005", "📈 Operations")
        self.assertTrue(any("supervisor or auditor" in i.value for i in at.info))
        at = self.render("ST-005", "🗓️ Roster")
        self.assertTrue(any("supervisor or auditor" in i.value for i in at.info))


if __name__ == "__main__":
    unittest.main()
