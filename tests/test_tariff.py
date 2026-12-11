"""Demo price list: general price questions are answered from asknone_hospital/tariff.py; own-bill questions stay on the record."""
import unittest

from asknone_hospital import scheduling, tariff
from asknone_hospital.seed import DEMO_PATIENTS
from tests.helpers import Base


class Data(unittest.TestCase):
    def test_every_department_with_doctors_has_a_fee(self):
        self.assertTrue(set(scheduling.SPECIALTIES) <= set(tariff.CONSULT))

    def test_prices_match_the_seeded_opd_patient(self):
        pt = next(p for p in DEMO_PATIENTS if p["id"] == "PT-1002")
        mri = next(p for n, p, _ in tariff.TESTS if n == "MRI brain (plain)")
        fee = tariff.CONSULT["Neurology / Neuro Sciences"][0]
        self.assertEqual((fee, mri, fee + mri), (1500, 8500, pt["estimate_inr"]))
        self.assertEqual(pt["running_bill_inr"], fee)


class InTheChat(Base):
    pid = "PT-1003"            # an admitted oncology patient with a ₹460,000 estimate: the original bug report

    def test_a_single_opd_checkup_gets_the_general_medicine_fee_not_the_admission_estimate(self):
        r = self.send("whats the cost for 1 OPD checkup ?")
        self.assertEqual(r["status"], "PRICE_INFORMATION")
        self.assertIn("₹800", r["reply"])
        self.assertNotIn("460,000", r["reply"])
        self.assertIsNone(r["handoff_id"])

    def test_department_test_and_package_prices(self):
        for text, amount in (("how much is a cardiology consultation", "₹1,500"), ("price of MRI brain", "₹8,500"),
                             ("ECG charges", "₹600"), ("executive health check cost", "₹7,500")):
            r = self.send(text)
            self.assertEqual(r["status"], "PRICE_INFORMATION", text)
            self.assertIn(amount, r["reply"], text)

    def test_a_consultation_and_a_test_in_one_question_are_both_priced(self):
        r = self.send("how much is a cardiology consultation and an ECG")
        self.assertTrue("₹1,500" in r["reply"] and "₹600" in r["reply"], r["reply"])

    def test_own_bill_questions_still_use_the_record(self):
        for text in ("is this my overall bill ?", "how much does it cost ?", "what is my bill so far"):
            r = self.send(text)
            self.assertEqual(r["status"], "BILLING_INFORMATION", text)
            self.assertIn("460,000", r["reply"], text)

    def test_discount_requests_still_go_to_the_adjustment_path(self):
        self.assertEqual(self.send("can you give a discount on the MRI price")["status"], "COST_ADJUSTMENT_REQUEST")


class Enquiry(Base):
    pid = "PT-1005"           # no estimate or bill recorded: used to be sent to billing for any cost question

    def test_a_new_enquiry_gets_a_fee_and_no_billing_handoff(self):
        r = self.send("how much is a consultation with the cardiologist")
        self.assertEqual(r["status"], "PRICE_INFORMATION")
        self.assertIn("₹1,500", r["reply"])
        self.assertIsNone(r["handoff_id"])


if __name__ == "__main__":
    unittest.main()
