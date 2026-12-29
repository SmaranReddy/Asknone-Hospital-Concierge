"""The mandatory security tests of the multi-tenant backend, through its HTTP API (ADR-022). Synthetic people and hospitals only.

The number in a class or test docstring is the number of the requirement in the specification.
"""
import re
import unittest
import warnings
from datetime import datetime, timedelta, timezone
from unittest import mock

from asknone_hospital.agent import handle_message
from asknone_hospital.tenancy import permissions

from tests import tenancy_helpers as th
from tests.test_tenancy_isolation import in_threads

V1 = "/api/v1"
ADMIN = "hospital_super_admin"


@th.needs_postgres
class Api(unittest.TestCase):
    """Two active hospitals with staff of every template, and a platform administrator, all signed in through the real one-time codes."""

    @classmethod
    def setUpClass(cls):
        warnings.simplefilter("ignore")
        from fastapi.testclient import TestClient
        from asknone_hospital.tenancy.api import create_app
        from asknone_hospital.tenancy.db import PgStore
        cls.db, cls.ident = th.db(), th.service()
        cls.http = TestClient(create_app(cls.db, cls.ident), raise_server_exceptions=True)
        cls.a, cls.b = th.new_hospital("a"), th.new_hospital("b")
        cls.store = {h: PgStore(cls.db, h) for h in (cls.a, cls.b)}
        cls.tag = cls.a[-8:]
        cls.staff, cls.token = {}, {}
        for h in (cls.a, cls.b):
            for key in permissions.TEMPLATES:
                login = f"{key}@{h}.example"
                cls.staff[h, key] = th.employ(h, login, key, teams=("Patient relations",) if key != ADMIN else ())
                cls.token[h, key] = th.sign_in(cls.ident, login, h)
        cls.root_login = f"root-{cls.tag}@asknone.example"
        cls.root_id = th.user(cls.root_login, "platform")
        cls.root = th.sign_in(cls.ident, cls.root_login, kind="platform")

    def call(self, token, method, path, expect_=200, **body):
        r = self.http.request(method, V1 + path, headers={"Authorization": f"Bearer {token}"} if token else {}, json=body or None)
        self.assertEqual(r.status_code, expect_, f"{method} {path}: {r.text[:300]}")
        return r.json() if "json" in r.headers.get("content-type", "") else r.text

    def as_(self, key, hospital=None):
        return self.token[hospital or self.a, key]

    def request_for(self, hospital, patient="PT-1001", team="Patient relations"):
        store = self.store[hospital]
        conv = store.create_conversation(patient)
        hid = handle_message(store, store.get_patient(patient), conv, "I'd like to talk to a human")["handoff_id"]
        store.reassign_handoff(hid, team, "test", "")
        return hid

    def newcomer(self, hospital, template=None, **kw):
        login = f"n{datetime.now().timestamp():.6f}@{hospital}.example"
        staff_id = th.employ(hospital, login, template, **kw)
        return staff_id, th.sign_in(self.ident, login, hospital), login

    def role_id(self, hospital, key):
        return next(r["id"] for r in self.call(self.as_(ADMIN, hospital), "GET", "/hospital/roles") if r["template"] == key)


def _paths(app):
    return [(m, r.path) for r in app.routes if hasattr(r, "methods") and r.path.startswith(V1) for m in sorted(r.methods - {"HEAD"})]


