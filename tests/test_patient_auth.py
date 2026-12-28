"""Patient authentication: OTP rules, identity resolution, delegations, sessions and the patient scope (service level).

Fabricated demo accounts and numbers only (+1 NXX 555-01XX). No SMS is sent anywhere: the demo provider keeps codes in process.
"""
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from asknone_hospital import agent, llm_client
from asknone_hospital.auth import delegations, identity, otp, runtime, settings
from asknone_hospital.auth.identity import DEMO_ACCOUNTS, DemoRegistryResolver, IdentityConfigError
from asknone_hospital.auth.otp import DemoOtpProvider, OtpConfigError, OtpDeliveryError, SmsAdapter
from asknone_hospital.auth.phone import InvalidPhone, mask_phone, normalise_phone
from asknone_hospital.auth.scope import AccessDenied, AuthRequired, PatientScope
from asknone_hospital.auth.service import MAX_ATTEMPTS, PatientAuth
from asknone_hospital.storage import Store
from tests.auth_helpers import confirm

A, B = "PT-1001", "PT-1002"
PHONE_A, PHONE_B = "+12025550101", "+12025550102"
ATTENDANT = "+12025550150"
UNKNOWN = "+12025550199"
T0 = datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc)
SECRET = b"test-secret-that-is-long-enough-for-hmac-0123456789"


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, **kw):
        self.t += timedelta(**kw)


class AuthBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "auth.db")
        self.store = Store(self.db)
        self.clock = Clock()
        otp.dev_clear()
        self.auth = self.make_auth()

    def tearDown(self):
        otp.dev_clear()
        self.tmp.cleanup()

    def make_auth(self, resolver=None, provider=None):
        return PatientAuth(self.store, provider or DemoOtpProvider(console=False), resolver or DemoRegistryResolver(self.store),
                           SECRET, clock=self.clock, idle_minutes=15, absolute_hours=8)

    def login(self, phone=PHONE_A):
        self.assertEqual(self.auth.request_code(phone).status, "sent")
        out = self.auth.verify_code(phone, otp.dev_last_code(phone))
        self.assertEqual(out.status, "ok")
        return out.token

    def wrong(self, phone):
        code = otp.dev_last_code(phone)
        return "000000" if code != "000000" else "111111"

    def audit(self, event=None):
        return [e for e in self.store.list_audit(2000) if event is None or e["event_type"] == event]


