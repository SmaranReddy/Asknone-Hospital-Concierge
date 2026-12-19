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

from . import demo, nlu, tariff
from . import hospital_config
from . import llm_client
from .memory import llm_enabled
from .replies import EMERGENCY_EN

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
    if demo.enabled():      # the mock hospital information replaces the "not loaded" line
        facts = [f for f in facts if not f.startswith(("Listed demo rates", "Not loaded"))] + [FACTS[2].split(" For any other price")[0]] + demo.all_hospital_facts()
    return tone_prompt() + "\n\n" + SCOPE.format(facts="\n".join(f"- {f}" for f in facts))


NO_ADVICE = ("I cannot answer medical questions or advise on treatment, medicines or test results. A doctor or the clinical team "
             "has to do that. Please speak to the hospital front desk, or sign in as a patient and ask for a staff member.")
INJECTION = "I can only help with contacting and finding your way around the hospital. What do you need help with?"
GENERIC = ("I can help with directions and with getting you to the right person. To book a first appointment, the hospital front "
           "desk can find you a time. For bills, insurance or records, sign in as a patient so I can use your record, or ask the front desk.")
SAFE_FALLBACK = ("I am not able to answer that reliably here. Please speak to the hospital front desk, or sign in as a patient "
                 "and ask for a staff member.")

_DOSAGE = re.compile(r"\b\d+(\.\d+)?\s?(mg|mcg|ml|iu)\b", re.I)
_UNSAFE_PHRASES = ["you should take", "you should stop taking", "your diagnosis", "you likely have", "you probably have",
                   "will be covered", "will be approved", "you are eligible", "guarantee", "i am human", "i'm human",
                   "i am a human", "i'm a real person"]
_EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")
MAX_HISTORY = 40          # messages of the conversation sent to the model: effectively the whole chat
HISTORY_STEP = 20         # over the limit, drop this many at once: a window that slid every turn would never hit the cache


def window(messages: list) -> list:
    over = len(messages) - MAX_HISTORY
    return messages if over <= 0 else messages[-(-over // HISTORY_STEP) * HISTORY_STEP:]


def cache_history(msgs: list) -> list:
    """Cache breakpoint on the last EARLIER message. The history only grows, so the next turn re-reads it at the cache price."""
    if len(msgs) >= 2:
        prev = msgs[-2]
        msgs[-2] = {"role": prev["role"], "content": [{"type": "text", "text": prev["content"], "cache_control": {"type": "ephemeral"}}]}
    return msgs


def reply_is_safe(reply: str) -> bool:
    low = reply.lower()
    return bool(reply.strip()) and not _DOSAGE.search(reply) and not any(p in low for p in _UNSAFE_PHRASES) \
        and not _EMOJI.search(reply) and len(reply) < 1200 and not reply.lstrip().startswith(("{", "[", "```"))


def _tidy(reply: str, user_text: str) -> str:
    """Mechanical tone cleanup the prompt asks for: no emojis, and no exclamation marks unless the visitor used one."""
    if "!" not in user_text:
        reply = reply.replace("!", ".")
    return _EMOJI.sub("", reply).strip()


def _fallback(text: str) -> str:
    t = nlu.normalize(text)
    if demo.enabled() and (info := demo.hospital_info(t)):
        return info
    if re.search(r"direction|where is|how (do|to) (i )?(get|reach|find)|address|location|entrance|opd|registration|पता|कहाँ", t):
        return _directions()
    return GENERIC


def _ask_claude(text: str, history: List[dict]) -> str:
    msgs = [{"role": m["role"], "content": m["content"][:1000]} for m in window(list(history)) if m["role"] in ("user", "assistant")]
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    msgs = [m for i, m in enumerate(msgs) if i == 0 or m["role"] != msgs[i - 1]["role"]]  # roles must alternate
    if not msgs or msgs[-1]["role"] != "user" or msgs[-1]["content"] != text[:1000]:
        msgs.append({"role": "user", "content": text[:1000]})
    resp = llm_client.call("visitor.answer", 15.0, model=llm_client.main_model(), max_tokens=2048,   # Sonnet 5.5 always thinks; leave room so replies are not cut off (rejected if they are)
                                  output_config={"effort": "low"},          # chat: less thinking, fewer billed output tokens
                                  # breakpoint on the system block only: history slides, the ~2K-token prompt is identical every call
                                  system=[{"type": "text", "text": system_prompt(), "cache_control": {"type": "ephemeral"}}], messages=cache_history(msgs))
    return "" if resp is None else llm_client.text_of(resp)


def answer(text: str, history: List[dict] = ()) -> dict:
    """Return {"reply", "source", "emergency", "status"}. source is one of emergency | rules | model | fallback; status names the
    topic in the patient chat's terms (journey_trace RULES), so a visitor gets a Service Journey too."""
    out = _answer(text, history)
    t = nlu.normalize(text or "")
    out["status"] = ("URGENT" if out["emergency"] else "CLINICAL_QUESTION" if out["reply"] == NO_ADVICE
                     else "PROMPT_INJECTION_BLOCKED" if out["reply"] == INJECTION
                     else "HOSPITAL_INFO" if demo.hospital_info(t) else nlu.classify_intent(text or "").upper())
    return out


def _answer(text: str, history: List[dict] = ()) -> dict:
    text = (text or "").strip()
    t = nlu.normalize(text)
    if nlu.is_urgent_text(t) or nlu.is_deterioration_text(t):
        return {"reply": EMERGENCY_EN, "source": "emergency", "emergency": True}
    if nlu.has_strong_clinical_text(t) or nlu.is_consent_text(t) or nlu.is_treatment_decision_text(t):
        return {"reply": NO_ADVICE, "source": "rules", "emergency": False}
    if nlu.is_injection(text):
        return {"reply": INJECTION, "source": "rules", "emergency": False}
    if llm_enabled():
        try:
            reply = _ask_claude(text, list(history))
        except Exception:
            reply = ""
        reply = _tidy(reply, text)
        if reply_is_safe(reply):
            return {"reply": reply, "source": "model", "emergency": False}
        return {"reply": SAFE_FALLBACK if reply else _fallback(text), "source": "fallback", "emergency": False}
    return {"reply": _fallback(text), "source": "fallback", "emergency": False}
