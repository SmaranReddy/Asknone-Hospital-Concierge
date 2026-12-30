"""The patient desk, the website chat and the demo seed on the real HTTP API (ADR-024). Synthetic people only."""
import json
import os
import re
import threading
import unittest
import unittest.mock
import warnings
from datetime import datetime, timedelta, timezone

import psycopg

from asknone_hospital import clock as clock_mod, hospital_config
from asknone_hospital.auth.otp import dev_last_code

from tests import pg_cluster, tenancy_helpers as th

V1, MAA, SUN = "/api/v1", "maa-ent-hospitals", "sunrise-ent-clinic"
KAVITHA, KAVITHA_PHONE = "PT-1001", "+13125550101"
START = datetime(2026, 12, 30, 4, 35, tzinfo=timezone.utc)       # Wednesday 10:05 in Chennai: every clinic is open
MADE = {}


def world():
    """One seeded database per test process: MAA ENT and Sunrise ENT on a fixed Wednesday morning."""
    if not MADE:
        from fastapi.testclient import TestClient
        from asknone_hospital.tenancy.api import create_app
        from asknone_hospital.tenancy.db import PgStore
        from scripts import seed_hospital_demo
        warnings.simplefilter("ignore")
        urls, ident = pg_cluster.database(), th.service()
        MADE["first"] = seed_hospital_demo.seed(th.db(), urls["owner"], clock_spec=clock_mod.simulation_spec(START))
        with th.db().control() as con:                     # as seeded: other tests give these people the password of the tests
            MADE["passwords"] = {r["login"]: r["password_hash"] for r in con.execute(
                "SELECT u.login, p.password_hash FROM asknone.users u JOIN asknone.user_passwords p ON p.user_id=u.id WHERE p.set_by='demo seed'").fetchall()}
        MADE.update(urls=urls, http=TestClient(create_app(th.db(), ident)), ident=ident, store={h: PgStore(th.db(), h) for h in (MAA, SUN)}, token={})
    return MADE


@th.needs_postgres
class Desk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        w = world()
        cls.http, cls.ident, cls.store = w["http"], w["ident"], w["store"][MAA]

    def staff(self, who, hospital=None):
        key = (who, hospital)
        if key not in MADE["token"]:
            MADE["token"][key] = th.sign_in(self.ident, who if who.startswith("sunrise-") else f"maa-{who}", hospital or MAA)
        return MADE["token"][key]

    def patient(self, phone=KAVITHA_PHONE, hospital=MAA):
        """Through the real code, once per number (the limits of the sign-in stay as they are)."""
        key = (phone, hospital)
        if key not in MADE["token"]:
            door = f"/h/{hospital}/patient"
            self.call(None, "POST", f"{door}/auth/code", 202, phone=phone)
            MADE["token"][key] = self.call(None, "POST", f"{door}/auth/verify", phone=phone, code=dev_last_code(phone))["token"]
        return MADE["token"][key]

    def call(self, token, method, path, expect_=200, raw=False, **body):
        r = self.http.request(method, V1 + path, headers={"Authorization": f"Bearer {token}"} if token else {}, json=body or None)
        self.assertEqual(r.status_code, expect_, f"{method} {path}: {r.text[:300]}")
        return r if raw else r.json()

    def slot(self, doctor="DR-MAA-1", days=2, nth=0):
        """A free time of a day the doctor works, `days` or more days ahead."""
        rec = self.staff("reception")
        for d in self.call(rec, "GET", f"/desk/availability?doctor_id={doctor}")[doctor][days:]:
            if d["free"] > nth:
                return self.call(rec, "GET", f"/desk/slots?doctor_id={doctor}&day={d['day']}")[nth]
        self.fail("no free time")

    def conversation(self, token, hospital=MAA):
        return self.call(token, "POST", f"/h/{hospital}/patient/conversations", 201)["id"]


class OpenDemo(Desk):
    """The presenter's chat without a code (ADR-026): only when switched on, only for a synthetic hospital, never in production."""
    ON = {"ASKNONE_DEMO_PICKER": "1"}

    def enter(self, expect_=200, hospital=MAA, **body):
        return self.call(None, "POST", f"/h/{hospital}/patient/auth/demo", expect_, **(body or {"who": ""}))

    def test_off_by_default(self):
        self.assertFalse(self.call(None, "GET", f"/h/{MAA}/site")["open_demo"])
        self.enter(401)
        self.enter(401, who="ENT0345678")

    def test_opens_the_example_patient_and_another_one(self):
        with unittest.mock.patch.dict("os.environ", self.ON):
            self.assertTrue(self.call(None, "GET", f"/h/{MAA}/site")["open_demo"])
            for body in ({}, {"who": "ENT0345678"}, {"who": KAVITHA_PHONE}):
                token = self.enter(**body)["token"]
                self.assertEqual(self.call(token, "GET", f"/h/{MAA}/patient/home")["patient"]["uhid"], "ENT0345678")
            for who in ("ENT9999999", "+1 312 555 0199", "PT-1001", "nonsense"):
                self.enter(404, who=who)
            other = self.enter(hospital=SUN)["token"]                                   # each hospital has its own example
            self.assertEqual(self.call(other, "GET", f"/h/{SUN}/patient/home")["patient"]["uhid"], "SUN0001001")
            self.call(other, "GET", f"/h/{MAA}/patient/home", 401)
            self.call(token, "GET", "/desk/patients", 401)                              # a patient's session, nothing more

    def test_never_in_production_and_only_with_registration_details(self):
        from asknone_hospital.tenancy import profiles
        from asknone_hospital.tenancy.db import PgStore
        with unittest.mock.patch.dict("os.environ", self.ON):
            self.assertTrue(profiles.open_demo(self.store))
            with unittest.mock.patch.dict("os.environ", {"ASKNONE_ENV": "production"}):
                self.assertFalse(profiles.open_demo(self.store))
            self.assertFalse(profiles.open_demo(PgStore(th.db(), th.new_hospital())))   # the older demo registry


