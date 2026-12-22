"""Patient sign-in through the real screens (Streamlit AppTest, headless; the real-browser check is tests/browser/patient_auth_smoke.py).

Two preconfigured demo accounts (fabricated numbers) sign in through the normal form with codes from the in-process demo outbox,
and must never see each other's conversations.
"""
import os
import tempfile
import unittest
from unittest import mock

from streamlit.testing.v1 import AppTest

import tests.apptest_compat  # noqa: F401
from asknone_hospital.auth import otp
from asknone_hospital.auth.settings import DEMO_NOTICE
from asknone_hospital.storage import Store
from tests.auth_helpers import PHONES

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "app.py")
STAFF_NAV = "🧑‍⚕️ Staff console"
OPERATOR_NAV = "🔑 Demo sign-in codes (operator)"
OPERATOR_KEY = "local-demo-operator-key"


class SignInUi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"ASKNONE_DB_PATH": os.path.join(self.tmp.name, "ui.db")})
        self.env.start()
        otp.dev_clear()

    def tearDown(self):
        self.env.stop()
        otp.dev_clear()
        self.tmp.cleanup()

    # ---------------------------------------------------------------- helpers
    def app(self):
        at = AppTest.from_file(APP, default_timeout=60)
        at.run()
        self.ok(at)
        return at

    def ok(self, at):
        self.assertFalse(at.exception, [e.value for e in at.exception])

    @staticmethod
    def page(at) -> str:
        parts = [m.value for m in at.markdown] + [c.value for c in at.caption] + [e.value for e in at.error]
        parts += [i.value for i in at.info] + [w.value for w in at.warning] + [s.value for s in at.success]
        parts += [t.value or "" for t in at.text_input] + [b.label for b in at.button]
        return "\n".join(parts)

    def code_input(self, at):
        return [t for t in at.text_input if (t.key or "").startswith("login_code_")][0]

    def request(self, at, phone):
        at.text_input(key="login_phone_input").set_value(phone)
        at.button(key="login_send").click().run()
        self.ok(at)

    def verify(self, at, code):
        self.code_input(at).set_value(code)
        at.button(key="login_verify").click().run()
        self.ok(at)

    def sign_in(self, at, patient_id):
        phone = PHONES[patient_id]
        self.request(at, phone)
        self.verify(at, otp.dev_last_code(phone))
        self.assertEqual(at.session_state["view"], "landing")
        return at

    def open_chat(self, at):
        at.session_state["view"] = "app"
        at.run()
        self.ok(at)

    def chat(self, at, text):
        at.chat_input[0].set_value(text).run()
        self.ok(at)

    @staticmethod
    def bodies(at) -> str:
        return "\n".join(md.value for m in at.chat_message for md in m.markdown)

    # ---------------------------------------------------------------- tests
    def test_first_screen_is_sign_in_with_the_demo_notice_and_no_patient_picker(self):
        at = self.app()
        self.assertEqual(at.session_state["view"], "select")
        self.assertIn(DEMO_NOTICE, self.page(at))
        self.assertEqual(len(at.selectbox), 0)
        self.assertEqual([t.key for t in at.text_input], ["login_phone_input"])

    def test_valid_login_reaches_the_patients_own_chat_and_the_code_is_never_on_screen(self):
        at = self.app()
        self.request(at, "+1 (202) 555-0101")
        code = otp.dev_last_code(PHONES["PT-1001"])
        self.assertIsNotNone(code)
        self.assertNotIn(code, self.page(at))                                   # shown only to the operator, never to the patient
        self.assertIn("If this number is registered", self.page(at))
        self.verify(at, code)
        self.assertIn("signed in as <b>Aditi Menon</b>", self.page(at))
        self.assertIn(DEMO_NOTICE, self.page(at))
        self.open_chat(at)
        self.chat(at, "What is my insurance status?")
        self.assertNotIn("can't confirm coverage", self.bodies(at))
        self.assertNotIn("Stage 5", self.page(at))
        self.chat(at, "AN-4827-1936 and 14/03/1980")                            # the ID check in the chat (ADR-018)
        self.assertIn("can't confirm coverage", self.bodies(at))
        self.assertNotIn("4827", self.bodies(at))
        self.assertIn(DEMO_NOTICE, self.page(at))                               # also on the signed-in chat screen

    def test_wrong_code_then_lockout_then_resend_cooldown(self):
        at = self.app()
        self.request(at, PHONES["PT-1001"])
        right = otp.dev_last_code(PHONES["PT-1001"])
        wrong = "000000" if right != "000000" else "111111"
        self.verify(at, wrong)
        self.assertIn("not right", self.page(at))
        self.assertIn("4 attempts left", self.page(at))
        self.assertNotIn("auth_token", at.session_state)
        for _ in range(4):
            self.verify(at, wrong)
        self.assertIn("Too many incorrect attempts", self.page(at))
        self.verify(at, right)                                                  # the right code no longer works either
        self.assertNotIn("auth_token", at.session_state)
        self.assertTrue(at.button(key="login_resend").disabled)                 # 60-second cooldown

    def test_unknown_number_sees_the_same_screen_and_cannot_sign_in(self):
        at = self.app()
        self.request(at, "+12025550199")
        self.assertIn("If this number is registered", self.page(at))
        self.assertIsNone(otp.dev_last_code("+12025550199"))
        self.verify(at, "123456")
        self.assertNotIn("auth_token", at.session_state)

    def test_two_demo_patients_cannot_reach_each_others_conversations(self):
        a = self.sign_in(self.app(), "PT-1001")
        self.open_chat(a)
        self.chat(a, "SECRET-ALPHA I'd like to talk to a human")
        conv_a = a.session_state["conversation_id"]
        b = self.sign_in(self.app(), "PT-1002")
        self.open_chat(b)
        self.assertNotIn("SECRET-ALPHA", self.bodies(b))
        self.assertIn("Kabir", self.page(b))
        self.assertNotIn("Aditi", self.page(b))
        b.session_state["conversation_id"] = conv_a                             # B plants A's conversation ID in the session
        b.run()
        self.ok(b)
        self.assertNotIn("SECRET-ALPHA", self.bodies(b))
        self.assertNotEqual(b.session_state["conversation_id"], conv_a)         # refused and replaced by B's own
        self.chat(b, "hello from B")
        store = Store()
        self.assertNotIn("hello from B", " ".join(m["body"] for m in store.list_messages(conv_a)))
        self.assertTrue([e for e in store.list_audit(500) if e["event_type"] == "privacy.patient_scope_denied"])
        a.run()
        self.assertIn("SECRET-ALPHA", self.bodies(a))                           # A's thread is intact, in A's session only

    def test_a_patient_session_never_renders_the_staff_console(self):
        at = self.sign_in(self.app(), "PT-1001")
        at.session_state["view"] = "app"
        at.session_state["nav"] = STAFF_NAV                                    # planted
        at.run()
        self.ok(at)
        self.assertEqual(at.sidebar.radio(key="nav").options, ["💬 Patient & family"])
        self.assertEqual(len(at.metric), 0)
        self.assertNotIn("Hospital staff console", self.page(at))

    def test_logout_and_the_old_conversation_is_gone(self):
        at = self.sign_in(self.app(), "PT-1001")
        self.open_chat(at)
        self.chat(at, "SECRET-OMEGA what is my insurance status?")
        old_token = at.session_state["auth_token"]
        at.button(key="sign_out").click().run()
        self.ok(at)
        self.assertEqual(at.session_state["view"], "select")
        self.assertNotIn("auth_token", at.session_state)
        self.assertIn("You have signed out", self.page(at))
        at.session_state["auth_token"] = old_token                              # replaying the old token
        at.session_state["view"] = "app"
        at.run()
        self.ok(at)
        self.assertNotIn("SECRET-OMEGA", self.bodies(at))
        self.assertEqual(at.session_state["view"], "select")
        self.assertIn("session has ended", self.page(at))

    def test_session_expiry_returns_to_sign_in(self):
        at = self.sign_in(self.app(), "PT-1001")
        self.open_chat(at)
        with Store().connect() as con:
            con.execute("UPDATE auth_sessions SET idle_expires_at='2000-01-01T00:00:00+00:00'")
        at.run()
        self.ok(at)
        self.assertEqual(at.session_state["view"], "select")
        self.assertIn("session has ended", self.page(at))
        self.assertEqual(len(at.chat_input), 0)

    def operator_panel(self):
        staff = AppTest.from_file(APP, default_timeout=60)
        staff.session_state["view"] = "app"
        staff.session_state["nav"] = OPERATOR_NAV
        staff.run()
        self.ok(staff)
        return staff

    def everything(self, at) -> str:
        return self.page(at) + " ".join(str(t.value) for t in at.table)

    def test_without_an_operator_key_no_session_can_read_codes(self):
        """The default local surface lets anyone open the (unauthenticated) staff sections, so the code panel must be locked:
        without ASKNONE_DEMO_OPERATOR_KEY it is off and codes exist only in the server console."""
        a = self.app()
        self.request(a, PHONES["PT-1003"])
        code = otp.dev_last_code(PHONES["PT-1003"])
        staff = self.operator_panel()                                           # the "Hospital staff" route, no key configured
        self.assertNotIn(code, self.everything(staff))
        self.assertIn("panel is off", self.page(staff))
        self.assertFalse([t for t in staff.text_input if t.key == "demo_operator_key_input"])
        visitor = self.app()                                                    # the visitor route reaches the same sections
        visitor.button(key="pick_visitor").click().run()
        visitor.session_state["view"] = "app"
        visitor.session_state["nav"] = OPERATOR_NAV
        visitor.run()
        self.ok(visitor)
        self.assertNotIn(code, self.everything(visitor))

    def test_with_a_key_configured_codes_need_the_key_in_this_session(self):
        a = self.app()
        self.request(a, PHONES["PT-1003"])
        code = otp.dev_last_code(PHONES["PT-1003"])
        with mock.patch.dict(os.environ, {"ASKNONE_DEMO_OPERATOR_KEY": OPERATOR_KEY}):
            staff = self.operator_panel()
            self.assertNotIn(code, self.everything(staff))                      # locked until the key is typed
            staff.text_input(key="demo_operator_key_input").set_value("wrong-key-123456")
            staff.button(key="demo_operator_unlock").click().run()
            self.assertNotIn(code, self.everything(staff))
            self.assertIn("not right", self.page(staff))
            other = self.operator_panel()                                       # another browser session: still locked
            self.assertNotIn(code, self.everything(other))
        self.assertTrue([e for e in Store().list_audit(200) if e["event_type"] == "auth.demo_panel_denied"])

    def test_the_demo_operator_panel_is_staff_side_only(self):
        a = self.app()
        self.request(a, PHONES["PT-1003"])
        code = otp.dev_last_code(PHONES["PT-1003"])
        self.env2 = mock.patch.dict(os.environ, {"ASKNONE_DEMO_OPERATOR_KEY": OPERATOR_KEY})
        self.env2.start()
        self.addCleanup(self.env2.stop)
        staff = self.operator_panel()
        staff.text_input(key="demo_operator_key_input").set_value(OPERATOR_KEY)
        staff.button(key="demo_operator_unlock").click().run()
        self.ok(staff)
        tables = " ".join(str(t.value) for t in staff.table)
        self.assertIn(code, tables)
        self.assertIn(DEMO_NOTICE, self.page(staff))
        self.assertEqual(list(staff.table[-1].value["Status"]), ["waiting"])
        self.verify(a, code)                                                    # the patient still types it into the form
        staff.run()
        self.assertEqual(list(staff.table[-1].value["Status"]), ["used"])       # the panel never offers a used code as usable
        self.open_chat(a)
        self.assertNotIn(OPERATOR_NAV, a.sidebar.radio(key="nav").options)
        a.session_state["view"] = "landing"                                     # take the nav radio off-screen, then plant
        a.run()
        a.session_state["nav"] = OPERATOR_NAV                                   # planted in the patient session
        a.session_state["demo_operator_ok"] = True
        a.session_state["view"] = "app"
        a.run()
        self.ok(a)
        self.assertNotIn(code, self.everything(a))


