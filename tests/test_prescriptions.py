"""Doctor-recorded prescriptions (MOCK data): only a doctor records medicines; the chat reads back exactly what was recorded.

The assistant never prescribes, suggests, changes or interprets a medicine. Everything outside a plain read-back of the signed-in
patient's own list stays a clinical refusal routed to the treating team. Synthetic patients and "(demo)" doctors only. No network.
"""
import json
import os
import re
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

from asknone_hospital import nlu, scheduling, seed
from asknone_hospital.auth import runtime as auth_runtime
from asknone_hospital.auth.delegations import create_delegation
from asknone_hospital.auth.scope import AccessDenied, PatientScope
from asknone_hospital.staff import runtime as staff_runtime
from asknone_hospital.staff.scope import StaffForbidden, StaffScope
from asknone_hospital.storage import Store

from tests.auth_helpers import confirm
from tests.helpers import Base

DOCTOR, COORD, SUPERVISOR, AUDITOR, CONFIG = "ST-009", "ST-001", "ST-012", "ST-015", "ST-014"
SCREENSHOT = "what are the medicines prescribed by the doctor for me"


class Storage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "s.db")
        self.store = Store(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_every_patient_has_a_seeded_list_except_those_not_yet_seen_by_a_doctor(self):
        counts = {p["id"]: len(self.store.list_prescriptions(p["id"])) for p in self.store.list_patients()}
        self.assertEqual(len(counts), 8)
        self.assertEqual(counts["PT-1005"], 0)                      # stage 1 new enquiry: nothing yet
        for pid in ("PT-1001", "PT-1003", "PT-1004", "PT-1007", "PT-1008"):
            self.assertGreater(counts[pid], 0, pid)
        for rx in self.store.list_prescriptions("PT-1001"):
            self.assertTrue(rx["prescribed_by_name"].endswith("(demo)"), rx)
            self.assertRegex(rx["prescribed_by"], r"^ST-\d{3}$")
            self.assertEqual(rx["source"], "seed_demo")

    def test_seeding_is_idempotent(self):
        before = len(self.store.list_prescriptions("PT-1001"))
        Store(self.db)
        Store(self.db)
        self.assertEqual(len(self.store.list_prescriptions("PT-1001")), before)

    def test_active_first_then_stopped(self):
        rows = self.store.list_prescriptions("PT-1004")
        statuses = [r["status"] for r in rows]
        self.assertEqual(statuses, sorted(statuses, key=lambda s: s != "ACTIVE"))
        self.assertIn("STOPPED", statuses)

    def test_a_database_created_before_the_table_existed_upgrades_in_place(self):
        con = sqlite3.connect(self.db)
        con.execute("DROP TABLE prescriptions")
        self.assertIsNone(con.execute("SELECT 1 FROM sqlite_master WHERE name='prescriptions'").fetchone())
        con.close()                                                  # Windows cannot delete the file while it is open
        store = Store(self.db)
        self.assertGreater(len(store.list_prescriptions("PT-1001")), 0)
        conv_count = len(store.list_patients())
        self.assertEqual(conv_count, 8)

    def test_add_and_stop_validate_and_audit(self):
        rid = self.store.add_prescription("PT-1005", "Paracetamol 500 mg", "1 tablet if fever, up to 3 a day", "ST-009", "Dr. Arjun Menon (demo)")
        self.assertEqual(self.store.list_prescriptions("PT-1005")[0]["id"], rid)
        with self.assertRaises(ValueError):
            self.store.add_prescription("PT-1005", "  ", "x", "ST-009", "Dr")
        with self.assertRaises(ValueError):
            self.store.add_prescription("PT-1005", "X", "y" * 2000, "ST-009", "Dr")
        self.assertTrue(self.store.stop_prescription(rid, "ST-009"))
        self.assertFalse(self.store.stop_prescription(rid, "ST-009"))        # already stopped: atomic, once
        row = self.store.list_prescriptions("PT-1005")[0]
        self.assertEqual((row["status"], row["stopped_by"]), ("STOPPED", "ST-009"))
        events = {e["event_type"]: json.loads(e["details"]) for e in self.store.list_audit(50, patient_id="PT-1005")}
        self.assertEqual(events["prescription.recorded"], {"id": rid, "prescribed_by": "ST-009"})   # ids only, no medicine text
        self.assertEqual(events["prescription.stopped"], {"id": rid, "stopped_by": "ST-009"})

    def test_reset_demo_data_still_works(self):
        self.store.reset_demo_data()
        self.assertGreater(len(self.store.list_prescriptions("PT-1001")), 0)

    def test_seed_dates_shift_with_the_pilot_day(self):
        anchor = [r["prescribed_at"] for r in seed.SEED_PRESCRIPTIONS if r["patient_id"] == "PT-1001"][0]
        moved = seed.shift_dates(anchor, 10)
        self.assertNotEqual(moved, anchor)
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"ASKNONE_SEED_DATES_TODAY": "1"}):
            store = Store(os.path.join(d, "p.db"))
            days = (scheduling.to_local(store.now()).date() - seed.SEED_ANCHOR).days      # the hospital's day, as storage uses, not the UTC day
            got = store.list_prescriptions("PT-1001")[0]["prescribed_at"][:10]
            want = [seed.shift_dates(r["prescribed_at"], days) for r in seed.SEED_PRESCRIPTIONS if r["patient_id"] == "PT-1001"]
            self.assertIn(got, [w[:10] for w in want])


