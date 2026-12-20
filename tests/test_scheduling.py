"""Mock scheduling and appointment booking. Invariant: a reply says "booked" only when a slot row really is booked. Synthetic data only."""
import re
from datetime import datetime, timedelta, timezone

from asknone_hospital import scheduling
from asknone_hospital.agent import handle_message
from tests.helpers import Base, T0

BOOKED = re.compile(r"you're booked|you are booked|booked in|i've booked|moved you to")


class Timetable(Base):
    pid = "PT-1005"

    def test_every_searchable_specialty_has_a_doctor_and_free_slots_inside_seven_days(self):
        from asknone_hospital.nlu import SPECIALTIES
        for name, _pat in SPECIALTIES:
            free = self.store.find_free_slots(name, T0)
            self.assertTrue(free, name)
            days = {scheduling.to_local(T0).date() + timedelta(days=i) for i in range(7)}
            self.assertTrue(all(datetime.fromisoformat(s["start_at"]).date() in days for s in free), name)

    def test_timetable_is_deterministic_and_idempotent(self):
        before = self.store.list_schedule(T0)
        self.assertEqual(self.store.ensure_schedule(T0), 0)
        self.assertEqual(self.store.list_schedule(T0), before)
        self.assertTrue(any(r["status"] == "booked" for r in before), "some slots are pre-booked by other patients")
        self.assertTrue(any(r["status"] == "free" for r in before))

    def test_no_sunday_clinic_and_saturday_is_mornings_only(self):
        for r in self.store.list_schedule(T0):
            d = datetime.fromisoformat(r["start_at"])
            self.assertNotEqual(d.weekday(), 6)
            if d.weekday() == 5:
                self.assertLess(d.hour, 13)

    def test_window_rolls_with_the_clock(self):
        later = T0 + timedelta(days=30)
        self.assertGreater(self.store.ensure_schedule(later), 0)
        self.assertTrue(self.store.find_free_slots("Cardiology", later))

    def test_booking_a_slot_is_atomic_so_two_patients_cannot_both_get_it(self):
        slot = self.store.find_free_slots("Cardiology", T0)[0]["id"]
        self.assertTrue(self.store.book_slot(slot, "PT-1001", "opd", T0))
        self.assertFalse(self.store.book_slot(slot, "PT-1002", "opd", T0))
        self.assertEqual(self.store.get_slot(slot)["patient_id"], "PT-1001")
        self.assertFalse(self.store.cancel_booking(slot, "PT-1002"))        # only the holder can cancel
        self.assertTrue(self.store.cancel_booking(slot, "PT-1001"))
        self.assertTrue(self.store.book_slot(slot, "PT-1002", "opd", T0))

    def test_slot_choice_respects_day_part_and_time_and_offers_alternatives(self):
        free = self.store.find_free_slots("Cardiology", T0)
        day = next(d for d in scheduling.window(T0)[1:] if d.weekday() < 5 and any(
            datetime.fromisoformat(s["start_at"]).date() == d and datetime.fromisoformat(s["start_at"]).hour >= 14 for s in free))
        res = scheduling.choose(free, {"date": day, "range": None, "part": "afternoon", "time": None}, T0)
        self.assertEqual(res["match"], "exact")
        d = datetime.fromisoformat(res["slot"]["start_at"])
        self.assertEqual(d.date(), day)
        self.assertGreaterEqual(d.hour, 14)
        self.assertTrue(res["alternatives"])
        want = scheduling.parse_preference("at 3:30 pm", None, T0)["time"]
        res2 = scheduling.choose(free, {"date": day, "range": None, "part": None, "time": want}, T0)
        minutes = lambda s: abs(datetime.fromisoformat(s["start_at"]).hour * 60 + datetime.fromisoformat(s["start_at"]).minute - (want.hour * 60 + want.minute))
        same_day = [s for s in free if datetime.fromisoformat(s["start_at"]).date() == day]
        self.assertEqual(minutes(res2["slot"]), min(minutes(s) for s in same_day))        # the free slot closest to 3:30 pm that day

    def test_a_date_beyond_the_window_is_flagged_and_the_earliest_slot_offered(self):
        free = self.store.find_free_slots("Cardiology", T0)
        far = scheduling.window(T0)[-1] + timedelta(days=10)
        res = scheduling.choose(free, {"date": far, "range": None, "part": None, "time": None}, T0)
        self.assertTrue(res["outside_window"])
        self.assertEqual(res["match"], "earliest")

    def test_no_slots_returns_none(self):
        res = scheduling.choose([], {"date": None, "range": None, "part": None, "time": None}, T0)
        self.assertIsNone(res["slot"])

    def test_preference_parsing(self):
        d = scheduling.window(T0)[0]
        p = scheduling.parse_preference("tomorrow morning", None, T0)
        self.assertEqual((p["date"], p["part"]), (d + timedelta(days=1), "morning"))
        self.assertEqual(scheduling.parse_preference("कल", None, T0)["date"], d + timedelta(days=1))
        self.assertEqual(scheduling.parse_preference("friday at 5:30 pm", None, T0)["time"].hour, 17)
        self.assertIsNotNone(scheduling.parse_preference("next week", None, T0)["range"])
        self.assertEqual(scheduling.parse_preference("whenever", None, T0), {"date": None, "range": None, "part": None, "time": None})


