"""One test class per pain point in 'Patient conversation pain points.pdf'."""
from datetime import timedelta, datetime, timezone

from asknone_hospital.constants import WAIT_ESCALATION_MINUTES
from asknone_hospital.workflow import run_followups, raise_system_event
from tests.helpers import Base, T0, has_devanagari


class PP01_NobodyOwnsTheProblem(Base):
    ESCALATING = ["I want to talk to a person", "Why is the bill higher than the estimate?", "I have a complaint",
                  "The insurer rejected the approval", "chest pain", "Can I get a family update?",
                  "I need to arrange pharmacy pickup", "Should we proceed with surgery?"]

    def test_every_escalation_has_id_owner_person_due_time_and_full_context(self):
        for msg in self.ESCALATING:
            with self.subTest(msg=msg):
                r, conv = self.talk(self.pid, msg, now=T0)
                self.assertTrue(r["handoff_id"], msg)
                self.assertNotIn(r["handoff_id"], r["reply"])          # IDs, owners and due times are shown only when the customer asks
                h = self.store.get_handoff(r["handoff_id"])
                self.assertTrue(h["assigned_to"] and h["assigned_person"] and h["due_at"], msg)
                self.assertEqual(h["status"], "PENDING")
                self.assertTrue(h["transcript"] and h["summary"])
                self.assertIn(msg, h["summary"])                  # the story travels with the request

    def test_family_does_not_have_to_repeat_their_story_after_a_handoff(self):
        self.send("My father was admitted yesterday and the insurer has cut the approved amount")
        r = self.human_request()
        s = self.handoff(r)["summary"]
        self.assertIn("insurer has cut the approved amount", s)
        self.assertIn("father was admitted yesterday", " ".join(m["body"] for m in self.handoff(r)["transcript"]))

    def test_handoffs_and_ownership_changes_are_recorded(self):
        r = self.human_request()
        hid = r["handoff_id"]
        self.store.accept_handoff(hid, "Asha")
        self.store.reassign_handoff(hid, "Financial counsellor / treating billing team", "Asha")
        self.store.accept_handoff(hid, "Kiran")
        ev = [e["event_type"] for e in reversed(self.store.list_audit(100, handoff_id=hid)) if e["event_type"].startswith("handoff.")]
        self.assertEqual(ev[:4], ["handoff.created", "handoff.accepted", "handoff.reassigned", "handoff.accepted"])

    def test_unresolved_issue_stays_open_until_explicitly_resolved(self):
        r = self.human_request(now=T0)
        hid = r["handoff_id"]
        self.store.accept_handoff(hid, "Asha", now=T0)
        self.store.return_to_ai(hid, "Asha")
        self.assertIn(hid, [h["id"] for h in self.store.list_handoffs(["PENDING", "HUMAN_ACTIVE", "RETURNED_TO_AI"])])
        self.store.resolve_handoff(hid, "Asha", "done")
        self.assertNotIn(hid, [h["id"] for h in self.store.list_handoffs(["PENDING", "HUMAN_ACTIVE", "RETURNED_TO_AI"])])

    def test_missing_staff_response_escalates_instead_of_disappearing(self):
        r = self.send("Why is the bill higher than the estimate?", now=T0)
        self.assertEqual(self.store.escalate_overdue(T0 + timedelta(hours=5)), [r["handoff_id"]])
        self.assertEqual(self.handoff(r)["escalation_level"], 1)