class CrossTenant(Api):
    """1, 2, 3, 4: nothing of hospital B is reachable from a session in hospital A, whatever is put in the request."""

    def test_every_route_needs_the_right_kind_of_session(self):
        open_ = {f"{V1}{door}/auth/{x}" for door in ("", "/platform") for x in ("code", "verify", "sso", "sso/preview")} | {f"{V1}/auth/methods"}
        open_ |= {f"{V1}/h/{{hospital}}/{x}" for x in ("site", "doctors", "slots", "ask")}      # the hospital's public website: no patient (ADR-024)
        checked = 0
        for method, path in _paths(self.http.app):
            if path in open_ or path.endswith(("/patient/auth/code", "/patient/auth/verify")):
                continue
            url = path.replace("{hospital}", self.a).replace("{kind}", "sites").replace("{decision}", "approve")
            url = re.sub(r"\{(content_id|shift_id|rx_id)\}", "1", url)
            url = re.sub(r"\{\w+\}", "X", url)
            wrong = self.as_("doctor") if "/platform/" in path else self.root         # platform door with a staff token, and the reverse
            for name, token in (("none", None), ("invented", "x" * 43), ("wrong kind", wrong)):
                with self.subTest(route=f"{method} {path}", token=name):
                    r = self.http.request(method, url, headers={"Authorization": f"Bearer {token}"} if token else {},
                                          json={"hospital_id": self.a} if path.endswith("/me/hospital") else {})
                    if path.endswith("/auth/logout") and r.status_code == 200:
                        self.assertFalse(r.json()["ok"])       # nothing ended: that token is not a session of this door
                    else:
                        self.assertIn(r.status_code, (401, 403) if token else (401,), r.text[:200])
                    checked += 1
        self.assertGreater(checked, 150)

    def test_reads_of_another_hospitals_objects(self):
        """1: requests, patients and everything below them. The answer never differs from that for an object that does not exist."""
        theirs = self.request_for(self.b)
        only_b = self.call(self.as_("receptionist", self.b), "POST", "/patients", 201, name="Only In B (synthetic)")["id"]
        for key in ("doctor", "department_supervisor", ADMIN):
            t = self.as_(key)
            for ref, missing, path in ((theirs, "HN-FFFFFFFF", "/requests/{}"), (theirs, "HN-FFFFFFFF", "/requests/{}/audit"),
                                       (only_b, "PT-999999", "/patients/{}"), (only_b, "PT-999999", "/patients/{}/requests"),
                                       (only_b, "PT-999999", "/patients/{}/prescriptions"), (only_b, "PT-999999", "/patients/{}/clinical-history")):
                with self.subTest(role=key, path=path):
                    r, m = (self.http.get(V1 + path.format(x), headers={"Authorization": f"Bearer {t}"}) for x in (ref, missing))
                    self.assertIn(r.status_code, (403, 404))
                    self.assertEqual((r.status_code, r.text), (m.status_code, m.text))
        listed = self.call(self.as_("department_supervisor"), "GET", "/requests")
        self.assertNotIn(theirs, [h["id"] for h in listed])
        self.assertNotIn("Only In B", str(self.call(self.as_("department_supervisor"), "GET", "/patients")))

    def test_writes_to_another_hospitals_objects(self):
        """2: act, edit, delete, export."""
        theirs, store = self.request_for(self.b), self.store[self.b]
        before = th.dump(store)
        sup, doc, adm = self.as_("department_supervisor"), self.as_("doctor"), self.as_(ADMIN)
        site_b = self.call(self.as_(ADMIN, self.b), "GET", "/hospital/structure")["sites"][0]["id"]
        role_b, emp_b = self.role_id(self.b, "nurse"), self.staff[self.b, "nurse"]
        for token, method, path, body in (
                (sup, "POST", f"/requests/{theirs}/accept", {}), (sup, "POST", f"/requests/{theirs}/reply", {"text": "hello"}),
                (sup, "POST", f"/requests/{theirs}/resolve", {"note": "x"}), (sup, "POST", f"/requests/{theirs}/return", {"note": "x"}),
                (sup, "POST", f"/requests/{theirs}/reassign", {"team": "Billing"}),
                (sup, "PUT", "/patients/PT-1001/placement", {"site_id": site_b}),
                (sup, "PUT", f"/patients/PT-1001/care-team/{emp_b}", {"relationship": "x"}),
                (sup, "POST", "/hospital/roster", {"staff_id": emp_b, "team": "Billing", "starts": "2026-12-28T08:00:00+00:00", "ends": "2026-12-28T16:00:00+00:00"}),
                (adm, "PUT", f"/hospital/employees/{emp_b}/roles", {"role_ids": []}), (adm, "POST", f"/hospital/employees/{emp_b}/deactivate", {"reason": "x"}),
                (adm, "POST", f"/hospital/employees/{emp_b}/reactivate", {}), (adm, "PUT", f"/hospital/employees/{emp_b}/placements", {"placements": []}),
                (adm, "PATCH", f"/hospital/roles/{role_b}", {"permissions": []}), (adm, "DELETE", f"/hospital/roles/{role_b}", {}),
                (adm, "PUT", f"/hospital/employees/{self.staff[self.a, 'nurse']}/roles", {"role_ids": [role_b]}),
                (adm, "PATCH", f"/hospital/structure/sites/{site_b}", {"name": "x"}), (adm, "POST", "/hospital/structure/departments", {"name": "x", "parent_id": site_b})):
            with self.subTest(f"{method} {path}"):
                r = self.http.request(method, V1 + path, headers={"Authorization": f"Bearer {token}"}, json=body or None)
                self.assertIn(r.status_code, (403, 404, 409, 422), r.text[:200])
                self.assertIsInstance(r.json()["detail"], str, "refused by the body check: the handler was never reached")
        self.assertEqual(before, th.dump(store))           # not one value of hospital B changed
        for h, mark in ((self.a, "marker.in_a"), (self.b, "marker.in_b")):
            self.store[h].audit(None, None, None, f"only {mark}", mark, {})
        for h, mine, foreign in ((self.a, "marker.in_a", "marker.in_b"), (self.b, "marker.in_b", "marker.in_a")):
            exported = self.call(self.as_(ADMIN, h), "GET", "/hospital/audit/export")
            self.assertIn(mine, exported)
            self.assertNotIn(foreign, exported)

    def test_a_submitted_hospital_id_never_selects_the_hospital(self):
        """3: header, query, cookie and body."""
        t = self.as_("department_supervisor")
        mine = self.call(t, "GET", "/me")
        for name in ("hospital", "hospital_id", "tenant", "tenant_id"):
            r = self.http.get(f"{V1}/me?{name}={self.b}", headers={"Authorization": f"Bearer {t}", "X-Tenant-Id": self.b, "X-Hospital-Id": self.b,
                                                                   "X-Forwarded-Host": f"{self.b}.example", "Cookie": f"{name}={self.b}"})
            self.assertEqual(r.json(), mine)
            self.call(self.as_("receptionist"), "POST", "/patients", 422, name="X (synthetic)", **{name: self.b})
        self.call(t, "POST", "/me/hospital", 403, hospital_id=self.b)
        self.assertEqual(self.call(t, "GET", "/me")["hospital_id"], self.a)

    def test_a_hospital_administrator_sees_and_manages_only_their_own_hospital(self):
        """4"""
        text = str([self.call(self.as_(ADMIN), "GET", p) for p in ("/hospital/employees", "/hospital/roles", "/hospital/structure", "/hospital/audit",
                                                                  "/hospital/config/versions", "/hospital/elevations", "/hospital/dashboard", "/hospital/insights")])
        self.assertIn(self.staff[self.a, "nurse"], text)
        for key in permissions.TEMPLATES:
            self.assertNotIn(self.staff[self.b, key], text)
        their_config = self.call(self.as_(ADMIN, self.b), "GET", "/hospital/config/versions")[0]["fingerprint"]
        self.call(self.as_(ADMIN), "GET", f"/hospital/config/versions/{their_config}", 404)
        r = self.http.post(f"{V1}/hospital/config/versions/{their_config}/activate", headers={"Authorization": f"Bearer {self.as_(ADMIN)}"}, json={"note": "x"})
        self.assertIn(r.status_code, (403, 404, 409, 422))
        for path in ("/platform/hospitals", f"/platform/hospitals/{self.a}", f"/platform/hospitals/{self.b}", "/platform/audit"):
            self.call(self.as_(ADMIN), "GET", path, 401)

    def test_a_patient_session_of_one_hospital_is_nobody_at_another(self):
        """The hospital in the patient door's path is a hint: the session row must exist in that hospital."""
        from asknone_hospital.auth import runtime
        auth, err = runtime.build(self.store[self.a])
        self.assertIsNotNone(auth, err)
        token = auth._issue_session("PT-1001", "patient", None)
        self.assertEqual(self.call(token, "GET", f"/h/{self.a}/patient/me")["id"], "PT-1001")
        conv = self.call(token, "POST", f"/h/{self.a}/patient/conversations", 201)["id"]
        self.assertGreater(len(self.call(token, "POST", f"/h/{self.a}/patient/conversations/{conv}/messages", 201, text="When is my appointment?")), 1)
        for path in ("me", f"conversations/{conv}/messages"):
            self.call(token, "GET", f"/h/{self.b}/patient/{path}", 401)
        self.call(token, "GET", "/patients", 401)          # and no staff session either
        self.call(self.as_("doctor"), "GET", f"/h/{self.a}/patient/me", 401)
        self.call(token, "GET", "/h/no-such-hospital/patient/me", 403)
        self.assertNotIn(conv, th.dump(self.store[self.b]))


