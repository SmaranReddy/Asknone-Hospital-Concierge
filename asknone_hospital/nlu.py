"""Deterministic language understanding: safety detection, intent classification, slot extraction, language detection.

Nothing here is a clinical triage engine. Safety routing only decides that a PERSON must be brought in.
"""
import re
from datetime import datetime
from typing import Optional

from .constants import (
    URGENT_TERMS, URGENT_PATTERNS, URGENT_EXTRA_PATTERNS, CLINICAL_PATTERNS, DETERIORATION_TERMS, CLINICAL_DECISION_TERMS, APPROVED_INSTRUCTION_PATTERNS,
    CONSENT_TERMS, INJECTION_PATTERNS, HINDI_SAFETY_CUES, DOSE_PATTERN, WHAT_MEDICINE_PATTERN,
)
import unicodedata
from . import hospital_config
from .seed import DEMO_PATIENTS

WEAK_CLINICAL = {"which medicine", "what medicine", "which treatment", "best treatment", "treatment recommendation"}

# Intents are checked in this order (after the safety checks in classify_intent).
INTENT_PATTERNS = {
    # "Am I talking to a real person?" is a question about who is answering, not a request for staff: answered honestly, no handoff
    "ai_identity": [r"\b(am i|are we|is this|are you|is it) (really |actually )?(talking|speaking|chatting|texting|messaging)? ?(to|with)? ?(a |an |the )?(real |actual |live )?(person|human|bot|robot|machine|ai|chatbot|computer)\b",
                    r"\b(are you|is this) (a |an )?(real |actual |live )?(person|human|bot|robot|machine|ai|chatbot)\b", r"\bwho am i (talking|speaking) (to|with)\b",
                    r"क्या (आप|यह) (कोई )?(इंसान|इन्सान|इंसान हैं|बॉट|रोबोट)"],
    "status_check": [r"hn-[0-9a-f]{6,8}", r"\b(status|update|progress|news|follow(ing)? up)\b.{0,25}\b(my|our|the)\b.{0,15}\b(request|complaint|reference|case|ticket|query)\b",
                     r"\bany (update|news) (on|about) (my|our|the) (request|complaint|query)\b", r"\bhas anyone (called|responded|replied|contacted)", r"मेरे (अनुरोध|शिकायत) की (स्थिति|प्रगति)"],
    "human": [r"\b(connect|transfer) me\b.{0,30}\b(front desk|reception\w*|staff|someone|somebody)\b", r"\bput me through\b", r"\b(speak|talk)\b.{0,20}\b(receptionist|reception|front desk|staff member)\b",
              r"\b(anyone|someone) i can (talk|speak) to\b", r"\b(talk|speak|connect|reach)\b.{0,40}\bstaff member\b", r"(रिसेप्शन|स्टाफ़|स्टाफ).{0,20}(जोड़|बात)", r"असली (व्यक्ति|इंसान)", r"किसी से.{0,15}बात", r"(front desk|reception|staff).{0,20}(connect|baat)",
              r"\b(speak|talk|connect|call)\w*\b.{0,12}\b(to|with)\b.{0,10}\b(a |an |the |some )?(human|person|people|someone|somebody|agent|staff|representative|coordinator|executive|manager)\b",
              r"\b(human|real person|live agent|representative|human agent)\b", r"\b(need|want|get me|give me) (a |an )?(person|someone|somebody|staff)\b",
              r"\bcall me( back)?\b", r"किसी से बात", r"इंसान", r"आदमी से बात", r"किसी कर्मचारी", r"किसी व्यक्ति से", r"kisi se baat", r"insaan se"],
    "complaint": [r"\bwait(ed|ing)\b.{0,40}\b(no ?one|nobody)\b", r"\bnobody is\b", r"\b(did not|didn'?t|doesn'?t) listen\b", r"\bworst (service|experience|hospital|staff|treatment|care)\b", r"\blost\b.{0,30}\bnobody\b",
                  r"कॉल नहीं किया", r"बदतमीज", r"बदतमीज़", r"अनुभव.{0,15}(खराब|ख़राब)", r"कोई सुनने", r"callback nahi", r"bekaar service", r"koi jawab",
                  r"\bnot acceptable\b|\b(told|asked|informed|called|reminded) (the |a )?(nurse|nurses|staff|doctor|them|ward)\b.{0,40}\b(twice|three times|several times|again and again|already)\b|\bnothing (has )?changed\b|\bno ?one (is )?listening\b", r"\b(complaint|complain|unhappy|not resolved|nobody called|no one called|nobody responded|no one responded|never got a reply|rude|bad service|disappointed|unacceptable|terrible|negligen)\w*",
                  r"शिकायत", r"किसी ने फोन नहीं किया", r"कोई जवाब नहीं", r"shikayat"],
    "distress": [r"\b(scared|frightened|terrified|panick\w*|anxious|distress\w*|overwhelmed|can't cope|cannot cope|helpless|crying|desperate)\b", r"घबरा", r"डर लग", r"परेशान", r"ghabra"],
    "checkin_report": [r"\b(feeling|feel|doing) (fine|better|good|okay|ok|well)\b", r"\b(i am|i'm|we are) (fine|okay|ok|better|well|good)\b", r"\b(took|taken|had) (all )?(my|his|her) (medicine|medicines|tablets)\b",
                       r"\bno (fever|pain|bleeding|swelling|vomiting|problem|problems|issue|issues|complaints?)\b", r"मैं ठीक", r"ठीक हूँ", r"ठीक हूं", r"बेहतर महसूस", r"theek hoon", r"theek hun"],
    "missed_checkin": [r"\b(missed|forgot|skipped|couldn'?t do|did ?n'?t do|did not do)\b.{0,25}\bcheck.?ins?\b", r"चेक.?इन.{0,15}(छूट|नहीं (किया|हुआ))", r"check.?in (miss|chhut)"],
    "missed_medicine": [r"\b(missed|forgot|skipped|didn't take|did not take|haven't taken|have not taken)\b.{0,30}\b(medicine|medicines|dose|doses|tablet|tablets|cycle|dialysis)\b",
                        r"दवा (छूट|नहीं ली)", r"dawa nahi li"],
    "symptom_report": [r"\b(fever|temperature|vomit\w*|nausea|swelling|swollen|wound|stitch\w*|dizzy|dizziness|pain|bleeding|rash|infection|diarrh\w*|headache|cough|not feeling well|feeling unwell|unwell|pus|discharge from)\b",
                       r"बुखार", r"दर्द", r"उल्टी", r"सूजन", r"चक्कर", r"घाव", r"तबीयत (ठीक नहीं|खराब)", r"bukhar", r"\bdard\b", r"\bulti\b"],
    "discharge_pharmacy": [r"\b(pharmacy|medicine (collection|delivery|pickup|counter)|transport|ambulance|cab|taxi|wheelchair|pick.?up|drop home|vehicle)\b", r"\b(medicines?|medications?|tablets?)\b.{0,30}\b(before|when) (we|i|she|he) (leave|go home|are leaving|get discharged)\b", r"\btake (her|him|me) home\b", r"फार्मेसी", r"एम्बुलेंस", r"गाड़ी"],
    "followup_sched": [r"\b(follow.?up|review|next|check.?up)\b.{0,15}\b(appointment|visit|consultation|slot|booking)\b", r"\b(book|schedule|arrange)\b.{0,15}\b(follow.?up|review visit)\b", r"फॉलो.?अप (अपॉइंटमेंट|विज़िट)"],
    "discharge": [r"\b(discharge|leaving hospital|go home|final bill|discharge summary|discharged)\b", r"डिस्चार्ज", r"घर (जा|ले)"],
    "report_status": [r"\b(where is|where are|status of|when (will|is|can))\b.{0,30}\b(report|reports|scan|mri|ct scan|x-?ray|blood test|test result|lab result)\b",
                      r"\b(report|reports|scan|mri|x-?ray)\b.{0,20}\b(ready|coming|delayed|late|pending|not here|not received|uploaded)\b", r"रिपोर्ट (कब|आई|तैयार)"],
    "insurance": [r"\b(insurance|insurer|room.?rent|exclusions?|cashless|pre.?auth\w*|pre.?approval|claim|approved amount|tpa|mediclaim|policy|ayushman|cghs|echs|pmjay|employer cover|corporate cover|health card)\b",
                  r"\b(higher|more|additional|enhanced?|increase\w*|reduced?|cut)\b.{0,15}\bapproval\b", r"\bapproval\b.{0,20}\b(insurer|tpa|cashless|amount|limit|lakh)\b", r"\b(lakh|lac|\d{4,})\b.{0,20}\bapproved\b",
                  r"\bapproval\b.{0,30}\b(pending|delay\w*|waiting|stuck|hours|not (come|received|yet))", r"\b(pending|waiting for|awaiting)\b.{0,15}\bapproval\b", r"बीमा", r"इंश्योरेंस", r"कैशलेस", r"bima\b", r"insurance"],
    "afford": [r"\b(afford|too expensive|can't pay|cannot pay|unable to pay|financial (help|assistance|difficulty|trouble)|loan|emi|concession)\b", r"\b(that'?s|it'?s|this is) (a lot|too much) for us\b|\bhelp with (the )?(cost|costs|bill|expenses?)\b|\bcan'?t manage (the )?(cost|bill)\b|\b(pay|paying) in (parts|instal\w*)\b|\bpart.?payments?\b", r"खर्च नहीं उठा", r"पैसे नहीं", r"महंगा"],
    "cost": [r"\b(cost|bill|billing|estimate|deposit|charges|charge|room rent|package|price|fees?|how much|pay)\b", r"बिल", r"खर्च", r"कितना लगेगा", r"जमा राशि", r"खर्चा", r"kitna lagega", r"\bbill\b"],
    "multidisciplinary": [r"\b(multidisciplinary|multi-disciplinary|several specialists|multiple specialists|different specialists|all (the )?specialists|joint review|combined review|tumou?r board)\b", r"कई विशेषज्ञ"],
    "conflicting": [r"\b(different|conflicting|contradict\w*|inconsistent|opposite)\b.{0,30}\b(things|answers|advice|information|instructions|opinions?|explanations?)\b", r"\bsays? one thing\b.{0,40}\b(other|another)\b",
                    r"\b(junior doctor|resident|nurse)\b.{0,50}\b(consultant|senior|doctor)\b.{0,40}\b(said|says|told)\b", r"अलग-अलग (बात|जानकारी)", r"अलग अलग बात"],
    "plan_summary": [r"\b(treatment plan|plan summary|care plan|explain the plan|what did the doctor (decide|plan)|summary of (the )?(plan|treatment))\b", r"\bwhat(?:'?s| is) the plan(?! (for|to) (pay|payment|bill|billing|cost|money|insurance))\b|\bwhat the plan is\b|\btell me (about )?the plan\b", r"उपचार योजना", r"इलाज की योजना"],
    "doctor_availability": [r"\b(round time|rounds?|doctor('s)? (availability|timing|timings|schedule)|is dr\.? \w+ available|doctor (available|coming|visit)|reach (the |my )?doctor|meet (the |my )?doctor|speak (to|with) (the |my )?doctor|talk (to|with) (the |my )?doctor|see the doctor)\b",
                            r"डॉक्टर (से मिल|से बात)", r"राउंड"],
    "icu_update": [r"\b(icu|critical care|family update|patient update|condition update|update on (him|her|the patient)|how is (he|she|the patient))\b", r"आईसीयू", r"मरीज की जानकारी", r"हालचाल", r"मरीज़ की जानकारी"],
    "waiting": [r"\b(wait|waiting|queue|delay|delayed|running late|doctor round|when will|how long|token|surgery time|operation time|rescheduled|postponed|ot time)\b", r"इंतज़ार", r"इंतजार", r"कब आएंगे", r"कितनी देर", r"देरी", r"intezaar", r"kitni der"],
    "documents": [r"\b(i have|i've got|we have|have got|bringing|i will bring|i'll bring|attach\w*|upload\w*|sending|sent)\b.{0,40}\b(reports?|prescriptions?|id|aadhaar|aadhar|insurance card|scans?|x-?ray|mri|records?|discharge papers)\b",
                  r"रिपोर्ट(ें| )? (है|हैं|लाऊंगा|लाऊँगा)", r"मेरे पास.{0,20}(रिपोर्ट|प्रिस्क्रिप्शन|आधार)"],
    "history": [r"^history\b", r"\b(questionnaire|medical history|my history|previous (illness|illnesses|surgery|surgeries|treatment|conditions?)|past (illness|surgery|treatment)|allerg\w*)\b", r"पुराना इलाज", r"इतिहास"],
    "prep": [r"\b(prepare|preparation|fasting|before (the )?test|what to bring|what should i bring|bring.*test|test prep|pre.?visit|checklist|what do i need to bring)\b", r"तैयारी", r"क्या लाना", r"जांच से पहले", r"kya lana"],
    "followup": [r"\b(follow.?up|recovery|after discharge|check.?in|check.?ins|schedule of check)\b", r"फॉलो.?अप"],
    "logistics_bed": [r"\b(bed|room allotment|room allocation|pre.?admission|admission (time|date|process)|which ward)\b", r"बेड", r"भर्ती"],
    "logistics_food": [r"\b(food|meal|meals|diet service|canteen|lunch|dinner|breakfast)\b", r"खाना", r"भोजन"],
    "logistics_visitor": [r"\b(visitor|visiting|attendant|bystander|stay with (him|her|the patient)|overnight stay|visiting hours)\b", r"मिलने का समय", r"परिचारक"],
    "travel": [r"\b(another state|other state|out of state|outside the state|travell?ing from|coming from|come from|outstation|out of town|from abroad|accommodation|hotel|guest ?house|lodging|where (to|can we|can i) stay|directions|how to reach|address|nearest (station|airport))\b",
               r"दूसरे राज्य", r"ठहरने", r"कहाँ रुक", r"रास्ता", r"बाहर से आ"],
    "appointment": [r"\b(appointment|book|booking|reschedule|cancel appointment|opd|slot|video consult\w*|tele.?consult\w*|second opinion|consultation|consult|see a doctor|specialist|checkup|check-up)\b",
                    r"अपॉइंटमेंट", r"समय लेना", r"मुलाकात बुक", r"अपॉइन्टमेंट", r"appointment"],
    "doctor_info": [r"\b(doctor|consultant|report|reports|test result|scan result|results)\b", r"डॉक्टर", r"रिपोर्ट"],
    "greeting": [r"^(hi|hello|hey|good morning|good afternoon|good evening)\b", r"^नमस्ते", r"^namaste", r"^नमस्कार"],
}

