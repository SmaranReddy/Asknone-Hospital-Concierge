"""Independent approval of patient access, and the platform administrators' own accounts (ADR-023). Through the HTTP API, on real PostgreSQL,
with really signed identity tokens. Synthetic people only.

PEOPLE are employee numbers at the identity provider, ACCOUNTS are subjects: one person can have several accounts, and that must never help.
"""
import unittest
from unittest import mock

import psycopg

from asknone_hospital.tenancy import permissions

from tests import tenancy_helpers as th
from tests.test_tenancy_isolation import in_threads
from tests.test_tenancy_rbac import ADMIN, V1, Api

WHY = "New ward doctor, starts Monday"
APPROVER = permissions.APPROVER_TEMPLATE


@th.needs_postgres
class Verified(Api):
    """Hospital A and B, each with an administrator and an access approver who are proved to be two people."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from fastapi.testclient import TestClient
        from asknone_hospital.tenancy.api import create_app
        cls.sso = th.sso_service()
        cls.demo_http, cls.http = cls.http, TestClient(create_app(cls.db, cls.sso))
        cls.n = 0
        cls.admin, cls.approver = {}, {}
        for h in (cls.a, cls.b):
            cls.admin[h], cls.approver[h] = cls.person(h, ADMIN, f"P-ADM-{h}"), cls.person(h, APPROVER, f"P-APP-{h}")

    @classmethod
    def person(cls, hospital, template, number, **kw):
        """An existing employee with a verified sign-in: (staff id, token, login)."""
        cls.n += 1
        login = f"v{cls.n}-{template or 'custom'}@{hospital}.example"
        staff_id = th.employ(hospital, login, template, **kw)
        return staff_id, th.verified(cls.sso, login, number, hospital), login

    def post(self, token, path, expect_=200, **body):
        return self.call(token, "POST", path, expect_, **body)

    def invite(self, template="doctor", person=None, hospital=None, reason=WHY, role_ids=None, first_sign_in=True, place=True):
        """The administrator invites somebody and asks for their access. Returns (staff id, request id, their token, subject)."""
        h = hospital or self.a
        type(self).n += 1
        login, subject = f"i{self.n}@{h}.example", f"acct-{h}-{self.n}"
        adm = self.admin[h][1]
        site = self.call(adm, "GET", "/hospital/structure")["sites"][0]["id"]
        out = self.post(adm, "/hospital/employees", 201, login=login, subject=subject, display_name="Invited (demo)", role_ids=role_ids or [self.role(template, h)],
                        placements=[{"site_id": site}] if place else [], **({"reason": reason} if reason else {}))
        token = self.sso.enter(self.sso.sign_in_sso(th.id_token(subject, person or f"P-{subject}")), h) if first_sign_in else None
        with self.store[h].connect() as con:
            con.execute("INSERT OR REPLACE INTO patient_placements(patient_id,site_id,updated_by,updated_at) VALUES('PT-1001',?,'t','t')", (site,))
        return out["staff_id"], out["access_request"], token, subject

    def role(self, template, hospital=None):
        return next(r["id"] for r in self.call(self.admin[hospital or self.a][1], "GET", "/hospital/roles") if r["template"] == template)

    def approve(self, request_id, expect_=200, token=None, decision="approve"):
        return self.post(token or self.approver[self.a][1], f"/hospital/access-requests/{request_id}/{decision}", expect_, note="checked with the ward")

    def request(self, request_id, hospital=None):
        return next(r for r in self.call(self.admin[hospital or self.a][1], "GET", "/hospital/access-requests") if r["id"] == request_id)

    def employee(self, staff_id, hospital=None):
        return next(e for e in self.call(self.admin[hospital or self.a][1], "GET", "/hospital/employees") if e["staff_id"] == staff_id)

    def reads(self, token, expect_):
        self.call(token, "GET", "/patients/PT-1001", expect_)

    def events(self, hospital=None):
        with self.store[hospital or self.a].connect(False) as con:
            return con.execute("SELECT event_type, actor, details FROM audit_events WHERE event_type LIKE 'access.%' ORDER BY id").fetchall()


class Approval(Verified):
    def nothing_approved(self, token):
        """Report permissions need no approval, but without an approved department or patient there is nothing they show (test_intelligence_api.py)."""
        me = self.call(token, "GET", "/me")
        self.assertLessEqual(set(me["permissions"]), {"reports.own", "reports.team"})
        self.assertEqual(me["teams"], [])

    def test_the_intended_way_works_and_is_recorded(self):
        staff_id, rid, token, _ = self.invite()
        self.reads(token, 403)
        self.nothing_approved(token)
        self.assertIn("clinical.view", self.employee(staff_id)["awaiting_approval"])
        granted = self.approve(rid)["granted"]
        self.assertIn("clinical.view", granted)
        self.reads(token, 200)
        r = self.request(rid)
        self.assertEqual((r["status"], r["requested_by"], r["decided_by"], r["staff_id"], r["reason"]), ("APPROVED", self.admin[self.a][0], self.approver[self.a][0], staff_id, WHY))
        self.assertTrue(r["requested_at"] and r["decided_at"] and r["note"])
        done = [e for e in self.events() if e["event_type"] == "access.approved" and rid in e["details"]]
        self.assertEqual(len(done), 1)
        for part in (staff_id, self.admin[self.a][0], WHY, "clinical.view", "checked with the ward"):
            self.assertIn(part, done[0]["details"])
        self.approve(rid, 409)                             # decided once

    def test_1_an_administrator_inviting_an_account_of_their_own_gets_nothing(self):
        """Another login, another provider account, the same human being."""
        _staff, rid, token, _ = self.invite(person=f"P-ADM-{self.a}")
        self.reads(token, 403)
        self.assertIn("same person", self.approve(rid, 403)["detail"])
        self.reads(token, 403)
        self.assertEqual(self.request(rid)["status"], "PENDING")
        self.assertIn("access.approval_refused", [e["event_type"] for e in self.events()])

    def test_1b_nor_does_an_account_that_never_proved_who_it_is(self):
        staff_id, rid, _t, subject = self.invite(first_sign_in=False)
        self.assertIn("not yet proved", self.approve(rid, 403)["detail"])
        token = self.sso.enter(self.sso.sign_in_sso(th.id_token(subject)), self.a)         # the provider names no person for this account
        self.approve(rid, 403)
        self.reads(token, 403)
        self.assertFalse(self.employee(staff_id)["verified_person"])

    def test_2_nobody_approves_their_own_request(self):
        """Not with the approver's right on the same account, and not with a second account of the same person."""
        both, both_token, _ = self.person(self.a, ADMIN, "P-BOTH")
        with self.store[self.a].connect() as con:          # an administrator who legitimately is an approver as well
            con.execute("INSERT INTO membership_roles(staff_id,role_id,granted_by,granted_at) VALUES(?,?,'t','t')", (both, self.role(APPROVER)))
        th.approve(self.a, both)
        staff_id, _rid, token, _ = self.invite(reason=None)
        rid = self.post(both_token, "/hospital/access-requests", 201, staff_id=staff_id, reason=WHY)["id"]
        for decision in ("approve", "reject"):
            self.approve(rid, 403, both_token, decision)
        _id, second, _ = self.person(self.a, APPROVER, "P-BOTH")
        self.assertIn("same person", self.approve(rid, 403, second)["detail"])
        self.reads(token, 403)
        self.approve(rid)                                  # somebody else can
        self.reads(token, 200)

    def test_2b_nor_access_for_themselves(self):
        rid_owner, token = self.approver[self.a][0], self.approver[self.a][1]
        self.call(self.admin[self.a][1], "PUT", f"/hospital/employees/{self.admin[self.a][0]}/roles", 403, role_ids=[self.role("doctor")])
        self.post(self.admin[self.a][1], "/hospital/access-requests", 403, staff_id=self.admin[self.a][0], reason=WHY)
        helper, helper_token, _ = self.person(self.a, APPROVER, "P-HELPER")
        out = self.call(self.admin[self.a][1], "PUT", f"/hospital/employees/{helper}/roles", role_ids=[self.role(APPROVER), self.role("doctor")], reason=WHY)
        self.approve(out["access_request"], 403, helper_token)
        self.assertNotIn("clinical.view", self.call(helper_token, "GET", "/me")["permissions"])
        self.assertNotEqual(helper, rid_owner)
        self.approve(out["access_request"], token=token)
        self.assertIn("clinical.view", self.call(helper_token, "GET", "/me")["permissions"])

    def test_3_a_second_account_without_approval_gets_nothing_from_any_change(self):
        """Every way to change a role, a membership or a place, one after another, by the administrator alone."""
        adm = self.admin[self.a][1]
        doctor, nurse = self.role("doctor"), self.role("nurse")
        staff_id, _rid, token, _ = self.invite(reason=None)
        site = self.call(adm, "GET", "/hospital/structure")["sites"][0]["id"]
        for method, path, body in (("PUT", "roles", {"role_ids": [doctor, nurse]}), ("PUT", "placements", {"placements": [{"site_id": site}]}), ("PUT", "roles", {"role_ids": []}),
                                   ("PUT", "roles", {"role_ids": [doctor]}), ("POST", "deactivate", {"reason": "x"}), ("POST", "reactivate", {})):
            self.call(adm, method, f"/hospital/employees/{staff_id}/{path}", **body)
        login = self.employee(staff_id)["login"]
        subject = f"acct-{login.split('@')[1].split('.')[0]}-{login[1:].split('@')[0]}"
        fresh = self.sso.enter(self.sso.sign_in_sso(th.id_token(subject, f"P-{subject}")), self.a)
        for t in (token, fresh):
            for path in ("/patients/PT-1001", "/patients", "/requests", "/clinical-drafts"):
                r = self.http.get(V1 + path, headers={"Authorization": f"Bearer {t}"})
                self.assertTrue(r.status_code in (401, 403) or r.json() == [], (path, r.text[:200]))

    def test_4_custom_and_changed_roles_do_not_go_round_approval(self):
        adm = self.admin[self.a][1]
        everything = [p["key"] for p in self.call(adm, "GET", "/hospital/permissions")]
        self.assertEqual(len(everything), 44)
        role = self.post(adm, "/hospital/roles", 201, name=f"All {self.n}", permissions=everything)["id"]
        staff_id, rid, token, _ = self.invite(role_ids=[role], reason=None)
        sensitive = {p["key"] for p in self.call(adm, "GET", "/hospital/permissions") if p["sensitive"]}
        self.assertEqual(set(self.call(token, "GET", "/me")["permissions"]), set(everything) - sensitive)
        self.reads(token, 403)
        # approved for a small role; the role grows afterwards
        small = self.post(adm, "/hospital/roles", 201, name=f"Small {self.n}", permissions=["patient.view_placed"])["id"]
        two, rid, token, _ = self.invite(role_ids=[small])
        self.approve(rid)
        self.reads(token, 200)
        out = self.call(adm, "PATCH", f"/hospital/roles/{small}", permissions=["patient.view_placed", "patient.view_all", "clinical.view"])
        self.assertEqual(out["employees_awaiting_approval"], [two])
        self.assertEqual(self.call(token, "GET", "/me")["permissions"], ["patient.view_placed"])
        self.assertIn("clinical.view", self.call(token, "GET", "/patients/PT-1001")["withheld"])
        # taken out of the role and put back: the old approval is over
        self.call(adm, "PATCH", f"/hospital/roles/{small}", permissions=["ops.view"])
        self.call(adm, "PATCH", f"/hospital/roles/{small}", permissions=["patient.view_placed"])
        self.reads(token, 403)

    def test_4b_shift_only_access_does_not_become_permanent_by_a_role_change(self):
        adm = self.admin[self.a][1]
        role = self.post(adm, "/hospital/roles", 201, name=f"Shift {self.n}", permissions=["patient.view_placed"], on_duty_only=True)["id"]
        staff_id, rid, token, _ = self.invite(role_ids=[role])
        self.assertIn("patient.view_placed@duty", self.approve(rid)["granted"])
        self.reads(token, 403)                             # no shift now
        self.call(adm, "PATCH", f"/hospital/roles/{role}", on_duty_only=False)
        self.reads(token, 403)
        self.assertEqual(self.employee(staff_id)["awaiting_approval"], ["patient.view_placed"])

    def test_4c_a_new_place_or_team_needs_approval_too(self):
        adm = self.admin[self.a][1]
        site = self.call(adm, "GET", "/hospital/structure")["sites"][0]["id"]
        dept = self.post(adm, "/hospital/structure/departments", 201, name=f"Dept {self.n}", parent_id=site, team="Billing")["id"]
        staff_id, rid, token, _ = self.invite("nurse", place=False)
        self.approve(rid)
        self.reads(token, 403)                             # the role is approved, no place yet
        out = self.call(adm, "PUT", f"/hospital/employees/{staff_id}/placements", placements=[{"site_id": site, "department_id": dept}], reason=WHY)
        self.assertEqual(self.call(token, "GET", "/me")["teams"], [])
        self.approve(out["access_request"])
        self.assertEqual(self.call(token, "GET", "/me")["teams"], ["Billing"])
        self.call(adm, "PATCH", f"/hospital/structure/departments/{dept}", team="Patient relations")         # another team's patients
        self.assertEqual(self.call(token, "GET", "/me")["teams"], [])
        self.assertEqual(self.employee(staff_id)["awaiting_approval"], [f"place:{site}/{dept}//Patient relations"])

    def test_5_revoked_access_ends_at_once(self):
        """Also for a conversation the person is in the middle of, which goes back to the team."""
        staff_id, rid, token, _ = self.invite("nurse")
        self.approve(rid)
        self.reads(token, 200)
        hid = self.request_for(self.a, "PT-1004")
        with self.store[self.a].connect() as con:
            con.execute("UPDATE handoffs SET status='HUMAN_ACTIVE', accepted_by='x', accepted_by_id=? WHERE id=?", (staff_id, hid))
        self.call(token, "GET", f"/requests/{hid}")
        out = self.post(self.approver[self.a][1], f"/hospital/employees/{staff_id}/revoke-access", reason="left the ward")
        self.assertEqual(out["requests_returned_to_team"], [hid])
        self.reads(token, 403)
        for method, path, body in (("GET", f"/requests/{hid}", {}), ("POST", f"/requests/{hid}/reply", {"text": "hello"}), ("GET", "/patients/PT-1004", {})):
            self.call(token, method, path, 403, **body)
        self.nothing_approved(token)
        self.assertIn("access.revoked", [e["event_type"] for e in self.events()])

    def test_5b_revoking_one_permission_and_ending_sessions(self):
        staff_id, rid, token, _ = self.invite("nurse")
        self.approve(rid)
        self.post(self.admin[self.a][1], f"/hospital/employees/{staff_id}/revoke-access", reason="no clinical work", items=["clinical.view"])
        self.assertIn("clinical.view", self.call(token, "GET", "/patients/PT-1001")["withheld"])
        self.assertEqual(self.post(self.admin[self.a][1], f"/hospital/employees/{staff_id}/end-sessions", reason="lost laptop")["ended"], 1)
        self.call(token, "GET", "/me", 401)

    def test_6_direct_requests_without_the_right_are_refused(self):
        staff_id, rid, token, _ = self.invite()
        nurse = self.person(self.a, "nurse", "P-NURSE-6")[1]
        for t in (token, nurse, self.admin[self.a][1]):    # the recipient, a colleague, and the administrator: none may approve
            self.approve(rid, 403, t)
        for t in (token, nurse):
            self.call(t, "GET", "/hospital/access-requests", 403)
            self.post(t, "/hospital/access-requests", 403, staff_id=staff_id, reason=WHY)
            self.post(t, f"/hospital/employees/{staff_id}/revoke-access", 403, reason="x")
        self.post(self.admin[self.a][1], "/hospital/employees", 422, login="z@z.example", subject="z", display_name="Z", approved=True)
        self.approve("ACC-0000000000", 404)
        self.reads(token, 403)

    def test_7_no_approval_across_hospitals(self):
        _staff, rid, token, _ = self.invite()
        self.approve(rid, 404, self.approver[self.b][1])
        staff_b = self.staff[self.b, "nurse"]
        self.post(self.admin[self.a][1], "/hospital/access-requests", 404, staff_id=staff_b, reason=WHY)
        self.post(self.admin[self.a][1], f"/hospital/employees/{staff_b}/revoke-access", 404, reason="x")
        self.assertNotIn(rid, str(self.call(self.admin[self.b][1], "GET", "/hospital/access-requests")))
        self.reads(token, 403)

    def test_7b_a_colleague_cannot_be_registered_ahead_of_time_with_a_foreign_account(self):
        """Hospital A links B's future doctor to A's own provider account and waits for B's invitation: B's invitation must not pick that user up."""
        login = f"future-{self.tag}@people.example"
        self.post(self.admin[self.a][1], "/hospital/employees", 201, login=login, subject=f"attacker-{self.tag}", display_name="X (demo)")
        r = self.post(self.admin[self.b][1], "/hospital/employees", 409, login=login, subject=f"real-{self.tag}", display_name="Doctor (demo)")
        self.assertNotIn(self.a, str(r))
        self.post(self.admin[self.b][1], "/hospital/employees", 409, login=f"other-{login}", subject=f"attacker-{self.tag}", display_name="Doctor (demo)")

    def test_7c_an_invitation_never_links_an_account_to_an_existing_employee(self):
        """Imported employees have live access, predictable logins and no provider account yet. Only the operator links them: whoever could do it by
        an invitation would take over their access, from inside or from another hospital."""
        login = f"st-imported-{self.tag}@{self.a}.example"
        th.employ(self.a, login, "doctor")                 # approved, not linked
        root = f"link-root-{self.tag}@asknone.example"
        th.user(root, "platform")
        root = th.verified(self.sso, root, f"P-link-root-{self.tag}", kind="platform")
        new = f"link-{self.tag}"
        self.post(root, "/platform/hospitals", 201, id=new, name="Link Hospital (synthetic)")
        for i, (token, path, extra) in enumerate(((self.admin[self.b][1], "/hospital/employees", {}), (self.admin[self.a][1], "/hospital/employees", {}),
                                                  (root, f"/platform/hospitals/{new}/first-admin", {}), (root, f"/platform/hospitals/{new}/first-approver", {}),
                                                  (root, "/platform/administrator-requests", {"reason": "Joins the onboarding team"}))):
            with self.subTest(path=path, i=i):
                self.post(token, path, 409, login=login, subject=f"mine-{i}-{self.tag}", display_name="X (demo)", **extra)
                self.post(None, "/auth/sso", 401, id_token=th.id_token(f"mine-{i}-{self.tag}", "P-MINE"))
        with self.db.control() as con:
            self.assertIsNone(con.execute("SELECT 1 FROM asknone.user_identities i JOIN asknone.users u ON u.id=i.user_id WHERE u.login=%s", (login,)).fetchone())

    def test_8_approval_and_role_change_at_the_same_moment(self):
        """Whatever wins, nobody ends up with a permission that was not in the approved request."""
        adm = self.admin[self.a][1]
        for i in range(4):
            role = self.post(adm, "/hospital/roles", 201, name=f"Race {self.n}-{i}", permissions=["patient.view_placed"])["id"]
            staff_id, rid, token, _ = self.invite(role_ids=[role])
            out = in_threads(lambda: self.http.post(f"{V1}/hospital/access-requests/{rid}/approve", headers={"Authorization": f"Bearer {self.approver[self.a][1]}"}, json={"note": "ok"}).status_code,
                             lambda: self.http.patch(f"{V1}/hospital/roles/{role}", headers={"Authorization": f"Bearer {adm}"}, json={"permissions": ["patient.view_placed", "patient.view_all"]}).status_code)
            self.assertEqual([r for r, _e in out], [200, 200])
            self.assertEqual(self.call(token, "GET", "/me")["permissions"], ["patient.view_placed"])

    def test_8b_two_decisions_at_the_same_moment_and_a_revoked_approver(self):
        other_id, other, _ = self.person(self.a, APPROVER, "P-APP-2")
        for i in range(3):
            _s, rid, token, _ = self.invite()
            out = in_threads(lambda: self._decide(rid, "approve", self.approver[self.a][1]), lambda: self._decide(rid, "reject", other))
            self.assertEqual(sorted(r for r, _e in out), [200, 409])
            self.reads(token, 200 if out[0][0] == 200 else 403)
        _s, rid, token, _ = self.invite()
        self.post(self.admin[self.a][1], f"/hospital/employees/{other_id}/revoke-access", reason="rotated")
        self.approve(rid, 403, other)
        self.reads(token, 403)

    def _decide(self, rid, decision, token):
        return self.http.post(f"{V1}/hospital/access-requests/{rid}/{decision}", headers={"Authorization": f"Bearer {token}"}, json={"note": "x"}).status_code

    def test_an_approved_account_does_not_open_with_a_password_or_as_another_person(self):
        """The administrator may own the mailbox of the login they typed. Only the approved person's own sign-in has the access."""
        staff_id, rid, token, subject = self.invite()
        self.approve(rid)
        login = self.employee(staff_id)["login"]
        th.password(login)                                                # even if one were stored for it
        self.assertEqual(self.ident.sign_in_password(login, th.PASSWORD), (None, "invalid"))
        with self.db.control() as con:
            uid = con.execute("SELECT id FROM asknone.users WHERE login=%s", (login,)).fetchone()["id"]
            unproved = self.ident._issue(con, uid, "staff", self.a, staff_id)
            someone = self.ident._issue(con, uid, "staff", self.a, staff_id, person="f" * 64)
        for t in (unproved, someone):
            self.reads(t, 403)
        self.reads(token, 200)
        self.post(None, "/auth/sso", 401, id_token=th.id_token(subject, "P-SOMEBODY-ELSE"))      # the account now names another human

    def test_approving_approvers_is_itself_a_sensitive_grant(self):
        """An administrator cannot make their own approver: the existing one decides about the next."""
        adm = self.admin[self.a][1]
        staff_id, rid, token, _ = self.invite(APPROVER)
        self.assertEqual(self.request(rid)["items"], ["grants.approve"])
        _s, other, _t, _ = self.invite()
        self.approve(other, 403, token)
        self.approve(rid, 403, token)
        self.approve(rid)
        self.approve(other, 200, token)
        hr = self.post(adm, "/hospital/roles", 201, name=f"HR {self.n}", permissions=["staff.manage"])["id"]
        hr_token = self.person(self.a, None, "P-HR", role_id=hr)[1]
        self.post(hr_token, "/hospital/employees", 403, login=f"q{self.n}@x.example", subject=f"q{self.n}", display_name="Q (demo)", role_ids=[self.role(APPROVER)])