class Seed(Desk):
    def test_the_accounts_of_the_runbook_work_and_the_password_is_nowhere_else(self):
        """The runbook is where the presenter reads the public demo password; only hashes are in the code, the fixtures and the database."""
        import subprocess
        from asknone_hospital.tenancy import passwords
        book = (hospital_config.ROOT / "DEMO_RUNBOOK.md").read_text(encoding="utf-8").split("# Part B")[0]
        public = re.search(r"Password for all of them: `([^`]+)`", book).group(1)
        listed = set(re.findall(r"^\| `((?:maa|sunrise|platform|relief)-[a-z-]+)`", book, re.M))
        self.assertEqual(listed, set(MADE["passwords"]))
        for login, stored in MADE["passwords"].items():
            self.assertTrue(passwords.matches(public, stored), login)
        found = subprocess.run(["git", "grep", "-l", "-F", public], cwd=hospital_config.ROOT, capture_output=True, text=True).stdout.split()
        self.assertLessEqual(set(found), {"DEMO_RUNBOOK.md"})

    def test_a_second_run_adds_nothing(self):
        from scripts import seed_hospital_demo
        tables = ("patients", "patient_profiles", "visits", "appointments", "queue_tokens", "clinical_entries", "reports", "invoices", "prescriptions", "handoffs", "messages",
                  "memberships", "staff_placements", "access_grants", "care_team", "slots")

        def counts():
            with pg_cluster.superuser(MADE["urls"]) as c:
                return {t: c.execute(f"SELECT count(*) FROM asknone.{t} WHERE tenant_id = ANY(%s)", ([MAA, SUN],)).fetchone()[0] for t in tables}
        before = counts()
        again = seed_hospital_demo.seed(th.db(), MADE["urls"]["owner"])
        self.assertEqual(counts(), before)
        self.assertTrue(all(before.values()), before)
        self.assertEqual({h: v["new_day"] for h, v in again.items()}, {MAA: False, SUN: False})
        self.assertEqual({h: v["patients"] for h, v in MADE["first"].items()}, {MAA: 24, SUN: 3})

    def test_a_later_run_gives_no_access_back_and_approves_nothing(self):
        """The launcher seeds at every start. What an administrator changed in between stays changed."""
        from scripts import seed_hospital_demo
        gone, waiting = "SELECT count(*) FROM asknone.membership_roles WHERE tenant_id=%s AND staff_id=%s", "SELECT count(*) FROM asknone.access_grants WHERE tenant_id=%s AND staff_id=%s"
        with psycopg.connect(MADE["urls"]["admin"], autocommit=True) as c:
            people = {t: c.execute("SELECT mr.staff_id, mr.role_id FROM asknone.membership_roles mr JOIN asknone.roles r ON r.tenant_id=mr.tenant_id AND r.id=mr.role_id WHERE mr.tenant_id=%s "
                                   "AND r.template=%s ORDER BY mr.staff_id", (SUN, t)).fetchone() for t in ("access_approver", "hospital_super_admin")}
            (approver, role), (admin, _r) = people["access_approver"], people["hospital_super_admin"]
            doctor = c.execute("SELECT id FROM asknone.roles WHERE tenant_id=%s AND template='doctor'", (SUN,)).fetchone()[0]
            c.execute("DELETE FROM asknone.membership_roles WHERE tenant_id=%s AND staff_id=%s", (SUN, approver))
            c.execute("INSERT INTO asknone.membership_roles(tenant_id,staff_id,role_id,granted_by,granted_at) VALUES(%s,%s,%s,'test','x')", (SUN, admin, doctor))     # given, not approved
            before = c.execute(waiting, (SUN, admin)).fetchone()[0]
            try:
                seed_hospital_demo.seed(th.db(), MADE["urls"]["owner"])
                self.assertEqual(c.execute(gone, (SUN, approver)).fetchone()[0], 0)
                self.assertEqual(c.execute(waiting, (SUN, admin)).fetchone()[0], before)
            finally:
                c.execute("DELETE FROM asknone.membership_roles WHERE tenant_id=%s AND staff_id=%s AND role_id=%s", (SUN, admin, doctor))
                c.execute("INSERT INTO asknone.membership_roles(tenant_id,staff_id,role_id,granted_by,granted_at) VALUES(%s,%s,%s,'test','x')", (SUN, approver, role))

    def test_the_launcher_runs_the_scheduled_work_until_it_is_stopped(self):
        from asknone_hospital.tenancy import worker
        from scripts import hospital_demo
        stop, runs = threading.Event(), []

        def once(db):
            runs.append(db)
            if len(runs) == 1:
                raise RuntimeError("a failed tick does not end the work")
            stop.set()
            return [{"hospital_id": "a", "error": "KeyError"}, {"hospital_id": "b", "escalated": 1}]
        with unittest.mock.patch.object(worker, "run_once", side_effect=once), unittest.mock.patch("builtins.print") as said:
            hospital_demo.jobs("db", stop, every=0.01)
        self.assertEqual([c.args[0] for c in said.call_args_list], ["Scheduled work failed: RuntimeError", "Scheduled work failed: a, KeyError"])      # never silent
        self.assertEqual(runs, ["db", "db"])

    def test_another_day_fills_its_own_queue_and_closes_the_day_before(self):
        from scripts import seed_hospital_demo
        from asknone_hospital.tenancy.db import PgStore
        hid = "sunrise-copy-" + th.secrets.token_hex(3)
        raw = json.loads(json.dumps(hospital_config.load(hospital_config.ROOT / "config/hospitals/sunrise-ent-clinic/manifest.json").raw))
        th.new_hospital(patients=False)                   # (a different hospital: must stay untouched)
        raw["hospital"]["id"] = hid
        with th.db().control() as c:
            from asknone_hospital.tenancy import platform_admin
            platform_admin.create_tenant(c, "test", hid, "copy (synthetic)", th.NOW, raw=raw, clock_spec=clock_mod.simulation_spec(START))
            c.execute("UPDATE asknone.tenants SET status='ACTIVE' WHERE id=%s", (hid,))
        data = seed_hospital_demo.fixture(SUN)
        data = {**data, "staff": [{**s, "login": f"{hid}-{s['login']}"} for s in data["staff"]]}
        with unittest.mock.patch.object(seed_hospital_demo.json, "loads", side_effect=json.loads):
            original = hospital_config.load
            with unittest.mock.patch.object(hospital_config, "load", side_effect=lambda p: hospital_config.from_dict(raw) if hid in str(p) else original(p)):
                seed_hospital_demo.seed_people(th.db(), MADE["urls"]["owner"], hid, data, th.NOW)
        store = PgStore(th.db(), hid)
        self.assertTrue(seed_hospital_demo.seed_day(store, data))
        self.assertFalse(seed_hospital_demo.seed_day(store, data))
        self.assertTrue(seed_hospital_demo.seed_day(store, data, store.now() + timedelta(days=1)))
        with store.connect(False) as con:
            rows = con.execute("SELECT q.day, q.status, v.status AS visit FROM queue_tokens q JOIN visits v ON v.id=q.visit_id ORDER BY q.day").fetchall()
        self.assertEqual([(r["day"], r["status"], r["visit"]) for r in rows], [("2026-12-30", "CANCELLED", "CANCELLED"), ("2026-12-31", "WAITING", "REGISTERED")])

    def test_the_fixtures_hold_only_fictional_numbers_and_labelled_staff(self):
        from scripts import seed_hospital_demo
        for h in seed_hospital_demo.HOSPITALS:
            data = seed_hospital_demo.fixture(h)                      # refuses any other number itself
            self.assertTrue(all(p["name"].endswith("(demo)") for p in data["staff"] + data["doctors"]))
            self.assertIn("SYNTHETIC DEMO DATA", hospital_config.load(hospital_config.ROOT / f"config/hospitals/{h}/manifest.json").website["notice"])
            self.assertTrue(hospital_config.production_blockers(hospital_config.load(hospital_config.ROOT / f"config/hospitals/{h}/manifest.json")))