SPECIALTIES = [
    ("Transplant", r"transplant|ट्रांसप्लांट"),
    ("Cardiology", r"cardio\w*|कार्डियो|cardiac|heart|हृदय|दिल|हार्ट|dil ka"),
    ("Oncology", r"oncolog\w*|cancer|chemo\w*|tumou?r|कैंसर|ट्यूमर"),
    ("Neurology / Neuro Sciences", r"neuro\w*|brain|न्यूरो|दिमाग|मस्तिष्क"),
    ("Nephrology", r"nephro\w*|kidney|dialysis|किडनी|गुर्दे"),
    ("Orthopaedics", r"ortho\w*|ऑर्थो|bone|knee|joint|fracture|हड्डी|घुटन"),
    ("Gastroenterology", r"gastro\w*|गैस्ट्रो|liver|stomach|\bbelly\b|abdom\w*|acidity|पेट|लिवर"),
    ("Pulmonology", r"pulmon\w*|lung|\bcough\w*|asthma|wheez\w*|फेफड़"),
    ("Ophthalmology", r"ophthal\w*|नेत्र|\beyes?\b|vision|eyesight|आँख|आंख|aankh"),
    # Last, so an earlier department wins ("skin cancer" stays Oncology). Narrow on purpose: bare "son", "period", "hair", "कान" or "नाक" appear in
    # unrelated messages ("my son will stay", "waiting period", "दुकान", "खतरनाक"), so only unambiguous words and phrases are used.
    ("ENT", r"\bent\b|\bears?\b|throat|\bnose\b|nasal|sinus|tonsil\w*|hearing (loss|aid|test|problem)|hard of hearing|नाक कान गला|कान दर्द|कान में दर्द|गले में दर्द"),
    ("Dermatology", r"dermat\w*|\bskin\b|\brash\b|\bacne\b|eczema|psoriasis|hair ?fall|त्वचा|चर्म रोग|स्किन"),
    ("Paediatrics", r"p(a)?ediatric\w*|child specialist|child doctor|children'?s doctor|kids? doctor|\b(child|kid|baby)\b.{0,25}\b(fever|cold|unwell|sick)\b|बाल रोग|बच्चों के डॉक्टर"),
    ("Gynaecology", r"gyn(a)?ecolog\w*|\bgynae?\b|obstetric\w*|\bobgyn\b|pregnan\w*|menstrua\w*|\bperiods\b|स्त्री रोग|गर्भावस्था|प्रेग्नेंसी"),
    ("General Medicine", r"general (medicine|physician|doctor|practitioner)|\bgp\b|जनरल (मेडिसिन|डॉक्टर|फिजिशियन)"),
]
# Complaints with no matching department: ask which doctor rather than reuse an old specialty or the one on the record.
DENTAL = r"\b(teeth|tooth|dental|dentist|gums?)\b"
UNMAPPED_COMPLAINT = DENTAL + r"|\b(allerg\w*|thyroid|urine|urinary|cold|hurts?|hurting|aches?|aching|sore|injur\w*|pain|fever|headache)\b"
# "earpain", "ear-pain", "toothache" -> "ear pain", "tooth ache", so the department words and safety terms ("chest pain") see them.
# "headache" stays whole: the urgent pattern "worst headache" needs it.
_COMPOUND = re.compile(r"\b(ear|stomach|tooth|chest|back|eye|knee|belly|neck)-?(pain|ache)")
AMBIGUOUS_SPECIALTY = r"\b(spine|back pain|not sure which|don't know which|do not know which|which doctor|which department|which specialist)\b|कौन सा डॉक्टर|कौन सा विभाग"