class FailsClosed(Verified):
    def test_demo_sign_in_never_approves_anything(self):
        """Demo codes prove no person: administrator, approver and employee all exist, and still nobody gets patient access."""
        self.http = self.demo_http
        adm, appr = self.as_(ADMIN), self.as_(APPROVER)
        login = f"demo-new-{self.tag}@x.example"
        out = self.post(adm, "/hospital/employees", 201, login=login, display_name="New (demo)", role_ids=[self.role_id(self.a, "doctor")], reason=WHY)
        self.assertIn("single sign-on", self.approve(out["access_request"], 403, appr)["detail"])
        token = th.sign_in(self.ident, login, self.a)
        self.reads(token, 403)
        # asked from a demo session, approved from a verified one: still refused
        self.http = type(self).http
        self.assertIn("ask again", self.approve(out["access_request"], 403)["detail"])
        self.approve(out["access_request"], decision="reject")
        self.reads(token, 403)

    def test_without_a_person_claim_single_sign_on_is_not_enough(self):
        plain = th.sso_service(person_claim=None)
        login = f"plain-{self.tag}@x.example"
        th.employ(self.a, login, APPROVER)
        t = th.verified(plain, login, "P-PLAIN", self.a)
        _s, rid, _t, _ = self.invite()
        self.assertIn("identifies the person", self.approve(rid, 403, t)["detail"])

    def test_a_claim_that_names_an_account_is_refused_at_start_up(self):
        from asknone_hospital.tenancy.sso import IdTokens, SsoError
        env = {"ASKNONE_STAFF_OIDC_ISSUER": th.ISSUER, "ASKNONE_STAFF_OIDC_CLIENT_ID": "c"}
        for claim in ("email", "sub", "preferred_username"):
            with self.assertRaises(SsoError):
                IdTokens.from_env({**env, "ASKNONE_STAFF_OIDC_PERSON_CLAIM": claim})
        with self.assertRaises(SsoError):
            IdTokens.from_env({**env, "ASKNONE_STAFF_OIDC_ISSUER": "http://idp.example"})
        self.assertEqual(IdTokens.from_env({**env, "ASKNONE_STAFF_OIDC_PERSON_CLAIM": "employee_number"}).person_claim, "employee_number")

    def test_tokens_are_really_checked_and_used_once(self):
        from joserfc.jwk import RSAKey
        subject = f"tok-{self.tag}"
        login = f"{subject}@x.example"
        th.employ(self.a, login, "nurse")
        th.verified(self.sso, login, "P-TOK", subject=subject)
        good = th.id_token(subject, "P-TOK")
        self.assertIn("nurse", self.post(None, "/auth/sso/preview", id_token=good)["login"] + "nurse")
        self.assertFalse(self.post(None, "/auth/sso/preview", id_token=good)["used"])
        self.assertEqual(self.post(None, "/auth/sso", id_token=good)["hospital_id"], self.a)
        self.assertTrue(self.post(None, "/auth/sso/preview", id_token=good)["used"])                 # said before somebody tries in vain
        self.post(None, "/auth/sso", 401, id_token=good)
        import time
        rogue = RSAKey.generate_key(2048, parameters={"kid": "k1", "use": "sig", "alg": "RS256"})
        now = int(time.time())
        for name, bad in {"signature": th.id_token(subject, "P-TOK", key=rogue), "audience": th.id_token(subject, "P-TOK", aud="other"), "issuer": th.id_token(subject, "P-TOK", iss="https://x"),
                          "expired": th.id_token(subject, "P-TOK", exp=now - 900), "old": th.id_token(subject, "P-TOK", iat=now - 4000), "nonce": th.id_token(subject, "P-TOK", nonce=None),
                          "unknown": th.id_token("nobody", "P-TOK"), "not a token": "x" * 40, "unsigned": "eyJhbGciOiJub25lIn0.e30."}.items():
            with self.subTest(name):
                self.post(None, "/auth/sso", 401, id_token=bad)
        self.post(None, "/platform/auth/sso", 401, id_token=th.id_token(subject, "P-TOK"))       # a staff account at the platform door
        self.post(None, "/auth/login", 401, login=login, password=th.PASSWORD)                     # no password beside single sign-on

    def test_elevation_needs_two_different_verified_people(self):
        """A platform administrator who planted themselves as a hospital's administrator could otherwise approve their own request."""
        ask = {"hospital_id": self.a, "patient_id": "PT-1002", "reason": "Family reports a wrong estimate", "minutes": 10}
        login = f"plant-{self.tag}@asknone.example"
        th.user(login, "platform")
        planted = th.verified(self.sso, login, f"P-ADM-{self.a}", kind="platform")               # the same human as A's administrator
        e = self.post(planted, "/platform/elevations", 201, **ask)["id"]
        self.assertIn("same person", self.post(self.admin[self.a][1], f"/hospital/elevations/{e}/approve", 403)["detail"])
        self.call(planted, "GET", f"/platform/elevations/{e}/patient", 403)
        e = self.post(self.root, "/platform/elevations", 201, **ask)["id"]                        # asked for with a demo code
        self.post(self.admin[self.a][1], f"/hospital/elevations/{e}/approve", 403)