class PlatformAdministration(Api):
    """5, 6"""

    def test_onboarding_a_hospital_from_nothing_to_its_first_patient(self):
        """5, and the completion criterion: create, first administrator, own role, employee, patient; no code or file for this hospital."""
        hid, login = f"new-{self.tag}", f"admin-{self.tag}@new.example"
        made = self.call(self.root, "POST", "/platform/hospitals", 201, id=hid, name="New Hospital (synthetic)")
        self.assertEqual((made["status"], made["active_employees"]), ("ONBOARDING", 0))
        self.call(self.root, "POST", "/platform/hospitals", 409, id=hid, name="Again (synthetic)")
        self.call(self.root, "POST", f"/platform/hospitals/{hid}/status", 409, status="ACTIVE", reason="no administrator yet")
        self.call(self.root, "POST", f"/platform/hospitals/{hid}/first-admin", 201, login=login, display_name="First Admin (demo)")
        admin = th.sign_in(self.ident, login, hid)
        self.call(self.root, "POST", f"/platform/hospitals/{hid}/first-admin", 409, login="second@new.example", display_name="Second (demo)")
        self.call(self.root, "POST", f"/platform/hospitals/{hid}/status", status="ACTIVE", reason="ready")
        site = self.call(admin, "GET", "/hospital/structure")["sites"][0]["id"]
        dept = self.call(admin, "POST", "/hospital/structure/departments", 201, name="Cardiology", parent_id=site, team="Patient relations")["id"]
        other = self.call(admin, "POST", "/hospital/structure/departments", 201, name="Cardiology 2", parent_id=site)["id"]
        self.assertIn("already used", str(self.call(admin, "PATCH", f"/hospital/structure/departments/{other}", 409, name="Cardiology")))
        self.call(admin, "PATCH", f"/hospital/structure/departments/{other}", name="Cardiology 2", active=False)      # its own name is no conflict
        ward = self.call(admin, "POST", "/hospital/structure/wards", 201, name="Ward 3", parent_id=dept)["id"]
        role = self.call(admin, "POST", "/hospital/roles", 201, name="Front desk lead", permissions=["patient.register", "patient.view_assigned", "patient.place"])["id"]
        clerk_login = f"clerk-{self.tag}@new.example"
        self.call(admin, "POST", "/hospital/employees", 201, login=clerk_login, display_name="Clerk (demo)", role_ids=[role],
                  placements=[{"site_id": site, "department_id": dept, "ward_id": ward}])
        clerk = th.sign_in(self.ident, clerk_login, hid)
        self.call(clerk, "POST", "/patients", 403, name="Too early (synthetic)")            # patient access was requested by one person only
        self.call(admin, "GET", "/hospital/employees")
        th.approve(hid, self.call(clerk, "GET", "/me")["staff_id"])                         # the approval itself: test_tenancy_access
        pid = self.call(clerk, "POST", "/patients", 201, name="First Patient (synthetic)")["id"]
        self.call(clerk, "PUT", f"/patients/{pid}/placement", site_id=site, department_id=dept, ward_id=ward)
        self.call(admin, "GET", f"/patients/{pid}", 403)    # administrators do not get records
        from asknone_hospital.auth.identity import DEMO_ACCOUNTS
        self.assertNotIn(pid, {x["patient_id"] for x in DEMO_ACCOUNTS})          # a public demo phone number must never open a new hospital's patient
        self.call(None, "POST", f"/h/{hid}/patient/auth/code", 403, phone=DEMO_ACCOUNTS[0]["phone"])
        events = {e["event_type"] for e in self.call(self.root, "GET", "/platform/audit")}
        self.assertLessEqual({"hospital.created", "hospital.first_admin_invited", "hospital.active"}, events)

        self.call(self.root, "POST", f"/platform/hospitals/{hid}/status", status="SUSPENDED", reason="contract")
        for t in (admin, clerk):
            self.call(t, "GET", "/me", 401)                # at once
        self.call(self.root, "POST", f"/platform/hospitals/{hid}/status", status="ACTIVE", reason="settled")
        self.call(self.root, "PATCH", f"/platform/hospitals/{hid}", name="Renamed (synthetic)")
        self.call(self.root, "POST", f"/platform/hospitals/{hid}/status", status="DEACTIVATED", reason="closed")
        self.call(self.root, "POST", f"/platform/hospitals/{hid}/status", 409, status="ACTIVE", reason="reopen")

    def test_no_patient_record_without_an_elevation(self):
        """6: through the API, through the service and in the database."""
        for path in ("/me", "/patients", "/patients/PT-1001", "/requests", "/hospital/employees", "/hospital/audit", "/hospital/insights"):
            self.call(self.root, "GET", path, 401)
        self.call(self.root, "POST", "/me/hospital", 401, hospital_id=self.a)
        meta = self.call(self.root, "GET", f"/platform/hospitals/{self.a}")
        self.assertEqual({k for k in meta if "patient" in k}, set())
        import psycopg
        with self.assertRaises(psycopg.errors.CheckViolation), self.db.tenant(self.a, write=True) as con:
            con._con.execute("INSERT INTO asknone.memberships(staff_id,user_id,user_kind,display_name,created_by,created_at,updated_at) "
                             "VALUES('ST-ROOT',%s,'platform','x','x','x','x')", (self.root_id,))
        self.call(self.as_(ADMIN), "POST", "/hospital/employees", 409, login=self.root_login, display_name="Root (demo)")

    def test_elevation_is_explicit_approved_limited_revocable_and_audited(self):
        """6, the exceptional path"""
        ask = {"hospital_id": self.a, "patient_id": "PT-1002", "reason": "Family reports a wrong estimate", "minutes": 10}
        sso, adm_login, root_login = th.sso_service(), f"elev-adm-{self.tag}@x.example", f"elev-root-{self.tag}@asknone.example"
        th.employ(self.a, adm_login, ADMIN)
        th.user(root_login, "platform")
        admin = th.verified(sso, adm_login, "P-elev-adm", self.a)                            # two people, each proved by single sign-on
        self.root = th.verified(sso, root_login, "P-elev-root", kind="platform")
        self.call(self.root, "POST", "/platform/elevations", 422, **{**ask, "reason": "short"})
        self.call(self.root, "POST", "/platform/elevations", 422, **{**ask, "minutes": 5000})
        e = self.call(self.root, "POST", "/platform/elevations", 201, **ask)["id"]
        read = f"/platform/elevations/{e}/patient"
        self.call(self.root, "GET", read, 403)             # not approved yet
        self.call(self.as_(ADMIN, self.b), "POST", f"/hospital/elevations/{e}/approve", 404)
        self.call(self.as_("department_supervisor"), "POST", f"/hospital/elevations/{e}/approve", 403)
        self.call(self.as_(ADMIN), "POST", f"/hospital/elevations/{e}/approve", 403)         # an administrator whose sign-in proves no person
        self.call(admin, "POST", f"/hospital/elevations/{e}/approve")
        self.assertEqual(self.call(self.root, "GET", read)["id"], "PT-1002")
        other_login = f"other-{self.tag}@asknone.example"
        th.user(other_login, "platform")
        self.call(th.sign_in(self.ident, other_login, kind="platform"), "GET", read, 403)          # only the person who asked
        self.call(self.root, "GET", "/patients/PT-1002", 401)                                       # nothing else opened
        late = datetime.now(timezone.utc) + timedelta(minutes=11)
        with mock.patch.object(self.ident, "now", lambda: late):
            self.call(self.root, "GET", read, 403)
        self.call(admin, "POST", f"/hospital/elevations/{e}/revoke")
        self.call(self.root, "GET", read, 403)
        with self.store[self.a].connect(False) as con:
            log = [r["event_type"] for r in con.execute("SELECT event_type FROM audit_events WHERE event_type LIKE 'elevation%'").fetchall()]
        self.assertEqual(log.count("elevation.viewed_patient"), 1)
        platform = [x["event_type"] for x in self.call(self.root, "GET", "/platform/audit") if e in str(x["details"])]
        self.assertEqual((platform.count("elevation.read"), platform.count("elevation.denied")), (1, 4))

    def test_platform_settings_apply_within_their_limits(self):
        self.call(self.root, "PUT", "/platform/settings/staff_idle_minutes", 422, value=100000)
        self.call(self.root, "PUT", "/platform/settings/no_such", 404, value=1)
        self.assertEqual(self.call(self.root, "PUT", "/platform/settings/elevation_max_minutes", value=60)["elevation_max_minutes"]["value"], 60)


