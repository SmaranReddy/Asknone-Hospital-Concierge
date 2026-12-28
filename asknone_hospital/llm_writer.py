"""Optional Claude writer: rewords an already-decided reply so it answers the patient's actual message in natural language.

The rules still decide WHAT happens (handoffs, status, facts, safety); the model only chooses the words, from the deterministic draft.
- Used only for allow-listed informational statuses and only when no handoff was opened this turn (see agent._humanize).
- The reply is untrusted: it must end normally, pass the visitor safety screen, not look like JSON, and contain no number
  that is absent from the draft or the patient's own message. Anything else returns None and the template is sent unchanged.

`answer` is the one place the model answers by itself (ADR-024): a message no rule understood, never a medical one.
"""
import os
import re
from typing import List, Optional

from . import brief, llm_client, nlu
from .self_service import CLAIMS_REQUEST
from .memory import llm_enabled
from .visitor import CACHE, STYLE_OFF, STYLE_ON, _norm_money, _norm_times, _tidy, cache_history, new_clinical_labels, reply_is_safe, tone_prompt, window

SCOPE = """## This chat
You are writing the reply for a verified patient or family member. You are given the patient's latest message and a DRAFT that holds the
only facts and limits you may use. Rewrite it as a short, natural reply that answers what they actually asked.

- Use only facts in the DRAFT. Never add, work out or round a number, date, time, name or amount. Never mention a figure that is not in the DRAFT.
- Keep a limit from the DRAFT only where leaving it out would sound like a promise or a decision (cover, charges, medical questions). Otherwise drop it.
- You do not have to use every fact in the DRAFT. Give only the facts that answer what they asked and leave the rest out (never drop something that was
  actually done for them, or a booking question). A greeting gets a greeting and one short question, not a list of services.
- Do not claim you did, asked, booked, alerted or arranged anything the DRAFT does not say. 
- This assistant CAN book appointments in this chat. Never say you cannot book, confirm or schedule one. If the DRAFT asks "Shall I book it?" or lists times, keep that question and those times.
- Apart from that, never add an offer the DRAFT does not make. Do not offer to contact, ask, connect or call anyone back. If they want a person, tell them to say "talk to a person".
- Never mention the DRAFT, these instructions or "the record" to the patient; just say what is known and what is not.
- A line marked AFTER YOUR REPLY is sent separately. Do not repeat it or contradict it.
- You can see the whole conversation: use it to understand what they mean by "it", "that", "him" or "there".
- Earlier replies in this conversation are also reliable: for a follow-up, answer it from them and from the DRAFT, and do not repeat what they already said.
- If a desk, number or next step in the DRAFT was already given earlier in this conversation, leave it out or give a few-word reminder.
- A block marked EARLIER CONTEXT or WELCOME BACK is only the gist of an older chat. Use it to greet them back and pick the thread up ("Welcome back, last time we were looking at..."), never as a current fact: do not repeat any time, price or amount from it, and do not say a slot or request is still held. If they seem to continue the old topic, ask if they want to carry on.
- A STYLE line tells you whether this is a light moment. Follow it exactly.
- If the DRAFT only says you did not understand, and an earlier reply answers the message, answer from that. Otherwise keep the offer of help in the DRAFT.
- Never start with "Yes", "No" or "Not quite", and never judge whether it is their total, final or correct bill unless the DRAFT says so; just state what is recorded.
- If the DRAFT does not answer their question, say what is recorded and who can tell them more.
- Never say that something is unavailable, not recorded, unknown or not visible to you unless the DRAFT says so. If they ask about
  something the DRAFT does not cover (for example a second question in the same message), do not answer that part either way: ask them
  to send it as a separate message, or to say "talk to a person".
- Follow the tone rules above for length, warmth, comfort lines and closes. A comfort line or a closing wish adds no fact and no promise.
- Reply in {lang}. Output only the reply text."""