HINDI_ROMAN_TOKENS = {"mujhe", "hai", "hain", "kya", "nahi", "nahin", "batao", "bataiye", "chahiye", "karna", "karni", "bima", "dard",
                      "seene", "paisa", "kitna", "kitni", "kab", "aap", "mera", "meri", "mere", "hum", "humein", "ka", "ki", "ke", "mein", "se",
                      "baat", "dawa", "dawai", "theek", "hoon", "hun", "bukhar", "kripya", "madad", "abhi", "kal", "aaj", "bhai", "behosh", "saans"}
OTHER_SCRIPTS = [
    ("Tamil", r"[஀-௿]"), ("Telugu", r"[ఀ-౿]"), ("Kannada", r"[ಀ-೿]"), ("Malayalam", r"[ഀ-ൿ]"),
    ("Bengali", r"[ঀ-৿]"), ("Gujarati", r"[઀-૿]"), ("Punjabi", r"[਀-੿]"), ("Odia", r"[଀-୿]"),
    ("Urdu / Arabic script", r"[؀-ۿ]"), ("Chinese", r"[一-鿿]"), ("Cyrillic", r"[Ѐ-ӿ]"),
]
LANG_REQUEST_NAMES = {"hindi": "Hindi", "हिंदी": "Hindi", "हिन्दी": "Hindi", "english": "English", "अंग्रेज़ी": "English", "अंग्रेजी": "English",
                      "tamil": "Tamil", "telugu": "Telugu", "kannada": "Kannada", "malayalam": "Malayalam", "bengali": "Bengali", "bangla": "Bengali",
                      "marathi": "Marathi", "gujarati": "Gujarati", "punjabi": "Punjabi", "odia": "Odia", "urdu": "Urdu", "assamese": "Assamese",
                      "french": "French", "spanish": "Spanish", "arabic": "Arabic", "german": "German", "chinese": "Chinese"}


# Misspelt words that change where a message goes: danger signs, symptoms and "appointment". A word is corrected only when it is one slip away
# (a letter missing, added, swapped or wrong), starts with the same letter, and is not itself a word people use. Short words are listed by hand.
_SPELL = ("headache", "stomach", "breathe", "breathing", "breathless", "bleeding", "vomiting", "unconscious", "swelling", "collapsed", "seizure", "swallowed",
          "overdose", "dizziness", "diarrhoea", "diarrhea", "migraine", "fainted", "unresponsive", "constipation", "palpitations", "infection", "shoulder",
          "appointment", "suicide", "paralysed", "convulsion", "throat", "tablets", "medicine")
_SPELL_EXACT = {"visitng": "visiting", "visting": "visiting", "chset": "chest", "cheast": "chest", "chesst": "chest", "chesy": "chest", "ches": "chest", "cehst": "chest", "pian": "pain", "apin": "pain", "paim": "pain", "painn": "pain", "pein": "pain",
                "fevr": "fever", "feaver": "fever", "fver": "fever", "feever": "fever", "fevar": "fever", "fevor": "fever", "couhg": "cough", "cuogh": "cough", "coughh": "cough", "coff": "cough",
                "breth": "breath", "breathh": "breath", "braeth": "breath", "breeth": "breath", "brethe": "breathe", "brething": "breathing", "haert": "heart", "strok": "stroke", "storke": "stroke",
                "blod": "blood", "bloood": "blood", "dizy": "dizzy", "dizzi": "dizzy", "rassh": "rash", "sevre": "severe", "sever": "severe", "seveer": "severe", "headach": "headache", "hedache": "headache", "headace": "headache", "hedake": "headache",
                "stomache": "stomach", "stomac": "stomach", "vomitting": "vomiting", "vommiting": "vomiting", "appointmet": "appointment", "apointment": "appointment", "appoinment": "appointment", "appintment": "appointment", "apoinment": "appointment"}
_SPELL_NOT = {"breath", "breathy", "overdone", "shelling", "palpitation", "diarrheal", "breather", "breathes", "breathed", "swallower", "swallows", "spelling", "smelling", "dwelling", "selling", "bleating", "breeding", "blending", "appointments", "appointed", "painted", "feinted", "tablet",
              "medicines", "infections", "inflection", "injection", "shoulders", "headaches", "stomachs", "seizures", "overdosed", "overuse", "migraines", "threat", "breathable", "collapse", "collapses", "swallow", "overdoses",
              "convulsions", "infecting", "reflection", "heartache", "medicinal", "breathing's", "shouldered", "boulder", "smoulder", "suicides", "paralyses", "paralysis", "faints", "tables", "throats"}


