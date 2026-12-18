"""Demo-readiness fixes from the 16 Dec 2026 rehearsal (DEMO_TEST_REPORT.md): hospital-local time display, the plain-language scheduler
tick result, the presenter's AI-state indicator, and the missed check-in window. Synthetic data only; no model is called."""
import os
import tempfile
import unittest
from datetime import date, datetime, time, timedelta, timezone
from unittest import mock

from asknone_hospital.workflow import run_followups
from tests.helpers import Base
from ui import components as c
from ui import i18n

UTC = timezone.utc


class HospitalLocalTime(unittest.TestCase):
    """Stored in UTC, shown in hospital local time (IST for both demo hospitals)."""

    def test_utc_is_shown_as_ist(self):
        self.assertEqual(c.DISPLAY_TZ, "IST")
        self.assertEqual(c.hhmm("2026-12-15T04:30:00+00:00"), "10:00")
        self.assertEqual(c.fmt_local("2026-12-15T04:30:00+00:00"), "2026-12-15 10:00")
        self.assertEqual(c.short_dt("2026-12-15T06:30:00+00:00"), "15 Dec, 12:00")

    def test_naive_values_count_as_utc_like_storage(self):
        self.assertEqual(c.hhmm("2026-12-15T04:30:00"), "10:00")

    def test_date_boundary_moves_to_the_next_local_day(self):
        ts = "2026-12-15T19:00:00+00:00"                       # 00:30 on 16 Dec in IST
        self.assertEqual(c.local_day(ts), "2026-12-16")
        self.assertEqual(c.day_label(ts), "Wed, 16 Dec 2026")
        self.assertEqual(c.fmt_local(ts), "2026-12-16 00:30")
        self.assertEqual(c.local_day("2026-12-15T18:29:00+00:00"), "2026-12-15")   # 23:59 IST: still the 15th

    def test_already_local_values_are_not_shifted_twice(self):
        self.assertEqual(c.fmt_local("2026-12-15T09:00+05:30"), "2026-12-15 09:00")   # slot times are stored with +05:30

    def test_typed_local_time_converts_to_utc_including_across_midnight(self):
        self.assertEqual(c.local_to_utc(date(2026, 12, 15), time(10, 0)), datetime(2026, 12, 15, 4, 30, tzinfo=UTC))
        self.assertEqual(c.local_to_utc(date(2026, 12, 16), time(0, 30)), datetime(2026, 12, 15, 19, 0, tzinfo=UTC))

    def test_deadline_on_the_patient_card_is_local_and_labelled(self):
        h = {"id": "HN-TEST", "status": "PENDING", "priority": "NORMAL", "assigned_to": "Discharge coordination",
             "assigned_person": "Gauri Qureshi (demo)", "due_at": "2026-12-15T06:30:00+00:00", "created_at": "2026-12-15T04:30:00+00:00",
             "handoff_type": "discharge_coordination"}
        card = c.handoff_card(h, "en")
        self.assertIn("15 Dec, 12:00 IST", card)
        self.assertNotIn("UTC", card)

    def test_patient_and_staff_formats_show_the_same_instant(self):
        ts = "2026-12-15T06:30:00+00:00"
        self.assertTrue(c.fmt_local(ts).endswith(c.short_dt(ts).split(", ")[1]))   # staff "2026-12-15 12:00" vs patient "15 Dec, 12:00"

    def test_staff_context_summary_shows_hospital_time(self):
        """Final rehearsal (17 Dec 2026): the deterministic staff summary still said "Response due: 15 Dec 2026, 06:30 UTC" under an
        IST deadline line."""
        from asknone_hospital.nlu import _as_of, fmt_due
        self.assertEqual(fmt_due("2026-12-15T06:30:00+00:00"), "15 Dec 2026, 12:00 IST")
        self.assertEqual(_as_of("2026-12-15T03:07:00+00:00"), "15 Dec 2026, 08:37 IST")
        self.assertEqual(_as_of("2025-12-24T21:44:00+05:30"), "24 Dec 2025, 21:44 IST")     # already local: not shifted
        self.assertEqual(fmt_due(None), "not set")

    def test_day_separator_names_the_local_zone_in_both_languages(self):
        self.assertIn("times in IST (hospital time)", c.day_separator("2026-12-15T04:30:00+00:00", "en"))
        self.assertIn("IST", c.day_separator("2026-12-15T04:30:00+00:00", "hi"))
        self.assertNotIn("times_utc", i18n.S)


