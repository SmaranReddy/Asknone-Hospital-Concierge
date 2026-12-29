"""Fixes for the Insights defects in BACKEND_FRONTEND_AUDIT.md §10: team-named questions, the Claude number check, and Operations
vs Insights definitions. Synthetic data only; the model is off and no network is used."""
import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from asknone_hospital import insights, insights_ask, metrics
from asknone_hospital.insights import Filters
from tests.helpers import T0
from tests.test_insights import StoreCase, ist_day

TEAM = "Patient-relations executive"          # the team the scenario's first request is routed to
BUNDLE = {"hospital": "Demo", "reporting_period": {"start": "2026-12-01", "end": "2026-12-07"}, "filters": {},
          "metrics": {"sla": {"breached": 15, "eligible_requests": 52, "by_team": [
              {"team": "Billing office", "breached": 3, "eligible": 7},
              {"team": "TPA desk", "breached": 12, "eligible": 45}]}}}


class TeamNamedQuestions(StoreCase):
    def test_a_team_in_the_question_scopes_the_figures(self):
        self.scenario()
        now = T0 + timedelta(days=2)
        f = Filters(start=ist_day(T0), end=ist_day(now))
        team_report = insights.build(self.store, Filters(start=f.start, end=f.end, team=TEAM), now)
        wide_report = insights.build(self.store, f, now)
        out = insights_ask.answer(self.store, f"How many SLA breaches did {TEAM} have?", f, now)
        self.assertEqual(out["filters"].get("team"), TEAM)
        self.assertTrue(out["answer"].startswith(f"For {TEAM} only"))
        breached = dict(map(tuple, ((r["label"], r["value"]) for r in out["facts"])))["Breached"]
        self.assertEqual(breached, team_report["kpis"]["sla"]["breached"])
        self.assertNotEqual(team_report["kpis"]["sla"]["breached"], wide_report["kpis"]["sla"]["breached"])   # the scenario tells them apart

    def test_the_question_wins_over_a_page_filter_and_says_so(self):
        self.scenario()
        now = T0 + timedelta(days=2)
        other = next(t for t in self.store.hospital.teams if t != TEAM)
        out = insights_ask.answer(self.store, f"How many SLA breaches did {TEAM} have?", Filters(ist_day(T0), ist_day(now), team=other), now)
        self.assertEqual(out["filters"]["team"], TEAM)
        self.assertIn(other, out["note"])

    def test_a_team_name_is_matched_as_whole_words(self):
        hospital = SimpleNamespace(teams=["Ward", "Treating doctor"])
        self.assertIsNone(insights_ask.route("SLA breaches since the forward planning meeting", hospital)["team"])
        self.assertEqual(insights_ask.route("SLA breaches for the Ward", hospital)["team"], "Ward")


class NumberCheck(unittest.TestCase):
    def check(self, text):
        return insights_ask.grounded(text, BUNDLE, "How many SLA breaches?")

    def test_numbers_written_as_words_are_checked(self):
        self.assertIsNotNone(self.check("Forty-six requests breached."))          # 45 is TPA desk's eligible count, not a breach count
        self.assertIsNotNone(self.check("Sixty requests breached."))
        self.assertIsNone(self.check("Fifteen requests breached."))               # 15 is in the data

    def test_a_pair_the_data_never_reported_together_is_rejected(self):
        self.assertIsNotNone(self.check("Billing office breached 12 of 7 requests."))   # 12 and 7 both exist, in different rows
        self.assertIsNone(self.check("Billing office breached 3 of 7 requests."))

    def test_a_figure_beside_the_wrong_team_is_rejected(self):
        self.assertIsNotNone(self.check("Billing office had twelve breaches."))     # twelve is TPA desk's
        self.assertIsNotNone(self.check("Billing office had 12 breaches."))
        self.assertIsNone(self.check("TPA desk had 12 breaches."))
        self.assertIsNone(self.check("15 of 52 requests breached, led by TPA desk with 12."))   # hospital-wide figure plus the right row


class ComputedAnswersStillPass(StoreCase):
    def test_the_computed_answers_still_pass_their_own_check(self):
        """A check that rejects true wording would quietly switch the AI off, so every computed sentence must pass it."""
        self.scenario()
        now = T0 + timedelta(days=2)
        f = Filters(ist_day(T0), ist_day(now))
        seen = []

        def capture(question, bundle):
            seen.append((question, bundle))
            return None, "off"
        questions = ["How many SLA breaches were there?", "Which team has the most open requests?", "Which team is slowest to accept?",
                     "Why are requests slow to resolve?", "How many requests were reopened?", f"SLA breaches for {TEAM}",
                     "How many requests escalated?", "How many requests were raised?", "How many families confirmed closure?"]
        with mock.patch.object(insights_ask, "_llm_answer", capture):
            outs = [insights_ask.answer(self.store, q, f, now) for q in questions]
        self.assertEqual(len(seen), len(questions))
        for (q, bundle), out in zip(seen, outs):
            self.assertIsNone(insights_ask.grounded(out["computed_answer"], bundle, q), (q, out["computed_answer"]))


class OperationsMatchesInsights(StoreCase):
    def test_the_same_words_mean_the_same_numbers(self):
        self.scenario()
        now = T0 + timedelta(days=2)
        ops = metrics.operational(self.store, now)
        ins = insights.build(self.store, Filters(ist_day(T0), ist_day(now)), now)
        self.assertEqual(ops["time_to_accept"]["median_min"], ins["kpis"]["time_to_accept"]["median_min"])
        self.assertEqual(ops["time_to_accept"]["median_min"], 10.0)                # the FIRST acceptance, not the re-accept at +80
        self.assertAlmostEqual(ops["escalation"]["breach_rate"], ins["kpis"]["sla"]["rate"], places=3)
        self.assertAlmostEqual(ops["loop_closure"]["reopen_rate"], ins["outcomes"]["reopen_rate"], places=3)
        self.assertLessEqual(ops["loop_closure"]["reopen_rate"], 1.0)
        self.assertEqual(ops["escalation"]["sla_breached"], ins["kpis"]["sla"]["breached"])


if __name__ == "__main__":
    unittest.main()