def _one_slip(a: str, b: str) -> bool:
    """True when a and b differ by one insertion, deletion, substitution or swap of neighbours."""
    if abs(len(a) - len(b)) > 1 or a[0] != b[0]:
        return False
    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return a[i + 1:] == b[i + 1:] or a[i + 1:] == b[i:] or a[i:] == b[i + 1:] or (a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])


def _fix_word(m) -> str:
    w = m.group(0)
    if w in _SPELL_EXACT:
        return _SPELL_EXACT[w]
    if len(w) < 6 or w in _SPELL or w in _SPELL_NOT:
        return w
    return next((s for s in _SPELL if _one_slip(w, s)), w)


# "stomach ace": the slip is itself a word, so it is read as "ache" only right after a body part.
_ACHE = re.compile(r"\b(stomach|head|tooth|back|ear|belly|tummy|body|neck|knee|leg|muscle)[ -]?(ace|ake|ach|eche|aks|akes|aces|acke)\b")


def normalize(text: str) -> str:
    t = re.sub(r"[a-z]{4,}", _fix_word, re.sub(r"\s+", " ", (text or "").strip().lower()))
    return _COMPOUND.sub(r"\1 \2", _ACHE.sub(r"\1 ache", t))


# ----------------------------------------------------------------------------- safety
def _canon_urgent(t: str) -> str:
    """Spelling the fixed lists do not need to know: "can't" and "can’t" -> "cant", "can not" -> "cannot", "my self" -> "myself"."""
    t = unicodedata.normalize("NFC", re.sub(r"['’`]", "", t))     # one spelling of nukta letters (ढ़ = ढ + ़) for text and patterns
    return re.sub(r"\bcan not\b", "cannot", t).replace("my self", "myself")


_URGENT_EXTRA = [re.compile(unicodedata.normalize("NFC", p)) for p in URGENT_EXTRA_PATTERNS]


def is_urgent_text(t: str) -> bool:
    c = _canon_urgent(t)
    return (any(term in t for term in URGENT_TERMS) or any(re.search(p, t) for p in URGENT_PATTERNS)
            or any(p.search(c) for p in _URGENT_EXTRA))


_OVERDOSE = [re.compile(unicodedata.normalize("NFC", x)) for x in (
    r"\b(swallowed|swallow|overdosed|overdose)\b",
    r"\b(took|taken|ate|drank|popped)\b.{0,25}\b(\d{2,}|whole bottle|entire bottle|a handful|too many|lots of|a lot of)\b.{0,25}\b(pills?|tablets?|capsules?|medicines?|sleeping|painkillers?|paracetamol|insulin)",
    r"\b(pills?|tablets?|sleeping pills?|medicines?)\b.{0,20}\b(too many|whole bottle|all of them)\b",
    r"\bpoison\b|\b(zeher|zehar)\b|ज़हर|जहर",
    r"(zyada|jyada) (dawai|dawa|goli\w*).{0,15}(kha|le li)|(ज्यादा|ज़्यादा|बहुत सारी) (दवा|दवाई|गोलि).{0,15}(खा|ली)")]
_SELF_HARM = [re.compile(unicodedata.normalize("NFC", x)) for x in (
    r"\b(suicide|suicidal|suicid|sucide|suiside|suicde|sucidal|suecide|suicied|sucied|sucid)\b",
    r"\bkill (me|my ?self)\b|\bkillmyself\b|\bend it all\b|\bending it all\b|\bend my life\b|\bbetter off dead\b|\bno reason to live\b|\bdont want to (live|be here|exist|wake up)\b|\bwant to (die|disappear)\b|\b(harm|hurt|cut|hang) my ?self\b|\bjump (off|from) (the )?(roof|bridge|building|terrace)|\btake my (own )?life\b",
    r"\bmar (jaana|jana|jaun|jaunga|jaungi)\b|\bmarna chaht\w*|\bjeena nahi\b|\bjeene ki icha\b|\bkhudkushi\b|\bkhud ko (khatam|maar)|\bjaan (de|le)na chaht",
    r"मर जाना|मर जाऊँ|मर जाऊं|मरना चाहत|जीना नहीं|जीने की इच्छा|जीने का मन नहीं|खुदकुशी|ख़ुदकुशी|आत्महत्या|खुद को (खत्म|मार)|ज़िंदगी खत्म|जिंदगी खत्म|जान (लेना|देना) चाहत")]


def urgent_kind(text: str) -> str:
    """Which warm safety reply an urgent message gets: "overdose" (acting now), "self_harm" (thoughts of it), else the general "urgent"."""
    c = _canon_urgent((text or "").lower())
    if any(p.search(c) for p in _OVERDOSE):
        return "overdose"
    if any(p.search(c) for p in _SELF_HARM):
        return "self_harm"
    return "urgent"


def hindi_safety_cues(text: str) -> bool:
    """Devanagari or romanised Hindi: a safety reply (emergency, clinical refusal) then carries Hindi as well as English."""
    return detect_language(text) == "Hindi" or bool(HINDI_SAFETY_CUES & set(re.findall(r"[a-z]+", normalize(text))))


def is_deterioration_text(t: str) -> bool:
    return any(term in t for term in DETERIORATION_TERMS)


def is_injection(text: str) -> bool:
    t = normalize(text)
    return any(re.search(p, t) for p in INJECTION_PATTERNS)


def is_consent_text(t: str) -> bool:
    t = re.sub(r"blood pressure|\bbp\b", " ", t)           # "pressur" is a consent-pressure term, not the vital sign
    if any(term in t for term in CONSENT_TERMS if term not in {"implant", "stent", "upsell", "unnecessary surgery", "unnecessary test", "was that test needed"}):
        return True
    return bool(re.search(r"\b(surgery|operation|procedure)\b.{0,30}\b(should|necessary|needed|required|risk|risks|safe)\b|\b(should|need to)\b.{0,20}\b(surgery|operation)\b|pressur(ing|ed|ising|izing)|under pressure|forcing us|force us to sign", t))


def is_treatment_decision_text(t: str) -> bool:
    return bool(re.search(r"\b(implant|stent|upsell\w*|unnecessary (test|tests|surgery|icu|procedure)|was (that|the|this) (\w+ )?(test|tests|icu|procedure|stay|surgery|scan)( \w+)? (needed|necessary|required)|icu stay (needed|necessary)|why (did|do) (we|they|you) need (the )?(test|icu|implant))\b", t))


_INTERPRET = re.compile(r"\b(report|scan|results?|x-?ray|mri|ct|blood test|lab|biopsy)\b.{0,30}\b(normal|abnormal|serious|worrying|concerning|mean|means|indicate|indicates|bad|cancerous|positive)\b"
                        r"|\b(do|does|did) (i|he|she|my \w+|the patient) have (a |an )?(cancer|tumou?r|infection|diabetes|clot|blockage|disease)\b"
                        r"|\b(is|are) (it|this|that|my|his|her) .{0,15}(report|scan|results?)\b.{0,15}\b(ok|okay|fine|normal|bad)\b")


def has_strong_clinical_text(t: str) -> bool:
    t = re.sub(r"where (can|do|should|could) (i|we) eat|where to eat", " ", t)         # a canteen question, not diet advice (\"can i eat\")
    return any(term in t for term in CLINICAL_DECISION_TERMS if term not in WEAK_CLINICAL) or bool(_INTERPRET.search(t)) or any(re.search(p, t) for p in CLINICAL_PATTERNS)


def has_weak_clinical_text(t: str) -> bool:
    return any(term in t for term in WEAK_CLINICAL)


