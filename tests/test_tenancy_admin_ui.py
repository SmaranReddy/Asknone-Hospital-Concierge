"""The administration screens, driven as a person would, against the real API and PostgreSQL (ADR-023). Synthetic people only."""
import ast
import re
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import apptest_compat  # noqa: F401
from tests import tenancy_helpers as th
from tests import test_tenancy_access as access
from tests.test_tenancy_rbac import ADMIN, V1

ROOT = Path(__file__).resolve().parent.parent
Base = access.Approval.__bases__[0]                        # the fixture: two hospitals with verified administrators and approvers


class Screens(Base):
    def open(self, token, door="Hospital administration", sso=True):
        """The app with somebody signed in. Streamlit's provider login is replaced; the token is a real session of the API."""
        from streamlit.testing.v1 import AppTest
        http = self.http if sso else self.demo_http

        def send(method, path, tok=None, body=None):
            r = http.request(method, V1 + path, headers={"Authorization": f"Bearer {tok}"} if tok else {}, json=body)
            return r.status_code, r.json() if "json" in r.headers.get("content-type", "") else r.text
        for p in (mock.patch("ui.admin_client.send", send), mock.patch("streamlit.user", mock.Mock(is_logged_in=sso, tokens={}, get=lambda k: k))):
            p.start()
            self.addCleanup(p.stop)
        at = AppTest.from_file(str(ROOT / "admin_app.py"), default_timeout=30)
        if token:
            at.session_state["admin_token"], at.session_state["admin_door"], at.session_state["admin_login"] = token, door, "iat|sub"
        return self.ok(at.run())

    def ok(self, at):
        self.assertEqual([e.value for e in at.exception], [])
        return at

    def page(self, at, name):
        return self.ok(at.sidebar.radio(key="admin_page").set_value(name).run())

    def field(self, kind, name):
        """A field of a form as it is open now: every opening has keys of its own (admin_console.fresh)."""
        return next(w for w in kind if (w.key or "").split("~")[0] == name)

    def click(self, at, key):
        return self.ok(at.button(key=key).click().run())

    def said(self, at):
        return " ".join(str(x.value) for kind in (at.success, at.error, at.warning, at.info, at.markdown, at.caption, at.subheader, at.title) for x in kind)

    def frames(self, at):
        return " ".join(d.value.to_string() for d in at.dataframe)

    # ------------------------------------------------------------------ hospital
    def test_invite_request_and_approve_through_the_screens(self):
        at = self.page(self.open(self.admin[self.a][1]), "Employees")
        doctor = self.role("doctor")
        for key, value in (("inv_login", f"ui-{self.tag}@x.example"), ("inv_name", "Dr UI <b>(demo)</b>"), ("inv_subject", f"ui-{self.tag}"), ("inv_reason", access.WHY)):
            at.text_input(key=key).set_value(value)
        at.multiselect(key="inv_roles").set_value([doctor])
        at.multiselect(key="inv_places").set_value([at.multiselect(key="inv_places").options and self._site(at)])
        self.click(at, "inv_send")
        self.assertIn("stays off until an access approver", self.said(at))
        self.assertIn("waiting for approval", self.frames(at))
        rid = next(r["id"] for r in self.call(self.admin[self.a][1], "GET", "/hospital/access-requests") if r["login"].startswith("ui-"))
        token = self.sso.enter(self.sso.sign_in_sso(th.id_token(f"ui-{self.tag}", "P-UI")), self.a)
        # the administrator sees the request and gets no approve button
        at = self.page(at, "Access requests")
        self.assertNotIn(f"approve_{rid}", [b.key for b in at.button])
        # the approver, on their own screen
        at = self.page(self.open(self.approver[self.a][1]), "Access requests")
        self.assertEqual([r for r in at.sidebar.radio(key="admin_page").options], ["Overview", "Access requests"])
        self.click(at, f"approve_{rid}")                   # no note, no decision
        self.assertIn("write a note first", self.said(at))
        self.assertEqual(next(r["status"] for r in self.call(self.approver[self.a][1], "GET", "/hospital/access-requests") if r["id"] == rid), "PENDING")
        at.text_input(key=f"note_{rid}").set_value("checked")
        self.click(at, f"approve_{rid}")
        self.assertIn("Decision recorded", self.said(at))
        self.assertIn("clinical.view", self.call(token, "GET", "/me")["permissions"])

    def _site(self, _at):
        return (self.call(self.admin[self.a][1], "GET", "/hospital/structure")["sites"][0]["id"], None, None)

    def test_roles_departments_audit_and_ending_access(self):
        staff_id, rid, token, _ = self.invite("nurse")
        self.approve(rid)
        at = self.open(self.admin[self.a][1])
        self.assertIn("Overview", self.said(at))
        self.page(at, "Departments")
        at.text_input(key="dept_name").set_value(f"Oncology {self.tag}")
        self.click(at, "dept_add")
        self.assertIn(f"Oncology {self.tag}", self.frames(at))
        self.page(at, "Roles")
        self.assertIn("44 permissions", self.said(at))
        self.assertEqual(sum(b.key.startswith("new_") for b in at.checkbox), 44)
        at.text_input(key="role_name").set_value(f"Night desk {self.tag}")
        at.checkbox(key="new_ops.view").set_value(True)
        self.click(at, "role_add")
        self.assertIn(f"Night desk {self.tag}", self.frames(at))
        own = self.role(ADMIN)
        self.ok(at.selectbox(key="role_pick").set_value(own).run())
        self.assertIn("somebody else has to change it", self.said(at))
        self.page(at, "Employees")
        self.ok(at.selectbox(key="emp_pick").set_value(staff_id).run())
        at.radio(key="end_what").set_value("End all patient access")
        at.text_input(key="end_reason").set_value("left the ward")
        self.click(at, "end_send")
        self.reads(token, 403)
        at = self.open(self.admin[self.a][1])              # AppTest keeps elements of the page before a rerun
        self.page(at, "Audit history")
        self.assertIn("access.revoked", self.frames(at))

    def test_nothing_chosen_for_one_person_or_hospital_is_left_for_the_next(self):
        one, two = self.invite("nurse")[0], self.invite("nurse")[0]
        at = self.page(self.open(self.admin[self.a][1]), "Employees")
        self.ok(at.selectbox(key="emp_pick").set_value(one).run())
        self.field(at.radio, "end_what").set_value("Deactivate the employee")
        self.field(at.text_input, "end_reason").set_value("left the hospital")
        self.click(at, "end_send")
        self.assertIn("tick the box to confirm", self.said(at))
        self.assertEqual(self.field(at.text_input, "end_reason").value, "left the hospital")       # refused: nothing typed is lost
        for staff_id in (two, one):
            self.ok(at.selectbox(key="emp_pick").set_value(staff_id).run())
            keys = [w.key for w in at.radio if (w.key or "").startswith("end_what")]
            self.assertNotIn("end_what", keys)             # a new field, so a browser cannot send the old choice
            self.assertEqual((self.field(at.radio, "end_what").value, self.field(at.text_input, "end_reason").value, self.field(at.checkbox, "end_sure").value),
                             ("End all patient access", "", False))
        self.assertEqual({p["status"] for p in self.call(self.admin[self.a][1], "GET", "/hospital/employees") if p["staff_id"] in (one, two)}, {"ACTIVE"})

    def test_a_form_somebody_else_changed_meanwhile_is_not_reported_as_saved(self):
        """Found by the review: the form took over the other administrator's values, sent those and said "Saved"."""
        admin = self.admin[self.a][1]
        role = {r["template"] or r["name"]: r["id"] for r in self.call(admin, "GET", "/hospital/roles")}
        staff_id = self.invite("nurse")[0]
        held = lambda: {r["id"] for p in self.call(admin, "GET", "/hospital/employees") if p["staff_id"] == staff_id for r in p["roles"]}
        before = held()
        at = self.page(self.open(admin), "Employees")
        self.ok(at.selectbox(key="emp_pick").set_value(staff_id).run())
        self.field(at.multiselect, f"roles_{staff_id}").set_value([])                                # this administrator takes every role away
        other = before | {role["receptionist"]}
        self.call(admin, "PUT", f"/hospital/employees/{staff_id}/roles", role_ids=sorted(other))     # meanwhile another one adds a role
        self.click(at, "roles_save")
        self.assertIn("nothing was saved", self.said(at))
        self.assertNotIn("Saved.", self.said(at))
        self.assertEqual(held(), other)
        self.field(at.multiselect, f"roles_{staff_id}").set_value([])                                # having seen it, the choice counts
        self.click(at, "roles_save")
        self.assertIn("Saved.", self.said(at))
        self.assertEqual(held(), set())

        rid = self.call(admin, "POST", "/hospital/roles", 201, name=f"Desk {self.tag}", permissions=["ops.view"])["id"]
        at = self.page(self.open(admin), "Roles")
        self.ok(at.selectbox(key="role_pick").set_value(rid).run())
        self.field(at.checkbox, f"{rid}_ops.view").set_value(False)
        self.field(at.checkbox, f"{rid}_config.view").set_value(True)
        self.call(admin, "PATCH", f"/hospital/roles/{rid}", permissions=["ops.view", "audit.view"])
        self.click(at, "role_save")
        self.assertIn("nothing was saved", self.said(at))
        self.assertEqual(set(next(r for r in self.call(admin, "GET", "/hospital/roles") if r["id"] == rid)["permissions"]), {"ops.view", "audit.view"})

    def test_a_role_is_deleted_only_with_its_own_confirmation(self):
        """Ticked for one role, then another one chosen and Delete pressed before the page has changed: both arrive in one run."""
        admin = self.admin[self.a][1]
        one, two = (self.call(admin, "POST", "/hospital/roles", 201, name=f"{n} {self.tag}", permissions=["ops.view"])["id"] for n in ("First", "Second"))
        ids = lambda: {r["id"] for r in self.call(admin, "GET", "/hospital/roles")} & {one, two}
        at = self.page(self.open(admin), "Roles")
        self.ok(at.selectbox(key="role_pick").set_value(one).run())
        self.ok(at.checkbox(key=f"role_sure_{one}").set_value(True).run())
        at.selectbox(key="role_pick").set_value(two)
        self.ok(at.button(key="role_delete").click().run())
        self.assertEqual(ids(), {one, two})
        self.ok(at.checkbox(key=f"role_sure_{two}").set_value(True).run())
        self.click(at, "role_delete")
        self.assertEqual(ids(), {one})

    def test_a_sent_form_is_empty_and_the_selection_stays(self):
        at = self.page(self.open(self.admin[self.a][1]), "Departments")
        self.field(at.text_input, "dept_name").set_value(f"Dermatology {self.tag}")
        self.click(at, "dept_add")
        self.assertEqual(self.field(at.text_input, "dept_name").value, "")
        dept = next(d["id"] for d in self.call(self.admin[self.a][1], "GET", "/hospital/structure")["departments"] if d["name"] == f"Dermatology {self.tag}")
        self.ok(at.selectbox(key="dept_pick").set_value(dept).run())
        self.field(at.checkbox, f"da_{dept}").set_value(False)
        self.click(at, "dept_save")
        self.assertEqual(at.selectbox(key="dept_pick").value, dept)                                 # although its label now says "closed"
        self.assertFalse(self.field(at.checkbox, f"da_{dept}").value)

    def test_a_login_that_opened_a_session_is_not_offered_again(self):
        """A reload loses the page's session. The old login must not look as if it could continue."""
        login = self.admin[self.a][2]
        token = th.id_token(f"sub-{login}", f"P-ADM-{self.a}")
        at = self.open(None)
        with mock.patch("streamlit.user", mock.Mock(is_logged_in=True, tokens={"id": token}, get=lambda k: k)):
            self.ok(at.run())
            self.click(at, "sso_go")
            self.assertIn("admin_token", at.session_state)
            from streamlit.testing.v1 import AppTest
            again = self.ok(AppTest.from_file(str(ROOT / "admin_app.py"), default_timeout=30).run())
            self.assertEqual([b.key for b in again.button], ["sso_again", "sso_other"])
            self.assertNotIn("admin_token", again.session_state)
        for claims, person, offered in (({"iat": int(time.time()) - 1200}, f"P-ADM-{self.a}", ["sso_again", "sso_other"]), ({"sub": "nobody"}, "P-NOBODY", ["sso_other"])):
            old = th.id_token(f"sub-{login}", person, **claims)               # reloaded later than the login may be old; an account AskNone does not know
            with mock.patch("streamlit.user", mock.Mock(is_logged_in=True, tokens={"id": old}, get=lambda k: k)):
                page = self.ok(AppTest.from_file(str(ROOT / "admin_app.py"), default_timeout=30).run())
                self.assertEqual([b.key for b in page.button], offered)
                self.assertEqual("second option" in self.said(page), offered == ["sso_other"])

    def test_switching_the_hospital_changes_the_permissions_and_forgets_what_was_typed(self):
        login = f"both-{self.tag}@x.example"
        th.employ(self.a, login, ADMIN)
        th.employ(self.b, login, "nurse")
        at = self.page(self.open(th.verified(self.sso, login, f"P-BOTH-{self.tag}", self.a)), "Employees")
        self.assertEqual(len(at.sidebar.radio(key="admin_page").options), 7)
        self.field(at.text_input, "inv_name").set_value("typed at A")
        at.text_input(key="emp_find").set_value("typed at A").run()
        old = at.session_state["admin_token"]
        self.ok(at.sidebar.selectbox(key=f"at_{self.a}").set_value(self.b).run())
        self.assertIn("include no administration", self.said(at))
        self.call(old, "GET", "/hospital/employees", 401)                                           # the session of the first hospital is over
        self.call(at.session_state["admin_token"], "GET", "/hospital/employees", 403)
        self.assertNotIn("typed at A", str(at.session_state.filtered_state))
        self.ok(at.sidebar.selectbox(key=f"at_{self.b}").set_value(self.a).run())
        self.assertEqual(at.sidebar.radio(key="admin_page").value, "Overview")

    def test_refusals_are_shown_and_an_ended_session_returns_to_the_sign_in(self):
        _s, rid, _t, _ = self.invite(person=f"P-ADM-{self.a}")
        at = self.page(self.open(self.approver[self.a][1]), "Access requests")
        at.text_input(key=f"note_{rid}").set_value("ok").run()
        self.click(at, f"approve_{rid}")
        self.assertIn("same person", self.said(at))
        self.sso.end(self.approver[self.a][1])
        self.ok(at.run())
        self.assertNotIn("admin_token", at.session_state)
        h, number = self.a, f"P-APP-{self.a}"              # the fixture back
        login = self.approver[h][2]
        type(self).approver[h] = (self.approver[h][0], self.sso.enter(self.sso.sign_in_sso(th.id_token(f"sub-{login}", number)), h), login)

    def test_only_the_own_hospital_and_only_administration(self):
        at = self.open(self.admin[self.a][1])
        for name in ("Overview", "Employees", "Access requests", "Departments", "Roles", "Audit history"):
            self.page(at, name)
            self.assertNotIn(self.b, self.said(at) + self.frames(at))
        nurse = self.person(self.a, "nurse", "P-UI-NURSE")[1]
        self.assertIn("no administration", self.said(self.open(nurse)))

    def test_intelligence_and_platform_usage(self):
        at = self.page(self.open(self.admin[self.a][1]), "Intelligence")
        said, shown = self.said(at), self.frames(at)
        self.assertIn("whole hospital", said)
        self.assertIn("SLA compliance", shown)
        self.assertNotIn("Amount billed", shown)
        self.ok(at.selectbox(key="intel_range").set_value("today").run())
        self.assertNotIn(self.b, self.said(at) + self.frames(at))
        login = f"ui-usage-{self.tag}@asknone.example"
        th.user(login, "platform")
        at = self.page(self.open(th.verified(self.sso, login, f"P-ui-usage-{self.tag}", kind="platform"), "AskNone platform"), "Usage")
        self.assertIn(self.b, self.frames(at))
        self.assertIn("Requests, patients and reports of a hospital are not visible here", self.said(at))

    def test_demo_sign_in_through_the_screen_and_its_limit(self):
        login = f"{ADMIN}@{self.a}.example"
        th.password(login)
        at = self.open(None, sso=False)                             # started for every network, as Streamlit does by itself
        self.assertEqual(len(at.text_input), 0)
        self.assertIn("--server.address 127.0.0.1", self.said(at))
        from streamlit import config
        before = config.get_option("server.address")
        config.set_option("server.address", "127.0.0.1")
        self.addCleanup(config.set_option, "server.address", before)
        at = self.ok(at.run())
        self.assertEqual(([x.label for x in at.text_input], [b.label for b in at.button]), (["User ID", "Password"], ["Sign in"]))      # that's it
        self.assertNotRegex(self.said(at).lower(), "code|console|demo sign-in")
        self.click(at, "sign_in_go")
        self.assertIn("Please enter", self.said(at))
        for door, password in (("Hospital administration", "wrong-password"), ("AskNone platform", th.PASSWORD)):
            at.radio(key="door").set_value(door).run()
            self.field(at.text_input, "login").set_value(login)
            self.field(at.text_input, "password").set_value(password)
            self.click(at, "sign_in_go")
            self.assertIn("not correct", self.said(at))
            self.assertNotIn("admin_token", at.session_state)
            self.assertEqual((self.field(at.text_input, "login").value, self.field(at.text_input, "password").value), (login, ""))
        at.radio(key="door").set_value("Hospital administration").run()
        self.field(at.text_input, "login").set_value(login)
        self.field(at.text_input, "password").set_value(th.PASSWORD)
        self.click(at, "sign_in_go")
        self.assertNotIn(th.PASSWORD, str(at.session_state.filtered_state))
        self.page(at, "Employees")
        self.field(at.text_input, "inv_login").set_value(f"screen-{self.tag}")
        self.field(at.text_input, "inv_name").set_value("Screen (demo)")
        self.click(at, "inv_send")
        first = re.search(r"`([a-z2-9]{4}(?:-[a-z2-9]{4}){3})`", self.said(at)).group(1)
        self.assertTrue(self.ident.sign_in_password(f"screen-{self.tag}", first)[0])
        self.assertNotIn(first, self.said(self.ok(at.run())))       # once
        self.page(at, "Access requests")
        self.assertIn("cannot be approved here", self.said(at))

    # ------------------------------------------------------------------ platform
    def test_platform_screens_from_a_new_hospital_to_its_suspension(self):
        login = f"ui-root-{self.tag}@asknone.example"
        th.user(login, "platform")
        root = th.verified(self.sso, login, f"P-ui-root-{self.tag}", kind="platform")
        at, hid = self.open(root, "AskNone platform"), f"ui-{self.tag}"
        at.text_input(key="hosp_id").set_value(hid)
        at.text_input(key="hosp_name").set_value("Screen Hospital (synthetic)")
        self.click(at, "hosp_add")
        self.assertIn("Screen Hospital", self.frames(at))
        for kind in ("first-admin", "first-approver"):
            self.ok(at.selectbox(key="hosp_pick").set_value(hid).run())
            for field, value in (("login", f"{kind}-{hid}@x.example"), ("name", f"{kind} (demo)"), ("subject", f"{kind}-{hid}")):
                self.field(at.text_input, f"{kind}_{field}").set_value(value)
            self.click(at, f"{kind}_send")
            self.assertIn("Invited", self.said(at))
            self.sso.enter(self.sso.sign_in_sso(th.id_token(f"{kind}-{hid}", f"P-{kind}")), hid)
        self.ok(at.selectbox(key="hosp_pick").set_value(hid).run())
        self.field(at.radio, "hosp_to").set_value("ACTIVE")
        self.field(at.text_input, "hosp_why").set_value("ready")
        self.click(at, "hosp_move")
        self.assertEqual(self.call(root, "GET", f"/platform/hospitals/{hid}")["status"], "ACTIVE")
        self.page(at, "Platform administrators")
        for key, value in (("adm_login", f"ui-new-{self.tag}@asknone.example"), ("adm_name", "New (demo)"), ("adm_subject", f"ui-new-{self.tag}"), ("adm_reason", "Joins the onboarding team")):
            at.text_input(key=key).set_value(value)
        self.click(at, "adm_add")
        rid = next(r["id"] for r in self.call(root, "GET", "/platform/administrator-requests") if r["login"].startswith("ui-new"))
        self.assertIn(f"withdraw_{rid}", [b.key for b in at.button])
        self.assertNotIn(f"approve_{rid}", [b.key for b in at.button])
        self.page(at, "Audit history")
        self.assertIn("platform_admin.invite_requested", self.frames(at))


class Boundaries(unittest.TestCase):
    def test_the_screens_have_no_way_to_a_database_or_to_the_services(self):
        for name in ("admin_app.py", "ui/admin_console.py", "ui/admin_client.py"):
            tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
            mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
            self.assertEqual({m for m in mods if m.split(".")[0] in ("asknone_hospital", "psycopg", "sqlite3", "fastapi")}, set(), name)
        self.assertNotIn("unsafe_allow_html", (ROOT / "ui/admin_console.py").read_text(encoding="utf-8"))
        self.assertNotIn("admin_console", (ROOT / "app.py").read_text(encoding="utf-8"))

    def test_the_backend_address_must_be_encrypted_or_local(self):
        from ui import admin_client
        for url, ok in (("https://admin.example", True), ("http://127.0.0.1:8800", True), ("http://10.0.0.5:8800", False), ("http://localhost.evil.example", False)):
            with mock.patch.dict("os.environ", {"ASKNONE_BACKEND_URL": url}):
                if ok:
                    self.assertEqual(admin_client.base_url(), url)
                else:
                    self.assertRaises(admin_client.ApiError, admin_client.base_url)


del Base

if __name__ == "__main__":
    unittest.main()