# ------------------------------------------------------------------------------------------------------------------------- OTP
class OtpRules(AuthBase):
    def test_valid_login_creates_a_session_for_the_mapped_patient(self):
        token = self.login()
        p = self.auth.authenticate(token)
        self.assertEqual((p.kind, p.patient_id), ("patient", A))
        self.assertEqual(len(self.audit("auth.signed_in")), 1)

    def test_codes_are_six_random_digits(self):
        codes = {otp.generate_code() for _ in range(300)}
        self.assertTrue(all(len(c) == 6 and c.isdigit() for c in codes))
        self.assertGreater(len(codes), 290)                         # secrets.randbelow: practically no repeats

    def test_incorrect_code_is_refused_and_counts_an_attempt(self):
        self.auth.request_code(PHONE_A)
        out = self.auth.verify_code(PHONE_A, self.wrong(PHONE_A))
        self.assertEqual((out.status, out.token, out.attempts_left), ("invalid", None, MAX_ATTEMPTS - 1))
        self.assertEqual(self.auth.verify_code(PHONE_A, "12ab56").status, "invalid")    # malformed: refused, also counted

    def test_expired_code_is_refused(self):
        self.auth.request_code(PHONE_A)
        code = otp.dev_last_code(PHONE_A)
        self.clock.advance(minutes=5, seconds=1)
        self.assertEqual(self.auth.verify_code(PHONE_A, code).status, "expired")
        self.assertEqual(self.auth.verify_code(PHONE_A, code).status, "invalid")       # and it stays dead

    def test_a_code_works_once(self):
        self.auth.request_code(PHONE_A)
        code = otp.dev_last_code(PHONE_A)
        self.assertEqual(self.auth.verify_code(PHONE_A, code).status, "ok")
        self.assertEqual(self.auth.verify_code(PHONE_A, code).status, "invalid")

    def test_five_wrong_attempts_lock_the_code_even_the_right_one_afterwards(self):
        self.auth.request_code(PHONE_A)
        right = otp.dev_last_code(PHONE_A)
        results = [self.auth.verify_code(PHONE_A, self.wrong(PHONE_A)).status for _ in range(MAX_ATTEMPTS)]
        self.assertEqual(results, ["invalid"] * (MAX_ATTEMPTS - 1) + ["locked"])
        self.assertEqual(self.auth.verify_code(PHONE_A, right).status, "invalid")

    def test_resend_cooldown_is_sixty_seconds(self):
        self.assertEqual(self.auth.request_code(PHONE_A).status, "sent")
        out = self.auth.request_code(PHONE_A)
        self.assertEqual(out.status, "cooldown")
        self.assertTrue(55 <= out.retry_after <= 61)
        self.assertEqual(otp.dev_sent_count(PHONE_A), 1)
        self.clock.advance(seconds=61)
        self.assertEqual(self.auth.request_code(PHONE_A).status, "sent")

    def test_a_new_code_invalidates_the_previous_one(self):
        self.auth.request_code(PHONE_A)
        first = otp.dev_last_code(PHONE_A)
        self.clock.advance(seconds=61)
        self.auth.request_code(PHONE_A)
        second = otp.dev_last_code(PHONE_A)
        if first != second:
            self.assertEqual(self.auth.verify_code(PHONE_A, first).status, "invalid")
        self.assertEqual(self.auth.verify_code(PHONE_A, second).status, "ok")

    def test_repeated_requests_are_rate_limited_per_hour_and_day(self):
        for _ in range(5):
            self.assertEqual(self.auth.request_code(PHONE_A).status, "sent")
            self.clock.advance(seconds=61)
        out = self.auth.request_code(PHONE_A)
        self.assertEqual(out.status, "rate_limited")
        self.assertEqual(otp.dev_sent_count(PHONE_A), 5)
        self.clock.advance(hours=1)
        for _ in range(5):
            self.assertEqual(self.auth.request_code(PHONE_A).status, "sent")
            self.clock.advance(seconds=61)
        self.clock.advance(hours=2)
        self.assertEqual(self.auth.request_code(PHONE_A).status, "rate_limited")        # 10 in a day
        self.assertTrue(self.audit("auth.otp_rate_limited"))

    def test_unknown_number_gets_the_same_answer_and_limits_but_no_code(self):
        out = self.auth.request_code(UNKNOWN)
        self.assertEqual(out.status, "sent")
        self.assertIsNone(otp.dev_last_code(UNKNOWN))
        self.assertEqual(self.auth.request_code(UNKNOWN).status, "cooldown")
        self.assertEqual(self.auth.verify_code(UNKNOWN, "123456").status, "invalid")
        self.assertEqual(self.auth.verify_code(UNKNOWN, "123456").attempts_left, MAX_ATTEMPTS - 2)   # same counters as a real one

    def test_invalid_phone_input(self):
        self.assertEqual(self.auth.request_code("not a phone").status, "invalid_phone")
        self.assertEqual(self.auth.request_code("").status, "invalid_phone")

    def test_codes_and_numbers_are_never_stored_raw(self):
        self.auth.request_code(PHONE_A)
        code = otp.dev_last_code(PHONE_A)
        self.auth.verify_code(PHONE_A, self.wrong(PHONE_A))
        self.auth.verify_code(PHONE_A, code)
        con = sqlite3.connect(self.db)
        dump = "\n".join(str(row) for t in ("otp_challenges", "auth_sessions", "audit_events")
                         for row in con.execute(f"SELECT * FROM {t}"))
        con.close()
        self.assertNotIn(code, dump)
        self.assertNotIn(PHONE_A, dump)
        self.assertNotIn(PHONE_A[2:], dump)
        self.assertIn(mask_phone(PHONE_A), dump)                     # the audit trail keeps a masked number

    def test_failed_and_successful_verifications_are_audited_without_codes(self):
        self.auth.request_code(PHONE_A)
        code = otp.dev_last_code(PHONE_A)
        self.auth.verify_code(PHONE_A, self.wrong(PHONE_A))
        self.auth.verify_code(PHONE_A, code)
        events = {e["event_type"] for e in self.audit()}
        self.assertTrue({"auth.otp_requested", "auth.otp_failed", "auth.signed_in"} <= events)
        self.assertFalse([e for e in self.audit() if code in e["details"]])

    def test_operator_panel_status_follows_the_server_side_challenge(self):
        self.auth.request_code(PHONE_A)
        first = otp.dev_last_code(PHONE_A)
        self.assertEqual(self.auth.code_status(PHONE_A, first), "waiting")
        self.clock.advance(seconds=61)
        self.auth.request_code(PHONE_A)
        second = otp.dev_last_code(PHONE_A)
        if first != second:
            self.assertEqual(self.auth.code_status(PHONE_A, first), "replaced")
        self.auth.verify_code(PHONE_A, second)
        self.assertEqual(self.auth.code_status(PHONE_A, second), "used")
        self.assertEqual(self.auth.code_status(PHONE_B, second), "unknown")

    def test_concurrent_verifications_of_one_code_let_exactly_one_win(self):
        self.auth.request_code(PHONE_A)
        code = otp.dev_last_code(PHONE_A)
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.auth.verify_code(PHONE_A, code).status)) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results).count("ok"), 1, results)