class LookUp(Desk):
    def test_search_by_uhid_name_and_mobile(self):
        rec = self.staff("reception")
        for q in ("ENT0345678", "ent0345678", "kavitha", "0345678"):
            with self.subTest(q):
                self.assertEqual([p["id"] for p in self.call(rec, "GET", f"/desk/patients?q={q}")["patients"]], [KAVITHA])
        self.assertEqual([p["id"] for p in self.call(rec, "GET", "/desk/patients?q=3125550102")["patients"]], ["PT-1002"])
        self.assertEqual(self.call(rec, "GET", "/desk/patients?q=%25")["total"], 0)                                # a wildcard is text, not a wildcard
        self.assertEqual(self.call(rec, "GET", "/desk/patients?q=nobody")["patients"], [])
        self.assertGreaterEqual(self.call(rec, "GET", "/desk/patients")["total"], 24)

    def test_no_answer_ever_holds_a_full_mobile_number(self):
        for who in ("reception", "doctor"):
            text = self.call(self.staff(who), "GET", "/desk/patients?q=ENT0345678", raw=True).text + self.call(self.staff(who), "GET", f"/desk/patients/{KAVITHA}", raw=True).text
            self.assertNotIn("3125550101", text)
            self.assertIn("•••", text)

    def test_the_doctor_sees_the_whole_record_and_its_figures_are_counted_from_rows(self):
        o = self.call(self.staff("doctor"), "GET", f"/desk/patients/{KAVITHA}")
        self.assertEqual((o["patient"]["uhid"], o["patient"]["name"], o["patient"]["age"], o["patient"]["birth_date"]), ("ENT0345678", "Mrs. Kavitha R", 42, "1984-06-12"))
        done = [v for v in o["visits"] if v["status"] != "CANCELLED"]
        self.assertEqual(o["glance"]["total_visits"], len(done))
        self.assertGreaterEqual(len(done), 14)
        self.assertEqual((o["glance"]["blood_group"], o["glance"]["registered_on"], o["followup"]["on_date"]), ("O+", "2022-03-12", "2027-03-15"))
        c = o["clinical"]
        self.assertEqual([x["title"] for x in c["condition"]], ["Chronic Rhinosinusitis (with Nasal Polyps)"])
        self.assertEqual({x["title"] for x in c["allergy"]}, {"Dust", "Pollen"})
        self.assertEqual({(m["medicine"], m["instructions"]) for m in c["medicines"]},
                         {("Mometasone Nasal Spray", "2 sprays OD"), ("Montelukast 10 mg", "1 tab HS"), ("Levocetirizine 5 mg", "1 tab OD")})
        seeded = [(t["on"], t["title"]) for t in c["timeline"] if t["on"] <= "2026-12-15"]
        self.assertEqual(seeded, [("2026-12-15", "Follow-up Consultation"), ("2026-09-18", "Nasal Endoscopy"), ("2026-06-02", "Follow-up Consultation"), ("2026-03-10", "CT PNS (Review)")])
        self.assertTrue(all(x["source"] for k in ("condition", "allergy", "investigation", "procedure") for x in c[k]))
        self.assertNotIn("bills", o)

    CLINICAL = ("Endoscopy", "CT PNS", "Rhinosinusitis", "polyp", "Mometasone", "Pollen", "O+", "Chronic", "long-term")

    def test_reception_billing_and_the_wrong_doctor_get_no_clinical_word(self):
        """The reference picture shows a diagnosis to reception. The access rules win: the server does not send it."""
        for who, clinical_reason in (("reception", "not_permitted"), ("billing", "not_permitted"), ("supervisor", "not_permitted")):
            with self.subTest(who):
                r = self.call(self.staff(who), "GET", f"/desk/patients/{KAVITHA}", raw=True)
                self.assertEqual(r.json()["access"]["clinical"], False)
                self.assertEqual(r.json()["access"]["why"], clinical_reason)
                self.assertNotIn("clinical", r.json())
                for word in self.CLINICAL:
                    self.assertNotIn(word, r.text)
        bill = self.call(self.staff("billing"), "GET", f"/desk/patients/{KAVITHA}")
        self.assertIn("bills", bill)
        self.assertEqual({x["reason"] for x in bill["visits"] + bill["appointments"]}, {None})                     # why somebody comes is not billing's business
        self.assertNotIn("bills", self.call(self.staff("reception"), "GET", f"/desk/patients/{KAVITHA}"))
        self.call(self.staff("ear-doctor"), "GET", f"/desk/patients/{KAVITHA}", 403)                               # no relationship, no lookup
        self.assertEqual(self.call(self.staff("ear-doctor"), "GET", "/desk/patients?q=ENT0345678")["patients"], [])

    def test_administrators_reach_no_patient(self):
        for who in ("admin", "approver"):
            for method, path in (("GET", "/desk/patients"), ("GET", f"/desk/patients/{KAVITHA}"), ("GET", "/desk/appointments"), ("GET", "/desk/queue"), ("GET", "/desk/bills"),
                                 ("GET", "/desk/reports"), ("GET", "/desk/reports/RPT-1001-1/file"), ("GET", "/desk/activity") if who == "approver" else ("GET", "/desk/bills")):
                with self.subTest(who=who, path=path):
                    self.call(self.staff(who), method, path, 403)
        self.assertEqual(self.call(self.staff("admin"), "GET", "/desk/notifications")["items"], [])

    def test_a_platform_administrator_has_no_door_to_the_desk(self):
        root = th.sign_in(self.ident, "platform-admin", kind="platform")
        for path in ("/desk/patients", f"/desk/patients/{KAVITHA}", "/desk/queue", "/desk/hospital"):
            self.call(root, "GET", path, 401)

    def test_without_a_session_every_desk_route_refuses(self):
        n = 0
        for route in self.http.app.routes:
            if getattr(route, "path", "").startswith(f"{V1}/desk/"):
                for method in route.methods - {"HEAD"}:
                    n += 1
                    path = re.sub(r"\{\w+\}", "1", route.path)
                    self.assertEqual(self.http.request(method, path, json={}).status_code, 401, path)
        self.assertGreaterEqual(n, 22)


class Registration(Desk):
    BODY = dict(name="Vimala Kannan", sex="female", birth_date="1990-01-02", title="Ms.", city="Chennai", state="TN")

    def test_register_then_find_then_the_new_patient_can_sign_in(self):
        rec = self.staff("reception")
        o = self.call(rec, "POST", "/desk/patients", 201, mobile="+1 312 555 0160", doctor_id="DR-MAA-2", **self.BODY)
        self.assertRegex(o["patient"]["uhid"], r"^ENT\d{7}$")
        self.assertEqual(o["patient"]["age"], 36)
        self.assertEqual([p["id"] for p in self.call(rec, "GET", f"/desk/patients?q={o['patient']['uhid']}")["patients"]], [o["patient"]["id"]])
        self.assertEqual(self.call(self.patient("+13125550160"), "GET", f"/h/{MAA}/patient/home")["patient"]["uhid"], o["patient"]["uhid"])
        self.call(rec, "POST", "/desk/patients", 409, mobile="+13125550160", **self.BODY)                          # one number, one patient

    def test_what_is_refused(self):
        rec, base = self.staff("reception"), dict(self.BODY, mobile="+13125550161")
        for change in ({"mobile": "+447700900123"}, {"mobile": "abc-12345"}, {"birth_date": "2999-01-01"}, {"birth_date": "1990-13-45"}, {"name": "   "}, {"sex": "x"}, {"hospital_id": SUN}):
            with self.subTest(change):
                self.call(rec, "POST", "/desk/patients", 422, **{**base, **change})
        for who in ("doctor", "nurse", "billing", "admin"):
            self.call(self.staff(who), "POST", "/desk/patients", 403, **base)
        self.assertEqual(self.call(rec, "GET", "/desk/patients?q=3125550161")["total"], 0)