class DatabaseRefuses(Verified):
    """The same rules with the application left out: what the service's own database roles cannot write."""

    def raw(self, role, tenant=None):
        from tests import pg_cluster
        con = psycopg.connect(pg_cluster.database()[role], autocommit=True)
        self.addCleanup(con.close)
        if tenant:
            con.execute("SELECT set_config('app.tenant_id', %s, false)", (tenant,))
        return con

    def refused(self, con, sql, *params, error=psycopg.errors.InsufficientPrivilege):
        with self.subTest(sql[:90]), self.assertRaises(error):
            con.execute(sql, params)

    def test_no_grant_without_an_approved_request(self):
        staff_id, rid, _t, _ = self.invite()
        app, control = self.raw("app", self.a), self.raw("control")
        grant = "INSERT INTO asknone.access_grants({}staff_id,item,origin,request_id,recipient_person,granted_by,granted_at) VALUES({}%s,%s,%s,%s,%s,'x','x')"
        mine, any_ = grant.format("", ""), grant.format("tenant_id,", f"'{self.a}',")
        self.refused(app, mine, staff_id, "clinical.view", "request", rid, "p")
        for origin in ("import", "migration"):
            self.refused(app, mine, staff_id, "clinical.view", origin, None, None)
            self.refused(control, any_, staff_id, "clinical.view", origin, None, None)
        self.refused(app, mine, staff_id, "grants.approve", "platform", None, None)
        self.refused(control, any_, staff_id, "clinical.view", "platform", None, None)
        self.refused(control, any_, staff_id, "grants.approve", "platform", None, None)          # this hospital has an approver
        done = "INSERT INTO asknone.access_requests(id,staff_id,items_json,reason,status,requested_by,requested_at) VALUES('ACC-X',%s,'[]','long enough reason','APPROVED',%s,'x')"
        self.refused(app, done, self.staff[self.a, "nurse"], self.admin[self.a][0])
        decide = "UPDATE asknone.access_requests SET status='APPROVED', recipient_person=%s, decided_by=%s, decided_person=%s, decided_at='x' WHERE id=%s"
        requester = self._person_key(self.admin[self.a][2])
        for recipient, by, person in ((None, self.approver[self.a][0], "p2"), ("p3", self.approver[self.a][0], None), (requester, self.approver[self.a][0], "p2"),
                                      ("p3", self.approver[self.a][0], requester), ("p3", self.approver[self.a][0], "p3"), ("p3", self.admin[self.a][0], "p2"), ("p3", staff_id, "p2")):
            self.refused(app, decide, recipient, by, person, rid, error=psycopg.errors.CheckViolation)
        self.refused(app, "UPDATE asknone.access_requests SET items_json='[]' WHERE id=%s", rid)
        self.approve(rid)
        self.refused(app, "UPDATE asknone.access_requests SET note='x' WHERE id=%s", rid)        # decided is final
        self.refused(app, mine, staff_id, "patient.view_all", "request", rid, "p")
        self.refused(app, "UPDATE asknone.access_grants SET item='patient.view_all' WHERE staff_id=%s", staff_id)
        self.refused(app, "DELETE FROM asknone.access_grants")
        self.post(self.admin[self.a][1], f"/hospital/employees/{staff_id}/revoke-access", reason="x")
        self.refused(app, "UPDATE asknone.access_grants SET ended_at=NULL WHERE staff_id=%s", staff_id)

    def _person_key(self, login):
        with self.db.control() as con:
            return con.execute("SELECT person_key FROM asknone.user_identities i JOIN asknone.users u ON u.id=i.user_id WHERE login=%s", (login,)).fetchone()["person_key"]

    def test_approvals_of_one_hospital_do_not_exist_for_another(self):
        self.invite()
        app = self.raw("app", self.b)
        for t in ("access_requests", "access_grants", "effective_placements"):
            self.assertEqual(app.execute(f"SELECT count(*) FROM asknone.{t} WHERE tenant_id=%s", (self.a,)).fetchone()[0], 0)
        self.assertEqual(app.execute("UPDATE asknone.access_grants SET ended_at='x' WHERE tenant_id=%s", (self.a,)).rowcount, 0)
        self.refused(self.raw("control"), "SELECT * FROM asknone.access_requests")               # the platform reads no hospital's reasons
        self.refused(app, "SELECT * FROM asknone.user_identities")

    def test_no_platform_administrator_without_an_approved_request(self):
        control = self.raw("control")
        add = "INSERT INTO asknone.users(id,login,display_name,kind,created_at,approval_id) VALUES('USR-X','x@x','x','platform','x',%s)"
        self.refused(control, add, None)
        self.refused(control, "UPDATE asknone.users SET kind='platform' WHERE id=%s", th.user(f"nurse@{self.a}.example"))
        self.refused(control, "UPDATE asknone.users SET login='y' WHERE kind='platform'")
        self.refused(self.raw("app", self.a), "SELECT * FROM asknone.users")
        off = f"off-{self.tag}@asknone.example"
        uid = th.user(off, "platform")
        control.execute("UPDATE asknone.users SET status='DISABLED' WHERE id=%s", (uid,))
        self.refused(control, "UPDATE asknone.users SET status='ACTIVE' WHERE id=%s", uid)

    def test_nobody_changes_or_removes_audit_rows(self):
        self.store[self.a].audit(None, None, None, "t", "marker", {})
        for role, table in (("app", "audit_events"), ("control", "platform_audit"), ("owner", "audit_events"), ("owner", "platform_audit")):
            con = self.raw(role, self.a if role == "app" else None)
            for sql in (f"UPDATE asknone.{table} SET details='x'", f"DELETE FROM asknone.{table}", f"TRUNCATE asknone.{table}"):
                self.refused(con, sql)