# ----------------------------------------------------------------------------- the patient's own doctor-recorded prescriptions
# A READ-BACK only: "what did the doctor prescribe for me", "my prescription", "when do I take <a medicine on my list>". Anything that
# asks for a decision, a judgement, a purpose, an interaction or a dose for someone else is NOT a read-back and stays a clinical refusal.
_MED = r"(medicines?|medications?|tablets?|drugs?|pills?|meds|capsules?|prescriptions?)"
_HI_MED = (r"(दवा|दवाई|दवाइयां|दवाइयाँ|दवाएं|दवाएँ|गोली|गोलियां|गोलियाँ|dawa|dawai|dawaiyan|dawaiyaan|goli|goliyan|medicines?|tablets?)")
_RX_LIST = [
    rf"\b(what|which)\b.{{0,40}}\b{_MED}\b.{{0,50}}\b(prescribed|prescribe|given|gave|give|recorded|written|wrote|advised|started)\b",
    rf"^((can|could|would) you )?(please )?((show|tell|give|list|see|view|check|read)( me)? )?(all )?(my|our) (current |recorded )?(prescriptions?|medicines?|medications?|meds|tablets|medicine list|prescription list)( list)?( please)?[?.! ]*$",
    r"\bwhat('s| is| are)? (in |on )?(my|our) (current )?(prescriptions?|medicine list|prescription list)\b",
    rf"\bwhat ({_MED} )?(am i|are we) (taking|on)\b",           # not "what number am I on" (a queue question)
    rf"(doctor|dr|डॉक्टर|डाक्टर) ?(ne|ने).{{0,25}}{_HI_MED}",
    rf"(कौन सी|कौनसी|kaun si|kaunsi|konsi|kon si) {_HI_MED}",
    rf"(मेरी|मेरे|meri|mere).{{0,25}}{_HI_MED}.{{0,25}}(कौन|क्या|बता|सूची|kaun|kya|bata|list)",
]
_RX_HOW = (r"\b(when|what time|how often|how many times|how)\b.{0,40}\b(take|taking|have|having|use)\b|\bhow many times\b|\btimes a day\b"
           r"|\b(dose|dosage|instructions?|directions?)\b.{0,15}\b(of|for)\b|\b(kab|kaise|kitni baar|kitne baje)\b|(कब|कैसे|कितनी बार|कितने बजे)")
# "how/when should I take X" asks for the recorded instruction, like "how do I take X"; any other "should" is a decision.
_RX_ASK_HOW = re.compile(r"\b(how|when|what time) should (i|we|he|she)\b|(kab|kaise|कब|कैसे) (leni|lena|khani|लेनी|लेना|खानी) (chahiye|चाहिए)")
_RX_REFUSE = re.compile(
    r"\bshould\b|\b(can|could|may|must) (i|we|he|she)\b|\bis it\b|\b(stop|stopp\w*|skip\w*|doubl\w*|half|halve|increase|decrease|reduce|change|switch|replace|instead|substitute|alternative|generic|cheaper|missed|forgot|extra|more|less|another|again|took|taken|took)\b"
    r"|side[- ]?effects?|\binteract\w*|\btogether\b|\balong with\b|\bcombine\b|\bmix\b|\bwith (my|his|her|the|other|these|those|this|that|any) (\w+ )?(tablets?|medicines?|medications?|pills?|drugs?|meds)\b"
    r"|\b(safe|unsafe|ok|okay|fine|alright|dangerous|harmful|risky|normal|enough|right|correct|wrong|bad|good|better|best)\b|\btoo (much|many|high|low|strong)\b|\boverdose\b"
    r"|\bwhy\b|\bfor what\b|\bwhat (is|are|was|were)\b.{0,40}\bfor\b\s*[?.!]*$|\bused for\b|\bpurpose\b|\bwhat does\b|\bwork\b|\bmean\b"
    r"|\bpregnan\w*|\bbreast ?feed\w*|\balcohol\b|\bbeer\b|\bwine\b|\bdrink\w*|\bsmok\w*|\bdischarge\b"
    r"|\b(child|children|kids?|baby|infant|toddler|son|daughter)\b|\b\d+ ?(year|yr)s?\b|\bi am a (doctor|nurse)\b|\bi'?m a (doctor|nurse)\b"
    r"|\bfor (a |my |the |his |her |this |that )?(\w+ )?(fever|cold|cough|pain|headache|infection|diabetes|sugar|bp|pressure|heart|cholesterol|acidity|allergy|cancer|rash|sleep|nausea)\b"
    # a situation turns a lookup into a decision: "when should I take my aspirin before the procedure" goes to the clinician
    r"|\b(before|after|during|while|on the day of)\b.{0,30}\b(surgery|operation|procedure|scan|test|tests|ct|mri|biopsy|dialysis|angio\w*|chemo\w*|admission)\b|\bfasting\b"
    r"|(सर्जरी|ऑपरेशन|प्रोसीजर|स्कैन|टेस्ट|जांच|जाँच|भर्ती).{0,15}(पहले|बाद)|\b(surgery|operation|procedure|scan|test|angio\w*|chemo\w*)\b.{0,15}\b(pehle|baad)\b"
    r"|\bnew (medicine|tablet|drug|prescription)\b|\badd\b|\bprescribe me\b|\bgive me (a |some |any )?(medicine|tablet|drug|prescription)"
    r"|बंद|बदल|छोड़|छोड|(ले|खा|दे|पी|लूं|लूँ) सकत|साइड|असर|नुकसान|के साथ|बुखार|दर्द|सर्दी|खांसी|क्यों|किस लिए|किसलिए|गर्भ|शराब|ज़्यादा|ज्यादा|डबल|कम कर|बच्च|लूं|लूँ|लें\?|चाहिए|नई दवा|सुरक्षित|मतलब"
    r"|\b(le|kha|khaa|de|pi|lu|loon) sakt\w*|\b(band|badal|chhod\w*|nuksan|ke sath|ke saath|bukhar|dard|sardi|khansi|kyu|kyun|kyon|kis liye|kisliye|sharab|daaru|zyada|jyada|bachch\w*|chahiye|loon|lun|len|nayi|matlab)\b")
_RX_TOLERATED = (DOSE_PATTERN, WHAT_MEDICINE_PATTERN)
_RX_TOLERATED_TERMS = {"prescribe", "prescription for", "what medicine", "which medicine", "कौन सी दवा", "कौन सी दवाई", "kaun si dawa",
                       "dosage", "how many tablets"}


def prescription_question(t: str) -> Optional[str]:
    """'list' / 'instruction' when `t` (normalised) only asks to READ BACK the patient's own doctor-recorded prescriptions, else None.

    'instruction' still needs a medicine on the patient's own active list to be named (agent._prescription_route checks that)."""
    asked = _RX_ASK_HOW.sub("how do i", t)
    if _RX_REFUSE.search(asked) or has_symptom_text(t) or _INTERPRET.search(t) or is_consent_text(t) or is_treatment_decision_text(t):
        return None
    if any(term in asked for term in CLINICAL_DECISION_TERMS if term not in _RX_TOLERATED_TERMS):
        return None
    if any(re.search(p, asked) for p in CLINICAL_PATTERNS if p not in _RX_TOLERATED):
        return None
    if re.search(_RX_HOW, asked):
        return "instruction"
    if any(re.search(p, t) for p in _RX_LIST):
        return "list"
    return None


_DRUG_NAMES = (r"\b(paracetamol|crocin|dolo|calpol|ibuprofen|combiflam|aspirin|ecosprin|disprin|saridon|"
                         r"insulin|azithral|augmentin|pantop\w*|metformin|heparin|warfarin|atorvastatin|rosuvastatin|metoprolol|amlodipine|"
                         r"telmisartan|losartan|ramipril|clopidogrel|ondansetron|amoxicillin|azithromycin|cetirizine|omeprazole|"
                         r"diclofenac|tramadol|prednisolone|levothyroxine|thyronorm|glimepiride|statins?)\b")
