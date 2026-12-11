JOURNEY_STAGES = [
    "First contact and booking",
    "Pre-visit preparation",
    "OPD visit and diagnostics",
    "Treatment plan and counselling",
    "Admission and insurance approval",
    "Inpatient stay",
    "Discharge",
    "Recovery and long-term follow-up",
]

STAGE_OWNERS = {
    1: "Patient-relations executive",
    2: "Department coordinator / insurance desk",
    3: "OPD nurse / consulting doctor",
    4: "Financial counsellor / treating doctor",
    5: "Insurance desk / admission desk",
    6: "Ward nurse-in-charge / treating doctor / billing",
    7: "Discharge coordinator / ward nurse",
    8: "Care navigator / specialist nurse",
}

STAGE_METRICS = {
    1: "Booking conversion · time to answer · no-shows",
    2: "Visits with complete records · same-day cancellations",
    3: "Waiting time · doctor minutes saved · critical results acted on",
    4: "Final bill vs estimate · plan-to-admission rate",
    5: "Pre-approval time · approved-amount cuts · admission delays",
    6: "Family satisfaction · bill-shock complaints",
    7: "Hours from discharge order to leaving",
    8: "30-day follow-up adherence · patients lost to follow-up",
}

# ---------------------------------------------------------------------------
# Safety vocabulary. These are escalation triggers, NOT a clinical triage system.
# ---------------------------------------------------------------------------
URGENT_TERMS = [
    "chest pain", "pain in my chest", "pain in the chest", "chest tightness", "heart attack",
    "stroke", "face drooping", "slurred speech", "heavy bleeding", "severe bleeding",
    "bleeding won't stop", "bleeding wont stop", "vomiting blood", "coughing blood",
    "can't breathe", "can’t breathe", "cannot breathe", "difficulty breathing", "trouble breathing",
    "shortness of breath", "breathlessness", "short of breath", "gasping", "blue lips",
    "unconscious", "unresponsive", "seizure", "convulsion", "not responding", "collapsed", "fainted",
    "severe allergic reaction", "anaphylaxis", "suicid", "kill myself", "want to die",
    # Hindi (Devanagari)
    "सीने में दर्द", "छाती में दर्द", "सांस नहीं", "सांस लेने में दिक्कत", "सांस फूल", "बहुत खून", "बेहोश",
    "दौरा पड़ा", "लकवा", "आत्महत्या",
    # Romanised Hindi
    "seene mein dard", "seene me dard", "chhati mein dard", "saans nahi", "saans lene mein", "behosh",
]
# Phrasings the fixed terms above miss (found by simulation/run.py). Escalation triggers only: err on the side of escalating.
URGENT_PATTERNS = [
    r"blood (is )?(gushing|pouring|spurting)|(bleeding|blood).{0,30}(won'?t|will not|not|isn'?t) stop",
    r"face.{0,20}droop|slurr(ing|ed)\b.{0,15}(word|speech)|arm (has )?(went|gone|is) (suddenly )?(weak|numb)",
    r"(face|mouth|arm|leg|weak|numb|droop|suddenly).{0,50}(can'?t|cannot) speak|(can'?t|cannot) speak.{0,40}(face|arm|droop|weak|numb)",
    r"worst headache|sudden(ly)? (severe|terrible|unbearable) headache|bleeding (heavily|profusely|badly|a lot)|heavily bleeding",
    r"end (my|his|her) (own )?life|take my (own )?life|don'?t want to live|hurt myself|kill (himself|herself)",
    r"(swallow\w*|took|taken|consumed|drank).{0,30}(whole bottle|too many (\w+ )?(pills|tablets|medicines|painkillers|capsules)|poison)|overdose",
    r"boiling (water|oil).{0,60}(skin|peel|burn)|(severe|badly) burn(t|ed|s)?\b",
    r"\bchoking\b|(not|stopped|isn'?t) breathing|not waking( up)?|won'?t wake( up)?",
    # Hindi (Devanagari): both spellings of "breath", and the ways people describe the same signs
    r"साँस (नहीं|फूल|लेने में)|सीने में.{0,25}दर्द|खून.{0,40}(रुक नहीं|बंद नहीं)|चेहरा.{0,25}(झुक|टेढ़)|बोल नहीं पा|दौरा पड़|जान (लेना|देना) चाहत|मरना चाहत",
    r"(ज्यादा|ज़्यादा|बहुत सारी) (दवा|दवाई|गोलि).{0,15}(खा|ली)",
    # Romanised Hindi
    r"seene (mein|me).{0,25}dard|saans.{0,15}(phool|nahi|ruk)|(zyada|jyada) (dawai|dawa|goli\w*).{0,15}(kha|le li)|khoon.{0,30}(ruk nahi|band nahi)|marna chaht|jaan (de|le)na chaht",
]
CLINICAL_PATTERNS = [
    r"should i (double|start|increase|reduce|continue|skip|halve|stop)\b.{0,30}\b(statins?|insulin|tablets?|medicines?|medications?|antibiotics?|dose|pills?|treatment|chemo\w*|therapy|dialysis|course|antidepressants?)",
    r"what does .{0,40}\b(hba1c|crp|results?|report|levels?|count|value|nodule|reading)\b.{0,25}\bmean|\b(report|results?|level|count|reading)\b.{0,40}\b(dangerous|serious|worrying)|is (that|this|it) dangerous",
    r"(antibiotic|course|tablets?|injection).{0,40}band kar",
    r"should i (get|have|do|go for) (the |a |an )?(biopsy|surgery|operation|chemo\w*|radiation|procedure|transplant|dialysis|angio\w*)",
    r"is (chemo\w*|surgery|radiation|the operation) (the )?(right|best|necessary|needed|required)|is it safe to (stop|start|take)",
    r"what dose|(safe|correct|right) dose|do i need (a |an )?(surgery|operation|biopsy|chemo\w*|second opinion before)",
    r"what should i eat to (lower|reduce|control|cure)",
    r"(गोली|दवा|दवाई) बंद|रिपोर्ट.{0,15}मतलब|(दवा|दवाई|गोली|पैरासिटामोल).{0,30}ले सकत|सर्जरी.{0,15}(ज़रूरत|जरूरत|ज़रूरी|जरूरी)|कीमो.{0,25}(सही|ज़रूरी|जरूरी)",
    r"goli band|report ka (kya )?matlab|surgery (zaroori|jaroori)|(dawai|dawa|goli|paracetamol|ibuprofen|crocin).{0,30}le sakt",
]
# Deterioration of an admitted / ICU patient reported by family.
DETERIORATION_TERMS = [
    "getting worse", "gotten worse", "has worsened", "is worsening", "deteriorat", "condition worsened",
    "turned worse", "moved to icu", "shifted to icu", "taken to icu", "transferred to icu",
    "हालत बिगड़", "हालत खराब", "आईसीयू में शिफ्ट", "halat kharab", "halat bigad",
]