class SchedulerTickWording(unittest.TestCase):
    NAMES = {"PT-1001": "Aditi Menon", "PT-1003": "Sara Iyer", "PT-1004": "Dev Malhotra"}
    AT = datetime(2026, 12, 15, 5, 16, tzinfo=UTC)

    def h(self, **kw):
        base = {"id": "HN-1", "patient_id": "PT-1001", "handoff_type": "human_requested", "assigned_to": "TPA desk",
                "assigned_person": "Ananya Nair (demo)", "assigned_staff_id": "ST-B13", "escalation_level": 0, "accepted_by": None}
        base.update(kw)
        return base

    def test_same_team_move_and_chain_escalation_are_named(self):
        before = {"HN-1": self.h()}
        after = {"HN-1": self.h(assigned_person="Varsha Saxena (demo)", assigned_staff_id="ST-B14")}
        lines = c.describe_tick({"escalated": ["HN-1"]}, before, after, self.NAMES, self.AT)
        self.assertIn("15 Dec 2026, 10:46 IST", lines[0])
        self.assertIn("Moved to a colleague in the same team: HN-1 (Aditi Menon, human requested) from Ananya Nair (demo) to "
                      "Varsha Saxena (demo)", lines[1])
        after2 = {"HN-1": self.h(assigned_to="Duty manager", assigned_person="Chetan Mishra (demo)", assigned_staff_id="ST-B32",
                                 escalation_level=1)}
        lines2 = c.describe_tick({"escalated": ["HN-1"]}, after, after2, self.NAMES, self.AT)
        self.assertIn("Escalated up the chain: HN-1 (Aditi Menon, human requested) moved from TPA desk to Duty manager, now "
                      "Chetan Mishra (demo)", lines2[1])

    def test_only_returned_results_are_reported_in_words(self):
        res = {"escalated": [], "prompted": [("PT-1004", 3), ("PT-1004", 7)], "missed": [], "bill_overruns": ["PT-1003"]}
        text = "\n".join(c.describe_tick(res, {}, {}, self.NAMES, self.AT))
        self.assertIn("Check-in message posted in Dev Malhotra's AskNone chat (day 3, 7)", text)
        self.assertIn("Running bill above the estimate: Sara Iyer", text)
        self.assertNotIn("Escalated", text)
        for raw in ("[", "('", "PT-1004'"):
            self.assertNotIn(raw, text)                                 # no Python lists or tuples

    def test_nothing_due_says_so_and_no_external_channel_is_claimed(self):
        text = "\n".join(c.describe_tick({"escalated": [], "prompted": [], "missed": [], "bill_overruns": []}, {}, {}, {}, self.AT))
        self.assertIn("Nothing was due", text)
        self.assertIn("No SMS, pager or phone alert is sent", text)
        for claim in ("SMS sent", "paged", "called"):
            self.assertNotIn(claim, text)

    def test_unassigned_requests_are_counted(self):
        after = {"HN-2": self.h(id="HN-2", assigned_person=None, assigned_staff_id=None)}
        self.assertIn("Open requests with no named person (waiting in a team queue): 1.",
                      c.describe_tick({}, {}, after, self.NAMES, self.AT))


