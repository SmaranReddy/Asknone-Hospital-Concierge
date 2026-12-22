"""Insights (ADR-017): metric definitions, time boundaries, filters, tenant isolation, access, privacy, Ask-your-data grounding
and fallbacks, the dashboard page, and the synthetic workload. Synthetic patients and fabricated "(demo)" staff only; no network."""
import inspect
import json
import os
import random
import re
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from asknone_hospital import insights, insights_ask, llm_client
from asknone_hospital.agent import handle_message
from asknone_hospital.insights import Filters, Req
from asknone_hospital.staff import runtime as staff_runtime
from asknone_hospital.staff.scope import StaffAuthRequired, StaffForbidden, StaffScope
from asknone_hospital.storage import Store
from tests.helpers import T0

SECRET = "Kamala here, why is the bill higher than the estimate?"      # patient text: must never appear in analytics output
STAFF_TEXT = "I spoke to the TPA about Mr Rao, policy 77-ABC"          # staff reply text (lives in audit details): never read
UTC = timezone.utc


def ist_day(d):
    return insights.local_day(d)


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "i.db"))
        self.auth, _ = staff_runtime.build(self.store, {})
        p = mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "0"})
        p.start()
        self.addCleanup(p.stop)
        llm_client.reset_status()

    def tearDown(self):
        self.tmp.cleanup()

    def request(self, pid, text, at):
        conv = self.store.create_conversation(pid)
        r = handle_message(self.store, self.store.get_patient(pid), conv, text, now=at)
        return conv, r["handoff_id"]

    def scope(self, sid):
        return StaffScope(self.auth, self.store, self.auth._issue_session(sid))

    def scenario(self):
        """h1: accepted at +10, reopened, re-accepted at +80, resolved at +100, confirmed. h2: never accepted, escalated twice."""
        s = self.store
        _, h1 = self.request("PT-1001", "I'd like to talk to a human", T0)
        self.assertTrue(s.accept_handoff(h1, "x", T0 + timedelta(minutes=10), reviewer_id="ST-005"))
        self.assertTrue(s.human_reply(h1, "x", STAFF_TEXT, T0 + timedelta(minutes=20), reviewer_id="ST-005"))
        self.assertTrue(s.resolve_handoff(h1, "x", "done", T0 + timedelta(minutes=60), reviewer_id="ST-005"))
        self.assertTrue(s.reopen_handoff(h1, now=T0 + timedelta(minutes=70)))
        self.assertTrue(s.accept_handoff(h1, "x", T0 + timedelta(minutes=80), reviewer_id="ST-005"))
        self.assertTrue(s.resolve_handoff(h1, "x", "done again", T0 + timedelta(minutes=100), reviewer_id="ST-005"))
        self.assertTrue(s.confirm_resolution(h1, T0 + timedelta(minutes=110)))
        _, h2 = self.request("PT-1003", SECRET, T0 + timedelta(hours=1))
        s.escalate_overdue(T0 + timedelta(days=1))
        s.escalate_overdue(T0 + timedelta(days=1, hours=2))         # a second breach event for the same request
        return h1, h2

    def report(self, now=None, **kw):
        now = now or T0 + timedelta(days=2)
        f = Filters(start=ist_day(T0), end=ist_day(now), **kw)
        return insights.build(self.store, f, now)


