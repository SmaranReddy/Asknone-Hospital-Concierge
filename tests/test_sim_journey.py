"""The simulated journeys of the hosted demo (ADR-026): each one runs to its end without a person, except the insurance approval."""
import os
import re
import unittest
from datetime import date
from unittest import mock

from asknone_hospital import llm_writer, public_demo, sim_journey as sim
from asknone_hospital.auth.scope import PatientScope
from tests import auth_helpers
from tests.helpers import Base

VISIT = ["yes", "I've seen the doctor"]
HOSPITAL = ["Yes, that works", "My tests are done", "I'm at the hospital", "My surgery is over", "I'm ready to go home"]


class Journeys(Base):
    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {"ASKNONE_PUBLIC_DEMO": "1", "ASKNONE_HANDOFF": "on_request", "ASKNONE_DEMO": "0", "ASKNONE_USE_LLM": "0"})
        patch.start()
        self.addCleanup(patch.stop)
        self.auth = auth_helpers.auth_service(self.db)
        self.open()

    def open(self):
        self.scope = PatientScope(self.auth, self.store, self.auth.site_sign_in(None))
        self.chat = self.scope.conversation_to_open(reuse_empty=False)
        self.scope.greet(self.chat)

    def say(self, *texts):
        for text in texts:
            r = self.scope.send_message(self.chat, text)
        return r

    def requests(self):
        return self.store.open_handoffs_for_conversation(self.chat)

    def journey(self):
        return self.scope.get_context(self.chat).get("journey")

    def chips(self):
        return sim.chips(self.journey())

    def follow_the_buttons(self, first=()):
        """Only the buttons (the first of each pair, unless named in `first`) lead to the end of the story."""
        for _ in range(30):
            chips = self.chips()
            if not chips:
                return
            r = self.say(next((c for c in chips if c in first), chips[0]))
            self.assertEqual(r["status"], "JOURNEY_STEP", (chips, r["reply"]))
            self.assertNotRegex(r["reply"], r"[{}]")
        self.fail("the story does not end")

    # ---- medicine
    def test_a_medicine_visit_ends_with_a_goodbye_and_nobody_is_called(self):
        for complaint, finding in (("my ear hurts", "outer-ear infection"), ("sore throat", "throat infection"), ("blocked nose", "nasal allergy")):
            with self.subTest(complaint=complaint):
                self.open()
                r = self.say("something new", complaint, *VISIT)
                self.assertRegex(r["reply"], rf"(?s){finding}.*(morning|night).*pharmacy")
                r = self.say("I've paid at the pharmacy")
                self.assertRegex(r["reply"], "payment of ₹.*Goodbye.*visit us again if you have any complications")
                self.assertEqual((self.chips(), self.requests()), ([], []))

    def test_the_patients_own_words_move_it_on_and_a_question_or_a_plan_does_not(self):
        self.say("something new", "my ear hurts", "yes")
        for text in ("have I seen the doctor?", "I haven't seen the doctor yet", "I will see the doctor soon"):
            self.assertNotEqual(self.say(text)["status"], "JOURNEY_STEP", text)
        self.assertEqual(self.say("ok I met the doctor")["status"], "JOURNEY_STEP")
        for text in ("where do I pay?", "I have not paid yet", "how much is it?"):
            self.assertNotEqual(self.say(text)["status"], "JOURNEY_STEP", text)
        self.assertIn("Goodbye", self.say("payment done")["reply"])

    # ---- surgery, by every way of paying
    def test_surgery_with_every_way_of_paying_reaches_the_end(self):
        for pay, asked in (("I'll pay myself", 0), ("Cashless", 1), ("Pay first, claim later", 0), ("Aarogyasri", 1)):
            with self.subTest(pay=pay):
                self.open()
                self.say("same problem", *VISIT)
                self.follow_the_buttons(first=(pay,) if pay != "I'll pay myself" else ("I'll pay myself",))
                self.assertEqual(len(self.requests()), asked)                                         # a person only where one must approve
                text = self.text(self.chat)
                self.assertRegex(text, "Goodbye and take care")
                self.assertEqual(sum(m["sender"] == "human" for m in self.store.list_messages(self.chat)), asked)

    def test_a_person_approves_and_until_then_the_assistant_answers(self):
        self.say("same problem", *VISIT, "Use my insurance", "Cashless", "I've shared my documents")
        request = self.requests()[0]
        self.assertEqual((request["handoff_type"], request["status"]), ("insurance_escalation", "PENDING"))
        for text in ("how long will it take?", "how much will insurance cover?"):
            r = self.say(text)
            self.assertEqual(r["status"], "JOURNEY_INFO", r["reply"])
            self.assertNotRegex(r["reply"], "85,500|has approved")                                    # nothing is approved before the person says so
        self.assertEqual(self.requests()[0]["status"], "PENDING")
        r = self.say("Is it approved yet?")
        self.assertIn("Does that work for you", r["reply"])
        senders = [m["sender"] for m in self.store.list_messages(self.chat)][-5:]
        self.assertEqual(senders, ["patient", "system", "human", "system", "assistant"])
        done = self.store.get_handoff(request["id"])
        self.assertEqual(done["status"], "RETURNED_TO_AI")
        self.assertTrue(done["accepted_by"])

    def test_real_staff_can_take_the_approval_instead(self):
        self.say("same problem", *VISIT, "Cashless", "I've shared my documents")
        h = self.requests()[0]
        self.store.accept_handoff(h["id"], "Asha", reviewer_id="ST-1")
        self.assertIsNone(self.say("Is it approved yet?")["reply"])                                   # a person owns the chat: silent
        self.store.human_reply(h["id"], "Asha", "Approved.", reviewer_id="ST-1")
        self.store.return_to_ai(h["id"], "Asha", reviewer_id="ST-1")
        self.say("Is it approved yet?")
        self.assertEqual([m["body"] for m in self.store.list_messages(self.chat) if m["sender"] == "human"], ["Approved."])
        self.assertIn("Does that work for you", self.say("It's approved")["reply"])

    def test_a_refusal_by_real_staff_is_never_told_as_an_approval(self):
        self.say("same problem", *VISIT, "Cashless", "I've shared my documents")
        h = self.requests()[0]
        self.store.accept_handoff(h["id"], "Asha", reviewer_id="ST-1")
        self.store.human_reply(h["id"], "Asha", "Sorry, your insurer has declined this.", reviewer_id="ST-1")
        self.store.return_to_ai(h["id"], "Asha", reviewer_id="ST-1")
        self.assertNotRegex(self.say("Is it approved yet?")["reply"], "85,500|is covered|is through")
        self.assertEqual(self.say("it was not approved")["status"] == "JOURNEY_STEP", False)
        self.say("I'll pay myself")
        self.assertEqual((self.journey()["pay"], self.journey()["step"]), ("self", "dates"))

    def test_a_new_trouble_in_the_same_chat_gets_the_doctor_not_a_refusal(self):
        with mock.patch.object(llm_writer, "answer", return_value=llm_writer.MEDICAL):                 # what Claude says to anything medical
            self.say("something new", "my ear hurts", *VISIT)
            self.assertIn("shall I book it", self.say("my throat hurts")["reply"])                      # in the middle of a story
            self.say("I've paid at the pharmacy")
            for text, finding in (("my throat hurts", "throat infection"), ("I can't hear properly", "cochlear implant")):
                r = self.say(text)
                self.assertNotIn("can't advise", r["reply"])
                self.assertIn("shall I book it", r["reply"])
                self.assertIn(finding, self.say(*VISIT)["reply"])
                if finding.startswith("throat"):
                    self.say("I've paid at the pharmacy")
                    self.assertIn("still troubling you", self.say("it still hurts")["reply"])
        for text in ("when do I take the ear drops?", "I've finished the ear drops", "thank you, my ear is fine"):
            self.assertFalse(sim.reports_trouble(text.lower()), text)

    def test_the_money_adds_up(self):
        for case in sim.SURGERY:
            for pay in sim.PAY:
                m = sim.money({"case": case, "pay": pay})
                self.assertEqual(m["insurer"] + m["deposit"] + m["now"], m["total"])
        self.assertEqual([sim.inr(n) for n in (420, 95000, 900000, 12345678)], ["₹420", "₹95,000", "₹9,00,000", "₹1,23,45,678"])

    def test_dates_come_after_the_visit_never_on_sunday_and_can_be_moved(self):
        first = self.say("same problem", *VISIT, "I'll pay myself")["reply"]
        s = self.scope.get_context(self.chat)["journey"]
        self.assertLess(s["day"], s["tests"])
        self.assertLess(s["tests"], s["surgery"])
        self.assertNotEqual(first, self.say("another day please")["reply"])
        for day in range(1, 29):
            s = sim._dates({"case": "sinus"}, date(2026, 12, day))
            self.assertNotIn(6, [date.fromisoformat(s[k]).weekday() for k in ("tests", "surgery")])

    # ---- long-term
    def test_a_hearing_loss_leads_to_the_implant_and_its_long_follow_up(self):
        for text in ("I can't hear properly", "something new, I can't hear properly"):
            self.open()
            self.assertIn("(ENT)", self.say(text)["reply"])
        self.assertIn("cochlear implant", self.say(*VISIT)["reply"])
        self.follow_the_buttons()
        text = self.text(self.chat)
        for part in ("₹9,00,000", "switched on", "listening therapy", "hearing speech clearly"):
            self.assertIn(part, text)

    def test_an_eardrum_problem(self):
        self.assertIn("eardrum repair", self.say("something new", "there is a hole in my eardrum", *VISIT)["reply"])

    def test_still_unwell_at_a_check_up_goes_back_to_the_doctor(self):
        self.say("same problem", *VISIT, "I'll pay myself", *HOSPITAL, "I've paid the bill", "It's been a week")
        check = sim._review_day(self.journey(), 0)
        self.assertIn("shall I book it", self.say("It still bothers me")["reply"])
        self.assertIn("booked", self.say("yes")["reply"])
        self.assertGreater(self.journey()["day"], check)                                              # after the check-up, not back in December's timetable
        self.assertIn("pharmacy", self.say("I've seen the doctor")["reply"])                            # medicine this time, not the surgery again

    def test_when_is_my_next_visit_is_the_check_up(self):
        self.say("same problem", *VISIT, "I'll pay myself", *HOSPITAL, "I've paid the bill")
        day = sim._day(sim._review_day(self.journey(), 0))
        for text in ("when is my next visit?", "when is my check-up?", "when is my appointment?"):
            self.assertIn(day, self.say(text)["reply"], text)

    def test_typed_words_work_as_well_as_the_buttons(self):
        self.say("same problem", *VISIT, "I'll pay first and claim later", "here are my papers", "ok that works", "I finished all my tests")
        for text, step in (("we have reached the hospital", "admitted"), ("the operation is over", "recovery"), ("can I go home now?", "bill"), ("I've paid", "home")):
            self.say(text)
            self.assertEqual(self.journey()["step"], step, text)

    def test_fear_and_refusal_get_a_kind_answer_not_a_handover(self):
        self.say("same problem", *VISIT)
        self.assertIn("normal to feel nervous", self.say("I am scared of the surgery")["reply"])
        self.assertIn("your decision", self.say("I don't want the surgery")["reply"])
        self.assertNotIn("normal to feel nervous", self.say("I am scared I will die in the surgery")["reply"])
        self.assertEqual((self.journey()["step"], self.requests()), ("advised", []))

    def test_the_steps_spend_no_model_calls(self):
        self.say("same problem", "yes")
        with mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "1"}), mock.patch("asknone_hospital.llm_client.call", return_value=None) as call:
            self.say("I've seen the doctor", "I'll pay myself", *HOSPITAL, "I've paid the bill", "It's been a week")
        self.assertEqual(call.call_count, 0)
        self.assertEqual(self.journey()["step"], "checked")

    def test_an_extra_visit_does_not_restart_the_story(self):
        self.say("same problem", *VISIT, "I'll pay myself", "Yes, that works")
        self.assertIn("shall I book it", self.say("my throat hurts")["reply"])
        self.assertIn("ooked", self.say("yes")["reply"])
        self.assertEqual(self.journey()["step"], "tests")

    def test_the_surgery_can_be_moved_and_its_risks_are_the_doctors(self):
        self.say("same problem", *VISIT, "I'll pay myself", "Yes, that works")
        before = self.journey()["surgery"]
        self.say("can I change the surgery date?", "yes")
        moved = self.journey()["surgery"]
        self.say("My tests are done", "I want to postpone the surgery")
        self.assertLess(before, moved)
        self.assertLess(moved, self.journey()["surgery"])
        self.assertEqual(self.journey()["step"], "ready")
        for text in ("is the surgery painful?", "is it risky?", "should I get the surgery?"):
            self.assertIn("before you sign the consent form", self.say(text)["reply"], text)

    # ---- the rules still come first
    def test_danger_signs_a_person_and_medical_questions_keep_their_own_route(self):
        self.say("same problem", *VISIT)
        self.assertEqual(self.say("my nose is bleeding a lot")["status"], "URGENT_ESCALATION")
        self.assertEqual(self.say("can I talk to the insurance person?")["status"], "HANDOFF_PENDING")
        self.open()
        self.say("something new", "my ear hurts", *VISIT)
        for text in ("can I skip the tablet?", "is the tablet safe with alcohol?"):
            self.assertRegex(self.say(text)["reply"], r"can't advise|Dr\. ")

    def test_only_the_front_pages_patient_has_a_story(self):
        r, conv = self.talk("PT-1003", "book me with ENT")
        r, conv = self.talk("PT-1003", "yes", conv)
        self.assertEqual(r["status"], "APPOINTMENT_BOOKED")
        self.assertNotIn("journey", self.store.get_context(conv))
        self.assertEqual(self.say("I've paid the bill")["status"] == "JOURNEY_STEP", False)              # and none before a booking
        self.assertTrue(public_demo.requested())

    # ---- Claude's answers about the visit
    def test_claude_gets_the_visit_only_and_may_repeat_it_but_not_change_it(self):
        s = sim.start(["my ear hurts"], False, "ENT", "Dr. Sameer Joshi", "Tue 15 Dec, 11:00 AM", "2026-12-15")
        s, _reply = sim.advance(s, "i've seen the doctor", date(2026, 12, 15))
        known = " ".join(sim.facts(s).values())
        fault = lambda reply: llm_writer._answer_fault(reply, known, known, "when do I take the drops?", ())      # noqa: E731
        self.assertIsNone(fault("Put 3 drops in the sore ear, morning and night, for 7 days."))
        self.assertIsNone(fault("It's ₹420, and you can pay at the pharmacy on the ground floor."))
        for wrong in ("It's ₹900 in total.", "You could take some ibuprofen instead."):
            self.assertIsNotNone(fault(wrong), wrong)


if __name__ == "__main__":
    unittest.main()