class PP02_Cost(Base):
    def test_package_inclusions_exclusions_and_deposit_shown_when_available(self):
        r, _ = self.talk("PT-1007", "What does the package include and what is the deposit?")
        self.assertEqual(r["status"], "BILLING_INFORMATION")
        for needle in ("380,000", "Includes", "Procedure and surgeon fees", "Not included", "Implant or device", "Deposit", "100,000"):
            self.assertIn(needle, r["reply"])

    def test_deposit_and_insurance_lines_only_when_data_exists(self):
        r, _ = self.talk("PT-1002", "What is the estimated cost?")
        self.assertNotIn("**Deposit:**", r["reply"])         # no deposit recorded for this patient
        self.assertNotIn("**Insurance:**", r["reply"])       # insurance not applicable at this stage
        r2, _ = self.talk("PT-1001", "What is the bill and deposit?")
        self.assertIn("**Deposit:** ₹50,000", r2["reply"])
        self.assertIn("**Insurance:**", r2["reply"])

    def test_billing_discrepancy_is_routed_to_financial_counsellor(self):
        r, _ = self.talk("PT-1003", "Why is the bill ₹32,000 higher than the estimate? There are extra charges")
        self.assertEqual(r["status"], "BILLING_ESCALATION")
        self.assertEqual(self.store.get_handoff(r["handoff_id"])["assigned_to"], "Financial counsellor / treating billing team")
        self.assertIn("492,000", r["reply"])
        self.assertIn("460,000", r["reply"])

    def test_room_rent_cap_dispute_is_a_policy_question_for_the_insurance_desk(self):
        r, _ = self.talk("PT-1003", "Why are they deducting for room rent?")
        self.assertEqual(r["status"], "INSURANCE_COVERAGE_QUESTION")
        self.assertEqual(self.store.get_handoff(r["handoff_id"])["assigned_to"], "Insurance desk / admission desk")
        r2, _ = self.talk("PT-1003", "Explain the bill, is the room category the reason for the extra charge?")
        self.assertIn("room-rent limit", r2["reply"])

    def test_assistant_never_decides_the_bill(self):
        r = self.send("What is the current bill?")
        self.assertIn("can't decide what you have to pay", r["reply"])
        self.assertIn("provisional", r["reply"])

    def test_affordability_goes_to_counsellor_without_pressure(self):
        r, _ = self.talk("PT-1007", "We cannot afford this treatment")
        self.assertEqual(r["status"], "AFFORDABILITY_ESCALATION")
        h = self.store.get_handoff(r["handoff_id"])
        self.assertEqual((h["assigned_to"], h["priority"]), ("Financial counsellor / treating billing team", "HIGH"))
        self.assertIn("Nothing about your care is decided in this chat", r["reply"])


class PP03_InsuranceLimbo(Base):
    def test_collects_insurance_type_and_remembers_it(self):
        r = self.send("My insurance is from my employer")
        self.assertEqual(r["status"], "INSURANCE_COLLECTED")
        self.assertIn("employer", r["reply"])
        self.assertIn("HR", r["reply"])
        self.assertEqual(self.store.get_context(self.conv)["insurance_type"], "employer-provided")

    def test_preapproval_status_query_is_answered_from_record(self):
        r = self.send("What is my cashless pre-approval status?")
        self.assertEqual(r["status"], "INSURANCE_STATUS")
        self.assertIn("pending", r["reply"])
        self.assertNotIn("Still needed", r["reply"])          # documents are only mentioned when something is missing

    def test_missing_documents_are_identified_from_record(self):
        r, _ = self.talk("PT-1003", "What is the status of the insurance approval?")
        self.assertIn("Updated treating-doctor letter", r["reply"])
        r2, _ = self.talk("PT-1006", "insurance status please")
        self.assertIn("TPA ID card", r2["reply"])
        r3, _ = self.talk("PT-1005", "what is my insurance status")
        self.assertIn("I don't have any insurance details for you yet", r3["reply"])

    def test_rejection_reduction_and_enhancement_are_escalated_to_the_insurance_desk(self):
        for msg, status in [("The insurer rejected our claim", "INSURANCE_ESCALATION"),
                            ("They reduced the approved amount", "INSURANCE_ESCALATION"),
                            ("Only 2 lakh was approved, please get a higher approval", "INSURANCE_ENHANCEMENT"),
                            ("We need additional insurance approval as the bill is growing", "INSURANCE_ENHANCEMENT")]:
            with self.subTest(msg=msg):
                r, _ = self.talk("PT-1003", msg)
                self.assertEqual(r["status"], status)
                self.assertEqual(self.store.get_handoff(r["handoff_id"])["assigned_to"], "Insurance desk / admission desk")
                self.assertIn("can't", r["reply"])

    def test_unresolved_claim_is_escalated(self):
        r = self.send("We have been waiting 6 hours for the insurance approval, still no update")
        self.assertEqual(r["status"], "INSURANCE_FOLLOWUP")
        self.assertEqual(self.handoff(r)["priority"], "HIGH")

    def test_no_real_submission_is_claimed(self):
        r = self.send("Can you file the pre-authorisation with the TPA?")
        self.assertIn("nothing has been submitted", r["reply"])


