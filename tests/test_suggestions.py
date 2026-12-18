"""Suggested messages for the simple chat board: deterministic, safe, and every chip must be understood by the agent."""
import unittest

from asknone_hospital.agent import handle_message
from asknone_hospital.nlu import classify_intent
from tests.helpers import Base
from ui import concierge
from ui.suggestions import all_chip_texts, resume_suggestions


class Chips(Base):
    pid = "PT-1001"

    def stage(self, lang="en"):
        return concierge._suggestions(self.store.get_patient(self.pid), lang, {}, False)

    def chips(self, lang="en", verified=True, conv=None):
        return resume_suggestions(self.store, self.store.get_patient(self.pid), conv or self.conv, lang, verified, self.stage(lang))

    def test_every_possible_chip_is_recognised_by_the_agent(self):
        texts = [t for t, _ in all_chip_texts()]
        for stage in concierge.STAGE_SUGGESTIONS.values():
            texts += [en for en, hi, _ in stage] + [hi for en, hi, _ in stage if hi]
        for text in texts:
            self.assertNotEqual(classify_intent(text), "general_coordination", text)

    def test_new_patient_gets_only_stage_suggestions(self):
        chips, resumed = self.chips()
        self.assertFalse(resumed)
        self.assertEqual(chips, self.stage()[:4])

    def test_resumes_where_the_previous_conversation_stopped(self):
        self.send("What is my insurance status?")
        new_conv = self.store.create_conversation(self.pid)
        chips, resumed = self.chips(conv=new_conv)
        self.assertTrue(resumed)
        self.assertEqual(chips[0], "What is my insurance status?")
        self.assertLessEqual(len(chips), 4)

    def test_open_request_comes_first(self):
        self.send("I'd like to talk to a human")
        new_conv = self.store.create_conversation(self.pid)
        chips, resumed = self.chips(conv=new_conv)
        self.assertTrue(resumed)
        self.assertEqual(chips[0], "What is the status of my request?")

    def test_unverified_requester_gets_no_record_derived_chips(self):
        self.send("What is my insurance status?")
        self.send("I'd like to talk to a human")
        new_conv = self.store.create_conversation(self.pid)
        chips, resumed = self.chips(verified=False, conv=new_conv)
        self.assertFalse(resumed)
        self.assertEqual(chips, self.stage()[:4])

    def test_chips_never_echo_the_patients_own_words(self):
        self.send("My father has diabetes and I take metformin daily, what is my insurance status?")
        new_conv = self.store.create_conversation(self.pid)
        chips, _ = self.chips(conv=new_conv)
        self.assertFalse(any(w in " ".join(chips).lower() for w in ("diabetes", "metformin", "father")))

    def test_hindi_mode_drops_chips_without_a_recognised_hindi_phrase(self):
        self.send("I'd like to talk to a human")
        new_conv = self.store.create_conversation(self.pid)
        chips, _ = self.chips("hi", conv=new_conv)
        self.assertNotIn("What is the status of my request?", chips)


if __name__ == "__main__":
    unittest.main()