class Surfaces(unittest.TestCase):
    def run_app(self, env, seed=None, seed_provider=None, **state):
        from tests.auth_helpers import TEST_ISSUER
        seed_provider = seed_provider or f"oidc:{TEST_ISSUER}"
        if env.get("ASKNONE_ENV") == "production":       # the issuer whose approvals production trusts (ADR-009/010)
            env = {"ASKNONE_STAFF_OIDC_ISSUER": TEST_ISSUER, **env}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"ASKNONE_DB_PATH": os.path.join(tmp, "s.db"), **env}):
            if seed:                                    # an approved, active registry version (ADR-010)
                from tests.auth_helpers import seed_registry
                seed_registry(os.path.join(tmp, "s.db"), seed, seed_provider)
            at = AppTest.from_file(APP, default_timeout=60)
            for k, v in state.items():
                at.session_state[k] = v
            at.run()
            return at

    def test_production_with_demo_otp_refuses_to_start(self):
        at = self.run_app({"ASKNONE_ENV": "production", "ASKNONE_OTP_MODE": "demo", "ASKNONE_IDENTITY_MODE": "demo",
                           "ASKNONE_AUTH_SECRET": "s" * 40})
        self.assertFalse(at.exception)
        self.assertTrue(any("refused to start" in e.value for e in at.error))
        self.assertEqual(len(at.text_input) + len(at.chat_input) + len(at.button), 0)

    def test_production_configuration_without_providers_fails_closed(self):
        # A non-synthetic hospital configuration approved and activated in the registry by a (test) verified identity (ADR-010), so
        # the startup guard passes and the provider layer is what fails closed.
        at = self.run_app({"ASKNONE_ENV": "production", "ASKNONE_OTP_MODE": "provider", "ASKNONE_IDENTITY_MODE": "hospital",
                           "ASKNONE_AUTH_SECRET": "s" * 40},
                          seed=os.path.join(os.path.dirname(__file__), "fixtures", "hospital_b", "manifest.json"))
        self.assertFalse(at.exception)
        self.assertTrue(any("not available" in e.value for e in at.error))
        self.assertEqual([t.key for t in at.text_input], [])                    # no sign-in form
        self.assertFalse([b for b in at.button if b.key == "open_staff_console"])

    def test_production_refuses_unapproved_or_self_declared_configuration(self):
        base = {"ASKNONE_ENV": "production", "ASKNONE_OTP_MODE": "provider", "ASKNONE_IDENTITY_MODE": "hospital",
                "ASKNONE_AUTH_SECRET": "s" * 40}
        b = os.path.join(os.path.dirname(__file__), "fixtures", "hospital_b", "manifest.json")
        cases = (
            ({**base, "ASKNONE_CONFIG_SOURCE": "file", "ASKNONE_HOSPITAL_CONFIG": b}, None, "demo", "self-declared"),
            (base, None, "demo", "no hospital configuration has been approved"),               # empty registry
            (base, b, "demo", "demo staff sign-in"),                                           # approved by a demo account
            (base, b, "oidc:http://localhost:8790", "other than ASKNONE_STAFF_OIDC_ISSUER"),    # approved via a test provider
            (base, os.path.join(os.path.dirname(APP), "config", "hospitals", "demo-hospital", "manifest.json"),
             None, "prototype_record"),                                                        # synthetic data adapters
        )
        for env, seed, provider, reason in cases:
            at = self.run_app(env, seed=seed, seed_provider=provider)
            self.assertFalse(at.exception, reason)
            page = " ".join(e.value for e in at.error)
            self.assertIn("refused to start", page, reason)
            self.assertIn(reason, page)
            self.assertEqual(len(at.text_input) + len(at.chat_input), 0, reason)

    def test_patient_only_surface_has_no_staff_sections(self):
        at = self.run_app({"ASKNONE_APP_SURFACE": "patient"}, view="app", nav=STAFF_NAV)
        self.assertFalse(at.exception)
        self.assertEqual(at.sidebar.radio(key="nav").options, ["💬 Patient & family"])
        self.assertEqual(len(at.metric), 0)

    def test_staff_only_surface_never_shows_patient_views(self):
        """ADR-009: the staff deployment has no patient sign-in, landing page or patient chat, whatever the session says."""
        for state in ({}, {"view": "select"}, {"view": "landing"}, {"nav": "💬 Patient & family"}, {"auth_token": "planted"}):
            at = self.run_app({"ASKNONE_APP_SURFACE": "staff"}, **state)
            self.assertFalse(at.exception, state)
            self.assertEqual(at.session_state["view"], "app", state)
            options = at.sidebar.radio(key="nav").options
            self.assertNotIn("💬 Patient & family", options, state)
            self.assertEqual(options[0], STAFF_NAV, state)
            self.assertFalse(any("Demo sign-in codes" in o for o in options), state)
            self.assertEqual(len(at.chat_input), 0, state)
            self.assertTrue(any(h.value == "Staff sign-in" for h in at.subheader), state)
            self.assertEqual(len(at.metric), 0, state)                    # no staff data before a staff session

    def test_production_staff_surface_without_genuine_sign_in_refuses_to_serve(self):
        at = self.run_app({"ASKNONE_ENV": "production", "ASKNONE_APP_SURFACE": "staff", "ASKNONE_STAFF_AUTH": "oidc",
                           "ASKNONE_AUTH_SECRET": "s" * 40, "ASKNONE_CONFIG_SOURCE": "registry"},
                          seed=os.path.join(os.path.dirname(__file__), "fixtures", "hospital_b", "manifest.json"))
        self.assertFalse(at.exception)
        self.assertTrue(any("refused to start" in e.value for e in at.error))
        self.assertEqual(len(at.button) + len(at.text_input) + len(at.metric), 0)   # no demo fallback, no staff screens


if __name__ == "__main__":
    unittest.main()
