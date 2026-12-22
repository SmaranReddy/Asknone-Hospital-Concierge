from datetime import datetime, timedelta

DEMO_PATIENTS = [
    {
        "id": "PT-1001", "name": "Aditi Menon", "age": 46, "language": "English",
        "hospital": "AskNone Demo Hospital", "specialty": "Cardiology",
        "stage": 5, "owner": "Insurance desk / admission desk", "family_contact": "Rohan Menon",
        "visit_date": "03 Dec 2026, 09:30", "appointment_status": "Admitted for planned care",
        "insurance_status": "Cashless pre-approval pending", "insurance_detail": "Insurer has acknowledged the request. Awaiting approval update; no further document is currently marked as missing.",
        "estimate_inr": 240000, "running_bill_inr": 258000,
        "bill_note": "₹18,000 in additional consumables are awaiting billing-desk review. This is a provisional running figure, not a final bill.",
        "next_update": "Insurance desk update due by 12:30 PM", "last_doctor_update": "No new doctor-approved family update has been posted.",
        "journey_note": "Pre-authorisation is being tracked. The admission desk remains the accountable team for this coordination issue.",
    },
    {
        "id": "PT-1002", "name": "Kabir Sethi", "age": 58, "language": "Hindi",
        "hospital": "AskNone Demo Hospital", "specialty": "Neuro Sciences",
        "stage": 3, "owner": "OPD nurse / consulting doctor", "family_contact": "Neha Sethi",
        "visit_date": "03 Dec 2026, 11:15", "appointment_status": "Checked in; waiting for consultation",
        "insurance_status": "Not applicable at this stage", "insurance_detail": "Insurance details will be reviewed if admission or a covered procedure is planned.",
        "estimate_inr": 10000, "running_bill_inr": 1500,
        "bill_note": "Estimate = neurology consultation ₹1,500 + plain MRI brain ₹8,500 (demo data). ₹1,500 is billed so far at check-in; the MRI is added once the scan is done.",
        "next_update": "OPD queue update due by 11:45 AM", "last_doctor_update": "The treating team has not yet posted a family update.",
        "journey_note": "The family is waiting for the consultation and needs a clear queue update.",
    },
    {
        "id": "PT-1003", "name": "Sara Iyer", "age": 35, "language": "English",
        "hospital": "AskNone Demo Hospital", "specialty": "Oncology",
        "stage": 6, "owner": "Ward nurse-in-charge / treating doctor / billing", "family_contact": "Vikram Iyer",
        "visit_date": "Inpatient stay · Day 2", "appointment_status": "Currently admitted",
        "insurance_status": "Cashless approved with a provisional limit", "insurance_detail": "The insurer has approved an initial amount. Any request for a higher approved amount must be reviewed by the insurance desk.",
        "estimate_inr": 460000, "running_bill_inr": 492000,
        "bill_note": "The running bill is ₹32,000 above the current estimate. The billing team must verify itemised charges and applicable policy limits.",
        "next_update": "Ward-family update due by 6:00 PM", "last_doctor_update": "The treating team has not yet approved a new family update for today.",
        "journey_note": "Ward coordination, family updates and running-bill visibility are active for this demo record.",
    },
    {
        "id": "PT-1004", "name": "Dev Malhotra", "age": 29, "language": "English",
        "hospital": "AskNone Demo Hospital", "specialty": "Orthopaedics",
        "stage": 8, "owner": "Care navigator / specialist nurse", "family_contact": "Priya Malhotra",
        "visit_date": "Discharged · 01 Dec 2026", "appointment_status": "Post-discharge follow-up active",
        "insurance_status": "Final claim submitted", "insurance_detail": "The final claim has been submitted in the demo record. The insurance desk owns any insurer query.",
        "estimate_inr": 125000, "running_bill_inr": 129500,
        "bill_note": "Final bill is available in the demo record. Any charge dispute must go to the billing team.",
        "next_update": "Recovery check-in scheduled for 04 Dec 2026", "last_doctor_update": "Follow-up instructions are available only as the approved discharge summary in this demo.",
        "journey_note": "The care navigator tracks follow-up check-ins and escalates missed milestones.",
    },
    {
        "id": "PT-1005", "name": "Meera Kulkarni", "age": 52, "language": "English",
        "hospital": "AskNone Demo Hospital", "specialty": "Cardiology (enquiry)",
        "stage": 1, "owner": "Patient-relations executive", "family_contact": "Anil Kulkarni",
        "visit_date": "No appointment yet", "appointment_status": "New enquiry; no appointment booked",
        "insurance_status": None, "insurance_detail": None,
        "estimate_inr": None, "running_bill_inr": None, "bill_note": None,
        "next_update": None, "last_doctor_update": "No clinical updates exist for this enquiry.",
        "journey_note": "New enquiry from another state. No records, estimate or insurance details have been recorded yet.",
    },
    {
        "id": "PT-1006", "name": "Arjun Rao", "age": 61, "language": "English",
        "hospital": "AskNone Demo Hospital", "specialty": "Oncology",
        "stage": 2, "owner": "Department coordinator / insurance desk", "family_contact": "Lakshmi Rao",
        "visit_date": "05 Dec 2026, 10:00", "appointment_status": "OPD appointment confirmed for 05 Dec 2026, 10:00 (demo record)",
        "insurance_status": "Employer cover reported; not yet verified",
        "insurance_detail": "The family reports employer-provided cover. The insurance desk has not yet verified it.",
        "estimate_inr": None, "running_bill_inr": None, "bill_note": None,
        "next_update": "Pre-visit checklist reminder due 04 Dec 2026", "last_doctor_update": "No clinical updates exist yet.",
        "journey_note": "Out-of-town family preparing for a first oncology OPD visit.",
    },
    {
        "id": "PT-1007", "name": "Farida Khan", "age": 54, "language": "Hindi",
        "hospital": "AskNone Demo Hospital", "specialty": "Cardiology",
        "stage": 4, "owner": "Financial counsellor / treating doctor", "family_contact": "Imran Khan",
        "visit_date": "02 Dec 2026 (consultation done)", "appointment_status": "Counselling in progress",
        "insurance_status": "Pre-authorisation not yet filed",
        "insurance_detail": "The insurance desk will file the pre-authorisation after the family confirms the plan with the doctor.",
        "estimate_inr": 380000, "running_bill_inr": 0,
        "bill_note": "Package estimate prepared by the financial counsellor (demo data). An implant, if used, is priced separately from the package.",
        "next_update": "Financial counsellor meeting on 04 Dec 2026, 11:00", "last_doctor_update": "A doctor-approved plan summary is available.",
        "journey_note": "The doctor has explained the plan; the family is reviewing cost and cover.",
    },
    {
        "id": "PT-1008", "name": "Rahul Verma", "age": 67, "language": "English",
        "hospital": "AskNone Demo Hospital", "specialty": "Cardiology",
        "stage": 7, "owner": "Discharge coordinator / ward nurse", "family_contact": "Sunita Verma",
        "visit_date": "Inpatient · discharge being planned", "appointment_status": "Discharge planned; awaiting doctor approval of the summary",
        "insurance_status": "Final claim not yet submitted",
        "insurance_detail": "The final claim will be submitted after the doctor approves the discharge summary and the final bill is ready.",
        "estimate_inr": 310000, "running_bill_inr": 322000,
        "bill_note": "The final bill is being prepared (demo data). The billing team will explain any difference from the estimate.",
        "next_update": "Discharge coordinator update due by 4:00 PM", "last_doctor_update": "The doctor has not yet approved the discharge summary.",
        "journey_note": "Discharge preparation: summary approval, final bill, pharmacy and transport are being coordinated.",
    },
]