class AiStateForThePresenter(unittest.TestCase):
    """The indicator is driven by the REAL llm_client counters (no model is called: outcomes are recorded directly)."""

    def setUp(self):
        from asknone_hospital import llm_client
        self.llm = llm_client
        llm_client.reset_status()
        self.env = mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "1"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def state(self):
        return c.ai_status(self.llm.status())

    def test_off_and_idle(self):
        with mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "0"}):
            self.assertEqual(c.ai_status(self.llm.status())[0], "off")
        self.assertEqual(self.state()[0], "idle")

    def test_a_good_turn_is_green_and_says_the_reply_was_ai_worded(self):
        self.llm._note("llm_router.standalone", "ok")
        self.llm._note("llm_writer.rewrite", "ok")
        level, text = self.state()
        self.assertEqual(level, "ok")
        self.assertIn("written by Claude", text)

    def test_a_later_failure_on_another_site_is_red_but_does_not_deny_the_ai_wording(self):
        """Ordering 1: the writer succeeded, then fact extraction timed out in the same turn."""
        self.llm._note("llm_writer.rewrite", "ok")
        self.llm._note("memory.llm_extract", "failed", "APITimeoutError")
        level, text = self.state()
        self.assertEqual(level, "degraded")
        self.assertIn("memory.llm_extract: APITimeoutError", text)
        self.assertIn("written by Claude", text)                       # the writer's own outcome, not "the family got the template"
        self.assertNotIn("family received", text)

    def test_an_unused_router_label_is_a_neutral_note_not_red(self):
        """Ordering 2: Claude answered but its label was not on the list (rules decided); no rewrite ran in that turn."""
        self.llm._note("llm_router.classify_fallback", "ok")
        self.llm.note_rejected("llm_router.classify_fallback", "invalid output")
        level, text = self.state()
        self.assertEqual(level, "ok")
        self.assertIn("Last output not used: llm_router.classify_fallback: invalid output", text)
        self.assertNotIn("written by Claude", text)                    # no rewrite happened: no claim either way

    def test_a_rejected_rewrite_says_the_template_was_sent(self):
        self.llm._note("llm_writer.rewrite", "ok")
        self.llm.note_rejected("llm_writer.rewrite", "failed validation")
        level, text = self.state()
        self.assertEqual(level, "ok")
        self.assertIn("failed AskNone's checks, so the rule template was sent", text)

    def test_recovery_after_a_failure_turns_green_again(self):
        self.llm._note("llm_writer.rewrite", "failed", "APIConnectionError")
        self.assertEqual(self.state()[0], "degraded")
        import time
        time.sleep(1.1)                                                # timestamps have one-second resolution
        self.llm._note("llm_writer.rewrite", "ok")
        self.assertEqual(self.state()[0], "ok")

    def test_the_classifiers_own_unsure_answer_is_no_opinion_not_an_error(self):
        from asknone_hospital import llm_router
        from tests.test_llm_wire import Wire, message
        w = Wire(lambda b: message('{"intent": "general_coordination"}'))
        with mock.patch.object(self.llm, "make_client", w.client):
            self.assertIsNone(llm_router.classify_fallback("hmm", ["insurance", "cost"]))
        self.assertEqual(self.llm.status()["rejected"], 0)


class MissedCheckinWindow(Base):
    """A check-in is 'missed' only after a full day without an answer FROM WHEN IT WAS SENT (rehearsal: an overdue check-in prompted
    on one scheduler tick was reported missed on the next tick, 45 minutes later)."""
    pid = "PT-1004"

    def test_overdue_checkin_is_not_missed_minutes_after_it_was_sent(self):
        first = datetime(2026, 12, 15, 5, 16, tzinfo=UTC)                 # PT-1004's day-3 check-in was due 4 Dec
        self.assertIn(("PT-1004", 3), run_followups(self.store, first)["prompted"])
        self.assertEqual(run_followups(self.store, first + timedelta(minutes=45))["missed"], [])
        self.assertEqual({f["day"]: f["status"] for f in self.store.list_followups(self.pid)}[3], "PROMPTED")

    def test_it_is_missed_after_a_full_day_without_an_answer(self):
        first = datetime(2026, 12, 15, 5, 16, tzinfo=UTC)
        run_followups(self.store, first)
        self.assertEqual(run_followups(self.store, first + timedelta(days=1))["missed"], [])     # 16 Dec: not yet a full day
        self.assertIn(("PT-1004", 3), run_followups(self.store, first + timedelta(days=2))["missed"])


