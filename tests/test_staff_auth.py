"""Staff authentication and authorisation (ADR-009): StaffAuth sessions, the role/assignment matrix and StaffScope.

Fabricated "(demo)" staff and synthetic patients only. No network.
"""
import json
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from asknone_hospital import hospital_config as hc
from asknone_hospital.agent import handle_message
from asknone_hospital.auth import settings
from asknone_hospital.staff import directory, runtime as staff_runtime, service
from asknone_hospital.staff.scope import StaffAuthRequired, StaffForbidden, StaffScope
from asknone_hospital.storage import Store

from tests.helpers import T0

ROOT = Path(__file__).resolve().parent.parent
PID = "PT-1001"                 # stage 5: a "talk to a human" request goes to the insurance/admission desk


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "s.db"))
        self.now = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)
        self.auth, err = staff_runtime.build(self.store, {}, clock=lambda: self.now)
        self.assertIsNotNone(self.auth, err)

    def tearDown(self):
        self.tmp.cleanup()

    def scope(self, staff_id):
        return StaffScope(self.auth, self.store, self.auth._issue_session(staff_id))

    def request(self, text="I'd like to talk to a human", pid=PID):
        conv = self.store.create_conversation(pid)
        r = handle_message(self.store, self.store.get_patient(pid), conv, text, now=T0)
        return self.store.get_handoff(r["handoff_id"])

    def member_of(self, team, role="coordinator"):
        return next(a.staff_id for a in self.auth.list_accounts() if team in a.teams and role in a.roles)

    def events(self, event_type):
        return [e for e in self.store.list_audit(500) if e["event_type"] == event_type]


class SignIn(_Base):
    def test_a_code_signs_in_once_and_the_principal_comes_from_the_directory(self):
        self.assertEqual(self.auth.request_code("ST-009"), "sent")
        code = service.dev_last_code("ST-009")
        self.assertRegex(code, r"^\d{6}$")
        status, token = self.auth.verify_code("ST-009", code)
        self.assertEqual(status, "ok")
        p = self.auth.authenticate(token)
        self.assertEqual((p.staff_id, p.display_name, p.roles), ("ST-009", "Dr. Arjun Menon (demo)", ("doctor",)))
        self.assertTrue(p.can("content.review"))
        self.assertEqual(self.auth.verify_code("ST-009", code)[0], "none")              # single use

    def test_unknown_account_gets_the_same_answer_and_no_code(self):
        before = service.dev_last_code("ST-999")
        self.assertEqual(self.auth.request_code("ST-999"), "sent")
        self.assertEqual(service.dev_last_code("ST-999"), before)
        self.assertEqual(self.auth.verify_code("ST-999", "000000")[0], "invalid")

    def test_wrong_codes_lock_the_challenge_and_cooldown_applies(self):
        self.auth.request_code("ST-001")
        self.assertEqual(self.auth.request_code("ST-001"), "cooldown")
        for _ in range(service.MAX_ATTEMPTS - 1):
            self.assertEqual(self.auth.verify_code("ST-001", "999999x")[0], "invalid")
        self.assertEqual(self.auth.verify_code("ST-001", "999999x")[0], "locked")
        self.assertEqual(self.auth.verify_code("ST-001", service.dev_last_code("ST-001"))[0], "none")

    def test_codes_expire(self):
        self.auth.request_code("ST-001")
        self.now += service.CODE_TTL + timedelta(seconds=1)
        self.assertEqual(self.auth.verify_code("ST-001", service.dev_last_code("ST-001"))[0], "expired")

    def test_sessions_expire_end_on_logout_and_on_deactivation(self):
        token = self.auth._issue_session("ST-001")
        self.now += timedelta(minutes=31)
        self.assertIsNone(self.auth.authenticate(token))                                  # idle
        token = self.auth._issue_session("ST-001")
        self.assertTrue(self.auth.logout(token))
        self.assertIsNone(self.auth.authenticate(token))
        token = self.auth._issue_session("ST-001")
        self.auth.sync_accounts([a for a in self.auth.list_accounts() if a.staff_id != "ST-001"])
        self.assertIsNone(self.auth.authenticate(token))                                  # removed from the directory

    def test_tokens_and_codes_are_never_stored_in_clear(self):
        token = self.auth._issue_session("ST-001")
        self.auth.request_code("ST-002")
        code = service.dev_last_code("ST-002")
        with self.store.connect(False) as con:
            dump = json.dumps([dict(r) for t in ("staff_sessions", "staff_challenges", "audit_events")
                               for r in con.execute(f"SELECT * FROM {t}").fetchall()])
        self.assertNotIn(token, dump)
        self.assertNotIn(code, dump)


