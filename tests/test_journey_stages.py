"""Each of the eight stages in 'AskNone patient journey flow (1).pdf': AI responsibilities, human triggers, accountable team,
status tracking, data availability and audit events."""
from datetime import datetime, timezone, timedelta

from asknone_hospital.constants import STAGE_OWNERS
from asknone_hospital.workflow import run_followups, raise_system_event, run_all
from tests.helpers import Base, T0


class StageAccountability(Base):
    """For every stage, a request for a person goes to that stage's accountable team and is audited."""
    def test_each_stage_has_a_demo_patient_and_routes_to_its_accountable_owner(self):
        by_stage = {p["stage"]: p["id"] for p in self.store.list_patients()}
        self.assertEqual(sorted(by_stage), list(range(1, 9)))
        for stage, pid in by_stage.items():
            with self.subTest(stage=stage):
                r, conv = self.talk(pid, "I would like to speak to a person")
                h = self.store.get_handoff(r["handoff_id"])
                self.assertEqual(h["assigned_to"], STAGE_OWNERS[stage])
                self.assertEqual(h["stage"], stage)
                self.assertIn("handoff.created", [e["event_type"] for e in self.store.list_audit(50, handoff_id=h["id"])])


class Stage1_FirstContactAndBooking(Base):
    pid = "PT-1005"

    def test_specialty_routing_for_cardiac_cancer_neuro_transplant_and_more(self):
        cases = {"I need a heart specialist appointment": "Cardiology", "my mother has cancer, we need an oncology consult": "Oncology",
                 "appointment with a neurologist for brain issues": "Neurology / Neuro Sciences", "kidney transplant consultation": "Transplant",
                 "knee replacement orthopaedic appointment": "Orthopaedics", "I need an appointment for dialysis, nephrology": "Nephrology"}
        for msg, specialty in cases.items():
            with self.subTest(msg=msg):
                conv = self.store.create_conversation(self.pid)
                r, _ = self.talk(self.pid, msg, conv=conv)
                self.assertEqual(r["status"], "APPOINTMENT_OFFERED")
                self.assertEqual(self.store.get_context(conv)["specialty"], specialty)
                self.assertIn(specialty, r["reply"])                          # the offered slot is with a doctor of that specialty
                self.assertEqual(self.store.get_slot(self.store.get_context(conv)["offered_slot"])["specialty"], specialty)

    def test_opd_second_opinion_and_video_are_captured_and_nothing_is_booked_until_confirmed(self):
        for msg, kind in {"I want a video consultation with cardiology": "video", "we want a second opinion on the diagnosis for cardiology": "second_opinion",
                          "an OPD visit with cardiology please": "opd"}.items():
            with self.subTest(msg=msg):
                conv = self.store.create_conversation(self.pid)
                r, _ = self.talk(self.pid, msg, conv=conv)
                self.assertEqual(self.store.get_context(conv)["appointment_type"], kind)
                self.assertIn("Shall I book it?", r["reply"])
                self.assertEqual(self.store.patient_bookings(self.pid), [])          # offered, not booked

    def test_reports_and_prescriptions_are_collected_as_patient_reported_not_verified(self):
        self.send("I want a cardiology appointment")
        r = self.send("I have my old reports and previous prescriptions with me")
        self.send("I'd like to talk to a person")                   # a handoff whose summary should carry the documents
        self.assertEqual(r["status"], "DOCUMENTS_NOTED")
        self.assertIn("told by you", r["reply"].lower())
        self.assertIn("not checked yet", r["reply"].lower())
        prep = {i["item"]: i["status"] for i in self.store.get_prep(self.pid)}
        self.assertEqual(prep["Previous reports"], "PATIENT_REPORTED")
        self.assertEqual(prep["Previous prescriptions"], "PATIENT_REPORTED")
        self.assertEqual(prep["Photo ID"], "PENDING")
        self.assertIn("documents said to be available", self.handoff({"handoff_id": self.store.list_handoffs(patient_id=self.pid)[0]["id"]})["summary"])

    def test_unclear_specialty_or_complex_referral_goes_to_a_person(self):
        r = self.send("I have back pain and I am not sure which doctor or department to see")
        # "pain" is also a symptom word: a nurse callback is opened first, and the unclear-specialty question is not lost.
        self.assertEqual(r["status"], "SYMPTOM_ESCALATION")
        types = {h["handoff_type"]: h for h in self.store.list_handoffs(patient_id=self.pid)}
        self.assertEqual(set(types), {"symptom_report", "specialty_unclear"})
        self.assertEqual(types["specialty_unclear"]["assigned_to"], "Patient-relations executive")
        r2, _ = self.talk(self.pid, "I am not sure which department I should see for my knee")
        self.assertEqual(r2["status"], "SPECIALTY_UNCLEAR")

    def test_emergency_at_first_contact_is_escalated_immediately(self):
        r = self.send("I want to book an appointment but my husband has chest pain right now")
        self.assertEqual(r["status"], "URGENT_ESCALATION")

    def test_booking_conversation_is_contextual_over_many_turns(self):
        r1 = self.send("I want a cardiology appointment")
        r2 = self.send("video consultation please")
        r3 = self.send("tomorrow morning")
        self.assertEqual({r1["status"], r2["status"], r3["status"]}, {"APPOINTMENT_OFFERED"})
        ctx = self.store.get_context(self.conv)
        self.assertEqual((ctx["specialty"], ctx["appointment_type"], ctx["date_phrase"]), ("Cardiology", "video", "tomorrow morning"))
        self.assertEqual(self.store.list_handoffs(patient_id=self.pid), [], "a slot is offered, so no staff request is needed")
        self.assertIsNotNone(ctx["offered_slot"])                                  # one live offer, refined over the turns