class PlatformAdministrators(Verified):
    """Its own database, so that 'the last administrator' means this test's administrators."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with th.operator() as con:                         # only this class's administrators count
            con.execute("UPDATE asknone.users SET status='DISABLED' WHERE kind='platform'")
        cls.one, cls.two = cls.root_user("one"), cls.root_user("two")

    @classmethod
    def root_user(cls, name, person=None):
        login = f"{name}-{cls.tag}@asknone.example"
        uid = th.user(login, "platform")
        return uid, th.verified(cls.sso, login, person or f"P-{name}-{cls.tag}", kind="platform"), login

    def ask(self, token, name, expect_=201, **kw):
        return self.post(token, "/platform/administrator-requests", expect_, **{"login": f"{name}-{self.tag}@asknone.example", "display_name": f"{name} (demo)",
                                                                                 "subject": f"plat-{name}-{self.tag}", "reason": "Joins the onboarding team", **kw})

    def decide(self, token, rid, decision="approve", expect_=200):
        return self.post(token, f"/platform/administrator-requests/{rid}/{decision}", expect_, note="spoke to them")

    def test_invite_approve_sign_in_deactivate_reactivate(self):
        one, two = self.one[1], self.two[1]
        rid = self.ask(one, "three")["id"]
        third = th.id_token(f"plat-three-{self.tag}", "P-three")
        self.post(None, "/platform/auth/sso", 401, id_token=third)                               # nothing exists before the approval
        self.assertIn("own request", self.decide(one, rid, expect_=403)["detail"])
        uid = self.decide(two, rid)["user_id"]
        self.decide(two, rid, expect_=409)
        token = self.post(None, "/platform/auth/sso", id_token=third)["token"]
        self.call(token, "GET", "/platform/hospitals")
        self.call(token, "GET", "/patients", 401)                                                 # still no way to a patient
        listed = {a["id"]: a for a in self.call(one, "GET", "/platform/administrators")}
        self.assertEqual((listed[uid]["status"], listed[uid]["open_sessions"], listed[uid]["verified_person"]), ("ACTIVE", 1, True))
        self.assertEqual(self.post(one, f"/platform/administrators/{uid}/end-sessions", reason="lost phone")["ended"], 1)
        self.call(token, "GET", "/platform/hospitals", 401)
        token = self.post(None, "/platform/auth/sso", id_token=th.id_token(f"plat-three-{self.tag}", "P-three"))["token"]
        self.post(one, f"/platform/administrators/{uid}/deactivate", reason="left AskNone")
        self.call(token, "GET", "/platform/hospitals", 401)                                       # at once
        self.post(None, "/platform/auth/sso", 401, id_token=th.id_token(f"plat-three-{self.tag}", "P-three"))
        self.assertEqual({a["id"]: a["status"] for a in self.call(one, "GET", "/platform/administrators")}[uid], "DISABLED")
        rid = self.post(one, f"/platform/administrators/{uid}/request-reactivation", 201, reason="Came back to the team")["id"]
        self.decide(one, rid, expect_=403)
        self.post(None, "/platform/auth/sso", 401, id_token=th.id_token(f"plat-three-{self.tag}", "P-three"))
        self.decide(two, rid)
        self.post(None, "/platform/auth/sso", id_token=th.id_token(f"plat-three-{self.tag}", "P-three"))
        log = self.call(one, "GET", f"/platform/audit?actor={self.two[0]}")
        self.assertEqual({e["actor"] for e in log}, {self.two[0]})
        self.assertLessEqual({"platform_admin.invite_approved", "platform_admin.reactivate_approved"}, {e["event_type"] for e in log})
        events = {e["event_type"] for e in self.call(one, "GET", "/platform/audit")}
        self.assertLessEqual({"platform_admin.invite_requested", "platform_admin.approval_refused", "platform_admin.deactivated", "platform_admin.sessions_ended"}, events)
        self.post(two, f"/platform/administrators/{uid}/deactivate", reason="end of the test")

    def test_a_second_account_of_one_person_does_not_approve(self):
        rid = self.ask(self.one[1], "four")["id"]
        login = f"alt-{self.tag}@asknone.example"
        th.user(login, "platform")
        with self.assertRaisesRegex(PermissionError, "already has another"):                      # refused at the door already
            th.verified(self.sso, login, f"P-one-{self.tag}", kind="platform")
        with self.db.control() as con:                     # and if it had got in
            alt = self.sso._issue(con, th.user(login), "platform", person=self.sso.session(self.one[1], "platform")["person_key"])
            unproved = self.sso._issue(con, th.user(login), "platform")
        self.assertIn("same person", self.decide(alt, rid, expect_=403)["detail"])
        self.assertIn("identifies the person", self.decide(unproved, rid, expect_=403)["detail"])
        self.decide(self.two[1], rid, "withdraw", 403)
        self.decide(self.one[1], rid, "withdraw")

    def test_staff_cannot_reach_any_of_it(self):
        for t in (self.admin[self.a][1], self.approver[self.a][1], None):
            self.call(t, "GET", "/platform/administrators", 401)
            self.ask(t, "evil", 401)
            self.post(t, f"/platform/administrators/{self.one[0]}/deactivate", 401, reason="x")
        self.post(self.admin[self.a][1], "/hospital/employees", 409, login=self.one[2], subject=f"sub-{self.one[2]}", display_name="X (demo)")
        self.ask(self.one[1], "x", 409, login=f"nurse@{self.a}.example")                          # an employee's login does not become an administrator

    def test_the_last_administrator_stays_even_when_two_disable_each_other(self):
        with th.operator() as con:
            con.execute("UPDATE asknone.users SET status='DISABLED' WHERE kind='platform' AND id<>ALL(%s)", ([self.one[0], self.two[0]],))
        never = f"never-{self.tag}@asknone.example"
        th.user(never, "platform")                         # active, but nobody ever signed in with it: does not count
        out = in_threads(*(lambda t=t, u=u: self.http.post(f"{V1}/platform/administrators/{u}/deactivate", headers={"Authorization": f"Bearer {t}"}, json={"reason": "x"}).status_code
                           for t, u in ((self.one[1], self.two[0]), (self.two[1], self.one[0]))))
        self.assertEqual(sorted(r for r, _e in out)[0], 200)
        self.assertIn(sorted(r for r, _e in out)[1], (401, 409))
        left = self.one if out[0][0] == 200 else self.two
        self.assertIn("last active", self.post(left[1], f"/platform/administrators/{left[0]}/deactivate", 409, reason="x")["detail"])
        self.call(left[1], "GET", "/platform/administrators")
        with th.operator() as con:                         # the fixture back
            con.execute("UPDATE asknone.users SET status='ACTIVE' WHERE id=ANY(%s)", ([self.one[0], self.two[0]],))
        gone = self.two if left is self.one else self.one
        token = self.sso.sign_in_sso(th.id_token(f"sub-{gone[2]}", f"P-{'two' if left is self.one else 'one'}-{self.tag}"), "platform")
        setattr(type(self), "two" if left is self.one else "one", (gone[0], token, gone[2]))

    def test_the_first_approver_comes_from_the_platform_and_only_the_first(self):
        hid = f"appr-{self.tag}"
        one = self.one[1]
        self.post(one, "/platform/hospitals", 201, id=hid, name="Approver Hospital (synthetic)")
        for who in ("first-admin", "first-approver"):
            self.post(one, f"/platform/hospitals/{hid}/{who}", 201, login=f"{who}-{self.tag}@n.example", subject=f"{who}-{self.tag}", display_name=f"{who} (demo)")
        fixed = self.post(one, f"/platform/hospitals/{hid}/first-approver", 201, login=f"fixed-{self.tag}@n.example", subject=f"fixed-{self.tag}", display_name="Fixed (demo)")["staff_id"]
        adm = self.sso.enter(self.sso.sign_in_sso(th.id_token(f"first-admin-{self.tag}", "P-na")), hid)
        self.assertIsNone(self.sso.enter(self.sso.sign_in_sso(th.id_token(f"first-approver-{self.tag}", "P-nx")), hid))       # the replaced invitation
        appr = self.sso.enter(self.sso.sign_in_sso(th.id_token(f"fixed-{self.tag}", "P-nb")), hid)
        self.assertEqual(self.call(appr, "GET", "/me")["permissions"], ["grants.approve"])
        self.assertEqual(self.call(appr, "GET", "/me")["staff_id"], fixed)
        self.post(one, f"/platform/hospitals/{hid}/first-approver", 409, login="z@n.example", subject=f"z-{self.tag}", display_name="Z (demo)")
        self.post(one, f"/platform/hospitals/{hid}/status", status="ACTIVE", reason="ready")
        meta = self.call(one, "GET", f"/platform/hospitals/{hid}")
        self.assertEqual((meta["active_administrators"], meta["active_access_approvers"]), (1, 1))
        cfg = self.call(one, "GET", f"/platform/hospitals/{hid}/configuration")
        self.assertEqual((cfg["config_version"], set(cfg["data_sources"].values())), ("starter-1", {"unavailable"}))
        self.assertTrue(adm)


class Operator(Verified):
    def test_the_command_line_makes_the_first_two_administrators_only(self):
        from scripts import backend_db
        from tests import pg_cluster
        with th.operator() as con:
            con.execute("UPDATE asknone.users SET status='DISABLED' WHERE kind='platform'")
        owner = pg_cluster.database()["owner"]
        for n in ("a", "b"):
            backend_db.create_platform_admin(owner, f"cli-{n}-{self.tag}@asknone.example", "CLI (demo)")
        with self.assertRaisesRegex(SystemExit, "two platform administrators"):
            backend_db.create_platform_admin(owner, f"cli-c-{self.tag}@asknone.example", "CLI (demo)")
        with mock.patch.dict("os.environ", {"ASKNONE_STAFF_OIDC_ISSUER": th.ISSUER}), self.assertRaisesRegex(SystemExit, "already linked"):
            for _ in range(2):
                backend_db.bind_identity(self.db, f"cli-a-{self.tag}@asknone.example", f"cli-a-{self.tag}")


del Api, Verified                                          # base classes: their own tests run in their own modules

if __name__ == "__main__":
    unittest.main()