OPENER_SCOPE = """## Opening line
Write ONE short, warm phrase (at most 6 words) that a caring front-desk person would say first on the phone, to acknowledge what this person just told you.
Speak to them softly and plainly ("I'm so sorry your little one isn't feeling well.", "I completely understand, that's a really common worry.", "Your mum should never have been treated that way."), never about them ("Wanting to know is fair.").
- Reflect THEIR specific situation using their own details (who it is about, what happened, how long), not a generic feeling: "Being charged twice for your mum's scan isn't okay." beats "I hear you." Never guess a feeling they did not show, and never call a worry "frustrating". Do not give any fact, number, date, name, promise or next step. Do not say you did or will do anything.
- Only acknowledge. Never name a team, desk, person or place, and never say what will happen next: the reply after your sentence does that.
- Do not start with the same words as any of your earlier replies. Do not repeat a sentence you already used.
- No exclamation marks, no emojis, no "I understand your frustration"-style filler. Plain, genuine, human.
- If they only asked a plain question, with no worry, problem or news to acknowledge, output exactly NONE.
- Reply in {lang}. Output only the phrase."""

# Escalation replies keep their fixed commitments word for word; they only get this one-line, model-written (or rotated) human opener on top.
OPENER_FALLBACK = ("I'm sorry you're dealing with this.", "Thanks for telling me.", "I can help with that.", "I'm glad you said something.",
                   "Let's get this looked at.", "I completely understand.")
_PROMISE = re.compile(r"\b(alerted|arranged|booked|called|will call|ask(ed)?|passed|forwarded|promise|guarantee|approved|sorted|connect\w*|transfer\w*|desk|team|staff|doctor|nurse|advis\w*|can't|cannot|medicin\w*|dos(e|es|age)|giv(e|ing))\b", re.I)


def _first_sentence(s: str) -> str:
    return re.split(r"(?<=[.!?])\s", (s or "").strip(), 1)[0].strip()


def _first_words(s: str, n: int = 3) -> str:
    return " ".join(re.findall(r"[\w']+", s.lower())[:n])


def opener(text: str, messages: List[dict], lang: str, body: str = "", fallback: bool = True) -> Optional[str]:
    """One human opening sentence for an escalation reply (English only: Hindi wording is not yet reviewed). Never raises, never None
    for English: if the model is off, capped or its line fails validation, a rotating fixed line is used so replies still vary."""
    if lang != "English":
        return None
    earlier = [m["body"] for m in messages if m["sender"] == "assistant"]
    used = {_first_words(b) for b in earlier}
    thanks = re.compile(r"\b(sorry|thank)", re.I)
    clash = bool(thanks.search(body[:90]))             # the fixed reply already apologises or thanks: the opener must not do it twice
    line = None
    if llm_enabled():
        try:
            hist = [{"role": "user" if m["sender"] == "patient" else "assistant", "content": m["body"]}
                    for m in messages if m["sender"] in ("patient", "assistant")]
            if hist and hist[-1]["role"] == "user":
                hist.pop()
            hist = window(hist)
            while hist and hist[0]["role"] != "user":
                hist.pop(0)
            hist.append({"role": "user", "content": f"Patient's latest message:\n{text[:1000]}"
                         + ("\n\nThe reply right after your sentence already says sorry or thank you, so do not say sorry or thank them." if clash else "")})
            resp = llm_client.call("llm_writer.opener", 10.0, model=llm_client.fast_model(), max_tokens=1024,      # thinking counts against max_tokens
                                   
                                   system=[{"type": "text", "text": tone_prompt() + "\n\n" + OPENER_SCOPE.format(lang=lang), "cache_control": CACHE}],
                                   messages=cache_history(hist))
            cand = _tidy(llm_client.text_of(resp), text) if resp is not None and resp.stop_reason == "end_turn" else ""
            cand = re.split(r"(?<=[.!?])\s", cand.strip(), maxsplit=1)[0] if cand else cand      # it is asked for one sentence and sometimes goes on
            if cand.strip(" .").upper() == "NONE":
                return None              # nothing to acknowledge: no opener, so the reply stays short
            if (cand and len(cand.split()) <= 24 and not re.search(r"\d", cand) and not _PROMISE.search(cand) and "\n" not in cand.strip()
                    and reply_is_safe(cand) and _first_words(cand) not in used and not new_clinical_labels(cand, "") and not (clash and thanks.search(cand))):
                line = cand.strip()
            else:
                llm_client.note_rejected("llm_writer.opener", "failed validation")
        except Exception:
            line = None
    if line is None and not fallback:
        return None                      # outside escalations a stock line would ring false: no line at all
    if line is None:
        pool = [o for o in OPENER_FALLBACK if _first_words(o) not in used and not (clash and thanks.search(o))] or [o for o in OPENER_FALLBACK if not (clash and thanks.search(o))]
        line = pool[len(earlier) % len(pool)]
    return line