class Stage2_PreVisitPreparation(Base):
    pid = "PT-1006"

    def test_approved_prep_note_and_checklist_status_are_maintained(self):
        r = self.send("What should I bring and how do I prepare?")
        self.assertEqual(r["status"], "PRE_VISIT_PREPARATION")
        self.assertIn("department-approved", r["reply"].lower())
        self.assertIn("Insurance / employer-cover details: you told us (not checked yet)", r["reply"])
        self.assertIn("Photo ID: still needed", r["reply"])

    def test_employer_cover_is_collected_and_kept_for_next_conversation(self):
        r = self.send("My insurance is from my employer")
        self.assertEqual(r["status"], "INSURANCE_COLLECTED")
        new_conv = self.store.create_conversation(self.pid)
        ctx = self.store.get_context(new_conv)
        self.assertEqual(ctx["insurance_type"], "employer-provided")    # patient does not repeat it in a new conversation
        self.assertNotIn("topic", ctx)                                  # but the conversation topic is reset

    def test_out_of_town_support_and_status_tracking(self):
        r = self.send("We are coming from another city, outstation. Where to stay?")
        self.assertEqual(r["status"], "TRAVEL_SUPPORT")
        self.assertEqual(self.handoff(r)["assigned_to"], "Patient-relations executive")
        self.store.set_prep(self.pid, "Photo ID", "VERIFIED", "Registration desk")
        again = {i["item"]: i["status"] for i in Store_(self.db).get_prep(self.pid)}
        self.assertEqual(again["Photo ID"], "VERIFIED")

    def test_stopping_or_changing_medicines_is_a_human_trigger(self):
        r = self.send("Should I stop my blood thinner before the visit?")
        self.assertEqual(r["status"], "CLINICAL_ESCALATION")

    def test_symptoms_getting_worse_before_visit_reach_a_nurse(self):
        r = self.send("I have fever and pain, it is getting worse over the last two days")
        self.assertIn(r["status"], {"DETERIORATION_ESCALATION", "SYMPTOM_ESCALATION"})
        self.assertEqual(self.handoff(r)["priority"] in ("HIGH", "URGENT"), True)


def Store_(db):
    from asknone_hospital.storage import Store
    return Store(db)


