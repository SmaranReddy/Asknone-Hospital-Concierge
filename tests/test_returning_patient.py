"""The simulated returning patient on the hosted demo's front page (ADR-025): the chat starts from the recorded visit."""
import os
import unittest
from unittest import mock

from asknone_hospital import public_demo
from asknone_hospital.auth.scope import PatientScope
from tests import auth_helpers
from tests.helpers import Base
from ui import site


class Returning(Base):
    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {"ASKNONE_PUBLIC_DEMO": "1", "ASKNONE_HANDOFF": "on_request", "ASKNONE_DEMO": "0", "ASKNONE_USE_LLM": "0"})
        patch.start()
        self.addCleanup(patch.stop)
        self.auth = auth_helpers.auth_service(self.db)
        self.open()

    def open(self):
        self.scope = PatientScope(self.auth, self.store, self.auth.site_sign_in(None))
        self.chat = self.scope.conversation_to_open()
        self.scope.greet(self.chat)

    def say(self, text):
        return self.scope.send_message(self.chat, text)

    def test_the_chat_opens_on_the_old_visit_and_asks_for_no_id(self):
        self.assertEqual(self.scope.list_messages(self.chat)[0]["body"], "Welcome back, Imroze, you last visited Dr. Sameer Joshi on 14 March 2022 for a sinus problem. "
                                                                         "Is it the same problem today, or something new?")

    def test_the_same_problem_goes_back_to_the_same_department(self):
        for text in ("same problem", "yes", "it's the same", "it came back", "still the same issue", "wahi problem", "वही समस्या है", "nothing new, same as before", "my nose is blocked again"):
            with self.subTest(text=text):
                self.open()
                r = self.say(text)
                self.assertEqual(r["status"], "DOCTOR_SUGGESTED", r["reply"])
                self.assertIn("Joshi", r["reply"])
        self.assertIn("booked", self.say("yes")["reply"])

    def test_something_new_asks_what_it_is(self):
        for text in ("something new", "no", "not the same", "a different problem", "naya problem", "कुछ नया है"):
            with self.subTest(text=text):
                self.open()
                self.assertEqual(self.say(text)["status"], "VISIT_NEW")
        self.assertIn("Orthopaedics", self.say("my knee hurts")["reply"])
        self.open()
        self.assertIn("Orthopaedics", self.say("something new, my knee hurts")["reply"])

    def test_asking_for_an_appointment_first_leads_to_the_old_visit(self):
        for text, reply in (("same problem", "Joshi"), ("something new", "What's been troubling you")):
            self.open()
            self.assertIn("same problem, or something new", self.say("Need an OPD appointment")["reply"])
            self.assertIn(reply, self.say(text)["reply"])
        self.open()
        self.say("Need an OPD appointment")
        self.assertNotEqual(self.say("I need an appointment please")["status"], "VISIT_WHICH")       # asked once only

    def test_small_talk_first_keeps_the_question_open_and_a_yes_to_a_time_still_books(self):
        self.say("hi")
        self.assertIn("Joshi", self.say("same problem")["reply"])
        self.open()
        self.assertIn("Orthopaedics", self.say("my knee hurts")["reply"])                            # a complaint answers for itself
        self.assertIn("booked", self.say("yes")["reply"])

    def test_questions_about_the_old_visit(self):
        for text in ("what medicine did I take last time?", "when did I last visit?", "what was my problem in 2022", "who was my doctor last time", "show my past records"):
            r = self.say(text)
            self.assertEqual(r["status"], "VISIT_HISTORY", text)
            self.assertRegex(r["reply"], "14 March 2022.*nasal spray.*check with the doctor")
        self.assertEqual(self.say("same problem")["status"], "DOCTOR_SUGGESTED")                  # our question stayed open
        for text in ("should I take my old medicine again?", "can I use the spray I was given last time?"):
            r = self.say(text)
            self.assertNotEqual(r["status"], "VISIT_HISTORY", text)
            if "medicine" in text:
                self.assertIn("(ENT)", r["reply"])                                                 # that doctor decides, not General Medicine

    def test_an_emergency_comes_first(self):
        self.assertEqual(self.say("I have chest pain")["status"], "URGENT_ESCALATION")
        self.open()
        self.assertEqual(self.say("same problem but I can't breathe")["status"], "URGENT_ESCALATION")

    def test_pages_opened_at_the_same_moment_do_not_share_a_chat(self):
        class Page(dict):
            session_state = property(lambda self: self)
        chats = []
        with mock.patch.object(self.store, "list_messages", return_value=[]):                        # neither has been greeted yet
            for _ in range(2):
                with mock.patch.object(site, "st", Page()):
                    chats.append(site.conversation(PatientScope(self.auth, self.store, self.auth.site_sign_in(None))))
        self.assertNotEqual(*chats)

    def test_nobody_else_has_the_simulated_visit(self):
        self.assertIsNone(public_demo.last_visit("PT-1001"))
        with mock.patch.dict(os.environ, {"ASKNONE_PUBLIC_DEMO": "0"}):
            self.assertIsNone(public_demo.last_visit(public_demo.SITE_PATIENT))


if __name__ == "__main__":
    unittest.main()
