"""Metric definitions against results worked out by hand (REPORT_METRIC_CATALOG.md). No database: a request is its row and its audit events.

Times are written in India time. The small dataset, all in the week of Monday 7 December 2026:

  A  Billing,   raised Mon 10:00, accept by 10:30, accepted 10:20, resolve by Mon 14:20, reply 10:25, resolved Mon 12:00
  B  Billing,   raised Mon 11:00, accept by 11:30, accepted 11:45 (LATE, before any scheduler alarm), resolve by Mon 15:45, resolved Tue 09:45 (LATE)
  C  Insurance, raised Fri 23:50, accept by Sat 00:20, never accepted; alarm Sat 00:25, escalated to the Duty manager
  D  Billing,   raised Sun 6 Dec 20:00, accept by 20:30, accepted 20:10, resolve by Mon 00:10, resolved Mon 08:00 (LATE); reopened Tue 10:00,
                accept by 10:30, accepted 10:15, resolve by Tue 14:15, resolved Tue 14:00
  E  Billing,   raised Wed 09:00, accept by 09:30, accepted 09:10, resolve by Wed 13:10, given to Insurance Wed 10:00 (accept by 10:30), accepted 10:40 (LATE),
                resolve by Wed 14:40, still open
"""
import unittest
from datetime import date, datetime, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from asknone_hospital.insights import DISPLAY_TZ
from asknone_hospital.tenancy.intelligence import engine, facts, metrics, periods


def ist(text):
    return datetime.fromisoformat(f"2026-{text}:00").replace(tzinfo=DISPLAY_TZ).astimezone(timezone.utc)


def iso(text):
    return text and ist(text).isoformat()


def ev(kind, at, **details):
    base = dict.fromkeys(("due_at", "resolve_due_at", "assigned_to", "to_team", "priority", "staff_id", "fingerprint"))
    for k in ("due_at", "resolve_due_at"):
        if k in details:
            details[k] = iso(details[k])
    return {**base, "event_type": f"handoff.{kind}", "created_at": iso(at), **details}


def row(id_, team, status, kind="billing_explanation", **more):
    return {**dict.fromkeys(("accepted_at", "first_response_at", "resolved_at", "due_at", "due_kind", "accepted_by_id", "assigned_staff_id")), "id": id_, "handoff_type": kind, "priority": "NORMAL",
            "status": status, "assigned_to": team, "original_assigned_to": team, "created_at": iso("12-07T10:00"), "reopened_count": 0, **more}


def made(at, due, team="Billing", priority="NORMAL"):
    return ev("created", at, due_at=due, assigned_to=team, priority=priority)


def took(at, due, who="S1", kind="accepted"):
    return ev(kind, at, resolve_due_at=due, staff_id=who)


DATA = {
    "A": (row("A", "Billing", "RESOLVED", first_response_at=iso("12-07T10:25")),
          [made("12-07T10:00", "12-07T10:30"), took("12-07T10:20", "12-07T14:20"), ev("resolved", "12-07T12:00", staff_id="S1")]),
    "B": (row("B", "Billing", "RESOLVED"),
          [made("12-07T11:00", "12-07T11:30"), took("12-07T11:45", "12-07T15:45", "S2"), ev("resolved", "12-08T09:45", staff_id="S2")]),
    "C": (row("C", "Duty manager", "PENDING", priority="HIGH", original_assigned_to="Insurance"),
          [made("12-11T23:50", "12-12T00:20", "Insurance"), ev("sla_breached", "12-12T00:25", due_at="12-12T00:20"), ev("escalated", "12-12T00:25", to_team="Duty manager", due_at="12-12T01:10")]),
    "D": (row("D", "Billing", "RESOLVED", priority="HIGH", reopened_count=1),
          [made("12-06T20:00", "12-06T20:30"), took("12-06T20:10", "12-07T00:10"), ev("resolved", "12-07T08:00", staff_id="S1"), ev("reopened", "12-08T10:00", due_at="12-08T10:30"),
           took("12-08T10:15", "12-08T14:15", "S2"), ev("resolved", "12-08T14:00", staff_id="S2")]),
    "E": (row("E", "Insurance", "HUMAN_ACTIVE", original_assigned_to="Billing"),
          [made("12-09T09:00", "12-09T09:30"), took("12-09T09:10", "12-09T13:10"), ev("reassigned", "12-09T10:00", to_team="Insurance", due_at="12-09T10:30"),
           took("12-09T10:40", "12-09T14:40", "S3")]),
}