class Configuration(unittest.TestCase):
    def test_production_refuses_demo_staff_sign_in_and_unconfigured_oidc(self):
        PROD = {"ASKNONE_ENV": "production", "ASKNONE_OTP_MODE": "provider", "ASKNONE_IDENTITY_MODE": "hospital",
                "ASKNONE_AUTH_SECRET": "p" * 40, "ASKNONE_HOSPITAL_CONFIG": str(ROOT / "tests/fixtures/hospital_b/manifest.json")}
        prod = {**PROD, "ASKNONE_STAFF_AUTH": "demo"}
        self.assertEqual(settings.validate_startup(PROD), [])
        self.assertTrue(any("ASKNONE_STAFF_AUTH=demo" in p for p in settings.validate_startup(prod)))
        # OIDC is now implemented (ADR-009): instead of "refused everywhere", the production staff surface refuses to start until
        # the identity provider is fully configured, and development reports the gap when building StaffAuth (no demo fallback).
        staff_prod = {k: v for k, v in PROD.items() if k not in ("ASKNONE_OTP_MODE", "ASKNONE_IDENTITY_MODE")}
        problems = settings.validate_startup({**staff_prod, "ASKNONE_APP_SURFACE": "staff", "ASKNONE_STAFF_AUTH": "oidc",
                                              "ASKNONE_CONFIG_SOURCE": "registry"})
        self.assertTrue(any("[auth]" in p for p in problems), problems)
        self.assertEqual(settings.staff_auth_mode({"ASKNONE_ENV": "production"}), "off")
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "p.db"))
            self.assertIsNone(staff_runtime.build(store, {"ASKNONE_ENV": "production"})[0])

    def test_a_directory_naming_teams_the_manifest_lacks_is_refused(self):
        raw = json.loads((ROOT / "config/hospitals/demo-hospital/staff_directory.json").read_text(encoding="utf-8"))
        raw["staff"][0]["teams"] = ["Imaginary desk"]
        self.assertTrue(any("teams" in p for p in directory.validate(raw, hc.default())))
        raw["staff"][0]["teams"], raw["staff"][0]["display_name"] = [], "Unlabelled Person"
        self.assertTrue(any("(demo)" in p for p in directory.validate(raw, hc.default())))

    def test_a_non_demo_directory_needs_an_identity_provider(self):
        raw = json.loads((ROOT / "config/hospitals/demo-hospital/staff_directory.json").read_text(encoding="utf-8"))
        raw["demo"] = False
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dir.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            store = Store(os.path.join(tmp, "d.db"))
            auth, reason = staff_runtime.build(store, {"ASKNONE_STAFF_DIRECTORY": str(path)})
            self.assertIsNone(auth)
            self.assertIn("identity provider", reason)

    def test_the_fixture_hospital_has_its_own_directory(self):
        h = hc.load(ROOT / "tests/fixtures/hospital_b/manifest.json")
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "b.db"), hospital=h)
            auth, err = staff_runtime.build(store, {"ASKNONE_STAFF_DIRECTORY": str(ROOT / "tests/fixtures/hospital_b/staff_directory.json")})
            self.assertIsNotNone(auth, err)
            self.assertIn("ST-B03", [a.staff_id for a in auth.list_accounts()])