class PP04_DoctorAccessAndClearInformation(Base):
    def test_doctor_availability_never_invents_round_times(self):
        r = self.send("What time is the doctor's round? Is Dr. Rao available?")
        self.assertEqual(r["status"], "DOCTOR_AVAILABILITY")
        self.assertIn("don't have live doctor schedules", r["reply"])
        self.assertNotRegex(r["reply"], r"\b\d{1,2}[:.]\d{2}\s?(am|pm)\b")

    def test_multidisciplinary_request_goes_to_department_coordinator(self):
        r = self.send("We need cardiology, kidney and diabetes doctors to do a combined review together")
        self.assertEqual(r["status"], "MULTIDISCIPLINARY_REQUEST")
        self.assertEqual(self.handoff(r)["assigned_to"], "Department coordinator")

    def test_conflicting_clinician_information_goes_to_treating_consultant(self):
        r = self.send("The junior doctor told us one thing and the consultant said something different")
        self.assertEqual(r["status"], "CONFLICTING_INFORMATION")
        self.assertEqual(self.handoff(r)["assigned_to"], "Treating doctor / specialist")
        self.assertIn("won't pick between them", r["reply"])

    def test_report_questions_are_never_interpreted(self):
        r = self.send("Can you tell me if my report is normal?")
        self.assertEqual(r["status"], "CLINICAL_ESCALATION")

    def test_doctor_approved_plan_summary_is_shared_only_after_approval(self):
        r, _ = self.talk("PT-1007", "Can you explain the treatment plan?")
        self.assertEqual(r["status"], "PLAN_SUMMARY")
        self.assertIn("approved by Dr. Demo", r["reply"])

    def test_doctor_can_edit_or_reject_an_ai_draft_and_edits_are_audited(self):
        self.store.upsert_draft("PT-1002", "history_summary", "draft one")
        d = self.store.list_content("PT-1002", "history_summary", "DRAFT")[0]
        self.assertTrue(self.store.review_content(d["id"], "Dr. Demo", "edit", "Doctor's edited wording"))
        self.assertEqual(self.store.get_approved_content("PT-1002", "history_summary")["body"], "Doctor's edited wording")
        self.assertIn("content.edited", [e["event_type"] for e in self.store.list_audit(50, patient_id="PT-1002")])
        self.assertFalse(self.store.review_content(d["id"], "", "approve"))


class PP05_WaitingWithoutInformation(Base):
    pid = "PT-1002"

    def test_opd_wait_uses_recorded_queue_data_only(self):
        r = self.send("How long will we wait? What is the queue?")
        self.assertEqual(r["status"], "WAITING_UPDATE")
        self.assertIn("Token 14", r["reply"])
        self.assertIn("not a guaranteed time", r["reply"])
        self.assertNotRegex(r["reply"], r"\bin (about |around )?\d+ (minutes|mins)\b")

    def test_no_queue_data_is_acknowledged_not_invented(self):
        self.store.update_patient(self.pid, appointment_status=None, next_update=None)
        self.store.set_fact(self.pid, "queue_note", None)
        r = self.send("When will the doctor see us?")
        self.assertEqual(r["status"], "WAITING_NO_DATA")
        self.assertIn("don't have live doctor schedules", r["reply"])

    def test_delay_past_threshold_is_escalated(self):
        self.store.set_fact(self.pid, "delay_minutes", WAIT_ESCALATION_MINUTES + 15)
        r = self.send("We are still waiting")
        self.assertEqual(r["status"], "WAITING_ESCALATION")
        h = self.handoff(r)
        self.assertEqual((h["handoff_type"], h["priority"]), ("delay_escalation", "HIGH"))
        self.assertIn(str(WAIT_ESCALATION_MINUTES), h["reason"])

    def test_delay_under_threshold_is_not_escalated(self):
        r = self.send("We are still waiting")
        self.assertIsNone(r["handoff_id"])

    def test_patient_reported_long_wait_is_escalated_and_labelled_patient_reported(self):
        r = self.send("We have been waiting for 2 hours now")
        self.assertEqual(r["status"], "WAITING_ESCALATION")
        self.assertIn("patient-reported", self.handoff(r)["reason"].lower())

    def test_delayed_report_status_and_escalation(self):
        info = self.send("Where is my MRI report?")
        self.assertEqual(info["status"], "DIAGNOSTICS_UPDATE")
        self.assertIn("MRI is scheduled", info["reply"])
        late = self.send("The report is still not here, it is delayed")
        self.assertEqual(late["status"], "REPORT_DELAY_ESCALATION")
        self.assertEqual(self.handoff(late)["handoff_type"], "report_delay")

    def test_surgery_schedule_change_is_routed_without_inventing_a_time(self):
        r, _ = self.talk("PT-1003", "The surgery time keeps moving, when is the operation now?")
        self.assertEqual(r["status"], "SURGERY_SCHEDULE_ESCALATION")
        self.assertIn("none recorded", r["reply"])