class BookingConversation(Base):
    pid = "PT-1001"

    def say(self, text, **kw):
        return handle_message(self.store, self.store.get_patient(self.pid), self.conv, text, now=T0, **kw)

    def test_a_named_doctor_is_the_one_offered(self):
        r = self.say("book an appointment with dr anil rao")         # Dr. Sneha Iyer (same department) has an earlier free slot at T0
        self.assertIn("Dr. Anil Rao (Cardiology) can see you", r["reply"])
        self.assertNotIn("Sneha Iyer", r["reply"])

    def test_offer_then_yes_books_exactly_the_offered_slot_and_updates_everything(self):
        r = self.say("I want to book a cardiology appointment tomorrow morning")
        self.assertEqual(r["status"], "APPOINTMENT_OFFERED")
        self.assertIsNone(BOOKED.search(r["reply"].lower()))
        offered = self.store.get_context(self.conv)["offered_slot"]
        self.assertEqual(self.store.patient_bookings(self.pid, T0), [])
        done = self.say("Yes, book it")
        self.assertEqual(done["status"], "APPOINTMENT_BOOKED")
        b = self.store.patient_bookings(self.pid, T0)
        self.assertEqual([x["id"] for x in b], [offered])
        self.assertIn(scheduling.fmt_when(b[0]), done["reply"])
        self.assertEqual(self.store.list_handoffs(patient_id=self.pid), [])               # no staff noise for a successful booking
        ctx = self.store.get_context(self.conv)
        for k in ("offered_slot", "topic", "specialty", "date_phrase"):
            self.assertFalse(ctx.get(k), k)                                              # a finished booking is not carried into the next chat
        self.assertIn("appointment.booked", [e["event_type"] for e in self.store.list_audit(50)])

    def test_the_slot_really_is_with_a_doctor_of_the_requested_specialty_on_the_requested_day(self):
        self.say("book me with a neurologist on friday morning")
        slot = self.store.get_slot(self.store.get_context(self.conv)["offered_slot"])
        self.assertEqual(slot["specialty"], "Neurology / Neuro Sciences")
        d = datetime.fromisoformat(slot["start_at"])
        self.assertEqual((d.weekday(), d.hour < 13), (4, True))

    def test_another_time_offers_a_different_slot_and_no_asks_for_a_preference(self):
        self.say("book a cardiology appointment")
        first = self.store.get_context(self.conv)["offered_slot"]
        r = self.say("Show me another appointment time")
        self.assertEqual(r["status"], "APPOINTMENT_OFFERED")
        self.assertNotEqual(self.store.get_context(self.conv)["offered_slot"], first)
        r2 = self.say("no")
        self.assertEqual(r2["status"], "APPOINTMENT_DECLINED")
        self.assertIn("What day or time", r2["reply"])
        self.assertEqual(self.store.patient_bookings(self.pid, T0), [])

    def test_an_unrelated_message_drops_the_offer_and_is_answered_normally(self):
        self.say("book a cardiology appointment")
        r = self.say("I am travelling from another state")                              # contains 'another' but is not a reply to the offer
        self.assertEqual(r["status"], "TRAVEL_SUPPORT")
        self.assertFalse(self.store.get_context(self.conv).get("offered_slot"))
        self.assertEqual(self.store.patient_bookings(self.pid, T0), [])

    def test_when_the_offered_slot_is_taken_meanwhile_the_next_one_is_offered_not_a_false_booking(self):
        self.say("book a cardiology appointment")
        offered = self.store.get_context(self.conv)["offered_slot"]
        self.assertTrue(self.store.book_slot(offered, "PT-1002", "opd", T0))              # another patient wins the race
        r = self.say("yes")
        self.assertEqual(r["status"], "APPOINTMENT_OFFERED")
        self.assertIn("just taken", r["reply"])
        self.assertIsNone(BOOKED.search(r["reply"].lower()))
        self.assertEqual(self.store.patient_bookings(self.pid, T0), [])

    def test_unverified_family_member_cannot_book(self):
        r = self.say("book an oncology appointment", role="family", speaker_name="Someone Else")
        self.assertEqual(r["status"], "IDENTITY_VERIFICATION")
        self.assertEqual(self.store.patient_bookings(self.pid, T0), [])

    def test_danger_signs_stay_urgent_even_in_a_booking_request(self):
        r = self.say("I have chest pain, please book me an appointment")
        self.assertEqual(r["status"], "URGENT_ESCALATION")
        self.assertEqual(self.store.patient_bookings(self.pid, T0), [])

    def test_resolution_confirmation_wins_over_a_slot_offer_for_a_bare_yes(self):
        r = self.say("I'd like to talk to a person")
        h = r["handoff_id"]
        self.assertTrue(self.store.accept_handoff(h, "Demo staff"))
        self.assertTrue(self.store.resolve_handoff(h, "Demo staff", "done"))               # now awaiting the patient's yes/no
        self.store.update_context(self.conv, offered_slot=self.store.find_free_slots("Cardiology", T0)[0]["id"])
        done = self.say("yes")
        self.assertEqual(done["status"], "RESOLUTION_CONFIRMED")
        self.assertEqual(self.store.patient_bookings(self.pid, T0), [])

    def test_yes_after_an_offer_books_it_and_does_not_resend_the_previous_answer(self):
        self.say("What is my insurance status?")
        self.say("What is my insurance status?")                                           # sets repeat_offer
        self.say("book a cardiology appointment")                                           # an offer replaces that
        done = self.say("yes")
        self.assertEqual(done["status"], "APPOINTMENT_BOOKED")

    def test_asking_about_the_appointment_answers_from_the_timetable_and_cancel_frees_the_slot(self):
        self.say("book a cardiology appointment")
        self.say("yes")
        mine = self.say("when is my appointment?")
        self.assertEqual(mine["status"], "APPOINTMENT_STATUS")
        b = self.store.patient_bookings(self.pid, T0)[0]
        self.assertIn(scheduling.fmt_when(b), mine["reply"])
        gone = self.say("cancel my appointment")
        self.assertEqual(gone["status"], "APPOINTMENT_CANCEL")
        self.assertEqual(self.store.patient_bookings(self.pid, T0), [])
        self.assertEqual(self.store.get_slot(b["id"])["status"], "free")
        self.assertEqual(self.say("when is my appointment?")["status"], "APPOINTMENT_STATUS")
        self.assertIn("don't have an appointment", self.say("do I have an appointment?")["reply"])

    def test_reschedule_books_the_new_slot_and_releases_the_old_one(self):
        self.say("book a cardiology appointment")
        self.say("yes")
        old = self.store.patient_bookings(self.pid, T0)[0]
        self.say("reschedule my appointment to friday afternoon")
        done = self.say("yes")
        self.assertIn("moved you", done["reply"])
        now_b = self.store.patient_bookings(self.pid, T0)
        self.assertEqual(len(now_b), 1)
        self.assertNotEqual(now_b[0]["id"], old["id"])
        self.assertEqual(self.store.get_slot(old["id"])["status"], "free")

    def test_a_repeated_question_after_booking_is_not_answered_with_a_stale_notice(self):
        self.say("when is my appointment?")
        self.say("book a cardiology appointment")
        self.say("yes")
        again = self.say("when is my appointment?")
        self.assertEqual(again["status"], "APPOINTMENT_STATUS")
        self.assertNotEqual(self.say("when is my appointment?")["status"], "APPOINTMENT_BOOKED")

    def test_no_free_slot_hands_over_to_the_scheduling_team_honestly(self):
        for s in self.store.find_free_slots("Cardiology", T0):
            self.store.book_slot(s["id"], "PT-1002", "opd", T0)
        r = self.say("book a cardiology appointment")
        self.assertEqual(r["status"], "APPOINTMENT_NO_SLOT")
        self.assertIsNone(BOOKED.search(r["reply"].lower()))
        self.assertEqual(self.store.get_handoff(r["handoff_id"])["handoff_type"], "appointment_coordination")

    def test_no_department_and_no_record_department_asks_which_one(self):
        pid = "PT-1005"
        self.store.update_context(self.conv, topic=None)
        c = self.store.create_conversation(pid)
        with self.store.connect() as con:
            con.execute("UPDATE patients SET specialty='' WHERE id=?", (pid,))
        r = handle_message(self.store, self.store.get_patient(pid), c, "I want to book an appointment", now=T0)
        self.assertEqual(r["status"], "APPOINTMENT_NEEDS_SPECIALTY")

    def test_hindi_offer_and_confirmation(self):
        c = self.store.create_conversation(self.pid)
        r = handle_message(self.store, self.store.get_patient(self.pid), c, "मुझे कल हृदय रोग विभाग में अपॉइंटमेंट चाहिए", now=T0)
        self.assertEqual(r["status"], "APPOINTMENT_OFFERED")
        r2 = handle_message(self.store, self.store.get_patient(self.pid), c, "हाँ", now=T0)
        self.assertEqual(r2["status"], "APPOINTMENT_BOOKED")