class Authorisation(_Base):
    def test_a_coordinator_sees_and_accepts_only_their_teams_requests(self):
        h = self.request()
        mine, other = self.member_of(h["assigned_to"]), self.member_of("Care navigator / specialist nurse")
        self.assertIn(h["id"], [x["id"] for x in self.scope(mine).list_handoffs()])
        outsider = self.scope(other)
        self.assertNotIn(h["id"], [x["id"] for x in outsider.list_handoffs()])
        with self.assertRaises(StaffForbidden):
            outsider.accept(h["id"])
        self.assertEqual(self.store.get_handoff(h["id"])["status"], "PENDING")
        self.assertTrue(self.events("staff.denied"))
        self.assertTrue(self.scope(mine).accept(h["id"]))
        self.assertEqual(self.store.get_handoff(h["id"])["accepted_by_id"], mine)

    def test_only_the_owner_replies_resolves_or_returns_even_with_the_same_name(self):
        h = self.request()
        owner, peer = self.scope("ST-012"), self.scope("ST-013")             # two supervisors
        self.assertTrue(owner.accept(h["id"]))
        for act in (lambda: peer.reply(h["id"], "hello"), lambda: peer.resolve(h["id"]), lambda: peer.return_to_ai(h["id"])):
            with self.assertRaises(StaffForbidden):
                act()
        # The Store checks the id too, inside its transaction: a matching display name is not enough.
        self.assertFalse(self.store.human_reply(h["id"], "Harish Bhatt (demo)", "spoof", reviewer_id="ST-013"))
        self.assertTrue(owner.reply(h["id"], "I am on it."))
        self.assertTrue(owner.resolve(h["id"], "done"))
        acts = [json.loads(e["details"])["action"] for e in self.events("staff.action")]
        self.assertEqual(acts[:3], ["resolve", "reply", "accept"])                # newest first, all attributed

    def test_creating_or_viewing_a_request_never_pauses_the_ai(self):
        h = self.request()
        self.scope("ST-012").get_handoff(h["id"])
        self.assertEqual(self.store.get_conversation(h["conversation_id"])["owner_mode"], "AI")

    def test_only_a_doctor_can_approve_clinical_content_for_families(self):
        cid = self.store.add_content(PID, "plan_summary", "Synthetic plan draft.", status="DRAFT", source="ai_draft")
        for staff_id in ("ST-001", "ST-012", "ST-015"):                         # coordinator, supervisor, auditor
            with self.assertRaises(StaffForbidden):
                self.scope(staff_id).review_content(cid, "approve")
        self.assertEqual(self.store.list_content(PID, status="DRAFT")[0]["id"], cid)
        self.assertTrue(self.scope("ST-009").review_content(cid, "approve"))
        approved = [c for c in self.store.list_content(PID) if c["id"] == cid][0]
        self.assertEqual(approved["reviewed_by"], "Dr. Arjun Menon (demo) [ST-009]")

    def test_patient_records_follow_assignment_and_reads_are_audited_once_per_window(self):
        h = self.request()
        coord = self.scope(self.member_of(h["assigned_to"]))
        self.assertEqual([p["id"] for p in coord.list_patients()], [PID])
        coord.get_patient(PID)
        coord.get_patient(PID)
        self.assertEqual(len(self.events("staff.viewed_patient")), 1)
        with self.assertRaises(StaffForbidden):
            coord.get_patient("PT-1002")
        self.assertEqual(len(self.scope("ST-012").list_patients()), len(self.store.list_patients()))

    def test_audit_scheduler_and_simulated_events_need_their_roles(self):
        with self.assertRaises(StaffForbidden):
            self.scope("ST-001").list_audit()
        self.assertIsInstance(self.scope("ST-015").list_audit(), list)
        with self.assertRaises(StaffForbidden):
            self.scope("ST-015").run_scheduler(T0)
        sup = self.scope("ST-012")
        self.assertIn("escalated", sup.run_scheduler(T0))
        with mock.patch.object(settings, "is_production", return_value=True), self.assertRaises(StaffForbidden):
            sup.raise_system_event(PID, "critical_result", "synthetic")

    def test_reassign_needs_the_team_or_a_supervisor(self):
        h = self.request()
        with self.assertRaises(StaffForbidden):
            self.scope(self.member_of("Care navigator / specialist nurse")).reassign(h["id"], "Treating doctor")
        self.assertTrue(self.scope(self.member_of(h["assigned_to"])).reassign(h["id"], "Treating doctor"))
        sup = self.scope("ST-012")
        self.assertFalse(sup.reassign(h["id"], "Nowhere desk"))
        self.assertIn("not a team", sup.last_error)

    def test_an_ended_session_stops_the_scope_at_the_next_call(self):
        token = self.auth._issue_session("ST-012")
        scope = StaffScope(self.auth, self.store, token)
        self.auth.logout(token)
        with self.assertRaises(StaffAuthRequired):
            scope.list_handoffs()


class StaffUiUsesTheScope(unittest.TestCase):
    """Static: staff screens act only through StaffScope (like test_patient_scope_static.py for patients)."""
    FORBIDDEN = re.compile(r"store\.(accept_handoff|human_reply|resolve_handoff|return_to_ai|reassign_handoff|close_handoff|"
                           r"review_content|list_audit|list_handoffs|list_content|add_prescription|stop_prescription|list_prescriptions)\(|"
                           r"\brun_all\(|raise_system_event\(store")

    def test_app_py_has_no_direct_store_actions(self):
        for rel in ("app.py", "ui/prescriptions_admin.py"):
            src = (ROOT / rel).read_text(encoding="utf-8")
            self.assertEqual(self.FORBIDDEN.findall(src), [], rel)


class StaffSignInUi(unittest.TestCase):
    def test_staff_sections_need_a_verified_staff_session(self):
        from streamlit.testing.v1 import AppTest
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"ASKNONE_DB_PATH": os.path.join(tmp, "ui.db")}):
            at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
            at.session_state["view"] = "app"
            at.session_state["nav"] = "🧑‍⚕️ Staff console"
            at.run()
            self.assertFalse(at.exception)
            self.assertEqual(len(at.metric), 0)                                    # no console, no hospital-wide counts
            self.assertFalse([t for t in at.text_input if t.label == "Your name"])  # the typed-name identity is gone
            self.assertTrue(any(h.value == "Staff sign-in" for h in at.subheader))
            at.selectbox(key="staff_login_account").select_index(
                [i for i, o in enumerate(at.selectbox(key="staff_login_account").options) if "ST-012" in o][0]).run()
            at.button(key="staff_login_request").click().run()
            at.text_input(key="staff_login_code").set_value(service.dev_last_code("ST-012")).run()
            at.button(key="staff_login_verify").click().run()
            self.assertFalse(at.exception, [e.value for e in at.exception])
            self.assertEqual(len(at.metric), 5)                                    # the console, as the signed-in supervisor
            self.assertTrue(any("Harish Bhatt (demo)" in m.value for m in at.sidebar.markdown))


if __name__ == "__main__":
    unittest.main()
