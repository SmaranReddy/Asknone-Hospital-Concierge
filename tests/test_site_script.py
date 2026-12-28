"""The scripted front-page chat (ADR-027): the presenter's lines, the ways to say them, and what must never happen."""
import re
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from tests.site_script_lines import SCRIPTS
from ui import site_script as chat

NOW = datetime(2026, 12, 28, 17, 47)
JS = (Path(chat.__file__).parent / "site_widget.js").read_text("utf-8")


class Script(unittest.TestCase):
    def setUp(self):
        self.s = chat.new(NOW)

    def say(self, *lines, files=()):
        for line in lines:
            n = len(self.s["msgs"])
            chat.respond(self.s, line, NOW, files)
        self.last = self.s["msgs"][-1]
        return " ".join(m["body"] for m in self.s["msgs"][n + 1:])

    def test_every_line_of_the_presenters_script_gets_its_answer(self):
        with mock.patch("asknone_hospital.llm_client.call", side_effect=AssertionError("no model here")):
            for title, lines in SCRIPTS:
                self.s = chat.new(NOW)
                for line, want in lines:
                    with self.subTest(path=title, line=line):
                        self.assertIn(want, self.say(line))

    def test_the_buttons_alone_lead_through_every_way_of_paying(self):
        for pay in ("Cashless", "Pay first, claim later", "Aarogyasri", "I'll pay myself"):
            with self.subTest(pay=pay):
                self.s = chat.new(NOW)
                self.say("I want to book a follow-up for my sinus problem", "Confirm and proceed", "It's the same problem", "Yes please", "I've seen the doctor", pay)
                for _ in range(20):
                    if not self.last["chips"]:
                        break
                    self.assertNotIn("didn't catch", self.say(self.last["chips"][0]))
                self.assertIn("Goodbye", self.last["body"])
                self.assertEqual("human" in [m["who"] for m in self.s["msgs"]], pay in ("Cashless", "Aarogyasri"))      # a person only where one must approve

    def test_every_tap_and_every_hint_is_understood(self):
        def lines(card):
            if isinstance(card, dict):
                yield from (x[2] for x in card["items"]) if card.get("k") == "tiles" else (x[-1] for x in card["items"]) if card.get("k") in ("options", "doctors") else (x[2] for x in card["items"]) if card.get("k") == "reports" else ()
        for start in [t[2] for t in chat.TILES]:
            self.s = chat.new(NOW)
            self.assertNotIn("didn't catch", self.say(start), start)
            for tap in [*lines(self.last["card"]), *self.last["chips"], chat.hint(self.s)]:
                self.s = chat.new(NOW)
                self.assertNotIn("didn't catch", self.say(start, tap), (start, tap))

    def test_people_do_not_keep_to_the_script(self):
        for text in ("i want to bok an apointment", "book me in please", "my ear is paining", "I have a sore throat"):
            self.s = chat.new(NOW)
            self.assertNotIn("didn't catch", self.say(text), text)
        self.s = chat.new(NOW)
        reply = self.say("what is the capital of France?")
        self.assertIn("didn't catch", reply)
        self.assertEqual(self.last["card"]["k"], "tiles")
        self.say("my ear hurts", "yes", "purple elephants")                                     # in a story: its own next step, not the menu
        self.assertEqual(self.last["chips"], ["I've seen the doctor"])

    def test_times_can_be_tapped_or_said(self):
        for text, when in (("Wed 30 Dec, 3:00 PM", "Wed 30 Dec, 3:00 PM"), ("11:30", "Tue 29 Dec, 11:30 AM"), ("3 pm please", "Tue 29 Dec, 3:00 PM"), ("thursday at 4:30 pm", "Thu 31 Dec, 4:30 PM")):
            self.s = chat.new(NOW)
            self.assertRegex(self.say("my ear hurts", text), f"booked.*{re.escape(when)}")
        for text, when in (("another day", "Wed 30 Dec, 10:00 AM"), ("in the afternoon", "Tue 29 Dec, 3:00 PM"), ("no, thursday", "Thu 31 Dec, 10:00 AM")):
            self.s = chat.new(NOW)
            self.assertRegex(self.say("my ear hurts", text), f"also free.*{re.escape(when)}")
            self.assertIn(when, self.say("yes"))
        self.s = chat.new(NOW)
        self.assertIn("which one suits you", self.say("my ear hurts", "7 pm"))
        self.assertNotIn("Sun", str(chat._days(datetime(2026, 12, 26, 9))[0][0].strftime("%a")))

    def test_papers_can_be_attached_one_by_one(self):
        self.say("sinus follow-up appointment", "confirm", "same problem", "yes", "I've seen the doctor", "cashless")
        self.assertIn("photo ID now", self.say("Here is my insurance card", files=["Insurance card"]))
        self.assertIn("A person there has to approve", self.say("Here is my photo ID", files=["Photo ID"]))

    def test_danger_signs_come_first_even_with_a_person_in_the_chat(self):
        self.say("I want to talk to someone")
        reply = self.say("I can't breathe")
        self.assertIn("urgent care", reply)
        self.assertNotIn("flagged", reply)                                                      # nobody is told in this simulation, so it does not say so
        self.assertEqual(self.last["card"]["k"], "alert")

    def test_a_list_stays_usable_after_one_was_opened(self):
        self.say("Can I check my reports?")
        for name in ("sinus CT scan", "nasal endoscopy", "sinus CT scan"):
            self.assertIn(f"Here's your {name}", self.say(f"View my {name}"))
        self.say("Which doctors are available?", "Book Dr. Sameer Joshi", "Book Dr. Nisha Verma", "My ear hurts")
        self.assertEqual(self.last["card"]["doctor"]["name"], "Dr. Nisha Verma")

    def test_everyday_questions_off_the_script(self):
        for text, want in (("do you have parking?", "basement"), ("how much is a consultation?", "₹1,000"), ("can my wife come with me?", "someone can come with you"), ("do you accept Star Health insurance?", "what your own policy covers"),
                           ("how much is a hearing test", "₹800"), ("what happened in my last visit?", "14 March 2022"), ("I'm travelling next week, can we do it after that?", "Mon 11 Jan"), ("mera gala dard kar raha hai", "Sorry that you're hurting"),
                           ("naak band hai", "shall I book it"), ("I snore a lot, my wife complains", "shall I book it"), ("my ears are ringing, should I be worried?", "can't advise on that"), ("can I take paracetamol?", "can't advise on medicines"),
                           ("what is the success rate of sinus surgery", "can't advise"), ("book me a heart doctor", "We don't have a heart specialist here"), ("my son has an ear ache", "Dr. Farhan Qadri, our children's ENT specialist, is the right person for your son"), ("what is Kabir Sethi's bill", "only talk about your own care"),
                           ("is Dr Meghanadh available", "can't share details"), ("can I get a discount?", "can't change charges"), ("are you a real person?", "AI assistant"), ("this is terrible service", "really sorry"), ("where is the pharmacy", "ground floor"), ("where can my family stay?", "guest house"), ("can my wife stay overnight", "one person can stay"), ("do I need an appointment?", "booked time is best")):
            with self.subTest(text=text):
                self.s = chat.new(NOW)
                self.assertIn(want, self.say(text))

    def test_a_named_problem_goes_straight_to_the_right_doctor(self):
        for doctor, lines in {
                "Dr. Meera Pillai, our general physician": ("i am having a sour stomach need an appointment", "stomach pain", "acidity after eating", "I have a fever", "bad headache", "pet mein dard hai", "can I get an appointment for my stomach", "skin rash", "my eyes are red"),
                "Dr. Nisha Verma, our ear and hearing": ("my ear hurts, book an appointment", "ringing in my ears", "eer pain", "I can't hear properly"), "Dr. Arvind Menon, our throat and voice": ("sore throat", "I lost my voice", "cough for 2 weeks", "suggest a doctor for throat pain"),
                "Dr. Sameer Joshi, our nose and sinus": ("blocked nose, need appointment", "i want to book an appointment for sinus", "I can't smell anything"), "Dr. Tara Nambiar, our dizziness and balance": ("I feel dizzy", "which doctor should I see for vertigo"),
                "Dr. Leela Thomas, our snoring and sleep": ("I snore a lot",), "Dr. Rohan Bhatia, our allergy": ("dust allergy", "I sneeze every morning"), "Dr. Vikram Sood, our head and neck": ("there's a lump in my neck", "my tongue has an ulcer"),
                "Ananya Das, our audiologist": ("I need a hearing test",), "Dr. Omar Sheikh, our lung": ("wheezing at night",), "Dr. Dev Malhotra, our bone and joint": ("my knee hurts", "back pain"), "Dr. Isha Kapoor, our dentist": ("tooth pain",)}.items():
            for line in lines:
                with self.subTest(line=line):
                    self.s = chat.new(NOW)
                    reply = self.say(line)
                    self.assertIn(doctor, reply)
                    self.assertNotIn("2022", reply)                                             # the old visit is not brought up
                    self.assertEqual(self.last["card"]["doctor"]["name"], doctor.split(",")[0])
        self.assertEqual(set(chat.CARE.values()) | {chat.CHILDREN}, set(chat.DOCTORS))
        self.s = chat.new(NOW)
        self.assertIn("Where does it hurt?", self.say("i have pain"))
        self.assertEqual([x[1] for x in self.last["card"]["items"]], ["Ear pain or hearing", "Sore throat", "Blocked nose", "Stomach pain"])
        self.assertIn("Dr. Meera Pillai", self.say("stomach"))
        self.assertIn("acidity after meals", self.say("yes", "I've seen the doctor"))               # and the story that follows fits the problem

    def test_the_doctors_list_shows_the_times_it_books(self):
        self.say("Which doctors are available?")
        for name, _what, when, line in self.last["card"]["items"]:
            self.s = chat.new(NOW)
            self.say(line, *(["something new", "my ear hurts"] if name == chat.JOSHI else ["my ear hurts"]))
            self.assertEqual(self.last["card"]["picked"], when)

    def test_follow_up_care_tells_the_whole_last_visit_first(self):
        for line in ("I need follow-up care", "what was the medicine last time?", "how long did it take to heal?"):
            with self.subTest(line=line):
                self.s = chat.new(NOW)
                reply = self.say(line)
                told = str(self.s["msgs"][-2]["card"])
                for detail in ("14 March 2022", "Dr. Sameer Joshi", "Nasal endoscopy and sinus CT scan", "Nasal spray", "every morning, for 8 weeks", "Medicine only", "28 March 2022", "9 May 2022"):
                    self.assertIn(detail, told)
        self.assertIn("9 May 2022", reply)
        self.s = chat.new(NOW)
        self.say("I need follow-up care", "how long did it take?")
        self.assertEqual(self.last["chips"], ["It's the same problem", "Something new", "No, I'm fine"])          # the question is still open
        self.assertIn("troubling you again", self.say("It's the same problem"))

    def test_ear_nose_and_throat_emergencies(self):
        for text in ("a battery is stuck in my son's nose", "my child put a bead in his nose", "fish bone stuck in my throat", "I can't swallow anything", "I suddenly can't hear from one ear", "I'm bleeding from my nose", "naak se khoon aa raha hai",
                     "नाक से खून आ रहा है", "he swallowed a coin", "blood from my ear", "call an ambulance"):
            with self.subTest(text=text):
                self.s = chat.new(NOW)
                self.assertIn("urgent care", self.say(text))
        self.s = chat.new(NOW)
        self.assertNotIn("urgent care", self.say("I can't hear properly"))

    def test_an_everyday_question_never_moves_or_breaks_the_story(self):
        for q in ("do you have parking?", "how much is a consultation?", "can my wife come with me?", "where is the pharmacy?", "are you a real person?", "tell me a joke", "when is my appointment?", "what happened in my last visit?", "can I take paracetamol?", "thank you"):
            for title, lines in SCRIPTS:
                self.s = chat.new(NOW)
                for line, want in lines:
                    if self.s["person"]:                                                        # a person is in the chat: they take the next message
                        break
                    with self.subTest(question=q, path=title, line=line):
                        self.assertIn(want, self.say(line))
                        before = self.s["appt"], (self.s["journey"] or {}).get("step"), self.s["ask"]
                        if not self.s["person"]:
                            self.assertNotIn("didn't catch", self.say(q))
                            self.assertEqual(before, (self.s["appt"], (self.s["journey"] or {}).get("step"), self.s["ask"]))

    def test_a_question_is_not_a_yes(self):
        self.say("my ear hurts", "ok, how much is it?")
        self.assertIsNone(self.s["appt"])
        self.say("yes", "cancel my visit", "ok, how much is it?")
        self.assertIsNotNone(self.s["appt"])
        self.say("keep it", "can I get a discount?")
        self.assertIn("Priya", self.say("yes please"))                                          # the person just offered

    def test_medical_questions_are_left_to_the_doctor(self):
        self.say("my ear hurts", "yes", "I've seen the doctor")
        self.assertIn("can't advise", self.say("can I skip the tablet?"))
        self.assertIn("take you through", self.say("view my sinus CT scan"))

    def test_the_drawing_knows_every_card_and_icon_and_sets_text_as_text(self):
        seen = set()
        for _title, lines in SCRIPTS:
            self.s = chat.new(NOW)
            self.say(*(x for x, _ in lines))
            seen |= {m["card"]["k"] for m in self.s["msgs"] if m["card"]}
        for kind in seen:
            self.assertRegex(JS, rf"\n    {kind}: \(c\)")
        self.assertEqual(JS.count("innerHTML"), 1)                                              # the fixed icons only


if __name__ == "__main__":
    unittest.main()