class Appointments(Desk):
    def test_book_move_cancel_and_the_references_stay(self):
        rec, one = self.staff("reception"), self.slot(days=3)
        a = self.call(rec, "POST", "/desk/appointments", 201, patient_id="PT-1019", slot_id=one["id"], type="followup", reason="Check")
        self.assertRegex(a["id"], r"^APT-[0-9A-F]{8}$")
        self.assertEqual((a["status"], a["via"], a["booked_by"]), ("BOOKED", "desk", "Ravi Kumar (demo) [ST-M01]"))
        self.call(rec, "POST", "/desk/appointments", 409, patient_id="PT-1018", slot_id=one["id"])                  # taken
        two = self.slot(days=4)
        b = self.call(rec, "POST", f"/desk/appointments/{a['id']}/move", slot_id=two["id"])
        self.assertNotEqual(a["id"], b["id"])
        self.call(rec, "POST", f"/desk/appointments/{a['id']}/cancel", 409, reason="late")                          # the old one is history
        c = self.call(rec, "POST", f"/desk/appointments/{b['id']}/cancel", reason="Patient asked")
        self.assertEqual((c["status"], c["cancel_reason"]), ("CANCELLED", "Patient asked"))
        d = self.call(rec, "POST", "/desk/appointments", 201, patient_id="PT-1018", slot_id=two["id"])               # the freed time can be booked again
        self.assertNotIn(d["id"], (a["id"], b["id"]))
        history = {x["id"]: x for x in self.call(rec, "GET", "/desk/patients/PT-1019")["appointments"]}
        self.assertEqual((history[a["id"]]["status"], history[a["id"]]["replaced_by"], history[b["id"]]["status"]), ("RESCHEDULED", b["id"], "CANCELLED"))
        self.call(rec, "POST", f"/desk/appointments/{d['id']}/cancel", reason="clean up")

    def test_two_people_cannot_get_the_same_time(self):
        slot, out = self.slot(days=5), []
        rec = self.staff("reception")

        def go(pid):
            out.append(self.http.post(f"{V1}/desk/appointments", headers={"Authorization": f"Bearer {rec}"}, json={"patient_id": pid, "slot_id": slot["id"]}).status_code)
        threads = [threading.Thread(target=go, args=(f"PT-10{n}",)) for n in ("13", "14", "15", "16", "17")]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sorted(out), [201, 409, 409, 409, 409])

    def test_a_day_with_the_same_doctor_twice_is_refused(self):
        rec = self.staff("reception")
        first = self.slot(days=6)
        a = self.call(rec, "POST", "/desk/appointments", 201, patient_id="PT-1021", slot_id=first["id"])
        other = next(s for s in self.call(rec, "GET", f"/desk/slots?doctor_id=DR-MAA-1&day={first['start_at'][:10]}"))
        self.assertIn(a["id"], self.call(rec, "POST", "/desk/appointments", 409, patient_id="PT-1021", slot_id=other["id"])["detail"])
        self.assertEqual(self.call(rec, "POST", f"/desk/appointments/{a['id']}/move", slot_id=other["id"])["start_at"], other["start_at"])       # moving within the day works

    def test_past_times_and_sundays_are_never_offered(self):
        rec = self.staff("reception")
        self.assertTrue(all(s["start_at"] > "2026-12-30T10:05" for s in self.call(rec, "GET", "/desk/slots?doctor_id=DR-MAA-1&day=2026-12-30")))
        self.assertEqual(self.call(rec, "GET", "/desk/slots?doctor_id=DR-MAA-1&day=2027-01-03"), [])                # Sunday
        with self.store.connect(False) as con:
            past = con.execute("SELECT id FROM slots WHERE start_at<? AND status='free' ORDER BY start_at LIMIT 1", ("2026-12-30T10:00",)).fetchone()["id"]
        self.call(rec, "POST", "/desk/appointments", 409, patient_id="PT-1022", slot_id=past)
        self.call(rec, "POST", "/desk/appointments", 404, patient_id="PT-1022", slot_id=10**9)

    def test_who_may_book(self):
        slot = self.slot(days=7)
        for who in ("billing", "nurse", "admin", "approver", "ear-doctor"):                                        # a doctor books for patients in their care only
            with self.subTest(who):
                self.call(self.staff(who), "POST", "/desk/appointments", 403, patient_id=KAVITHA, slot_id=slot["id"])
        a = self.call(self.staff("doctor"), "POST", "/desk/appointments", 201, patient_id=KAVITHA, slot_id=slot["id"])
        self.call(self.staff("ear-doctor"), "POST", f"/desk/appointments/{a['id']}/cancel", 403, reason="not mine")
        self.call(self.staff("doctor"), "POST", f"/desk/appointments/{a['id']}/cancel", reason="clean up")

    def test_an_appointment_whose_time_has_passed_can_be_marked_as_missed_once(self):
        rec = self.staff("reception")
        with psycopg.connect(MADE["urls"]["admin"]) as c:
            c.execute("INSERT INTO asknone.appointments(tenant_id,id,patient_id,doctor_id,start_at,created_at,updated_at) VALUES(%s,'APT-PAST','PT-1022','DR-MAA-1','2026-12-29T10:00+05:30','x','x') "
                      "ON CONFLICT DO NOTHING", (MAA,))
        self.assertEqual(self.call(rec, "POST", "/desk/appointments/APT-PAST/no-show")["status"], "NO_SHOW")
        self.call(rec, "POST", "/desk/appointments/APT-PAST/no-show", 409)

    def test_the_assistants_own_bookings_are_in_the_ledger(self):
        slot = self.slot("DR-MAA-3", days=8)
        self.assertTrue(self.store.book_slot(slot["id"], "PT-1023"))
        a = next(x for x in self.call(self.staff("reception"), "GET", "/desk/patients/PT-1023")["appointments"] if x["start_at"] == slot["start_at"])
        self.assertEqual((a["status"], a["via"]), ("BOOKED", "assistant"))
        self.assertTrue(self.store.cancel_booking(slot["id"], "PT-1023"))
        self.assertIn("CANCELLED", {x["status"] for x in self.call(self.staff("reception"), "GET", "/desk/patients/PT-1023")["appointments"] if x["id"] == a["id"]})


class Queue(Desk):
    def test_a_visit_gives_a_token_access_to_its_doctor_and_an_end(self):
        rec, ear = self.staff("reception"), self.staff("ear-doctor")
        pid = "PT-1014"                                   # a throat patient: the ear doctor cannot open them yet
        self.call(ear, "GET", f"/desk/patients/{pid}", 403)
        t = self.call(rec, "POST", "/desk/visits", 201, patient_id=pid, doctor_id="DR-MAA-2", reason="Hearing question")
        self.assertRegex(t["token"], r"^E-\d{3}$")
        self.assertEqual(self.call(ear, "GET", f"/desk/patients/{pid}")["access"]["clinical"], True)
        self.call(rec, "POST", "/desk/visits", 409, patient_id=pid, doctor_id="DR-MAA-2")                           # already waiting
        self.call(rec, "POST", f"/desk/queue/{t['id']}/status", 409, status="DONE")                                 # nobody has seen them
        self.call(self.staff("throat-doctor"), "GET", "/desk/queue")
        for status in ("CALLED", "IN_CONSULTATION", "DONE"):
            tokens = self.call(ear, "POST", f"/desk/queue/{t['id']}/status", status=status)["tokens"]
            self.assertEqual(next(x for x in tokens if x["id"] == t["id"])["status"], status)
        self.assertEqual(next(v for v in self.call(ear, "GET", f"/desk/patients/{pid}")["visits"] if v["id"] == t["visit_id"])["status"], "COMPLETED")
        self.call(ear, "POST", f"/desk/queue/{t['id']}/status", 409, status="WAITING")

    def test_a_visit_registered_by_mistake_takes_its_access_with_it(self):
        rec, ear, pid = self.staff("reception"), self.staff("ear-doctor"), "PT-1015"
        self.call(ear, "GET", f"/desk/patients/{pid}", 403)
        t = self.call(rec, "POST", "/desk/visits", 201, patient_id=pid, doctor_id="DR-MAA-2")
        self.call(ear, "GET", f"/desk/patients/{pid}")
        self.call(rec, "POST", f"/desk/queue/{t['id']}/status", status="CANCELLED")
        self.call(ear, "GET", f"/desk/patients/{pid}", 403)

    def test_a_booking_shows_a_doctor_the_name_and_not_the_record(self):
        slot, pid = self.slot("DR-MAA-2", days=7), "PT-1007"
        a = self.call(self.staff("reception"), "POST", "/desk/appointments", 201, patient_id=pid, slot_id=slot["id"])
        find = f"/desk/appointments?first={slot['start_at'][:10]}&doctor_id=DR-MAA-2"
        row = next(x for x in self.call(self.staff("ear-doctor"), "GET", find) if x["id"] == a["id"])
        self.assertEqual((row["patient"]["id"], row["patient"]["opens"]), (pid, False))
        self.call(self.staff("ear-doctor"), "GET", f"/desk/patients/{pid}", 403)
        self.assertTrue(next(x for x in self.call(self.staff("reception"), "GET", find) if x["id"] == a["id"])["patient"]["opens"])

    def test_an_appointment_of_today_becomes_the_visit(self):
        rec = self.staff("reception")
        today = self.call(rec, "GET", "/desk/slots?doctor_id=DR-MAA-1&day=2026-12-30")
        a = self.call(rec, "POST", "/desk/appointments", 201, patient_id="PT-1018", slot_id=today[-1]["id"])
        t = self.call(rec, "POST", "/desk/visits", 201, patient_id="PT-1018", appointment_id=a["id"])
        now = next(x for x in self.call(rec, "GET", "/desk/appointments") if x["id"] == a["id"])
        self.assertEqual((now["status"], now["token"], now["token_status"]), ("ARRIVED", t["token"], "WAITING"))
        self.call(rec, "POST", f"/desk/appointments/{a['id']}/cancel", 409, reason="too late")
        later = self.call(rec, "POST", "/desk/appointments", 201, patient_id="PT-1018", slot_id=self.slot(days=6, nth=3)["id"])
        self.call(rec, "POST", "/desk/visits", 409, patient_id="PT-1018", appointment_id=later["id"])               # not today
        self.call(rec, "POST", "/desk/visits", 404, patient_id="PT-1016", appointment_id=later["id"])               # another patient's

    def test_doctors_and_nurses_see_only_their_own_part_of_the_queue(self):
        everybody = {t["patient"]["id"] for t in self.call(self.staff("reception"), "GET", "/desk/queue")["tokens"]}
        ear = {t["patient"]["id"]: t for t in self.call(self.staff("ear-doctor"), "GET", "/desk/queue")["tokens"]}
        self.assertLess(set(ear), everybody)
        self.assertIn("PT-1012", ear)
        self.assertNotIn("PT-1024", ear)
        nose = next(t for t in self.call(self.staff("reception"), "GET", "/desk/queue")["tokens"] if t["patient"]["id"] == "PT-1024")
        self.call(self.staff("ear-doctor"), "POST", f"/desk/queue/{nose['id']}/status", 403, status="CALLED")
        for who in ("billing", "coordinator", "admin"):
            self.call(self.staff(who), "GET", "/desk/queue", 403)

    def test_nobody_opens_a_record_to_themselves_by_registering_a_visit(self):
        """A doctor who may look anybody up (a custom role) still gets no relationship from their own registration."""
        with psycopg.connect(MADE["urls"]["admin"]) as c:
            c.execute("INSERT INTO asknone.role_permissions(tenant_id,role_id,permission) SELECT tenant_id, id, 'patient.lookup' FROM asknone.roles WHERE tenant_id=%s AND template='doctor'", (MAA,))
            c.execute("INSERT INTO asknone.access_grants(tenant_id,staff_id,item,origin,granted_by,granted_at) VALUES(%s,'ST-M04','patient.lookup','import','test','x')", (MAA,))
        try:
            throat = self.staff("throat-doctor")
            self.assertEqual(self.call(throat, "GET", "/desk/patients/PT-1017")["access"], {"clinical": False, "financial": False, "why": "not_your_patient"})
            self.call(throat, "POST", "/desk/visits", 201, patient_id="PT-1017", doctor_id="DR-MAA-3")
            self.assertEqual(self.call(throat, "GET", "/desk/patients/PT-1017")["access"]["clinical"], False)
        finally:
            with psycopg.connect(MADE["urls"]["admin"]) as c:
                c.execute("DELETE FROM asknone.role_permissions WHERE tenant_id=%s AND permission='patient.lookup' AND role_id IN (SELECT id FROM asknone.roles WHERE template='doctor')", (MAA,))