# ------------------------------------------------------------------------------------------------ metric definitions
class MetricDefinitions(StoreCase):
    def test_history_not_the_current_row_drives_the_figures(self):
        h1, h2 = self.scenario()
        r = self.report()
        k, o = r["kpis"], r["outcomes"]
        self.assertEqual(k["total"], 2)
        self.assertEqual(k["time_to_accept"]["n"], 1)
        self.assertEqual(k["time_to_accept"]["mean_min"], 10.0)        # FIRST acceptance, not the re-accept at +80
        self.assertEqual(k["time_to_first_response"]["mean_min"], 20.0)
        self.assertEqual(k["time_to_resolve"]["mean_min"], 100.0)      # the current resolution
        self.assertEqual((o["resolved_now"], o["family_confirmed"], o["confirmation_rate"]), (1, 1, 1.0))
        self.assertEqual((o["ever_resolved"], o["reopened"], o["reopen_rate"], o["reopen_events"]), (1, 1, 1.0, 1))

    def test_breaches_counted_once_and_attributed_to_the_first_team(self):
        h1, h2 = self.scenario()
        first_team = self.store.get_handoff(h2)["original_assigned_to"]
        now_team = self.store.get_handoff(h2)["assigned_to"]
        self.assertNotEqual(first_team, now_team)                       # escalation moved it up the chain
        r = self.report()
        sla = r["kpis"]["sla"]
        self.assertEqual(sla["breached"], 1)                            # two breach events, one request
        self.assertEqual(r["trends"]["rows"][1]["first_breaches"] + r["trends"]["rows"][0]["first_breaches"], 1)
        self.assertEqual(r["kpis"]["escalation"]["escalated"], 1)
        self.assertEqual(r["breakdowns"]["sla_breach_kinds"], {"accept": 1, "resolve": 0})
        teams = {t["team"]: t for t in r["teams"]}
        self.assertEqual(teams[first_team]["sla_breached"], 1)          # attributed to the team it was routed to
        self.assertEqual(teams[now_team]["open_now"], 1)                # ... and held by the chain team now
        self.assertEqual(teams[now_team]["incoming"], 0)

    def test_breach_rate_excludes_requests_not_yet_due(self):
        now = T0 + timedelta(days=2)
        self.scenario()
        self.request("PT-1005", "I'd like to talk to a human", now - timedelta(minutes=1))
        k = self.report(now=now)["kpis"]
        self.assertEqual(k["total"], 3)
        self.assertEqual((k["sla"]["eligible"], k["sla"]["not_yet_due"]), (2, 1))
        self.assertEqual(k["sla"]["rate"], 0.5)

    def test_repeat_requests_are_absorbed_not_double_counted(self):
        conv, h = self.request("PT-1003", SECRET, T0)
        typ = self.store.get_handoff(h)["handoff_type"]
        _, created = self.store.create_handoff(self.store.get_patient("PT-1003"), conv, typ, "NORMAL", "x", "s", "again",
                                               now=T0 + timedelta(minutes=5))
        self.assertFalse(created)
        r = self.report()
        self.assertEqual(r["kpis"]["total"], 1)
        self.assertEqual(r["outcomes"]["repeat_requests_absorbed"], 1)

    def test_backlog_over_time_is_rebuilt_from_history(self):
        self.scenario()
        rows = self.report()["trends"]["rows"]
        self.assertEqual(rows[0]["open_at_end"], 1)                     # h1 closed on day one, h2 open
        self.assertEqual(rows[0]["resolutions"], 2)                     # resolved, reopened, resolved again
        self.assertEqual(sum(r["raised"] for r in rows), 2)

    def test_missing_history_falls_back_to_the_row_and_is_reported(self):
        h1, h2 = self.scenario()
        with self.store.connect() as con:                               # an older record without lifecycle events (test database)
            con.execute("DELETE FROM audit_events WHERE handoff_id=?", (h2,))
        r = self.report()
        self.assertEqual(r["record"]["without_history"], 1)
        self.assertEqual(r["kpis"]["sla"]["breached"], 1)               # sla_breached on the row still counts
        self.assertEqual(r["kpis"]["total"], 2)

    def test_empty_period_says_so_and_never_shows_zero_as_a_time(self):
        r = self.report()
        k = r["kpis"]
        self.assertEqual(k["total"], 0)
        self.assertIsNone(k["time_to_accept"]["mean_min"])
        self.assertIsNone(k["sla"]["rate"])
        self.assertIsNone(r["outcomes"]["confirmation_rate"])
        self.assertIn("No requests were raised", r["summary"][0])

    def test_every_handoff_type_of_every_manifest_has_a_category(self):
        root = Path(insights.__file__).resolve().parent.parent / "config" / "hospitals"
        for m in root.glob("*/manifest.json"):
            for t in json.loads(m.read_text(encoding="utf-8"))["routing"]["handoff_types"]:
                self.assertIn(t, insights.CATEGORY_OF, f"{m.parent.name}: {t}")
        self.assertTrue(set(insights.CATEGORY_OF.values()) <= set(insights.CATEGORIES))