class Stage3_OpdVisitAndDiagnostics(Base):
    pid = "PT-1002"

    def test_queue_update_uses_recorded_data(self):
        r = self.send("When will the doctor see us?")
        self.assertEqual(r["status"], "WAITING_UPDATE")
        self.assertIn("OPD queue update due by 11:45 AM", r["reply"])

    def test_patient_history_is_recorded_verbatim_as_a_draft_for_the_doctor(self):
        r = self.send("Medical history: I had a knee surgery in 2019 and I am allergic to penicillin")
        self.assertEqual(r["status"], "HISTORY_RECORDED")
        drafts = self.store.list_content(self.pid, "history_summary", "DRAFT")
        self.assertEqual(len(drafts), 1)
        self.assertIn("allergic to penicillin", drafts[0]["body"])
        self.assertIn("not verified", drafts[0]["body"])
        self.send("History: I also take a daily vitamin")
        drafts = self.store.list_content(self.pid, "history_summary", "DRAFT")
        self.assertEqual(len(drafts), 1, "same draft refreshed, not duplicated")
        self.assertIn("daily vitamin", drafts[0]["body"])
        self.assertIsNone(self.store.get_approved_content(self.pid, "history_summary"), "never visible as approved before the doctor reviews")

    def test_critical_result_reaches_the_clinician_immediately_and_is_not_disclosed_by_the_assistant(self):
        h, created = raise_system_event(self.store, self.pid, "critical_result", "critical value flagged by lab feed", T0)
        self.assertTrue(created)
        self.assertEqual((h["priority"], h["assigned_to"], h["status"]), ("URGENT", "Consulting doctor", "PENDING"))
        self.assertLessEqual((datetime.fromisoformat(h["due_at"]) - T0).total_seconds(), 5 * 60)
        self.assertNotIn("critical value", self.text(h["conversation_id"]))   # nothing sent to the family by the system
        h2, created2 = raise_system_event(self.store, self.pid, "critical_result", "second flag", T0)
        self.assertFalse(created2)                                           # no duplicate alarm for the same open issue

    def test_diagnostic_status_and_multidisciplinary_request(self):
        self.assertEqual(self.send("What is the status of my MRI?")["status"], "DIAGNOSTICS_UPDATE")
        r = self.send("We need cardiology and neurology specialists for a joint review")
        self.assertEqual(r["status"], "MULTIDISCIPLINARY_REQUEST")

    def test_danger_signs_in_the_waiting_area_are_urgent(self):
        self.assertEqual(self.send("he is sitting in the waiting area and now has chest pain")["status"], "URGENT_ESCALATION")


class Stage4_TreatmentPlanAndCounselling(Base):
    pid = "PT-1007"

    def test_plan_summary_after_doctor_approval_with_estimate_and_cover(self):
        plan = self.send("Please explain the treatment plan")
        self.assertEqual(plan["status"], "PLAN_SUMMARY")
        cost = self.send("What will it cost and what is not included?")
        self.assertIn("380,000", cost["reply"])
        self.assertIn("Implant or device (priced separately by brand)", cost["reply"])
        ins = self.send("Will insurance pay for it?")
        self.assertEqual(ins["status"], "INSURANCE_COVERAGE_QUESTION")

    def test_consent_and_unsure_about_surgery_remain_with_the_doctor(self):
        for q in ("I am not sure about the surgery, what are the risks of surgery?", "Please explain the consent form"):
            with self.subTest(q=q):
                conv = self.store.create_conversation(self.pid)
                r, _ = self.talk(self.pid, q, conv=conv)
                self.assertEqual(r["status"], "DOCTOR_ESCALATION")

    def test_affordability_and_estimate_disputes_reach_the_financial_counsellor(self):
        for q in ("We can't afford this", "Why is the estimate so high? We dispute it"):
            with self.subTest(q=q):
                conv = self.store.create_conversation(self.pid)
                r, _ = self.talk(self.pid, q, conv=conv)
                self.assertEqual(self.store.get_handoff(r["handoff_id"])["assigned_to"], "Financial counsellor / treating billing team")

    def test_hindi_patient_gets_hindi_plan_with_honest_english_note(self):
        r = self.send("उपचार योजना समझाइए")
        self.assertEqual(r["status"], "PLAN_SUMMARY")
        self.assertIn("मूल पाठ अंग्रेज़ी में है", r["reply"])