class Memberships(Api):
    """7, 10: one person, several hospitals; and the end of access."""

    def test_only_the_active_membership_counts(self):
        """7"""
        login = f"two-{self.tag}@people.example"
        th.employ(self.a, login, "doctor")
        in_b = th.employ(self.b, login, "receptionist")
        self.assertEqual(self.ident.request_code(login), "sent")
        from asknone_hospital.staff.service import dev_last_code
        got = self.call(None, "POST", "/auth/verify", login=login, code=dev_last_code(login))
        self.assertIsNone(got["hospital_id"])               # two hospitals: the person chooses
        self.assertEqual({h["hospital_id"] for h in got["hospitals"]}, {self.a, self.b})
        self.call(got["token"], "GET", "/patients", 403)
        a = self.call(got["token"], "POST", "/me/hospital", hospital_id=self.a)["token"]
        self.call(got["token"], "GET", "/me", 401)
        self.assertIn("clinical.view", self.call(a, "GET", "/me")["permissions"])
        self.call(a, "POST", "/patients", 403, name="X (synthetic)")
        b = self.call(a, "POST", "/me/hospital", hospital_id=self.b)["token"]
        me = self.call(b, "GET", "/me")
        self.assertEqual((me["staff_id"], "clinical.view" in me["permissions"], "patient.register" in me["permissions"]), (in_b, False, True))
        self.call(a, "GET", "/me", 401)                    # the old token is dead: nothing keeps running with A's rights
        self.call(b, "GET", "/hospital/roles", 403)

    def test_switching_while_requests_run_never_mixes_the_two(self):
        """7, concurrent: every answer belongs wholly to one membership, or the token is refused."""
        login = f"race-{self.tag}@people.example"
        ids = {th.employ(self.a, login, "doctor"): self.a, th.employ(self.b, login, "receptionist"): self.b}
        token, rights = th.sign_in(self.ident, login, self.a), {self.a: "doctor", self.b: "receptionist"}

        def read(t):
            r = self.http.get(f"{V1}/me", headers={"Authorization": f"Bearer {t}"})
            return r.json() if r.status_code == 200 else r.status_code
        for i in range(6):
            to = (self.b, self.a)[i % 2]
            old = token
            out = in_threads(*[lambda: read(old)] * 4, lambda: self.ident.enter(old, to))
            self.assertEqual([e for _r, e in out if e], [])
            token = out[-1][0]
            for r, _e in out[:4]:
                if r != 401:
                    self.assertEqual(r["hospital_id"], ids[r["staff_id"]])
                    self.assertEqual(set(r["permissions"]), permissions.TEMPLATES[rights[r["hospital_id"]]][2])
                    self.assertNotEqual(r["hospital_id"], to)
        out = in_threads(*[lambda: self.ident.enter(token, self.a)] * 3)
        self.assertEqual(sum(1 for r, _e in out if r), 1)  # one token is exchanged once

    def test_a_deactivated_employee_loses_access_at_once(self):
        """10: with a live session and a conversation in hand; the family goes back to the team."""
        staff_id, token, login = self.newcomer(self.a, "nurse", teams=("Patient relations",))
        hid = self.request_for(self.a, "PT-1003")
        self.call(token, "POST", f"/requests/{hid}/accept")
        self.call(token, "POST", f"/requests/{hid}/reply", text="I am here.")
        out = self.call(self.as_(ADMIN), "POST", f"/hospital/employees/{staff_id}/deactivate", reason="left")
        self.assertEqual(out["requests_returned_to_team"], [hid])
        for method, path, body in (("GET", "/me", {}), ("GET", f"/requests/{hid}", {}), ("POST", f"/requests/{hid}/reply", {"text": "still here"})):
            self.call(token, method, path, 401, **body)
        h = self.store[self.a].get_handoff(hid)
        self.assertEqual((h["status"], h["accepted_by_id"]), ("PENDING", None))
        self.assertIsNone(self.ident.enter(th.sign_in(self.ident, login), self.a)) if self.ident.request_code(login) == "sent" else None
        self.assertEqual(self.ident.hospitals_of(th.user(login)), [])
        self.call(self.as_(ADMIN), "POST", f"/hospital/employees/{staff_id}/reactivate")
        self.call(token, "GET", "/me", 401)                # an old token never comes back to life


