"""Answering a booking offer with a time or a position books that exact slot; the model may only choose among the pending slots."""
import os
import unittest
from unittest import mock

from asknone_hospital import llm_router
from tests.helpers import Base, T0

ON = {"ASKNONE_USE_LLM": "1"}


def fake(raw):
    client = mock.Mock()
    client.messages.create.return_value = mock.Mock(content=[mock.Mock(text=raw)], stop_reason="end_turn")
    return mock.Mock(Anthropic=mock.Mock(return_value=client)), client


def hhmm(slot):
    h, m = slot["start_at"][11:16].split(":")
    h = int(h)
    return f"{h % 12 or 12}:{m} {'pm' if h >= 12 else 'am'}"


class Picks(Base):
    pid = "PT-1003"

    def offer(self):
        """Offer a dermatology slot; returns [offered slot, alt 1, alt 2...] as shown to the patient (data-dependent, so tests read them)."""
        r = self.send("book me a dermatologist appointment", now=T0)
        self.assertEqual(r["status"], "APPOINTMENT_OFFERED")
        ctx = self.store.get_context(self.conv) if hasattr(self.store, "get_context") else self.store.get_conversation(self.conv)["context"]
        return [self.store.get_slot(i) for i in [ctx["offered_slot"]] + list(ctx["offered_alts"])]

    def booked(self):
        with self.store.connect(False) as con:
            return [r[0] for r in con.execute("select id from slots where patient_id=?", (self.pid,)).fetchall()]

    def test_other_times_are_shown_only_after_the_patient_cannot_make_it(self):
        slots = self.offer()
        first = self.store.list_messages(self.conv)[-1]["body"]
        self.assertNotIn("I also have", first)
        r = self.send("I can't make it", now=T0)
        self.assertEqual(r["status"], "APPOINTMENT_OFFERED")
        self.assertIn("I also have", r["reply"])
        ctx = self.store.get_context(self.conv)
        self.assertEqual(ctx["offered_slot"], slots[1]["id"])           # the next time is offered, the rest are listed
        self.assertEqual(self.booked(), [])                            # declining never books anything

    def test_a_clock_time_or_position_in_the_reply_books_that_exact_slot(self):
        for make in (lambda s: f"book {hhmm(s[1])}", lambda s: f"{hhmm(s[1])} please", lambda s: f"confirm {hhmm(s[1])}", lambda s: "the second one"):
            self.setUp()
            slots = self.offer()
            r = self.send(make(slots), now=T0)
            self.assertEqual(r["status"], "APPOINTMENT_BOOKED", make(slots))
            self.assertEqual(self.booked(), [slots[1]["id"]], make(slots))
            self.tearDown()

    def test_ordinary_phrases_with_an_ordinal_do_not_book(self):
        for text in ("I need a second opinion", "this is my first visit", "it's my first time here"):
            with self.subTest(text):
                self.setUp()
                self.offer()
                self.assertNotEqual(self.send(text, now=T0)["status"], "APPOINTMENT_BOOKED")
                self.assertEqual(self.booked(), [])
                self.tearDown()

    def test_the_later_and_earlier_one_pick_the_extremes_shown(self):
        for word, pick in (("later", max), ("earlier", min)):
            self.setUp()
            slots = self.offer()
            expect = pick(slots, key=lambda s: s["start_at"])
            self.assertEqual(self.send(f"go with the {word} one", now=T0)["status"], "APPOINTMENT_BOOKED", word)
            self.assertEqual(self.booked(), [expect["id"]], word)
            self.tearDown()

    def test_a_time_that_was_not_offered_books_nothing(self):
        self.offer()
        self.assertNotEqual(self.send("book 8:00", now=T0)["status"], "APPOINTMENT_BOOKED")
        self.assertEqual(self.booked(), [])

    def test_an_unverified_family_member_cannot_book_by_naming_a_time(self):
        slots = self.offer()
        r = self.send(f"book {hhmm(slots[1])}", role="family", speaker_name="Somebody Else", now=T0)
        self.assertEqual(r["status"], "IDENTITY_VERIFICATION")
        self.assertEqual(self.booked(), [])

    def test_the_model_can_pick_among_pending_slots_only(self):
        for raw, expect in (('{"choice": 2}', "second"), ('{"choice": 9}', None), ('{"choice": 0}', None), ("nonsense", None)):
            self.setUp()
            slots = self.offer()
            mod, _ = fake(raw)
            with mock.patch.dict(os.environ, ON), mock.patch.dict("sys.modules", {"anthropic": mod}):
                self.send("that suits me fine", now=T0)
            self.assertEqual(self.booked(), [slots[1]["id"]] if expect else [], raw)
            self.tearDown()

    def test_pick_option_is_off_without_the_flag(self):
        mod, client = fake('{"choice": 1}')
        with mock.patch.dict("sys.modules", {"anthropic": mod}):
            os.environ.pop("ASKNONE_USE_LLM", None)
            self.assertIsNone(llm_router.pick_option("yes", ["a", "b"]))
        client.messages.create.assert_not_called()

    def test_a_fee_question_during_an_offer_quotes_that_department_and_keeps_the_offer(self):
        for demo_flag in ("1", ""):
            for question in ("what would the fee be ?", "how much is the consultation fee?", "how much does it cost?"):
                with self.subTest(question=question, demo=demo_flag), mock.patch.dict(os.environ, {"ASKNONE_DEMO": demo_flag}):
                    self.setUp()
                    slots = self.offer()
                    r = self.send(question, now=T0)
                    self.assertEqual(r["status"], "PRICE_INFORMATION")
                    self.assertIn("₹1,000", r["reply"])
                    self.assertNotIn("₹2,000", r["reply"])
                    self.assertEqual(self.send("yes", now=T0)["status"], "APPOINTMENT_BOOKED")
                    self.assertEqual(self.booked(), [slots[0]["id"]])
                    self.tearDown()

    def test_naming_the_department_after_a_general_price_gives_its_fee(self):
        for demo_flag in ("1", ""):
            with self.subTest(demo=demo_flag), mock.patch.dict(os.environ, {"ASKNONE_DEMO": demo_flag}):
                self.setUp()
                self.assertIn("₹800", self.send("how much does an checkup cost ?", now=T0)["reply"])
                r = self.send("dermatologist", now=T0)
                self.assertEqual(r["status"], "PRICE_INFORMATION", r["reply"])
                self.assertIn("₹1,000", r["reply"])
                self.tearDown()

    def test_the_writer_cannot_claim_a_booking_that_did_not_happen(self):
        mod, _ = fake("Done, you're booked for 2:30 PM with Dr. Ananya Reddy.")
        with mock.patch.dict(os.environ, ON), mock.patch.dict("sys.modules", {"anthropic": mod}):
            r = self.send("ok do it, thanks for your help today", now=T0)
        self.assertNotIn("booked for", r["reply"])
        self.assertEqual(self.booked(), [])

    def test_the_writer_cannot_turn_a_booking_offer_into_a_refusal(self):
        mod, _ = fake("I took that as 2:30 PM. I can't confirm a booking in this chat. Say talk to a person.")
        with mock.patch.dict(os.environ, ON), mock.patch.dict("sys.modules", {"anthropic": mod}):
            r = self.send("book me a dermatologist appointment for 2:30 pm", now=T0)
        self.assertEqual(r["status"], "APPOINTMENT_OFFERED")
        self.assertIn("Shall I book it?", r["reply"])                 # the fixed template, not the model's refusal


