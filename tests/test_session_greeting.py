"""A new, empty session opens with one greeting from the assistant (the template when the model is off)."""
import unittest
from unittest import mock

from asknone_hospital import agent, llm_writer
from tests.helpers import Base


class SessionGreeting(Base):
    def test_a_new_session_is_greeted_once_by_first_name(self):
        with mock.patch.object(llm_writer, "llm_enabled", return_value=False):
            first = agent.greet(self.store, self.patient, self.conv)
            again = agent.greet(self.store, self.patient, self.conv)
        msgs = self.store.list_messages(self.conv)
        self.assertEqual([(m["sender"], m["body"]) for m in msgs], [("assistant", first)])
        self.assertIn(self.patient["name"].split()[0], first)
        self.assertIsNone(again)

    def test_a_chat_that_already_started_is_left_alone(self):
        self.send("hi")
        before = len(self.store.list_messages(self.conv))
        self.assertIsNone(agent.greet(self.store, self.patient, self.conv))
        self.assertEqual(len(self.store.list_messages(self.conv)), before)

    def test_the_model_wording_is_used_when_it_passes(self):
        with mock.patch.object(llm_writer, "rewrite", return_value="Hi Aditi, good to see you. What can I do for you?"):
            self.assertEqual(agent.greet(self.store, self.patient, self.conv), "Hi Aditi, good to see you. What can I do for you?")


if __name__ == "__main__":
    unittest.main()