class BillsAndReports(Desk):
    def test_bills_are_the_hospitals_and_a_question_becomes_an_owned_request(self):
        b = self.staff("billing")
        bills = {x["id"]: x for x in self.call(b, "GET", "/desk/bills")}
        x = bills["INV-1001-2"]
        self.assertEqual((x["total"], x["paid"], x["due"], x["status"], x["patient"]["uhid"]), (3300, 2000, 1300, "PART PAID", "ENT0345678"))
        self.assertTrue(self.call(b, "GET", "/desk/bills/INV-1001-2/file", raw=True).content.startswith(b"%PDF-"))
        r = self.call(self.staff("reception"), "POST", "/desk/requests", 201, patient_id=KAVITHA, note="Family asks about the endoscopy line")
        self.assertEqual((r["team"], r["status"]), ("Billing", "PENDING"))
        for who in ("reception", "doctor", "nurse", "supervisor", "admin"):
            self.call(self.staff(who), "GET", "/desk/bills", 403)
        # A coordinator may see bills, but of the patients in their care only.
        self.call(self.staff("coordinator"), "GET", "/desk/patients/PT-1010", 403)
        self.assertNotIn("PT-1010", {x["patient_id"] for x in self.call(self.staff("coordinator"), "GET", "/desk/bills")})
        self.call(self.staff("coordinator"), "GET", "/desk/bills/INV-1010-1/file", 404)

    def test_nobody_opens_a_conversation_to_themselves_by_raising_a_request(self):
        b = self.staff("billing")
        self.call(b, "GET", "/patients/PT-1016", 403)
        self.call(b, "POST", "/desk/requests", 409, patient_id="PT-1016", note="Let me in")                           # their own team would get it
        self.call(b, "GET", "/patients/PT-1016", 403)
        self.call(b, "POST", "/desk/requests", 201, patient_id="PT-1016", type="followup_scheduling", note="Please call")   # another team: fine, and nothing opens
        self.call(b, "GET", "/patients/PT-1016", 403)
        self.assertIn("billing_explanation", self.call(b, "GET", "/desk/hospital")["own_requests"])
        self.assertNotIn("billing_explanation", self.call(self.staff("reception"), "GET", "/desk/hospital")["own_requests"])
        self.assertFalse([p for p in {r.path for r in self.http.app.routes} if "bill" in p and "POST" in p])

    def test_reports_open_for_the_care_team_only_and_only_a_doctor_releases(self):
        doc = self.staff("doctor")
        pdf = self.call(doc, "GET", "/desk/reports/RPT-1001-1/file", raw=True)
        self.assertEqual(pdf.headers["content-type"], "application/pdf")
        self.assertIn(b"SYNTHETIC DEMO DATA", pdf.content)
        self.call(self.staff("ear-doctor"), "GET", "/desk/reports/RPT-1001-1/file", 403)
        self.call(self.staff("reception"), "GET", "/desk/reports/RPT-1001-1/file", 403)
        self.call(self.staff("throat-doctor"), "GET", "/desk/reports/RPT-1007-1/file", 409)                          # in progress: no document exists
        self.call(self.staff("nurse"), "POST", "/desk/reports/RPT-1001-3/release", 403)
        self.call(self.staff("ear-doctor"), "POST", "/desk/reports/RPT-1001-3/release", 403)
        me = self.patient()
        self.assertNotIn("RPT-1001-3", {r["id"] for r in self.call(me, "GET", f"/h/{MAA}/patient/home")["reports"]})
        self.call(me, "GET", f"/h/{MAA}/patient/reports/RPT-1001-3/file", 404)
        self.call(doc, "POST", "/desk/reports/RPT-1001-3/release")
        self.call(doc, "POST", "/desk/reports/RPT-1001-3/release", 409)
        self.assertTrue(self.call(me, "GET", f"/h/{MAA}/patient/reports/RPT-1001-3/file", raw=True).content.startswith(b"%PDF-"))

    def test_the_running_service_cannot_write_what_the_hospital_owns(self):
        """Without any application code in between: the database role itself has no right to do it."""
        for sql in ("UPDATE asknone.clinical_entries SET title='x'", "INSERT INTO asknone.clinical_entries(id,patient_id,kind,title,source) VALUES('x','PT-1001','allergy','x','x')",
                    "UPDATE asknone.reports SET body='x'", "DELETE FROM asknone.reports", "UPDATE asknone.invoices SET paid_inr=total_inr", "UPDATE asknone.visits SET clinical_note='x'",
                    "UPDATE asknone.patient_profiles SET mobile='+13125550199'", "DELETE FROM asknone.appointments", "UPDATE asknone.reports SET status='AWAITING_RELEASE' WHERE id='RPT-1001-1'"):
            with self.subTest(sql), psycopg.connect(MADE["urls"]["app"]) as c, self.assertRaises(psycopg.errors.InsufficientPrivilege):
                c.execute("SELECT set_config('app.tenant_id', %s, false)", (MAA,))
                c.execute(sql)


