"""Reopening the chat starts fresh unless the thread holds a live request; stored history is kept for staff. Synthetic data only."""
from tests.helpers import Base


class Reopen(Base):
    pid = "PT-1001"

    def test_reopening_gives_a_fresh_empty_conversation(self):
        self.send("What is my insurance status?")
        new = self.store.conversation_to_open(self.pid)
        self.assertNotEqual(new, self.conv)
        self.assertEqual(self.store.list_messages(new), [])

    def test_old_messages_are_still_stored_for_staff_and_audit(self):
        self.send("What is my insurance status?")
        self.store.conversation_to_open(self.pid)
        self.assertTrue(self.store.list_messages(self.conv))

    def test_reload_does_not_pile_up_empty_conversations(self):
        self.send("What is my insurance status?")
        a = self.store.conversation_to_open(self.pid)
        self.assertEqual(self.store.conversation_to_open(self.pid), a)

    def test_open_request_reopens_its_thread(self):
        # Changed during integration (ADR-004): staff accept and reply in the thread that holds the request, so a fresh chat would
        # hide their reply and let the AI answer while a person owns the issue. Idle threads still open fresh (tests above).
        r = self.send("I'd like to talk to a human")
        self.assertTrue(r["handoff_id"])
        self.assertEqual(self.store.conversation_to_open(self.pid), self.conv)
        self.store.accept_handoff(r["handoff_id"], "Asha (demo)")
        self.store.resolve_handoff(r["handoff_id"], "Asha (demo)", "done")
        self.assertEqual(self.store.conversation_to_open(self.pid), self.conv)      # still awaiting the family's "yes"
        self.send("yes")
        fresh = self.store.conversation_to_open(self.pid)
        self.assertNotEqual(fresh, self.conv)                                     # loop closed: back to a fresh chat
        self.assertEqual(self.store.previous_conversation(self.pid, fresh)["id"], self.conv)

    def test_new_conversation_keeps_the_topic_and_slots_but_not_the_messages(self):
        self.send("I'd like to book a cardiology appointment")
        old_ctx = self.store.get_conversation(self.conv)["context"]
        self.assertEqual(old_ctx.get("topic"), "booking")
        fresh = self.store.conversation_to_open(self.pid)
        ctx = self.store.get_conversation(fresh)["context"]
        self.assertEqual(ctx.get("topic"), "booking")
        self.assertEqual(ctx.get("specialty"), old_ctx.get("specialty"))
        self.assertEqual(self.store.list_messages(fresh), [])

    def test_transient_flags_are_not_carried_over(self):
        self.send("What is my insurance status?")
        self.send("What is my insurance status?")                      # sets repeat_offer / answer_fp on the old conversation
        fresh = self.store.conversation_to_open(self.pid)
        ctx = self.store.get_conversation(fresh)["context"]
        for k in ("repeat_offer", "answer_fp", "awaiting_confirmation", "unknown_streak"):
            self.assertNotIn(k, ctx)

    def test_follow_up_in_the_fresh_conversation_uses_the_carried_context(self):
        self.send("I'd like to book a cardiology appointment")
        fresh = self.store.conversation_to_open(self.pid)
        from asknone_hospital.agent import handle_message
        r = handle_message(self.store, self.store.get_patient(self.pid), fresh, "Next week in the morning please")
        self.assertNotEqual(r["status"], "GENERAL_COORDINATION")       # understood as part of the booking
        cold = handle_message(self.store, self.store.get_patient(self.pid), self.store.create_conversation(self.pid),
                              "Next week in the morning please")
        self.assertEqual(cold["status"], "GENERAL_COORDINATION")       # without carried context the same words are not understood

    def test_fresh_conversation_is_never_shared_between_patients(self):
        self.send("What is my insurance status?")
        other = self.store.conversation_to_open("PT-1002")
        self.assertEqual(self.store.get_conversation(other)["patient_id"], "PT-1002")