# Extra synthetic facts per patient (stored in the patient_facts table). A missing key means "no data recorded".
PATIENT_FACTS = {
    "PT-1001": {
        "deposit_inr": 50000,
        "package_inclusions": ["Room and nursing for the planned stay", "Surgeon and anaesthesia fees", "Standard OT charges"],
        "package_exclusions": ["Consumables beyond the package", "Room upgrade", "Unplanned ICU days", "Medicines outside the package"],
        "insurance_missing_docs": [],
        "bed_note": "Bed allocated: Ward 4B (demo record). Pre-admission checklist is complete.",
    },
    "PT-1002": {
        "delay_minutes": 30,
        "queue_note": "Token 14 · 3 patients ahead as of the last queue sync at 11:20 AM (demo data). This is a recorded status, not a guaranteed time.",
        "diagnostics_note": "MRI is scheduled for 12:30 PM (demo data). The report-ready alert is sent once the radiology team uploads it.",
        "package_inclusions": ["OPD consultation (₹1,500)", "MRI brain, plain scan (₹8,500)"],
        "package_exclusions": ["Contrast MRI or other tests the doctor orders after the consultation", "Admission charges"],
    },
    "PT-1003": {
        "package_inclusions": ["Ward stay and nursing", "Scheduled chemotherapy cycle charges"],
        "package_exclusions": ["Consumables beyond the package", "Unplanned ICU days", "Room category above the policy limit"],
        "room_rent_note": "The recorded room category may exceed the policy's room-rent limit. The billing team must verify this (demo data).",
        "insurance_missing_docs": ["Updated treating-doctor letter for the enhanced approval"],
        "surgery_note": None,
    },
    "PT-1004": {
        "package_inclusions": ["Surgery, implant and ward stay as per the final bill"],
        "package_exclusions": ["Physiotherapy sessions after discharge"],
        "insurance_missing_docs": [],
    },
    "PT-1005": {},
    "PT-1006": {
        "insurance_missing_docs": ["Employer letter / TPA ID card copy", "Photo ID"],
        "travel_note": "The family has reported travelling from another city (patient-reported, not verified).",
    },
    "PT-1007": {
        "deposit_inr": 100000,
        "estimate_type": "package",
        "package_inclusions": ["Procedure and surgeon fees", "OT and anaesthesia charges", "Ward stay for the planned days", "Standard medicines in the package"],
        "package_exclusions": ["Implant or device (priced separately by brand)", "Unplanned ICU days", "Extra days beyond the plan", "Room above the policy's room-rent limit"],
        "insurance_missing_docs": ["Doctor's treatment-plan letter (available after the plan is confirmed)"],
    },
    "PT-1008": {
        "package_inclusions": ["Procedure and ward stay as per the estimate"],
        "package_exclusions": ["Consumables beyond the package", "Extra days beyond the plan"],
        "insurance_missing_docs": [],
        "pharmacy_note": "Pharmacy collection or delivery is arranged by the discharge coordinator once the summary is approved.",
    },
}

