"""Persistent PATIENT MEMORY: structured, validated, administrative/coordination facts with provenance.

Three different things (do not mix them):
  * conversation HISTORY  - the messages table (full transcript, used for handoffs)
  * conversation CONTEXT  - conversations.context_json: current topic, requested speciality, preferred time ... reset per conversation
  * patient MEMORY        - this module, stored per patient in patient_facts['memory']; survives new conversations and restarts

Every fact is {value, source, status, updated_at, conversation_id}. Nothing clinical is ever stored. Deterministic extraction is the
default; an optional Claude Sonnet extractor can propose candidates, but they are validated here, labelled unconfirmed, and may only fill an
EMPTY slot - they never overwrite anything.
"""
import json
import os
import re
from typing import Optional

from .seed import PREP_ITEMS

SOURCE_RANK = {"patient_reported_llm": 0, "patient_reported": 1, "staff_entered": 2, "hospital_record": 3}
STATUS_FOR = {"patient_reported_llm": "unconfirmed", "patient_reported": "unverified", "staff_entered": "staff-entered", "hospital_record": "verified"}

LABELS = {
    "preferred_language": "Preferred language", "preferred_contact_method": "Preferred contact method",
    "insurance_type": "Insurance", "insurance_provider": "Insurer / TPA", "employer_name": "Employer",
    "out_of_state": "Travelling from another state", "travel_origin": "Travel origin", "accommodation_needed": "Accommodation needed",
    "attendant_required": "Attendant staying with patient", "attendant_name": "Attendant / family member name",
    "documents": "Documents", "appointment_type_preference": "Visit type preference",
}
INSURANCE_TYPES = {"employer-provided", "government scheme", "private insurance", "self-pay (no insurance)"}
CONTACT_METHODS = {"phone call", "WhatsApp", "SMS", "email"}
APPT_TYPES = {"opd", "video", "second_opinion"}
DOC_NAMES = set(PREP_ITEMS)
DOC_RANK = {"pending": 0, "provided": 1, "verified": 2}

KNOWN_INSURERS = ["Star Health", "HDFC Ergo", "ICICI Lombard", "Niva Bupa", "Max Bupa", "Care Health", "Bajaj Allianz", "New India Assurance",
                  "United India Insurance", "National Insurance", "Oriental Insurance", "LIC", "Aditya Birla Health", "Tata AIG", "Reliance General",
                  "Ayushman Bharat", "CGHS", "ECHS"]
KNOWN_PLACES = ["Hyderabad", "Mumbai", "Delhi", "New Delhi", "Chennai", "Kolkata", "Bengaluru", "Bangalore", "Pune", "Ahmedabad", "Jaipur", "Lucknow",
                "Patna", "Bhopal", "Indore", "Nagpur", "Kochi", "Thiruvananthapuram", "Coimbatore", "Visakhapatnam", "Vijayawada", "Guwahati", "Ranchi",
                "Bhubaneswar", "Chandigarh", "Amritsar", "Dehradun", "Raipur", "Surat", "Vadodara", "Mysuru", "Madurai", "Srinagar", "Goa",
                "Andhra Pradesh", "Telangana", "Karnataka", "Tamil Nadu", "Kerala", "Maharashtra", "Gujarat", "Rajasthan", "Uttar Pradesh", "Bihar",
                "West Bengal", "Odisha", "Assam", "Punjab", "Haryana", "Madhya Pradesh", "Jharkhand", "Chhattisgarh", "Uttarakhand",
                "Dubai", "Nairobi", "Kathmandu", "Dhaka", "Colombo"]
_PLACE_CANON = {p.lower(): p for p in KNOWN_PLACES}
_INSURER_CANON = {p.lower(): p for p in KNOWN_INSURERS}
CLINICAL = re.compile(r"diagnos|cancer|tumou?r|diabet|infect|fever|pain|surgery|disease|syndrome|medicine|tablet|dose|mg\b|blood|heart|kidney|stroke|bp\b", re.I)
_WORDS = re.compile(r"^[A-Za-z][A-Za-z .&'-]{1,40}$")


def _short_name(v) -> Optional[str]:
    if not isinstance(v, str):
        return None
    v = " ".join(v.split())
    if not _WORDS.match(v) or len(v.split()) > 4 or CLINICAL.search(v):
        return None
    return v


