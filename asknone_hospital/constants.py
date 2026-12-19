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

OPEN_STATUSES = ("PENDING", "HUMAN_ACTIVE", "RETURNED_TO_AI")


# ---------------------------------------------------------------------------
# Hospital-specific values moved to the hospital manifest (ADR-008): config/hospitals/demo-hospital/manifest.json.
# Core code reads them from the Store's HospitalConfig (store.hospital). The names below are a READ-ONLY compatibility view of
# the bundled DEMO manifest, in the old shapes, for existing callers and tests. They never follow ASKNONE_HOSPITAL_CONFIG, so
# new code must not use them.
# ---------------------------------------------------------------------------
from types import MappingProxyType as _ro                                     # noqa: E402
from .hospital_config import default as _default_manifest                     # noqa: E402

_DEMO = _default_manifest()
STAGE_OWNERS = _ro(dict(_DEMO.stage_owners))
DEMO_STAFF = _ro(dict(_DEMO.teams))
ESCALATION_CHAIN = list(_DEMO.escalation_chain)
ESCALATED_SLA_MINUTES = _DEMO.escalated_sla_minutes
HANDOFF_PROFILES = _ro(dict(_DEMO.profiles))
FALLBACK_PROFILE = _DEMO.fallback_profile
BILL_OVERRUN_PERCENT = _DEMO.bill_overrun_percent
WAIT_ESCALATION_MINUTES = _DEMO.wait_escalation_minutes
FOLLOWUP_DAYS = _DEMO.followup_days
LANGUAGES_SUPPORTED = _DEMO.languages
DEMO_HOSPITAL_INFO = _ro(dict(_DEMO.hospital_info))