# Clinical content. Only APPROVED rows may ever be shown to a patient/family. Authors/approvers are synthetic.
SEED_CONTENT = [
    {"patient_id": "PT-1003", "kind": "family_update", "status": "APPROVED", "source": "doctor_note", "author": "Dr. Demo (synthetic)",
     "reviewed_by": "Dr. Demo (synthetic)",
     "body": "[Synthetic demo update] The morning ward round is complete. The treating team will update the family again by 6:00 PM."},
    {"patient_id": "PT-1007", "kind": "plan_summary", "status": "APPROVED", "source": "ai_draft", "author": "AskNone draft",
     "reviewed_by": "Dr. Demo (synthetic)",
     "body": "[Synthetic demo summary, approved by the treating doctor] The doctor has recommended a planned procedure and has explained it to you. "
             "Please use the counselling meeting to ask about risks, alternatives and timing. Consent is taken by the doctor only."},
    {"patient_id": "PT-1004", "kind": "discharge_instructions", "status": "APPROVED", "source": "doctor_note", "author": "Dr. Demo (synthetic)",
     "reviewed_by": "Dr. Demo (synthetic)",
     "body": "[Synthetic demo content, approved by the treating doctor] Medicines: take exactly as written on your signed discharge summary. "
             "Diet: as listed on the summary. Wound care: follow the dressing instructions on the summary; the nurse will check at follow-up. "
             "Contact the care navigator for any question."},
    {"patient_id": "PT-1008", "kind": "discharge_summary", "status": "DRAFT", "source": "ai_draft", "author": "AskNone draft",
     "reviewed_by": None,
     "body": "[DRAFT - awaiting doctor approval] Discharge summary draft prepared from the recorded admission details for the treating doctor to review, edit or reject."},
]