def validate_fact(key: str, value):
    """Return the normalised value, or None when the candidate is not an acceptable administrative fact."""
    if key not in LABELS:
        return None
    if key == "preferred_language":
        return value if value in ("English", "Hindi") else None
    if key == "preferred_contact_method":
        return value if value in CONTACT_METHODS else None
    if key == "insurance_type":
        return value if value in INSURANCE_TYPES else None
    if key == "insurance_provider":
        return _INSURER_CANON.get(str(value).strip().lower())
    if key == "employer_name":
        return _short_name(value)
    if key == "travel_origin":
        return _PLACE_CANON.get(str(value).strip().lower())
    if key in ("out_of_state", "accommodation_needed", "attendant_required"):
        return value if value is True else None          # only ever recorded as a positive statement
    if key == "attendant_name":
        return _short_name(value)
    if key == "appointment_type_preference":
        return value if value in APPT_TYPES else None
    if key == "documents":
        if not isinstance(value, dict):
            return None
        out = {k: v for k, v in value.items() if k in DOC_NAMES and v in DOC_RANK}
        return out or None
    return None


# ----------------------------------------------------------------------------- deterministic extraction
_NEG_DOC = re.compile(r"\b(don't|do not|dont|haven't|have not|not|yet to|no|without|missing|forgot|later)\b")
_HAVE_DOC = re.compile(r"\b(i have|i've got|we have|have got|bringing|will bring|i will bring|attached|attaching|uploaded|submitted|sent|here (is|are))\b")
DOC_PATTERNS = {"Previous reports": r"reports?|scans?|x-?ray|mri|records", "Previous prescriptions": r"prescriptions?",
                "Photo ID": r"\bid\b|aadhaar|aadhar|passport|id proof|photo id",
                "Insurance / employer-cover details": r"insurance card|health card|cashless card|insurance (papers|documents|details)|tpa card"}


def _doc_statuses(t: str) -> dict:
    """Per-document status from explicit statements only ("I have my reports but not my ID yet")."""
    out = {}
    if not (_HAVE_DOC.search(t) or _NEG_DOC.search(t)):
        return out
    for clause in re.split(r"[,;]|\bbut\b|\bhowever\b", t):
        for name, pat in DOC_PATTERNS.items():
            if re.search(pat, clause):
                if _NEG_DOC.search(clause):
                    out[name] = "pending"
                elif _HAVE_DOC.search(clause):
                    out[name] = "provided"
    if _HAVE_DOC.search(t) and not _NEG_DOC.search(t):      # "I have my reports and prescriptions": the verb covers the list
        for name, pat in DOC_PATTERNS.items():
            if re.search(pat, t):
                out[name] = "provided"
    return out