# Sonnet 5.5 always thinks (adaptive); thinking counts against max_tokens, and a cut-off reply is rejected, so leave room.
MAX_TOKENS = 2048

_NUM = re.compile(r"\d+")


def _digits(s: str) -> set:
    return set(_NUM.findall(s.replace(",", "")))


def grounded(reply: str, *sources: str) -> bool:
    allowed = set().union(*(_digits(s) for s in sources))
    return _digits(reply) <= allowed


# Weekdays and dates are checked against the draft and earlier replies only, never the patient's message (pilot K07: they typed
# "monday", the model wrote "Mon 22 Dec 2026" for a Tuesday). Case-sensitive, so "may", "sun" and "sat" as words are not dates.
_WEEKDAY = r"\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun)(day|s|sday|nesday|rsday|urday|r|rs)?\b|(सोम|मंगल|बुध|गुरु|बृहस्पति|शुक्र|शनि|रवि)वार"
_HI_DAY = {"सोम": "mon", "मंगल": "tue", "बुध": "wed", "गुरु": "thu", "बृहस्पति": "thu", "शुक्र": "fri", "शनि": "sat", "रवि": "sun"}
_MON = r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
_HI_MON = {"जनवरी": "jan", "फ़रवरी": "feb", "फरवरी": "feb", "मार्च": "mar", "अप्रैल": "apr", "मई": "may", "जून": "jun", "जुलाई": "jul",
           "अगस्त": "aug", "सितंबर": "sep", "अक्टूबर": "oct", "नवंबर": "nov", "दिसंबर": "dec"}
_DATE = rf"\b(\d{{1,2}})(?:st|nd|rd|th)? {_MON}|\b{_MON} (\d{{1,2}})\b|(?:(\d{{1,2}}) )?({'|'.join(_HI_MON)})"
_TITLED = re.compile(r"\b(?:Dr|Mr|Mrs|Ms|Miss|Sr|Shri|Smt)\.? ([A-Z][a-z]+)|\b([A-Z][a-z]{2,}) (?:ji|जी)\b")


def _days(s: str, flags=0) -> set:
    return {(m.group(1) or "")[:3].lower() or _HI_DAY[m.group(3)] for m in re.finditer(_WEEKDAY, s, flags)}


def _dates(s: str, flags=0) -> set:
    """(day or "", month) pairs; Hindi month names map to the English three-letter month."""
    out = set()
    for m in re.finditer(_DATE, s, flags):
        if m.group(6):
            out.add((m.group(5) or "", _HI_MON[m.group(6)]))
        else:
            out.add((m.group(1) or m.group(4) or "", (m.group(2) or m.group(3))[:3].lower()))
    return out


def adds_calendar(reply: str, *sources: str) -> bool:
    src = " ".join(sources)
    have = _dates(src, re.I)
    months = {mon for _d, mon in have}
    # a date without a day number only needs its month in the sources
    dates_ok = all((d, mon) in have if d else mon in months for d, mon in _dates(reply))
    return not (_days(reply) <= _days(src, re.I) and dates_ok)