class Phones(unittest.TestCase):
    def test_e164_normalisation(self):
        self.assertEqual(normalise_phone("+91 98765-43210"), "+919876543210")
        self.assertEqual(normalise_phone("0091 9876543210"), "+919876543210")
        self.assertEqual(normalise_phone("09876543210", "91"), "+919876543210")
        self.assertEqual(normalise_phone("9876543210", "91"), "+919876543210")
        self.assertEqual(normalise_phone("(202) 555-0101", "1"), "+12025550101")
        self.assertEqual(normalise_phone("+1 202 555 0101"), PHONE_A)
        for bad in ("", "abc", "+0123456789", "12345", "+12345678901234567"):
            with self.assertRaises(InvalidPhone, msg=bad):
                normalise_phone(bad, "91")


# ------------------------------------------------------------------------------------------------------------------- identity
class Identity(AuthBase):
    def registry(self, entries):
        path = os.path.join(self.tmp.name, "ids.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "synthetic": True, "patients": entries}, fh)
        return path

    def test_preconfigured_demo_accounts_are_fabricated_and_synthetic(self):
        self.assertEqual(len(DEMO_ACCOUNTS), 8)
        for a in DEMO_ACCOUNTS:
            self.assertTrue(otp.is_fabricated_number(a["phone"]), a)
            self.assertRegex(a["patient_id"], r"^PT-10\d\d$")
            self.assertIsNotNone(self.store.get_patient(a["patient_id"]))

    def test_unknown_number_cannot_sign_in(self):
        self.assertEqual(DemoRegistryResolver(self.store).resolve(UNKNOWN).status, "none")

    def test_ambiguous_mapping_is_refused_after_the_code_with_a_support_path(self):
        path = self.registry([{"phone": PHONE_A, "patient_id": A}, {"phone": PHONE_A, "patient_id": B}])
        self.auth = self.make_auth(DemoRegistryResolver(self.store, path))
        self.auth.request_code(PHONE_A)
        out = self.auth.verify_code(PHONE_A, otp.dev_last_code(PHONE_A))
        self.assertEqual((out.status, out.token), ("ambiguous", None))
        self.assertTrue(self.audit("auth.no_account"))

    def test_inactive_account_is_refused(self):
        self.auth = self.make_auth(DemoRegistryResolver(self.store, self.registry([{"phone": PHONE_A, "patient_id": A, "status": "inactive"}])))
        self.auth.request_code(PHONE_A)
        self.assertEqual(self.auth.verify_code(PHONE_A, otp.dev_last_code(PHONE_A)).status, "inactive")

    def test_registry_refuses_real_looking_numbers_mimic_ids_and_missing_patients(self):
        for entries in ([{"phone": "+919876543210", "patient_id": A}],
                        [{"phone": PHONE_A, "patient_id": "MIMIC-P-001"}],
                        [{"phone": PHONE_A, "patient_id": "PT-ME0001"}],
                        [{"phone": PHONE_A, "patient_id": "PT-9999"}],
                        [{"phone": PHONE_A, "patient_id": A, "extra": 1}]):
            with self.assertRaises(IdentityConfigError, msg=entries):
                DemoRegistryResolver(self.store, self.registry(entries))

    def test_demo_provider_never_sends_to_a_real_looking_number(self):
        with self.assertRaises(OtpDeliveryError):
            DemoOtpProvider(console=False).send("+919876543210", "123456", 300)
        self.assertIsNone(otp.dev_last_code("+919876543210"))

    def test_demo_codes_go_to_the_operator_console_only_when_enabled(self):
        import io
        from contextlib import redirect_stderr
        buf = io.StringIO()
        with redirect_stderr(buf):
            DemoOtpProvider(console=True).send(PHONE_A, "246810", 300)
            DemoOtpProvider(console=False).send(PHONE_B, "135791", 300)
        self.assertIn("246810", buf.getvalue())
        self.assertIn("not hospital-verified", buf.getvalue())
        self.assertNotIn("135791", buf.getvalue())
        self.assertEqual([c["code"] for c in otp.demo_recent_codes() if c["phone"] == PHONE_A], ["246810"])


# ---------------------------------------------------------------------------------------------------------------- sessions
class Sessions(AuthBase):
    def test_idle_expiry(self):
        token = self.login()
        self.clock.advance(minutes=14)
        self.assertIsNotNone(self.auth.authenticate(token))          # activity extends the idle window
        self.clock.advance(minutes=14)
        self.assertIsNotNone(self.auth.authenticate(token, touch=False))
        self.clock.advance(minutes=2)
        self.assertIsNone(self.auth.authenticate(token))
        self.assertTrue(self.audit("auth.session_ended"))

    def test_polling_does_not_keep_a_session_alive(self):
        token = self.login()
        for _ in range(5):
            self.clock.advance(minutes=4)
            self.auth.authenticate(token, touch=False)
        self.assertIsNone(self.auth.authenticate(token))

    def test_absolute_expiry_even_with_activity(self):
        token = self.login()
        for _ in range(8 * 6):
            self.clock.advance(minutes=10)
            if self.auth.authenticate(token) is None:
                break
        self.assertIsNone(self.auth.authenticate(token))
        self.assertLessEqual(self.clock.t - T0, timedelta(hours=8, minutes=10))

    def test_logout_ends_the_session_for_every_later_call(self):
        token = self.login()
        scope = PatientScope(self.auth, self.store, token)
        self.assertTrue(self.auth.logout(token))
        self.assertIsNone(self.auth.authenticate(token))
        with self.assertRaises(AuthRequired):
            scope.get_patient()
        self.assertFalse(self.auth.logout(token))

    def test_forged_or_missing_tokens_get_nothing(self):
        for token in (None, "", "x" * 43, "x" * 500, 12345):
            self.assertIsNone(self.auth.authenticate(token))
            with self.assertRaises(AuthRequired):
                PatientScope(self.auth, self.store, token)

    def test_tokens_are_random_and_stored_only_as_hashes(self):
        t1, t2 = self.login(PHONE_A), self.login(PHONE_B)
        self.assertNotEqual(t1, t2)
        self.assertGreaterEqual(len(t1), 40)
        con = sqlite3.connect(self.db)
        stored = [r[0] for r in con.execute("SELECT token_hash FROM auth_sessions")]
        con.close()
        self.assertNotIn(t1, stored)
        self.assertNotIn(t2, stored)


# ----------------------------------------------------------------------------------------------------- isolation (scope)
class Isolation(AuthBase):
    def setUp(self):
        super().setUp()
        self.a = PatientScope(self.auth, self.store, self.login(PHONE_A))
        self.b = PatientScope(self.auth, self.store, self.login(PHONE_B))
        self.conv_a = self.a.conversation_to_open()
        self.a.send_message(self.conv_a, "SECRET-A I'd like to talk to a human")
        self.conv_b = self.b.conversation_to_open()

    def test_each_patient_reaches_only_their_own_record(self):
        self.assertEqual(self.a.get_patient()["id"], A)
        self.assertEqual(self.b.get_patient()["id"], B)
        self.assertNotEqual(self.conv_a, self.conv_b)

    def test_b_cannot_read_or_write_a_conversation_by_changing_the_id(self):
        for call in (lambda: self.b.list_messages(self.conv_a), lambda: self.b.get_conversation(self.conv_a),
                     lambda: self.b.get_context(self.conv_a), lambda: self.b.open_handoffs_for_conversation(self.conv_a),
                     lambda: self.b.recent_intents(self.conv_a), lambda: self.b.conversation_audit(self.conv_a),
                     lambda: self.b.send_message(self.conv_a, "let me in")):
            with self.assertRaises(AccessDenied):
                call()
        self.assertNotIn("let me in", " ".join(m["body"] for m in self.store.list_messages(self.conv_a)))
        self.assertTrue(self.audit("privacy.patient_scope_denied"))

    def test_b_cannot_reach_a_through_patient_or_handoff_ids(self):
        h = self.store.list_handoffs(patient_id=A)[0]
        for call in (lambda: self.b.get_patient(A), lambda: self.b.get_memory(A), lambda: self.b.list_handoffs(patient_id=A),
                     lambda: self.b.get_handoff(h["id"]), lambda: self.b.previous_conversation(A, ""),
                     lambda: self.b.patient_bookings(A), lambda: self.b.conversation_to_open(A), lambda: self.b.list_audit(patient_id=A)):
            with self.assertRaises(AccessDenied):
                call()
        self.assertEqual(self.b.list_handoffs(), [])                  # B's own (empty) list, never A's

    def test_the_scope_has_no_staff_or_unscoped_operations(self):
        for name in ("accept_handoff", "human_reply", "resolve_handoff", "return_to_ai", "reassign_handoff", "correct_memory",
                     "forget_memory", "list_patients", "update_patient", "store", "connect"):
            self.assertFalse(hasattr(self.b, name), name)

    def test_the_audit_view_shows_only_staff_reply_authors(self):
        self.assertEqual(self.a.list_audit(), [])                     # no staff reply yet: nothing, not the whole log

    def test_direct_service_calls_cannot_impersonate_another_patient(self):
        # The patient argument handed to the old send callback is ignored: identity comes from the session.
        out = self.b.send_message(self.conv_b, "What is my insurance status?")
        self.assertEqual(self.store.get_conversation(self.conv_b)["patient_id"], B)
        self.assertNotIn("SECRET-A", out["reply"] or "")


# ------------------------------------------------------------------------------------------------------------ delegations
class Delegations(AuthBase):
    def delegate(self, perms=("chat", "view_record"), **kw):
        return delegations.create_delegation(self.store, A, ATTENDANT, "Rohan Menon (demo)", perms, verified_by="Front desk (demo)",
                                             now=self.clock(), **kw)

    def test_attendant_without_a_delegation_cannot_sign_in(self):
        self.assertEqual(self.auth.request_code(ATTENDANT).status, "sent")      # generic answer
        self.assertIsNone(otp.dev_last_code(ATTENDANT))                          # but nothing is sent
        self.assertEqual(self.auth.verify_code(ATTENDANT, "123456").status, "invalid")

    def test_typing_the_family_contacts_name_verifies_nothing(self):
        conv = self.store.create_conversation(A)
        out = agent.handle_message(self.store, self.store.get_patient(A), conv, "What is the bill?", role="family",
                                   speaker_name="Rohan Menon")                   # the family contact on record
        self.assertEqual(out["status"], "IDENTITY_VERIFICATION")

    def test_attendant_with_a_valid_delegation_signs_in_and_sees_the_record(self):
        did = self.delegate()
        token = self.login(ATTENDANT)
        p = self.auth.authenticate(token)
        self.assertEqual((p.kind, p.patient_id, p.delegation_id, p.role), ("attendant", A, did, "family"))
        scope = PatientScope(self.auth, self.store, token)
        conv = scope.conversation_to_open()
        self.assertEqual(scope.send_message(conv, "What is my insurance status?")["status"], "IDENTITY_CHECK")     # ADR-018
        confirm(self.auth, token)
        out = scope.send_message(conv, "What is my insurance status?")
        self.assertEqual(out["status"], "INSURANCE_STATUS")
        self.assertEqual(self.store.get_conversation(conv)["speaker_name"], "Rohan Menon (demo)")   # from the delegation record

    def test_chat_only_delegation_gets_no_record_details(self):
        self.delegate(perms=("chat",))
        scope = PatientScope(self.auth, self.store, self.login(ATTENDANT))
        self.assertFalse(scope.requester_verified())
        self.assertEqual(scope.get_memory(), {})
        out = scope.send_message(scope.conversation_to_open(), "What is the bill?")
        self.assertEqual(out["status"], "IDENTITY_VERIFICATION")

    def test_revoked_delegation_ends_the_session_and_blocks_sign_in(self):
        did = self.delegate()
        token = self.login(ATTENDANT)
        scope = PatientScope(self.auth, self.store, token)
        self.assertTrue(delegations.revoke_delegation(self.store, did, "Front desk (demo)", "patient request", now=self.clock()))
        with self.assertRaises(AuthRequired):
            scope.get_patient()
        self.clock.advance(seconds=61)
        self.auth.request_code(ATTENDANT)
        self.assertIsNone(otp.dev_last_code(ATTENDANT) if otp.dev_sent_count(ATTENDANT) > 1 else None)
        self.assertEqual(otp.dev_sent_count(ATTENDANT), 1)           # no new code: the number no longer maps to anyone
        events = {e["event_type"] for e in self.audit()}
        self.assertTrue({"delegation.created", "delegation.revoked"} <= events)

    def test_expired_delegation_ends_the_session(self):
        self.delegate(expires_at=self.clock() + timedelta(minutes=10))
        token = self.login(ATTENDANT)
        self.clock.advance(minutes=11)
        self.assertIsNone(self.auth.authenticate(token))

    def test_delegations_are_validated(self):
        with self.assertRaises(ValueError):
            self.delegate(perms=("view_record",))                    # chat is required
        with self.assertRaises(ValueError):
            self.delegate(perms=("chat", "prescribe"))
        with self.assertRaises(ValueError):
            delegations.create_delegation(self.store, A, ATTENDANT, "X", ("chat",), verified_by="")

    def test_a_number_that_is_a_patient_and_an_attendant_is_ambiguous(self):
        delegations.create_delegation(self.store, B, PHONE_A, "Aditi Menon", ("chat",), verified_by="Front desk (demo)", now=self.clock())
        self.auth.request_code(PHONE_A)
        self.assertEqual(self.auth.verify_code(PHONE_A, otp.dev_last_code(PHONE_A)).status, "ambiguous")


# ------------------------------------------------------------------------------------ continuity, handoff and the model
class ChatAfterLogin(AuthBase):
    def test_a_staff_owned_conversation_is_reopened_after_login(self):
        conv = self.store.create_conversation(A)
        h = agent.handle_message(self.store, self.store.get_patient(A), conv, "I'd like to talk to a human")["handoff_id"]
        self.assertTrue(self.store.accept_handoff(h, "Demo coordinator"))            # a person is in the chat (an open request alone starts fresh)
        scope = PatientScope(self.auth, self.store, self.login())
        self.assertEqual(scope.conversation_to_open(), conv)
        self.assertFalse(scope.earlier_hidden(conv))                                                 # the signed-in patient sees it at once
        self.assertIn("talk to a human", " ".join(m["body"] for m in scope.list_messages(conv)))

    def test_human_takeover_pauses_the_ai_for_a_signed_in_patient(self):
        scope = PatientScope(self.auth, self.store, self.login())
        conv = scope.conversation_to_open()
        h = self.store.get_handoff(scope.send_message(conv, "I'd like to talk to a human")["handoff_id"])
        self.assertEqual(self.store.get_conversation(conv)["owner_mode"], "AI")            # creating never pauses
        self.assertTrue(self.store.accept_handoff(h["id"], "Demo coordinator"))
        out = scope.send_message(conv, "Any update?")
        self.assertEqual(out["status"], "HUMAN_ACTIVE")
        self.assertIsNone(out["reply"])
        urgent = scope.send_message(conv, "my chest pain is getting worse")                # emergency still answered
        self.assertIn("emergency", (urgent["reply"] or "").lower())

    def test_no_phone_code_or_token_reaches_the_model(self):
        import anthropic
        import httpx
        bodies = []

        def handler(request):
            bodies.append(request.content.decode("utf-8"))
            return httpx.Response(200, json={"id": "m", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
                                             "content": [{"type": "text", "text": "{}"}], "stop_reason": "end_turn",
                                             "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})

        def client(timeout):
            return anthropic.Anthropic(api_key="test-key-not-real", max_retries=0, timeout=timeout,
                                       http_client=httpx.Client(transport=httpx.MockTransport(handler)))

        self.auth.request_code(PHONE_A)
        code = otp.dev_last_code(PHONE_A)
        token = self.auth.verify_code(PHONE_A, code).token
        scope = PatientScope(self.auth, self.store, token)
        llm_client.reset_status()
        with mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "1"}), mock.patch.object(llm_client, "make_client", client):
            conv = scope.conversation_to_open()
            for text in ("My insurance is from my employer and I am coming from Pune", "What is my insurance status?",
                         "hmm the thing about the stuff"):
                scope.send_message(conv, text)
        self.assertTrue(bodies, "the model was never called, so this test proves nothing")
        joined = "\n".join(bodies)
        for secret in (PHONE_A, PHONE_A[2:], code, token, "MIMIC"):
            self.assertNotIn(secret, joined)


# ------------------------------------------------------------------------------------------- configuration fails closed
class Configuration(unittest.TestCase):
    # Since ADR-008 production also needs an approved hospital manifest with no synthetic adapter: the fictional test fixture.
    PROD = {"ASKNONE_ENV": "production", "ASKNONE_OTP_MODE": "provider", "ASKNONE_IDENTITY_MODE": "hospital",
            "ASKNONE_AUTH_SECRET": "p" * 40,
            "ASKNONE_HOSPITAL_CONFIG": os.path.join(os.path.dirname(__file__), "fixtures", "hospital_b", "manifest.json")}

    def test_production_refuses_demo_otp_and_demo_identities(self):
        self.assertTrue(any("ASKNONE_OTP_MODE=demo" in p for p in settings.validate_startup({**self.PROD, "ASKNONE_OTP_MODE": "demo"})))
        self.assertTrue(any("ASKNONE_OTP_MODE=demo" in p
                            for p in settings.validate_startup({**self.PROD, "ASKNONE_OTP_MODE": "development"})))
        self.assertTrue(any("RELATIVE_ID_CHECK=off" in p for p in settings.validate_startup({**self.PROD, "ASKNONE_RELATIVE_ID_CHECK": "off"})))
        self.assertTrue(any("IDENTITY_MODE=demo" in p for p in settings.validate_startup({**self.PROD, "ASKNONE_IDENTITY_MODE": "demo"})))
        self.assertTrue(any("APP_SURFACE=all" in p for p in settings.validate_startup({**self.PROD, "ASKNONE_APP_SURFACE": "all"})))
        self.assertTrue(any("OUTBOX" in p for p in settings.validate_startup({**self.PROD, "ASKNONE_DEV_OTP_OUTBOX": "x.jsonl"})))
        self.assertTrue(any("OPERATOR_KEY" in p
                            for p in settings.validate_startup({**self.PROD, "ASKNONE_DEMO_OPERATOR_KEY": "k" * 20})))

    def test_operator_key_is_demo_only_and_must_be_long_enough(self):
        self.assertEqual(settings.demo_operator_key({}), "")                                 # off by default
        self.assertEqual(settings.demo_operator_key({"ASKNONE_DEMO_OPERATOR_KEY": "short"}), "")
        self.assertEqual(settings.demo_operator_key({"ASKNONE_DEMO_OPERATOR_KEY": "k" * 12}), "k" * 12)
        self.assertEqual(settings.demo_operator_key({"ASKNONE_OTP_MODE": "provider", "ASKNONE_DEMO_OPERATOR_KEY": "k" * 20}), "")

    def test_production_needs_explicit_modes_and_a_strong_secret(self):
        problems = settings.validate_startup({"ASKNONE_ENV": "production"})
        self.assertEqual(len(problems), 3)
        self.assertTrue(settings.validate_startup({**self.PROD, "ASKNONE_AUTH_SECRET": "short"}))
        self.assertEqual(settings.validate_startup(self.PROD), [])              # a valid production configuration ...

    def test_production_without_an_sms_adapter_or_hospital_resolver_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "p.db"))
            auth, err = runtime.build(store, self.PROD)                         # ... still cannot sign anyone in
            self.assertIsNone(auth)
            self.assertIn("no approved SMS adapter", err)
            with self.assertRaises(IdentityConfigError):
                identity.load_resolver(store, self.PROD)
            with self.assertRaises(OtpConfigError):
                otp.load_provider({"ASKNONE_ENV": "production", "ASKNONE_OTP_MODE": "demo"})

    def test_unknown_values_are_refused(self):
        self.assertTrue(settings.validate_startup({"ASKNONE_OTP_MODE": "sms-please"}))
        self.assertTrue(settings.validate_startup({"ASKNONE_ENV": "staging"}))
        self.assertEqual(settings.validate_startup({}), [])                     # local demo defaults
        self.assertTrue(settings.is_demo({}))


