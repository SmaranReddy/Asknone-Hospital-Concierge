"""Human tone: flair (one '!' and one gentle emoji) only in light moments, welcome-back after a gap, no repeated openings."""
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from asknone_hospital import agent, llm_writer, visitor
from tests.helpers import Base, T0

ON = {"ASKNONE_USE_LLM": "1", "ANTHROPIC_API_KEY": "test-key"}
NOW = lambda: datetime.now(timezone.utc)      # messages are stamped with the real clock, so "later" is real now plus a gap


def fake(raw):
    client = mock.Mock()
    client.messages.create.return_value = mock.Mock(content=[mock.Mock(text=raw)], stop_reason="end_turn")
    return mock.Mock(Anthropic=mock.Mock(return_value=client)), client


def turn_for(base, text, now=None):
    """The Turn the agent would build for `text` (the patient message is stored first, as handle_message does)."""
    base.store.append_message(base.conv, "patient", text)
    return agent.Turn(base.store, base.store.get_patient(base.pid), base.conv, text, "patient", None, "English",
                      base.store.get_conversation(base.conv)["context"], {}, now, verified=True)


class Flair(Base):
    pid = "PT-1005"

    def test_calm_greeting_and_thanks_may_have_flair(self):
        self.assertTrue(visitor.flair_text_ok("hi, how are you"))
        self.assertTrue(visitor.flair_text_ok("thanks, that helps"))
        self.assertTrue(agent._flair_ok(self.store, turn_for(self, "thanks, that helps"), "SMALLTALK"))

    def test_a_worried_first_message_never_has_flair_even_if_it_is_a_booking(self):
        text = "Hello, I'm Meera. For about a month I get very tired and breathless when I climb stairs and I need a heart specialist."
        self.assertFalse(visitor.flair_text_ok(text))
        self.assertFalse(agent._flair_ok(self.store, turn_for(self, text), "APPOINTMENT_OFFERED"))

    def test_thanks_right_after_a_fever_escalation_has_no_flair(self):
        r = self.send("Last night I had fever of 101 and the wrist is now swollen and red.", now=T0)
        self.assertEqual(r["status"], "SYMPTOM_ESCALATION")
        self.assertFalse(agent._flair_ok(self.store, turn_for(self, "Thank you, you've all been very kind."), "SMALLTALK"))

    def test_money_clinical_and_hindi_moments_have_no_flair(self):
        for t in ("That's a lot for us, is there help with the cost?", "Is that serious? Will I need an operation?", "मुझे बिल बताइए"):
            self.assertFalse(visitor.flair_text_ok(t), t)


class WelcomeBack(Base):
    pid = "PT-1001"

    def test_same_conversation_after_days_gets_a_welcome_back_hint_without_digits(self):
        self.send("what is my bill so far", now=T0)
        later = NOW() + timedelta(days=5)
        t = turn_for(self, "hi again", now=later)
        hint = agent._recap(self.store, t)
        self.assertIn("WELCOME BACK", hint)
        self.assertIn("a few days ago", hint)
        self.assertFalse(any(c.isdigit() for c in hint))

    def test_no_hint_within_a_few_hours(self):
        self.send("what is my bill so far", now=T0)
        self.assertEqual(agent._recap(self.store, turn_for(self, "and the deposit?", now=NOW() + timedelta(hours=2))), "")

    def test_new_conversation_after_days_recaps_the_patients_own_words_and_the_gap(self):
        self.send("I want to book a cardiology visit", now=T0)
        new = self.store.create_conversation(self.pid)
        self.store.append_message(new, "patient", "hi")
        t = agent.Turn(self.store, self.store.get_patient(self.pid), new, "hi", "patient", None, "English", self.store.get_conversation(new)["context"], {},
                       NOW() + timedelta(days=5), verified=True)
        hint = agent._recap(self.store, t)
        self.assertIn("EARLIER CONTEXT", hint)
        self.assertIn("cardiology visit", hint)
        self.assertIn("a few days ago", hint)

    def test_unverified_requester_gets_no_recap_of_an_older_chat(self):
        self.send("I want to book a cardiology visit", now=T0)
        new = self.store.create_conversation(self.pid)
        self.store.append_message(new, "patient", "hi")
        t = agent.Turn(self.store, self.store.get_patient(self.pid), new, "hi", "patient", None, "English", self.store.get_conversation(new)["context"], {},
                       NOW() + timedelta(days=5), verified=False)
        self.assertEqual(agent._recap(self.store, t), "")

    def test_an_older_chat_with_a_complaint_is_not_recapped(self):
        self.send("I made a complaint but nobody called back", now=T0)
        new = self.store.create_conversation(self.pid)
        self.store.append_message(new, "patient", "hi")
        t = agent.Turn(self.store, self.store.get_patient(self.pid), new, "hi", "patient", None, "English", self.store.get_conversation(new)["context"], {},
                       NOW() + timedelta(days=5), verified=True)
        self.assertEqual(agent._recap(self.store, t), "")