class Website(Desk):
    def test_the_public_part_is_branding_and_hours_and_no_patient(self):
        s = self.call(None, "GET", f"/h/{MAA}/site")
        self.assertEqual((s["brand"]["name"], s["notice"]), ("MAA ENT Hospitals", "SYNTHETIC DEMO DATA — NOT REAL PATIENT RECORDS"))
        self.assertEqual([d["name"] for d in s["doctors"]], ["Dr. Arvind S (demo)", "Dr. Nandhini Raj (demo)", "Dr. Farooq Basha (demo)"])
        self.assertNotIn("ST-M", json.dumps(s))
        self.assertEqual(self.call(None, "GET", f"/h/{SUN}/site")["brand"]["name"], "Sunrise ENT Clinic")
        self.call(None, "GET", "/h/hospital-nobody-has/site", 403)
        self.call(None, "GET", f"/h/{th.new_hospital(patients=False)}/site", 404)                                  # a hospital without a website

    def test_answers_come_from_the_approved_list_or_say_there_is_none(self):
        ask = lambda t: self.call(None, "POST", f"/h/{MAA}/ask", text=t)      # noqa: E731
        self.assertEqual(ask("What are your OPD timings?")["kind"], "faq")
        self.assertEqual(ask("Do you offer laser surgery for cats")["kind"], "unknown")
        for t in ("I can't breathe", "my nose is bleeding heavily"):
            self.assertEqual(ask(t)["kind"], "emergency", t)
        for t in ("Can I stop the nasal spray?", "I have ear pain, what should I take", "what does my report mean, is it serious?"):
            self.assertEqual(ask(t)["kind"], "clinical", t)
        for t, action in (("I want to book a follow-up for my sinus problem.", "followup"), ("Book an appointment", "book"), ("cancel my appointment", "manage"), ("are my test results ready?", "reports"),
                          ("which doctors are available tomorrow", "doctors"), ("what is my next appointment", "manage")):
            self.assertEqual(ask(t)["action"], action, t)

    def test_the_whole_journey_of_the_demonstration(self):
        me, rec = self.patient(), self.staff("reception")
        chat = self.conversation(me)
        out = self.call(me, "POST", f"/h/{MAA}/patient/chat/{chat}", 201, text="I want to book a follow-up for my sinus problem.")
        self.assertEqual(out["action"], "followup")
        self.assertIn("confirm the patient details", out["messages"][-1]["body"])
        home = self.call(me, "GET", f"/h/{MAA}/patient/home")
        self.assertEqual((home["patient"]["name"], home["patient"]["uhid"], home["patient"]["age"], home["usual_doctor"]), ("Mrs. Kavitha R", "ENT0345678", 42, "DR-MAA-1"))
        free = self.call(None, "GET", f"/h/{MAA}/slots?doctor_id=DR-MAA-1&day=2026-12-30")
        a = self.call(me, "POST", f"/h/{MAA}/patient/appointments", 201, conversation=chat, slot_id=free[2]["id"], type="followup", reason="Sinus follow-up")
        self.assertEqual(self.call(rec, "GET", "/desk/notifications")["items"][0]["text"], "Appointment booked: Mrs. Kavitha R, Dr. Arvind S")
        seen = next(x for x in self.call(rec, "GET", "/desk/appointments") if x["id"] == a["id"])
        self.assertEqual((seen["patient"]["uhid"], seen["via"]), ("ENT0345678", "website"))
        t = self.call(rec, "POST", "/desk/visits", 201, patient_id=KAVITHA, appointment_id=a["id"])
        mine = next(x for x in self.call(me, "GET", f"/h/{MAA}/patient/home")["appointments"] if x["id"] == a["id"])
        self.assertEqual((mine["status"], mine["token"], mine["token_status"]), ("ARRIVED", t["token"], "WAITING"))
        log = [m["body"] for m in self.call(me, "GET", f"/h/{MAA}/patient/conversations/{chat}/messages")]
        self.assertTrue(any(a["id"] in m for m in log))                                                              # the chat keeps the reference

    def test_the_patient_moves_and_cancels_only_their_own(self):
        me, chat = self.patient("+13125550120"), None
        chat = self.conversation(me)
        a = self.call(me, "POST", f"/h/{MAA}/patient/appointments", 201, conversation=chat, slot_id=self.slot(days=9)["id"])
        b = self.call(me, "POST", f"/h/{MAA}/patient/appointments/{a['id']}/move", conversation=chat, slot_id=self.slot(days=10)["id"])
        other = self.patient("+13125550102")
        self.call(other, "POST", f"/h/{MAA}/patient/appointments/{b['id']}/cancel", 404, conversation=self.conversation(other))
        self.call(other, "POST", f"/h/{MAA}/patient/appointments/{b['id']}/move", 404, conversation=self.conversation(other), slot_id=self.slot(days=11)["id"])
        self.call(other, "POST", f"/h/{MAA}/patient/appointments", 403, conversation=chat, slot_id=self.slot(days=11)["id"])          # another family's thread
        self.call(other, "GET", f"/h/{MAA}/patient/reports/RPT-1001-1/file", 404)
        self.assertEqual(self.call(me, "POST", f"/h/{MAA}/patient/appointments/{b['id']}/cancel", conversation=chat)["status"], "CANCELLED")

    def test_a_follow_up_beyond_the_calendar_is_a_request_and_says_so(self):
        me = self.patient("+13125550103")
        chat = self.conversation(me)
        self.assertEqual(self.call(me, "GET", f"/h/{MAA}/patient/home")["followup"]["on_date"], "2027-03-18")
        r = self.call(me, "POST", f"/h/{MAA}/patient/followup-requests", 201, conversation=chat, day="2027-03-18")
        self.assertEqual(r["team"], "Care navigation")
        self.assertIn("a request, not a booking", self.call(me, "GET", f"/h/{MAA}/patient/conversations/{chat}/messages")[-1]["body"])
        self.call(me, "POST", f"/h/{MAA}/patient/followup-requests", 409, conversation=chat, day="2027-03-19")
        self.call(me, "POST", f"/h/{MAA}/patient/followup-requests", 422, conversation=chat, day="2026-01-01")
        self.assertIn(r["id"], {h["id"] for h in self.call(self.staff("coordinator"), "GET", "/requests")})

    def test_danger_signs_come_first_and_a_person_in_the_chat_silences_the_assistant(self):
        me = self.patient("+13125550104")
        chat = self.conversation(me)
        out = self.call(me, "POST", f"/h/{MAA}/patient/chat/{chat}", 201, text="Book an appointment, I can't breathe")
        self.assertIsNone(out["action"])
        self.assertRegex(out["messages"][-1]["body"], r"(?i)emergency")
        out = self.call(me, "POST", f"/h/{MAA}/patient/chat/{chat}", 201, text="I'd like to talk to a person")
        rid = next(h["id"] for h in self.call(self.staff("supervisor"), "GET", "/requests") if h["conversation_id"] == chat and h["handoff_type"] == "human_requested")
        self.call(self.staff("supervisor"), "POST", f"/requests/{rid}/accept")
        out = self.call(me, "POST", f"/h/{MAA}/patient/chat/{chat}", 201, text="cancel my appointment")
        self.assertIsNone(out["action"])                                                                              # no guided step while a person owns the chat
        self.assertEqual(out["messages"][-1]["sender"], "patient")
        urgent = self.call(me, "POST", f"/h/{MAA}/patient/appointments", 201, conversation=chat, slot_id=self.slot("DR-MAA-2", days=5)["id"], reason="I can't breathe")
        self.assertEqual(urgent, {"emergency": True})                                                                 # also while a person owns the chat, as a system message
        last = self.call(me, "GET", f"/h/{MAA}/patient/conversations/{chat}/messages")[-1]
        self.assertEqual(last["sender"], "system")
        self.assertRegex(last["body"], r"(?i)emergency")
        a = self.call(me, "POST", f"/h/{MAA}/patient/appointments", 201, conversation=chat, slot_id=self.slot("DR-MAA-2", days=5)["id"])
        last = self.call(me, "GET", f"/h/{MAA}/patient/conversations/{chat}/messages")[-1]
        self.assertEqual((last["sender"], a["id"] in last["body"]), ("system", True))
        self.call(self.staff("supervisor"), "POST", f"/requests/{rid}/resolve", note="done")

    def test_a_danger_sign_beside_a_wish_is_never_a_guided_step(self):
        me = self.patient("+13125550106")
        chat = self.conversation(me)
        for text in ("Appointment book karna hai, saans nahi aa rahi", "मुझे अपॉइंटमेंट book करना है, सांस नहीं आ रही", "I need to reschedule my appointment, chest pain since morning"):
            with self.subTest(text):
                out = self.call(me, "POST", f"/h/{MAA}/patient/chat/{chat}", 201, text=text)
                self.assertIsNone(out["action"])
                self.assertRegex(" ".join(m["body"] for m in out["messages"][-2:]), r"(?i)emergency|108|112|आपात")
                self.assertEqual(self.call(None, "POST", f"/h/{MAA}/ask", text=text)["kind"], "emergency")

    def test_the_patient_never_gets_what_the_desk_wrote_for_itself(self):
        rec, me = self.staff("reception"), self.patient("+13125550123")
        a = self.call(rec, "POST", "/desk/appointments", 201, patient_id="PT-1023", slot_id=self.slot("DR-MAA-3", days=8)["id"], reason="internal desk note")
        self.call(rec, "POST", f"/desk/appointments/{a['id']}/cancel", reason="internal cancel note")
        chat = self.conversation(me)
        b = self.call(me, "POST", f"/h/{MAA}/patient/appointments", 201, conversation=chat, slot_id=self.slot("DR-MAA-3", days=9)["id"])
        moved = self.call(me, "POST", f"/h/{MAA}/patient/appointments/{b['id']}/move", conversation=chat, slot_id=self.slot("DR-MAA-3", days=10)["id"])
        home = self.call(me, "GET", f"/h/{MAA}/patient/home")
        self.assertIn(a["id"], {x["id"] for x in home["appointments"]})
        for x in (b, moved, *home["appointments"]):
            self.assertFalse({"booked_by", "reason", "cancel_reason", "via", "patient_id", "created_at"} & set(x))
        self.assertNotIn("internal", json.dumps(home))

    def test_somebody_who_acts_for_a_patient_reaches_no_record(self):
        """This synthetic hospital has no member ID to check an attendant with, so nobody but the patient passes. Expired or not, the answer is no."""
        from asknone_hospital.auth import delegations
        store = MADE["store"][MAA]
        delegations.create_delegation(store, "PT-1009", "+13125550190", "Attendant (synthetic)", ["view_record", "chat"] if "chat" in delegations.PERMISSIONS else list(delegations.PERMISSIONS), "test")
        me = self.patient("+13125550190")
        self.call(me, "GET", f"/h/{MAA}/patient/home", 403)
        self.call(me, "GET", f"/h/{MAA}/patient/reports/RPT-1001-1/file", 403)
        self.call(me, "POST", f"/h/{MAA}/patient/chat", 403)
        chat = self.call(me, "POST", f"/h/{MAA}/patient/conversations", 201)["id"]
        self.call(me, "POST", f"/h/{MAA}/patient/appointments", 403, conversation=chat, slot_id=self.slot()["id"])
        d = delegations.list_delegations(store, "PT-1009")[0]
        self.assertTrue(delegations.revoke_delegation(store, d["id"], "test"))
        self.assertIn(self.call(me, "GET", f"/h/{MAA}/patient/home", 401, raw=True).status_code, (401,))

    def test_a_danger_sign_as_the_reason_is_an_emergency_and_not_a_booking(self):
        me = self.patient("+13125550105")
        chat, slot = self.conversation(me), self.slot("DR-MAA-3", days=4)
        for reason in ("I can't breathe", "sinus follow-up, my nose is bleeding heavily"):
            with self.subTest(reason):
                self.assertEqual(self.call(me, "POST", f"/h/{MAA}/patient/appointments", 201, conversation=chat, slot_id=slot["id"], reason=reason), {"emergency": True})
                self.assertRegex(self.call(me, "GET", f"/h/{MAA}/patient/conversations/{chat}/messages")[-1]["body"], r"(?i)emergency")
        self.assertIn(slot, self.call(None, "GET", f"/h/{MAA}/slots?doctor_id=DR-MAA-3&day={slot['start_at'][:10]}"))
        self.assertIn(("urgent_safety_escalation", chat), {(h["handoff_type"], h["conversation_id"]) for h in self.call(self.staff("supervisor"), "GET", "/requests")})

    def test_sign_in_by_uhid_gives_nothing_away(self):
        door = f"/h/{MAA}/patient/auth"
        self.assertEqual(self.call(None, "POST", f"{door}/code", 202, phone="ENT0345713"), {"status": "sent"})
        self.assertEqual(self.call(None, "POST", f"{door}/code", 202, phone="ENT9999999"), {"status": "sent"})
        self.assertEqual(self.call(None, "POST", f"{door}/code", 202, phone="ENT0345713"), {"status": "cooldown"})
        self.assertEqual(self.call(None, "POST", f"{door}/code", 202, phone="ENT9999999"), {"status": "cooldown"})
        self.call(None, "POST", f"{door}/verify", 401, phone="ENT9999999", code="123456")
        token = self.call(None, "POST", f"{door}/verify", phone="ent0345713", code=dev_last_code("+13125550114"))["token"]
        self.assertEqual(self.call(token, "GET", f"/h/{MAA}/patient/home")["patient"]["uhid"], "ENT0345713")


