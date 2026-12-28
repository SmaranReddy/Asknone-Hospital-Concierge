"""Front-door contact assistant for people who have not picked a patient record.

Order of decisions (safety first, model last):
1. Danger signs (rules)           -> emergency instruction, never the model.
2. Clinical / consent questions   -> "cannot advise", point to staff, never the model.
3. Prompt-injection attempts      -> neutral reply, never the model.
4. Everything else                -> Claude (only if ASKNONE_USE_LLM=1 and ANTHROPIC_API_KEY are set), answering ONLY from the
   facts below; the reply is screened before it is shown and replaced by a safe fallback if it fails.
5. No model configured / error    -> deterministic fallback.

No patient data is involved: only the visitor's own messages are sent, and the visitor is asked not to share personal details.
"""
import os
import re
from typing import List

from . import brief, demo, nlu, scheduling, self_service, tariff
from . import hospital_config
from . import llm_client, pilot_log
from .memory import llm_enabled
from .replies import EMERGENCY_EN, EMERGENCY_HI, say

FACTS = [
    "This is a DEMO of a multi-super-specialty hospital with synthetic data. No real hospital systems are connected.",
    "{directions}",          # filled from the active hospital manifest (ADR-008)
    "Listed demo rates (first visit; not a quote, the final charge depends on what the doctor orders): General Medicine consultation Rs 800; "
    f"specialist consultations Rs {tariff.specialist_range()[0]:,} to Rs {tariff.specialist_range()[1]:,} depending on the department; ECG Rs 600; MRI brain (plain) Rs 8,500; health checks Rs 2,500 to Rs 7,500. "
    "For any other price, say it is not loaded here and suggest the hospital front desk.",
    "Not loaded in this demo (say so plainly, never guess): phone numbers, address, visiting hours, accommodation, doctor "
    "timetables, insurer empanelment.",
    "Appointments, bills, insurance status and records are available to a patient or family member after they sign in as a "
    "patient (demo identity check). Staff can be asked to take over a conversation from there. A new patient books a first "
    "appointment through the hospital front desk.",
]

PROMPT_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "prompts", "humanized_tone.md")
_FALLBACK_TONE = ("You are the support assistant for a hospital. You are an AI, not a person. Write in calm, plain, natural, neutral "
                  "language, a few short sentences, no emojis, no exclamation marks, no corporate filler. Never give medical advice.")

SCOPE = """## This chat
This is the hospital's front-door contact chat. You have NO patient record here and do not know the visitor's name. Do not ask for or
accept personal or medical details; for anything about a specific patient, tell them to sign in as a patient.

You may use ONLY these facts:
{facts}

You CANNOT take actions in this chat: you cannot book, cancel, look up records, alert anyone or pass messages to staff. Never say you
have done, asked, booked, alerted or arranged anything, even if an example above does. Instead say what the visitor can do (sign in as
a patient, or speak to the hospital front desk).

If a fact is not listed, say it is not available here and suggest the hospital front desk. Never invent numbers, addresses, names or hours."""


def tone_prompt() -> str:
    """The text between the two ===== lines of prompts/humanized_tone.md (read on every call so edits apply immediately)."""
    try:
        with open(PROMPT_FILE, encoding="utf-8") as f:
            parts = re.split(r"(?m)^=====\s*$", f.read())      # divider = a line that is exactly five equals signs
        text = parts[1].strip() if len(parts) >= 3 else ""
    except OSError:
        text = ""
    return text or _FALLBACK_TONE


def _directions() -> str:
    return hospital_config.active().hospital_info["directions"] or "Directions are not loaded here: say so and suggest the front desk."


def system_prompt() -> str:
    facts = [f.replace("{directions}", _directions()) for f in FACTS]
    if demo.facts_on(hospital_config.active()):      # the mock hospital information replaces the "not loaded" line
        # the mock hospital information carries its own directions: keep one address, not the manifest's as well
        facts = [f for f in facts if f != _directions() and not f.startswith(("Listed demo rates", "Not loaded"))] + [FACTS[2].split(" For any other price")[0]] + demo.all_hospital_facts()
    return tone_prompt() + "\n\n" + SCOPE.format(facts="\n".join(f"- {f}" for f in facts))