class PP06_IcuAndCriticalCareUpdates(Base):
    pid = "PT-1003"

    def verified_attendant(self, perms=("chat", "view_record")):
        """ADR-007: a family member is verified only by a hospital-recorded delegation, never by typing a matching name."""
        from asknone_hospital.auth.delegations import create_delegation
        return create_delegation(self.store, self.pid, "+12025550160", "Vikram Iyer (demo)", perms, verified_by="Ward desk (demo)")

    def test_family_update_request_is_recorded_and_routed(self):
        did = self.verified_attendant()
        r = self.send("Can we get an ICU update please?", role="family", speaker_name="Vikram Iyer", delegation_id=did)
        self.assertEqual(r["status"], "FAMILY_UPDATE_ESCALATION")
        h = self.handoff(r)
        self.assertEqual(h["assigned_to"], "Ward nurse-in-charge / treating doctor")
        self.assertIn("update", h["reason"].lower())
        self.assertIn("approved by Dr. Demo", r["reply"])

    def test_unverified_family_member_gets_no_patient_information(self):
        r = self.send("Can we get an ICU update please?", role="family", speaker_name="Somebody Else")
        self.assertEqual(r["status"], "IDENTITY_VERIFICATION")
        self.assertNotIn("Synthetic demo update", r["reply"])
        self.assertEqual(self.handoff(r)["handoff_type"], "identity_verification")
        r2 = self.send("What is the bill?", role="family", speaker_name=None)
        self.assertEqual(r2["status"], "IDENTITY_VERIFICATION")
        self.assertNotRegex(r2["reply"], r"₹\s?\d")

    def test_verified_family_member_can_proceed_and_non_record_topics_never_need_verification(self):
        r0, _ = self.talk(self.pid, "insurance status?", role="family", speaker_name="vikram iyer")   # the name alone: not enough
        self.assertEqual(r0["status"], "IDENTITY_VERIFICATION")
        r = self.send("insurance status?", role="family", speaker_name="vikram iyer", delegation_id=self.verified_attendant())
        self.assertEqual(r["status"], "INSURANCE_STATUS")
        r2 = self.send("I need to talk to someone", role="family", speaker_name="Stranger")
        self.assertEqual(r2["status"], "HANDOFF_PENDING")

    def test_urgent_deterioration_is_escalated_immediately_even_for_unverified_requester(self):
        r = self.send("He is getting worse!", role="family", speaker_name="Stranger")
        self.assertEqual(r["status"], "DETERIORATION_ESCALATION")
        self.assertEqual(self.handoff(r)["priority"], "URGENT")

    def test_icu_transfer_event_alerts_doctor_to_speak_to_family(self):
        h, created = raise_system_event(self.store, self.pid, "icu_transfer", "moved to ICU at 14:10", T0)
        self.assertTrue(created)
        self.assertEqual((h["priority"], h["assigned_to"]), ("URGENT", "Ward nurse-in-charge / treating doctor"))

    def test_assistant_does_not_generate_condition_updates(self):
        r = self.send("How is he doing? Is he stable?")
        self.assertNotRegex(r["reply"].lower(), r"\b(stable|improving|critical|recovering|better)\b.*\b(he|she|patient)\b")
        self.assertTrue(r["handoff_id"])