class RecordAndChipsAfterBooking(Base):
    """Uses the real clock (no `now`), because the patient record view is computed against the current time."""
    pid = "PT-1005"

    def book(self):
        self.send("book a cardiology appointment")
        self.assertEqual(self.send("yes")["status"], "APPOINTMENT_BOOKED")
        return self.store.patient_bookings(self.pid)[0]

    def test_the_patient_record_shows_the_booking_without_rewriting_the_stored_status(self):
        b = self.book()
        p = self.store.get_patient(self.pid)
        self.assertIn("Booked:", p["appointment_status"])
        self.assertIn(scheduling.fmt_when(b), p["appointment_status"])
        self.assertNotIn("no appointment", p["appointment_status"].lower())          # the stale "no appointment booked" text is not shown
        with self.store.connect(False) as con:
            raw = con.execute("SELECT appointment_status FROM patients WHERE id=?", (self.pid,)).fetchone()[0]
        self.assertIn("no appointment", raw.lower())                                  # stored stage field untouched

    def test_other_replies_and_the_staff_handoff_summary_name_the_booked_slot(self):
        b = self.book()
        waiting = self.send("When will the doctor see us?")
        self.assertIn(scheduling.fmt_when(b), waiting["reply"])
        r = self.send("I'd like to talk to a person")
        self.assertIn(scheduling.fmt_when(b), self.handoff(r)["summary"])

    def test_chips_stop_inviting_a_second_booking_and_offer_a_way_to_check_it(self):
        from ui import concierge
        from ui.suggestions import resume_suggestions
        self.book()
        patient = self.store.get_patient(self.pid)
        stage = concierge._suggestions(patient, "en", {}, False)
        self.assertFalse([c for c in stage if re.search(r"book|appointment", c.lower()) and c != "When is my appointment?"])
        self.assertEqual(stage[0], "When is my appointment?")
        new_conv = self.store.create_conversation(self.pid)
        chips, _ = resume_suggestions(self.store, patient, new_conv, "en", True, stage)
        self.assertFalse([c for c in chips if "booking" in c.lower() or "book " in c.lower()])

    def test_asking_when_the_appointment_is_does_not_start_a_new_booking(self):
        self.book()
        for q in ("I want to know when my appointment is", "when is my appointment?", "do I have an appointment"):
            r = self.send(q)
            self.assertEqual(r["status"], "APPOINTMENT_STATUS", q)
        self.assertEqual(len(self.store.patient_bookings(self.pid)), 1)