# ------------------------------------------------------------------------------------------------ pure aggregation
def mk(created, team="Patient-relations executive", typ="human_requested", status="PENDING", accept=None, resolved=None,
       breaches=(), confirmed=None, reopens=(), due=None, priority="NORMAL", key=None):
    return Req(key=key or f"k{random.random()}", handoff_type=typ, category=insights.category_of(typ), team=team, current_team=team,
               priority=priority, status=status, created=created, first_accept=accept, first_response=None,
               resolved_now=resolved if status == "RESOLVED" else None, resolutions=[resolved] if resolved else [],
               reopens=list(reopens), confirmed_now=confirmed, breaches=list(breaches), escalations=[], backup_moves=0,
               duplicates=[], unstaffed=False, due_at=due, history=True)


class Boundaries(StoreCase):
    def test_hospital_local_day_boundaries(self):
        before = datetime(2026, 12, 4, 18, 29, tzinfo=UTC)               # 23:59 IST on 4 Dec
        after = datetime(2026, 12, 4, 18, 31, tzinfo=UTC)                # 00:01 IST on 5 Dec
        now = datetime(2026, 12, 6, 6, 0, tzinfo=UTC)
        reqs = [mk(before), mk(after)]
        one = insights.build(self.store, Filters(date(2026, 12, 4), date(2026, 12, 4)), now, reqs=reqs)
        two = insights.build(self.store, Filters(date(2026, 12, 5), date(2026, 12, 5)), now, reqs=reqs)
        self.assertEqual((one["kpis"]["total"], two["kpis"]["total"]), (1, 1))

    def test_requests_after_now_are_not_counted(self):
        now = datetime(2026, 12, 6, 6, 0, tzinfo=UTC)
        reqs = [mk(now - timedelta(hours=1)), mk(now + timedelta(hours=1))]
        r = insights.build(self.store, Filters(date(2026, 12, 6), date(2026, 12, 6)), now, reqs=reqs)
        self.assertEqual(r["kpis"]["total"], 1)

    def test_previous_period_comparison_only_when_covered_and_large_enough(self):
        now = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)
        cur = [mk(datetime(2026, 12, 18, 6, tzinfo=UTC)) for _ in range(6)]
        f = Filters(date(2026, 12, 14), date(2026, 12, 20))
        self.assertIsNone(insights.build(self.store, f, now, reqs=cur)["volume_change"])          # history starts in the period
        self.assertFalse(insights.build(self.store, f, now, reqs=cur)["period"]["previous"]["covered"])
        old = [mk(datetime(2026, 12, 1, 6, tzinfo=UTC))]                                          # the record starts before both
        prev_small = old + [mk(datetime(2026, 12, 8, 6, tzinfo=UTC)) for _ in range(3)]
        r = insights.build(self.store, f, now, reqs=cur + prev_small)
        self.assertTrue(r["period"]["previous"]["covered"])
        self.assertIsNone(r["volume_change"])                                                  # fewer than MIN_COMPARABLE
        prev = old + [mk(datetime(2026, 12, 8, 6, tzinfo=UTC)) for _ in range(5)]
        self.assertEqual(insights.build(self.store, f, now, reqs=cur + prev)["volume_change"], 0.2)

    def test_an_unfinished_period_is_flagged_not_shown_as_a_drop(self):
        now = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)                   # 11:30 IST on 20 Dec
        rows = insights.build(self.store, Filters(date(2026, 12, 14), date(2026, 12, 20)), now, reqs=[])["trends"]["rows"]
        self.assertEqual([r["partial"] for r in rows], [False] * 6 + [True])
        rows = insights.build(self.store, Filters(date(2026, 10, 10), date(2026, 12, 20), granularity="week"), now, reqs=[])["trends"]["rows"]
        self.assertTrue(rows[0]["partial"])                              # cut by the range start (10 Oct is a Saturday)
        self.assertTrue(rows[-1]["partial"])                             # still running
        self.assertFalse(any(r["partial"] for r in rows[1:-1]))

    def test_weekly_and_monthly_need_enough_days(self):
        now = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)
        f = insights.validate_filters(Filters(date(2026, 12, 14), date(2026, 12, 20), granularity="week"), self.store.hospital)
        self.assertEqual(f.granularity, "day")
        r = insights.build(self.store, Filters(date(2026, 10, 1), date(2026, 12, 20), granularity="month"), now, reqs=[])
        self.assertEqual([x["bucket"] for x in r["trends"]["rows"]], ["Oct 2026", "Nov 2026", "Dec 2026"])