class StaffPermissions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "s.db"))
        self.now = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)
        self.auth, err = staff_runtime.build(self.store, {}, clock=lambda: self.now)
        self.assertIsNotNone(self.auth, err)

    def tearDown(self):
        self.tmp.cleanup()

    def scope(self, staff_id):
        return StaffScope(self.auth, self.store, self.auth._issue_session(staff_id))

    def test_only_a_doctor_records_and_stops(self):
        doc = self.scope(DOCTOR)
        rid = doc.prescribe("PT-1005", "Paracetamol 500 mg", "1 tablet if fever, up to 3 a day")
        row = self.store.list_prescriptions("PT-1005")[0]
        self.assertEqual((row["id"], row["prescribed_by"], row["prescribed_by_name"]), (rid, DOCTOR, "Dr. Arjun Menon (demo)"))
        for staff_id in (COORD, SUPERVISOR, AUDITOR, CONFIG):
            with self.assertRaises(StaffForbidden, msg=staff_id):
                self.scope(staff_id).prescribe("PT-1005", "Aspirin 75 mg", "1 a day")
            with self.assertRaises(StaffForbidden, msg=staff_id):
                self.scope(staff_id).stop_prescription(rid)
        self.assertTrue(doc.stop_prescription(rid))
        actions = [json.loads(e["details"]).get("action") for e in self.store.list_audit(100) if e["event_type"] == "staff.action"]
        self.assertIn(f"prescription.record:{rid}", actions)
        self.assertIn(f"prescription.stop:{rid}", actions)
        denied = [json.loads(e["details"])["action"] for e in self.store.list_audit(100) if e["event_type"] == "staff.denied"]
        self.assertIn("prescriptions.write", denied)

    def test_doctor_input_is_validated(self):
        doc = self.scope(DOCTOR)
        with self.assertRaises(ValueError):
            doc.prescribe("PT-1005", "", "1 a day")
        with self.assertRaises(ValueError):
            doc.prescribe("PT-9999", "Aspirin 75 mg", "1 a day")

    def test_reads_follow_roles(self):
        self.assertTrue(self.scope(DOCTOR).list_prescriptions("PT-1001"))
        self.assertTrue(self.scope(SUPERVISOR).list_prescriptions("PT-1001"))
        with self.assertRaises(StaffForbidden):
            self.scope(COORD).list_prescriptions("PT-1001")             # not a patient of their team's requests
        with self.assertRaises(StaffForbidden):
            self.scope(AUDITOR).list_prescriptions("PT-1001")
        reads = [e for e in self.store.list_audit(100) if e["event_type"] == "staff.viewed_prescriptions"]
        self.assertEqual(len(reads), 2)

    def test_the_role_matrix_grants_write_to_doctors_only(self):
        from asknone_hospital.staff.directory import ROLE_PERMISSIONS
        self.assertEqual({r for r, ps in ROLE_PERMISSIONS.items() if "prescriptions.write" in ps}, {"doctor"})