if __name__ == "__main__":
    unittest.main()


class RefusedTodayPrefersTheNamedDay(unittest.TestCase):
    def test_that_is_today_i_cannot_make_it_means_the_other_day(self):
        from datetime import datetime, timezone
        from asknone_hospital import scheduling
        now = datetime(2026, 12, 21, 4, 0, tzinfo=timezone.utc)          # a Monday
        p = scheduling.parse_preference("That's today, I won't make it, I'm at my relative's place. Can I have Tuesday 9 AM instead?", "today", now)
        self.assertEqual(p["date"].isoformat(), "2026-12-22")
        self.assertEqual(scheduling.parse_preference("can I come today", None, now)["date"].isoformat(), "2026-12-21")


class LongAcceptance(Picks):
    """A long message that clearly accepts the offered slot books it; one that names a different time, asks, or negates does not."""
    def test_long_yes_books_the_offered_slot(self):
        slots = self.offer()
        first = slots[0]
        r = self.send("That works for me. We're still settling in at my relative's place, so I'd rather not rush. Please book it.", now=T0)
        self.assertEqual(r["status"], "APPOINTMENT_BOOKED")
        self.assertEqual(self.booked(), [first["id"]])

    def test_long_message_naming_another_time_or_negating_does_not_book(self):
        for msg in ("Please book it, but could we do it later in the afternoon, I'd rather not rush in the morning.",
                    "I'd rather not rush, so please don't book it yet, I need to check with my husband first.",
                    "That works for me, but do you think I can bring my husband along? Please book it."):
            self.setUp()
            self.offer()
            r = self.send(msg, now=T0)
            self.assertNotEqual(r["status"], "APPOINTMENT_BOOKED", msg)
            self.assertEqual(self.booked(), [], msg)
            self.tearDown()

    def test_long_yes_with_a_different_clock_time_does_not_book_the_offered_slot(self):
        slots = self.offer()
        other = f"{9 if slots[0]['start_at'][11:13] != '09' else 4}:00 {'am' if slots[0]['start_at'][11:13] != '09' else 'pm'}"
        r = self.send(f"{other} would suit me better, I'd rather not rush. Please book it.", now=T0)
        self.assertNotEqual(self.booked(), [slots[0]["id"]])