class Filtering(StoreCase):
    def setUp(self):
        super().setUp()
        rng = random.Random(7)
        self.now = datetime(2026, 12, 20, 6, 0, tzinfo=UTC)
        teams = list(self.store.hospital.teams)[:5]
        types = list(insights.CATEGORY_OF)
        self.reqs = []
        for _ in range(400):
            c = self.now - timedelta(minutes=rng.randrange(1, 60 * 24 * 30))
            st = rng.choice(["PENDING", "HUMAN_ACTIVE", "RESOLVED", "RESOLVED"])
            acc = c + timedelta(minutes=rng.randrange(1, 300)) if st != "PENDING" else None
            res = acc + timedelta(minutes=rng.randrange(1, 900)) if st == "RESOLVED" else None
            if res and res > self.now:
                res, st = None, "HUMAN_ACTIVE"
            self.reqs.append(mk(c, team=rng.choice(teams), typ=rng.choice(types), status=st, accept=acc, resolved=res,
                                confirmed=res if res and rng.random() < .6 else None, priority=rng.choice(insights.PRIORITIES),
                                breaches=[c + timedelta(minutes=30)] if rng.random() < .3 else [], due=c + timedelta(minutes=60)))
        self.f = Filters(ist_day(self.now) - timedelta(days=13), ist_day(self.now))

    def build(self, **kw):
        f = Filters(self.f.start, self.f.end, **kw)
        return insights.build(self.store, f, self.now, reqs=self.reqs)

    def test_parts_add_up_to_the_total(self):
        r = self.build()
        total = r["kpis"]["total"]
        self.assertGreater(total, 50)
        self.assertEqual(sum(c["count"] for c in r["categories"]), total)
        self.assertEqual(sum(t["incoming"] for t in r["teams"]), total)
        self.assertEqual(sum(x["raised"] for x in r["trends"]["rows"]), total)
        self.assertEqual(sum(r["breakdowns"]["by_priority"].values()), total)
        self.assertEqual(r["kpis"]["open"] + r["kpis"]["resolved"] + r["kpis"]["closed_legacy"], total)

    def test_every_filter_narrows_every_section_consistently(self):
        base = self.build()
        team = base["teams"][0]["team"]
        cat = base["categories"][0]["category"]
        for kw, expect in (({"team": team}, base["teams"][0]["incoming"]),
                           ({"category": cat}, base["categories"][0]["count"]),
                           ({"status": "open"}, base["kpis"]["open"]),
                           ({"status": "awaiting"}, base["kpis"]["awaiting_confirmation"]),
                           ({"priority": "URGENT"}, base["breakdowns"]["by_priority"]["URGENT"])):
            with self.subTest(kw):
                r = self.build(**kw)
                self.assertEqual(r["kpis"]["total"], expect)
                self.assertEqual(sum(c["count"] for c in r["categories"]), expect)
                self.assertEqual(sum(x["raised"] for x in r["trends"]["rows"]), expect)

    def test_planted_filter_values_are_refused(self):
        for kw in ({"team": "Another hospital's desk"}, {"category": "x"}, {"status": "DROP TABLE"}, {"priority": "LOW"},
                   {"granularity": "hour"}):
            with self.subTest(kw), self.assertRaises(insights.FilterError):
                insights.validate_filters(Filters(self.f.start, self.f.end, **kw), self.store.hospital)
        with self.assertRaises(insights.FilterError):
            insights.validate_filters(Filters(self.f.end, self.f.start), self.store.hospital)

    def test_large_dataset_stays_responsive(self):
        rng = random.Random(3)
        teams = list(self.store.hospital.teams)
        reqs = [mk(self.now - timedelta(minutes=rng.randrange(1, 60 * 24 * 80)), team=rng.choice(teams),
                   typ=rng.choice(list(insights.CATEGORY_OF)), status="RESOLVED" if rng.random() < .7 else "PENDING",
                   accept=self.now - timedelta(minutes=1), resolved=self.now - timedelta(minutes=1)) for _ in range(6000)]
        t = time.perf_counter()
        r = insights.build(self.store, Filters(ist_day(self.now) - timedelta(days=89), ist_day(self.now)), self.now, reqs=reqs)
        self.assertLess(time.perf_counter() - t, 5.0)
        self.assertEqual(r["kpis"]["total"], 6000)