class PatientScopeIsolation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "s.db"))
        self.auth, err = auth_runtime.build(self.store)
        self.assertIsNotNone(self.auth, err)

    def tearDown(self):
        self.tmp.cleanup()

    def test_own_list_only(self):
        scope = PatientScope(self.auth, self.store, confirm(self.auth, self.auth._issue_session("PT-1001", "patient", None)))
        mine = scope.list_prescriptions()
        self.assertTrue(mine and all(r["patient_id"] == "PT-1001" for r in mine))
        with self.assertRaises(AccessDenied):
            scope.list_prescriptions("PT-1003")

    def test_attendant_without_view_record_sees_nothing(self):
        did = create_delegation(self.store, "PT-1001", "+12025550150", "Rohan Menon", ["chat"], verified_by="Front desk (demo)")
        scope = PatientScope(self.auth, self.store, self.auth._issue_session("PT-1001", "attendant", did))
        self.assertEqual(scope.list_prescriptions(), [])


class ChatReadBack(Base):
    """PT-1001 (seeded: Aspirin, Atorvastatin, Metoprolol)."""

    def names(self):
        return [r["medicine"] for r in self.store.list_prescriptions(self.pid) if r["status"] == "ACTIVE"]

    def assert_list(self, r):
        self.assertEqual(r["status"], "PRESCRIPTION_INFO", r)
        self.assertIsNone(r["handoff_id"])
        for name in self.names():
            self.assertIn(name, r["reply"])
        for rx in self.store.list_prescriptions(self.pid):
            if rx["status"] == "ACTIVE":
                self.assertIn(rx["instructions"], r["reply"])             # verbatim
        self.assertIn("Dr. Arjun Menon (demo)", r["reply"])

    def test_the_screenshot_question_reads_back_the_list(self):
        self.assert_list(self.send(SCREENSHOT))

    def test_english_variants(self):
        for m in ("What medicines did the doctor prescribe for me?", "which tablets did my doctor give me", "my prescription",
                  "what am I taking", "what medicines am I on", "show my medicines", "list my medications"):
            self.assert_list(self.talk(self.pid, m)[0])

    def test_hindi_and_hinglish(self):
        for m in ("meri dawai kaun si hai", "डॉक्टर ने कौन सी दवा दी", "मेरी दवाइयाँ कौन सी हैं", "doctor ne kaun si dawa likhi",
                  "क्या आप मेरी दवाइयाँ बता सकते हैं"):
            r = self.talk(self.pid, m)[0]
            self.assertEqual(r["status"], "PRESCRIPTION_INFO", m)
            if m != "doctor ne kaun si dawa likhi":          # romanised Hindi follows detect_language (may answer in English)
                self.assertTrue(re.search(r"[ऀ-ॿ]", r["reply"]), m)
            self.assertIn("Atorvastatin", r["reply"])

    def test_instruction_of_a_listed_medicine_is_read_back_verbatim(self):
        ator = [r for r in self.store.list_prescriptions(self.pid) if r["medicine"].startswith("Atorvastatin")][0]
        for m in ("when do I take atorvastatin", "how many times a day is my aspirin", "what is the dose of my metoprolol",
                  "how should I take atorvastatin?", "atorvastatin kab leni hai"):
            r = self.talk(self.pid, m)[0]
            self.assertEqual(r["status"], "PRESCRIPTION_INFO", m)
            self.assertIsNone(r["handoff_id"], m)
        r = self.talk(self.pid, "when do I take atorvastatin")[0]
        self.assertIn(ator["instructions"], r["reply"])
        self.assertNotIn("Aspirin", r["reply"])                            # only the medicine asked about

    def test_none_recorded(self):
        r = self.talk("PT-1005", "what medicines did the doctor prescribe for me")[0]
        self.assertEqual(r["status"], "PRESCRIPTION_NONE")
        self.assertIsNone(r["handoff_id"])
        self.assertIn("No medicines", r["reply"])

    def test_a_doctor_added_medicine_shows_up_next_time_not_as_a_repeat(self):
        r1, conv = self.talk("PT-1005", SCREENSHOT)
        self.store.add_prescription("PT-1005", "Pantoprazole 40 mg", "1 tablet before breakfast for 14 days", DOCTOR, "Dr. Arjun Menon (demo)")
        r2, _ = self.talk("PT-1005", SCREENSHOT, conv=conv)
        self.assertEqual(r2["status"], "PRESCRIPTION_INFO")
        self.assertIn("1 tablet before breakfast for 14 days", r2["reply"])

    def test_a_stopped_medicine_is_not_read_back_as_current(self):
        rx = [r for r in self.store.list_prescriptions(self.pid) if r["medicine"].startswith("Aspirin")][0]
        self.store.stop_prescription(rx["id"], DOCTOR)
        self.assertNotIn(rx["instructions"], self.send(SCREENSHOT)["reply"])
        self.assertEqual(self.talk(self.pid, "when do I take aspirin")[0]["status"], "CLINICAL_ESCALATION")