class RolesAndPermissions(Api):
    """8, 9 and the templates."""

    def test_a_custom_role_and_every_change_to_it_count_from_the_next_request(self):
        """8: rows only, no code, no new sign-in"""
        adm = self.as_(ADMIN)
        role = self.call(adm, "POST", "/hospital/roles", 201, name=f"Analyst {self.tag}", permissions=[])["id"]
        staff_id, token, _ = self.newcomer(self.a, teams=("Billing",))
        self.call(token, "GET", "/hospital/insights", 403)
        self.call(adm, "PUT", f"/hospital/employees/{staff_id}/roles", role_ids=[role])
        self.call(token, "GET", "/hospital/insights", 403)
        self.call(adm, "PATCH", f"/hospital/roles/{role}", permissions=["ops.view"])
        self.call(token, "GET", "/hospital/insights")
        self.call(token, "GET", "/hospital/audit", 403)
        self.call(adm, "PATCH", f"/hospital/roles/{role}", permissions=["audit.view"])
        self.call(token, "GET", "/hospital/insights", 403)
        self.call(token, "GET", "/hospital/audit")
        self.call(adm, "PATCH", f"/hospital/roles/{role}", on_duty_only=True)          # an attribute: only during a shift
        self.call(token, "GET", "/hospital/audit", 403)
        now = datetime.now(timezone.utc)
        self.call(adm, "POST", "/hospital/roster", 201, staff_id=staff_id, team="Billing", starts=(now - timedelta(hours=1)).isoformat(), ends=(now + timedelta(hours=1)).isoformat())
        self.call(token, "GET", "/hospital/audit")
        self.call(adm, "PATCH", f"/hospital/roles/{role}", 422, permissions=["patient.view_all_hospitals"])
        self.call(adm, "DELETE", f"/hospital/roles/{role}", 409)
        self.call(adm, "PUT", f"/hospital/employees/{staff_id}/roles", role_ids=[])
        self.call(adm, "DELETE", f"/hospital/roles/{role}")

    def test_nobody_can_raise_their_own_permissions(self):
        """9"""
        adm, me = self.as_(ADMIN), self.staff[self.a, ADMIN]
        admin_role = self.role_id(self.a, ADMIN)
        doctor_role = self.role_id(self.a, "doctor")
        for method, path, body in (("PUT", f"/hospital/employees/{me}/roles", {"role_ids": [admin_role, doctor_role]}),
                                   ("PUT", f"/hospital/employees/{me}/placements", {"placements": []}),
                                   ("PATCH", f"/hospital/roles/{admin_role}", {"permissions": ["patient.view_all", "staff.manage", "roles.manage"]})):
            self.call(adm, method, path, 403, **body)
        for key in permissions.TEMPLATES:
            if key == ADMIN:
                continue
            t, own = self.as_(key), self.staff[self.a, key]
            for method, path, body in (("PUT", f"/hospital/employees/{own}/roles", {"role_ids": [admin_role]}), ("POST", "/hospital/roles", {"name": "x", "permissions": ["roles.manage"]}),
                                       ("PATCH", f"/hospital/roles/{self.role_id(self.a, key)}", {"permissions": ["roles.manage"]}),
                                       ("POST", "/hospital/employees", {"login": "x@x.example", "display_name": "x", "role_ids": [admin_role]})):
                with self.subTest(role=key, path=path):
                    self.call(t, method, path, 403, **body)
        # staff.manage alone cannot hand out, or take away, administrative rights
        clerk_role = self.call(adm, "POST", "/hospital/roles", 201, name=f"HR {self.tag}", permissions=["staff.manage"])["id"]
        _id, hr, _login = self.newcomer(self.a, role_id=clerk_role)
        nurse = self.staff[self.a, "nurse"]
        self.call(hr, "PUT", f"/hospital/employees/{nurse}/roles", 403, role_ids=[admin_role])
        self.call(hr, "POST", "/hospital/employees", 403, login=f"y{self.tag}@x.example", display_name="Y (demo)", role_ids=[admin_role])
        self.call(hr, "POST", f"/hospital/employees/{me}/deactivate", 403, reason="takeover")
        self.assertEqual(self.call(self.as_("nurse"), "GET", "/me")["roles"], ["Nurse"])

    def test_the_last_administrator_cannot_be_removed(self):
        second, token, _ = self.newcomer(self.b, ADMIN)
        first = self.staff[self.b, ADMIN]
        out = in_threads(lambda: self.http.post(f"{V1}/hospital/employees/{first}/deactivate", headers={"Authorization": f"Bearer {token}"}, json={"reason": "x"}).status_code,
                         lambda: self.http.post(f"{V1}/hospital/employees/{second}/deactivate", headers={"Authorization": f"Bearer {self.as_(ADMIN, self.b)}"}, json={"reason": "x"}).status_code)
        self.assertEqual(sorted(r for r, _e in out)[0], 200)
        self.assertNotEqual(sorted(r for r, _e in out)[1], 200)       # both at once must not leave the hospital without one
        with self.store[self.b].connect() as con:                    # put the shared fixture back
            con.execute("UPDATE memberships SET status='ACTIVE' WHERE staff_id=?", (first,))
        type(self).token[self.b, ADMIN] = self.ident.enter(self._fresh(f"{ADMIN}@{self.b}.example"), self.b)

    def _fresh(self, login):
        with self.ident.db.control() as con:
            uid = con.execute("SELECT id FROM asknone.users WHERE login=%s", (login,)).fetchone()["id"]
            return self.ident._issue(con, uid, "staff")

    def test_template_roles_see_what_they_should_and_nothing_more(self):
        """Doctor without administration; receptionist without clinical, admission or bill details; administrator without records."""
        hid = self.request_for(self.a, "PT-1005")
        store = self.store[self.a]
        store.update_patient("PT-1005", running_bill_inr=123456, last_doctor_update="SECRET-CLINICAL")
        conv = store.get_handoff(hid)["conversation_id"]
        with store.connect() as con:                       # a summary written while the bill was on record
            con.execute("UPDATE handoffs SET summary=?, records_json=? WHERE id=?",
                        ("HANDOFF SUMMARY\nRecords on file: insurance: SECRET-COVER | running bill ₹123,456\nend", '{"running_bill_inr": 123456}', hid))
        hidden = {"receptionist": ("SECRET-CLINICAL", "SECRET-COVER", "123456", "123,456"), "nurse": ("SECRET-COVER", "123456", "123,456"),
                  "doctor": ("SECRET-COVER", "123456"), "billing": ("SECRET-CLINICAL",)}
        for key, words in hidden.items():
            t = self.as_(key)
            seen = str([self.call(t, "GET", f"/patients/PT-1005"), self.call(t, "GET", f"/requests/{hid}"), self.call(t, "GET", "/patients"),
                        self.call(t, "GET", "/requests"), self.call(t, "GET", "/patients/PT-1005/requests")])
            for w in words:
                with self.subTest(role=key, word=w):
                    self.assertNotIn(w, seen)
        self.assertIn("SECRET-COVER", self.call(self.as_("billing"), "GET", f"/requests/{hid}")["summary"])
        for key, paths in {"receptionist": ("/patients/PT-1005/clinical-history", "/patients/PT-1005/prescriptions", "/clinical-drafts", "/hospital/employees", "/hospital/audit"),
                           "doctor": ("/hospital/employees", "/hospital/roles", "/hospital/audit", "/hospital/config/versions", "/hospital/insights"),
                           ADMIN: ("/patients/PT-1005", f"/requests/{hid}", "/clinical-drafts")}.items():
            for path in paths:
                with self.subTest(role=key, path=path):
                    self.call(self.as_(key), "GET", path, 403)
        self.call(self.as_("doctor"), "GET", "/patients/PT-1005/clinical-history", 404)       # allowed, but no source is connected: said, not invented
        self.assertEqual(self.call(self.as_(ADMIN), "GET", "/patients"), [])
        self.assertNotIn(conv, str(self.call(self.as_("insurance", self.b), "GET", "/requests")))

    def test_patients_are_reached_through_placement_care_team_or_requests_only(self):
        doc_id, doc, _ = self.newcomer(self.a, "doctor")
        pid = self.call(self.as_("receptionist"), "POST", "/patients", 201, name="Placed (synthetic)")["id"]
        site = self.call(self.as_(ADMIN), "GET", "/hospital/structure")["sites"][0]["id"]
        dept = self.call(self.as_(ADMIN), "POST", "/hospital/structure/departments", 201, name=f"D {self.tag}", parent_id=site)["id"]
        wards = [self.call(self.as_(ADMIN), "POST", "/hospital/structure/wards", 201, name=n, parent_id=dept)["id"] for n in ("W1", "W2")]
        self.call(doc, "GET", f"/patients/{pid}", 403)
        self.call(doc, "PUT", f"/patients/{pid}/care-team/{doc_id}", 403, relationship="treating")            # not by oneself
        coord = self.as_("care_coordinator")
        self.call(coord, "PUT", f"/patients/{pid}/placement", 403, site_id=site)                              # a coordinator without this patient either
        with self.store[self.a].connect() as con:
            con.execute("INSERT INTO care_team(patient_id,staff_id,relationship,added_by,added_at) VALUES(?,?,'coordinator','t','t')", (pid, self.staff[self.a, "care_coordinator"]))
        self.call(coord, "PUT", f"/patients/{pid}/placement", site_id=site, department_id=dept, ward_id=wards[0])
        self.call(self.as_(ADMIN), "PUT", f"/hospital/employees/{doc_id}/placements", placements=[{"site_id": site, "department_id": dept, "ward_id": wards[1]}])
        self.call(doc, "GET", f"/patients/{pid}", 403)                                                        # the other ward
        self.call(self.as_(ADMIN), "PUT", f"/hospital/employees/{doc_id}/placements", placements=[{"site_id": site, "department_id": dept, "ward_id": wards[0]}])
        self.call(doc, "GET", f"/patients/{pid}", 403)                                                        # a new place waits for approval (test_tenancy_access)
        th.approve(self.a, doc_id)
        self.call(doc, "GET", f"/patients/{pid}")
        self.call(doc, "POST", f"/patients/{pid}/prescriptions", 201, medicine="Testmed", instructions="as written")
        self.call(self.as_(ADMIN), "PUT", f"/hospital/employees/{doc_id}/placements", placements=[])
        self.call(doc, "GET", f"/patients/{pid}", 403)
        self.call(coord, "PUT", f"/patients/{pid}/care-team/{doc_id}", relationship="treating doctor")
        self.call(doc, "GET", f"/patients/{pid}")

    def test_the_request_invariants_hold_through_the_api(self):
        """Only an accept pauses the assistant, one accept wins, only the owner replies, resolving asks the family."""
        hid = self.request_for(self.a, "PT-1006")
        store = self.store[self.a]
        conv = store.get_handoff(hid)["conversation_id"]
        self.assertEqual(store.get_conversation(conv)["owner_mode"], "AI")
        rec, nurse = self.as_("receptionist"), self.as_("nurse")
        self.call(rec, "POST", f"/requests/{hid}/reply", 403, text="hi")
        out = in_threads(*(lambda t=t: self.http.post(f"{V1}/requests/{hid}/accept", headers={"Authorization": f"Bearer {t}"}).status_code for t in (rec, nurse)))
        self.assertEqual(sorted(r for r, _e in out), [200, 409])
        winner, loser = (rec, nurse) if out[0][0] == 200 else (nurse, rec)
        self.assertEqual(store.get_conversation(conv)["owner_mode"], "HUMAN")
        self.call(winner, "POST", f"/requests/{hid}/reply", text="Hello, I will help.")
        self.call(loser, "POST", f"/requests/{hid}/reply", 403, text="me too")
        self.call(winner, "POST", f"/requests/{hid}/resolve", note="done")
        self.assertIsNone(store.get_handoff(hid)["confirmed_at"])