# (patient_id, day, due_date, status, reported_text)
SEED_FOLLOWUPS = [
    ("PT-1004", 1, "2026-12-02", "COMPLETED", "Patient-reported: no concerns (recorded verbatim by the care navigator)."),
    ("PT-1004", 3, "2026-12-04", "SCHEDULED", None),
    ("PT-1004", 7, "2026-12-08", "SCHEDULED", None),
    ("PT-1004", 30, "2027-01-03", "SCHEDULED", None),
]

# MOCK doctor-recorded prescriptions (demo). Only a doctor records medicines (StaffScope.prescribe, prescriptions.write); the chat
# reads them back verbatim and never prescribes, changes or explains one. Ordinary generic medicines, typed as a doctor would.
# Nothing for patients no doctor has seen yet: PT-1005 (stage 1 enquiry), PT-1006 (stage 2, first OPD on 05 Dec) and PT-1002
# (stage 3, still waiting for the consultation). Dates are plain ISO days so shift_dates moves them with the pilot day.
_DR = ("ST-009", "Dr. Arjun Menon (demo)")
SEED_PRESCRIPTIONS = [
    {"patient_id": pid, "medicine": med, "instructions": ins, "prescribed_by": _DR[0], "prescribed_by_name": _DR[1],
     "prescribed_at": at, "status": status, "source_ref": ref}
    for pid, med, ins, at, status, ref in [
        ("PT-1001", "Aspirin 75 mg", "1 tablet once a day after breakfast. Continue until review.", "2026-11-28", "ACTIVE", "OPD visit 28 Nov 2026"),
        ("PT-1001", "Atorvastatin 20 mg", "1 tablet at night after dinner. Continue until review.", "2026-11-28", "ACTIVE", "OPD visit 28 Nov 2026"),
        ("PT-1001", "Metoprolol 25 mg", "1 tablet twice a day, morning and night, after food.", "2026-11-28", "ACTIVE", "OPD visit 28 Nov 2026"),
        # earlier visits (before the story's day): a patient waiting for today's consultation, and one preparing for a first oncology visit
        ("PT-1002", "Amlodipine 5 mg", "1 tablet once a day in the morning. Continue until review.", "2026-10-15", "ACTIVE", "Earlier OPD visit 15 Oct 2026"),
        ("PT-1002", "Vitamin B12 1500 mcg", "1 tablet once a day after breakfast for 3 months.", "2026-10-15", "ACTIVE", "Earlier OPD visit 15 Oct 2026"),
        ("PT-1006", "Pantoprazole 40 mg", "1 tablet before breakfast on an empty stomach.", "2026-11-10", "ACTIVE", "Earlier OPD visit 10 Nov 2026"),
        ("PT-1006", "Calcium with Vitamin D3", "1 tablet after lunch.", "2026-11-10", "ACTIVE", "Earlier OPD visit 10 Nov 2026"),
        ("PT-1003", "Ondansetron 4 mg", "1 tablet 30 minutes before chemotherapy, then every 8 hours if nausea, for 3 days.", "2026-12-02", "ACTIVE", "Ward round, inpatient day 1"),
        ("PT-1003", "Pantoprazole 40 mg", "1 tablet before breakfast, on an empty stomach.", "2026-12-02", "ACTIVE", "Ward round, inpatient day 1"),
        ("PT-1004", "Paracetamol 650 mg", "1 tablet three times a day after food for 5 days.", "2026-12-01", "ACTIVE", "Discharge prescription"),
        ("PT-1004", "Amoxicillin 500 mg", "1 capsule three times a day for 5 days. Complete the course.", "2026-12-01", "ACTIVE", "Discharge prescription"),
        ("PT-1004", "Calcium with Vitamin D3", "1 tablet after lunch for 30 days.", "2026-12-01", "ACTIVE", "Discharge prescription"),
        ("PT-1004", "Pantoprazole 40 mg", "1 tablet before breakfast during the hospital stay.", "2026-11-28", "STOPPED", "Inpatient chart"),
        ("PT-1007", "Aspirin 75 mg", "1 tablet once a day after lunch.", "2026-12-02", "ACTIVE", "OPD consultation 02 Dec 2026"),
        ("PT-1007", "Atorvastatin 40 mg", "1 tablet at night after dinner.", "2026-12-02", "ACTIVE", "OPD consultation 02 Dec 2026"),
        ("PT-1007", "Clopidogrel 75 mg", "1 tablet once a day after breakfast.", "2026-12-02", "ACTIVE", "OPD consultation 02 Dec 2026"),
        ("PT-1008", "Aspirin 75 mg", "1 tablet once a day after lunch.", "2026-11-30", "ACTIVE", "Ward round"),
        ("PT-1008", "Atorvastatin 40 mg", "1 tablet at night after dinner.", "2026-11-30", "ACTIVE", "Ward round"),
        ("PT-1008", "Metoprolol 25 mg", "1 tablet twice a day, morning and night, after food.", "2026-11-30", "ACTIVE", "Ward round"),
        ("PT-1008", "Pantoprazole 40 mg", "1 tablet before breakfast.", "2026-11-30", "ACTIVE", "Ward round"),
    ]
]