def world(*keys, now="12-14T09:00", **more):
    return SimpleNamespace(requests=[facts.replay(*DATA[k]) for k in keys or DATA], now=ist(now), **more)


def week(now="12-14T09:00"):
    return periods.resolve("custom", ist(now), date(2026, 12, 7), date(2026, 12, 13))


def day(d, now="12-14T09:00"):
    return periods.resolve("custom", ist(now), date(2026, 12, d), date(2026, 12, d))


class Base(unittest.TestCase):
    def of(self, metric, p=None, w=None):
        m = metrics.METRICS[metric]
        found = m.find(w or world(), p or week())
        return metrics._figure(m, found.items), found

    def value(self, metric, p=None, w=None):
        return self.of(metric, p, w)[0]["value"]

    def grouped(self, first, last, metric="new_requests", now="12-14T09:00", by="department", **more):
        access = SimpleNamespace(level=lambda *a: engine.HOSPITAL, keep=lambda m, level, i: i, all_bills=True, staff_id="S1", can=lambda x: True)
        hospital = SimpleNamespace(teams=("Billing", "Insurance"))
        w = world(now=now, employees=[], doctors={}, invoices=[])
        spec, p = engine.validate({"metrics": [metric], "date_range": {"key": "custom", "first": first, "last": last}, "group_by": by, **more}, access, w, hospital)
        return engine.run(spec, p, access, w, hospital)[0]["metrics"][0]

    def test_every_group_is_compared_with_itself(self):
        m = self.grouped("2026-12-07", "2026-12-13", comparison="previous")                 # the week before holds D only
        self.assertEqual([(g["label"], g["value"], g["previous"]["value"], g["change"]["difference"], g["change"]["small"]) for g in m["groups"]],
                         [("Billing", 3, 1, 2, True), ("Insurance", 1, 0, 1, True)])
        m = self.grouped("2026-12-08", "2026-12-08", comparison="previous")                 # Tuesday: nothing. Monday: A and B, which must not vanish
        self.assertEqual([(g["label"], g["value"], g["previous"]["value"]) for g in m["groups"]], [("Billing", 0, 2)])
        self.assertNotIn("previous", self.grouped("2026-12-07", "2026-12-13")["groups"][0])

    def test_a_cut_week_or_day_says_so(self):
        labels = [g["label"] for g in self.grouped("2026-12-09", "2026-12-15", now="12-15T12:00", by="week")["groups"]]
        self.assertEqual(labels, ["09 Dec to 13 Dec (part of a week)", "14 Dec to 15 Dec (so far)"])
        self.assertEqual([g.get("part") for g in self.grouped("2026-12-13", "2026-12-14", now="12-14T09:00", by="day")["groups"]], [None, "so far"])
        self.assertEqual([g.get("part") for g in self.grouped("2026-12-07", "2026-12-20", now="12-28T09:00", by="week")["groups"]], [None, None])
        self.assertEqual([g.get("part") for g in self.grouped("2026-11-15", "2026-12-31", now="12-31T09:00", by="month")["groups"]], ["part of a month", "so far"])

    def refs(self, metric, p=None, w=None):
        return sorted(i.ref for i in self.of(metric, p, w)[1].items)

    def groups(self, metric, dim, p=None, w=None):
        out = {}
        for i in self.of(metric, p, w)[1].items:
            for key in i.dims[dim] if isinstance(i.dims[dim], list) else [i.dims[dim]]:
                out.setdefault(key, []).append(i.ref)
        return {k: sorted(v) for k, v in out.items()}


