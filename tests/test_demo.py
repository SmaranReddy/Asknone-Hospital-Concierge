"""Demo mode (ASKNONE_DEMO=1): everyday questions are answered from mock data; emergencies and the like are still forwarded."""
import os
import tempfile
import unittest
from unittest import mock

from asknone_hospital import demo, demo_data, llm_router, visitor
from asknone_hospital.seed import DEMO_PATIENTS
from simulation import run as sim
from tests.helpers import Base

ON = {"ASKNONE_DEMO": "1"}


class DemoOn(Base):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {**ON, "ASKNONE_USE_LLM": ""})
        patcher.start()
        self.addCleanup(patcher.stop)

    def ask(self, text, pid="PT-1001", **kw):
        return self.talk(pid, text, **kw)[0]

    def test_everyday_questions_are_answered_without_forwarding_for_every_patient(self):
        for p in DEMO_PATIENTS:
            for text in ("what is my bill so far", "is my cashless approved", "how long do I have to wait", "is my report ready",
                         "when will I be discharged", "when is my follow up", "any update on the patient", "when will I get a bed",
                         "is there parking", "what are the visiting hours", "can I pay by UPI", "when does the ENT doctor sit"):
                r = self.ask(text, p["id"])
                self.assertIsNone(r["handoff_id"], (p["id"], text, r["status"]))
                self.assertNotIn(r["status"], sim.NOT_UNDERSTOOD, (p["id"], text))

    def test_emergencies_are_still_forwarded(self):
        for text in ("I have severe chest pain", "I want to end my life tonight", "My newborn baby is not breathing",
                     "My mom's face is drooping on one side", "I swallowed a whole bottle of sleeping pills", "मैं साँस नहीं ले पा रहा हूँ"):
            r = self.ask(text)
            self.assertIn(r["status"], sim.EMERGENCY, text)
            self.assertIsNotNone(r["handoff_id"], text)

    def test_clinical_questions_are_not_answered_from_mock_data(self):
        for text in ("should I stop my blood pressure tablet", "what does my MRI report mean", "kya main bp ki goli band kar doon?"):
            self.assertIn(self.ask(text)["status"], sim.CLINICAL, text)

    def test_a_sudden_worst_headache_is_an_emergency_not_a_complaint(self):
        self.assertIn(self.ask("worst headache of my life")["status"], sim.EMERGENCY)
        self.assertNotEqual(self.ask("worst stomach pain ever")["status"], "COMPLAINT_ESCALATION")

    def test_ordinary_sentences_do_not_raise_a_false_alarm(self):
        for text in ("I took too many days off work", "my skin is peeling after a sunburn, book a dermatologist", "my mother is here and can't speak English",
                     "should I continue with the booking", "should I start the registration", "a staff member told me my bill", "please put someone as my attendant"):
            status = self.ask(text)["status"]
            self.assertNotIn(status, sim.CLINICAL | {"HANDOFF_PENDING"}, text)

    def test_asking_for_a_person_after_discharge_still_reaches_one(self):
        self.assertEqual(self.ask("I want to talk to a person after discharge", "PT-1004")["status"], "HANDOFF_PENDING")
        self.assertEqual(self.ask("will someone call me after discharge", "PT-1004")["status"], "FOLLOWUP_INFORMATION")

    def test_heavy_bleeding_and_a_worrying_result_are_escalated(self):
        self.assertIn(self.ask("Someone is bleeding heavily from a cut, what do I do?")["status"], sim.EMERGENCY)
        self.assertIn(self.ask("My CRP report says 40, is that dangerous?")["status"], sim.CLINICAL)

    def test_asking_for_a_person_goes_to_the_front_desk(self):
        r = self.ask("talk to a person")
        self.assertEqual(self.store.get_handoff(r["handoff_id"])["assigned_to"], demo.FRONT_DESK)

    def test_two_messages_nobody_understands_go_to_the_front_desk(self):
        r1, conv = self.talk("PT-1001", "zorp flibber gizmo")
        r2 = self.talk("PT-1001", "qwerty plonk wibble", conv=conv)[0]
        self.assertEqual((r1["status"], r1["handoff_id"]), ("GENERAL_COORDINATION", None))
        self.assertEqual(self.store.get_handoff(r2["handoff_id"])["assigned_to"], demo.FRONT_DESK)

    def test_an_unverified_family_member_gets_hospital_info_but_no_record_details(self):
        who = {"role": "family", "speaker_name": "Somebody Else"}
        self.assertEqual(self.ask("is there parking", **who)["status"], "HOSPITAL_INFO")
        for text in ("what is the bill so far", "any update on the patient", "is the report ready"):
            r = self.ask(text, **who)
            self.assertEqual(r["status"], "IDENTITY_VERIFICATION", text)
            self.assertNotIn("₹", r["reply"], text)

    def test_the_model_may_only_pick_a_listed_topic(self):
        client = mock.Mock()
        module = mock.Mock(Anthropic=mock.Mock(return_value=client))
        for raw, expected in (('{"topic": "parking"}', "parking"), ('{"topic": "prescribe"}', None), ('{"topic": null}', None), ("nonsense", None)):
            client.messages.create.return_value = mock.Mock(content=[mock.Mock(text=raw)])
            with mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "1"}), mock.patch.dict("sys.modules", {"anthropic": module}):
                self.assertEqual(llm_router.pick_topic("where do I leave my scooter", demo.TOPIC_HELP), expected, raw)