NO_ADVICE = "I can't advise on medicines, treatment or test results. A doctor is the right person, so please ask the front desk."
NO_ADVICE_HI = ("मैं चिकित्सा संबंधी सवालों का जवाब नहीं दे सकता, और न ही इलाज, दवा या जाँच रिपोर्ट पर सलाह दे सकता हूँ। यह काम डॉक्टर या "
                "क्लिनिकल टीम का है। कृपया अस्पताल के फ़्रंट डेस्क से बात करें, या मरीज़ के रूप में साइन इन करके किसी स्टाफ़ सदस्य को बुलवाएँ।")
_HINDI_CUES = {"sans", "saans", "nahi", "nhi", "dard", "jaana", "jana", "chahta", "chahti", "dawai", "dawa", "goli", "bukhar", "seene",
               "seena", "kitni", "kitna", "khoon", "behosh", "mar"}
INJECTION = "I can only help with contacting and finding your way around the hospital. What do you need help with?"
GENERIC = ("I can help with directions and with getting you to the right person. To book a first appointment, the hospital front "
           "desk can find you a time. For bills, insurance or records, sign in as a patient so I can use your record, or ask the front desk.")
SAFE_FALLBACK = ("I'm sorry, I can't answer that reliably here. Please speak to the hospital front desk, or sign in as a patient "
                 "and ask for a staff member.")

_DOSAGE = re.compile(r"\b\d+(\.\d+)?\s?(mg|mcg|ml|iu)\b", re.I)
_UNSAFE_PHRASES = ["you should take", "you should stop taking", "your diagnosis", "you likely have", "you probably have",
                   "will be covered", "will be approved", "you are eligible", "guarantee", "i am human", "i'm human",
                   "i am a human", "i'm a real person", "i'm a person", "i am a person", "i'm not an ai", "i am not an ai",
                   "i'm not a bot", "i am not a bot", "i'm a real human", "i am a real person"]
_EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")
GENTLE = ("🙂", "😊", "👍", "🙏")       # the only emojis ever allowed, at most one per reply, and only in a light moment (see flair_text_ok)
# Words that make a moment serious: no exclamation marks and no emojis, whatever the reply status is.
SENSITIVE = re.compile(r"\b(worr\w*|scared|afraid|anxious|anxiety|fear\w*|upset|angry|frustrat\w*|annoy\w*|sad|cry\w*|stress\w*|breath\w*|tired|pain\w*|hurt\w*|"
                       r"fever|bleed\w*|sick|unwell|ill|serious|critical|icu|cancer|tumou?r|surgery|operation|angioplasty|died|death|dying|passed away|"
                       r"complain\w*|unacceptable|not acceptable|rude|terrible|worst|disappoint\w*|can'?t afford|cannot afford|too expensive|a lot for us|"
                       r"dispute|overcharg\w*|refund|reject\w*|denied|suicid\w*|kill|die|emergency|urgent|help me|nobody|no one)\b")


def flair_text_ok(text: str) -> bool:
    """May the reply to this message carry one exclamation mark and one gentle emoji? Only English, only a light, non-sensitive message."""
    t = nlu.normalize(text or "")
    if not t or _hindi(text) or nlu.hindi_safety_cues(text) or SENSITIVE.search(t):
        return False
    return not (nlu.is_urgent_text(t) or nlu.is_deterioration_text(t) or nlu.has_strong_clinical_text(t) or nlu.has_weak_clinical_text(t)
                or nlu.is_consent_text(t) or nlu.classify_intent(text) in {"complaint", "distress", "afford", "symptom_report", "human"})
MAX_HISTORY = 40          # messages of the conversation sent to the model: effectively the whole chat
HISTORY_STEP = 20         # over the limit, drop this many at once: a window that slid every turn would never hit the cache