class Requests(Base):
    def test_created_resolved_and_pending_are_three_different_questions(self):
        self.assertEqual(self.refs("new_requests"), ["A", "B", "C", "E"])                  # D was raised on Sunday
        self.assertEqual(self.refs("resolved_requests"), ["A", "B", "D"])
        self.assertEqual(self.refs("pending_requests"), ["C", "E"])
        self.assertEqual(self.refs("active_requests"), ["A", "B", "C", "D", "E"])
        self.assertEqual(self.refs("waiting_requests"), ["C"])

    def test_the_past_is_rebuilt_not_read_from_the_row(self):
        monday = day(7)
        self.assertEqual(self.refs("pending_requests", monday), ["B"])                     # D is resolved on Monday night, and reopened only on Tuesday
        self.assertEqual(self.refs("resolved_requests", monday), ["A", "D"])
        self.assertEqual(self.refs("resolved_requests", day(8)), ["B", "D"])               # D's resolution of Tuesday, not Monday's
        self.assertEqual(self.refs("overdue_requests", monday), ["B"])                     # due 15:45, still open at midnight
        self.assertEqual(self.value("pending_requests", day(6)), 1)                        # D on Sunday night

    def test_reopened(self):
        self.assertEqual(self.refs("reopened_requests"), ["D"])
        got, _ = self.of("reopen_rate")                                                    # resolutions: A, B, D Mon, D Tue; one was reopened
        self.assertEqual((got["numerator"], got["denominator"], got["value"]), (1, 4, 25.0))
        self.assertEqual(self.of("reopen_rate", day(7))[0]["value"], 0.0)                  # by Monday night nothing had been reopened

    def test_departments_never_count_a_request_twice(self):
        self.assertEqual(self.groups("new_requests", "department"), {"Billing": ["A", "B", "E"], "Insurance": ["C"]})      # received
        self.assertEqual(self.groups("pending_requests", "department"), {"Insurance": ["C", "E"]})                        # responsible: not the Duty manager
        self.assertEqual(self.groups("pending_requests", "holder"), {"Insurance": ["E"], "Duty manager": ["C"]})
        for m in metrics.METRICS.values():
            if m.domain in ("requests", "sla", "escalation"):
                self.assertFalse(m.overlapping, m.id)

    def test_overdue_and_due_soon(self):
        self.assertEqual(self.refs("overdue_requests"), ["C", "E"])
        now = "12-09T14:00"
        self.assertEqual(self.refs("due_soon_requests", week(now), world("A", "B", "D", "E", now=now)), ["E"])             # due 14:40
        self.assertEqual(self.refs("overdue_requests", week(now), world("A", "B", "D", "E", now=now)), [])
        self.assertEqual(self.refs("overdue_requests", week("12-09T14:40"), world("E", now="12-09T14:40")), ["E"])         # a deadline is over at its own minute


