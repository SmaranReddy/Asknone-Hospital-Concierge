"""AskNone Intelligence on the real API and a real PostgreSQL: figures against the records, who sees what, isolation, exports, saved reports (ADR-027).
Synthetic people only. The history is made by the real services (scripts/demo_history.py); expected values are counted here with SQL of their own."""
import csv
import io
import json
import re
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from xml.etree import ElementTree

import psycopg

from tests import pg_cluster, tenancy_helpers as th

V1 = "/api/v1"
UNTIL = datetime(2026, 12, 28, 9, 0, tzinfo=timezone.utc)          # Monday 14:30 in India
MADE = {}
TEAMS = {}


def world():
    if MADE.get("failed"):
        raise RuntimeError("the test hospitals could not be made; see the first error")
    if not MADE:
        MADE["failed"] = True
        from fastapi.testclient import TestClient
        from asknone_hospital import clock as clock_mod
        from asknone_hospital.tenancy.api import create_app
        from asknone_hospital.tenancy.db import PgStore
        from scripts import demo_history
        spec = clock_mod.simulation_spec(UNTIL)
        ident, MADE["people"] = th.service(), {}
        for key in ("a", "b"):
            hid = MADE[key] = th.new_hospital(f"intel{key}", patients=False)
            with th.operator() as con:                                  # on simulated time from the start: a hospital never changes its timeline
                con.execute("UPDATE asknone.tenants SET clock_spec=%s WHERE id=%s", (spec, hid))
            store = PgStore(th.db(), hid)
            store.seed_patients()
            teams = MADE["teams"] = list(store.hospital.teams)
            billing = next(t for t in teams if "illing" in t)
            other = next(t for t in teams if t != billing)
            who = {"ceo": ("executive", ()), "gm": ("general_manager", ()), "ops": ("operations_manager", ()), "head": ("department_head", (billing,)), "finance": ("finance_head", ()),
                   "hr": ("hr_manager", ()), "doctor": ("doctor", ()), "nurse": ("nurse", ()), "reception": ("receptionist", (other,)), "admin": ("hospital_super_admin", ()),
                   "approver": ("access_approver", ()), "supervisor": ("department_supervisor", (other,)), "billing": ("billing", (billing,)), "lost": ("department_head", ())}
            for name, (template, places) in who.items():
                MADE["people"][key, name] = th.employ(hid, f"{key}-{name}@intel.test", template, places)
            TEAMS.update(billing=billing, other=other)
            people = MADE["people"]
            staff = {None: [(people[key, "supervisor"], "Super (demo)")], billing: [(people[key, "billing"], "Bill (demo)")]}
            made = demo_history.generate(lambda c, h=hid: PgStore(th.db(), h, clock=c), staff, [f"PT-{n}" for n in range(1001, 1009)], UNTIL - timedelta(days=40 if key == "a" else 6), UNTIL,
                                         per_day=6, seed=7 if key == "a" else 8)
            MADE["made", key] = made
            with th.operator() as con:                                  # bills are written by the hospital's system, never by the service
                for i in range(12):
                    con.execute("INSERT INTO asknone.invoices(tenant_id,id,patient_id,issued_on,lines_json,total_inr,paid_inr,source) VALUES(%s,%s,'PT-1001',%s,'[]',%s,%s,'test')",
                                (hid, f"B-{key}-{i}", f"2026-11-{i + 1:02d}", 1000 + i, (1000 + i) if i < 6 else 0))
                con.execute("INSERT INTO asknone.invoices(tenant_id,id,patient_id,issued_on,lines_json,total_inr,paid_inr,source) VALUES(%s,%s,'PT-1002','2026-10-05','[]',77777,0,'test')", (hid, f"B-{key}-x"))
        # one person works at both hospitals, with different roles
        th.employ(MADE["a"], "both@intel.test", "executive")
        th.employ(MADE["b"], "both@intel.test", "receptionist")
        MADE.update(http=TestClient(create_app(th.db(), ident)), ident=ident, token={}, failed=False)
    return MADE