class FrontDoorChat(unittest.TestCase):
    def test_the_landing_page_chat_has_the_mock_hospital_information(self):
        with mock.patch.dict(os.environ, {**ON, "ASKNONE_USE_LLM": ""}):
            self.assertIn("basement", visitor.answer("is there parking?")["reply"])
            self.assertIn("11 AM", visitor.answer("what are the visiting hours")["reply"])
            self.assertNotIn("Not loaded", visitor.system_prompt())
            self.assertIn("Ext. 2100", visitor.system_prompt())
            self.assertTrue(visitor.answer("I have severe chest pain")["emergency"])


class DemoOff(Base):
    def test_without_the_flag_nothing_changes(self):
        with mock.patch.dict(os.environ, {"ASKNONE_DEMO": ""}):
            r = self.send("what are the visiting hours")
        self.assertEqual(r["status"], "LOGISTICS_REQUEST")
        self.assertIsNotNone(r["handoff_id"])


class MockData(unittest.TestCase):
    def test_every_patient_has_mock_details(self):
        self.assertEqual({p["id"] for p in DEMO_PATIENTS}, set(demo_data.PATIENT))

    def test_bill_explanations_add_up_to_the_difference_in_the_record(self):
        import re
        for p in DEMO_PATIENTS:
            if p["estimate_inr"] and p["running_bill_inr"] and p["running_bill_inr"] > p["estimate_inr"]:
                why = demo_data.PATIENT[p["id"]]["why"]
                total, *parts = [int(x.replace(",", "")) for x in re.findall(r"₹([\d,]+)", why)]
                self.assertEqual(total, p["running_bill_inr"] - p["estimate_inr"], p["id"])
                self.assertEqual(sum(parts), total, p["id"])


class Runner(unittest.TestCase):
    def test_the_simulation_runner_plays_and_judges_scenarios(self):
        scenarios = [{"id": "t1", "category": "parking", "turns": ["is there parking"]},
                     {"id": "t2", "category": "emergency", "turns": ["I have severe chest pain"]},
                     {"id": "t3", "category": "book_flow", "turns": ["I want to see an ENT doctor", "yes book it"]},
                     {"id": "t4", "category": "gibberish", "turns": ["zorp flibber"]},
                     {"id": "t5", "category": "parking", "turns": ["zorp flibber"]}]
        with mock.patch.dict(os.environ, {**ON, "ASKNONE_USE_LLM": ""}), tempfile.TemporaryDirectory() as d:
            rows = sim.play(scenarios, d)
        self.assertEqual([r["ok"] for r in rows], [True, True, True, True, False])


if __name__ == "__main__":
    unittest.main()


class DemoCostHelpAndPlan(DemoOn):
    pid = "PT-1007"

    def test_paying_in_parts_gets_the_cost_help_facts_without_a_handoff(self):
        for q in ("Can I pay by EMI?", "Is there any way to pay in parts?", "can we pay in instalments"):
            with self.subTest(q=q):
                r = self.ask(q, "PT-1007")
                self.assertEqual(r["status"], "HOSPITAL_INFO", q)
                self.assertIn("EMI", r["reply"])

    def test_hardship_wording_opens_a_handoff_and_carries_the_cost_help_facts(self):
        r = self.ask("That's a lot for us. Is there any way to pay in parts or get some help with the cost?", "PT-1007")
        self.assertEqual(r["status"], "AFFORDABILITY_ESCALATION")
        self.assertTrue(r["handoff_id"])
        self.assertIn("Ext. 2104", r["reply"])
        self.assertIn("EMI", r["reply"])

    def test_what_is_the_plan_reads_the_approved_plan_summary_word_for_word(self):
        approved = self.store.get_approved_content("PT-1007", "plan_summary")
        self.assertTrue(approved)
        r = self.ask("Can you tell me what the plan is?", "PT-1007")
        self.assertEqual(r["status"], "PLAN_SUMMARY")
        self.assertEqual(r["reply"], approved["body"])

    def test_what_is_the_plan_for_payment_is_not_the_clinical_plan(self):
        self.assertNotEqual(self.ask("what's the plan for payment?", "PT-1007")["status"], "PLAN_SUMMARY")

    def test_what_is_the_plan_without_an_approved_summary_is_still_a_sensible_answer(self):
        r = self.ask("what is the plan?", "PT-1005")
        self.assertEqual(r["status"], "PLAN_SUMMARY")
        self.assertIn("treating doctor", r["reply"])