class Stage5_AdmissionAndInsurance(Base):
    pid = "PT-1001"

    def test_bed_preadmission_and_deposit_use_recorded_data(self):
        r = self.send("Which ward is the bed in? What is the pre-admission status?")
        self.assertEqual(r["status"], "BED_COORDINATION")
        self.assertIn("Ward 4B", r["reply"])
        self.assertIn("50,000", r["reply"])
        self.assertEqual(self.handoff(r)["assigned_to"], "Insurance desk / admission desk")

    def test_preauth_tracking_missing_docs_and_delayed_approval(self):
        self.assertIn("pending", self.send("What is the status of the pre-authorisation?")["reply"])
        late = self.send("The approval has been pending for 8 hours, still no update")
        self.assertEqual(late["status"], "INSURANCE_FOLLOWUP")

    def test_rejected_or_reduced_approval_and_policy_dispute_escalate(self):
        self.assertEqual(self.send("The insurer has cut the approved amount")["status"], "INSURANCE_ESCALATION")
        r = self.send("They say our room is above the room rent limit and will deduct")
        self.assertEqual(r["status"], "INSURANCE_COVERAGE_QUESTION")

    def test_abnormal_preop_result_goes_to_a_doctor_not_the_family(self):
        h, _ = raise_system_event(self.store, self.pid, "abnormal_preop_result", "flagged by lab feed", T0)
        self.assertEqual((h["priority"], h["assigned_to"]), ("URGENT", "Consulting doctor"))


class Stage6_InpatientStay(Base):
    pid = "PT-1003"

    def test_daily_update_only_from_approved_note(self):
        r = self.send("Can we get today's update on the patient?")
        self.assertIn("The morning ward round is complete", r["reply"])
        self.assertIn("approved by Dr. Demo", r["reply"])

    def test_running_bill_vs_estimate_is_visible_with_room_rent_note(self):
        r = self.send("Show the running bill against the estimate")
        self.assertIn("492,000", r["reply"])
        self.assertIn("460,000", r["reply"])
        self.assertIn("₹32,000 above", r["reply"])

    def test_attendant_visitor_food_and_pharmacy_enquiries_are_coordinated_without_inventing_rules(self):
        for q, what in {"What are the visiting hours for attendants?": "visitor", "Can food be arranged for the attendant?": "food",
                        "We need the pharmacy to bring medicines to the ward": "pharmacy"}.items():
            with self.subTest(q=q):
                conv = self.store.create_conversation(self.pid)
                r, _ = self.talk(self.pid, q, conv=conv)
                self.assertIn(r["status"], {"LOGISTICS_REQUEST", "PHARMACY_TRANSPORT_REQUEST"})
                self.assertNotRegex(r["reply"], r"\b\d{1,2}\s?(am|pm)\b")        # no invented timings
                self.assertTrue(r["handoff_id"])

    def test_worsening_icu_transfer_complaint_and_distress_are_escalated_to_humans(self):
        self.assertEqual(self.send("She is getting worse")["status"], "DETERIORATION_ESCALATION")
        self.assertEqual(self.send("I have a complaint, the ward is dirty")["status"], "COMPLAINT_ESCALATION")
        self.assertEqual(self.send("I am so scared, I can't cope")["status"], "DISTRESS_ESCALATION")
        h, _ = raise_system_event(self.store, self.pid, "icu_transfer", "moved to ICU", T0)
        self.assertEqual(h["priority"], "URGENT")

    def test_patient_reported_concern_is_tracked_as_a_request_with_status(self):
        r = self.send("She has a lot of pain and swelling near the drip")
        self.assertEqual(r["status"], "SYMPTOM_ESCALATION")
        self.assertEqual(self.handoff(r)["assigned_to"], "Ward nurse-in-charge / treating doctor")