# ------------------------------------------------------------------------------------------------ access, privacy, isolation
class AccessAndPrivacy(StoreCase):
    def test_only_ops_view_may_read_or_ask_and_denials_are_audited(self):
        self.scenario()
        coord = self.scope("ST-005")
        with self.assertRaises(StaffForbidden):
            coord.insights()
        with self.assertRaises(StaffForbidden):
            coord.ask_insights("Which team has the most open requests?")
        self.assertEqual(sum(1 for e in self.store.list_audit(50) if e["event_type"] == "staff.denied"), 2)
        for sid in ("ST-012", "ST-015"):                                # supervisor, auditor
            r = self.scope(sid).insights(now=T0 + timedelta(days=2))
            self.assertEqual(r["hospital"]["id"], self.store.hospital.hospital_id)
        events = [e["event_type"] for e in self.store.list_audit(100)]
        self.assertIn("staff.viewed_insights", events)

    def test_an_ended_session_reads_nothing(self):
        s = self.scope("ST-012")
        s.logout()
        with self.assertRaises(StaffAuthRequired):
            s.insights()

    def test_output_holds_no_patient_text_names_or_identifiers(self):
        self.scenario()
        sup = self.scope("ST-012")
        now = T0 + timedelta(days=2)
        f = Filters(ist_day(T0), ist_day(now))
        blob = json.dumps(sup.insights(f, now)) + json.dumps(sup.ask_insights("Why are billing requests delayed?", f, now))
        low = blob.lower()
        for p in self.store.list_patients():
            self.assertNotIn(p["name"].lower(), low)
        for needle in ("kamala", "higher than the estimate", "policy 77-abc", "mr rao", "rahul", "(demo)"):
            self.assertNotIn(needle, low)
        for pat in (r"PT-\d{4}", r"HN-[0-9A-F]{6,}", r"\bST-\d{3}\b", r"CONV-"):
            self.assertIsNone(re.search(pat, blob), pat)

    def test_ask_refuses_another_hospitals_team_and_caps_the_period(self):
        sup = self.scope("ST-012")
        now = T0 + timedelta(days=2)
        with self.assertRaises(insights.FilterError):                    # a planted filter through the direct call
            sup.ask_insights("How many requests breached their SLA?", Filters(ist_day(T0), ist_day(now), team="TPA & pre-authorisation desk"), now)
        r = sup.ask_insights("How many requests breached their SLA in the last 900 days?", now=now)
        start, end = (date.fromisoformat(x) for x in (r["period"]["start"], r["period"]["end"]))
        self.assertLessEqual((end - start).days + 1, insights.MAX_RANGE_DAYS)

    def test_ask_audit_never_stores_the_question_text(self):
        self.scope("ST-012").ask_insights("How many requests were reopened this week?")
        ev = next(e for e in self.store.list_audit(20) if e["event_type"] == "staff.asked_insights")
        self.assertNotIn("reopened this week", ev["details"])
        self.assertIn("question_chars", ev["details"])

    def test_queries_never_select_text_columns_or_audit_details(self):
        src = inspect.getsource(insights.load) + insights._HANDOFF_COLS
        for col in ("summary", "transcript", "latest_request", "reviewer_note", "context_json", "records_json", "details", "patient_id",
                    "conversation_id", "accepted_by,", "assigned_person"):
            self.assertNotIn(col, src.replace("handoff_id", ""), col)
        self.assertNotIn("from patients", (inspect.getsource(insights) + inspect.getsource(insights_ask)).lower())
        self.assertNotIn("from messages", (inspect.getsource(insights) + inspect.getsource(insights_ask)).lower())

    def test_a_report_shows_only_its_own_hospitals_adapter_counters(self):
        own = {f"{p.adapter}/{name}": {"available": 2} for name, p in self.store.hospital.data_domains.items()}
        foreign = {"synthetic_ops/billing": {"failed": 9}} if self.store.hospital.domain("billing").adapter != "synthetic_ops" else {}
        r = insights.build(self.store, adapter_health={**own, **foreign}, now=T0)
        reads = r["data_availability"]["process_reads"]
        self.assertEqual(len(reads), len(own))
        self.assertTrue(all(x["failed"] == 0 for x in reads))


