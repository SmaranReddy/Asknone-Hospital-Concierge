"""Visit, diagnostics, inpatient and discharge domains through the data ports (ADR-011).

The fixture hospital B serves visit as staff_entered and the other three as unavailable; the demo hospital serves all of them
from the synthetic prototype record (unchanged behaviour). Synthetic patients only; the model is never called.
"""
import json
import os
import tempfile
import unittest
from unittest import mock

from asknone_hospital import hospital_config as hc, ports
from asknone_hospital.agent import handle_message
from asknone_hospital.storage import Store

from tests.helpers import T0

HOSPITAL_B = os.path.join(os.path.dirname(__file__), "fixtures", "hospital_b", "manifest.json")
QUEUE_TEXT, MRI_TEXT = "Token 14", "MRI is scheduled"            # PT-1002's synthetic queue and diagnostics notes


class _World(unittest.TestCase):
    hospital = None

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "d.db"), hospital=hc.load(self.hospital) if self.hospital else None)

    def tearDown(self):
        self.tmp.cleanup()

    def send(self, pid, text):
        conv = self.store.create_conversation(pid)
        r = handle_message(self.store, self.store.get_patient(pid), conv, text, now=T0)
        return r, (self.store.get_handoff(r["handoff_id"]) if r["handoff_id"] else None)


class DemoHospitalUnchanged(_World):
    def test_queue_and_report_answers_still_come_from_the_synthetic_record(self):
        r, _ = self.send("PT-1002", "How long is the wait in the queue?")
        self.assertEqual(r["status"], "WAITING_UPDATE")
        self.assertIn(QUEUE_TEXT, r["reply"])
        r, _ = self.send("PT-1002", "When will my MRI report be ready?")
        self.assertIn(MRI_TEXT, r["reply"])


class HospitalB(_World):
    hospital = HOSPITAL_B

    def test_visit_questions_are_a_staff_task_for_the_front_office(self):
        r, h = self.send("PT-1002", "How long is the wait in the queue?")
        self.assertEqual(r["status"], "DATA_STAFF_TASK")
        self.assertEqual((h["handoff_type"], h["assigned_to"]), ("visit_information_request", "Front office"))
        self.assertNotIn(QUEUE_TEXT, r["reply"])

    def test_a_patient_reported_long_wait_still_escalates_when_the_queue_is_unavailable(self):
        r, h = self.send("PT-1002", "We have been waiting for 3 hours")
        self.assertEqual(h["handoff_type"], "delay_escalation")
        self.assertIn("not available to me", r["reply"])                   # not "no delay recorded"

    def test_report_questions_say_not_available_and_still_route(self):
        r, h = self.send("PT-1002", "Is my MRI report delayed?")
        self.assertEqual(h["handoff_type"], "report_delay")
        self.assertIn("not available to me", r["reply"])
        self.assertNotIn(MRI_TEXT, r["reply"])

    def test_bed_and_pharmacy_say_not_available(self):
        r, _ = self.send("PT-1001", "Is a bed available for admission?")
        self.assertNotIn("Ward 4B", r["reply"])
        self.assertIn("not available to me", r["reply"])
        r, h = self.send("PT-1008", "Can the pharmacy arrange my medicines and transport home?")
        self.assertEqual(h["handoff_type"], "pharmacy_transport")
        self.assertIn("Discharge status: not available to me", r["reply"])

    def test_demo_mode_mock_text_never_stands_in_for_an_unavailable_domain(self):
        with mock.patch.dict(os.environ, {"ASKNONE_DEMO": "1"}):
            r, _ = self.send("PT-1002", "How long is the wait in the queue?")
            self.assertEqual(r["status"], "DATA_STAFF_TASK")
            r, _ = self.send("PT-1002", "Is my MRI report ready?")
            self.assertNotIn(MRI_TEXT, r["reply"])

    def test_the_patient_scope_blanks_every_unavailable_domain(self):
        view = ports.governed_view(self.store.get_patient("PT-1002"), self.store.hospital, T0)
        for key in ("queue_note", "delay_minutes", "diagnostics_note"):
            self.assertNotIn(key, view["facts"])
        self.assertIsNone(view["appointment_status"])
        self.assertEqual({d: v["status"] for d, v in view["data_domains"].items()},
                         {"insurance": "unavailable", "billing": "staff_task", "visit": "staff_task", "diagnostics": "unavailable",
                          "inpatient": "unavailable", "discharge": "unavailable"})


class OldManifests(unittest.TestCase):
    def test_a_manifest_without_the_new_domains_is_refused_with_a_clear_reason(self):
        raw = json.loads(hc.DEFAULT_MANIFEST.read_text(encoding="utf-8"))
        for d in ("visit", "diagnostics", "inpatient", "discharge"):
            raw["data_domains"].pop(d)
        problems = hc.validate(raw)
        self.assertTrue(any("data_domains is missing" in p and "visit" in p for p in problems), problems)


if __name__ == "__main__":
    unittest.main()