class Writer(Base):
    def run_rewrite(self, raw, messages, **kw):
        mod, client = fake(raw)
        with mock.patch.dict(os.environ, ON), mock.patch.dict("sys.modules", {"anthropic": mod}):
            out = llm_writer.rewrite("The bill so far is ₹258,000.", "what is my bill", messages, "English", **kw)
        return out, client

    def test_recap_style_and_earlier_openings_go_in_the_user_turn(self):
        msgs = [{"sender": "patient", "body": "hi"}, {"sender": "assistant", "body": "Happy to help. Your estimate is ₹240,000."},
                {"sender": "patient", "body": "what is my bill"}]
        out, client = self.run_rewrite("Here you go. The bill so far is ₹258,000.", msgs, recap="WELCOME BACK: it has been a few days ago.", flair=True)
        self.assertEqual(out, "Here you go. The bill so far is ₹258,000.")
        kw = client.messages.create.call_args.kwargs
        last = kw["messages"][-1]["content"]
        for needle in ("WELCOME BACK", "Do not start like any of your earlier replies", "- Happy to help.", "STYLE:"):
            self.assertIn(needle, last if isinstance(last, str) else str(last))
        self.assertNotIn("it has been a few days ago", kw["system"][0]["text"])

    def test_a_reply_with_an_identical_first_sentence_to_an_earlier_one_is_rejected(self):
        msgs = [{"sender": "patient", "body": "hi"}, {"sender": "assistant", "body": "Happy to help. Your estimate is ₹240,000."},
                {"sender": "patient", "body": "what is my bill"}]
        out, _ = self.run_rewrite("Happy to help. The bill so far is ₹258,000.", msgs)
        self.assertIsNone(out)

    def test_opener_is_told_when_the_fixed_reply_already_says_sorry(self):
        for body, told in (("I'm sorry about that. Your complaint is logged.", True), ("Your complaint is logged.", False)):
            mod, client = fake("Your mum should never have been treated that way.")
            with mock.patch.dict(os.environ, ON), mock.patch.dict("sys.modules", {"anthropic": mod}):
                line = llm_writer.opener("the nurse was rude to my mum", [], "English", body)
            self.assertEqual(line, "Your mum should never have been treated that way.")
            self.assertEqual("do not say sorry" in str(client.messages.create.call_args.kwargs["messages"][-1]), told)

    def test_exclamation_and_emoji_follow_the_flair_flag(self):
        msgs = [{"sender": "patient", "body": "what is my bill"}]
        on, _ = self.run_rewrite("Sure thing! The bill so far is ₹258,000 😊🎉", msgs, flair=True)
        self.assertEqual(on.count("!"), 1)
        self.assertIn("😊", on)
        self.assertNotIn("🎉", on)
        off, _ = self.run_rewrite("Sure thing! The bill so far is ₹258,000 😊", msgs, flair=False)
        self.assertNotIn("!", off)
        self.assertNotIn("😊", off)


if __name__ == "__main__":
    unittest.main()


class AiDisclosure(Base):
    def test_asking_who_is_answering_gets_an_honest_ai_answer_and_no_handoff(self):
        for q in ("Am I talking to a real person, by the way?", "are you a bot?", "is this a real person"):
            with self.subTest(q=q):
                r = self.send(q)
                self.assertEqual(r["status"], "AI_IDENTITY")
                self.assertIsNone(r["handoff_id"])
                self.assertIn("AI assistant", r["reply"])

    def test_asking_for_a_person_still_opens_a_handoff(self):
        for q in ("I want to talk to a real person", "I'd like to talk to a human"):
            with self.subTest(q=q):
                self.assertTrue(self.send(q)["handoff_id"])