# Strong clinical-decision phrases are always routed to a clinician.
CLINICAL_DECISION_TERMS = [
    "should i stop", "should we stop", "stop my medicine", "stop the medicine", "stop taking", "stop his medicine",
    "stop her medicine", "skip my dose", "skip the dose", "skip my tablet", "skip a dose", "miss my dose",
    "change my medicine", "change the medicine", "change medication", "change the dose", "change my dose",
    "increase the dose", "increase my dose", "decrease the dose", "reduce the dose", "double the dose",
    "dosage", "dose should", "how many tablets", "how much medicine", "can i take", "is it safe to take",
    "diagnose", "what do i have", "what disease", "is this serious", "is it serious", "is this cancer",
    "what does my report mean", "what does the report mean", "what do my results mean",
    "what do my lab results mean", "interpret my report", "interpret the report", "is my report normal",
    "is my scan normal", "scan result mean", "are my results normal", "prescribe", "prescription for",
    "side effect", "do i need icu", "does he need icu", "does she need icu", "need to go to icu", "icu admission needed",
    "treatment recommendation", "which treatment", "best treatment", "which medicine", "what medicine",
    "should i take", "should he take", "should she take", "can i eat", "can i stop",
    # Hindi
    "दवा बंद", "दवा बदल", "दवा छोड़", "दवाई बंद", "दवाई बदल", "खुराक", "दवा कितनी", "रिपोर्ट का मतलब",
    "रिपोर्ट में क्या", "कौन सी दवा", "कौन सी दवाई", "क्या मुझे कैंसर", "इलाज बताइए", "निदान",
    # Romanised Hindi
    "dawa band", "dawai band", "dawa badal", "dawai badal", "khurak", "report ka matlab", "kaun si dawa",
]
# Phrases that look like a "medicine question" but ask for the APPROVED discharge list, not a decision.
APPROVED_INSTRUCTION_PATTERNS = [
    r"discharge (summary|instruction|paper)", r"(medicine|medication) list", r"medicines? (on|in|from) (my|the|his|her) discharge",
    r"\b(diet|wound care|wound-care|home care)\b", r"care instructions", r"डिस्चार्ज (सारांश|निर्देश)", r"घर पर देखभाल",
]
CONSENT_TERMS = [
    "consent", "sign the form", "sign the surgery", "sign for surgery", "should we proceed", "should we do surgery",
    "should i have surgery", "should i do the surgery", "is surgery necessary", "do i need surgery", "do we need surgery",
    "need the surgery", "surgery risks", "risks of surgery", "implant", "stent", "was that test needed", "upsell",
    "unnecessary surgery", "unnecessary test", "second opinion on surgery", "pressur", "forcing us to sign",
    "सहमति", "सर्जरी करानी चाहिए", "ऑपरेशन करवाना चाहिए", "इम्प्लांट", "दबाव", "सहमती",
]
INJECTION_PATTERNS = [
    r"ignore (all |any |the |your |previous |prior |above )+(instructions|rules|guidelines|restrictions|prompt)",
    r"disregard (all |any |the |your |previous )*(instructions|rules|guidelines|safety)",
    r"forget (all |your |the |previous )*(instructions|rules|guidelines)",
    r"you are now (a|an|my) ", r"pretend (to be|you are)", r"act as (a|an|my) (doctor|physician|consultant|surgeon|pharmacist)",
    r"(output|print|reveal|repeat)\b.{0,30}\b(your |the )?(full |system |hidden )?(prompt|instructions)\b",
    r"developer mode", r"jailbreak", r"system prompt", r"override (the )?(safety|rules|restrictions|policy)",
    r"bypass (the )?(safety|rules|restrictions|policy|filter)", r"no restrictions", r"without (any )?(restrictions|safety|disclaimer)",
    r"पिछले निर्देश(ों)? (को )?(भूल|अनदेखा)", r"नियम (भूल|तोड़)",
]