PREP_ITEMS = ["Photo ID", "Insurance / employer-cover details", "Previous reports", "Previous prescriptions", "Short history questionnaire", "Test-preparation instructions acknowledged"]
SEED_PREP = {"PT-1006": {"Photo ID": "PENDING", "Insurance / employer-cover details": "PATIENT_REPORTED",
                         "Previous reports": "PENDING", "Previous prescriptions": "PENDING",
                         "Short history questionnaire": "PENDING", "Test-preparation instructions acknowledged": "PENDING"}}

STAGE_TASKS = {
    1: ["Route enquiry to the correct specialty", "Capture booking preference", "Collect existing reports and prescriptions"],
    2: ["Send department-approved test preparation", "Collect insurance / employer-cover details", "Coordinate travel or attendant support if needed"],
    3: ["Share live OPD queue updates", "Prepare history summary for doctor review", "Route critical results to the consulting doctor"],
    4: ["Share doctor-approved plain-language plan summary", "Prepare package vs itemised estimate", "Arrange multidisciplinary review if requested"],
    5: ["Track cashless pre-authorisation", "Chase missing documents with the family", "Share deposit and pre-admission checklist"],
    6: ["Share doctor-approved family updates", "Track running bill against estimate", "Route ward, ICU or billing concerns to accountable staff"],
    7: ["Coordinate doctor-approved discharge summary", "Track final bill and final claim", "Arrange pharmacy, transport and follow-up"],
    8: ["Run day 1, 3, 7 and 30 check-ins", "Track follow-up adherence", "Escalate missed check-ins or reported concerns"],
}

SAMPLE_APPROVED_PREP = (
    "Department-approved preparation note: Please bring previous reports, current prescription list, "
    "insurance card and photo ID. Follow any test-specific instructions already provided by your department. "
    "For questions about stopping or changing medicines, contact the treating clinician; this assistant cannot advise on medication changes."
)


# ---------------------------------------------------------------------------------------------------------------------------------
# The records above were written for a demo day, 3 Dec 2026. For a pilot that runs later, ASKNONE_SEED_DATES_TODAY=1 moves every date in
# them by the same number of days so "today" in the story is the day the database is seeded (the story keeps its order and gaps).
import copy
import re
from datetime import date

SEED_ANCHOR = date(2026, 12, 3)
_DMY = re.compile(r"\b(\d{2}) ([A-Z][a-z]{2}) (20\d\d)\b")
_ISO = re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b")


def shift_dates(obj, days: int):
    """A copy of `obj` (strings, lists, tuples, dicts) with '03 Dec 2026' and '2026-12-04' dates moved by `days`. Dict keys are kept."""
    if isinstance(obj, str):
        def dmy(m):
            try:
                return f"{datetime.strptime(m.group(0), '%d %b %Y').date() + timedelta(days=days):%d %b %Y}"
            except ValueError:
                return m.group(0)

        def iso(m):
            try:
                return (date(int(m.group(1)), int(m.group(2)), int(m.group(3))) + timedelta(days=days)).isoformat()
            except ValueError:
                return m.group(0)
        return _ISO.sub(iso, _DMY.sub(dmy, obj))
    if isinstance(obj, dict):
        return {k: shift_dates(v, days) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return type(obj)(shift_dates(v, days) for v in obj)
    return copy.copy(obj)