class Stage7_Discharge(Base):
    pid = "PT-1008"

    def test_discharge_preparation_gathers_summary_bill_and_claim_status(self):
        r = self.send("We are being discharged tomorrow, what is the final bill and claim?")
        self.assertEqual(r["status"], "DISCHARGE_ESCALATION")
        self.assertIn("waiting for the doctor's approval", r["reply"])
        self.assertIn("Final claim not yet submitted", r["reply"])
        self.assertEqual(self.handoff(r)["assigned_to"], "Discharge coordinator / ward nurse")

    def test_instructions_released_only_after_doctor_approves_the_draft(self):
        q = "Please tell me the medicine, diet and wound care instructions"
        self.assertEqual(self.send(q)["status"], "DISCHARGE_INSTRUCTIONS_NOT_AVAILABLE")
        d = self.store.list_content(self.pid, "discharge_summary", "DRAFT")[0]
        self.assertTrue(self.store.review_content(d["id"], "Dr. Demo", "edit", "Approved: follow the signed summary exactly."))
        r = self.send(q)
        self.assertEqual(r["status"], "DISCHARGE_INSTRUCTIONS")
        self.assertIn("Approved: follow the signed summary exactly.", r["reply"])

    def test_pharmacy_transport_and_followup_visit_requests_are_logged(self):
        self.assertEqual(self.send("Arrange the pharmacy and a cab to go home")["status"], "PHARMACY_TRANSPORT_REQUEST")
        self.assertEqual(self.send("Please book the follow-up appointment")["status"], "FOLLOWUP_SCHEDULING")

    def test_bill_dispute_at_discharge_reaches_billing_too(self):
        r = self.send("Why is the discharge bill higher than the estimate?")
        types = {h["handoff_type"] for h in self.store.list_handoffs(patient_id=self.pid)}
        self.assertEqual(types, {"discharge_coordination", "billing_explanation"})