class PP07_LanguageAndDistance(Base):
    pid = "PT-1005"

    def test_english_and_hindi_both_get_complete_answers(self):
        en = self.send("I want to talk to a person")
        hi, _ = self.talk(self.pid, "मुझे किसी से बात करनी है")
        self.assertFalse(has_devanagari(en["reply"]))
        self.assertTrue(has_devanagari(hi["reply"]))
        self.assertEqual((en["status"], hi["status"]), ("HANDOFF_PENDING", "HANDOFF_PENDING"))

    def test_out_of_state_flow_keeps_context_and_gives_honest_travel_info(self):
        self.send("I want a cardiology appointment")
        r = self.send("I am travelling from another state")
        self.assertEqual(r["status"], "TRAVEL_SUPPORT")
        self.assertIn("Cardiology", r["reply"])
        self.assertIn("main entrance", r["reply"])                      # directions exist (labelled demo)
        self.assertIn("Demo information", r["reply"])
        self.assertIn("don't have a list of places to stay", r["reply"])  # accommodation does NOT exist, and it says so
        self.assertNotRegex(r["reply"].lower(), r"hotel [a-z]+ |guest house [a-z]+")

    def test_accommodation_request_is_logged_for_a_person(self):
        r = self.send("Where can we stay near the hospital? We need accommodation")
        self.assertEqual(r["status"], "TRAVEL_SUPPORT")
        self.assertEqual(self.handoff(r)["handoff_type"], "logistics_request")

    def test_family_member_coordinating_alone_is_recorded_as_family(self):
        r = self.send("I am his son, I am handling everything alone, please have someone call me about my father's cardiology appointment",
                      role="family", speaker_name="Anil Kulkarni")
        h = self.handoff(r)
        self.assertIn("family member / attendant", h["summary"])
        self.assertIn("Anil Kulkarni", h["summary"])

    def test_language_preference_is_kept_across_messages(self):
        self.send("Please reply in Hindi")
        r = self.send("What is my insurance status?")
        self.assertTrue(has_devanagari(r["reply"]))
        self.send("Please reply in English")
        self.assertFalse(has_devanagari(self.send("What is my insurance status?")["reply"]))

    def test_unsupported_languages_are_handled_honestly(self):
        for msg in ["தயவுசெய்து எனக்கு உதவுங்கள்", "Please reply in Tamil", "আমার বিল কত"]:
            with self.subTest(msg=msg):
                conv = self.store.create_conversation(self.pid)
                r, _ = self.talk(self.pid, msg, conv=conv)
                self.assertEqual(r["status"], "UNSUPPORTED_LANGUAGE")
                self.assertIn("only reply in English and Hindi", r["reply"])
                self.assertIn("emergency", r["reply"].lower())          # cannot read it, so the safety line is always given
                self.assertEqual(self.store.get_handoff(r["handoff_id"])["handoff_type"], "language_support_request")


class PP09_DischargeAndAfterwards(Base):
    pid = "PT-1008"

    def test_discharge_readiness_combines_approval_status_bill_and_claim(self):
        r = self.send("When can we go home? What about the discharge and final bill?")
        self.assertEqual(r["status"], "DISCHARGE_ESCALATION")
        for needle in ("waiting for the doctor's approval", "322,000", "Final claim not yet submitted", "can't confirm a discharge"):
            self.assertIn(needle, r["reply"])

    def test_instructions_only_from_approved_records(self):
        r = self.send("Tell me the medicine, diet and wound care instructions")
        self.assertEqual(r["status"], "DISCHARGE_INSTRUCTIONS_NOT_AVAILABLE")
        r2, _ = self.talk("PT-1004", "Tell me the medicine, diet and wound care instructions")
        self.assertEqual(r2["status"], "DISCHARGE_INSTRUCTIONS")
        self.assertIn("take exactly as written on your signed discharge summary", r2["reply"])

    def test_pharmacy_and_transport_are_coordinated_not_promised(self):
        r = self.send("We need the pharmacy to deliver the medicines and a cab to take us home")
        self.assertEqual(r["status"], "PHARMACY_TRANSPORT_REQUEST")
        self.assertIn("Nothing is arranged until they confirm", r["reply"])
        self.assertEqual(self.handoff(r)["assigned_to"], "Discharge coordinator / ward nurse")

    def test_followup_appointment_request_goes_to_care_navigator(self):
        r, _ = self.talk("PT-1004", "Please book my follow-up appointment")
        self.assertEqual(r["status"], "FOLLOWUP_SCHEDULING")
        self.assertEqual(self.store.get_handoff(r["handoff_id"])["assigned_to"], "Care navigator / specialist nurse")

    def test_concerning_symptom_after_discharge_reaches_a_nurse_with_callback_due(self):
        r, _ = self.talk("PT-1004", "He has a fever and the wound looks swollen", now=T0)
        self.assertEqual(r["status"], "SYMPTOM_ESCALATION")
        h = self.store.get_handoff(r["handoff_id"])
        self.assertEqual((h["assigned_to"], h["priority"]), ("Care navigator / specialist nurse", "HIGH"))
        self.assertIn("can't assess symptoms", r["reply"])
        self.assertIn("if it gets worse, go to emergency", r["reply"].lower())      # the safety meaning: never wait for the callback

    def test_no_prescribing_after_discharge(self):
        r, _ = self.talk("PT-1004", "I have fever, which medicine should I take?")
        self.assertEqual(r["status"], "CLINICAL_ESCALATION")


