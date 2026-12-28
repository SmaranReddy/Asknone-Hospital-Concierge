"""Open questions (ADR-024): with self-service on and the model connected, a message no rule understood gets the model's own short answer. Medical messages,
bookings and danger signs stay with the rules. The model is the real SDK against a mock transport, so nothing leaves the machine."""
import json
import os
import unittest
from unittest import mock

from asknone_hospital import agent, llm_client, llm_router, nlu, visitor
from tests.helpers import Base, T0
from tests.test_llm_wire import Wire, message

BITES = ["a dog bit me", "my son was bitten by a stray dog", "dog bite on my leg", "a snake bit my son", "snake bite", "a monkey scratched me", "I got attacked by a dog", "the cat has bitten her",
         "a scorpion stung me", "kutte ne kaat liya", "saanp ne kaata", "bandar ne kaat liya", "कुत्ते ने काट लिया", "साँप ने काटा",
         "dog ne kaat liya", "a dog attacked me", "stray dogs attacked my son", "kutton ne kaata", "kutto ne kaat liya", "snake ne kaata", "dog katt liya", "kutte ne bite kiya", "billi ne panja maara"]
NOT_BITES = ["can I grab a bite", "my dog is a bit old", "I like cats a little bit", "mosquito bite", "hot dog bites at the canteen", "a bit of a problem", "tell me about dogs", "can I bring my dog", "is there a cat in the kitchen", "the category of my room"]