class SchedulerPanel(unittest.TestCase):
    """The real staff console: the tick fields are in hospital time, the run happens at the matching UTC instant, the result is
    shown in words and the counters above the panel are redrawn after the tick."""

    def test_tick_in_local_time_escalates_and_reports_in_words(self):
        from streamlit.testing.v1 import AppTest
        from asknone_hospital.agent import handle_message
        from asknone_hospital.storage import Store
        from tests.auth_helpers import mint_staff_token
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "ui.db")
            with mock.patch.dict(os.environ, {"ASKNONE_DB_PATH": db, "ASKNONE_USE_LLM": "0"}):
                store = Store(db)
                p = store.get_patient("PT-1001")
                r = handle_message(store, p, store.create_conversation("PT-1001"), "I want to talk to a person")
                hid = r["handoff_id"]
                due = datetime.fromisoformat(store.get_handoff(hid)["due_at"])
                at_local = c.local(due.isoformat()) + timedelta(minutes=16)
                token = mint_staff_token("ST-012", db)
                at = AppTest.from_file(os.path.join(os.path.dirname(__file__), "..", "app.py"), default_timeout=60)
                at.session_state["view"] = "app"
                at.session_state["nav"] = "🧑‍⚕️ Staff console"
                at.session_state["staff_token"] = token
                at.run()
                self.assertFalse(at.exception, [e.value for e in at.exception])
                self.assertTrue(any("IST" in t.label for t in at.time_input))
                at.date_input(key="tick_date").set_value(at_local.date())
                at.time_input(key="tick_time").set_value(at_local.time().replace(second=0, microsecond=0, tzinfo=None))
                at.button(key="run_tick").click().run()
                self.assertFalse(at.exception, [e.value for e in at.exception])
                breach = [e for e in store.list_audit(50, handoff_id=hid) if e["event_type"] == "handoff.sla_breached"]
                self.assertTrue(breach, "the tick did not escalate the overdue request")
                expected = c.local_to_utc(at_local.date(), at_local.time().replace(second=0, microsecond=0, tzinfo=None))
                self.assertEqual(datetime.fromisoformat(breach[0]["created_at"]), expected)    # run at the typed local time, in UTC
                report = " ".join(s.value for s in at.success)
                self.assertIn("Scheduler tick run for", report)
                self.assertIn(hid, report)
                self.assertNotIn("['", report)
                breaches = [m for m in at.metric if m.label == "SLA breaches (open)"][0]
                self.assertGreaterEqual(int(breaches.value), 1)                                # counters redrawn after the tick


class MoreModelFailures(unittest.TestCase):
    """MOCKED transport (the real SDK, no network): failure modes not covered by tests/test_llm_wire.py. Each one must fall back to
    the deterministic path, be counted as failed or rejected, and make the presenter's indicator say so."""

    def setUp(self):
        import httpx
        from tests.test_llm_wire import Wire, message
        from asknone_hospital import llm_client
        self.httpx, self.Wire, self.message, self.llm = httpx, Wire, message, llm_client
        llm_client.reset_status()
        self.env = mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "1"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def cases(self):
        httpx = self.httpx
        return {
            "empty text": self.message(""),
            "no content blocks": self.message(None),
            "model not found (404)": httpx.Response(404, json={"type": "error", "error": {"type": "not_found_error",
                                                                                          "message": "model: claude-x"}}),
            "malformed body": httpx.Response(200, text="<html>gateway</html>", headers={"content-type": "text/html"}),
        }

    def test_each_failure_falls_back_and_is_never_reported_as_success(self):
        from asknone_hospital import llm_router, llm_writer
        for name, out in self.cases().items():
            with self.subTest(name):
                self.llm.reset_status()
                w = self.Wire(lambda b, out=out: out)
                with mock.patch.object(self.llm, "make_client", w.client):
                    self.assertIsNone(llm_router.classify_fallback("blah", ["insurance", "cost"]))
                    self.assertIsNone(llm_router.standalone("how much?", [{"sender": "assistant", "body": "Parking is free."}]))
                    self.assertIsNone(llm_writer.rewrite("The recorded bill is Rs 1,200.", "bill?", [], "English"))
                st = self.llm.status()
                self.assertEqual(st["failed"] + st["rejected"], 3, (name, st))
                level, text = c.ai_status(st)
                self.assertNotIn("written by Claude", text, name)          # never claims an AI-worded reply that did not happen
                self.assertIn("rule template was sent", text, name)
                if name in ("model not found (404)", "malformed body"):
                    self.assertEqual(level, "degraded", name)               # the call itself failed

    def test_a_patient_turn_still_gets_the_template_when_the_model_is_unavailable(self):
        from asknone_hospital.agent import handle_message
        from asknone_hospital.storage import Store
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "t.db"))
            p = store.get_patient("PT-1001")
            off = handle_message(store, p, store.create_conversation("PT-1001"), "what is my running bill?")
            w = self.Wire(lambda b: self.cases()["model not found (404)"])
            with mock.patch.object(self.llm, "make_client", w.client):
                on = handle_message(store, p, store.create_conversation("PT-1001"), "what is my running bill?")
            self.assertTrue(w.requests, "the model was not even tried")
            self.assertEqual(on["status"], off["status"])
            self.assertEqual(on["reply"], off["reply"])                   # the rule template, word for word: nothing invented
            self.assertNotIn("reply.llm_rewrite", [e["event_type"] for e in store.list_audit(50)])


if __name__ == "__main__":
    unittest.main()