def extract_facts(text: str, slots: Optional[dict] = None, requested_language: Optional[str] = None) -> dict:
    """Deterministic, explicit-statement-only extraction. Returns {key: value}; every value passes validate_fact."""
    t = " ".join((text or "").lower().split())
    slots = slots or {}
    found = {}
    if requested_language in ("English", "Hindi"):
        found["preferred_language"] = requested_language
    m = re.search(r"\b(call|phone|ring|whatsapp|message|text|sms|email|e-mail)\b", t)
    if m and re.search(r"\b(prefer|contact|reach|call|message|text|send)\b.{0,20}\b(me|us)\b|\b(prefer|via|on|through|by)\b.{0,12}\b(whatsapp|sms|email|e-mail|phone|call)\b", t):
        word = m.group(1)
        found["preferred_contact_method"] = {"call": "phone call", "phone": "phone call", "ring": "phone call", "whatsapp": "WhatsApp", "message": "WhatsApp",
                                             "text": "SMS", "sms": "SMS", "email": "email", "e-mail": "email"}[word]
        if "whatsapp" in t:
            found["preferred_contact_method"] = "WhatsApp"
    if slots.get("insurance_type"):
        found["insurance_type"] = slots["insurance_type"]
    for low, canon in _INSURER_CANON.items():
        if re.search(r"\b" + re.escape(low) + r"\b", t) and re.search(r"insur|policy|cover|cashless|mediclaim|tpa|scheme|card|claim", t):
            found["insurance_provider"] = canon
            break
    if re.search(r"\b(employer|company|office|workplace)\b", t):
        m = re.search(r"\b(?:works?|working|employed) (?:at|for|with) ([a-z][a-z .&'-]{1,35}?)(?:\.|,|;| and | but | so |$)", t) or \
            re.search(r"\b(?:employer|company) (?:is|name is|called) ([a-z][a-z .&'-]{1,35}?)(?:\.|,|;| and | but | so |$)", t) or \
            re.search(r"\b(?:through|via|from) my employer,? ([a-z][a-z .&'-]{1,35}?)(?:\.|,|;| and | but | so |$)", t)
        if m:
            found["employer_name"] = m.group(1).strip().title()
    if re.search(r"another state|other state|out of state|outside the state|outstation|out of town|from abroad|दूसरे राज्य|बाहर से आ", t):
        found["out_of_state"] = True               # only an explicit statement; a city name alone does not tell us the state
    for m in re.finditer(r"\b(?:from|coming from|come from|travell?ing from|travel from|live in|living in|based in|reside in|outstation from)\s+([a-z][a-z ]{2,30}?)(?=\.|,|;| to | for | and | but | i |$)", t):
        place = m.group(1).strip()
        if place in _PLACE_CANON:
            found["travel_origin"] = _PLACE_CANON[place]
            break
    if re.search(r"\b(accommodation|hotel|guest ?house|lodging|where to stay|place to stay|need a room for (the )?(family|attendant))\b|ठहरने", t):
        found["accommodation_needed"] = True
    if re.search(r"\b(attendant|bystander|someone) (will|is going to|has to|needs to) (stay|be) with\b|\bneed an? (attendant|bystander)\b|\b(my|his|her) (wife|husband|son|daughter|brother|sister|mother|father|friend) (will|is going to) stay with\b|\battendant (is|will be)\b", t):
        found["attendant_required"] = True
    m = re.search(r"\battendant(?:'s)? (?:name )?(?:is|will be) ([a-z][a-z ]{1,30}?)(?:\.|,|;| and | but |$)", t)
    if m:
        found["attendant_name"] = m.group(1).strip().title()
    docs = _doc_statuses(t)
    if docs:
        found["documents"] = docs
    if slots.get("appointment_type"):
        found["appointment_type_preference"] = slots["appointment_type"]
    return {k: v2 for k, v in found.items() if (v2 := validate_fact(k, v)) is not None}


# ----------------------------------------------------------------------------- optional Claude extraction
def llm_enabled() -> bool:
    return os.environ.get("ASKNONE_USE_LLM", "").lower() in ("1", "true", "yes")   # credentials come from the SDK (key or `ant auth login`); failures fall back


# Label/JSON-only calls: the cheapest model, thinking off so no output tokens go to reasoning. Override with ASKNONE_LLM_FAST_MODEL (Haiku-class).
FAST_MODEL = lambda: os.environ.get("ASKNONE_LLM_FAST_MODEL", "claude-haiku-5-5")


def llm_extract(text: str, known: Optional[dict] = None) -> dict:
    """Candidate facts from Claude Haiku, or {} when not configured / unavailable / invalid.

    Only the patient's message text is sent (no name, id or record data), and only when ASKNONE_USE_LLM=1 and ANTHROPIC_API_KEY are set.
    The result is untrusted: the caller validates it and may use it only to fill empty slots.
    """
    # Rules already found facts, or the text is too short to state any: the paid call would add almost nothing.
    if not llm_enabled() or known or len(text.strip()) < 12:
        return {}
    try:
        import anthropic  # optional dependency, not in requirements.txt
        client = anthropic.Anthropic(timeout=10.0, max_retries=0)
        prompt = ("Extract ONLY explicit administrative facts the writer states about themselves. Return one JSON object, no prose. "
                  "Allowed keys: " + ", ".join(sorted(LABELS)) + ". Booleans only if clearly stated. documents is an object mapping a document name "
                  "(" + ", ".join(sorted(DOC_NAMES)) + ") to 'provided' or 'pending'. Never include medical conditions, symptoms, medicines or "
                  "diagnoses, and never guess. If nothing is stated return {}.\n\nMessage:\n" + text[:2000])
        msg = client.messages.create(model=FAST_MODEL(), max_tokens=400, thinking={"type": "disabled"},
                                     messages=[{"role": "user", "content": prompt}])
        raw = "".join(getattr(b, "text", "") for b in msg.content)
        data = json.loads(raw[raw.index("{"): raw.rindex("}") + 1])
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def merge_documents(old: Optional[dict], new: dict) -> dict:
    out = dict(old or {})
    for k, v in new.items():
        if out.get(k) != "verified":     # patient statements may correct each other; staff verification is never downgraded
            out[k] = v
    return out