class TwoHospitals(Desk):
    def test_the_same_number_is_another_person_at_another_hospital(self):
        here, there = self.patient(), self.patient(hospital=SUN)
        self.assertEqual(self.call(here, "GET", f"/h/{MAA}/patient/home")["patient"]["name"], "Mrs. Kavitha R")
        self.assertEqual(self.call(there, "GET", f"/h/{SUN}/patient/home")["patient"]["name"], "Mr. Ganesan Pillai")
        self.call(here, "GET", f"/h/{SUN}/patient/home", 401)                                                         # a session belongs to one hospital
        self.call(there, "GET", f"/h/{MAA}/patient/home", 401)

    def test_a_patients_session_opens_no_door_of_the_other_hospital(self):
        me = self.patient()
        doors = [(m, r.path) for r in self.http.app.routes if r.path.startswith(f"{V1}/h/{{hospital}}/patient/") and "/auth/" not in r.path for m in r.methods]
        self.assertGreater(len(doors), 9)
        for method, path in doors:
            url = re.sub(r"\{\w+\}", "X", path.replace("{hospital}", SUN))[len(V1):]
            with self.subTest(f"{method} {path}"):
                self.call(me, method, url, 401)

    def test_the_database_itself_separates_every_new_table(self):
        """As the running service's own role and without any application code: only the own hospital's rows, in both directions."""
        tables = {"doctor_profiles": None, "patient_profiles": None, "appointments": "reason", "visits": "updated_at", "queue_tokens": "updated_by", "clinical_entries": None, "reports": "released_by",
                  "invoices": None, "notification_reads": "updated_at"}
        for who, hospital in (("reception", MAA), ("sunrise-reception", SUN)):
            self.call(self.staff(who, hospital if hospital == SUN else None), "POST", "/desk/notifications/seen", last_id=0)
        for own, other in ((MAA, SUN), (SUN, MAA)):
            with psycopg.connect(MADE["urls"]["app"]) as c:
                c.execute("SELECT set_config('app.tenant_id', %s, false)", (own,))
                c.commit()
                for t, column in tables.items():
                    with self.subTest(table=t, hospital=own):
                        self.assertEqual({r[0] for r in c.execute(f"SELECT DISTINCT tenant_id FROM asknone.{t}")}, {own})
                        if column:
                            self.assertEqual(c.execute(f"UPDATE asknone.{t} SET {column}={column} WHERE tenant_id=%s", (other,)).rowcount, 0)
                for sql in ("INSERT INTO asknone.patient_profiles(tenant_id,patient_id,uhid,sex,registered_on,source,updated_by,updated_at) VALUES(%s,'PT-1001','X1','female','x','x','x','x')",
                            "INSERT INTO asknone.appointments(tenant_id,patient_id,doctor_id,start_at,created_at,updated_at) SELECT %s, patient_id, doctor_id, 'x','x','x' FROM asknone.appointments LIMIT 1"):
                    with self.subTest(sql, hospital=own), self.assertRaisesRegex(psycopg.errors.InsufficientPrivilege, "row-level security"):
                        c.execute(sql, (other,))
                    c.rollback()

    def test_nothing_of_the_other_hospital_is_reachable_from_the_desk(self):
        sun = self.staff("sunrise-reception", SUN)
        text = "".join(self.call(sun, "GET", p, raw=True).text for p in ("/desk/patients?limit=100", "/desk/queue", "/desk/appointments?first=2026-12-01&last=2027-01-31", "/desk/doctors", "/desk/notifications", "/desk/hospital"))
        for word in ("ENT0", "Kavitha", "Arvind", "MAA"):
            self.assertNotIn(word, text)
        self.assertEqual(self.call(sun, "GET", "/desk/patients?q=ENT0345678")["total"], 0)
        self.assertEqual(self.call(sun, "GET", f"/desk/patients/{KAVITHA}")["patient"]["name"], "Mr. Ganesan Pillai")  # the same id is this hospital's own patient
        mine = self.call(self.staff("reception"), "GET", "/desk/appointments?first=2026-12-30&last=2027-01-10")[0]["id"]
        self.call(sun, "POST", f"/desk/appointments/{mine}/cancel", 404, reason="not mine")
        self.call(sun, "POST", "/desk/appointments", 404, patient_id="PT-1003", slot_id=self.slot()["id"])
        self.call(sun, "GET", "/desk/reports/RPT-1001-1/file", 403)
        with self.assertRaises(AssertionError):
            self.call(sun, "GET", "/desk/patients/PT-1020")                                                            # exists only at the first hospital

    def test_somebody_who_works_at_both_switches_and_keeps_nothing(self):
        th.password("relief-reception")
        got = self.call(None, "POST", "/auth/login", login="relief-reception", password=th.PASSWORD)
        self.assertIsNone(got["hospital_id"])
        self.assertEqual({h["hospital_id"] for h in got["hospitals"]}, {MAA, SUN})
        self.call(got["token"], "GET", "/desk/patients", 403)                                                          # choose first
        one = self.call(got["token"], "POST", "/me/hospital", hospital_id=MAA)["token"]
        self.assertEqual(self.call(one, "GET", "/desk/patients?q=ENT0345678")["total"], 1)
        two = self.call(one, "POST", "/me/hospital", hospital_id=SUN)["token"]
        self.call(one, "GET", "/desk/patients", 401)                                                                   # the old token has ended
        self.assertEqual(self.call(two, "GET", "/desk/patients?q=ENT0345678")["total"], 0)