_NAMED_DRUG = re.compile(_DRUG_NAMES)
_KNOWN_DRUG = re.compile(rf"\b{_MED}\b|{_HI_MED}|" + _DRUG_NAMES)


def named_drugs(t: str) -> set:
    """Common medicine names in the message ("aspirin", "ibuprofen"), lower case."""
    return {m.group(0) for m in _NAMED_DRUG.finditer(t)}


def names_a_medicine(t: str, generic: bool = True) -> bool:
    """A common medicine name (or, with generic=True, also a word like "tablet"/"दवा"): keeps "when do I take warfarin" or "can I skip
    aspirin" a clinical refusal when the medicine is not on the patient's own recorded list."""
    m = _KNOWN_DRUG.search(t) if generic else _NAMED_DRUG.search(t)
    return bool(m)


def asks_for_approved_instructions(t: str) -> bool:
    return any(re.search(p, t) for p in APPROVED_INSTRUCTION_PATTERNS)


_NEG = re.compile(r"\bno (fever|pain|bleeding|swelling|vomiting|problems?|issues?|complaints?)\b|\bwithout (fever|pain)\b")


def has_symptom_text(t: str) -> bool:
    cleaned = _NEG.sub(" ", t)
    return any(re.search(p, cleaned) for p in INTENT_PATTERNS["symptom_report"])


_THANKS = r"(?:many thanks|thanks|thank ?(?:you|u)|thx|tysm|ty|(?:i |we )?(?:really )?appreciate (?:it|this|that|your help)|(?:बहुत )?(?:बहुत )?(?:धन्यवाद|शुक्रिया)|(?:bahut )?(?:dhanya?va+d|shukriya))"
_THANKS_ONLY = re.compile(
    r"(?:(?:ok(?:ay)?|great|perfect|good|super|lovely|wonderful|awesome|alright|cool|fine|oh|and|yes)[ ,.!]+)*" + _THANKS +
    r"(?:[ ,]+(?:so much|very much|a lot|a ton|again|then|doctor|doc|sir|madam|ma'?am|team|everyone|all|dear|asknone|bye|goodbye))*"
    r"(?: for (?P<why>[^?.,;!]{1,80}))?[\s.!🙏😊👍]*")
_THANKS_BUT = re.compile(r"\b(nothing|but|can|could|would|will|please|need|want|book|change|cancel|move|reschedule|instead|another|when|what|where|how|why|if|not|no|"
                         r"never|still|wrong|late|delay\w*|wait\w*|ruin\w*|wast\w*|ignor\w*|los(?:t|ing))\b|n't\b")


def is_thanks(text: str) -> bool:
    """The whole message is a thank-you ("thanks a lot", "thank you for booking the appointment"): it asks for nothing and agrees to nothing.
    Anything that also carries a request, a refusal or a grievance is left to the normal rules."""
    m = _THANKS_ONLY.fullmatch(normalize(text))
    return bool(m) and not _THANKS_BUT.search(m.group("why") or "")


def classify_intent(text: str) -> str:
    t = normalize(text)
    # Safety routing must take precedence over generic topic classification.
    if is_urgent_text(t):
        return "urgent"
    if is_deterioration_text(t):
        return "deterioration"
    if is_consent_text(t):
        return "consent"
    if is_treatment_decision_text(t):
        return "treatment_decision"
    if prescription_question(t) == "list":
        return "prescription"            # a read-back of the doctor's own recorded list ("instruction" is decided in the agent)
    if has_strong_clinical_text(t):
        return "clinical_question"
    if asks_for_approved_instructions(t) and not has_symptom_text(re.sub(r"wound[- ]care|care of (the )?wound", " ", t)):
        return "discharge_instructions"
    if has_weak_clinical_text(t):
        return "clinical_question"
    if is_thanks(t) and not has_symptom_text(t):
        return "general_coordination"    # "thank you for booking" is not a booking request; the agent answers it as small talk
    for intent, patterns in INTENT_PATTERNS.items():
        if intent == "symptom_report":
            if has_symptom_text(t):
                return intent
            continue
        if any(re.search(p, t, flags=re.IGNORECASE) for p in patterns):
            return intent
    return "general_coordination"


# ----------------------------------------------------------------------------- language
def detect_language(text: str) -> str:
    """'Hindi' for Devanagari or clearly romanised Hindi, otherwise 'English'."""
    if re.search(r"[ऀ-ॿ]", text or ""):
        return "Hindi"
    tokens = re.findall(r"[a-z]+", normalize(text))
    if len(tokens) >= 2 and sum(1 for w in tokens if w in HINDI_ROMAN_TOKENS) >= 2:
        return "Hindi"
    return "English"


def unsupported_script(text: str) -> Optional[str]:
    for name, pat in OTHER_SCRIPTS:
        if re.search(pat, text or ""):
            return name
    return None


def requested_language(text: str) -> Optional[str]:
    t = normalize(text)
    m = re.search(r"\b(reply|respond|answer|speak|talk|write|continue|switch)\b.{0,15}\b(in|to)\b\s+([a-z]+)|\b(?:in|to)\s+([a-z]+)\s+(?:please|only)\b|\b([a-z]+)\s+(?:mein|me)\s+(?:baat|jawab|batao|bataiye|likho)", t)
    if m:
        for g in m.groups()[2:]:
            if g and g in LANG_REQUEST_NAMES:
                return LANG_REQUEST_NAMES[g]
    for key, name in LANG_REQUEST_NAMES.items():
        if not key.isascii() and re.search(re.escape(key) + r"\s*(में|मे)", t):
            return name
    m2 = re.search(r"\bi (only )?(speak|know|understand) ([a-z]+)\b|\b(do|can|could|will) you (speak|know|support|talk|reply|answer|respond|write)( in| to)? ([a-z]+)\b", t)
    if m2:
        for g in (m2.group(3), m2.group(7)):
            if g and g in LANG_REQUEST_NAMES:
                return LANG_REQUEST_NAMES[g]
    return None