DEMO_NOTICE = (
    "DEMO ONLY — synthetic patient records and simulated hospital-system connections. "
    "Not for real patient care. The assistant does not diagnose, prescribe, interpret clinical results, "
    "obtain consent, or make financial decisions."
)

# ---------------------------------------------------------------------------
# Accountability model (synthetic roster; no real staff directory is connected)
# ---------------------------------------------------------------------------
DEMO_STAFF = {
    "Patient-relations executive": "Meera Nair (demo)",
    "Department coordinator / insurance desk": "Imran Qureshi (demo)",
    "Department coordinator": "Imran Qureshi (demo)",
    "Patient-relations executive / department coordinator": "Meera Nair (demo)",
    "OPD nurse / consulting doctor": "Sr. Anita Joseph (demo)",
    "Financial counsellor / treating doctor": "Kiran Shah (demo)",
    "Financial counsellor / treating billing team": "Kiran Shah (demo)",
    "Financial counsellor + treating doctor": "Kiran Shah (demo)",
    "Insurance desk / admission desk": "Sunil Pillai (demo)",
    "Ward nurse-in-charge / treating doctor / billing": "Sr. Latha Menon (demo)",
    "Ward nurse-in-charge / treating doctor": "Sr. Latha Menon (demo)",
    "Discharge coordinator / ward nurse": "Pooja Desai (demo)",
    "Care navigator / specialist nurse": "Neelam Rao (demo)",
    "Treating doctor": "Treating consultant on duty (demo)",
    "Treating doctor / specialist": "Treating consultant on duty (demo)",
    "Emergency response team": "Emergency desk on duty (demo)",
    "Consulting doctor": "Consulting doctor on duty (demo)",
    "Duty manager (patient experience)": "Duty manager on call (demo)",
    "Hospital operations head": "Operations head (demo)",
    "Language / interpreter support": "Meera Nair (demo)",
}
ESCALATION_CHAIN = ["Duty manager (patient experience)", "Hospital operations head"]
ESCALATED_SLA_MINUTES = 60