class Pages(Desk):
    def test_pages_are_served_with_a_strict_policy_and_working_modules(self):
        for path in ("/staff", f"/h/{MAA}"):
            r = self.http.get(path)
            self.assertEqual(r.status_code, 200)
            policy = r.headers["content-security-policy"]
            self.assertIn("script-src 'self'", policy)
            self.assertNotIn("unsafe", policy)
            for src in re.findall(r'(?:src|href)="(/assets/[^"]+)"', r.text):
                got = self.http.get(src)
                self.assertEqual(got.status_code, 200, src)
                if src.endswith(".js"):
                    self.assertTrue(got.headers["content-type"].startswith("text/javascript"), got.headers["content-type"])
        self.assertEqual(self.http.get("/assets/../staff.html").status_code, 404)

    def test_the_pages_never_put_data_into_markup(self):
        web = hospital_config.ROOT / "web"
        for f in [*web.rglob("*.js"), *web.rglob("*.html")]:
            text = f.read_text(encoding="utf-8")
            for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "http://", "https://cdn", "MAA ENT", "Kavitha"):
                self.assertNotIn(bad, text.replace("http://www.w3.org/2000/svg", ""), f.name)


if __name__ == "__main__":
    unittest.main()


@th.needs_postgres
class Migration(unittest.TestCase):
    def test_0003_goes_down_and_up_and_gives_older_bookings_a_reference(self):
        """On a database of its own: a booking made before the migration is in the ledger after it, and nothing older is lost on the way."""
        from scripts import backend_db
        urls = pg_cluster.database(f"desk_migration_{os.getpid()}_empty")
        count = "SELECT (SELECT count(*) FROM asknone.permissions), to_regclass('asknone.appointments') IS NOT NULL, (SELECT count(*) FROM pg_trigger WHERE tgname='keep_appointments')"
        with psycopg.connect(urls["admin"], autocommit=True) as c:
            self.assertEqual(c.execute(count).fetchone(), (44, True, 1))
            backend_db.migrate(urls["owner"], "0002", down=True)
            self.assertEqual(c.execute(count).fetchone(), (32, False, 0))
            c.execute("INSERT INTO asknone.tenants(id,name,status,synthetic,created_by,created_at,updated_at) VALUES('old','Old (synthetic)','ACTIVE',TRUE,'x','x','x')")
            c.execute("INSERT INTO asknone.patients(tenant_id,id,name,stage,updated_at) VALUES('old','PT-1','Someone (synthetic)',1,'x')")
            c.execute("INSERT INTO asknone.doctors(tenant_id,id,name,specialty) VALUES('old','D1','Dr. Old (demo)','ENT')")
            c.execute("INSERT INTO asknone.slots(tenant_id,doctor_id,start_at,status,patient_id,booked_at) VALUES('old','D1','2026-01-01T10:00+05:30','booked','PT-1','2025-12-30T10:00:00+00:00'), "
                      "('old','D1','2026-01-01T10:20+05:30','free',NULL,NULL)")
            backend_db.migrate(urls["owner"], "head")
            self.assertEqual(c.execute(count).fetchone(), (44, True, 1))
            rows = c.execute("SELECT id, patient_id, status, start_at FROM asknone.appointments").fetchall()
            self.assertEqual([r[1:] for r in rows], [("PT-1", "BOOKED", "2026-01-01T10:00+05:30")])
            self.assertRegex(rows[0][0], r"^APT-[0-9A-F]{8}$")

    def test_0003_goes_down_and_up_on_a_hospital_in_use(self):
        from asknone_hospital.tenancy.db import Database
        from scripts import backend_db, seed_hospital_demo
        urls = pg_cluster.database(f"desk_migration_{os.getpid()}_full")
        db = Database(urls["app"], urls["control"], pool_size=2)
        try:
            seed_hospital_demo.seed(db, urls["owner"], clock_spec=clock_mod.simulation_spec(START))
        finally:
            db.close()
        new = ["patient.lookup", "appointments.manage", "visits.manage"]
        # what 0005 adds goes and comes back with it (test_intelligence_migration.py); this test is about what was there before
        older_role = ("permission NOT LIKE 'reports.%%' AND NOT EXISTS (SELECT 1 FROM asknone.roles r WHERE r.tenant_id=p.tenant_id AND r.id=p.role_id AND r.template IN "
                      "('executive','general_manager','operations_manager','department_head','finance_head','hr_manager'))")
        older = ("patients", "conversations", "messages", "handoffs", "prescriptions", "care_team", "memberships", "membership_roles", "patient_placements", "audit_events")
        with psycopg.connect(urls["admin"], autocommit=True) as c:
            def one(sql, *a):
                return c.execute(sql, a).fetchone()[0]

            def kept():
                return {t: one(f"SELECT count(*) FROM asknone.{t}") for t in older} | {
                    "roles": one(f"SELECT count(*) FROM asknone.role_permissions p WHERE permission <> ALL(%s) AND {older_role}", new),
                    "grants": one("SELECT count(*) FROM asknone.access_grants WHERE split_part(item,'@',1) <> ALL(%s)", new),
                    "booked": one("SELECT count(*) FROM asknone.slots WHERE status='booked'")}

            def given():
                return [one(f"SELECT count(*) FROM asknone.role_permissions p WHERE permission = ANY(%s) AND {older_role}", new), one("SELECT count(*) FROM asknone.access_grants WHERE split_part(item,'@',1) = ANY(%s)", new)]
            before = kept()
            self.assertTrue(all(before.values()), before)
            self.assertTrue(all(given()))
            accounts = "SELECT count(*) FROM asknone.users"
            people = one(accounts)
            self.assertTrue(one("SELECT count(*) FROM asknone.user_passwords"))
            backend_db.migrate(urls["owner"], "0003", down=True)                    # only the sign-in: passwords go, people and patients stay (ADR-025)
            self.assertEqual((kept(), one(accounts), one("SELECT count(*) FROM asknone.login_codes")), (before, people, 0))
            backend_db.migrate(urls["owner"], "head")
            self.assertEqual((kept(), one(accounts), one("SELECT count(*) FROM asknone.user_passwords")), (before, people, 0))
            backend_db.migrate(urls["owner"], "0002", down=True)
            self.assertEqual((kept(), given()), (before, [0, 0]))
            backend_db.migrate(urls["owner"], "head")
            self.assertEqual((kept(), given()), (before, [0, 0]))                  # nobody gets the new permissions back by themselves
            self.assertEqual(one("SELECT count(*) FROM asknone.appointments WHERE status='BOOKED'"), before["booked"])
            forced = "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname='tenant_id' WHERE n.nspname='asknone' AND c.relkind='r' AND NOT (c.relrowsecurity AND c.relforcerowsecurity) AND has_table_privilege('asknone_app', c.oid, 'SELECT')"
            self.assertEqual(one(forced), 0)
