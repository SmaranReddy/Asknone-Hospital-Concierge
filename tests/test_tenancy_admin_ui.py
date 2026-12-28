"""The administration screens, driven as a person would, against the real API and PostgreSQL (ADR-023). Synthetic people only."""
import ast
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
        self.assertTrue(at.button(key=f"approve_{rid}").disabled)
        at.text_input(key=f"note_{rid}").set_value("checked").run()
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
        self.assertIn("32 permissions", self.said(at))
        self.assertEqual(sum(b.key.startswith("new_") for b in at.checkbox), 32)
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
        self.page(at, "Audit history")
        self.assertIn("access.revoked", self.frames(at))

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

    def test_demo_sign_in_through_the_screen_and_its_limit(self):
        from asknone_hospital.staff.service import dev_last_code
        login = f"{ADMIN}@{self.a}.example"
        with self.db.control() as con:                     # the fixture signed in moments ago; codes are limited per minute
            con.execute("UPDATE asknone.login_codes SET created_at='2020-01-01T00:00:00+00:00'")
        at = self.open(None, sso=False)
        at.text_input(key="login").set_value(login)
        self.click(at, "code_send")
        at.text_input(key="code").set_value(dev_last_code(login))
        self.click(at, "code_check")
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
                at.text_input(key=f"{kind}_{field}").set_value(value)
            self.click(at, f"{kind}_send")
            self.assertIn("Invited", self.said(at))
            self.sso.enter(self.sso.sign_in_sso(th.id_token(f"{kind}-{hid}", f"P-{kind}")), hid)
        self.ok(at.selectbox(key="hosp_pick").set_value(hid).run())
        at.radio(key="hosp_to").set_value("ACTIVE")
        at.text_input(key="hosp_why").set_value("ready")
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