@th.needs_postgres
class Intel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = world()

    def token(self, who, key="a"):
        t = self.w["token"]
        if (who, key) not in t:
            t[who, key] = th.sign_in(self.w["ident"], f"{key}-{who}@intel.test" if who != "both" else "both@intel.test", self.w[key])
        return t[who, key]

    def call(self, who, method, path, expect_=200, raw=False, key="a", token=None, **body):
        r = self.w["http"].request(method, f"{V1}/intelligence{path}", headers={"Authorization": f"Bearer {token or self.token(who, key)}"}, json=body or None)
        self.assertEqual(r.status_code, expect_, f"{who} {method} {path}: {r.text[:400]}")
        return r if raw or r.status_code == 204 else r.json()

    def spec(self, *metrics, range="last_30_days", first=None, last=None, **more):
        span = {"key": "custom", "first": first, "last": last} if first else {"key": range}
        return {"metrics": list(metrics), "date_range": span, **more}

    def run_(self, who, *metrics, expect_=201, key="a", **more):
        return self.call(who, "POST", "/reports", expect_, key=key, spec=self.spec(*metrics, **more))

    def total(self, who, metric, **more):
        return self.run_(who, metric, **more)["sections"][0]["result"]["metrics"][0]["total"]

    def groups(self, who, metric, dim, **more):
        return {g["key"]: g["value"] for g in self.run_(who, metric, group_by=dim, **more)["sections"][0]["result"]["metrics"][0]["groups"]}

    def sql(self, text, *args):
        with th.operator() as con:
            return [tuple(r.values()) for r in con.execute(text, args).fetchall()]


class Figures(Intel):
    def test_the_replayed_history_ends_where_every_row_is(self):
        """Weeks of requests through every transition: the replay must agree with the live state of each one."""
        from asknone_hospital.tenancy.db import PgStore
        from asknone_hospital.tenancy.intelligence.facts import Facts
        made = self.w["made", "a"]
        self.assertTrue(all(made.get(k) for k in ("raised", "accepted", "deadline missed", "transferred", "resolved", "reopened")), made)
        f = Facts(PgStore(th.db(), self.w["a"]))
        self.assertGreater(len(f.requests), 150)
        self.assertEqual((f.incomplete, f.unusable, f.inconsistent), (0, 0, 0))
        self.assertEqual(sum(q.ignored for q in f.requests), 0)

    def test_totals_match_the_records(self):
        a, custom = self.w["a"], {"first": "2026-12-01", "last": "2026-12-20"}
        lo, hi = "2026-11-30T18:30:00+00:00", "2026-12-20T18:30:00+00:00"
        one = lambda q, *x: self.sql(q, a, *x)[0][0]                                                                                    # noqa: E731
        self.assertEqual(self.total("ops", "new_requests", **custom)["value"], one("SELECT count(*) FROM asknone.handoffs WHERE tenant_id=%s AND created_at>=%s AND created_at<%s", lo, hi))
        self.assertEqual(self.total("ops", "pending_requests", range="today")["value"], one("SELECT count(*) FROM asknone.handoffs WHERE tenant_id=%s AND status<>'RESOLVED'"))
        self.assertEqual(self.total("ops", "waiting_requests", range="today")["value"], one("SELECT count(*) FROM asknone.handoffs WHERE tenant_id=%s AND status='PENDING'"))
        self.assertEqual(self.total("ops", "escalations", **custom)["value"],
                         one("SELECT count(*) FROM asknone.audit_events WHERE tenant_id=%s AND event_type='handoff.escalated' AND created_at>=%s AND created_at<%s", lo, hi))
        end = "2026-12-28"
        rows = self.sql("SELECT created_at, resolved_at FROM asknone.handoffs WHERE tenant_id=%s AND status='RESOLVED' AND resolved_at>=%s", a, lo)
        minutes = [(datetime.fromisoformat(y) - datetime.fromisoformat(x)).total_seconds() / 60 for x, y in rows]
        got = self.total("ops", "resolution_time", first="2026-12-01", last=end)
        self.assertEqual((got["n"], got["value"]), (len(rows), round(sum(minutes) / len(minutes), 1)))

    def test_every_breach_the_scheduler_saw_is_a_missed_deadline(self):
        seen = {r[0] for r in self.sql("SELECT DISTINCT handoff_id FROM asknone.audit_events WHERE tenant_id=%s AND event_type='handoff.sla_breached'", self.w["a"])}
        report = self.run_("ops", "breached_requests", first="2026-11-18", last="2026-12-28")
        mine = {r for r in self.records_of(report["id"], "breached_requests")}
        self.assertLessEqual(seen, mine)

    def records_of(self, run, metric):
        return json.loads(self.sql("SELECT records_json FROM asknone.report_runs WHERE id=%s", run)[0][0])[0][metric][""]

    def test_groups_add_up_and_filters_agree_with_groups(self):
        for metric in ("new_requests", "pending_requests", "resolved_requests", "breached_requests", "escalations"):
            for dim in ("department", "category", "priority"):
                self.assertEqual(sum(self.groups("ops", metric, dim).values()), self.total("ops", metric)["value"], (metric, dim))
        by = self.groups("ops", "new_requests", "department")
        name = max(by, key=by.get)
        self.assertEqual(self.total("ops", "new_requests", filters={"department": [name]})["value"], by[name])
        self.assertEqual(sum(self.groups("ops", "new_requests", "day").values()), self.total("ops", "new_requests")["value"])
        self.assertEqual(list(self.groups("ops", "pending_requests", "week").values())[-1], self.total("ops", "pending_requests")["value"])

    def test_bills(self):
        nov = {"first": "2026-11-01", "last": "2026-11-30"}
        self.assertEqual(self.total("finance", "amount_billed", **nov)["value"], sum(range(1000, 1012)))
        self.assertEqual(self.total("finance", "amount_outstanding", **nov)["value"], sum(range(1006, 1012)))
        self.assertEqual(self.groups("finance", "bills_issued", "bill_status", **nov), {"Paid": 6, "Unpaid": 6})

    def test_what_does_not_fit_is_refused_not_ignored(self):
        for body, words in ((self.spec("patient_satisfaction"), "not available"), (self.spec("nonsense"), "does not exist"), (self.spec("employees", group_by="category"), "cannot be grouped"),
                            (self.spec("appointments", filters={"department": [TEAMS["billing"]]}), "cannot be filtered"), (self.spec("new_requests", filters={"department": ["Elsewhere"]}), "does not exist"),
                            (self.spec("employees", comparison="previous"), "no earlier period"), (self.spec("new_requests", visualization="line"), "grouping"),
                            (self.spec("accepted_requests", group_by="employee", sort="highest"), "not a ranking"), (self.spec("new_requests", range="this_century"), "period"),
                            (self.spec("resolution_time", group_by="department", visualization="donut"), "parts of a whole")):
            self.assertIn(words, self.call("gm", "POST", "/reports", 422, spec=body)["detail"], body)
        self.call("gm", "POST", "/reports", 422, spec=self.spec("new_requests"), hospital_id=self.w["b"])          # a hospital cannot be named
        self.call("gm", "POST", "/reports", 422, spec={**self.spec("new_requests"), "tenant_id": self.w["b"]})
        self.call("gm", "POST", "/reports", 422, spec={**self.spec("new_requests"), "sql": "SELECT 1"})