class ProviderContract(AuthBase):
    def adapter(self, behaviour):
        class Fake(SmsAdapter):
            name = "fake"
            required_env = ("FAKE_SMS_KEY",)
            sent = []

            @classmethod
            def from_env(cls, env):
                return cls()

            def send_sms(self, phone, text):
                if behaviour == "fail":
                    raise RuntimeError("gateway down " + text)
                Fake.sent.append((phone, text))
                return "msg-1"
        return Fake

    def test_provider_mode_needs_a_registered_adapter_and_its_credentials(self):
        fake = self.adapter("ok")
        env = {"ASKNONE_OTP_MODE": "provider", "ASKNONE_SMS_PROVIDER": "fake"}
        with mock.patch.dict(otp.SMS_ADAPTERS, {"fake": fake}):
            with self.assertRaises(OtpConfigError):
                otp.load_provider(env)                                          # credentials missing
            provider = otp.load_provider({**env, "FAKE_SMS_KEY": "k"})
        self.auth = self.make_auth(provider=provider)
        self.assertEqual(self.auth.request_code(PHONE_A).status, "sent")
        self.assertEqual(len(fake.sent), 1)
        self.assertRegex(fake.sent[0][1], r"^\d{6} is your AskNone verification code")

    def test_a_failed_delivery_is_reported_and_the_code_withdrawn(self):
        from asknone_hospital.auth.otp import ProviderOtpProvider
        self.auth = self.make_auth(provider=ProviderOtpProvider(self.adapter("fail")()))
        out = self.auth.request_code(PHONE_A)
        self.assertEqual(out.status, "unavailable")                              # never "sent" when nothing was delivered
        failed = self.audit("auth.otp_delivery_failed")
        self.assertTrue(failed)
        self.assertNotIn("verification code", failed[0]["details"])              # gateway error text (with the code) is not kept


if __name__ == "__main__":
    unittest.main()