class EveningRequests(Base):
    def test_evening_gets_the_latest_slots_and_is_described_as_the_closest_match(self):
        free = self.store.find_free_slots("Cardiology", T0)
        day = next(d for d in scheduling.window(T0)[1:] if d.weekday() < 5)
        res = scheduling.choose(free, scheduling.parse_preference("evening", None, T0) | {"date": day}, T0)
        self.assertGreaterEqual(datetime.fromisoformat(res["slot"]["start_at"]).hour, 15)
        self.assertEqual(res["match"], "nearest")


class ComplaintRouting(Base):
    pid = "PT-1003"   # record specialty is Oncology: it must never be used for an eye complaint

    def test_eye_complaint_gets_ophthalmology_not_the_record_specialty(self):
        r = self.send("my eyes burn need an appointment")
        self.assertIn("Ophthalmology", r["reply"])
        self.assertNotIn("Oncology", r["reply"])

    def test_eye_complaint_overrides_a_stale_specialty_in_context(self):
        self.send("I want to see a gastroenterologist")
        r = self.send("my eyes burn need an appointment")
        self.assertIn("Ophthalmology", r["reply"])
        self.assertNotIn("Gastroenterology", r["reply"])

    def test_unmapped_complaint_asks_which_doctor_instead_of_guessing(self):
        self.send("I want to see a gastroenterologist")
        r = self.send("my teeth hurt, need an appointment")   # dental has no department here (ear, skin and so on now do)
        self.assertIn("Which doctor or department", r["reply"])
        for name in ("Gastroenterology", "Oncology"):
            self.assertNotIn(name, r["reply"])