class Rights(Intel):
    SEES = {"ceo": {"requests", "sla", "escalation", "flow", "finance", "staffing"}, "gm": {"requests", "sla", "escalation", "workforce", "flow", "finance", "staffing"},
            "ops": {"requests", "sla", "escalation", "workforce", "flow", "staffing"}, "finance": {"finance"}, "hr": {"staffing", "admin"}, "admin": {"requests", "sla", "escalation", "flow", "staffing", "admin"}}

    def test_areas_by_role(self):
        for who, areas in self.SEES.items():
            self.assertEqual({m["domain"] for m in self.call(who, "GET", "/catalogue")["metrics"]}, areas, who)
        for path in ("/catalogue", "/overview", "/reports", "/saved"):
            self.call("approver", "GET", path, 403)
        self.call("approver", "POST", "/ask", 403, question="How many requests this week?")

    def test_every_refusal_is_on_the_server(self):
        for who, metric in (("ceo", "owned_requests"), ("ceo", "admin_actions"), ("ops", "amount_billed"), ("finance", "new_requests"), ("hr", "new_requests"), ("hr", "amount_billed"), ("doctor", "new_requests"),
                            ("doctor", "amount_billed"), ("reception", "amount_billed"), ("reception", "pending_requests"), ("admin", "amount_billed"), ("head", "amount_billed"), ("head", "employees")):
            self.run_(who, metric, expect_=403)
        self.run_("ceo", "resolved_requests", group_by="employee", expect_=403)
        self.run_("ceo", "resolved_requests", filters={"employee": [self.w["people"]["a", "billing"]]}, expect_=403)

    def test_a_department_head_sees_the_own_department_only(self):
        mine, team = self.groups("head", "new_requests", "department"), TEAMS["billing"]
        self.assertEqual(set(mine), {team})
        self.assertEqual(mine[team], self.groups("ops", "new_requests", "department")[team])
        self.assertEqual(self.total("head", "new_requests")["value"], mine[team])
        self.run_("head", "new_requests", filters={"department": [TEAMS["other"]]}, expect_=403)
        self.assertEqual([o["value"] for o in self.call("head", "GET", "/catalogue")["options"]["department"]], [team])
        self.call("head", "GET", f"/overview?department={TEAMS['other']}", 403)

    def test_no_department_means_nothing_not_everything(self):
        self.assertIn("not placed in a department", self.run_("lost", "new_requests", expect_=403)["detail"])
        self.assertTrue(all(m["scope"] == "own" for m in self.call("lost", "GET", "/catalogue")["metrics"]))
        for s in self.call("lost", "GET", "/overview")["sections"]:
            for m in s["result"]["metrics"]:
                self.assertEqual((m["total"]["n"], m["left_out"]), (0, []), m["name"])

    def test_what_was_left_out_is_limited_like_what_was_counted(self):
        fewer = 0
        for metric in ("time_to_accept", "first_response_time", "sla_compliance", "resolve_sla_compliance"):
            row = lambda who, **k: self.run_(who, metric, first="2026-11-18", last="2026-12-28", **k)["sections"][0]["result"]["metrics"][0]["left_out"]      # noqa: E731
            mine, theirs, everyone = row("head"), row("ops", filters={"department": [TEAMS["billing"]]}), row("ops")
            self.assertEqual(mine, theirs, metric)
            fewer += sum(x["n"] for x in mine) < sum(x["n"] for x in everyone)
        self.assertGreaterEqual(fewer, 2)

    def test_bill_details_of_some_patients_are_not_all_bills(self):
        """A care coordinator reads the bills of the own patients. Together with a hospital-wide figure that must not open every bill."""
        a = self.w["a"]
        s = th.employ(a, "a-two@intel.test", "care_coordinator")
        with th.operator() as con:
            con.execute("INSERT INTO asknone.membership_roles(tenant_id,staff_id,role_id,granted_by,granted_at) SELECT %s,%s,id,'test',%s FROM asknone.roles WHERE tenant_id=%s AND template='executive'",
                        (a, s, th.NOW, a))
        token = th.sign_in(self.w["ident"], "a-two@intel.test", a)
        self.assertIn("patient.view_financial", self.w["http"].get(f"{V1}/me", headers={"Authorization": f"Bearer {token}"}).json()["permissions"])
        self.call(None, "POST", "/reports", 422, token=token, spec=self.spec("amount_billed", first="2026-10-05", last="2026-10-05"))

    def test_without_approved_access_there_are_no_figures_either(self):
        """The report permissions need no approval of their own, but the departments a person counts for do: nobody gets figures by being placed somewhere."""
        a = self.w["a"]
        th.employ(a, "a-new@intel.test", "department_head", (TEAMS["billing"],), approved=False)
        token = th.sign_in(self.w["ident"], "a-new@intel.test", a)
        self.call(None, "POST", "/reports", 403, token=token, spec=self.spec("new_requests", group_by="department"))
        self.assertEqual(self.call(None, "GET", "/catalogue", token=token)["options"]["department"], [])

    def test_own_work(self):
        nurse = self.total("nurse", "accepted_requests")
        self.assertEqual(nurse["value"], 0)
        staff = self.w["people"]["a", "billing"]
        mine = self.total("billing", "accepted_requests", first="2026-12-01", last="2026-12-28")["value"]
        theirs = self.groups("gm", "accepted_requests", "employee", first="2026-12-01", last="2026-12-28")
        self.assertEqual(mine, theirs[staff])
        self.assertGreater(len(theirs), 1)
        self.assertEqual(set(self.groups("billing", "accepted_requests", "employee", first="2026-12-01", last="2026-12-28")), {staff})        # without the workload permission: nobody else

    def test_bills_without_access_to_bills(self):
        nov = {"first": "2026-11-01", "last": "2026-11-30"}
        self.assertEqual(self.total("ceo", "amount_billed", **nov)["value"], sum(range(1000, 1012)))
        self.run_("ceo", "amount_billed", expect_=422)                                                 # a running window, compared tomorrow, gives one bill away
        self.run_("ceo", "amount_billed", first="2026-11-01", last="2026-11-29", expect_=422)
        self.run_("ceo", "amount_billed", group_by="bill_status", **nov, expect_=422)
        two = self.run_("ceo", "amount_billed", first="2026-10-01", last="2026-11-30")["sections"][0]["result"]["metrics"][0]          # October holds one bill
        self.assertEqual(two["total"]["value"], sum(range(1000, 1012)))
        self.assertIn("too few bills", two["left_out"][0]["why"])
        self.assertNotIn("77777", json.dumps(two))
        self.assertIsNone(self.total("ceo", "amount_billed", first="2026-10-01", last="2026-10-31")["value"])
        self.assertEqual(self.total("finance", "amount_billed", first="2026-10-01", last="2026-10-31")["value"], 77777)

    def test_billing_is_compared_by_whole_months(self):
        """30 days before November begin on 2 October: taken from the figure for October, that would give away the bills of the 1st."""
        got = self.run_("ceo", "amount_billed", first="2026-11-01", last="2026-11-30", comparison="previous")["sections"][0]["result"]
        self.assertEqual((got["comparison"]["first"], got["comparison"]["last"]), ("2026-10-01", "2026-10-31"))
        self.assertNotIn("77777", json.dumps(got))
        self.run_("ceo", "amount_billed", first="2026-12-01", last="2026-12-31", expect_=422)            # not over yet

    def test_people_are_not_ranked(self):
        for by, metric in (("doctor", "visits"), ("employee", "owned_requests")):
            self.assertIn("not a ranking", self.run_("gm", metric, group_by=by, sort="highest", expect_=422)["detail"])

    def test_a_hidden_month_is_not_a_zero(self):
        self.assertEqual(self.total("ceo", "bills_issued", first="2026-10-01", last="2026-10-31"), {"value": None, "n": 0, "text": "Not shown"})
        m = self.run_("ceo", "bills_issued", first="2026-10-01", last="2026-11-30", group_by="month")["sections"][0]["result"]["metrics"][0]
        self.assertEqual([(g["key"], g["text"]) for g in m["groups"]], [("2026-10-01", "Not shown"), ("2026-11-01", "12")])
        self.assertEqual(self.total("ceo", "bills_issued", first="2026-09-01", last="2026-09-30")["value"], 0)       # and an empty month is one

    def test_all_figures_of_a_report_have_the_same_groups(self):
        """Also the ones that only the second figure has: the screen and the files show them side by side."""
        rows = self.run_("ops", "overdue_requests", "new_requests", "sla_compliance", group_by="department", first="2026-11-18", last="2026-12-28")["sections"][0]["result"]["metrics"]
        keys = [[g["key"] for g in m["groups"]] for m in rows]
        self.assertTrue(keys[0] == keys[1] == keys[2] and len(set(keys[0])) == len(keys[0]))
        for m in rows:
            alone = {g["key"]: g["value"] for g in self.run_("ops", m["id"], group_by="department", first="2026-11-18", last="2026-12-28")["sections"][0]["result"]["metrics"][0]["groups"]}
            self.assertEqual({g["key"]: g["value"] for g in m["groups"]}, {k: alone.get(k, 0 if m["unit"] == "count" else None) for k in keys[0]})
        self.assertGreater(len(keys[0]), len([g for g in rows[0]["groups"] if g["n"]]))

    def test_records_behind_a_figure_need_their_own_permission(self):
        run = self.run_("ops", "pending_requests", range="today")["id"]
        got = self.call("ops", "GET", f"/reports/{run}/records?metric=pending_requests")
        self.assertEqual((got["rows"], got["withheld"]), ([], got["total"]))
        self.assertGreater(got["total"], 0)
        run = self.run_("supervisor", "pending_requests", range="today", group_by="department")
        got = self.call("supervisor", "GET", f"/reports/{run['id']}/records?metric=pending_requests")
        self.assertEqual((got["shown"], got["withheld"]), (got["total"], 0))
        g = run["sections"][0]["result"]["metrics"][0]["groups"][0]
        part = self.w["http"].get(
            f"{V1}/intelligence/reports/{run['id']}/records", params={"metric": "pending_requests", "group": g["key"]}, headers={"Authorization": f"Bearer {self.token('supervisor')}"}).json()
        self.assertEqual(part["total"], g["value"])
        self.call("supervisor", "GET", f"/reports/{run['id']}/records?metric=pending_requests&group=x", 404)

    def test_a_result_closes_when_the_permission_goes(self):
        a = self.w["a"]
        head = th.employ(a, "a-moves@intel.test", "department_head", (TEAMS["billing"],))
        token = th.sign_in(self.w["ident"], "a-moves@intel.test", a)
        run = self.call(None, "POST", "/reports", 201, token=token, spec=self.spec("new_requests"))["id"]
        saved = self.call(None, "POST", "/saved", 201, token=token, name="Mine", spec=self.spec("new_requests"))["id"]
        self.call(None, "GET", f"/reports/{run}/file?format=csv", 200, token=token, raw=True)
        with th.operator() as con:                                                                     # the person moves to another department
            con.execute("UPDATE asknone.staff_placements SET department_id=(SELECT id FROM asknone.departments WHERE tenant_id=%s AND team=%s) WHERE tenant_id=%s AND staff_id=%s", (a, TEAMS["other"], a, head))
        for path in ("", "/file?format=pdf", "/records?metric=new_requests"):
            self.call(None, "GET", f"/reports/{run}{path}", 403, token=token)
        self.assertFalse(self.call(None, "GET", "/reports", token=token)[0]["opens"])
        self.call(None, "POST", f"/saved/{saved}/run", 403, token=token)                               # the new department is not approved yet
        th.approve(a, head)
        again = self.call(None, "POST", f"/saved/{saved}/run", 201, token=token)                       # a definition runs with today's permissions
        self.call(None, "GET", f"/reports/{run}", 403, token=token)
        self.assertNotIn(TEAMS["billing"], again["scope_text"])
        with th.operator() as con:
            con.execute("DELETE FROM asknone.membership_roles WHERE tenant_id=%s AND staff_id=%s", (a, head))
        self.call(None, "POST", f"/saved/{saved}/run", 403, token=token)

    def test_export_is_a_permission_of_its_own(self):
        run = self.run_("nurse", "accepted_requests")["id"]
        self.call("nurse", "GET", f"/reports/{run}/file?format=csv", 403)