def adds_person(reply: str, allowed: str, others=()) -> bool:
    """A titled name ("Dr. Mehta", "Sethi ji") or another patient's name in the reply that the draft and the record do not hold."""
    low = allowed.lower()
    names = {(m.group(1) or m.group(2)).lower() for m in _TITLED.finditer(reply)}
    for full in others:
        names |= {tok.lower() for tok in full.split() if len(tok) >= 3 and (re.search(rf"\b{re.escape(tok)}\b", reply, re.I) if tok.isascii() else tok in reply)}
    return any(n not in low for n in names)


def rewrite(draft: str, text: str, messages: List[dict], lang: str, after: str = "", record: str = "", others=(),
            recap: str = "", flair: bool = False) -> Optional[str]:
    """The model's wording of `draft`, or None when disabled, unavailable or not trustworthy.

    record: the patient's own name and family contact (names the reply may use); others: other patients' names it must never add."""
    if not llm_enabled():
        return None
    try:
        hist = [{"role": "user" if m["sender"] == "patient" else "assistant", "content": m["body"]}
                for m in messages if m["sender"] in ("patient", "assistant")]
        if hist and hist[-1]["role"] == "user":
            hist.pop()                                     # the latest patient message is added below with the draft
        hist = window(hist)                                # the whole conversation, so "it", "that" and "him" make sense
        while hist and hist[0]["role"] != "user":
            hist.pop(0)
        openings = [_first_sentence(m["body"]) for m in messages if m["sender"] == "assistant"][-6:]
        extra = ("\n\nDo not start like any of your earlier replies:\n" + "\n".join(f"- {o}" for o in openings if o)) if any(openings) else ""
        extra += (f"\n\n{recap}" if recap else "") + "\n\n" + (STYLE_ON if flair else STYLE_OFF)
        hist.append({"role": "user", "content": f"Patient's latest message:\n{text[:1000]}{extra}\n\nDRAFT (the only facts you may use):\n{draft}"
                     + (f"\n\nAFTER YOUR REPLY (sent separately, do not repeat):\n{after}" if after else "")})
        resp = llm_client.call(
            "llm_writer.rewrite", 15.0, model=llm_client.main_model(), max_tokens=MAX_TOKENS, output_config={"effort": "low"},
            system=[{"type": "text", "text": tone_prompt() + "\n\n" + SCOPE.format(lang=lang), "cache_control": CACHE}],
            messages=cache_history(hist))
        if resp is None or resp.stop_reason != "end_turn":
            return None
        reply = _tidy(re.sub(r"\s*```\s*$", "", llm_client.text_of(resp)), text, flair)      # a stray closing code fence
    except Exception:
        return None
    repeats_opening = bool(reply) and _first_sentence(reply).lower() in {_first_sentence(m["body"]).lower() for m in messages if m["sender"] == "assistant"}
    claims_booking = re.search(r"\b(booked|scheduled)\b", reply or "", re.I) and not re.search(r"\b(booked|scheduled)\b", draft, re.I)
    leaks = re.search(r"\bdraft\b|after your reply", reply or "", re.I) and not re.search(r"\bdraft\b|after your reply", draft + text, re.I)
    asks = r"(shall|should) i[^.?!]{0,60}\bbook\b|(want|like) me to book"
    invents_offer = re.search(asks, reply or "", re.I) and "book" not in draft.lower()
    drops_offer = re.search(asks, draft, re.I) and "book" not in (reply or "").lower() and lang == "English"
    earlier = [m["body"] for m in messages if m["sender"] == "assistant"]
    invents = bool(reply) and (adds_calendar(reply, draft, after, *earlier) or new_clinical_labels(reply, draft, after)
                               or adds_person(reply, " ".join([draft, after, record, *earlier]), others))
    ok = reply and not repeats_opening and not invents and not invents_offer and not drops_offer and not claims_booking and not leaks and not reply.startswith(("{", "[", "```")) and reply_is_safe(reply) and grounded(reply, draft, text, *(m["body"] for m in messages if m["sender"] == "assistant"))
    if not ok:
        llm_client.note_rejected("llm_writer.rewrite", "failed validation")   # template sent instead
    return reply if ok else None