class Sla(Base):
    def test_every_deadline_of_the_week(self):
        # kept:   A accept, A resolve, D accept (Tue), D resolve (Tue), E accept (Billing)                                   = 5
        # missed: B accept, B resolve, C accept, D resolve (Mon 00:10), E accept (Insurance), E resolve (Insurance)         = 6
        # not judged: E resolve of Billing (transferred at 10:00, due 13:10). D's first accept deadline was on Sunday.
        got, found = self.of("sla_compliance")
        self.assertEqual((got["numerator"], got["denominator"], got["value"]), (5, 11, 45.5))
        self.assertEqual(dict(found.left_out), {"replaced by a new deadline before it was due": 1})
        self.assertEqual(self.value("sla_missed_deadlines"), 6)
        self.assertEqual(self.value("sla_deadlines"), 11)
        self.assertEqual(self.refs("breached_requests"), ["B", "C", "D", "E"])
        accept, resolve = self.of("accept_sla_compliance")[0], self.of("resolve_sla_compliance")[0]
        self.assertEqual((accept["numerator"], accept["denominator"], resolve["numerator"], resolve["denominator"]), (3, 6, 2, 5))

    def test_a_late_acceptance_without_an_alarm_is_still_late(self):
        self.assertNotIn("handoff.sla_breached", [e["event_type"] for e in DATA["B"][1]])
        self.assertIn("B", self.refs("breached_requests"))

    def test_the_miss_belongs_to_the_department_that_had_the_deadline(self):
        self.assertEqual(self.groups("sla_missed_deadlines", "department"), {"Billing": ["B", "B", "D"], "Insurance": ["C", "E", "E"]})

    def test_a_missing_deadline_is_never_a_success(self):
        r, e = DATA["A"]
        bare = [{**x, "due_at": None, "resolve_due_at": None} for x in e]
        w = SimpleNamespace(requests=[facts.replay(r, bare)])
        got, found = self.of("sla_compliance", w=w)
        self.assertEqual((got["value"], got["denominator"], dict(found.left_out)), (None, 0, {"no deadline recorded": 2}))
        w = SimpleNamespace(requests=[facts.replay({**r, "status": "PENDING"}, bare[:1])])
        self.assertEqual(self.of("overdue_requests", w=w)[1].left_out["no deadline recorded"], 1)

    def test_not_due_yet_is_not_judged(self):
        now = "12-09T14:00"
        _got, found = self.of("sla_compliance", week(now), world("E", now=now))
        self.assertEqual(found.left_out["not due yet"], 1)

    def test_nobody_on_duty_does_not_make_the_target_zero(self):
        r, e = row("U", "Duty manager", "HUMAN_ACTIVE", "patient_safety", priority="URGENT"), [
            {**made("12-07T10:00", "12-07T10:00", "Ward", "URGENT"), "fingerprint": "abc"}, ev("unstaffed", "12-07T10:00"), ev("sla_breached", "12-07T10:00", due_at="12-07T10:00"),
            ev("escalated", "12-07T10:00", to_team="Duty manager"), took("12-07T10:04", "12-07T11:00")]
        for minutes, missed in ((5, False), (3, True), (None, None)):
            q = facts.replay(r, e, lambda f, k: minutes)
            self.assertIs(q.stages[0].missed_at(ist("12-08T00:00")), missed)

    def test_averages(self):
        self.assertEqual(self.of("time_to_accept")[0], {"value": 25.0, "n": 3, "median": 20.0})       # A 20, B 45, E 10 = 75 / 3 = 25
        self.assertEqual(self.of("time_to_accept")[1].left_out["not accepted yet"], 1)


class Averages(Base):
    def test_resolution_time_is_calendar_time_to_the_latest_resolution(self):
        # A 120 min; B Mon 11:00 to Tue 09:45 = 1365; D Sun 20:00 to Tue 14:00 = 2520; together 4005 / 3 = 1335
        self.assertEqual(self.of("resolution_time")[0], {"value": 1335.0, "n": 3, "median": 1365})

    def test_a_weekend_counts_in_full(self):
        w = SimpleNamespace(requests=[facts.replay(row("W", "Billing", "RESOLVED"), [made("12-11T17:00", "12-11T17:30"), took("12-11T17:10", "12-11T21:10"), ev("resolved", "12-14T09:00")])])
        self.assertEqual(self.value("resolution_time", day(14, "12-14T12:00"), w), 64 * 60)

    def test_only_an_employees_reply_is_a_response(self):
        got, found = self.of("first_response_time")
        self.assertEqual((got["value"], got["n"], found.left_out["no reply yet"]), (25, 1, 3))

    def test_nothing_is_not_zero(self):
        w = SimpleNamespace(requests=[])
        self.assertEqual(self.value("new_requests", w=w), 0)
        for m in ("resolution_time", "sla_compliance", "first_response_time", "reopen_rate"):
            self.assertIsNone(self.value(m, w=w))


class Handling(Base):
    def test_escalations_name_the_department_that_missed_the_deadline(self):
        self.assertEqual(self.groups("escalations", "department"), {"Insurance": ["C"]})
        self.assertEqual(self.groups("escalations", "deadline"), {"To accept the request": ["C"]})
        self.assertEqual(self.refs("escalated_requests"), ["C"])

    def test_transfers(self):
        self.assertEqual(self.groups("transfers", "department"), {"Billing": ["E"]})
        self.assertEqual(self.of("transfer_delay")[0]["value"], 40.0)
        self.assertEqual(self.groups("transfer_delay", "department"), {"Insurance": ["E"]})

    def test_employees(self):
        self.assertEqual(self.groups("accepted_requests", "employee"), {"S1": ["A", "E"], "S2": ["B", "D"], "S3": ["E"]})
        self.assertEqual(self.value("accepted_requests"), 4)                               # E was accepted by two people and is one request
        mine = [(i.dims["department"], i.dims["employee"], i.ref) for i in self.of("accepted_requests")[1].items]
        self.assertEqual(sorted(mine), [("Billing", "S1", "A"), ("Billing", "S1", "E"), ("Billing", "S2", "B"), ("Billing", "S2", "D"), ("Insurance", "S3", "E")])
        self.assertEqual(self.groups("owned_requests", "employee"), {"S3": ["E"]})
        self.assertEqual(self.groups("resolved_requests", "employee"), {"S1": ["A"], "S2": ["B", "D"]})