class SignIn(Api):
    def test_codes_are_single_use_limited_and_do_not_reveal_accounts(self):
        from asknone_hospital.staff.service import dev_last_code
        login = f"codes-{self.tag}@people.example"
        th.employ(self.a, login, "nurse")
        self.assertEqual(self.call(None, "POST", "/auth/code", 202, login=login), self.call(None, "POST", "/auth/code", 202, login=f"nobody-{self.tag}@x.example"))
        code = dev_last_code(login)
        self.call(None, "POST", "/platform/auth/verify", 401, login=self.root_login, code="000000")
        self.assertEqual(self.call(None, "POST", "/auth/verify", login=login, code=code)["hospital_id"], self.a)
        self.call(None, "POST", "/auth/verify", 401, login=login, code=code)

    def test_a_staff_code_does_not_open_the_platform_door(self):
        from asknone_hospital.staff.service import dev_last_code
        login = f"door-{self.tag}@people.example"
        th.employ(self.a, login, ADMIN)
        self.call(None, "POST", "/auth/code", 202, login=login)
        self.call(None, "POST", "/platform/auth/verify", 401, login=login, code=dev_last_code(login))

    def test_tokens_and_codes_are_stored_only_as_hashes_and_codes_expire(self):
        from asknone_hospital.staff.service import dev_last_code
        login = f"hash-{self.tag}@people.example"
        th.employ(self.a, login, "nurse")
        self.call(None, "POST", "/auth/code", 202, login=login)
        code, token = dev_last_code(login), self.as_("nurse")
        with self.db.control() as con:
            rows = str(con.execute("SELECT * FROM asknone.login_codes").fetchall()) + str(con.execute("SELECT * FROM asknone.staff_sessions").fetchall())
        self.assertNotIn(token, rows)
        self.assertNotIn(login, rows)
        self.assertNotIn(f"'{code}'", rows)
        late = datetime.now(timezone.utc) + timedelta(hours=1)
        with mock.patch.object(self.ident, "now", lambda: late):
            self.call(None, "POST", "/auth/verify", 401, login=login, code=code)

    def test_guessing_locks_the_code_and_sessions_expire(self):
        from asknone_hospital.staff.service import dev_last_code
        login = f"lock-{self.tag}@people.example"
        th.employ(self.a, login, "nurse")
        self.call(None, "POST", "/auth/code", 202, login=login)
        code = dev_last_code(login)
        for _ in range(5):
            self.call(None, "POST", "/auth/verify", 401, login=login, code="999999" if code != "999999" else "999998")
        self.call(None, "POST", "/auth/verify", 401, login=login, code=code)
        t = self.as_("nurse")
        later = datetime.now(timezone.utc) + timedelta(minutes=31)
        with mock.patch.object(self.ident, "now", lambda: later):
            self.call(t, "GET", "/me", 401)

    def test_production_refuses_to_start(self):
        import os
        from asknone_hospital.auth import settings
        from asknone_hospital.tenancy import api
        with mock.patch.dict(os.environ, {"ASKNONE_ENV": "production"}):
            for start in (api.from_env, lambda: api.create_app(self.db, self.ident)):
                with self.assertRaisesRegex(settings.StartupError, "SSO"):
                    start()


if __name__ == "__main__":
    unittest.main()