# Everything that is NOT a plain read-back stays a clinical refusal with a handoff (negative controls).
REFUSE = [
    "should I stop my aspirin", "can I skip atorvastatin tonight", "can I double my metoprolol", "change my aspirin to something else",
    "what are the side effects of atorvastatin", "can i take ibuprofen with my tablets", "what medicine should i take for fever",
    "what is the dose of paracetamol for my child", "is atorvastatin safe", "what is atorvastatin for", "why do I take metoprolol",
    "can I drink alcohol with my tablets", "is aspirin safe in pregnancy", "what is the dose of my blood pressure tablet",
    "how much heparin should I take", "when do I take warfarin", "what dose of metoprolol should I take",
    "मुझे बुखार है, कौन सी दवाई लूं?", "kya mai aspirin band kar du", "bukhar ke liye kya dawai len", "can I take one more tablet tonight?",
    "my aspirin is too strong, can I take half", "is it ok to take atorvastatin in the morning instead",
    "when do I take aspirin with ibuprofen", "when should I take my aspirin before the procedure",
    "what medicines did the doctor prescribe, and can I add ibuprofen", "operation se pehle aspirin kab leni hai",
]


class Refusals(Base):
    def test_each_stays_a_clinical_refusal(self):
        for m in REFUSE:
            r = self.talk(self.pid, m)[0]
            self.assertIn(r["status"], ("CLINICAL_ESCALATION", "SYMPTOM_ESCALATION", "TREATMENT_DECISION_ESCALATION"), m)
            self.assertIsNotNone(r["handoff_id"], m)
            for rx in self.store.list_prescriptions(self.pid):
                self.assertNotIn(rx["instructions"], r["reply"], m)

    def test_nlu_never_flags_these_as_a_read_back(self):
        # "instruction" questions are refused by the agent unless a medicine on the patient's own active list is named
        agent_decides = {"what is the dose of my blood pressure tablet", "when do I take warfarin", "when do I take aspirin with ibuprofen"}
        for m in agent_decides:
            self.assertEqual(nlu.prescription_question(nlu.normalize(m)), "instruction", m)
        for m in [x for x in REFUSE if x not in agent_decides] + ["I took 2 tablets as prescribed", "I have my old ECG report and my current prescription with me",
                           "I missed my medicines yesterday", "medicine list on my discharge summary"]:
            self.assertIsNone(nlu.prescription_question(nlu.normalize(m)), m)