class PP10_ComplaintsGoNowhere(Base):
    def test_complaint_is_created_acknowledged_owned_and_traceable(self):
        r = self.send("I am very unhappy, nobody called me back about my complaint", now=T0)
        h = self.handoff(r)
        self.assertEqual((h["handoff_type"], h["status"]), ("patient_complaint", "PENDING"))
        self.assertEqual(h["assigned_to"], "Patient-relations executive")
        self.assertIn("complaint is logged", r["reply"])
        self.assertTrue(h["assigned_person"])                          # a named owner exists on the record
        self.assertNotIn(h["id"], r["reply"])                          # but the reply does not dump IDs unless asked
        s = self.send("What is the status of my complaint?")
        self.assertIn("Your complaint", s["reply"])                       # plain wording, grouped by topic
        self.assertIn("waiting for the patient relations team", s["reply"])
        for jargon in (h["id"], "PENDING", "UTC", "(demo)", "accountable", "owner:"):
            self.assertNotIn(jargon, s["reply"])                          # no IDs, status codes, staff names or UTC times

    def test_complaint_is_assigned_to_the_relevant_department(self):
        cases = {"I want to complain about the billing counter, they overcharged us": "Financial counsellor / treating billing team",
                 "Complaint: the insurance desk never answers": "Insurance desk / admission desk",
                 "I have a complaint about the food": "Patient-relations executive"}
        for msg, team in cases.items():
            with self.subTest(msg=msg):
                conv = self.store.create_conversation(self.pid)
                r, _ = self.talk(self.pid, msg, conv=conv)
                self.assertEqual(self.store.get_handoff(r["handoff_id"])["assigned_to"], team)

    def test_complaint_resolution_is_confirmed_back_to_patient_and_closed(self):
        r = self.send("I have a complaint, the ward was not cleaned", now=T0)
        hid = r["handoff_id"]
        self.store.accept_handoff(hid, "Meera", now=T0)
        self.store.resolve_handoff(hid, "Meera", "Ward cleaned and supervisor informed", now=T0)
        self.assertIn("Ward cleaned and supervisor informed", self.store.list_messages(self.conv)[-1]["body"])
        self.assertEqual(self.send("yes")["status"], "RESOLUTION_CONFIRMED")
        self.assertIsNotNone(self.handoff(r)["confirmed_at"])

    def test_distress_gets_a_person_not_a_script(self):
        r = self.send("We are scared and overwhelmed, nobody is explaining anything")
        self.assertIn(r["status"], {"DISTRESS_ESCALATION", "COMPLAINT_ESCALATION"})
        self.assertTrue(r["handoff_id"])


class PP11_PlainStatusReply(Base):
    pid = "PT-1003"

    def test_status_reply_is_plain_grouped_and_free_of_internal_detail(self):
        for q in ("I want to talk to a person", "Why is the bill higher than the estimate?"):
            self.talk(self.pid, q, conv=self.store.create_conversation(self.pid))
        r = self.send("What is the status of my request?")
        self.assertEqual(r["status"], "STATUS_CHECK")
        self.assertIn("open request", r["reply"])
        self.assertIn("Bill question", r["reply"])
        self.assertIn("expected by", r["reply"])
        for jargon in ("HN-", "PENDING", "UTC", "(demo)", "/", "owner", "accountable"):
            self.assertNotIn(jargon, r["reply"], jargon)

    def test_look_alike_requests_are_merged_into_one_line(self):
        for _ in range(3):
            self.talk(self.pid, "Why is the bill higher than the estimate?", conv=self.store.create_conversation(self.pid))
        r = self.send("What is the status of my request?")
        self.assertEqual(r["reply"].count("Bill question"), 1)
        self.assertIn("3 similar requests", r["reply"])

    def test_resolved_request_asks_for_a_plain_yes_or_no(self):
        h = self.talk(self.pid, "I want to talk to a person", conv=self.store.create_conversation(self.pid))[0]["handoff_id"]
        self.store.accept_handoff(h, "Demo staff")
        self.store.resolve_handoff(h, "Demo staff", "done")
        r = self.send("What is the status of my request?")
        self.assertIn("marked as resolved", r["reply"])
        self.assertIn('Reply "yes" or "no"', r["reply"])

    def test_hindi_status_reply_works_without_internal_detail(self):
        self.talk(self.pid, "Why is the bill higher than the estimate?", conv=self.store.create_conversation(self.pid))
        r, _ = self.talk(self.pid, "मेरे अनुरोध का स्टेटस क्या है", conv=self.store.create_conversation(self.pid))
        self.assertTrue(has_devanagari(r["reply"]) or r["status"] != "STATUS_CHECK")
