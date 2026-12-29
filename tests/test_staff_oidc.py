"""OIDC staff sign-in (ADR-009): configuration and startup checks, identity mapping, AskNone's policy on verified claims, the
session lifecycle, fail-closed behaviour, authorisation after login, demo/production separation, four-eyes approval and isolation.

Token signature/issuer/nonce/expiry verification is Streamlit + Authlib's job and is exercised end to end, against a real login
round trip, in tests/test_staff_oidc_flow.py. Here the claims stand for what st.user exposes after that verification.
Synthetic identities only; no network.
"""
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from asknone_hospital import config_registry as cr
from asknone_hospital.auth import settings
from asknone_hospital.auth.scope import AuthRequired, PatientScope
from asknone_hospital.staff import directory, oidc, runtime as staff_runtime
from asknone_hospital.staff.scope import StaffAuthRequired, StaffForbidden, StaffScope
from asknone_hospital.storage import Store

ROOT = Path(__file__).resolve().parents[1]
ISS = "https://idp.hospital.test.invalid"
CLIENT = "asknone-staff"
T0 = datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)
SECTION = {"redirect_uri": "https://staff.hospital.test.invalid/oauth2callback", "cookie_secret": "c" * 40, "client_id": CLIENT,
           "client_secret": "s" * 40, "server_metadata_url": f"{ISS}/.well-known/openid-configuration"}
ENV = {"ASKNONE_STAFF_AUTH": "oidc", "ASKNONE_STAFF_OIDC_ISSUER": ISS}


def directory_raw():
    """A hospital (non-demo) directory for the demo manifest, with explicit (issuer, subject) bindings."""
    raw = json.loads((ROOT / "tests/fixtures/oidc/staff_directory.json").read_text(encoding="utf-8"))
    for s in raw["staff"]:
        for ident in s.get("identities", []):
            ident["issuer"] = ISS
    return raw


def claims(sub="sub-st-012", at=T0, nonce="n-1", **extra):
    c = {"is_logged_in": True, "iss": ISS, "sub": sub, "aud": CLIENT, "iat": int(at.timestamp()), "exp": int(at.timestamp()) + 600,
         "nonce": nonce, "email": "someone@hospital.test.invalid"}
    c.update(extra)
    return c