class Replay(Base):
    def test_the_history_ends_where_the_row_is(self):
        for r, e in DATA.values():
            self.assertEqual(facts.disagreements(r, facts.replay(r, e)), [], r["id"])

    def test_duplicate_events_change_nothing(self):
        r, e = DATA["A"]
        q = facts.replay(r, [e[0], e[1], e[1], e[2], e[2]])
        self.assertEqual((len(q.accepts), len(q.resolutions), q.ignored), (1, 1, 2))

    def test_returning_to_the_assistant_keeps_the_owner_and_the_clock(self):
        r, e = DATA["A"]
        q = facts.replay({**r, "status": "RETURNED_TO_AI"}, [*e[:2], ev("returned_to_ai", "12-07T11:00")])
        s = q.at(ist("12-07T12:00"))
        self.assertEqual((s.open, s.owner, s.stage.deadline), (True, "S1", ist("12-07T14:20")))

    def test_missing_times_are_left_out_not_guessed(self):
        r, e = DATA["A"]
        self.assertIsNone(facts.replay({**r, "created_at": None}, []))
        q = facts.replay(r, [e[0], {**e[1], "created_at": None}])
        self.assertEqual((q.accepts, q.ignored), ([], 1))

    def test_a_request_without_events_says_what_its_row_says(self):
        q = facts.replay({**DATA["A"][0], "accepted_at": iso("12-07T10:20"), "resolved_at": iso("12-07T12:00"), "accepted_by_id": "S1"}, [])
        self.assertFalse(q.complete)
        self.assertEqual((q.states[-1].status, q.states[-1].owner, q.stages[0].deadline), ("RESOLVED", "S1", None))


