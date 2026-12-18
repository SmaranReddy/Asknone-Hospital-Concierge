"""Repeated question: say it was already answered, offer to repeat, never create duplicate side effects. Synthetic data only."""
from tests.helpers import Base

Q = "Is there an update from the doctor today?"


class Repeat(Base):
    pid = "PT-1001"

    def test_identical_repeat_gets_an_already_answered_notice(self):
        first = self.send(Q)
        self.assertNotEqual(first["status"], "REPEAT_NOTICE")
        second = self.send(Q)
        self.assertEqual(second["status"], "REPEAT_NOTICE")
        self.assertIn("already shared those details above", second["reply"])
        self.assertIn("repeat", second["reply"])
        self.assertNotIn("HN-", second["reply"])          # no new reference quoted

    def test_repeat_creates_no_second_request_and_no_duplicate_message_added(self):
        first = self.send(Q)
        before = len(self.store.list_handoffs(patient_id=self.pid))
        self.send(Q)
        self.assertEqual(len(self.store.list_handoffs(patient_id=self.pid)), before)
        h = self.store.get_handoff(first["handoff_id"]) if first.get("handoff_id") else None
        if h:
            self.assertEqual(h["latest_request"], Q)

    def test_saying_repeat_resends_the_original_answer_once(self):
        first = self.send(Q)
        self.send(Q)
        again = self.send("repeat")
        self.assertEqual(again["status"], "REPEAT_RESENT")
        self.assertEqual(again["reply"], first["reply"])
        # the offer is single-use: a bare "yes" afterwards is not treated as another repeat request
        self.assertNotEqual(self.send("yes")["status"], "REPEAT_RESENT")

    def test_a_different_message_clears_the_offer(self):
        self.send(Q)
        self.send(Q)
        self.send("What is my insurance status?")
        self.assertNotEqual(self.send("yes")["status"], "REPEAT_RESENT")

    def test_different_questions_are_not_treated_as_repeats(self):
        self.send(Q)
        self.assertNotEqual(self.send("What is my insurance status?")["status"], "REPEAT_NOTICE")

    def test_danger_signs_are_never_short_circuited(self):
        for _ in range(3):
            r = self.send("I have severe chest pain")
            self.assertEqual(r["status"], "URGENT_ESCALATION")

    def test_repeated_requests_for_a_person_and_greetings_still_run_normally(self):
        self.send("I'd like to talk to a human")
        self.assertNotEqual(self.send("I'd like to talk to a human")["status"], "REPEAT_NOTICE")
        self.send("hi")
        self.assertNotEqual(self.send("hi")["status"], "REPEAT_NOTICE")

    def test_hindi_notice_exists(self):
        self.send("मेरा बीमा स्टेटस क्या है")
        r = self.send("मेरा बीमा स्टेटस क्या है")
        self.assertEqual(r["status"], "REPEAT_NOTICE")
        self.assertIn("दोबारा", r["reply"])

    def test_same_question_after_the_record_changes_gets_a_fresh_answer(self):
        self.send("What is my insurance status?")
        with self.store.connect() as con:      # simulate the insurer updating the record between the two questions
            con.execute("UPDATE patients SET insurance_status=? WHERE id=?", ("Cashless approved (changed)", self.pid))
        again = self.send("What is my insurance status?")
        self.assertNotEqual(again["status"], "REPEAT_NOTICE")
        self.assertIn("changed", again["reply"])