class SymptomAndBookingRequest(Base):
    """A cardiology patient (PT-1001) asking for another department must never be offered her record's Cardiology doctor."""
    NURSE = "can't assess symptoms"

    def ask(self, text):
        return self.talk(self.pid, text, now=T0)

    def handoff_types(self, conv):
        return {h["handoff_type"] for h in self.store.list_handoffs(patient_id=self.pid) if h["conversation_id"] == conv}

    def test_a_named_body_part_or_symptom_gets_its_department_not_the_record(self):
        for text, dept, nurse in (("i also have a earpain need an appointment with a doctor", "ENT", False),
                                  ("I have ear pain, need an appointment", "ENT", True), ("ear-pain appointment", "ENT", True),
                                  ("skin rash need appointment", "Dermatology", False), ("stomach pain need doctor appointment", "Gastroenterology", True),
                                  ("knee pain appointment", "Orthopaedics", True), ("eye pain appointment please", "Ophthalmology", True),
                                  ("i have a throat infection want an appointment", "ENT", True), ("my child has fever, need appointment", "Paediatrics", True)):
            (r, conv) = self.ask(text)
            self.assertEqual(r["status"], "APPOINTMENT_OFFERED", text)
            self.assertIn(f"({dept})", r["reply"], text)
            self.assertNotIn("Cardiology", r["reply"], text)
            self.assertNotIn("Going by your record", r["reply"], text)
            if nurse:      # a reported symptom still gets the nurse callback, and nothing is said about what it might be
                self.assertIn(self.NURSE, r["reply"], text)
                self.assertIn("symptom_report", self.handoff_types(conv), text)

    def test_the_offer_made_with_a_symptom_can_be_booked(self):
        r, conv = self.ask("I have ear pain, need an appointment")
        r2 = handle_message(self.store, self.store.get_patient(self.pid), conv, "yes", now=T0)
        self.assertEqual(r2["status"], "APPOINTMENT_BOOKED")
        self.assertEqual(self.store.patient_bookings(self.pid, T0)[0]["specialty"], "ENT")

    def test_no_department_found_asks_which_one_instead_of_the_record(self):
        for text in ("headache need an appointment", "back pain appointment", "my hand hurts, book a doctor", "I have pain, book an appointment",
                     "I am vomiting, need an appointment", "I feel unwell, book an appointment", "मुझे बुखार है, अपॉइंटमेंट चाहिए"):
            r, _ = self.ask(text)
            self.assertEqual(r["status"], "SYMPTOM_ESCALATION" if text != "my hand hurts, book a doctor" else "APPOINTMENT_NEEDS_SPECIALTY", text)
            self.assertNotIn("Cardiology", r["reply"], text)
            self.assertNotIn("Dr.", r["reply"], text)

    def test_dental_is_said_plainly_and_points_to_the_front_desk(self):
        for text in ("i need a dentist", "toothache need appointment"):
            r, _ = self.ask(text)
            self.assertIn("dental", r["reply"].lower(), text)
            self.assertIn("front desk", r["reply"].lower(), text)
            self.assertNotIn("Dr.", r["reply"], text)
            self.assertNotIn("Cardiology", r["reply"], text)

    def test_controls_keep_their_route(self):
        self.assertIn("(Cardiology)", self.ask("cardiology appointment")[0]["reply"])
        r = self.ask("book an appointment")[0]
        self.assertEqual(r["status"], "APPOINTMENT_OFFERED")
        self.assertIn("Going by your record", r["reply"])
        self.assertIn("(ENT)", self.ask("my ear hurts, book a doctor")[0]["reply"])
        for text in ("chest pain, need an appointment", "chest-pain, need an appointment", "chestpain book appointment"):
            self.assertEqual(self.ask(text)[0]["status"], "URGENT_ESCALATION", text)
        for text in ("I have ear pain", "I have a fever, when is my appointment", "I have a fever, cancel my appointment"):
            r, conv = self.ask(text)
            self.assertEqual(r["status"], "SYMPTOM_ESCALATION", text)
            self.assertNotIn("Dr.", r["reply"], text)

    def test_a_symptom_message_never_books_the_pending_offer(self):
        r, conv = self.ask("cardiology appointment")
        r2 = handle_message(self.store, self.store.get_patient(self.pid), conv, "I have ear pain, book it", now=T0)
        self.assertNotEqual(r2["status"], "APPOINTMENT_BOOKED")
        self.assertEqual(self.store.patient_bookings(self.pid, T0), [])
        self.assertIn("(ENT)", r2["reply"])
        self.assertIn("symptom_report", self.handoff_types(conv))

    def test_a_symptom_message_drops_the_pending_offer(self):
        for second in ("I have a fever", "chest pain"):
            r, conv = self.ask("cardiology appointment")
            handle_message(self.store, self.store.get_patient(self.pid), conv, second, now=T0)
            r3 = handle_message(self.store, self.store.get_patient(self.pid), conv, "ok", now=T0)
            self.assertNotEqual(r3["status"], "APPOINTMENT_BOOKED", second)
            self.assertEqual(self.store.patient_bookings(self.pid, T0), [], second)