# ------------------------------------------------------------------------------------------------ Ask your data
class AskRouting(StoreCase):
    def test_example_questions_route_to_approved_topics(self):
        h = self.store.hospital
        cases = {
            "Which department has the highest pending workload?": ["team_workload"],
            "What are the most common patient requests this month?": ["categories"],
            "How many requests breached their SLA this week?": ["sla"],
            "Which teams have the longest average acceptance time?": ["team_acceptance"],
            "Are insurance enquiries increasing?": ["category_trend"],
            "What percentage of resolved requests received family confirmation?": ["confirmation"],
            "How many requests were reopened?": ["reopened"],
        }
        for q, topics in cases.items():
            with self.subTest(q):
                self.assertEqual(insights_ask.route(q, h)["topics"][:len(topics)], topics)
        why = insights_ask.route("Why are discharge requests frequently delayed?", h)
        self.assertTrue(why["why"])
        self.assertEqual(why["category"], "Discharge")
        self.assertIn("team_resolution", why["topics"])
        self.assertTrue(all(t in insights_ask.TOPICS for q in cases for t in insights_ask.route(q, h)["topics"]))

    def test_named_periods(self):
        now = datetime(2026, 12, 17, 6, 0, tzinfo=UTC)                  # Thursday in IST
        self.assertEqual(insights_ask.period_from_question("breaches this week", now)[:2], (date(2026, 12, 14), date(2026, 12, 17)))
        self.assertEqual(insights_ask.period_from_question("this month", now)[:2], (date(2026, 12, 1), date(2026, 12, 17)))
        self.assertEqual(insights_ask.period_from_question("in the last 10 days", now)[:2], (date(2026, 12, 8), date(2026, 12, 17)))
        self.assertIsNone(insights_ask.period_from_question("how many requests", now))

    def test_questions_identifying_a_person_or_record_are_refused_before_anything_runs(self):
        names = [p["name"] for p in self.store.list_patients()]
        self.assertIsNone(insights_ask.screen("How many requests were raised between 2026-12-01 and 2026-12-10?", names))
        with mock.patch.object(insights, "build") as build:
            for q in (f"How is {names[2]} doing?", "What happened to PT-1003?", "Status of HN-1A2B3C4D", "Call +91 98765 43210",
                      names[0].split()[0] + " complained, how many complaints?"):
                with self.subTest(q):
                    r = insights_ask.answer(self.store, q, patient_names=names)
                    self.assertEqual(r["source"], "refused")
                    self.assertEqual(r["facts"], [])
            build.assert_not_called()

    def test_off_topic_questions_get_the_scope_not_an_invention(self):
        r = insights_ask.answer(self.store, "What is the weather in Chennai?")
        self.assertEqual((r["source"], r["facts"]), ("unanswerable", []))
        self.assertIn("I can only answer", r["answer"])

    def test_why_questions_state_that_causes_are_not_recorded(self):
        self.scenario()
        r = insights_ask.answer(self.store, "Why are billing requests delayed?", now=T0 + timedelta(days=2))
        self.assertEqual(r["source"], "computed")
        self.assertIn("not why", r["answer"])
        self.assertIsNone(insights_ask._CAUSAL.search(r["answer"]))