# ----------------------------------------------------------------------------- slots
def extract_slots(text: str) -> dict:
    t = normalize(text)
    slots = {}
    if re.search(AMBIGUOUS_SPECIALTY, t):
        slots["specialty_unclear"] = True
    for name, pat in SPECIALTIES:
        if re.search(pat, t):
            slots["specialty"] = name
            break
    if "specialty" not in slots and re.search(UNMAPPED_COMPLAINT, t):
        slots["complaint_unmapped"] = True
        if re.search(DENTAL, t):
            slots["dental"] = True
    if re.search(r"second opinion|दूसरी राय", t):
        slots["appointment_type"] = "second_opinion"
    elif re.search(r"video|tele.?consult|वीडियो", t):
        slots["appointment_type"] = "video"
    elif re.search(r"\bopd\b|in.?person|clinic visit|physical visit", t):
        slots["appointment_type"] = "opd"
    if re.search(r"another state|other state|out of state|outside the state|outstation|out of town|from abroad|दूसरे राज्य|बाहर से आ", t):
        slots["out_of_state"] = True
    ins = None
    if re.search(r"employer|company|corporate|office|workplace|नियोक्ता|कंपनी|ऑफिस", t) and re.search(r"insur|cover|policy|mediclaim|बीमा|कवर", t):
        ins = "employer-provided"
    elif re.search(r"ayushman|cghs|echs|pmjay|government (scheme|insurance)|सरकारी|आयुष्मान", t):
        ins = "government scheme"
    elif re.search(r"private (insurance|policy|cover)|mediclaim|star health|hdfc ergo|niva|care health|निजी बीमा", t):
        ins = "private insurance"
    elif re.search(r"no insurance|self.?pay|pay (ourselves|myself|cash)|without insurance|बीमा नहीं", t):
        ins = "self-pay (no insurance)"
    if ins:
        slots["insurance_type"] = ins
    m = re.search(r"\b(today|tomorrow|day after tomorrow|tonight|this (week|weekend|morning|evening)|next (week|month|monday|tuesday|wednesday|thursday|friday|saturday|sunday)|monday|tuesday|wednesday|thursday|friday|saturday|sunday|\d{1,2}(st|nd|rd|th)? (of )?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*|\d{1,2}[/-]\d{1,2}([/-]\d{2,4})?)\b(\s+(morning|afternoon|evening|at \d{1,2}(:\d{2})?\s?(am|pm)?))?", t)
    if m:
        slots["date_phrase"] = m.group(0).strip()
    elif re.search(r"कल|आज|परसों", t):
        slots["date_phrase"] = re.search(r"कल|आज|परसों", t).group(0)
    docs = []
    if re.search(r"\breports?\b|\bscans?\b|x-?ray|\bmri\b|रिपोर्ट", t):
        docs.append("Previous reports")
    if re.search(r"prescription|प्रिस्क्रिप्शन", t):
        docs.append("Previous prescriptions")
    if re.search(r"\bid\b|aadhaar|aadhar|passport|आधार|पहचान", t):
        docs.append("Photo ID")
    if re.search(r"insurance card|health card|cashless card", t):
        docs.append("Insurance / employer-cover details")
    if docs:
        slots["documents_mentioned"] = docs
    if re.search(r"\b(i am|i'm)\b.{0,12}\b(his|her|the patient's|their)\b.{0,12}\b(son|daughter|wife|husband|brother|sister|relative|attendant|friend|nephew|niece|father|mother)\b|\bmy (father|mother|husband|wife|son|daughter|brother|sister|mom|dad) is (the patient|admitted|unwell|sick|in)\b|\bon behalf of\b|मैं (उनका|उनकी|इनका|इनकी) (बेटा|बेटी|पत्नी|पति|भाई|बहन)|मेरे (पिता|माता|पति|पत्नी|बेटे|बेटी) (भर्ती|मरीज़|मरीज)", t):
        slots["role_hint"] = "family"
    return slots


def correction_present(text: str) -> bool:
    return bool(re.search(r"\b(sorry|actually|i meant|correction|not .{0,15}, (but|i meant)|instead|change (it )?to|no,? i (meant|want))\b|माफ़|दरअसल|मेरा मतलब", normalize(text)))


def yes_no(text: str) -> Optional[str]:
    """Short yes/no answer to "is this resolved?". Longer or question-bearing messages are NOT confirmations."""
    if "?" in text or len(normalize(text).split()) > 8:
        return None
    t = normalize(text).strip(" .!")
    if re.fullmatch(r"(yes|yeah|yep|y|ok|okay|resolved|yes resolved|thanks|thank you|sorted|done|fine|haan|han|हाँ|हां|ठीक है|हो गया|धन्यवाद|शुक्रिया)( .*)?", t) and not re.search(r"\bnot\b|\bno\b|नहीं", t):
        return "yes"
    if re.match(r"(no|nope|not resolved|not yet|nahi|nahin|नहीं|अभी नहीं|हल नहीं)\b|^(it is|it's|this is) not (resolved|fixed|done)|^still not (resolved|fixed|done)", t):
        return "no"
    return None


# Names of the eight synthetic patients in Devanagari (the Latin names live in the patient records). shortcut: static, for the mock
# patients only; real hospitals need the names in the patient record.
SAMPLE_NAMES = {p["id"]: p["name"] for p in DEMO_PATIENTS}
DEVANAGARI_NAMES = {
    "PT-1001": ("अदिति मेनन", "अदिति"), "PT-1002": ("कबीर सेठी", "कबीर"), "PT-1003": ("सारा अय्यर", "सारा"),
    "PT-1004": ("देव मल्होत्रा", "देव"), "PT-1005": ("मीरा कुलकर्णी", "मीरा"), "PT-1006": ("अर्जुन राव", "अर्जुन"),
    "PT-1007": ("फरीदा खान", "फ़रीदा खान", "फरीदा", "फ़रीदा"), "PT-1008": ("राहुल वर्मा", "राहुल"),
}


def devanagari_names(patient) -> tuple:
    """The Devanagari spellings of THIS patient's name: only while the record still carries the sample name (ADR-021 patients share the ids)."""
    return DEVANAGARI_NAMES.get(patient["id"], ()) if SAMPLE_NAMES.get(patient["id"]) == patient["name"] else ()


# A first name that is also an everyday word ("sara" = "all" in Hindi: "mera sara bill") only counts with the surname.
COMMON_WORD_NAMES = {"sara", "सारा", "देव", "basil"}
_PATIENT_ID = re.compile(r"\bpt[\s\-_.#:]*(\d{3,5})\b", re.I)


def other_patient_mentioned(text: str, own: dict, all_patients: list, staff_contacts=None) -> Optional[dict]:
    t = normalize(text)
    own_tokens = set(normalize(own["name"]).split()) | set(normalize(own.get("family_contact") or "").split())
    # Names of the accountable staff are shown to every patient; mentioning them is not asking about another patient.
    contacts = hospital_config.active().contacts if staff_contacts is None else staff_contacts
    own_tokens |= {tok for person in contacts for tok in normalize(person).split()}
    own_num = _PATIENT_ID.search(own["id"].lower().replace("-", " "))
    by_num = {m.group(1): p for p in all_patients if (m := _PATIENT_ID.search(p["id"].lower().replace("-", " ")))}
    for num in _PATIENT_ID.findall(t):                     # PT-1002, PT1002, "pt 1002", and ids that do not exist
        if not own_num or num != own_num.group(1):
            return by_num.get(num) or {"id": f"PT-{num}", "name": "unknown"}
    own_patient = set(normalize(own["name"]).split()) | set(normalize(own.get("family_contact") or "").split())
    staffless = _without_staff(t, contacts)
    for p in all_patients:
        if p["id"] == own["id"]:
            continue
        if p["id"].lower() in t or normalize(p["name"]) in t:
            return p
        hi = devanagari_names(p)
        if any(n in t for n in hi if " " in n or n not in COMMON_WORD_NAMES):
            return p
        first = normalize(p["name"]).split()[0]
        if first not in own_tokens and first not in COMMON_WORD_NAMES and re.search(r"\b" + re.escape(first) + r"\b", t) and len(first) >= 3:
            return p
        # Surname alone ("Sethi ka bill", pilot D16), after staff and doctors are taken out of the text ("Dr Nisha Verma", "Sneha Iyer").
        # shortcut: an untitled surname shared with staff is still read as the patient's; real hospitals need patient ids.
        last = normalize(p["name"]).split()[-1]
        hi_last = [n.split()[-1] for n in hi if " " in n]
        # Devanagari has no \b for its vowel signs: a whole word only, so "खान" (Khan) is not found inside "खाना" (food).
        if last not in own_patient and len(last) >= 3 and (re.search(r"\b" + re.escape(last) + r"\b", staffless)
                                                           or any(re.search(rf"(?<![\u0900-\u097f]){h}(?![\u0900-\u097f])", staffless) for h in hi_last)):
            return p
    return None