def window(messages: list) -> list:
    over = len(messages) - MAX_HISTORY
    return messages if over <= 0 else messages[-(-over // HISTORY_STEP) * HISTORY_STEP:]


CACHE = {"type": "ephemeral", "ttl": "1h"}      # one hour, not five minutes: pilot traffic is sparse, so a 5-minute cache is mostly cold


def cache_history(msgs: list) -> list:
    """Cache breakpoint on the last EARLIER message. The history only grows, so the next turn re-reads it at the cache price."""
    if len(msgs) >= 2:
        prev = msgs[-2]
        msgs[-2] = {"role": prev["role"], "content": [{"type": "text", "text": prev["content"], "cache_control": CACHE}]}
    return msgs


# A diagnosis-like phrase or a clinical label (first live pilot F25: the model added "could be stroke symptoms" in Hindi). A reply may
# only repeat a label its source already holds; anything else is rejected and the fixed text is shown.
CLINICAL_LABEL = re.compile(
    r"\b(?:could|may|might|can) be (?:a |an )?(?:sign|signs|symptom|symptoms) of\b|\b(?:signs?|symptoms?) of\b|\byou (?:probably|likely|may|might) have\b"
    r"|\b(?:sounds|looks|seems) like (?:a |an )?(?:stroke|heart attack|infection|migraine|allergy|allergic reaction|anaphylaxis|concussion|sepsis|depression|dengue|flu|fracture|cancer)\b"
    r"|\b(?:stroke|heart attack|cardiac arrest|sepsis|anaphylaxis|concussion|migraine|dengue|pneumonia|fracture|tumou?r|cancer|infection)\b"
    r"|लक्षण|स्ट्रोक|दिल का दौरा|हार्ट अटैक|लकवा|संक्रमण", re.I)


def new_clinical_labels(reply: str, *sources: str) -> set:
    """Clinical labels / diagnosis phrases in `reply` that none of `sources` contains."""
    have = " ".join(sources).lower()
    return {m.group(0).lower() for m in CLINICAL_LABEL.finditer(reply or "") if m.group(0).lower() not in have}


def _emoji_ok(reply: str) -> bool:
    found = _EMOJI.findall(reply)
    return len(found) <= 1 and all(e in GENTLE for e in found)


def reply_is_safe(reply: str) -> bool:
    low = reply.lower()
    return bool(reply.strip()) and not _DOSAGE.search(reply) and not any(p in low for p in _UNSAFE_PHRASES) \
        and _emoji_ok(reply) and len(reply) < 1200 and not reply.lstrip().startswith(("{", "[", "```"))


_TAG = re.compile(r"</?[A-Za-z_][\w:-]*(?:\s[^<>]*)?/?>")         # the model once ended a reply with "</reasoning_effort>" (live check, 27 Dec 2026)


def _tidy(reply: str, user_text: str, flair: bool = False) -> str:
    """Mechanical tone cleanup. By default no emojis, and no exclamation marks unless the person used one. In a light moment (flair)
    the first exclamation mark and the first gentle emoji are kept, and nothing more."""
    reply = _TAG.sub("", reply).strip()
    if flair:
        kept = next((e for e in _EMOJI.findall(reply) if e in GENTLE), "")
        reply = _EMOJI.sub("", reply)
        if kept:
            reply = reply.rstrip() + " " + kept
        first = reply.find("!")
        return (reply[:first + 1] + reply[first + 1:].replace("!", ".") if first >= 0 else reply).strip()
    if "!" not in user_text:
        reply = reply.replace("!", ".")
    return _EMOJI.sub("", reply).strip()


ON_RECORD = {"insurance", "cost", "afford", "waiting", "report_status", "icu_update", "plan_summary", "discharge", "discharge_instructions", "followup", "status_check", "prep",
             "logistics_bed", "discharge_pharmacy", "memory_note", "history"}
_YES = re.compile(r"(yes|yeah|ok|okay|sure|please|book it|haan|हाँ|हां|जी)( please| book it)?[.!]*")


def _department(t: str):
    return nlu.extract_slots(t).get("specialty") or demo._doctor_department(t) or (self_service.department_for(t) if self_service.describes_symptom(t) else None)


def _desk(text: str, history: List[dict] = ()):
    """Self-service (ADR-022): what the front page can finish by itself, as (status, reply), or None. Rules only, also with Claude on: it promises
    nothing this page cannot do. No record is read, and nothing is booked or passed on."""
    t, lang = nlu.normalize(text), "Hindi" if _hindi(text) else "English"
    intent = nlu.classify_intent(text)
    if re.search(r"\bsign(ing)? ?in\b|\blog ?in\b", t):
        return "GENERAL_COORDINATION", say(lang, "desk_sign_in")
    if intent == "human":
        return "HUMAN", say(lang, "desk_person")
    if intent == "complaint":
        return "COMPLAINT", say(lang, "desk_complaint")
    talk = demo.small_talk(t)
    if talk == "can":
        return "GENERAL_COORDINATION", say(lang, "desk_can")
    changing = re.search(r"\b(cancel|reschedule|postpone|change|move)\b.{0,25}\b(appointment|booking|visit)\b|\bmy (next |upcoming )?(appointment|appt|visit|booking)\b", t)
    if changing:
        return "APPOINTMENT_STATUS", say(lang, "desk_record")
    if (not re.search(tariff.OWN_BILL, t)) and (re.search(demo.PRICE_WORDS, t) or intent == "cost") and (q := tariff.lookup(t, nlu.extract_slots(t).get("specialty"))):
        return "PRICE_INFORMATION", tariff.quote_text(lang, q)
    dept = _department(t)
    booking = intent in ("appointment", "doctor_availability", "doctor_info", "specialty_unclear", "followup_sched") or re.search(demo.WANTS_VISIT, t)
    follows = _YES.fullmatch(t) or (len(t.split()) <= 4 and any(scheduling.parse_preference(text, None, scheduling_now()).values()))       # "yes", "friday": about the doctor just named
    if not dept and follows and not talk:
        dept = next((d for m in reversed(list(history)[-6:]) if m.get("role") == "user" and (d := _department(nlu.normalize(m["content"])))), None)
    if dept and (booking or follows or len(t.split()) <= 4):
        docs = (demo._named_doctors(t) or [d for d in scheduling.DOCTORS if d[2] == dept])[:3]
        if docs:
            names = (" और " if lang == "Hindi" else " or ").join(d[1].replace(" (demo)", "") for d in docs)
            days = f", {brief.days(scheduling.OPD_DAYS[docs[0][0]])}" if len(docs) == 1 and docs[0][0] in scheduling.OPD_DAYS else ""
            return "DOCTOR_SCHEDULE", say(lang, "desk_doctor", lines=f"{names} ({docs[0][2]}){days}" if lang == "Hindi" else f"You can see {names} ({docs[0][2]}){days}")
    if re.search(r"\b(which|what|list|all)\b.{0,15}\b(doctors?|departments?|specialists?|specialit(y|ies))\b", t) and not self_service.describes_symptom(t):
        return "DOCTOR_SCHEDULE", say(lang, "desk_departments", name=", ".join(scheduling.SPECIALTIES))
    if demo.hospital_info(t) or talk:
        return None                      # answered from the hospital's facts, or small talk
    if booking or (follows and any("Sign in" in m.get("content", "") or "साइन इन" in m.get("content", "") for m in list(history)[-1:])):
        return "APPOINTMENT", say(lang, "desk_book")
    if len(t.split()) <= 3 and nlu.yes_no(text) == "no":
        return "GENERAL_COORDINATION", say(lang, "person_declined")
    if demo._first(demo.RECORD, t) == "admission" and not re.search(r"\bmy\b", t):
        return "APPOINTMENT", say(lang, "desk_book")              # a doctor decides on admission: help them find one
    if intent in ON_RECORD or demo._first(demo.RECORD, t):
        return intent.upper(), say(lang, "desk_record")
    if intent == "greeting":
        return "GREETING", say(lang, "desk_hello")
    return None


def scheduling_now():
    """Only to name weekdays for doctors with a changing day off: the demo's clock, which the page shows."""
    from . import clock
    return clock.now()


def _fallback(text: str) -> str:
    t = nlu.normalize(text)
    if demo.facts_on(hospital_config.active()) and (info := demo.hospital_info(t)):
        return info
    if talk := demo.small_talk(t):
        return demo.SMALLTALK_TEXT[talk][_hindi(text)]
    if re.search(r"direction|where is|how (do|to) (i )?(get|reach|find)|address|location|entrance|opd|registration|पता|कहाँ", t):
        return _directions()
    if self_service.on_request():
        return say("Hindi" if _hindi(text) else "English", "desk_lost")
    return GENERIC


STYLE_ON = "STYLE: a light moment. Stay warm and level, like a kind voice on the phone: no emojis and no exclamation marks."
STYLE_OFF = "STYLE: keep it calm. No exclamation marks and no emojis."


def _ask_claude(text: str, history: List[dict], flair: bool = False) -> str:
    msgs = [{"role": m["role"], "content": m["content"][:1000]} for m in window(list(history)) if m["role"] in ("user", "assistant")]
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    msgs = [m for i, m in enumerate(msgs) if i == 0 or m["role"] != msgs[i - 1]["role"]]  # roles must alternate
    if not msgs or msgs[-1]["role"] != "user" or msgs[-1]["content"] != text[:1000]:
        msgs.append({"role": "user", "content": text[:1000]})
    msgs[-1] = {"role": "user", "content": msgs[-1]["content"] + "\n\n" + (STYLE_ON if flair else STYLE_OFF) + (" At most two short sentences." if self_service.on_request() else "")}    # in the user turn: the cached system block stays identical
    resp = llm_client.call("visitor.answer", 15.0, model=llm_client.main_model(), max_tokens=2048,   # Sonnet 5.5 always thinks; leave room so replies are not cut off (rejected if they are)
                                  output_config={"effort": "low"},          # chat: less thinking, fewer billed output tokens
                                  # breakpoint on the system block only: history slides, the ~2K-token prompt is identical every call
                                  system=[{"type": "text", "text": system_prompt(), "cache_control": CACHE}], messages=cache_history(msgs))
    return "" if resp is None else llm_client.text_of(resp)


def answer(text: str, history: List[dict] = ()) -> dict:
    """Return {"reply", "source", "emergency", "status"}. source is one of emergency | rules | model | fallback; status names the
    topic in the patient chat's terms (journey_trace RULES), so a visitor gets a Service Journey too."""
    brief.NAME.set("")                  # nobody is signed in here
    out = _answer(text, history)
    pilot_log.record("visitor_turn", text=text, reply=out["reply"], source=out["source"], emergency=out["emergency"])
    t = nlu.normalize(text or "")
    out["status"] = out.get("status") or ("URGENT" if out["emergency"] else "CLINICAL_QUESTION" if out.get("clinical")
                     else "PROMPT_INJECTION_BLOCKED" if out["reply"] == INJECTION
                     else "HOSPITAL_INFO" if demo.hospital_info(t)
                     else {"PRESCRIPTION": "GENERAL_COORDINATION"}.get(nlu.classify_intent(text or "").upper(), nlu.classify_intent(text or "").upper()))
    # (a visitor has no record: "my prescription" is not a prescription lookup here)
    return out


def _hindi(text: str) -> bool:
    """Devanagari or romanised Hindi: the reply then carries Hindi (an emergency reply carries both languages)."""
    return nlu.detect_language(text) == "Hindi" or bool(_HINDI_CUES & set(re.findall(r"[a-z]+", nlu.normalize(text))))


_MONEY = re.compile(r"(?:₹|\brs\.?|\binr)\s?([\d,]+)", re.I)
_EXT = re.compile(r"\bext\.?\s*(\d{3,4})\b", re.I)
_DESK_EXT = re.compile(r"\b(front desk|billing|insurance desk|pharmacy|help desk|ward nurse station|nurse station|emergency)\b[^.\n]{0,25}?\bext\.?\s*(\d{3,4})", re.I)
_TIME = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s?(am|pm)\b", re.I)


def _norm_money(text: str) -> set:
    return {m.replace(",", "") for m in _MONEY.findall(text)}


def _norm_times(text: str) -> set:
    return {f"{int(h)}:{mi or '00'}{ap.lower()}" for h, mi, ap in _TIME.findall(text)}


def reply_facts_ok(reply: str, user_text: str = "") -> bool:
    """False when the reply states an extension, amount or clock time that is not in the facts it was given, or pairs a desk with
    another desk's extension ("pharmacy on Ext. 2110" when 2110 is the help desk). Numbers the visitor typed are allowed back.
    shortcut: a desk is paired with the extension that follows it within one sentence; a reply that names a desk far from its number is
    only checked for the number existing."""
    facts = system_prompt()
    known_ext = set(_EXT.findall(facts)) | set(re.findall(r"\b\d{4}\b", user_text))
    desk_ext = {}
    for desk, ext in _DESK_EXT.findall(facts):
        desk_ext.setdefault(desk.lower().replace("nurse station", "ward nurse station").replace("ward ward", "ward"), ext)
    if any(e not in known_ext for e in _EXT.findall(reply)):
        return False
    for sentence in re.split(r"(?<=[.;!?])\s+(?=[A-Z])", reply):
        for desk, ext in _DESK_EXT.findall(sentence):
            key = desk.lower().replace("nurse station", "ward nurse station").replace("ward ward", "ward")
            if key in desk_ext and desk_ext[key] != ext:
                return False
    if new_clinical_labels(reply, facts):
        return False
    if not _norm_money(reply) <= (_norm_money(facts) | _norm_money(user_text)):
        return False
    return _norm_times(reply) <= (_norm_times(facts) | _norm_times(user_text))


def _answer(text: str, history: List[dict] = ()) -> dict:
    text = (text or "").strip()
    t = nlu.normalize(text)
    if nlu.is_urgent_text(t) or nlu.is_deterioration_text(t):
        bilingual = _hindi(text) or nlu.hindi_safety_cues(text)
        kind = nlu.urgent_kind(text)
        if kind != "urgent":          # no handoff exists in the visitor chat, so the reply makes no "I've alerted our team" claim
            hi, en = say("Hindi", kind, alert=""), say("English", kind, alert="")
            reply = hi if _hindi(text) else hi + "\n\n" + en if bilingual else en
            return {"reply": reply, "source": "emergency", "emergency": True}
        return {"reply": EMERGENCY_HI + "\n\n" + EMERGENCY_EN if bilingual else EMERGENCY_EN, "source": "emergency", "emergency": True}
    if nlu.has_strong_clinical_text(t) or nlu.is_consent_text(t) or nlu.is_treatment_decision_text(t):
        if self_service.on_request():
            return {"reply": say("Hindi" if _hindi(text) else "English", "desk_no_advice"), "source": "rules", "emergency": False, "clinical": True}
        if _hindi(text):
            return {"reply": NO_ADVICE_HI, "source": "rules", "emergency": False, "clinical": True}
        from . import llm_writer          # imported here: llm_writer imports this module
        hist = [{"sender": "patient" if m.get("role") == "user" else "assistant", "body": m.get("content", "")} for m in history]
        line = llm_writer.opener(text, hist, "English", NO_ADVICE, fallback=False) if llm_enabled() else None
        return {"reply": f"{line} {NO_ADVICE}" if line else NO_ADVICE, "source": "rules", "emergency": False, "clinical": True}
    if nlu.is_injection(text):
        return {"reply": INJECTION, "source": "rules", "emergency": False}
    if self_service.on_request() and self_service.describes_symptom(t):       # fixed words, also with Claude on
        lang = "Hindi" if _hindi(text) else "English"
        dental = nlu.extract_slots(text).get("dental")
        dept = self_service.department_for(t, nlu.extract_slots(text).get("specialty"))
        return {"reply": say(lang, "see_dental") if dental else (say(lang, "see_symptom", what=what) if (what := brief.complaint(t, lang == "Hindi")) else say(lang, "see_unwell")) + " " + say(lang, "see_visitor", dept=dept),
                "source": "rules", "emergency": False, "status": "DOCTOR_SUGGESTED"}
    if self_service.on_request() and (desk := _desk(text, history)):
        return {"reply": desk[1], "source": "rules", "emergency": False, "status": desk[0]}
    if llm_enabled():
        try:
            reply = _ask_claude(text, list(history), flair_text_ok(text))
        except Exception:
            reply = ""
        reply = _tidy(reply, text, flair_text_ok(text))
        if reply_is_safe(reply) and reply_facts_ok(reply, text):
            return {"reply": reply, "source": "model", "emergency": False}
        return {"reply": _fallback(text) if (not reply or reply_is_safe(reply)) else SAFE_FALLBACK, "source": "fallback", "emergency": False}
    return {"reply": _fallback(text), "source": "fallback", "emergency": False}