class Periods(unittest.TestCase):
    NOW = ist("12-30T10:00")                                                               # a Wednesday

    def span(self, key, now=None, **kw):
        p = periods.resolve(key, now or self.NOW, **kw)
        return p.first.isoformat()[5:], p.last.isoformat()[5:]

    def test_named_periods(self):
        for key, span in {"today": ("12-30", "12-30"), "yesterday": ("12-29", "12-29"), "this_week": ("12-28", "01-03"), "last_week": ("12-21", "12-27"), "this_month": ("12-01", "12-31"),
                          "last_month": ("11-01", "11-30"), "last_7_days": ("12-24", "12-30"), "last_30_days": ("12-01", "12-30")}.items():
            self.assertEqual(self.span(key), span, key)

    def test_half_open_and_local_midnight(self):
        p = periods.resolve("yesterday", self.NOW)
        self.assertEqual((p.start.isoformat(), p.end.isoformat()), ("2026-12-28T18:30:00+00:00", "2026-12-29T18:30:00+00:00"))
        self.assertIn(p.start, p)
        self.assertNotIn(p.end, p)
        self.assertEqual(self.span("today", datetime(2026, 12, 29, 18, 29, 59, tzinfo=timezone.utc)), ("12-29", "12-29"))
        self.assertEqual(self.span("today", datetime(2026, 12, 29, 18, 30, tzinfo=timezone.utc)), ("12-30", "12-30"))

    def test_a_running_period_is_compared_with_the_same_part_of_the_one_before(self):
        before = periods.previous(periods.resolve("this_week", self.NOW))
        self.assertEqual((before.start, before.end), (ist("12-21T00:00"), ist("12-23T10:00")))
        before = periods.previous(periods.resolve("this_month", self.NOW))
        self.assertEqual((before.start, before.end), (ist("11-01T00:00"), ist("11-30T10:00")))
        before = periods.previous(periods.resolve("last_month", self.NOW))
        self.assertEqual((before.first, before.last, before.end), (date(2026, 10, 1), date(2026, 10, 31), ist("11-01T00:00")))
        before = periods.previous(periods.resolve("this_month", datetime(2026, 3, 31, 6, tzinfo=timezone.utc)))        # February has no 31st
        self.assertEqual((before.first, before.last, before.end), (date(2026, 2, 1), date(2026, 2, 28), ist("03-01T00:00")))
        quarter = periods.previous(periods.resolve("custom", self.NOW, date(2026, 10, 1), date(2026, 11, 30)))
        self.assertEqual((quarter.first, quarter.last), (date(2026, 8, 1), date(2026, 9, 30)))

    def test_daylight_saving(self):
        tz = ZoneInfo("Europe/Berlin")
        spring = periods.resolve("custom", datetime(2026, 12, 1, tzinfo=timezone.utc), date(2026, 3, 29), date(2026, 3, 29), tz)
        autumn = periods.resolve("custom", datetime(2026, 12, 1, tzinfo=timezone.utc), date(2026, 10, 25), date(2026, 10, 25), tz)
        self.assertEqual([(p.end - p.start).total_seconds() / 3600 for p in (spring, autumn)], [23, 25])
        week_ = periods.resolve("this_week", datetime(2026, 3, 31, 8, tzinfo=timezone.utc), tz=tz)                     # Tuesday 10:00 summer time
        self.assertEqual(periods.previous(week_).end, datetime(2026, 3, 24, 9, tzinfo=timezone.utc))                   # Tuesday 10:00 winter time

    def test_buckets_cover_the_period_once(self):
        p = periods.resolve("custom", self.NOW, date(2026, 11, 25), date(2026, 12, 10))
        for unit, n in (("day", 16), ("week", 3), ("month", 2)):
            b = periods.buckets(p, unit)
            self.assertEqual(len(b), n)
            self.assertEqual((b[0][2], b[-1][3]), (p.start, p.end))
            self.assertTrue(all(x[3] == y[2] for x, y in zip(b, b[1:])))
        self.assertEqual(len(periods.buckets(periods.resolve("this_week", self.NOW), "day")), 3)                       # Thursday has not started

    def test_refused(self):
        for a, b in ((date(2026, 12, 2), date(2026, 12, 1)), (date(2027, 1, 5), date(2027, 1, 6)), (date(2024, 1, 1), date(2026, 1, 1)), (None, None)):
            with self.assertRaises(periods.PeriodError):
                periods.resolve("custom", self.NOW, a, b)
        with self.assertRaises(periods.PeriodError):
            periods.resolve("fortnight", self.NOW)


class Words(unittest.TestCase):
    def test_figures_read_the_same_everywhere(self):
        for unit, value, text in (("count", 1234, "1,234"), ("percent", 45.5, "45.5%"), ("percent", 100.0, "100%"), ("inr", 1234567, "₹12,34,567"), ("inr", 999, "₹999"), ("inr", 100000, "₹1,00,000"),
                                  ("minutes", 25.4, "25 min"), ("minutes", 1335, "22 h 15 min"), ("minutes", 59.6, "1 h"), ("minutes", 64 * 60, "2 d 16 h"), ("minutes", 2879.9, "2 d"),
                                  ("minutes", None, "No data")):
            self.assertEqual(metrics.words(unit, value), text)


class Catalogue(unittest.TestCase):
    def test_every_definition_is_complete(self):
        for m in metrics.METRICS.values():
            self.assertTrue(all((m.definition, m.formula, m.period_by, m.sources)), m.id)
            self.assertIn(m.unit, metrics.UNITS)
            self.assertIn(m.basis, ("period", "as_of", "now"))
            self.assertIn(m.domain, metrics.DOMAINS)
            self.assertLessEqual(set(m.dims), set(metrics.DIMENSIONS), m.id)
            self.assertTrue(set(m.overlapping) <= set(m.dims), m.id)
            self.assertEqual("department" in m.dims, bool(m.department), m.id)
            if m.basis == "now":
                self.assertFalse(set(m.dims) & set(metrics.TIME), m.id)
        self.assertFalse(set(metrics.METRICS) & set(metrics.UNAVAILABLE))
        for u in metrics.UNAVAILABLE.values():
            self.assertLessEqual(set(u.instead), set(metrics.METRICS), u.id)


if __name__ == "__main__":
    unittest.main()