class _World(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = T0
        self.store = Store(os.path.join(self.tmp.name, "o.db"))
        self.dir_path = Path(self.tmp.name) / "staff.json"
        self.write_directory(directory_raw())
        self.auth = self.build()

    def tearDown(self):
        self.tmp.cleanup()

    def write_directory(self, raw):
        self.dir_path.write_text(json.dumps(raw), encoding="utf-8")

    def build(self, env=None, section=None):
        auth, reason = staff_runtime.build(self.store, {**ENV, "ASKNONE_STAFF_DIRECTORY": str(self.dir_path), **(env or {})},
                                           clock=lambda: self.now, auth_section=SECTION if section is None else section)
        self.assertIsNotNone(auth, reason)
        return auth

    def sign_in(self, **kw):
        status, token, reason = self.auth.sign_in_oidc(claims(**kw))
        self.assertEqual(status, "ok", reason)
        return token

    def audit(self, event):
        out = []
        for e in self.store.list_audit(500):
            if e["event_type"] == event:
                e = dict(e)
                e["details"] = json.loads(e["details"]) if isinstance(e["details"], str) else e["details"]
                out.append(e)
        return out


# --------------------------------------------------------------------------------------------- configuration and startup
class Configuration(unittest.TestCase):
    def test_a_complete_section_is_accepted_and_every_gap_is_named(self):
        cfg, problems = oidc.validate(SECTION, ENV)
        self.assertEqual((problems, cfg.issuer, cfg.client_id, cfg.subject_claim), ([], ISS, CLIENT, "sub"))
        cases = [({k: v for k, v in SECTION.items() if k != "client_secret"}, ENV, "missing client_secret"),
                 ({**SECTION, "cookie_secret": "short"}, ENV, "cookie_secret"),
                 ({**SECTION, "redirect_uri": "https://staff.hospital.test.invalid/elsewhere"}, ENV, "/oauth2callback"),
                 ({**SECTION, "google": {"client_id": "x"}}, ENV, "exactly one provider"),
                 (SECTION, {"ASKNONE_STAFF_AUTH": "oidc"}, "ASKNONE_STAFF_OIDC_ISSUER"),
                 (SECTION, {**ENV, "ASKNONE_STAFF_OIDC_SUBJECT_CLAIM": "a b"}, "claim name"),
                 ({}, ENV, "missing")]
        for section, env, expect in cases:
            cfg, problems = oidc.validate(section, env)
            self.assertIsNone(cfg, expect)
            self.assertTrue(any(expect in p for p in problems), (expect, problems))
        self.assertNotIn("s" * 40, json.dumps(oidc.validate({**SECTION, "cookie_secret": "x"}, ENV)[1]))   # never echoes secrets

    def test_production_refuses_plain_http_loopback_and_insecure_transport(self):
        local = {**SECTION, "redirect_uri": "http://localhost:8765/oauth2callback",
                 "server_metadata_url": "http://localhost:8790/.well-known/openid-configuration"}
        self.assertEqual(oidc.validate(local, {**ENV, "ASKNONE_STAFF_OIDC_ISSUER": "http://localhost:8790"})[1], [])  # dev: fine
        _cfg, problems = oidc.validate(local, {**ENV, "ASKNONE_STAFF_OIDC_ISSUER": "http://localhost:8790"}, production=True)
        self.assertEqual(sum("not HTTPS on a real host" in p for p in problems), 3)
        _cfg, problems = oidc.validate(SECTION, {**ENV, "AUTHLIB_INSECURE_TRANSPORT": "1"}, production=True)
        self.assertTrue(any("AUTHLIB_INSECURE_TRANSPORT" in p for p in problems))
        self.assertTrue(oidc.is_loopback_or_plain("https://127.0.0.1/x") and oidc.is_loopback_or_plain("https://a.localhost"))
        self.assertFalse(oidc.is_loopback_or_plain(ISS))

    def test_unvetted_library_versions_refuse_to_run(self):
        low = {"streamlit": (1, 50, 0), "Authlib": (1, 6, 5)}
        problems = oidc.dependency_problems(version=lambda d: low[d])
        self.assertEqual(len(problems), 2)
        self.assertTrue(any("Authlib >= 1.9.11" in p for p in problems))
        self.assertTrue(any("not installed" in p for p in oidc.dependency_problems(version=lambda d: None)))
        self.assertEqual(oidc.dependency_problems(), [])                          # this environment is the vetted one
        with mock.patch.object(oidc, "dependency_problems", return_value=["Authlib too old"]):
            self.assertIn("Authlib too old", oidc.validate(SECTION, ENV)[1])

    def test_production_surfaces(self):
        prod = {"ASKNONE_ENV": "production", "ASKNONE_AUTH_SECRET": "p" * 40, "ASKNONE_CONFIG_SOURCE": "registry"}
        staff = {**prod, "ASKNONE_APP_SURFACE": "staff", **ENV}
        with mock.patch.object(oidc, "read_auth_section", return_value=SECTION):
            self.assertEqual(settings.validate_startup(staff), [])     # no SMS/identity-source settings needed on the staff surface
            self.assertTrue(any("needs ASKNONE_STAFF_AUTH=oidc" in p
                                for p in settings.validate_startup({**staff, "ASKNONE_STAFF_AUTH": "demo"})))
            patient = {**prod, "ASKNONE_OTP_MODE": "provider", "ASKNONE_IDENTITY_MODE": "hospital", **ENV}
            self.assertTrue(any("staff sign-in on the patient surface" in p for p in settings.validate_startup(patient)))
            self.assertEqual(settings.validate_startup({**patient, "ASKNONE_STAFF_AUTH": "off"}), [])
            both = {**staff, "ASKNONE_APP_SURFACE": "all", "ASKNONE_OTP_MODE": "provider", "ASKNONE_IDENTITY_MODE": "hospital"}
            self.assertTrue(any("APP_SURFACE=all" in p for p in settings.validate_startup(both)))
        with mock.patch.object(oidc, "read_auth_section", return_value={}):          # no secrets: the staff surface does not start
            self.assertTrue(any("[auth]" in p for p in settings.validate_startup(staff)))


class Building(_World):
    def test_misconfiguration_fails_closed_and_never_falls_back_to_demo(self):
        for env, section, expect in (({}, {}, "not configured"),
                                     ({"ASKNONE_STAFF_DIRECTORY": str(ROOT / "config/hospitals/demo-hospital/staff_directory.json")},
                                      None, "not the demo directory"),
                                     ({"ASKNONE_STAFF_OIDC_ISSUER": "https://other.test.invalid"}, None, "No staff account is bound")):
            auth, reason = staff_runtime.build(self.store, {**ENV, "ASKNONE_STAFF_DIRECTORY": str(self.dir_path), **env},
                                               auth_section=SECTION if section is None else section)
            self.assertIsNone(auth, expect)
            self.assertIn(expect, reason)

    def test_production_refuses_bindings_to_a_test_provider(self):
        raw = directory_raw()
        raw["staff"][0]["identities"].append({"issuer": "http://localhost:8790", "subject": "x"})
        self.write_directory(raw)
        auth, reason = staff_runtime.build(self.store, {**ENV, "ASKNONE_STAFF_DIRECTORY": str(self.dir_path), "ASKNONE_ENV": "production",
                                                        "ASKNONE_AUTH_SECRET": "p" * 40}, auth_section=SECTION)
        self.assertIsNone(auth)
        self.assertIn("loopback", reason)


# -------------------------------------------------------------------------------------------------------- identity mapping
class IdentityMapping(_World):
    def test_issuer_and_subject_map_to_exactly_one_account(self):
        token = self.sign_in()
        p = StaffScope(self.auth, self.store, token).principal
        self.assertEqual((p.staff_id, p.provider), ("ST-012", f"oidc:{ISS}"))

    def test_email_group_and_role_claims_never_grant_anything(self):
        token = self.sign_in(sub="sub-st-005", email="rahul.supervisor@hospital.test.invalid", groups=["supervisor"],
                             roles=["config_approver"], name="Harish Bhatt")
        scope = StaffScope(self.auth, self.store, token)
        self.assertEqual((scope.principal.staff_id, scope.principal.roles), ("ST-005", ("coordinator",)))
        with self.assertRaises(StaffForbidden):
            scope.ops_report()

    def test_an_unbound_identity_is_refused_and_audited_without_its_identifier(self):
        status, token, _ = self.auth.sign_in_oidc(claims(sub="sub-nobody"))
        self.assertEqual((status, token), ("unmapped", None))
        rec = self.audit("staff.oidc_rejected")[0]
        self.assertEqual(rec["details"]["idp_ref"], oidc.subject_hash(ISS, "sub-nobody"))
        self.assertNotIn("sub-nobody", json.dumps(self.store.list_audit(500)))

    def test_removing_a_binding_or_deactivating_the_account_stops_sign_in(self):
        token = self.sign_in()
        raw = directory_raw()
        for s in raw["staff"]:
            if s["staff_id"] == "ST-012":
                s["identities"] = []
            if s["staff_id"] == "ST-013":
                s["active"] = False
        self.write_directory(raw)
        self.auth = self.build()                                         # the directory is re-synced
        self.assertEqual(self.auth.sign_in_oidc(claims(nonce="n-2"))[0], "unmapped")
        self.assertEqual(self.auth.sign_in_oidc(claims(sub="sub-st-013"))[0], "inactive")
        self.assertIsNotNone(self.auth.authenticate(token))   # removing a binding stops NEW sign-ins; the account itself is active

    def test_one_identity_bound_to_two_accounts_is_refused(self):
        raw = directory_raw()
        raw["staff"][1]["identities"] = list(raw["staff"][0]["identities"])  # one person, two accounts: defeats four-eyes approval
        problems = directory.validate(raw, self.store.hospital)
        self.assertTrue(any("already bound" in p for p in problems), problems)
        raw = directory_raw()
        raw["staff"][0]["identities"] = [{"issuer": ISS, "subject": " padded "}]
        self.assertTrue(any("identities[0]" in p for p in directory.validate(raw, self.store.hospital)))

    def test_bindings_of_another_hospital_never_sign_in_here(self):
        with self.store.connect() as con:
            con.execute("UPDATE staff_identities SET hospital_id='fixture-hospital-b' WHERE subject='sub-st-013'")
        self.assertEqual(self.auth.sign_in_oidc(claims(sub="sub-st-013"))[0], "unmapped")


# ------------------------------------------------------------------------------------ AskNone's policy on verified claims
class ClaimsPolicy(_World):
    def test_each_malformed_or_foreign_login_is_refused(self):
        cases = [({"iss": "https://evil.test.invalid"}, "invalid"),
                 ({"aud": "other-client", "azp": CLIENT}, "invalid"),          # Authlib accepts this shape; AskNone does not
                 ({"sub": ""}, "invalid"), ({"sub": 42}, "invalid"), ({"nonce": ""}, "invalid"),
                 ({"iat": "yesterday"}, "invalid"), ({"iat": True}, "invalid"), ({"is_logged_in": False}, "invalid"),
                 ({"iat": int((T0 + timedelta(minutes=10)).timestamp())}, "invalid"),       # dated in the future
                 ({"iat": int((T0 - timedelta(minutes=6)).timestamp())}, "stale")]          # not fresh
        for change, expect in cases:
            c = claims()
            c.update(change)
            self.assertEqual(self.auth.sign_in_oidc(c)[0], expect, change)
        for missing in ("sub", "nonce", "iat", "iss", "aud"):
            c = claims()
            c.pop(missing)
            self.assertEqual(self.auth.sign_in_oidc(c)[0], "invalid", missing)
        self.assertEqual(self.auth.sign_in_oidc("not claims")[0], "invalid")
        self.assertEqual(self.auth.sign_in_oidc(claims(aud=["x", CLIENT]))[0], "ok")       # a list containing us is fine

    def test_a_configured_subject_claim_is_used_instead_of_sub(self):
        self.auth = self.build(env={"ASKNONE_STAFF_OIDC_SUBJECT_CLAIM": "oid"})
        self.assertEqual(self.auth.sign_in_oidc(claims(sub="ignored", oid="sub-st-012"))[0], "ok")
        self.assertEqual(self.auth.sign_in_oidc(claims(sub="sub-st-012", nonce="n-9"))[0], "invalid")   # no oid claim


# ------------------------------------------------------------------------------------------------------ session lifecycle
class Sessions(_World):
    def test_one_login_opens_at_most_one_session_even_after_sign_out(self):
        token = self.sign_in()
        self.assertEqual(self.auth.sign_in_oidc(claims())[0], "replayed")        # a reload or a second tab with the same login
        self.assertTrue(self.auth.logout(token))
        self.assertIsNone(self.auth.authenticate(token))
        self.assertEqual(self.auth.sign_in_oidc(claims())[0], "replayed")        # the old cookie cannot re-open a session
        self.assertEqual(self.auth.sign_in_oidc(claims(nonce="fresh"))[0], "ok")  # a new provider login can

    def test_concurrent_use_of_one_login_yields_one_session(self):
        results = []
        barrier = threading.Barrier(4)

        def go():
            auth = self.build()
            barrier.wait()
            results.append(auth.sign_in_oidc(claims())[0])
        threads = [threading.Thread(target=go) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), ["ok", "replayed", "replayed", "replayed"])

    def test_idle_and_absolute_limits_and_the_absolute_limit_counts_from_the_provider_login(self):
        token = self.sign_in()
        self.now = T0 + timedelta(minutes=31)
        self.assertIsNone(self.auth.authenticate(token))                          # 30-minute idle limit
        self.now = T0
        token = self.sign_in(nonce="n-2", at=T0 - timedelta(minutes=4))           # login issued 4 minutes before it reached us
        for minute in range(20, 13 * 60, 20):                                     # active every 20 minutes
            self.now = T0 + timedelta(minutes=minute)
            if self.auth.authenticate(token) is None:
                break
        self.assertLessEqual(self.now, T0 - timedelta(minutes=4) + timedelta(hours=12) + timedelta(minutes=20))
        self.assertIsNone(self.auth.authenticate(token))
        with self.store.connect() as con:                  # the cap itself: login time + 12 h, not session creation + 12 h
            row = con.execute("SELECT created_at, absolute_expires_at FROM staff_sessions WHERE staff_id='ST-012' "
                              "ORDER BY rowid DESC LIMIT 1").fetchone()   # the session just created
        self.assertEqual(datetime.fromisoformat(row[1]), T0 - timedelta(minutes=4) + timedelta(hours=12))
        self.assertEqual(datetime.fromisoformat(row[0]), T0)
        self.now = T0
        token = self.sign_in(nonce="n-3", at=T0 - timedelta(minutes=4))
        self.now = T0 + timedelta(hours=11, minutes=58)    # past login + 12 h, before creation + 12 h
        with self.store.connect() as con:                  # keep it active so only the absolute limit can apply
            con.execute("UPDATE staff_sessions SET idle_expires_at=? WHERE ended_at IS NULL",
                        ((self.now + timedelta(minutes=30)).isoformat(),))
        self.assertIsNone(self.auth.authenticate(token))

    def test_a_session_is_tied_to_the_login_that_created_it(self):
        token = self.sign_in()
        self.assertTrue(self.auth.oidc_session_matches(token, claims()))
        self.assertFalse(self.auth.oidc_session_matches(token, claims(nonce="someone-elses-login")))
        self.assertFalse(self.auth.oidc_session_matches(token, {"is_logged_in": False}))      # signed out in another tab
        self.assertTrue(self.auth.end_session(token, "identity_changed"))
        self.assertIsNone(self.auth.authenticate(token))
        with self.assertRaises(StaffAuthRequired):
            StaffScope(self.auth, self.store, token)

    def test_sign_in_and_rejections_are_audited(self):
        self.sign_in()
        self.auth.sign_in_oidc(claims())
        signed = self.audit("staff.signed_in")[0]
        self.assertEqual(signed["details"]["provider"], f"oidc:{ISS}")
        self.assertEqual(self.audit("staff.oidc_rejected")[0]["details"]["status"], "replayed")


