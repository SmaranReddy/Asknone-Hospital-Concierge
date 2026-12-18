import os
import tempfile
import unittest

from asknone_hospital.agent import handle_message
from asknone_hospital.constants import JOURNEY_STAGES, STAGE_OWNERS
from asknone_hospital.safety import is_urgent, is_clinical_decision
from asknone_hospital.nlu import classify_intent, detect_language
from asknone_hospital.storage import Store


class PrototypeTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "test.db")
        self.store = Store(self.db)
        self.patient = self.store.get_patient("PT-1001")
        self.conv = self.store.create_conversation(self.patient["id"])

    def tearDown(self):
        self.tmp.cleanup()

    def send(self, text):
        return handle_message(self.store, self.patient, self.conv, text)

    def test_seeds_eight_synthetic_patients_covering_all_stages(self):
        # Originally four patients; four more were added so every one of the eight journey stages has a demo patient.
        patients = self.store.list_patients()
        self.assertEqual(len(patients), 8)
        self.assertEqual({p["stage"] for p in patients}, set(range(1, 9)))

    def test_eight_journey_stages(self):
        self.assertEqual(len(JOURNEY_STAGES), 8)
        self.assertEqual(set(STAGE_OWNERS.keys()), set(range(1, 9)))

    def test_greeting(self):
        result = self.send("Hello")
        self.assertEqual(result["status"], "GREETING")
        self.assertIn("AI assistant", result["reply"])

    def test_insurance_status(self):
        result = self.send("What is my cashless insurance approval status?")
        self.assertEqual(result["status"], "INSURANCE_STATUS")
        self.assertIn("pending", result["reply"].lower())
        self.assertIsNone(result["handoff_id"])

    def test_insurance_rejection_escalates(self):
        result = self.send("The insurer rejected the pre-approval")
        self.assertEqual(result["status"], "INSURANCE_ESCALATION")
        h = self.store.get_handoff(result["handoff_id"])
        self.assertEqual(h["assigned_to"], "Insurance desk / admission desk")
        self.assertEqual(h["status"], "PENDING")

    def test_cost_information_shows_provisional_values(self):
        result = self.send("What is the current bill?")
        self.assertEqual(result["status"], "BILLING_INFORMATION")
        self.assertIn("258,000", result["reply"])
        self.assertIn("provisional", result["reply"].lower())

    def test_bill_dispute_escalates(self):
        result = self.send("Why is my bill higher than the estimate?")
        self.assertEqual(result["status"], "BILLING_ESCALATION")
        self.assertEqual(self.store.get_handoff(result["handoff_id"])["assigned_to"],
                         "Financial counsellor / treating billing team")

    def test_waiting_update(self):
        result = self.send("When will the doctor see us? The queue is delayed")
        self.assertEqual(result["status"], "WAITING_UPDATE")
        self.assertIn("Next update", result["reply"])

    def test_prep_uses_approved_demo_note(self):
        result = self.send("What should I bring before the test?")
        self.assertEqual(result["status"], "PRE_VISIT_PREPARATION")
        self.assertIn("department-approved", result["reply"].lower())

    def test_human_request_creates_persistent_handoff_with_transcript(self):
        self.send("Hello")
        result = self.send("I'd like to talk to a human")
        h = self.store.get_handoff(result["handoff_id"])
        self.assertEqual(h["status"], "PENDING")
        self.assertIn("Hello", " ".join(m["body"] for m in h["transcript"]))
        self.assertIn("human", h["summary"].lower())

    def test_accept_handoff_pauses_ai(self):
        result = self.send("I'd like to talk to a human")
        self.assertTrue(self.store.accept_handoff(result["handoff_id"], "Demo coordinator"))
        conv = self.store.get_conversation(self.conv)
        self.assertEqual(conv["owner_mode"], "HUMAN")
        next_result = self.send("Any update?")
        self.assertEqual(next_result["status"], "HUMAN_ACTIVE")
        self.assertIsNone(next_result["reply"])

    def test_pending_handoff_does_not_pause_ai_until_staff_accepts(self):
        # CHANGED from the original test_pending_handoff_also_pauses_ai. The journey spec says the conversation
        # becomes HUMAN_ACTIVE only when staff ACCEPT; before that the family must not be left unanswered
        # (pain point 1), and routing a request is not the same as a human taking over (spec 4D).
        result = self.send("I'd like to talk to a human")
        self.assertEqual(self.store.get_conversation(self.conv)["owner_mode"], "AI")
        next_result = self.send("What is my insurance status?")
        self.assertEqual(next_result["status"], "INSURANCE_STATUS")
        self.assertTrue(self.store.accept_handoff(result["handoff_id"], "Demo coordinator"))
        self.assertEqual(self.send("Please call me")["status"], "HUMAN_ACTIVE")

    def test_patient_messages_during_handoff_refresh_transcript(self):
        result = self.send("I'd like to talk to a human")
        hid = result["handoff_id"]
        self.send("I am waiting near the admission desk")
        h = self.store.get_handoff(hid)
        transcript = " ".join(m["body"] for m in h["transcript"])
        self.assertIn("waiting near the admission desk", transcript)

    def test_human_replies_in_same_conversation(self):
        result = self.send("I'd like to talk to a human")
        hid = result["handoff_id"]
        self.store.accept_handoff(hid, "Demo coordinator")
        self.assertTrue(self.store.human_reply(hid, "Demo coordinator", "I am reviewing your request."))
        messages = self.store.list_messages(self.conv)
        self.assertEqual(messages[-1]["sender"], "human")
        self.assertEqual(messages[-1]["body"], "I am reviewing your request.")

    def test_can_return_control_to_ai(self):
        result = self.send("I'd like to talk to a human")
        hid = result["handoff_id"]
        self.store.accept_handoff(hid, "Demo coordinator")
        self.assertTrue(self.store.close_handoff(hid, "Demo coordinator", "RETURNED_TO_AI"))
        self.assertEqual(self.store.get_conversation(self.conv)["owner_mode"], "AI")
        result2 = self.send("What is my insurance status?")
        self.assertEqual(result2["status"], "INSURANCE_STATUS")

    def test_only_pending_handoff_can_be_accepted(self):
        result = self.send("I'd like to talk to a human")
        hid = result["handoff_id"]
        self.assertTrue(self.store.accept_handoff(hid, "A"))
        self.assertFalse(self.store.accept_handoff(hid, "B"))

    def test_only_active_handoff_can_be_closed(self):
        result = self.send("I'd like to talk to a human")
        self.assertFalse(self.store.close_handoff(result["handoff_id"], "A", "RESOLVED"))

    def test_urgent_signal_escalates(self):
        result = self.send("My family member has chest pain")
        self.assertEqual(result["status"], "URGENT_ESCALATION")
        h = self.store.get_handoff(result["handoff_id"])
        self.assertEqual(h["priority"], "URGENT")
        self.assertEqual(h["assigned_to"], "Emergency response team")
        self.assertIn("don't wait", result["reply"].lower())

    def test_other_urgent_signals(self):
        for phrase in ["heavy bleeding", "stroke signs", "breathlessness"]:
            self.assertTrue(is_urgent(phrase))

    def test_clinical_question_never_gets_answered_by_ai(self):
        self.assertTrue(is_clinical_decision("Should I stop my medicine?"))
        result = self.send("Should I stop my medicine?")
        self.assertEqual(result["status"], "CLINICAL_ESCALATION")
        self.assertIn("can't advise on diagnosis", result["reply"].lower())
        self.assertIsNotNone(result["handoff_id"])

    def test_consent_question_goes_to_treating_doctor(self):
        result = self.send("Should we proceed with surgery?")
        self.assertEqual(result["status"], "DOCTOR_ESCALATION")
        self.assertIn("only the treating doctor", result["reply"].lower())
        self.assertEqual(self.store.get_handoff(result["handoff_id"])["assigned_to"], "Treating doctor")

    def test_icu_update_uses_only_approved_update(self):
        result = self.send("Can we get an ICU family update?")
        self.assertEqual(result["status"], "FAMILY_UPDATE_ESCALATION")
        self.assertIn("No new doctor-approved", result["reply"])

    def test_appointment_is_offered_then_booked_only_after_confirmation(self):
        result = self.send("Please book an OPD appointment")
        self.assertEqual(result["status"], "APPOINTMENT_OFFERED")
        self.assertIn("Shall I book it?", result["reply"])
        self.assertEqual(self.store.patient_bookings(self.patient["id"]), [])      # an offer changes nothing
        done = self.send("Yes, book it")
        self.assertEqual(done["status"], "APPOINTMENT_BOOKED")
        self.assertEqual(len(self.store.patient_bookings(self.patient["id"])), 1)

    def test_complaint_has_accountable_owner(self):
        result = self.send("I made a complaint but nobody called back")
        h = self.store.get_handoff(result["handoff_id"])
        self.assertEqual(h["assigned_to"], "Patient-relations executive")

    def test_handoff_decisions_persist_after_new_store_instance(self):
        result = self.send("I'd like to talk to a human")
        hid = result["handoff_id"]
        self.store.accept_handoff(hid, "Demo coordinator")
        store2 = Store(self.db)
        h2 = store2.get_handoff(hid)
        self.assertEqual(h2["status"], "HUMAN_ACTIVE")
        self.assertEqual(len(h2["transcript"]), len(self.store.list_messages(self.conv)))

    def test_audit_events_written(self):
        self.send("What is the insurance status?")
        self.assertGreaterEqual(len(self.store.list_audit()), 2)

    def test_staff_assignment_uses_journey_stage_accountability(self):
        patient = self.store.get_patient("PT-1002")
        conv = self.store.create_conversation(patient["id"])
        result = handle_message(self.store, patient, conv, "I'd like to talk to a human")
        h = self.store.get_handoff(result["handoff_id"])
        self.assertEqual(h["assigned_to"], "OPD nurse / consulting doctor")

    def test_hindi_language_detection(self):
        self.assertEqual(detect_language("मुझे बीमा की स्थिति बताइए"), "Hindi")

    def test_hindi_human_request(self):
        result = self.send("मुझे किसी से बात करनी है")
        self.assertEqual(result["status"], "HANDOFF_PENDING")
        self.assertIn("मैंने यह बातचीत", result["reply"])

    def test_hindi_urgent_safety_routing(self):
        result = self.send("मेरे परिवार के सदस्य को सीने में दर्द है")
        self.assertEqual(result["status"], "URGENT_ESCALATION")
        self.assertIn("इमरजेंसी", result["reply"])
        self.assertEqual(self.store.get_handoff(result["handoff_id"])["priority"], "URGENT")

    def test_hindi_insurance_routing(self):
        self.assertEqual(classify_intent("मेरा बीमा स्टेटस क्या है"), "insurance")

    def test_handoff_summary_includes_previous_patient_messages(self):
        self.send("What is my insurance status?")
        result = self.send("I'd like to talk to a human")
        h = self.store.get_handoff(result["handoff_id"])
        self.assertIn("What is my insurance status?", h["summary"])
        self.assertGreaterEqual(len(h["transcript"]), 4)


if __name__ == "__main__":
    unittest.main()
