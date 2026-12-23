"""Scenarios A-G from the integration brief, run end to end through the agent and the store WITH the Claude layer switched on.

The model is the real anthropic SDK talking to a mock HTTP transport (see test_llm_wire.py), so every request the app would send
is built for real, but nothing leaves the machine. Synthetic patients only.
"""
import json
import os
import threading
from unittest import mock

import httpx

from asknone_hospital import llm_client
from asknone_hospital.agent import handle_message
from asknone_hospital.storage import Store
from tests.helpers import Base
from tests.test_llm_wire import Wire, message


def friendly_model(body):
    """A well-behaved model: rewords drafts by echoing them, returns no label/rewrite for JSON tasks."""
    if body["model"] == llm_client.DEFAULT_FAST_MODEL:
        return message("{}")
    user = body["messages"][-1]["content"]
    text = user if isinstance(user, str) else user[0]["text"]
    draft = text.split("DRAFT (the only facts you may use):\n", 1)[-1].split("\n\nAFTER YOUR REPLY", 1)[0]
    return message(draft, model=llm_client.DEFAULT_MODEL)


class Scenarios(Base):
    def setUp(self):
        super().setUp()
        llm_client.reset_status()
        self.wire = Wire(friendly_model)
        for p in (mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "1"}), mock.patch.object(llm_client, "make_client", self.wire.client)):
            p.start()
            self.addCleanup(p.stop)

    def senders(self):
        return [m["sender"] for m in self.store.list_messages(self.conv)]

    def owner(self):
        return self.store.get_conversation(self.conv)["owner_mode"]

    def test_A_normal_conversation_keeps_context(self):
        r1 = self.send("What is my insurance status?")
        r2 = self.send("and what about my bill?")
        self.assertTrue(r1["reply"] and r2["reply"])
        self.assertEqual(self.senders(), ["patient", "assistant", "patient", "assistant"])
        self.assertTrue(self.wire.requests, "the model was really called")
        self.assertGreaterEqual(llm_client.status()["ok"], 1)

    def test_B_handoff_reaches_staff_with_context_and_AI_pauses_only_on_accept(self):
        self.send("What is my insurance status?")
        r = self.send("I want to talk to a person")
        hid = r["handoff_id"]
        h = self.store.get_handoff(hid)
        self.assertEqual(h["status"], "PENDING")
        self.assertEqual(self.owner(), "AI")                                   # creating never pauses the AI
        self.assertIn("insurance status", json.dumps(h["transcript"]).lower())   # full transcript travels with the issue
        self.assertTrue(h["summary"])
        self.assertTrue(self.store.accept_handoff(hid, "Asha (demo)"))
        self.assertEqual(self.owner(), "HUMAN")
        before = len(self.wire.requests)
        out = self.send("Hello? Any news?")
        self.assertIsNone(out["reply"])
        self.assertEqual(out["status"], "HUMAN_ACTIVE")
        self.assertFalse([r for r in self.wire.requests[before:] if r["body"]["model"] == llm_client.DEFAULT_MODEL])  # no AI wording
        self.assertTrue(self.store.human_reply(hid, "Asha (demo)", "I am checking with the insurance desk."))
        self.assertEqual(self.senders()[-1], "human")

    def test_C_resolution_is_confirmed_by_the_family_and_history_is_kept(self):
        hid = self.send("I want to talk to a person")["handoff_id"]
        self.store.accept_handoff(hid, "Asha (demo)")
        self.assertTrue(self.store.resolve_handoff(hid, "Asha (demo)", "Explained the bill."))
        self.assertEqual(self.store.get_handoff(hid)["status"], "RESOLVED")
        out = self.send("yes")
        self.assertEqual(out["status"], "RESOLUTION_CONFIRMED")
        self.assertIsNotNone(self.store.get_handoff(hid)["confirmed_at"])
        self.assertGreaterEqual(len(self.store.list_messages(self.conv)), 4)

    def test_C2_family_says_no_and_the_issue_reopens(self):
        hid = self.send("I want to talk to a person")["handoff_id"]
        self.store.accept_handoff(hid, "Asha (demo)")
        self.store.resolve_handoff(hid, "Asha (demo)", "done")
        self.assertEqual(self.send("no")["status"], "REQUEST_REOPENED")
        self.assertEqual(self.store.get_handoff(hid)["status"], "PENDING")

    def test_D_explicit_return_to_AI_keeps_issue_open_and_AI_resumes_with_context(self):
        self.send("What is my insurance status?")
        hid = self.send("I want to talk to a person")["handoff_id"]
        self.store.accept_handoff(hid, "Asha (demo)")
        self.assertFalse(self.store.return_to_ai(hid, "Somebody else", ""))     # only the owner can hand back
        self.assertEqual(self.owner(), "HUMAN")
        self.assertTrue(self.store.return_to_ai(hid, "Asha (demo)", "Back to you"))
        self.assertEqual(self.owner(), "AI")
        self.assertEqual(self.store.get_handoff(hid)["status"], "RETURNED_TO_AI")   # still open and owned
        out = self.send("What is my insurance status?")
        self.assertTrue(out["reply"])

    def test_E_emergency_while_AI_and_while_human_owns_never_changes_ownership(self):
        r = self.send("my mother has chest pain and can't breathe")
        self.assertEqual(r["status"], "URGENT_ESCALATION")
        self.assertIn("emergency", r["reply"].lower())
        self.assertEqual(self.owner(), "AI")
        hid = self.send("I want to talk to a person")["handoff_id"]
        self.store.accept_handoff(hid, "Asha (demo)")
        before = len(self.wire.requests)
        r = self.send("she collapsed and is unconscious")
        self.assertEqual(r["status"], "URGENT_ESCALATION")
        self.assertEqual(self.senders()[-1], "system")                          # instruction sent as a system message
        self.assertEqual(self.owner(), "HUMAN")                                 # staff still own the conversation
        self.assertEqual(self.store.get_handoff(hid)["accepted_by"], "Asha (demo)")
        self.assertEqual(len(self.wire.requests), before)                       # no model call for a danger sign

    def test_F_model_outage_mid_conversation_loses_nothing(self):
        self.send("What is my insurance status?")
        self.wire.responder = lambda b: httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "x"}})
        out = self.send("and my bill?")
        self.assertTrue(out["reply"])
        self.assertEqual(self.senders(), ["patient", "assistant", "patient", "assistant"])
        self.assertGreater(llm_client.status()["failed"], 0)
        self.assertIn("overloaded", llm_client.status()["last_error"].lower() + "529")

    def test_G_two_staff_accept_at_once_and_repeated_requests_do_not_duplicate(self):
        hid = self.send("I want to talk to a person")["handoff_id"]
        again = self.send("I want to talk to a person")
        open_ = [h for h in self.store.list_handoffs(patient_id=self.pid) if h["status"] in ("PENDING", "HUMAN_ACTIVE")]
        self.assertEqual(len(open_), 1, "same request twice opens one issue")
        self.assertIn(again["handoff_id"], (hid, None))
        results = []
        def worker(name):
            results.append((name, Store(self.db).accept_handoff(hid, name)))
        ts = [threading.Thread(target=worker, args=(f"staff{i} (demo)",)) for i in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        winners = [n for n, ok in results if ok]
        self.assertEqual(len(winners), 1)
        self.assertEqual(self.store.get_handoff(hid)["accepted_by"], winners[0])
        loser = next(n for n, ok in results if not ok)
        self.assertFalse(self.store.human_reply(hid, loser, "I'll take it"))     # only the owner can reply

    def test_persistence_after_restart(self):
        hid = self.send("I want to talk to a person")["handoff_id"]
        self.store.accept_handoff(hid, "Asha (demo)")
        reopened = Store(self.db)                                              # a fresh process opening the same file
        self.assertEqual(reopened.get_handoff(hid)["status"], "HUMAN_ACTIVE")
        self.assertEqual(reopened.get_conversation(self.conv)["owner_mode"], "HUMAN")
        self.assertEqual(len(reopened.list_messages(self.conv)), len(self.store.list_messages(self.conv)))

    def test_unverified_family_member_gets_no_record_data_even_with_the_model_on(self):
        out = handle_message(self.store, self.store.get_patient(self.pid), self.conv, "What is the bill?", role="family",
                             speaker_name="Somebody Else")
        self.assertNotIn("258,000", out["reply"])
        sent = json.dumps([r["body"] for r in self.wire.requests])
        self.assertNotIn("258,000", sent)                                      # record figures never reach the model for them

    # ---- browser refresh / reconnection: a reload is a new session that asks storage which conversation to show
    def reload(self):
        return self.store.conversation_to_open(self.pid)

    def test_refresh_keeps_the_patient_with_the_staff_member_who_owns_the_issue(self):
        hid = self.send("I want to talk to a person")["handoff_id"]
        self.assertNotEqual(self.reload(), self.conv)                               # PENDING: a new session starts fresh (owner, 23 Dec 2026)
        self.store.accept_handoff(hid, "Asha (demo)")
        self.store.human_reply(hid, "Asha (demo)", "Checking with billing now.")
        self.assertEqual(self.reload(), self.conv)                                  # HUMAN_ACTIVE: same thread, staff reply visible
        self.assertIn("Checking with billing now.", [m["body"] for m in self.store.list_messages(self.reload())])
        before = len(self.wire.requests)
        out = handle_message(self.store, self.store.get_patient(self.pid), self.reload(), "What is my insurance status?")
        self.assertIsNone(out["reply"])                                             # AI stays silent after the refresh
        self.assertFalse([r for r in self.wire.requests[before:] if r["body"]["model"] == llm_client.DEFAULT_MODEL])
        self.store.resolve_handoff(hid, "Asha (demo)", "done")
        self.assertNotEqual(self.reload(), self.conv)                               # staff left the chat: a new session starts fresh
        out = handle_message(self.store, self.store.get_patient(self.pid), self.conv, "yes")
        self.assertEqual(out["status"], "RESOLUTION_CONFIRMED")                     # the loop still closes in its own thread ("continue previous")

    def test_refresh_of_an_idle_thread_still_opens_a_fresh_chat(self):
        self.send("What is my insurance status?")                                   # no open request
        fresh = self.reload()
        self.assertNotEqual(fresh, self.conv)
        self.assertEqual(self.store.list_messages(fresh), [])