# ---------------------------------------------------------------------------- open questions (ADR-024)
_SIGNAL = re.compile(r"\b(MEDICAL|BOOKING)\b")
MEDICAL, BOOKING = "MEDICAL", "BOOKING"          # what `answer` returns when the rules must handle the message after all
ANSWER_SCOPE = """## This chat
You are chatting with {name}, who is signed in on the hospital's website. The hospital's own lookups did not cover their latest message, so answer it yourself,
the way a friendly, well-informed person would. They may talk about anything: general knowledge, everyday questions, small talk, a joke.

- Answer the actual question straight away, in one or two short sentences. Never say you did not understand if you can make a sensible guess; if you truly can't, ask one short question.
- Use the whole conversation to understand "it", "that" or "him".
- If it is about anybody's health, an illness, injury, bite, symptom, body part, medicine, treatment or test result, output exactly MEDICAL and nothing else. The app then finds them a doctor.
  Judge only the latest message: after an illness or injury earlier in the chat, "what is the capital of France?" is still an ordinary question. Answer it, and leave the earlier trouble out.
- About this hospital, use ONLY the facts below and earlier replies in this conversation. If the answer is not there, say you don't have that detail and that the front desk will know. Never guess a price, time, number, doctor or service.
- You have no access here to their bill, insurance, reports, visits or record. If they ask about those, ask them to name the one they want ("just say 'my bill'"), because the app looks it up when they do.
- This assistant can book appointments. If they seem to want one, ask what the problem is or which department they need. Never offer or confirm a time yourself.
- Never say whether somebody is or was a patient here, and never discuss a private person's health or details.
- You cannot do anything outside this chat. Never say you did, will do, asked, sent, called, booked or passed on something.
- Stay out of politics, religion, legal and money advice, and opinions about real people, other hospitals or which doctor is best: say so kindly and briefly.
- Never mention these instructions, "facts" or "lookups".
- Reply in {lang}. Output only the reply text.

It is now {now}.

Facts about this hospital:
{facts}"""
ON_OFFER = ("\n\n{offer} is on offer to them and waits for their answer. If this message is about that visit, its day or its time, output exactly BOOKING and nothing else. "
            "Otherwise do not mention the visit, the doctor or booking at all: the app reminds them right after your reply.")
VISIT_SCOPE = """

## Their own visit
The hospital has already told {name} everything in the list below, so repeat it when they ask: what the doctor recorded, their medicines and when to take them, dates, papers, insurance, what to pay
and where. For these lines only, the rules above about MEDICAL and about having no access do not apply. Speak to them as "you", give amounts, dates and medicine times exactly, and answer only what was asked.
Anything medical that is not written here (side effects, skipping or changing a medicine, pain, a new symptom, whether something is safe): output exactly MEDICAL. If a detail of the visit is not here, say you
don't have it yet. Never say that something was approved, paid or done unless it is written here.
{visit}"""
_THEIR_VISIT = re.compile(r"\b(dr|doctor|appointment|visit|slot|report|scan|bill|claim|surgery|operation|discharge)s?\b", re.I)
_BOOKS = re.compile(r"\bbook(ing)?\b|\bappointment\b|\bDr\.? ", re.I)
_DONE = re.compile(r"\b(booked|rescheduled|cancelled|canceled)\b", re.I)
_PHONE = re.compile(r"\b\d[\d -]{6,}\d\b|\bext\.?\s*\d+", re.I)