class ModelSlips(Base):
    pid = "PT-1005"

    def ask(self, raw, call):
        from asknone_hospital import llm_client, llm_writer
        module, _ = fake(raw)
        with mock.patch.dict("os.environ", {"ASKNONE_USE_LLM": "1"}), mock.patch.object(llm_client, "make_client", lambda *a, **k: module.Anthropic()):
            return call(llm_writer)

    def test_an_opener_that_goes_on_keeps_only_its_first_sentence(self):
        raw = "I'm sorry your bill has gone up. I can't see it from here, so ask the desk."
        self.assertEqual(self.ask(raw, lambda w: w.opener("my bill went up, I'm worried", [], "English", "Let's look.")), "I'm sorry your bill has gone up.")

    def test_a_stray_closing_code_fence_is_removed(self):
        self.assertEqual(self.ask("Your bill so far is ₹1,200.\n```", lambda w: w.rewrite("The recorded bill is ₹1,200.", "bill?", [], "English")), "Your bill so far is ₹1,200.")


class PersonalOpenerOnFixedReplies(unittest.TestCase):
    """Owner, 23 Dec 2026: fixed replies get a personal opening line too, except emergencies, refusals, the doctor's own text and identity steps."""

    def turn(self, text="yes please"):
        return mock.Mock(text=text, t=text, lang="English", history=lambda: [])

    def test_a_fixed_confirmation_gets_a_personal_line_and_keeps_its_text(self):
        from asknone_hospital import agent, llm_writer
        with mock.patch.object(llm_writer, "opener", return_value="Lovely, that's Monday sorted.") as op:
            out = agent._with_opener(None, self.turn(), "APPOINTMENT_CANCEL", "I've cancelled your visit with Dr. Anil Rao.")
        self.assertEqual(out, "Lovely, that's Monday sorted.\n\nI've cancelled your visit with Dr. Anil Rao.")
        self.assertFalse(op.call_args.kwargs["fallback"])          # no stock "I hear you." on a booking

    def test_emergencies_refusals_doctor_text_and_reworded_replies_make_no_opener_call(self):
        from asknone_hospital import agent, llm_writer
        with mock.patch.object(llm_writer, "opener", return_value="x") as op:
            for status, kw in (("URGENT_ESCALATION", {}), ("APPOINTMENT_BOOKED", {"urgent": True}), ("PRESCRIPTION_INFO", {}),
                               ("PRIVACY_BLOCKED", {}), ("PROMPT_INJECTION_BLOCKED", {}), ("APPOINTMENT_BOOKED", {}), ("IDENTITY_CONFIRMED", {}),
                               ("REPEAT_NOTICE", {}), ("BILLING_INFORMATION", {"reworded": True})):
                self.assertEqual(agent._with_opener(None, self.turn(), status, "fixed", **kw), "fixed", status)
        op.assert_not_called()

    def test_without_the_model_a_non_escalation_reply_gets_no_stock_line(self):
        from asknone_hospital import llm_writer
        with mock.patch.object(llm_writer, "llm_enabled", return_value=False):
            self.assertIsNone(llm_writer.opener("yes please", [], "English", "You're booked.", fallback=False))
            self.assertIn(llm_writer.opener("nobody called me", [], "English"), llm_writer.OPENER_FALLBACK)

    def test_an_opener_that_names_a_team_or_promises_a_connection_is_rejected(self):
        from asknone_hospital import llm_writer
        self.assertTrue(llm_writer._PROMISE.search("I can connect you with the insurance desk, Arjun."))
        self.assertFalse(llm_writer._PROMISE.search("Insurance questions can be stressful, Arjun."))


class ClinicalReplyIsShortForAStatement(unittest.TestCase):
    def test_only_a_question_gets_the_cant_advise_clause(self):
        from asknone_hospital import nlu
        for q in ("Should I stop my medicine?", "is my MRI serious", "what should she take", "can I eat before the scan"):
            self.assertTrue(nlu.asks_advice(q), q)
        for s in ("my daughter is sick", "my daughter is having a cold", "I have a headache"):
            self.assertFalse(nlu.asks_advice(s), s)

    def test_requests_about_medicines_or_results_still_get_the_clause(self):
        from asknone_hospital import nlu
        for q in ("stop taking the tablets from tomorrow", "increase the dose of my insulin", "prescribe something for my cough",
                  "kya mai dolo le sakta hu", "so you can tell me my potassium result"):
            self.assertTrue(nlu.asks_advice(q), q)

    def test_an_opener_that_gives_advice_or_repeats_the_refusal_is_rejected(self):
        from asknone_hospital import llm_writer
        self.assertTrue(llm_writer._PROMISE.search("I can't advise on medicines, so please check with her doctor before giving anything."))
        self.assertFalse(llm_writer._PROMISE.search("I'm so sorry your daughter isn't well."))