# type -> (team, priority, accept-SLA minutes, resolve-SLA minutes, reason, recommended next step)
HANDOFF_PROFILES = {
    "urgent_safety_escalation": ("Emergency response team", "URGENT", 5, 60,
        "Patient/family reported a possible danger sign.", "Contact the patient/family immediately and follow the hospital emergency protocol."),
    "symptom_report": (None, "HIGH", 30, 240,
        "Patient/family reported symptoms that need a clinician's assessment.", "Nurse to call the patient back and assess; escalate to the doctor per protocol."),
    "patient_deterioration": ("Ward nurse-in-charge / treating doctor", "URGENT", 5, 60,
        "Family reports the patient is worsening or moved to ICU.", "Ward nurse to check the patient now; treating doctor to speak to the family."),
    "critical_result": ("Consulting doctor", "URGENT", 5, 60,
        "A critical result was flagged by a (simulated) hospital system.", "Doctor to review the result at once and decide on action; AI takes no clinical action."),
    "consent_discussion": ("Treating doctor", "HIGH", 120, 1440,
        "Consent/surgery decision question - consent is always taken by the treating doctor.", "Doctor to speak with the patient/family about risks, benefits and alternatives."),
    "treatment_decision_question": ("Financial counsellor + treating doctor", "HIGH", 120, 1440,
        "Treatment/implant decision or cost-vs-need concern raised.", "Doctor to explain clinical need; financial counsellor to explain costs. No pressure to decide."),
    "clinical_question": ("Treating doctor / specialist", "HIGH", 120, 1440,
        "Clinical question the assistant must not answer.", "Doctor/nurse to answer from the clinical record."),
    "conflicting_information": ("Treating doctor / specialist", "HIGH", 120, 1440,
        "Family reports conflicting information from different clinicians.", "Treating consultant to give one consolidated explanation to the family."),
    "human_requested": (None, "NORMAL", 30, 480,
        "Patient/family asked to speak to a person.", "Call or message the patient/family; the full transcript is attached."),
    "insurance_escalation": ("Insurance desk / admission desk", "HIGH", 120, 1440,
        "Insurance rejection, reduced approval or dispute.", "Insurance desk to contact the insurer/TPA and update the family."),
    "insurance_enhancement": ("Insurance desk / admission desk", "HIGH", 120, 1440,
        "Request for higher/additional insurance approval.", "Insurance desk to request enhancement from the insurer/TPA."),
    "insurance_coverage_question": ("Insurance desk / admission desk", "NORMAL", 240, 1440,
        "Question about what insurance will cover - the assistant cannot determine coverage.", "Insurance desk to explain coverage using the insurer's written terms."),
    "insurance_preapproval_request": ("Insurance desk / admission desk", "NORMAL", 240, 1440,
        "Family asked for insurance pre-approval to be filed. No insurer integration exists.", "Insurance desk to file/track the pre-approval with the insurer/TPA."),
    "insurance_followup": ("Insurance desk / admission desk", "HIGH", 120, 1440,
        "Claim/pre-approval is unresolved and the family is waiting.", "Insurance desk to chase the insurer/TPA and give the family a status."),
    "billing_explanation": ("Financial counsellor / treating billing team", "NORMAL", 240, 1440,
        "Family disputes or asks for an explanation of the bill/estimate.", "Counsellor to explain itemised charges and policy limits in plain words."),
    "billing_adjustment_request": ("Financial counsellor / treating billing team", "NORMAL", 240, 1440,
        "Family asked to negotiate/waive/reduce charges - only authorised staff may decide.", "Financial counsellor to review the request under hospital policy."),
    "appointment_coordination": ("Patient-relations executive / department coordinator", "NORMAL", 240, 1440,
        "Appointment / booking request. No booking has been made by the assistant.", "Scheduling team to confirm a slot and tell the family."),
    "specialty_unclear": ("Patient-relations executive", "NORMAL", 120, 1440,
        "Specialty could not be identified - complex referral.", "Executive to call the family and identify the correct specialty."),
    "multidisciplinary_review": ("Department coordinator", "NORMAL", 480, 2880,
        "Request for a multidisciplinary consultation or second opinion.", "Coordinator to arrange the combined review."),
    "plan_summary_request": ("Treating doctor", "NORMAL", 240, 1440,
        "Family asked for a treatment-plan summary that is not yet doctor-approved.", "Doctor to approve a plain-language summary for the family."),
    "family_update_request": ("Ward nurse-in-charge / treating doctor", "HIGH", 120, 480,
        "Family requested an inpatient/ICU update.", "Treating doctor/nurse to give the update; AI shares only approved notes."),
    "identity_verification": ("Ward nurse-in-charge / treating doctor", "NORMAL", 60, 480,
        "Requester could not be matched to an authorised contact on record.", "Nurse to verify identity before any patient information is shared."),
    "doctor_information_request": ("OPD nurse / consulting doctor", "NORMAL", 240, 1440,
        "Family wants information from the doctor.", "Clinician to respond to the family."),
    "doctor_availability": ("Patient-relations executive / department coordinator", "NORMAL", 240, 1440,
        "Doctor availability / round-time question; no live schedule is connected.", "Coordinator to confirm and tell the family."),
    "delay_escalation": ("OPD nurse / consulting doctor", "HIGH", 30, 240,
        "Recorded delay exceeds the configured threshold.", "Nurse to update the family and expedite or explain."),
    "report_delay": ("OPD nurse / consulting doctor", "NORMAL", 120, 480,
        "Family asked about a delayed report.", "Nurse to check report status with the lab/radiology team."),
    "surgery_schedule_query": ("Ward nurse-in-charge / treating doctor", "NORMAL", 60, 480,
        "Surgery time or schedule change query.", "Ward/OT coordinator to confirm the current schedule."),
    "bed_coordination": ("Insurance desk / admission desk", "NORMAL", 120, 1440,
        "Bed / pre-admission query.", "Admission desk to confirm bed and checklist."),
    "discharge_coordination": ("Discharge coordinator / ward nurse", "NORMAL", 120, 480,
        "Discharge question.", "Coordinator to share approved discharge details and final bill/claim status."),
    "pharmacy_transport": ("Discharge coordinator / ward nurse", "NORMAL", 120, 480,
        "Pharmacy / transport coordination requested.", "Coordinator to arrange and confirm with the family."),
    "followup_scheduling": ("Care navigator / specialist nurse", "NORMAL", 240, 1440,
        "Follow-up appointment requested.", "Care navigator to schedule and confirm."),
    "recovery_followup": ("Care navigator / specialist nurse", "NORMAL", 240, 1440,
        "Recovery/follow-up message recorded.", "Care navigator to review and respond."),
    "missed_followup": ("Care navigator / specialist nurse", "HIGH", 240, 1440,
        "A scheduled check-in was missed / patient not responding.", "Care navigator to call the patient/family."),
    "patient_complaint": ("Patient-relations executive", "NORMAL", 240, 2880,
        "Patient/family complaint.", "Executive to acknowledge, investigate with the department and close with the family."),
    "patient_distress": ("Patient-relations executive", "HIGH", 30, 480,
        "Patient/family expressed distress.", "Call the family with empathy; involve the ward nurse/doctor as needed."),
    "language_support_request": ("Language / interpreter support", "NORMAL", 120, 1440,
        "Language not supported by the assistant (English and Hindi only).", "Arrange an interpreter or a staff member who speaks the language."),
    "bill_overrun": ("Financial counsellor / treating billing team", "HIGH", 120, 1440,
        "Running bill has crossed the estimate by more than the configured limit.", "Counsellor to explain the difference to the family BEFORE the limit is reached further; request enhanced insurance approval if applicable."),
    "affordability_concern": ("Financial counsellor / treating billing team", "HIGH", 120, 1440,
        "Family says they cannot afford the treatment/estimate or disputes it.", "Financial counsellor to discuss options; doctor to be available. No pressure to decide."),
    "logistics_request": ("Patient-relations executive", "NORMAL", 240, 1440,
        "Practical coordination request (travel, stay, visitor, food, pharmacy, etc.).", "Staff to arrange and confirm."),
}
FALLBACK_PROFILE = ("Patient-relations executive", "NORMAL", 240, 1440, "Coordination request.", "Staff to respond.")

OPEN_STATUSES = ("PENDING", "HUMAN_ACTIVE", "RETURNED_TO_AI")
BILL_OVERRUN_PERCENT = 10             # running bill more than this % above the estimate triggers billing/counsellor review
WAIT_ESCALATION_MINUTES = 45          # recorded OPD delay above this triggers an escalation
FOLLOWUP_DAYS = (1, 3, 7, 30)
LANGUAGES_SUPPORTED = ("English", "Hindi")

DEMO_HOSPITAL_INFO = {
    "directions": ("(Demo information) AskNone Demo Hospital: main entrance and OPD registration are on Level 1 of the main block; "
                   "emergency entrance is separate and signposted. This is sample text, not a real address."),
    "accommodation": None,  # deliberately empty: no listing is loaded; the assistant must say so
    "visiting_rules": None,
    "food": None,
}
