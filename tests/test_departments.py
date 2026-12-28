"""ENT, Dermatology, Paediatrics and Gynaecology: recognised, priced, scheduled and bookable. Synthetic patients only."""
import unittest
from datetime import date, datetime, timezone

from asknone_hospital import nlu, scheduling, tariff
from tests.helpers import Base, T0

NEW = {"ENT": "ENT", "Dermatology": "skin", "Paediatrics": "paediatrician", "Gynaecology": "gynaecologist"}


class Recognition(unittest.TestCase):
    def test_department_words_map_to_the_right_department(self):
        for text, dept in (("I have an ear infection", "ENT"), ("sore throat for a week", "ENT"), ("a rash on my arm", "Dermatology"),
                           ("hair fall treatment", "Dermatology"), ("I need a pediatrician", "Paediatrics"), ("बाल रोग विशेषज्ञ", "Paediatrics"),
                           ("I am pregnant and need a scan", "Gynaecology"), ("मुझे स्त्री रोग विशेषज्ञ चाहिए", "Gynaecology")):
            self.assertEqual(nlu.extract_slots(text).get("specialty"), dept, text)

    def test_everyday_words_are_not_mistaken_for_a_department(self):
        for text in ("my son will stay with me", "what is the waiting period", "when am I hearing back", "दुकान से आया", "यह खतरनाक है",
                     "my daughter will be the attendant"):
            self.assertIsNone(nlu.extract_slots(text).get("specialty"), text)

    def test_earlier_departments_still_win(self):
        self.assertEqual(nlu.extract_slots("I have skin cancer")["specialty"], "Oncology")
        self.assertEqual(nlu.extract_slots("my child has a heart problem")["specialty"], "Cardiology")

    def test_unmapped_complaints_stay_unmapped(self):
        self.assertTrue(nlu.extract_slots("my teeth hurt").get("complaint_unmapped"))

    def test_glued_and_hyphenated_body_part_words_find_their_department(self):
        for text, dept in (("i also have a earpain", "ENT"), ("ear-pain since monday", "ENT"), ("bad earache", "ENT"), ("ear ache", "ENT"),
                           ("stomachache again", "Gastroenterology"), ("bellyache", "Gastroenterology"), ("acidity problem", "Gastroenterology"),
                           ("eyepain", "Ophthalmology"), ("my child has fever", "Paediatrics"), ("cough for two weeks", "Pulmonology"),
                           ("I need a hearing test", "ENT")):
            self.assertEqual(nlu.extract_slots(text).get("specialty"), dept, text)

    def test_dental_and_vague_complaints_have_no_department(self):
        for text in ("i need a dentist", "toothache", "my hand hurts"):
            slots = nlu.extract_slots(text)
            self.assertIsNone(slots.get("specialty"), text)
            self.assertTrue(slots.get("complaint_unmapped"), text)
        self.assertTrue(nlu.extract_slots("toothache")["dental"])
        self.assertNotIn("dental", nlu.extract_slots("my hand hurts"))


class Schedule(unittest.TestCase):
    def days(self, doctor):
        monday = date(2026, 12, 14)
        return {i: scheduling.day_slots(doctor, date.fromordinal(monday.toordinal() + i)) for i in range(7)}

    def test_new_doctors_follow_their_opd_days(self):
        ent, derm, paed, gyn = (self.days(d) for d in ("DR-ENT-1", "DR-DERM-1", "DR-PAED-1", "DR-GYNA-1"))
        self.assertEqual([i for i, s in ent.items() if s], [0, 1, 2, 3, 4, 5])
        self.assertEqual([i for i, s in gyn.items() if s], [1, 3, 5])
        self.assertEqual([i for i, s in paed.items() if s], [0, 1, 2, 3, 4, 5])
        self.assertTrue(all(s["start_at"][11:13] >= "14" for i in range(5) for s in derm[i]))      # weekday afternoons only
        for days in (ent, derm, paed, gyn):
            self.assertEqual(days[6], [])                                                           # Sunday closed
            self.assertTrue(all(s["start_at"][11:13] < "13" for s in days[5]))                      # Saturday mornings only

    def test_every_department_has_a_doctor_and_a_fee(self):
        self.assertTrue({"ENT", "Dermatology", "Paediatrics", "Gynaecology"} <= set(scheduling.SPECIALTIES))
        self.assertTrue(set(scheduling.SPECIALTIES) <= set(tariff.CONSULT))


class InTheChat(Base):
    pid = "PT-1003"

    def test_booking_offers_a_doctor_in_the_department_and_the_fee_is_quoted(self):
        for dept, word in NEW.items():
            conv = self.store.create_conversation(self.pid)
            r = self.talk(self.pid, f"I need an appointment with the {word} doctor", conv=conv, now=T0)[0]
            self.assertEqual(r["status"], "APPOINTMENT_OFFERED", dept)
            fee = tariff.money(tariff.CONSULT[dept][0])
            self.assertIn(fee, self.talk(self.pid, f"how much is a {word} consultation", conv=conv)[0]["reply"], dept)

    def test_new_tests_are_priced_and_do_not_fall_into_older_ones(self):
        for text, amount in (("nasal endoscopy price", "₹2,500"), ("pregnancy scan price", "₹1,800"), ("audiometry cost", "₹800"), ("pap smear price", "₹800")):
            r = self.send(text)
            self.assertEqual(r["status"], "PRICE_INFORMATION", text)
            self.assertIn(amount, r["reply"], text)
        self.assertIn("Nasal endoscopy", self.send("nasal endoscopy price")["reply"])
        self.assertNotIn("Upper GI", self.send("nasal endoscopy price")["reply"])

    def test_the_live_schedule_gets_all_doctors(self):
        self.store.ensure_schedule(T0)
        with self.store.connect(False) as con:
            self.assertEqual(con.execute("select count(*) from doctors").fetchone()[0], len(scheduling.DOCTORS))


if __name__ == "__main__":
    unittest.main()