class RoutesThatMustNotChange(Base):
    def test_person_conflict_complaint_keep_their_route_and_handoff(self):
        for m, status in (("I want to talk to a person about when to take aspirin", "HANDOFF_PENDING"),
                          ("the nurse and doctor said different things about when to take aspirin", "CONFLICTING_INFORMATION")):
            r = self.talk(self.pid, m)[0]
            self.assertEqual(r["status"], status, m)
            self.assertIsNotNone(r["handoff_id"], m)

    def test_polite_variants_read_back(self):
        for m in ("can you tell me what medicines the doctor prescribed for me", "could you show my prescription",
                  "please show my prescription"):
            self.assertEqual(self.talk(self.pid, m)[0]["status"], "PRESCRIPTION_INFO", m)

    def test_money_and_pharmacy_questions_with_a_medicine_word_are_not_sent_to_the_clinician(self):
        for m in ("how much do I have to pay for my medicines", "when will the pharmacy have my medicines ready", "dawai kab milegi",
                  "Kabir ki report kab aayegi"):
            self.assertNotEqual(self.talk(self.pid, m)[0]["status"], "CLINICAL_ESCALATION", m)
            self.assertNotEqual(self.talk(self.pid, m)[0]["status"], "PRESCRIPTION_INFO", m)

    def test_a_visitor_typing_my_prescription_is_not_labelled_a_record_lookup(self):
        from asknone_hospital import visitor
        self.assertNotEqual(visitor.answer("my prescription", [])["status"], "PRESCRIPTION")


class Privacy(Base):
    def test_another_patients_medicines_are_never_shown(self):
        r = self.send("what medicines did the doctor prescribe for Sara Iyer")
        self.assertEqual(r["status"], "PRIVACY_BLOCKED")
        other = self.store.list_prescriptions("PT-1003")
        for rx in other:
            self.assertNotIn(rx["medicine"], r["reply"])
        mine = self.send(SCREENSHOT)["reply"]
        for rx in other:
            self.assertNotIn(rx["instructions"], mine)

    def test_unverified_family_gets_no_list(self):
        conv = self.store.create_conversation(self.pid, role="family", speaker_name="Rohan Menon")
        from asknone_hospital.agent import handle_message
        r = handle_message(self.store, self.store.get_patient(self.pid), conv, SCREENSHOT, role="family", speaker_name="Rohan Menon")
        self.assertEqual(r["status"], "IDENTITY_VERIFICATION")
        self.assertNotIn("Atorvastatin", r["reply"])

    def test_verified_family_gets_the_list(self):
        from asknone_hospital.agent import handle_message
        did = create_delegation(self.store, self.pid, "+12025550150", "Rohan Menon", ["chat", "view_record"], verified_by="Front desk (demo)")
        conv = self.store.create_conversation(self.pid, role="family", speaker_name="Rohan Menon")
        r = handle_message(self.store, self.store.get_patient(self.pid), conv, SCREENSHOT, role="family", speaker_name="Rohan Menon",
                           delegation_id=did)
        self.assertEqual(r["status"], "PRESCRIPTION_INFO")

    def test_visitor_chat_never_sees_prescriptions(self):
        from asknone_hospital import visitor
        out = visitor.answer(SCREENSHOT, [])
        for rx in self.store.list_prescriptions(self.pid):
            self.assertNotIn(rx["medicine"], out.get("reply") or "")


class DemoMode(Base):
    def test_demo_mode_does_not_take_the_question_over(self):
        with mock.patch.dict(os.environ, {"ASKNONE_DEMO": "1"}):
            self.assertEqual(self.send(SCREENSHOT)["status"], "PRESCRIPTION_INFO")
            self.assertEqual(self.talk(self.pid, "should I stop my aspirin")[0]["status"], "CLINICAL_ESCALATION")


class StaticScope(unittest.TestCase):
    def test_patient_scope_exposes_the_read_only(self):
        self.assertTrue(hasattr(PatientScope, "list_prescriptions"))
        for name in ("add_prescription", "stop_prescription", "prescribe"):
            self.assertFalse(hasattr(PatientScope, name), name)


if __name__ == "__main__":
    unittest.main()