class Isolation(Intel):
    def test_two_hospitals_never_mix(self):
        for key in ("a", "b"):
            n = self.sql("SELECT count(*) FROM asknone.handoffs WHERE tenant_id=%s", self.w[key])[0][0]
            self.assertEqual(self.total("ops", "new_requests", key=key, first="2026-10-01", last="2026-12-28")["value"], n)
        self.assertNotEqual(self.w["made", "a"]["raised"], self.w["made", "b"]["raised"])

    def test_reports_and_saved_reports_belong_to_one_person_in_one_hospital(self):
        run = self.run_("ops", "new_requests")["id"]
        saved = self.call("ops", "POST", "/saved", 201, name="Weekly", spec=self.spec("new_requests"))["id"]
        for who, key in (("ops", "b"), ("gm", "a"), ("ceo", "b")):
            self.call(who, "GET", f"/reports/{run}", 404, key=key)
            self.call(who, "GET", f"/reports/{run}/file?format=xlsx", 404, key=key)
            self.call(who, "GET", f"/reports/{run}/records?metric=new_requests", 404, key=key)
            self.call(who, "DELETE", f"/reports/{run}", 404, key=key)
            self.call(who, "POST", f"/saved/{saved}/run", 404, key=key)
            self.call(who, "PUT", f"/saved/{saved}", 404, key=key, name="x", spec=self.spec("new_requests"))
            self.call(who, "DELETE", f"/saved/{saved}", 404, key=key)
        self.call("ops", "GET", f"/reports/{run}")

    def test_the_active_hospital_decides(self):
        ident, one = self.w["ident"], None
        token = th.sign_in(ident, "both@intel.test", self.w["a"])
        self.assertIn("finance", {m["domain"] for m in self.call(None, "GET", "/catalogue", token=token)["metrics"]})
        run = self.call(None, "POST", "/reports", 201, token=token, spec=self.spec("new_requests"))["id"]
        one = self.w["http"].post(f"{V1}/me/hospital", headers={"Authorization": f"Bearer {token}"}, json={"hospital_id": self.w["b"]}).json()["token"]
        self.assertEqual({m["domain"] for m in self.call(None, "GET", "/catalogue", token=one)["metrics"]} & {"finance", "staffing"}, set())
        self.call(None, "GET", f"/reports/{run}", 404, token=one)
        self.call(None, "GET", f"/reports/{run}", 401, token=token)

    def test_the_database_refuses_when_the_application_forgets(self):
        """Raw SQL as the service's own role, without the application's tenant filter."""
        self.run_("ops", "new_requests")
        self.call("ops", "POST", "/saved", 201, name="RLS", spec=self.spec("new_requests"))
        with psycopg.connect(pg_cluster.database()["app"]) as con:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                con.execute("SELECT * FROM asknone.report_runs")
            con.rollback()
            con.execute("SELECT set_config('app.tenant_id', %s, true)", (self.w["b"],))
            for t in ("report_runs", "saved_reports", "handoffs", "invoices"):
                self.assertEqual(con.execute(f"SELECT count(*) FROM asknone.{t} WHERE tenant_id=%s", (self.w["a"],)).fetchone()[0], 0, t)
            self.assertEqual(con.execute("DELETE FROM asknone.report_runs WHERE tenant_id=%s", (self.w["a"],)).rowcount, 0)
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                con.execute("UPDATE asknone.report_runs SET title='changed'")                                                          # a generated report never changes
            con.rollback()
            con.execute("SELECT set_config('app.tenant_id', %s, true)", (self.w["b"],))
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                con.execute("INSERT INTO asknone.saved_reports(tenant_id,id,staff_id,name,spec_json,created_at,updated_at) VALUES(%s,'x',%s,'x','{}','x','x')", (self.w["a"], self.w["people"]["a", "ops"]))
        with psycopg.connect(pg_cluster.database()["control"]) as con:                                                                 # nor may the platform role read reports
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                con.execute("SELECT * FROM asknone.report_runs")

    def test_a_platform_administrator_sees_adoption_only(self):
        th.user("plat@intel.test", "platform")
        token = th.sign_in(self.w["ident"], "plat@intel.test", kind="platform")
        got = self.w["http"].get(f"{V1}/platform/usage", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(got.status_code, 200, got.text)
        mine = next(h for h in got.json()["hospitals"] if h["id"] == self.w["a"])
        self.assertGreater(mine["active_employees"], 10)
        self.assertNotIn("requests", got.text)
        for path in ("catalogue", "overview", "reports"):
            self.assertIn(self.w["http"].get(f"{V1}/intelligence/{path}", headers={"Authorization": f"Bearer {token}"}).status_code, (401, 403))
        self.assertIn(self.w["http"].get(f"{V1}/platform/usage", headers={"Authorization": f"Bearer {self.token('admin')}"}).status_code, (401, 403))


class Overview(Intel):
    def test_every_role_gets_a_dashboard_of_its_own(self):
        for who in ("ceo", "gm", "ops", "head", "finance", "hr", "doctor", "nurse", "reception", "admin", "supervisor", "billing"):
            got = self.call(who, "GET", "/overview?range=last_30_days")
            allowed = {m["id"] for m in self.call(who, "GET", "/catalogue")["metrics"]}
            shown = {m["id"] for s in got["sections"] for m in s["result"]["metrics"]}
            self.assertTrue(shown, who)
            self.assertLessEqual(shown, allowed, who)

    def test_a_department_filter_says_where_it_does_not_apply(self):
        got = self.call("gm", "GET", f"/overview?department={TEAMS['billing']}")
        for s in got["sections"]:
            limited = any(f["key"] == "department" for f in s["result"]["filters"])
            self.assertTrue(limited or s["note"], s["title"])

    def test_the_overview_does_not_fill_the_history(self):
        before = len(self.call("ceo", "GET", "/reports"))
        for _ in range(7):
            self.call("ceo", "GET", "/overview?range=today")
        self.assertEqual(len(self.call("ceo", "GET", "/reports")), before)
        self.assertLessEqual(self.sql("SELECT count(*) FROM asknone.report_runs WHERE staff_id=%s AND kind='overview'", self.w["people"]["a", "ceo"])[0][0], 5)


class Files(Intel):
    def setUp(self):
        self.report = self.call("gm", "POST", "/reports", 201, title="Billing & requests <Dec>", spec=self.spec("new_requests", "resolution_time", "sla_compliance", group_by="department", comparison="previous"))

    def file(self, fmt, run=None, who="gm"):
        r = self.call(who, "GET", f"/reports/{run or self.report['id']}/file?format={fmt}", raw=True)
        self.assertIn("attachment", r.headers["content-disposition"])
        self.assertEqual(r.headers["cache-control"], "no-store")
        return r.content

    def shown(self):
        return [(m["name"], label, f["text"], f["value"]) for m in self.report["sections"][0]["result"]["metrics"] for label, f in [("Total", m["total"]), *((g["label"], g) for g in m["groups"])]]

    def test_csv_has_exactly_the_figures_of_the_screen(self):
        rows = list(csv.reader(io.StringIO(self.file("csv").decode("utf-8-sig"))))
        at = next(i for i, r in enumerate(rows) if r and r[0] == "Section")
        body = rows[at + 1:rows.index([], at)]
        self.assertEqual([(r[1], r[2], r[3], r[4]) for r in body], [(a, b, c, "" if d is None else str(d)) for a, b, c, d in self.shown()])
        head = dict(r[:2] for r in rows[:at] if len(r) > 1)
        self.assertLessEqual({"Hospital", "Report", "Generated", "Period", "Filters", "Source", "Data", "Please note"}, set(head))
        self.assertIn("Synthetic", head["Data"])

    def test_excel(self):
        with zipfile.ZipFile(io.BytesIO(self.file("xlsx"))) as z:
            self.assertIsNone(z.testzip())
            for n in z.namelist():
                ElementTree.fromstring(z.read(n))
            sheet = ElementTree.fromstring(z.read("xl/worksheets/sheet1.xml"))
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        self.assertEqual(sheet.findall(".//m:f", ns), [])
        rows = [{c.get("r")[0]: (c.findtext("m:v", None, ns) or c.findtext("m:is/m:t", None, ns)) for c in r.findall("m:c", ns)} for r in sheet.findall(".//m:row", ns)][1:]
        self.assertEqual([(r["B"], r["C"], r["D"], r.get("E")) for r in rows], [(a, b, c, None if d is None else str(d)) for a, b, c, d in self.shown()])

    def test_pdf(self):
        data = self.file("pdf")
        self.assertTrue(data.startswith(b"%PDF-1.4") and data.endswith(b"%%EOF"))
        text = b" ".join(re.findall(rb"\((.*?)(?<!\\)\) Tj", data)).decode("cp1252")
        for m in self.report["sections"][0]["result"]["metrics"]:
            self.assertIn(m["total"]["text"], text)
        for words in ("SYNTHETIC DEMO DATA", "What the figures mean", "Page 1"):
            self.assertIn(words, text)

    def test_a_file_shows_the_report_not_the_present(self):
        first = self.file("csv")
        self.call("ops", "POST", "/saved", 201, name="Later", spec=self.spec("new_requests"))
        self.assertEqual(first, self.file("csv"))                                                        # the same stored result, byte for byte, whatever has happened since

    def test_formulas_stay_text(self):
        from asknone_hospital.tenancy.intelligence import export
        for bad in ("=1+1", "+1", "-1", "@SUM(A1)", " =1", "\t=1", "\r=1", "|cmd", "＝1"):
            self.assertTrue(export.safe(bad).startswith("'"), repr(bad))
        self.assertEqual((export.safe("Billing"), export.safe(-5)), ("Billing", -5))
        evil = '=HYPERLINK("http://x","y")'
        run = self.call("gm", "POST", "/reports", 201, title=evil, spec=self.spec("new_requests"))["id"]
        for row in csv.reader(io.StringIO(self.file("csv", run).decode("utf-8-sig"))):
            for cell in row:
                self.assertFalse(cell.startswith(("=", "+", "@")), cell)
        with zipfile.ZipFile(io.BytesIO(self.file("xlsx", run))) as z:
            self.assertNotIn(b"<f>", z.read("xl/worksheets/sheet1.xml") + z.read("xl/worksheets/sheet3.xml"))

    def test_an_overview_file_says_what_each_part_covers(self):
        """With a department chosen, appointments still cover the hospital and billing a whole month: every row and every part of the PDF has to say so."""
        doc = self.call("ceo", "GET", "/overview?range=last_30_days&department=" + quote(TEAMS["billing"]))
        kinds = set()
        body = list(csv.reader(io.StringIO(self.file("csv", doc["id"], "ceo").decode("utf-8-sig"))))
        pdf = self.file("pdf", doc["id"], "ceo").decode("latin-1")
        for sec in doc["sections"]:
            r = sec["result"]
            filters = "; ".join(f"{f['name']}: {', '.join(f['values'])}" for f in r["filters"]) or "None"
            rows = [x for x in body if x and x[0] == sec["title"] and x[2] == "Total"]
            self.assertEqual([(x[1], x[3]) for x in rows], [(m["name"], m["total"]["text"]) for m in r["metrics"]], sec["title"])
            for x in rows:
                self.assertTrue(x[13].startswith(f"{r['period']['first']} to {r['period']['last']}") and x[15] == filters, (sec["title"], x))
                self.assertIn(sec["note"], x[12])
            self.assertIn(f"{r['period']['first']} to {r['period']['last']}", pdf)
            kinds.add((filters, r["period"]["first"]))
        self.assertGreaterEqual(len(kinds), 3)
        self.assertIn("Complete last month", pdf)
        self.assertIn("Not limited to the chosen department", pdf)
        self.assertIn("not the same for all parts", dict(x[:2] for x in body if len(x) > 1)["Filters"])

    def test_exports_are_audited(self):
        self.file("csv")
        got = self.sql("SELECT details FROM asknone.audit_events WHERE tenant_id=%s AND event_type='report.exported' ORDER BY id DESC LIMIT 1", self.w["a"])[0][0]
        self.assertEqual((json.loads(got)["report"], json.loads(got)["format"]), (self.report["id"], "csv"))


class Saved(Intel):
    def test_save_change_run_delete(self):
        s = self.call("ops", "POST", "/saved", 201, name="Pending by department", description="Monday meeting", spec=self.spec("pending_requests", group_by="department"))
        self.assertEqual(s["spec"]["group_by"], "department")
        s = self.call("ops", "PUT", f"/saved/{s['id']}", name="Overdue", spec=self.spec("overdue_requests"))
        self.assertEqual(s["metrics"], ["Overdue requests"])
        run = self.call("ops", "POST", f"/saved/{s['id']}/run", 201)
        self.assertEqual(run["title"], "Overdue")
        self.assertEqual(self.call("ops", "GET", "/reports")[0]["id"], run["id"])
        self.assertEqual(self.call("ops", "GET", f"/reports/{run['id']}")["sections"], run["sections"])
        self.call("ops", "DELETE", f"/reports/{run['id']}", 204)
        self.call("ops", "GET", f"/reports/{run['id']}", 404)
        self.call("ops", "DELETE", f"/saved/{s['id']}", 204)
        self.call("ops", "POST", f"/saved/{s['id']}/run", 404)
        self.call("ops", "POST", "/saved", 403, name="No", spec=self.spec("amount_billed"))


if __name__ == "__main__":
    unittest.main()
