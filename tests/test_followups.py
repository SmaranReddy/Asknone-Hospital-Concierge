"""The assistant remembers the conversation: follow-ups are rewritten from it before routing. The model is mocked."""
import json
import os
import unittest
from unittest import mock

from asknone_hospital import llm_writer

from asknone_hospital import visitor
from tests.helpers import Base, T0


def model(rewrites=None, reply=""):
    """A fake client: answers the rewrite prompt from `rewrites` {latest message: standalone}, everything else with `reply`."""
    client = mock.Mock()

    def create(**kw):
        content = kw["messages"][-1]["content"]
        if isinstance(content, str) and "Rewrite that next message" in content:
            for said, full in (rewrites or {}).items():
                if f'next message: "{said}"' in content:
                    return mock.Mock(content=[mock.Mock(text=json.dumps({"message": full}))], stop_reason="end_turn")
        return mock.Mock(content=[mock.Mock(text=reply)], stop_reason="end_turn")

    client.messages.create.side_effect = create
    return mock.Mock(Anthropic=mock.Mock(return_value=client)), client


def rewrite_calls(client):
    return [c for c in client.messages.create.call_args_list if "Rewrite that next message" in str(c.kwargs["messages"][-1]["content"])]


def writer_calls(client):
    return [c for c in client.messages.create.call_args_list if c.kwargs.get("max_tokens") == llm_writer.MAX_TOKENS]


class Followups(Base):
    pid = "PT-1003"

    def run_turns(self, turns, **fake):
        module, client = model(**fake)
        env = {"ASKNONE_USE_LLM": "1", "ASKNONE_DEMO": "1"}
        with mock.patch.dict(os.environ, env), mock.patch.dict("sys.modules", {"anthropic": module}):
            results = [self.send(t, now=T0) for t in turns]
        return results, client

    def test_a_follow_up_is_answered_using_the_conversation(self):
        results, _ = self.run_turns(["is there parking", "how much is it?"], rewrites={"how much is it?": "how much is parking?"})
        self.assertEqual(results[-1]["status"], "HOSPITAL_INFO")
        self.assertIn("₹30", results[-1]["reply"])

    def test_the_patients_own_words_are_what_gets_stored(self):
        self.run_turns(["is there parking", "how much is it?"], rewrites={"how much is it?": "how much is parking?"})
        said = [m["body"] for m in self.store.list_messages(self.conv) if m["sender"] == "patient"]
        self.assertEqual(said, ["is there parking", "how much is it?"])

    def test_the_first_message_and_emergencies_are_never_rewritten(self):
        results, client = self.run_turns(["is there parking", "I have severe chest pain"])
        self.assertEqual(rewrite_calls(client), [])
        self.assertEqual(results[-1]["status"], "URGENT_ESCALATION")

    def test_yes_to_an_offer_books_without_any_rewrite(self):
        results, client = self.run_turns(["book me a skin doctor", "yes"])
        self.assertEqual(results[-1]["status"], "APPOINTMENT_BOOKED")
        self.assertEqual(rewrite_calls(client), [])

    def test_a_rewrite_cannot_bring_in_another_patient(self):
        results, _ = self.run_turns(["is there parking", "how much is it?"], rewrites={"how much is it?": "what is Kabir Sethi's bill?"})
        self.assertNotIn("10,000", results[-1]["reply"])

    def test_a_useless_rewrite_leaves_the_message_alone(self):
        results, _ = self.run_turns(["is there parking", "what are the visiting hours"], reply="")        # no valid JSON to either call
        self.assertEqual(results[-1]["status"], "HOSPITAL_INFO")
        self.assertIn("11 AM", results[-1]["reply"])

    def test_the_writer_gets_the_whole_conversation_with_a_cache_point_on_it(self):
        turns = ["is there parking", "what are the visiting hours", "is there a canteen", "do you have wifi", "where is the pharmacy", "is there an atm"]
        _, client = self.run_turns(turns)
        sent = writer_calls(client)[-1].kwargs["messages"]
        self.assertEqual(len(sent), 2 * len(turns) - 1)                          # every earlier message, then the new one
        self.assertEqual(sent[-2]["content"][0]["cache_control"], {"type": "ephemeral"})

    def test_a_very_long_chat_is_trimmed_in_steps_so_the_cache_still_hits(self):
        chat = list(range(100))
        self.assertEqual(visitor.window(chat[:40]), chat[:40])
        self.assertEqual(visitor.window(chat[:41])[0], 20)
        self.assertEqual(visitor.window(chat[:60])[0], 20)                       # same start for the next 20 messages


if __name__ == "__main__":
    unittest.main()