# ---------------------------------------------------------------------------------- authorisation after an OIDC sign-in
class AuthorisationAfterLogin(_World):
    def test_role_team_and_ownership_rules_still_apply(self):
        from asknone_hospital.agent import handle_message
        conv = self.store.create_conversation("PT-1001")
        hid = handle_message(self.store, self.store.get_patient("PT-1001"), conv, "I'd like to talk to a human", now=T0)["handoff_id"]
        desk = StaffScope(self.auth, self.store, self.sign_in(sub="sub-st-005"))           # coordinator, insurance/admission desk
        ward = StaffScope(self.auth, self.store, self.sign_in(sub="sub-st-006"))           # coordinator, ward
        self.assertIn(hid, [h["id"] for h in desk.list_handoffs()])
        self.assertNotIn(hid, [h["id"] for h in ward.list_handoffs()])
        with self.assertRaises(StaffForbidden):
            ward.accept(hid)
        self.assertTrue(desk.accept(hid))
        sup = StaffScope(self.auth, self.store, self.sign_in(sub="sub-st-012"))
        with self.assertRaises(StaffForbidden):                                          # only the owner (by staff id) replies
            sup.reply(hid, "taking over")
        self.assertTrue(desk.reply(hid, "Looking into it now."))
        self.assertEqual(self.store.get_handoff(hid)["accepted_by_id"], "ST-005")