class AskGrounding(StoreCase):
    def setUp(self):
        super().setUp()
        self.scenario()
        self.now = T0 + timedelta(days=2)
        self.f = Filters(ist_day(T0), ist_day(self.now))
        self.calls = []

    def fake(self, text, stop="end_turn"):
        def call(site, timeout, **params):
            self.calls.append((site, params))
            llm_client._note(site, "ok")
            return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=text)])
        return mock.patch.object(llm_client, "call", side_effect=call)

    def ask(self, q="How many requests breached their SLA?"):
        with mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "1"}):
            return insights_ask.answer(self.store, q, self.f, self.now, patient_names=[p["name"] for p in self.store.list_patients()])

    def test_a_grounded_answer_is_used(self):
        with self.fake("Between 2026-12-03 and 2026-12-05, 1 of 2 requests whose due time passed breached an SLA (50%)."):
            r = self.ask()
        self.assertEqual((r["source"], r["ai"]), ("ai", "used"))
        self.assertTrue(r["facts"])

    def test_an_invented_number_is_rejected_and_the_computed_answer_shown(self):
        with self.fake("37 requests breached their SLA (50%)."):
            r = self.ask()
        self.assertEqual((r["source"], r["ai"]), ("computed", "rejected"))
        self.assertEqual(r["answer"], r["computed_answer"])
        self.assertGreaterEqual(llm_client.status()["rejected"], 1)

    def test_causal_and_satisfaction_claims_are_rejected(self):
        for text in ("1 request breached because the billing team was short-staffed.",
                     "Patient satisfaction is 100% for resolved requests."):
            with self.subTest(text), self.fake(text):
                self.assertEqual(self.ask()["ai"], "rejected")

    def test_model_unavailable_refused_or_cut_off_falls_back(self):
        with mock.patch.object(llm_client, "call", return_value=None):
            r = self.ask()
        self.assertEqual((r["source"], r["ai"]), ("computed", "unavailable"))
        self.assertTrue(r["answer"])

    def test_disabled_means_no_call_at_all(self):
        with mock.patch.object(llm_client, "call") as call:
            r = insights_ask.answer(self.store, "How many requests breached their SLA?", self.f, self.now)
        call.assert_not_called()
        self.assertEqual((r["source"], r["ai"]), ("computed", "off"))

    def test_the_model_receives_aggregates_only(self):
        with self.fake("1 of 2."):
            self.ask("Why are billing requests delayed?")
        payload = json.dumps([p for _s, p in self.calls], default=str).lower()
        for p in self.store.list_patients():
            self.assertNotIn(p["name"].lower(), payload)
        for needle in ("kamala", "higher than the estimate", "policy 77-abc", "pt-10", "hn-", "st-0"):
            self.assertNotIn(needle, payload)

    def test_the_model_may_only_pick_topics_from_the_list(self):
        def call(site, timeout, **params):
            self.calls.append(site)
            if site == "insights.pick_topics":
                return SimpleNamespace(stop_reason="end_turn",
                                       content=[SimpleNamespace(type="text", text='{"topics": ["sla", "delete_everything"]}')])
            return None
        with mock.patch.object(llm_client, "call", side_effect=call):
            r = self.ask("Give me the overall picture for the board meeting")
        self.assertEqual(r["topics"], ["sla"])
        self.assertEqual(self.calls, ["insights.pick_topics", "insights.answer"])


# ------------------------------------------------------------------------------------------------ the page
class DashboardPage(unittest.TestCase):
    def setUp(self):
        from streamlit.testing.v1 import AppTest
        import tests.apptest_compat  # noqa: F401
        from tests.auth_helpers import mint_staff_token
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"ASKNONE_DB_PATH": os.path.join(self.tmp.name, "ui.db"), "ASKNONE_USE_LLM": "0"})
        self.env.start()
        self.mint = mint_staff_token
        root = Path(__file__).resolve().parent.parent
        self.at = AppTest.from_file(str(root / "app.py"), default_timeout=90)
        self.at.session_state["view"] = "app"
        self.at.session_state["nav"] = "📊 Insights"

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def text(self):
        return " ".join(m.value for m in self.at.markdown)

    def test_supervisor_sees_the_dashboard_and_can_ask(self):
        store = Store(os.environ["ASKNONE_DB_PATH"])
        conv = store.create_conversation("PT-1003")
        handle_message(store, store.get_patient("PT-1003"), conv, SECRET, now=store.now() - timedelta(hours=2))
        self.at.session_state["staff_token"] = self.mint("ST-012")
        self.at.run()
        self.assertFalse(self.at.exception, [e.value for e in self.at.exception])
        page = self.text()
        for words in ("How requests are being coordinated", "Total requests", "SLA breach rate", "Department performance",
                      "Hospital information availability", "Top request categories", "Summary"):
            self.assertIn(words, page)
        self.assertNotIn("Kamala", page)
        self.at.text_input(key="ins_q").set_value("Which department has the highest pending workload?")
        [b for b in self.at.button if b.label == "Ask"][0].click()
        self.at.run()
        self.assertFalse(self.at.exception, [e.value for e in self.at.exception])
        self.assertIn("Computed from the metrics (no AI)", self.text())

    def test_a_coordinator_gets_no_figures(self):
        self.at.session_state["staff_token"] = self.mint("ST-005")
        self.at.run()
        self.assertFalse(self.at.exception, [e.value for e in self.at.exception])
        self.assertIn("Insights need the supervisor or auditor role.", " ".join(i.value for i in self.at.info))
        self.assertNotIn("Total requests", self.text())


