"""A thank-you, a goodbye or "how are you" is answered in kind, and a thank-you never books, re-offers or hides a real request."""
import os
import unittest
from unittest import mock

from asknone_hospital import demo, nlu, visitor
from asknone_hospital.nlu import classify_intent
from tests.helpers import Base, T0


class SmallTalk(Base):
    pid = "PT-1003"

    def offer(self):
        self.assertEqual(self.send("book me a dermatologist appointment", now=T0)["status"], "APPOINTMENT_OFFERED")
        return self.store.get_context(self.conv)["offered_slot"]

    def booked(self):
        return self.store.patient_bookings(self.pid, T0)

    def both_modes(self):
        for flag in ("0", "1"):
            with self.subTest(demo=flag), mock.patch.dict(os.environ, {"ASKNONE_DEMO": flag}):
                self.tearDown()
                self.setUp()
                yield

    def test_thanks_after_a_booking_is_welcomed_not_misread(self):
        """The reported chat: "thank you" got "I didn't catch that", then "thank you for booking the appintment" offered another slot."""
        for _ in self.both_modes():
            self.offer()
            self.assertEqual(self.send("yes", now=T0)["status"], "APPOINTMENT_BOOKED")
            for text in ("thank you", "thank you for booking the appintment", "thank you for booking the appointment"):
                r = self.send(text, now=T0)
                self.assertEqual(r["status"], "SMALLTALK", text)
                self.assertIn("You're welcome", r["reply"])
                self.assertNotIn("book it", r["reply"])
            self.assertEqual(len(self.booked()), 1)

    def test_thanks_does_not_accept_a_pending_offer_and_keeps_it_open(self):
        for _ in self.both_modes():
            for text in ("thank you", "thanks a lot!", "Thank you for booking the appointment", "धन्यवाद"):
                slot = self.offer()
                r = self.send(text, now=T0)
                self.assertEqual((r["status"], self.booked()), ("SMALLTALK", []), text)
                self.assertEqual(self.store.get_context(self.conv)["offered_slot"], slot)
            self.assertEqual(self.send("yes", now=T0)["status"], "APPOINTMENT_BOOKED")

    def test_thanks_with_a_change_does_not_book_the_offered_slot(self):
        self.offer()
        self.send("thank you but friday is better", now=T0)
        self.assertEqual(self.booked(), [])

    def test_a_yes_with_thanks_still_books(self):
        for text in ("ok thanks", "yes thank you", "thanks, please book it"):
            self.tearDown()
            self.setUp()
            self.offer()
            self.assertEqual(self.send(text, now=T0)["status"], "APPOINTMENT_BOOKED", text)

    def test_other_small_talk_without_demo_data(self):
        for text, key in (("bye", "bye"), ("that's all, thanks", "bye"), ("ok", "ok"), ("great", "ok"), ("how are you", "how"), ("what can you do?", "can")):
            r = self.send(text, now=T0)
            self.assertEqual((r["status"], r["reply"]), ("SMALLTALK", demo.SMALLTALK_TEXT[key][0]), text)

    def test_an_ok_during_a_check_in_is_still_the_answer(self):
        self.store.update_context(self.conv, awaiting_checkin=3)
        self.assertNotEqual(self.send("ok", now=T0)["status"], "SMALLTALK")

    def test_a_visitor_is_thanked_too(self):
        self.assertEqual(visitor.answer("thank you")["reply"], demo.SMALLTALK_TEXT["thanks"][0])


class OnlyAThankYou(unittest.TestCase):
    def test_a_request_or_a_grievance_is_not_a_thank_you(self):
        for text in ("thank you, can you book friday?", "thanks for nothing", "thank you for the delay", "thanks for booking but change it to monday", "thanks. what is my bill",
                     "thanks for the info book me a cardiologist", "thank you for not calling me back", "my mother is thankful", "thanks, I need a wheelchair"):
            self.assertFalse(nlu.is_thanks(text), text)

    def test_danger_and_symptoms_beat_a_thank_you(self):
        self.assertEqual(classify_intent("thank you for helping with my chest pain"), classify_intent("helping with my chest pain"))
        self.assertEqual(classify_intent("thanks for asking about my fever"), "symptom_report")

    def test_small_talk_is_the_whole_message(self):
        for text in ("take care of my mother", "what can you do about my bill", "how are you going to refund me", "is that all covered"):
            self.assertIsNone(demo.small_talk(text), text)


if __name__ == "__main__":
    unittest.main()