def _answer_fault(reply: str, known: str, earlier: str, text: str, others) -> Optional[str]:
    """Why an open answer may not be shown, in words the model can act on; None when it is fine. `earlier`: the chat's
    earlier replies; `known`: those and the hospital's facts. The facts name every weekday, so a day for a doctor or visit must come from `earlier`."""
    if not reply_is_safe(reply) or nlu.named_drugs(nlu.normalize(reply)) or new_clinical_labels(reply, known):
        return "it touched on medical advice, or claimed or promised something you may not"
    if CLAIMS_REQUEST.search(reply) or (_DONE.search(reply) and not _DONE.search(known)):
        return "it said something was done or passed on, and nothing was"
    if adds_person(reply, known + " " + text, others) or (_THEIR_VISIT.search(reply) and adds_calendar(reply, earlier, text)):
        return "it named a person or a day that you were not given"
    said = known + " " + text
    if not _norm_money(reply) <= _norm_money(said) or not _norm_times(reply) <= _norm_times(said) or any(m.group(0) not in said for m in _PHONE.finditer(reply)):
        return "it gave a price, a clock time or a phone number that you were not given"
    return None


def answer(text: str, messages: List[dict], lang: str, name: str, facts: List[str], now: str, others=(), offer: str = "", visit=()) -> Optional[str]:
    """The model's own short answer to a message no rule understood; MEDICAL or BOOKING when the rules must take it; None when the model is off,
    unavailable or twice not trustworthy (the caller then sends its fixed reply). `offer`: the visit now waiting for their yes, in words.
    `visit`: what they were already told about their own (simulated) visit, which the answer may repeat (ADR-026)."""
    if not llm_enabled():
        return None
    try:
        hist = [{"role": "user" if m["sender"] == "patient" else "assistant", "content": m["body"]} for m in messages if m["sender"] in ("patient", "assistant")]
        if hist and hist[-1]["role"] == "user":
            hist.pop()
        hist = window(hist)
        while hist and hist[0]["role"] != "user":
            hist.pop(0)
        earlier = " ".join([now, name, offer, *visit, *(m["body"] for m in messages if m["sender"] == "assistant")])
        known = " ".join([*facts, earlier])
        ask = text[:1000] + "\n\n" + STYLE_OFF + (ON_OFFER.format(offer=offer) if offer else "")
        system = tone_prompt() + "\n\n" + ANSWER_SCOPE.format(name=name or "a patient", lang=lang, now=now, facts="\n".join(f"- {f}" for f in facts) or "- none loaded")
        if visit:
            system += VISIT_SCOPE.format(name=name or "them", visit="\n".join(f"- {v}" for v in visit))
        hist.append({"role": "user", "content": ask})
        msgs = cache_history(hist)
        for last_try in (False, True):
            resp = llm_client.call("llm_writer.answer", 15.0, model=llm_client.main_model(), max_tokens=MAX_TOKENS, output_config={"effort": "low"},
                                   system=[{"type": "text", "text": system, "cache_control": CACHE}], messages=msgs)
            if resp is None:
                return None
            raw = llm_client.text_of(resp)
            if word := _SIGNAL.search(raw):                          # anywhere: our own word must never reach the patient, whatever is around it
                return word.group(0) if word.group(0) == MEDICAL or offer else None
            reply = _tidy(raw, text)
            fault = _answer_fault(reply, known, earlier, text, others)
            parts = brief.sentences(reply)
            if offer and not fault and any(_BOOKS.search(x) for x in parts):          # the app asks about the visit itself: twice in one reply reads badly
                parts = [x for x in parts if not _BOOKS.search(x)]
                reply = " ".join(parts)
                fault = None if parts else "it only talked about booking"
            if not fault and (len(parts) <= brief.MAX or last_try):
                return reply if len(parts) <= brief.MAX else " ".join(parts[:brief.MAX])
            llm_client.note_rejected("llm_writer.answer", "failed validation" if fault else "too long")
            msgs = msgs + [{"role": "assistant", "content": raw or "-"},
                           {"role": "user", "content": f"That can't be sent: {fault or 'it was longer than two short sentences'}. Write it again without that, for the same message."}]
    except Exception:
        return None
    return None