# ------------------------------------------------------------------------------------------------ synthetic hospitals A and B
class SyntheticHospitals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_synthetic_env import Built
        cls.Built = Built
        Built.build_all()

    @classmethod
    def tearDownClass(cls):
        cls.Built.cleanup()

    def setUp(self):
        p = mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "0", "ASKNONE_DEMO_OTP_CONSOLE": "0"})
        p.start()
        self.addCleanup(p.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def env(self, h, name, days=3):
        from synthetic_env import environment, workload
        env = environment.prepare(h, Path(self.tmp.name) / f"{name}.db", self.Built.copy(h, name))
        counts = workload.generate(env, days)
        return env, counts

    def test_workload_is_reproducible_and_goes_through_the_real_workflow(self):
        from synthetic_env import operational
        a, c1 = self.env("hospital-b-advanced", "b1")
        b, c2 = self.env("hospital-b-advanced", "b2")
        self.assertEqual(c1, c2)
        self.assertGreater(c1["requests"], 10)
        f = Filters(ist_day(operational.AS_OF) - timedelta(days=3), ist_day(operational.AS_OF))
        r1 = insights.build(a.store, f, operational.AS_OF)
        r2 = insights.build(b.store, f, operational.AS_OF)
        for k in ("kpis", "categories", "teams", "outcomes", "trends"):
            self.assertEqual(r1[k], r2[k], k)
        events = {e["event_type"] for e in a.store.list_audit(5000)}
        self.assertTrue({"handoff.created", "handoff.accepted", "handoff.resolved", "staff.action"} <= events)
        self.assertIn("synthetic.workload_generated", events)

    def test_each_hospital_sees_only_its_own_teams_and_sources(self):
        from synthetic_env import operational
        a, _ = self.env("hospital-a-low-maturity", "a")
        b, _ = self.env("hospital-b-advanced", "b")
        f = Filters(ist_day(operational.AS_OF) - timedelta(days=3), ist_day(operational.AS_OF))
        ra, rb = insights.build(a.store, f, operational.AS_OF), insights.build(b.store, f, operational.AS_OF)
        self.assertTrue({t["team"] for t in ra["teams"]} <= set(a.hospital.teams))
        self.assertTrue({t["team"] for t in rb["teams"]} <= set(b.hospital.teams))
        self.assertFalse({t["team"] for t in ra["teams"]} & set(b.hospital.teams) - set(a.hospital.teams))
        self.assertEqual({d["adapter"] for d in ra["data_availability"]["domains"]},
                         {a.hospital.domain(n).adapter for n in a.hospital.data_domains})
        with self.assertRaises(insights.FilterError):                   # another hospital's team cannot even be asked for
            insights.validate_filters(Filters(f.start, f.end, team="TPA & pre-authorisation desk"), a.hospital)
        sup = a.staff(a.member("Medical superintendent"))
        self.assertEqual(sup.insights(f, operational.AS_OF)["hospital"]["id"], "hospital-a-low-maturity")
        self.assertGreater(ra["data_availability"]["requests_routed"], 0)    # Hospital A: manual and unavailable information

    def test_workload_bounds(self):
        from synthetic_env import environment, workload
        env = environment.prepare("hospital-a-low-maturity", Path(self.tmp.name) / "x.db", self.Built.copy("hospital-a-low-maturity", "x"))
        for bad in (0, 121):
            with self.assertRaises(ValueError):
                workload.generate(env, bad)


if __name__ == "__main__":
    unittest.main()