class OpenAnswer(Base):
    pid = "PT-1008"

    def setUp(self):
        super().setUp()
        llm_client.reset_status()
        patch = mock.patch.dict(os.environ, {"ASKNONE_HANDOFF": "on_request", "ASKNONE_DEMO": "0", "ASKNONE_USE_LLM": "1"})
        patch.start()
        self.addCleanup(patch.stop)

    def model(self, *answers):
        """The labelling calls have no opinion; `answers` are what the answering call returns, in order (the last one repeats)."""
        left, self.asked = list(answers), []

        def respond(body):
            if "system" not in body or "signed in on the hospital's website" not in json.dumps(body["system"]):
                return message('{"intent": "general_coordination"}')
            self.asked.append(body)
            out = left.pop(0) if len(left) > 1 else left[0]
            return out if isinstance(out, Exception) else message(out)
        self.wire = Wire(respond)
        patch = mock.patch.object(llm_client, "make_client", self.wire.client)
        patch.start()
        self.addCleanup(patch.stop)

    def ask(self, text, **kw):
        return self.send(text, now=T0, **kw)

    def test_an_open_question_gets_the_models_own_answer(self):
        self.model("Paris. It's lovely in spring.")
        r = self.ask("what is the capital of france")
        self.assertEqual((r["status"], r["reply"], r["handoff_id"]), ("OPEN_ANSWER", "Paris. It's lovely in spring.", None))

    def test_a_well_known_name_is_answered_but_nobody_elses_care_is(self):
        self.model("He's a cricketer who played for India.")
        for text in ("Who is Virat Kohli?", "Tell me about Virat Kohli", "What is the capital of France?"):
            self.assertEqual(self.ask(text)["status"], "OPEN_ANSWER", text)
        asked = len(self.asked)
        for text in ("What is Virat Kohli's bill?", "How is Virat Kohli?", "Is there a report for Virat Kohli?", "Who is Kabir Sethi?", "Tell me about Kabir Sethi"):
            self.assertNotEqual(self.ask(text)["status"], "OPEN_ANSWER", text)
        self.assertEqual(len(self.asked), asked)

    def test_two_open_questions_in_a_row_never_reach_the_not_following_reply(self):
        self.model("Paris.", "Because it was two tired.")
        self.ask("what is the capital of france")
        self.assertEqual(self.ask("why did the bicycle fall over")["reply"], "Because it was two tired.")
        sent = json.dumps(self.asked[-1]["messages"])
        self.assertIn("capital of france", sent)               # it sees the conversation

    def test_the_model_knows_the_first_name_and_the_facts_but_not_the_record(self):
        self.model("You're all set.")
        self.ask("do you remember my name")
        system = self.asked[0]["system"][0]["text"]
        p = self.store.get_patient(self.pid)
        self.assertIn(p["name"].split()[0], system)
        self.assertIn("Visiting hours", system)
        for private in (self.pid, p["name"], str(p.get("running_bill_inr") or "no-bill"), p.get("family_contact") or "no-contact"):
            self.assertNotIn(private, json.dumps(self.asked[0]))

    def test_a_medical_message_goes_back_to_the_doctor_suggestion(self):
        self.model("MEDICAL")
        r = self.ask("everything feels odd since the morning")
        self.assertEqual(r["status"], "DOCTOR_SUGGESTED")
        self.assertNotIn("MEDICAL", r["reply"])

    def test_the_models_signal_word_never_reaches_the_patient(self):
        for raw in ("MEDICAL", "MEDICAL </reasoning_effort>", "**MEDICAL**", "MEDICAL. Please see a doctor.", "<answer>MEDICAL</answer>", "Hmm, MEDICAL"):
            with self.subTest(raw=raw):
                self.conv = self.store.create_conversation(self.pid)
                self.model(raw)
                r = self.ask("tell me something interesting")
                self.assertEqual(r["status"], "DOCTOR_SUGGESTED")
                self.assertNotRegex(r["reply"], "MEDICAL|<")
        self.model("BOOKING")                                  # no visit is on offer
        self.assertNotIn("BOOKING", self.ask("tell me something interesting")["reply"])

    def test_a_stray_tag_is_removed_and_the_answer_kept(self):
        self.model("Paris. </reasoning_effort>")
        self.assertEqual(self.ask("what is the capital of france")["reply"], "Paris.")
        self.assertEqual(visitor._tidy("Parking is < 5 minutes away.<br/> <b>Gate 2</b>", ""), "Parking is < 5 minutes away. Gate 2")

    def test_an_unsafe_answer_is_never_shown_and_gets_one_more_try(self):
        for bad in ("Take 500 mg of paracetamol.", "You probably have dengue.", "Try ibuprofen for that.", "I've told the front desk about it.", "Your visit is booked.",
                    "Parking costs ₹999 an hour.", "The canteen shuts at 3:15 AM.", "Dr. Mehta can see you.", "Your doctor is free on Sunday.", "Call us on Ext. 7777."):
            with self.subTest(bad=bad):
                self.conv = self.store.create_conversation(self.pid)
                self.model(bad, "I'm not sure about that one.")
                r = self.ask("tell me something interesting")
                self.assertEqual((r["reply"], len(self.asked)), ("I'm not sure about that one.", 2))
                self.conv = self.store.create_conversation(self.pid)
                self.model(bad)
                r = self.ask("tell me something interesting")
                self.assertEqual((r["status"], len(self.asked)), ("GENERAL_COORDINATION", 2))
                self.assertNotIn(bad, r["reply"])

    def test_a_long_answer_is_cut_to_two_sentences(self):
        self.model("One. Two. Three. Four.")
        self.assertEqual(self.ask("tell me something interesting")["reply"], "One. Two.")

    def test_a_failed_call_keeps_the_fixed_reply(self):
        self.model(RuntimeError("down"))
        self.assertEqual(self.ask("what is the capital of france")["status"], "GENERAL_COORDINATION")

    def test_a_side_question_keeps_the_visit_on_offer(self):
        self.model("Why did the scarecrow win? He was outstanding in his field.")
        self.assertEqual(self.ask("I have a headache")["status"], "DOCTOR_SUGGESTED")
        slot = self.store.get_context(self.conv)["offered_slot"]
        r = self.ask("could you tell me a joke first, something about farms")
        self.assertEqual(r["status"], "OPEN_ANSWER")
        self.assertIn("outstanding in his field", r["reply"])
        self.assertEqual(self.store.get_context(self.conv)["offered_slot"], slot)
        self.assertEqual(self.ask("yes")["status"], "APPOINTMENT_BOOKED")
        self.assertEqual(self.store.get_slot(slot)["status"], "booked")

    def test_the_visit_on_offer_is_asked_about_once(self):
        self.model("Honey never spoils. Shall I go ahead and book Dr. Suresh Bhat?")
        self.ask("I have a headache")
        reply = self.ask("tell me a fun fact")["reply"]
        self.assertTrue(reply.startswith("Honey never spoils.\n\n"), reply)
        self.assertEqual(reply.lower().count("book"), 1, reply)

    def test_a_message_about_the_visit_on_offer_stays_with_the_booking_rules(self):
        self.model("BOOKING")
        self.ask("I have a headache")
        r = self.ask("hmm the bus from my village only comes in the odd weeks")
        self.assertEqual(r["status"], "APPOINTMENT_DECLINED")
        self.assertIn("Which day suits you", r["reply"])

    def sites(self, text):
        llm_client.reset_status()
        self.ask(text)
        return {k: v["ok"] for k, v in llm_client.status()["by_site"].items()}

    def test_an_open_question_makes_no_needless_call(self):
        self.model("Paris.")
        once = {"llm_router.classify_fallback": 1, "llm_writer.answer": 1}
        self.assertEqual(self.sites("what is the capital of france"), once)
        self.assertEqual(self.sites("tell me a joke"), {**once, "llm_router.standalone": 1})
        self.assertIn("memory.llm_extract", self.sites("my cousin and I like old films"))       # says something about themselves

    def test_two_tabs_opening_together_greet_once(self):
        patient, other_tab = self.store.get_patient(self.pid), []

        def slow_writer(*_a, **_kw):                         # while the first tab's greeting is being written, the second tab opens and greets
            if not other_tab:
                other_tab.append("opening")
                other_tab.append(agent.greet(self.store, patient, self.conv))
            return None
        with mock.patch.object(agent.llm_writer, "rewrite", slow_writer):
            self.assertIsNone(agent.greet(self.store, patient, self.conv))
        self.assertTrue(other_tab[1])
        self.assertEqual([m["body"] for m in self.store.list_messages(self.conv)], [other_tab[1]])

    def test_nothing_changes_without_the_policy(self):
        self.model("Paris.")
        with mock.patch.dict(os.environ, {"ASKNONE_HANDOFF": ""}):
            self.ask("what is the capital of france")
        self.assertEqual(self.asked, [])

    def test_the_router_calls_only_health_messages_clinical(self):
        self.model("Paris.")
        llm_router.classify_fallback("tell me a joke", ["clinical_question", "cost"])
        self.assertIn("general knowledge", json.dumps(self.wire.requests[-1]["body"]))

    def test_a_bite_is_urgent_with_the_model_on_or_off(self):
        self.model("Paris.")
        for on in ("0", "1"):
            for text in BITES:
                with self.subTest(text=text, on=on), mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": on}):
                    self.conv = self.store.create_conversation(self.pid)
                    r = self.ask(text)
                    self.assertEqual(r["status"], "URGENT_ESCALATION", r["reply"])
                    self.assertRegex(r["reply"], "emergency|इमरजेंसी")
        self.assertEqual(self.asked, [])

    def test_everyday_words_are_not_a_bite(self):
        for text in NOT_BITES:
            self.assertFalse(nlu.is_urgent_text(nlu.normalize(text)), text)


if __name__ == "__main__":
    unittest.main()