# --------------------------------------------------------------------------------------- demo / production separation
class Separation(_World):
    def test_one_time_codes_do_not_exist_in_oidc_mode(self):
        self.assertEqual(self.auth.request_code("ST-012"), "unavailable")
        self.assertEqual(self.auth.verify_code("ST-012", "123456"), ("unavailable", None))
        from asknone_hospital.staff.service import StaffAuth
        with self.assertRaises(ValueError):
            StaffAuth(self.store, [], True, None, b"k" * 32, oidc_settings=oidc.OidcSettings(ISS, CLIENT))

    def test_demo_mode_cannot_take_an_oidc_login(self):
        demo, _ = staff_runtime.build(self.store, {})
        self.assertEqual(demo.sign_in_oidc(claims())[0], "unavailable")


# ------------------------------------------------------------------------------------- four-eyes approval with OIDC
class SecondPersonApproval(_World):
    def test_two_hospital_identities_are_needed_and_production_trusts_only_the_configured_issuer(self):
        from tests.test_config_registry import demo_raw
        reg = cr.Registry(self.store)
        editor = StaffScope(self.auth, self.store, self.sign_in(sub="sub-st-014"))
        approver = StaffScope(self.auth, self.store, self.sign_in(sub="sub-st-013"))
        fp = reg.propose(editor, demo_raw(config_version="oidc-1"), "timings")["fingerprint"]
        with self.assertRaises(StaffForbidden):
            reg.approve(editor, fp, "my own change")                     # the editor has no approve permission at all
        self.assertTrue(reg.approve(approver, fp, "reviewed"))
        reg.activate(editor, fp, "go")
        with self.store.connect() as con:
            self.assertEqual({a["provider"] for a in cr.approvals(con, fp)}, {f"oidc:{ISS}"})
        _cfg, problems = cr.runtime_hospital(self.store.db_path, {"ASKNONE_ENV": "production", "ASKNONE_STAFF_OIDC_ISSUER": ISS})
        self.assertFalse(any("identity provider" in p for p in problems), problems)   # only the synthetic adapters block it
        _cfg, problems = cr.runtime_hospital(self.store.db_path, {"ASKNONE_ENV": "production",
                                                                  "ASKNONE_STAFF_OIDC_ISSUER": "https://another.test.invalid"})
        self.assertTrue(any("other than ASKNONE_STAFF_OIDC_ISSUER" in p for p in problems))

    def test_a_person_with_both_roles_cannot_approve_their_own_proposal(self):
        from tests.test_config_registry import demo_raw
        raw = directory_raw()
        for s in raw["staff"]:
            if s["staff_id"] == "ST-013":
                s["roles"] = ["config_editor", "config_approver"]
        self.write_directory(raw)
        self.auth = self.build()
        both = StaffScope(self.auth, self.store, self.sign_in(sub="sub-st-013"))
        reg = cr.Registry(self.store)
        fp = reg.propose(both, demo_raw(config_version="oidc-2"), "x")["fingerprint"]
        with self.assertRaises(cr.RegistryError):
            reg.approve(both, fp, "approving my own change")


# ------------------------------------------------------------------------------------------- patient / staff isolation
class Isolation(_World):
    def test_staff_and_patient_sessions_are_not_interchangeable(self):
        from tests.auth_helpers import auth_service
        staff_token = self.sign_in()
        patients = auth_service(self.store.db_path)
        with self.assertRaises(AuthRequired):
            PatientScope(patients, self.store, staff_token)
        patient_token = patients._issue_session("PT-1001", "patient", None)
        with self.assertRaises(StaffAuthRequired):
            StaffScope(self.auth, self.store, patient_token)


if __name__ == "__main__":
    unittest.main()