class Stage8_RecoveryAndFollowUp(Base):
    pid = "PT-1004"

    def test_schedule_is_visible_and_day_1_3_7_30_can_be_created_idempotently(self):
        r = self.send("What is my follow-up schedule?")
        self.assertEqual(r["status"], "FOLLOWUP_INFORMATION")
        for d in ("Day 1", "Day 3", "Day 7", "Day 30"):
            self.assertIn(d, r["reply"])
        from datetime import date
        self.assertEqual(self.store.schedule_followups("PT-1001", date(2026, 12, 10)), 4)
        self.assertEqual(self.store.schedule_followups("PT-1001", date(2026, 12, 10)), 0)
        self.assertEqual([f["due_date"] for f in self.store.list_followups("PT-1001")], ["2026-12-11", "2026-12-13", "2026-12-17", "2027-01-09"])

    def test_due_checkin_is_prompted_and_patient_report_is_recorded_verbatim(self):
        now = datetime(2026, 12, 4, 9, 0, tzinfo=timezone.utc)
        res = run_followups(self.store, now)
        self.assertIn(("PT-1004", 3), res["prompted"])
        self.assertEqual(run_followups(self.store, now)["prompted"], [], "idempotent for the same date")
        conv = self.store.get_latest_conversation(self.pid)["id"]
        self.assertIn("Day 3 check-in", self.text(conv))
        r, _ = self.talk(self.pid, "I am feeling better today, took all my medicines", conv=conv)
        self.assertEqual(r["status"], "CHECKIN_RECORDED")
        fu = {f["day"]: f for f in self.store.list_followups(self.pid)}
        self.assertEqual(fu[3]["status"], "COMPLETED")
        self.assertIn("feeling better today, took all my medicines", fu[3]["reported_text"])

    def test_concerning_checkin_reply_escalates_to_a_nurse(self):
        run_followups(self.store, datetime(2026, 12, 4, 9, 0, tzinfo=timezone.utc))
        conv = self.store.get_latest_conversation(self.pid)["id"]
        r, _ = self.talk(self.pid, "I have fever and breathlessness since morning", conv=conv)
        self.assertEqual(r["status"], "URGENT_ESCALATION")             # breathlessness is a danger sign
        conv2 = self.store.create_conversation(self.pid)
        r2, _ = self.talk(self.pid, "the wound has some swelling and fever", conv=conv2)
        self.assertEqual(r2["status"], "SYMPTOM_ESCALATION")
        self.assertEqual(self.store.get_handoff(r2["handoff_id"])["assigned_to"], "Care navigator / specialist nurse")

    def test_checkin_with_concern_marks_followup_escalated(self):
        run_followups(self.store, datetime(2026, 12, 4, 9, 0, tzinfo=timezone.utc))
        conv = self.store.get_latest_conversation(self.pid)["id"]
        self.talk(self.pid, "there is swelling and fever near the wound", conv=conv)
        self.assertEqual({f["day"]: f["status"] for f in self.store.list_followups(self.pid)}[3], "ESCALATED")

    def test_missed_followup_is_detected_and_stays_open_until_resolved(self):
        run_followups(self.store, datetime(2026, 12, 4, 9, 0, tzinfo=timezone.utc))
        later = datetime(2026, 12, 6, 9, 0, tzinfo=timezone.utc)          # no answer for more than a day
        res = run_followups(self.store, later)
        self.assertIn(("PT-1004", 3), res["missed"])
        h = [x for x in self.store.list_handoffs(["PENDING"]) if x["handoff_type"] == "missed_followup"][0]
        self.assertEqual((h["assigned_to"], h["priority"]), ("Care navigator / specialist nurse", "HIGH"))
        self.assertEqual(run_all(self.store, later + timedelta(hours=5))["escalated"], [h["id"]])   # nobody picked it up: escalated
        self.assertEqual(self.store.get_handoff(h["id"])["status"], "PENDING")                      # still open

    def test_followup_prompt_never_talks_over_a_human(self):
        hr = self.send("I want to talk to a person")
        self.store.accept_handoff(hr["handoff_id"], "Neelam")
        res = run_followups(self.store, datetime(2026, 12, 4, 9, 0, tzinfo=timezone.utc))
        self.assertEqual(res["prompted"], [])
        self.assertNotIn("check-in", self.text())

    def test_missed_medicines_twice_is_escalated_without_advice(self):
        r = self.send("I missed my medicines twice this week")
        self.assertEqual(r["status"], "MISSED_MEDICINE_ESCALATION")
        self.assertIn("can't advise", r["reply"])

    def test_reminders_for_approved_schedule_come_from_the_record_only(self):
        r, _ = self.talk("PT-1005", "What is my follow-up schedule?")
        self.assertEqual(r["status"], "FOLLOWUP_NOT_SCHEDULED")
        self.assertNotRegex(r["reply"], r"Day \d")


class Stage6_BillOverrunEarlyWarning(Base):
    pid = "PT-1003"

    def test_bill_crossing_the_estimate_limit_alerts_billing_once(self):
        from asknone_hospital.workflow import check_bill_overruns
        self.assertEqual(check_bill_overruns(self.store, T0), [], "demo data is within the 10% limit (7%)")
        self.store.update_patient(self.pid, running_bill_inr=520000)           # +13% over the 460,000 estimate
        self.assertEqual(check_bill_overruns(self.store, T0), [self.pid])
        h = self.store.list_handoffs(patient_id=self.pid)[0]
        self.assertEqual((h["handoff_type"], h["priority"], h["assigned_to"]),
                         ("bill_overrun", "HIGH", "Financial counsellor / treating billing team"))
        self.assertIn("520,000", h["summary"])
        self.assertEqual(check_bill_overruns(self.store, T0), [], "no duplicate alert for the same open issue")
        self.assertEqual(check_bill_overruns(self.store, T0, percent=50), [])  # configurable limit

    def test_only_admitted_stages_are_checked_and_missing_estimates_are_skipped(self):
        from asknone_hospital.workflow import check_bill_overruns
        self.store.update_patient("PT-1002", running_bill_inr=999999)          # OPD stage: not checked
        self.store.update_patient("PT-1005", running_bill_inr=5)               # no estimate: not checked
        self.assertEqual(check_bill_overruns(self.store, T0), [])