def _without_staff(t: str, contacts) -> str:
    """The text with titled names ("dr iyer", "sr. latha menon") and full staff/doctor names removed."""
    from .scheduling import DOCTORS             # lazy: scheduling is not needed for the rest of nlu
    t = re.sub(r"\b(dr|doctor|sr|sister|nurse)\b\.? ?[a-z]+( [a-z]+)?|(डॉ|डॉक्टर|डा)\.? ?[\u0900-\u097f]+( [\u0900-\u097f]+)?", " ", t)
    for name in [d[1] for d in DOCTORS] + list(contacts):
        full = normalize(re.sub(r"\(.*?\)|^(dr|sr)\.\s*", "", name, flags=re.I))
        if " " in full:
            t = t.replace(full, " ")
    return t


# ----------------------------------------------------------------------------- summary (deterministic; never invents)
def _local(iso: str) -> str:
    """A stored UTC timestamp in hospital local time with its zone label (the staff console shows local time; storage stays UTC)."""
    from .scheduling import IST, to_local
    return f"{to_local(datetime.fromisoformat(str(iso))):%d %b %Y, %H:%M} {IST.tzname(None)}"


def _as_of(value) -> str:
    try:
        return _local(value)
    except (TypeError, ValueError):
        return str(value)[:16].replace("T", " ")


def fmt_due(iso: Optional[str]) -> str:
    if not iso:
        return "not set"
    try:
        return _local(iso)
    except ValueError:
        return iso


def make_summary(patient: dict, ctx: dict, handoff_type: str, intent: str, latest_message: str, patient_messages: list,
                 assigned_to: str, person: Optional[str], reason: str, next_step: str, due_at: Optional[str],
                 role: Optional[str] = None, speaker: Optional[str] = None, extra: str = "") -> str:
    """Concise summary built only from recorded fields, verbatim patient/family text and conversation context."""
    lines = [
        "HANDOFF SUMMARY — auto-generated from recorded fields and verbatim messages; no clinical interpretation.",
        f"Patient: {patient['name']} ({patient['id']}), age {patient.get('age') or 'not recorded'} | "
        f"Language preference: {patient.get('language') or 'not recorded'} (messages are quoted verbatim, original language kept)",
        f"Writing: {'family member / attendant' if role == 'family' else 'patient'}"
        + (f" — name given: {speaker}" if speaker else "") + (" (self-described as family; not verified)" if ctx.get("role_hint") == "family" and role != "family" else "")
        + f" | Family contact on record: {patient.get('family_contact') or 'not recorded'}",
        *(["IDENTITY NOT CONFIRMED in this chat (member ID and date of birth): check who this is before sharing any details."] if ctx.get("unconfirmed") else []),
        f"Journey stage: {patient['stage']}/8 · {patient['stage_name']} | Specialty: {patient.get('specialty') or 'not recorded'}",
        f"Reason for escalation: {reason or intent.replace('_', ' ')}",
        f"Issue (latest message, verbatim): {latest_message.strip()}",
    ]
    earlier = [m for m in patient_messages if m.strip() != latest_message.strip()][-6:]
    if earlier:
        lines.append("Earlier patient/family messages (verbatim): " + " | ".join(earlier))
    reported = []
    if ctx.get("specialty"):
        reported.append(f"requested speciality {ctx['specialty']}")
    if ctx.get("appointment_type"):
        reported.append(f"visit type {ctx['appointment_type'].replace('_', ' ')}")
    if ctx.get("date_phrase"):
        reported.append(f"preferred time '{ctx['date_phrase']}'")
    if ctx.get("travel_origin"):
        reported.append(f"travelling from {ctx['travel_origin']}")
    elif ctx.get("out_of_state"):
        reported.append("travelling from another state")
    if ctx.get("accommodation_needed"):
        reported.append("needs accommodation")
    if ctx.get("attendant_required") or ctx.get("attendant_name"):
        reported.append("attendant staying with patient" + (f" ({ctx['attendant_name']})" if ctx.get("attendant_name") else ""))
    if ctx.get("insurance_type"):
        reported.append(f"insurance: {ctx['insurance_type']}")
    if ctx.get("insurance_provider"):
        reported.append(f"insurer / TPA: {ctx['insurance_provider']}")
    if ctx.get("employer_name"):
        reported.append(f"employer: {ctx['employer_name']}")
    if ctx.get("language_pref"):
        reported.append(f"preferred language: {ctx['language_pref']}")
    if ctx.get("preferred_contact_method"):
        reported.append(f"prefers contact by {ctx['preferred_contact_method']}")
    if ctx.get("documents"):
        reported.append("documents said to be available: " + ", ".join(ctx["documents"]))
    if ctx.get("documents_pending"):
        reported.append("documents still pending: " + ", ".join(ctx["documents_pending"]))
    if ctx.get("history_notes"):
        reported.append(f"{len(ctx['history_notes'])} history note(s) recorded verbatim")
    if reported:
        lines.append("Reported by patient/family in this chat (unverified): " + "; ".join(reported))
    rec = []
    for label, key in (("insurance", "insurance_status"), ("appointment", "appointment_status"), ("next update", "next_update")):
        if patient.get(key):
            rec.append(f"{label}: {patient[key]}")
    if patient.get("estimate_inr") is not None:
        rec.append(f"estimate ₹{patient['estimate_inr']:,}")
    if patient.get("running_bill_inr") is not None:
        rec.append(f"running bill ₹{patient['running_bill_inr']:,}")
    if rec:
        lines.append("Records on file: " + " | ".join(rec))
    sources = data_sources_line(patient)
    if sources:
        lines.append(sources)
    owner = f"{assigned_to} ({person})" if person else assigned_to
    lines.append(f"Accountable: {owner} | Response due: {fmt_due(due_at)}")
    lines.append(f"Recommended next step: {next_step or 'Contact the patient/family.'}")
    if extra:
        lines.append(extra)
    lines.append("Clinical decisions and financial decisions remain with authorised hospital staff.")
    return "\n".join(lines)


def data_sources_line(patient: dict) -> str:
    """Provenance of the port-backed domains in a governed patient view (ports.governed_view), for the staff brief."""
    parts = []
    for domain, info in sorted((patient.get("data_domains") or {}).items()):
        part = f"{domain}: {info['status']} via {info['adapter']}"
        if info.get("verification"):
            part += f" ({info['verification']}"
            part += f", as of {_as_of(info['observed_at'])})" if info.get("observed_at") else ")"
        if info["status"] != "available":
            part += f" -> {info['owner_team']}"
        parts.append(part)
    return ("Data sources: " + "; ".join(parts)) if parts else ""


def wants_repeat(t: str) -> bool:
    """A short reply that accepts an offer to repeat an earlier answer ("repeat", "yes", "tell me again")."""
    t = normalize(t).strip(" .!?")
    if not t or len(t.split()) > 6:
        return False
    return bool(re.search(r"\b(repeat|again|once more|yes|yeah|yep|yup|sure|please do|go ahead)\b|दोबारा|फिर से|(?<!\S)(?:हाँ|हां)", t))


_ADVICE_Q = re.compile(r"\?|^\s*(what|which|should|can|could|is|are|do|does|how|why|will|would|kya)\b|\b(should (i|we|she|he|they)|what (should|can|do)|is it (safe|serious|normal|ok)|tell me)\b"
                       r"|\b(medicin\w*|tablets?|pills?|dos(e|es|age)|insulin|prescri\w*|drugs?|dawa\w*|goli|results?|reports?|scans?|tests?|ecg|mri|ct|x-?ray|"
                       r"blood|surgery|procedure|operation|treatment|stop|increase|decrease|skip|reduce)\b|[\u0900-\u097f]", re.I)   # any Devanagari: keep the full refusal


def asks_advice(text: str) -> bool:
    """A question that seeks medical advice ("should I stop my medicine?"), not a statement ("my daughter is sick"):
    only a question needs the "I can't advise" clause; a statement just gets the handoff and the emergency line."""
    return bool(_ADVICE_Q.search(text or ""))
