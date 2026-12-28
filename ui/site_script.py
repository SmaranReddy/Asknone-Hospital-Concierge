"""The scripted front-page chat (ADR-027): what the rich widget says and shows when `ASKNONE_SITE_CHAT=script`. No model, no database, no real slot.

A presenter drives it. `respond` turns one typed or tapped line into messages; a message may carry one card, plain data that ui/site_widget.js draws.
The hospital journeys and their wording are sim_journey's (ADR-026), so this chat, the ordinary one and the sample PDFs tell the same story.
Everything here is invented. Replies are English only; simple Hindi is understood. Everyday questions off the script: ui/site_answers.py.
"""
import re
from datetime import datetime, time, timedelta

from asknone_hospital import demo, nlu, sim_journey as sim
from asknone_hospital.public_demo import SITE_PATIENT_NAME as NAME, SITE_VISIT
from asknone_hospital.replies import say as fixed
from ui import site_answers as qa

JOSHI = "Dr. Sameer Joshi"
DOCTORS = {JOSHI: "Nose and sinus specialist", "Dr. Nisha Verma": "Ear and hearing specialist", "Dr. Arvind Menon": "Throat and voice specialist", "Dr. Tara Nambiar": "Dizziness and balance specialist",
           "Dr. Leela Thomas": "Snoring and sleep specialist", "Dr. Rohan Bhatia": "Allergy specialist", "Dr. Vikram Sood": "Head and neck surgeon", "Dr. Farhan Qadri": "Children's ENT specialist", "Ananya Das": "Audiologist, hearing tests and aids",
           "Dr. Meera Pillai": "General physician", "Dr. Omar Sheikh": "Lung specialist", "Dr. Dev Malhotra": "Bone and joint specialist", "Dr. Isha Kapoor": "Dentist"}          # all fictional; none is a real MAA ENT name
CARE = {"nose": JOSHI, "ear": "Dr. Nisha Verma", "throat": "Dr. Arvind Menon", "balance": "Dr. Tara Nambiar", "sleep": "Dr. Leela Thomas", "allergy": "Dr. Rohan Bhatia", "neck": "Dr. Vikram Sood", "hearing": "Ananya Das",
        "lungs": "Dr. Omar Sheikh", "bones": "Dr. Dev Malhotra", "dental": "Dr. Isha Kapoor", "stomach": "Dr. Meera Pillai", "fever": "Dr. Meera Pillai", "general": "Dr. Meera Pillai"}          # site_answers.care -> who sees it
CHILDREN = "Dr. Farhan Qadri"
DOCS = ("Insurance card", "Aarogyasri card", "Photo ID", "Old report")            # sample documents of the paperclip; no file is ever read
OFFICER, RELATIONS = "Tanvi Joshi", "Priya Nair"
PATIENT = {"k": "person", "name": NAME, "sub": "UHID: ENT0322140  |  36 years"}
VISIT_DAY = f"{SITE_VISIT['date'].day} {SITE_VISIT['date']:%B %Y}"
_ON = lambda days: f"{(d := SITE_VISIT['date'] + timedelta(days=days)).day} {d:%B %Y}"                                        # noqa: E731
WELL_AGAIN = _ON(56)
LAST_VISIT = {"k": "visit", "parts": [      # the whole 2022 visit, invented like the rest; it must agree with SITE_VISIT and the two old reports
    {"k": "rows", "title": "Your last visit", "rows": [["calendar", "Date", VISIT_DAY], ["people", "Doctor", f"{JOSHI}, {DOCTORS[JOSHI]}"], ["heart", "Problem", "Blocked nose and pressure around the sinuses"],
        ["report", "Doctor found", "Swollen, blocked sinuses"], ["check", "Tests done", "Nasal endoscopy and sinus CT scan"], ["shield", "Treatment", "Medicine only, no surgery"], ["clock", "Time taken", "8 weeks"]]},
    {"k": "meds", "title": "Medicine you took", "items": [["Nasal spray", "2 sprays in each side, every morning, for 8 weeks", [True, False, False]]]},
    {"k": "steps", "title": "How it went", "items": [["Visit, tests and medicine started", VISIT_DAY, "done"], ["Check-up: breathing easier", _ON(14), "done"], ["Medicine finished, problem cleared", WELL_AGAIN, "done"]]}]}
START = "I want to book a follow-up for my sinus problem"                 # what the microphone "hears" first
HOURS = (time(10), time(11, 30), time(15), time(16, 30))
TROUBLES = [["ear", "Ear pain or hearing", "", "My ear hurts"], ["throat", "Sore throat", "", "My throat hurts"], ["nose", "Blocked nose", "", "My nose is blocked"], ["stomach", "Stomach pain", "", "My stomach hurts"]]
TILES = [["calendar", "Book an Appointment", "I want to book an appointment"], ["edit", "Reschedule / Cancel", "I want to reschedule or cancel"], ["report", "Check Reports", "Can I check my reports?"],
         ["heart", "Follow-up Care", "I need follow-up care"], ["people", "Doctor Availability", "Which doctors are available?"], ["help", "Ask a Question (FAQs)", "I have a question"]]
FAQ = [
    ["When can I visit?", "Outpatient visits run Monday to Saturday, and emergency care is open at any hour."],
    ["Where is the hospital?", "We're on Road No. 36, Jubilee Hills, near the Checkpost, Hyderabad."],
    ["What should I bring?", "A photo ID and any old reports. If you're using insurance, bring that card too."],
    ["Which insurance can I use?", "Cashless insurance, pay first and claim later, or Aarogyasri. A person at our insurance desk handles each approval."],
    ["Where do I collect medicines?", "At the pharmacy on the ground floor. You can pay there by cash, card or UPI."],
]
_FAQ = ((0, r"\b(timings?|opening hours|open today|visiting hours|when can i visit)\b"), (1, r"\b(where (is|are) ((the |your )(hospital|clinic)|you\b)|address|directions?|location|how do i (reach|get there))\b"),
        (2, r"\bwhat (should|do) i (need to )?bring\b"), (3, r"\bwhich insurance|\bwhat insurance|\bdo you (accept|take) \w*\s?insurance"), (4, r"\bwhere is the pharmacy|\bcollect (my |the )?medicines\?"))


def _fmt(d: datetime) -> str:
    return f"{d:%a} {d.day} {d:%b}, {d.hour % 12 or 12}:{d:%M %p}"


def _days(now: datetime, skip: int = 0) -> list:
    """The next three days with an outpatient clinic, from tomorrow. Fixed times, so every rehearsal looks the same."""
    out, d = [], now.date()
    while len(out) < 3 + skip:
        d += timedelta(days=1)
        if d.weekday() != 6:
            out.append(d)
    return [[datetime.combine(x, h) for h in HOURS] for x in out[skip:]]


def new(now: datetime) -> dict:
    s = {"id": now.isoformat(), "msgs": [], "journey": None, "ask": None, "appt": None, "offer": None, "doctor": JOSHI, "chosen": False, "care": None, "said": [], "same": False, "person": False, "side": None, "files": [], "reports": False}
    _add(s, now, f"👋 Welcome back, {NAME}!\nI'm your MAA ENT assistant. How can I help you today?", card={"k": "tiles", "items": TILES})
    return s


def _add(s, now, body, who="assistant", card=None, chips=(), name="", files=()):
    s["msgs"].append({"who": who, "body": body.replace("{name}", NAME), "at": f"{now.hour % 12 or 12}:{now:%M %p}", "card": card, "chips": list(chips), "name": name, "files": list(files)})


def _strip(text: str) -> str:
    """The journey's reply without its list: the card shows the medicines."""
    return "\n".join(line for line in text.split("\n") if not line.startswith("- ")).replace("with your medicines:", "with your medicines below.").replace("collect them at", "collect your medicines at")


def respond(s: dict, text: str, now: datetime, files=()) -> None:
    """One line from the patient, and every message it causes. Danger signs come first, whatever is going on."""
    text = text.strip()[:1000]
    if not text:
        return
    t = nlu.normalize(text).rstrip(".!")
    _add(s, now, text, "patient", files=files)
    out = lambda body, **kw: _add(s, now, body, **kw)                                           # noqa: E731
    if nlu.is_urgent_text(t) or nlu.is_deterioration_text(t) or qa.danger(t):
        return out(fixed("English", "urgent").replace(" I've flagged this as urgent.", ""), card={"k": "alert", "title": "Emergency care, open 24 hours", "sub": "Road No. 36, Jubilee Hills", "button": "Call 108"})
    if s["person"]:
        s["person"] = False
        out(f"Thank you, {NAME}, I've noted that and I'll take care of it. AskNone can help you with anything else meanwhile.", who="human", name=f"{RELATIONS}, patient relations")
        return out(f"{RELATIONS} has handed the chat back to AskNone.", who="system")
    t, side, s["side"] = qa.in_english(t), s["side"], None
    if side and re.search(r"^(yes|yeah|yep|ya|ok|okay|sure|please|haan|ji)( (please|do|sure|thanks|go ahead|book it|book one))*$", t):
        t = "talk to someone" if side == "person" else "book an appointment"
    for step in (_dialog, _desk, _journey, _menu, _everyday, _small):
        if step(s, t, text, now, out, files):
            return
    out(f"Sorry, I didn't catch that, {NAME}. You can tap one of these, or say it another way.", **({"chips": _next(s)} if _next(s) else {"card": {"k": "tiles", "items": TILES}}))


def _next(s) -> list:
    """The buttons that lead on: the answer to the question still open, else the story's next step."""
    return {"confirm": ["Confirm and proceed"], "same": ["It's the same problem", "Something new"], "still": ["It's the same problem", "Something new", "No, I'm fine"], "slot": ["Yes, book it", "Another day"],
            "cancel": ["Yes, cancel it", "Keep it"]}.get(s["ask"]) or sim.chips(s["journey"])


def _tell(s, out, found) -> bool:
    """One of the set answers. What was being done stays open: a visit is offered only when nothing is, and an offered person is for the very next message."""
    answer, buttons = found
    nxt = _next(s)
    if buttons == qa.BOOK and (nxt or s["ask"] or s["journey"]):
        answer, buttons = re.sub(r" (Shall I (book|find)|I can book you)[^.?]*[.?]", "", answer), []
    if buttons:
        s["side"] = {"Talk to someone": "person", "Book an appointment": "book"}.get(buttons[0])
    out(_fill(s, answer), chips=[*buttons[:1], *nxt] if nxt and buttons else buttons or nxt)
    return True


def _role(doctor) -> str:
    """"ear and hearing specialist", for the middle of a sentence."""
    role = DOCTORS[doctor].split(",")[0]
    return role[0].lower() + role[1:]


def _fill(s, answer) -> str:
    return answer.replace("{doctor}", s["doctor"]).replace("{role}", _role(s["doctor"]))


def _desk(s, t, text, now, out, files) -> bool:
    """Parking, fees, visitors: never part of a story, so read before it. A new complaint in the same message goes first."""
    if files:
        return False
    if qa.OTHERS.search(t):
        out(f"I can only talk about your own care here, {NAME}, so other patients' details stay private too.", chips=_next(s))
        return True
    if other := re.search(r"\bfor (my|our) (son|daughter|child|kid|baby|wife|husband|mother|father|mom|mum|dad|brother|sister|friend|parents?)\b", t):
        if re.search(r"\b(book|appointment|doctor|visit|see|admit\w*|slot)\b", t):
            return _for_family(s, out, other.group(2), "Of course", qa.care(t))
    kind = qa.care(t)
    if (other := qa.RELATIVE.search(t)) and kind and not qa.OWN.search(t):
        return _for_family(s, out, other.group(1), "I'm sorry to hear that", kind)
    if (kind or qa.elsewhere(t)) and qa.asks_for_a_doctor(t) and not re.search(r"\binsur\w*|\bpharmacy\b", t):          # the problem is already told: straight to the doctor, no old visit
        return _suggest(s, t, now, out)
    found = qa.find(qa.EARLY, t)
    return bool(found) and _tell(s, out, found)


def _for_family(s, out, who, lead, kind=None) -> bool:
    s["side"] = "person"
    child = re.search(r"son|daughter|child|kid|baby", who)
    doctor = CHILDREN if child and kind in ("ear", "nose", "throat", "sleep", "allergy", "hearing", "balance", "neck") else CARE.get(kind)
    out(f"{lead}, {NAME}. " + (f"{doctor}, our {_role(doctor)}, is the right person for your {who}. " if doctor else "") + "I can only book for you in this chat, so shall I bring in someone who can book it?", chips=qa.PERSON)
    return True


def _suggest(s, t, now, out, lead=None) -> bool:
    """The right doctor for the words they used, and that doctor's first free time."""
    kind, dept = qa.care(t, bare=True), qa.elsewhere(t)
    if not s["chosen"]:
        s["doctor"] = CARE.get(kind) or (CARE["general"] if dept else JOSHI)
    s["care"], s["same"] = kind or ("general" if dept else None), False
    s["said"].append(f"{t} ({kind})" if kind in ("ear", "nose", "throat") else t)
    if dept and not kind:
        lead = f"We don't have {'an' if dept[0] == 'e' else 'a'} {dept} specialist here, {NAME}, but"
    _offer(s, now, out, lead or (f"Of course, {NAME}." if kind == "hearing" else _sorry(t) if sim.reports_trouble(t) or kind else f"Of course, {NAME}."))
    return True


_NEXT_WEEK = re.compile(r"\bnext week\b|\b(in|after) (two|2) weeks\b|\bafter (that|i (get|come|am|'?m) back)\b")


def _everyday(s, t, text, now, out, files) -> bool:
    """What the script does not know: complaints in other words, medical questions, and everyday ones."""
    part, other = qa.care(t), None if qa.OWN.search(t) else qa.RELATIVE.search(t)
    advice, known = qa.wants_advice(t), qa.find(qa.LATER, t)
    if re.search(r"\b(last|previous|old|earlier) (visit|appointment|time|check-?up|care|treatment|medicines?|medication)\b|\bwhen (did|was) i\b|\bhow (long|much time) did (it|that)\b|\b(was|did) (it|i) (get )?(cured?|heal\w*|better|clear\w*)\b|\bwhat was (the|my) (cure|treatment|medicines?|medication|problem)\b", t):
        _last_visit(s, out)
        out("Is it the same problem today, or something new?" if s["ask"] in ("same", "still") else "Is there anything else you'd like to know?", chips=_next(s) or ["Can I check my reports?", "Book an appointment"])
        return True
    if other and (part or qa.elsewhere(t) or re.search(r"\badmit\w*", t)):
        return _for_family(s, out, other.group(1), "I'm sorry to hear that", part)
    if re.search(r"\bhow (is|are|was)\b|\b(stable|update|latest|news|doing|discharged?)\b", t) and (other or re.search(r"\b(mom|mum|mummy|dad|papa|he|she|him|her)\b", t)) or re.search(r"\bpapa\b|पापा|मरीज़", t):
        s["side"] = "person"
        out(f"I can only see your own details here, {NAME}. Shall I bring in someone who can tell you more?", chips=qa.PERSON)
        return True
    if _NEXT_WEEK.search(t):
        s["ask"], s["offer"] = "slot", {"days": _days(now), "picked": _days(now)[0][0], "moving": bool(s["appt"])}
        return _dialog(s, t, text, now, out, files)
    if found := qa.test_price(t):
        return _tell(s, out, (found, qa.BOOK))
    if re.search(r"\bcan i come\b|\bcome (at|on|by|tomorrow)\b", t):
        s["doctor"], s["ask"], s["offer"] = JOSHI, "slot", {"days": _days(now), "picked": _days(now)[0][0], "moving": bool(s["appt"])}
        return _dialog(s, t, text, now, out, files) or _tell(s, out, ("Of course, {name}. Which day suits you?", []))
    if known and not advice and (not part or sim._ASKS.search(t)):                                  # "who is the best doctor for sinus?" is not a complaint
        return _tell(s, out, known)
    if part or advice:
        if s["ask"] == "cancel" or (advice and (s["ask"] == "slot" or s["appt"])) or (s["journey"] and s["journey"]["step"] not in ("booked", "over", "home")):
            out(f"I can't advise on that, {NAME}, but {s['doctor']} can go through it with you.", chips=_next(s))
        elif nlu.names_a_medicine(t) and advice:
            out(f"I can't advise on medicines, {NAME}. Please check with the doctor who gave it to you before you take it.", chips=_next(s))
        elif part or qa.elsewhere(t):
            return _suggest(s, t, now, out, f"I can't advise on that, {NAME}, but" if advice or t.endswith("?") else None)
        else:
            return _tell(s, out, ("That's one for your doctor, {name}. Shall I book a time?", qa.BOOK))
        return True
    if qa.elsewhere(t) and not s["ask"] == "cancel":
        return _suggest(s, t, now, out)
    if re.search(r"\bi('ve| have) (got )?(a |some )?(problem|issue|trouble)s?\b", t):
        _ask_trouble(s, out, f"I'm sorry to hear that, {NAME}.")
        return True
    if re.search(r"\b(pain|hurts?|hurting|ache|aching|not (feeling )?well|sick|unwell|ill)\b", t):                    # in pain, but not where
        _ask_trouble(s, out, _sorry(t), "Where does it hurt?" if re.search(r"pain|hurt|ach", t) else "What's been troubling you?")
        return True
    if re.search(r"\bresults?\b|रिज़ल्ट|रिपोर्ट", t):
        return _menu(s, "check my reports", text, now, out, files)
    if re.search(r"\bdr\.? \w+|\bdoctors?\b.*\b(sit|come|in|days?|kab|din|baith\w*|timings?|hours|here|available)\b|डॉक्टर", t):
        return _menu(s, "which doctors are available", text, now, out, files)
    return False


# ---------------------------------------------------------------------------------------------------------------- booking
def _complaint(t: str) -> bool:
    return bool(sim.names_surgical_case(t) or re.search(r"\b(ears?|throat|nose|nasal|sinus|voice|tonsils?)\b", t)) and sim.reports_trouble(t)


def _slots(s, picked) -> dict:
    return {"k": "slots", "doctor": {"k": "person", "name": s["doctor"], "sub": DOCTORS[s["doctor"]], "doctor": True}, "picked": _fmt(picked),
            "days": [[f"{d[0]:%a}", f"{d[0].day} {d[0]:%b}", [[_fmt(x).split(", ")[1], _fmt(x)] for x in d]] for d in s["offer"]["days"]]}


def _opens(doctor) -> int:
    """Which of the day's times is a doctor's first: 10:00 for the three busiest, so rehearsals look the same, spread out for the rest."""
    n = list(DOCTORS).index(doctor)
    return 0 if n < 3 else n % 4


def _offer(s, now, out, lead, skip=0, picked=None, moving=False):
    days = _days(now)
    picked = picked or days[min(skip, 2)][_opens(s["doctor"])]
    s["offer"], s["ask"] = {"days": days, "picked": picked, "moving": moving}, "slot"
    ask = f"is also free on **{_fmt(picked)}**, shall I move it?" if moving else f"our {_role(s['doctor'])}, is available to see you on **{_fmt(picked)}**, shall I book it for you?"
    out(f"{lead} {s['doctor']}{'' if moving else ','} {ask}", card=_slots(s, picked))


def _pick(s, t, text):
    """(the time named in the message, whether it is a clear choice). Buttons send the whole time; people say "tomorrow" or "3 pm"."""
    days, cur = s["offer"]["days"], s["offer"]["picked"]
    if exact := [x for d in days for x in d if _fmt(x).lower() == text.lower()]:
        return exact[0], True
    pool, low = [x for d in days for x in d], t
    named = [d for d in days if re.search(rf"\b({d[0]:%a}|{d[0]:%A}|{d[0].day} {d[0]:%b}|{d[0].day} {d[0]:%B})\b", low, re.I)]
    if re.search(r"\btomorrow\b", low):
        named = [days[0]]
    elif re.search(r"\b(another|other|different|next) day\b|\b(can'?t|cannot|not) (make|come|free|possible|available)\b|\bnot (that|this) day\b", low) and not named:
        named = [days[min(1 + next(i for i, d in enumerate(days) if cur in d), 2)]]
    if named:
        pool = named[0]
    clock = re.search(r"\b(\d{1,2})(?:[:.](\d\d))?\s*(am|pm|a\.m|p\.m|o'?clock)?\b", re.sub(r"\b\d{1,2} (?=[a-z]{3})(?!am|pm|o)", "", low))
    if clock:
        h, m = int(clock.group(1)), int(clock.group(2) or 0)
        hit = [x for x in (pool if named else next(d for d in days if cur in d)) if x.hour % 12 == h % 12 and x.minute == m]
        return (hit[0], True) if hit else (None, False)
    if re.search(r"\b(afternoon|evening|later)\b", low):
        pool = [x for x in (pool if named else next(d for d in days if cur in d)) if x.hour >= 12]
        return pool[0], False
    if re.search(r"\bmorning\b", low) and not named:
        return next(d for d in days if cur in d)[0], False
    return (pool[0], False) if named else (None, False)


def _booked(s, now, out, when, moved):
    first = s["appt"] is None or not moved
    s["appt"], s["offer"], s["ask"] = when, None, None
    if first:
        s["journey"] = sim.start(s["said"], s["same"], "ENT", s["doctor"], _fmt(when), when.date().isoformat(), s["journey"])
        if s["care"] in sim.MEDICINE and s["care"] not in ("ear", "nose", "throat") and s["journey"]["step"] == "booked":
            s["journey"]["case"] = s["care"]
        elif s["care"] in ("general", "bones") and s["journey"]["step"] == "booked":
            s["journey"]["case"] = "other"
        s["said"], s["same"], s["care"], s["chosen"] = [], False, None, False
    elif s["journey"]:
        s["journey"].update(when=_fmt(when), day=when.date().isoformat())
    ticket = {"k": "ticket", "title": "Appointment moved" if moved else "Appointment confirmed", "rows": [["calendar", "When", _fmt(when)], ["people", "Doctor", f"{s['doctor']}, {DOCTORS[s['doctor']]}"],
              ["pin", "Where", "Outpatient desk, Jubilee Hills"], ["report", "Bring", "Photo ID and any old reports"]], "ref": f"Booking {when:%d%m}-{when:%H%M}", "buttons": [["Reschedule", "I want to reschedule"]]}
    out(f"Done, {NAME}, you're moved to **{_fmt(when)}** with {s['doctor']}. Anything else?" if moved else f"You're booked, {NAME}: {s['doctor']}, our {_role(s['doctor'])}, on **{_fmt(when)}**. Anything else?",
        card=ticket, chips=sim.chips(s["journey"]))


def _ask_same(s, out, lead=""):
    s["ask"] = "same"
    out(f"{lead}You last visited {JOSHI} on **{VISIT_DAY}** for {SITE_VISIT['problem']}. Is it the same problem today, or something new?",
        card={"k": "rows", "title": "Your last visit", "rows": [["calendar", "Date", VISIT_DAY], ["people", "Doctor", JOSHI], ["report", "Visited for", "Sinus problem"], ["pill", "Medicine", "Nasal spray, 8 weeks"]]},
        chips=["It's the same problem", "Something new"])


def _last_visit(s, out) -> None:
    out(f"Here's everything from your last visit, {NAME}. You saw {JOSHI} on **{VISIT_DAY}**, and the problem had cleared by **{WELL_AGAIN}**, 8 weeks later.", card=LAST_VISIT)


def _ask_trouble(s, out, lead, question="What's been troubling you?"):
    s["ask"] = "trouble"
    out(f"{lead} {question}", card={"k": "options", "items": TROUBLES})


def _sorry(t) -> str:
    return f"Sorry that you're hurting, {NAME}." if re.search(r"\b(hurt\w*|pain\w*|sore|aches?)\b", t) else f"Sorry that you're not feeling well, {NAME}."


def _trouble(s, t, now, out):
    return _suggest(s, t, now, out)


def _later_week(now, t) -> list:
    """Three clinic days in the week they name: "next week", or the one after when they are away next week."""
    away = bool(re.search(r"\b(travel\w*|away|out of (town|station)|busy|not here|on leave|two weeks|2 weeks)\b", t))
    monday = (now + timedelta(days=7 - now.weekday() + 7 * away)).date()
    skip = next(i for i in range(20) if _days(now, i)[0][0].date() >= monday)
    return _days(now, skip)


def _dialog(s, t, text, now, out, files) -> bool:
    """The answer to the question asked last. False: it was not an answer, so the message is read on its own."""
    ask, no = s["ask"], bool(re.search(r"^(no|nope|nah)\b", t))
    yes = bool(sim._YES.search(t)) and not re.search(r"\b(how|what|where|who|why|when|which)\b", t)          # "ok, how much is it?" is a question, not a yes
    if ask == "confirm":
        if re.search(r"\bchange\b|\bsomeone else\b|\bnot me\b", t) or no:
            s["ask"] = "who"
            out(f"No problem, {NAME}. Who is the visit for?", chips=["It's for me", "Someone else"])
            return True
        if yes or re.search(r"\b(confirm\w*|proceed|correct|right|that'?s me)\b", t):
            _ask_same(s, out, f"Thank you, {NAME}. ")
            return True
    if ask == "who":
        if re.search(r"\b(me|myself|mine)\b", t):
            _ask_same(s, out, f"Thank you, {NAME}. ")
            return True
        if re.search(r"\b(else|wife|husband|son|daughter|mother|father|friend|child)\b", t):
            s["ask"] = None
            out("Of course. They'd need to sign in with their own number first, so that their details stay private. Is there anything I can do for you meanwhile?", card={"k": "tiles", "items": TILES})
            return True
    if ask == "confirm" and qa.care(t):
        return _trouble(s, t, now, out)
    if ask in ("same", "still"):
        if (_complaint(t) or qa.care(t)) and not re.search(r"\bsinus\b|\bsame\b", t):
            return _trouble(s, t, now, out)
        if re.search(r"\b(something|anything|it'?s) (new|different|else)\b|\bnew (problem|issue|one)\b|\bdifferent\b|\bnot the same\b", t):
            _ask_trouble(s, out, f"Thanks for telling me, {NAME}.")
            return True
        if ask == "still" and (no or re.search(r"\b(fine|better|good|well)\b", t)):
            s["ask"] = None
            out(f"That's lovely to hear, {NAME}. I'm here whenever you need me.")
            return True
        if yes or re.search(r"\b(same|sinus|again|still)\b", t):
            s["same"], s["doctor"], s["care"] = True, JOSHI, None
            _offer(s, now, out, f"Sorry that it's {'troubling you again' if ask == 'still' else 'still troubling you'}, {NAME}.")
            return True
    if ask == "trouble" and (qa.care(t, bare=True) or qa.elsewhere(t) or re.search(r"\b(hear\w*|voice|eyes?|skin)\b", t)):
        return _trouble(s, t, now, out)
    if ask == "slot":
        if qa.find(qa.EARLY, t) or qa.wants_advice(t) or re.search(r"\bcancel\b", t):
            return False
        when, sure = _pick(s, t, text)
        moving = s["offer"]["moving"]
        if _NEXT_WEEK.search(t):
            s["offer"]["days"] = _later_week(now, t)
            s["offer"]["picked"] = when = s["offer"]["days"][0][_opens(s["doctor"])]
            out(f"No problem, {NAME}. {s['doctor']} is free on **{_fmt(when)}**, shall I book that?", card=_slots(s, when))
            return True
        if re.search(r"\b(today|tonight|right now|asap|immediately|earliest|sooner|sunday)\b", t) and not when:
            first = s["offer"]["picked"] = s["offer"]["days"][0][_opens(s["doctor"])]
            out(f"{'We are closed on Sunday' if 'sunday' in t else 'Nothing is free today'}, {NAME}. The first time is **{_fmt(first)}**, shall I book it?", card=_slots(s, first))
            return True
        if when and (sure or (yes and not no)):
            _booked(s, now, out, when, moving)
        elif when:
            s["offer"]["picked"] = when
            out(f"No problem, {NAME}. {s['doctor']} is also free on **{_fmt(when)}**, shall I book that?", card=_slots(s, when))
        elif yes and not re.search(r"\d", t):
            _booked(s, now, out, s["offer"]["picked"], moving)
        elif no or re.search(r"\d ?(am|pm)\b|\d[:.]\d\d", t):
            out(f"No problem, {NAME}. These are the times I can see, which one suits you?", card=_slots(s, s["offer"]["picked"]))
        else:
            return False
        return True
    if ask == "cancel":
        if re.search(r"\b(keep|don'?t|do not)\b", t) or no:
            s["ask"] = None
            out(f"All good, {NAME}, your visit on **{_fmt(s['appt'])}** stays as it is.", chips=sim.chips(s["journey"]))
            return True
        if yes or re.search(r"\bcancel\b", t):
            when, s["ask"], s["appt"], s["journey"] = _fmt(s["appt"]), None, None, None
            out(f"Your visit on **{when}** is cancelled, {NAME}. Shall I find you another time?", chips=["Book an appointment", "No, thank you"])
            return True
    return False


# ---------------------------------------------------------------------------------------------------------------- the hospital journey
def _med_card(case, title="Your medicines"):
    items = []
    for name, how in (sim.MEDICINE.get(case) or sim.SURGERY[case])["medicines"]:
        items.append([name, how, [bool(re.search(r"\bmorning|breakfast", how)), "afternoon" in how, bool(re.search(r"\bnight|dinner", how))]])
    return {"k": "meds", "title": title, "items": items}


def _dates_card(j, buttons=()):
    return {"k": "rows", "title": "Your dates", "rows": [["report", "Tests", f"{sim._day(j['tests'])}, 9:00 AM"], ["calendar", sim.SURGERY[j["case"]]["name"].removeprefix("a ").capitalize(), f"{sim._day(j['surgery'])}, 8:00 AM"]], "buttons": list(buttons)}


def _split(j):
    m = sim.money(j)
    first = ["Insurer pays", sim.inr(m["insurer"])] if m["insurer"] else ["Deposit", sim.inr(m["deposit"])]
    return {"k": "split", "total": ["Total", sim.inr(m["total"])], "a": first, "b": ["You pay", sim.inr(m["now"])], "part": round(100 * (m["insurer"] or m["deposit"]) / m["total"])}


def _papers(j, files=()):
    return {"k": "files", "title": "Papers for your insurance", "items": [[x, x in files] for x in ("Aarogyasri card" if j["pay"] == "scheme" else "Insurance card", "Photo ID")]}


def _stage_card(before, j):
    """The picture that goes with the step the story just reached."""
    step, sur, med = j["step"], sim.SURGERY.get(j["case"]), sim.MEDICINE.get(j["case"])
    if step == "pharmacy":
        return {**_med_card(j["case"]), "total": ["Pharmacy, ground floor", sim.inr(med["cost"])]}
    if step == "advised":
        return {"k": "rows", "title": f"{j['doctor']}'s notes", "rows": [["report", "Advised", sur["name"].removeprefix("a ").capitalize()], ["clock", "Stay", f"{sur['nights']} nights" if sur["nights"] else "Home the same evening"], ["rupee", "Estimate", sim.inr(sur["estimate"])]]}
    if step == "how":
        return {"k": "options", "items": [["shield", "Cashless", "Your insurer pays the hospital", "Cashless"], ["rupee", "Pay first, claim later", "You pay, then your insurer pays you", "Pay first, claim later"], ["card", "Aarogyasri", "The government scheme", "Aarogyasri"]]}
    if step == "papers":
        return _papers(j)
    if step == "dates":
        return _dates_card(j)
    if step == "tests":
        return {**_dates_card(j), "k": "ticket", "title": "Dates confirmed", "ref": "Bring a photo ID and any old reports"}
    if step == "ready":
        return {"k": "checks", "title": "Before you come in", "items": ["Nothing to eat or drink after midnight", "Bring a photo ID", "Bring any old reports"], "foot": f"{sim._day(j['surgery'])}, 8:00 AM"}
    if step == "admitted":
        m = sim.money(j)
        return {"k": "ticket", "title": "You're checked in", "rows": [["bed", "Bed", "4"], ["people", "Surgeon", j["doctor"]], *([["rupee", "Deposit received", sim.inr(m["deposit"])]] if m["deposit"] else [])], "ref": "Consent form comes next, with your doctor"}
    if step == "bill":
        return {**_med_card(j["case"], "Medicines to take home"), "split": _split(j)}
    if step == "home":
        n = j["review"]
        return {"k": "steps", "title": "Your care plan", "items": [["Surgery", sim._day(j["surgery"]), "done"], *([f"Check-up {i + 1}: {r[2].removeprefix('the first check, ').removeprefix('the second check, ')}", sim._day(sim._review_day(j, i)), "done" if i < n else "now" if i == n else "next"]
                for i, r in enumerate(sur["reviews"]))]}
    if step == "over":
        return {"k": "stars", "title": "How was your visit today?"}
    return None


def _journey(s, t, text, now, out, files) -> bool:
    j = s["journey"]
    if not j:
        return False
    if files and j["step"] == "papers":
        s["files"] = sorted(set(s["files"]) | set(files))
        left = [x for x, done in _papers(j, s["files"])["items"] if not done]
        if left:
            out(f"Thank you, {NAME}. I just need your {left[0][0].lower() + left[0][1:] if left[0] != 'Aarogyasri card' else left[0]} now.", card=_papers(j, s["files"]))
            return True
        t = "i've shared my documents"
    if surgeon := sim.for_the_surgeon(j, t):
        out(surgeon, chips=sim.chips(j))
        return True
    got = sim.advance(j, t, now.date())
    if not got:
        return _question(s, j, t, out)
    after, reply = got
    s["ask"] = s["offer"] = None
    if reply is sim.PERSON and j["step"] != sim.PERSON:
        s["journey"] = after
        out(f"Thank you, {NAME}, your papers are complete and with our insurance desk now. A person there has to approve them, usually within an hour, and you can ask me anything meanwhile.",
            card={"k": "steps", "title": "Insurance approval", "items": [["Papers received", "Just now", "done"], ["Insurance desk is checking", "A person reviews this", "now"], ["Decision", "Usually within an hour", "next"]]}, chips=sim.chips(after))
        return True
    if reply is sim.PERSON:
        words, after, reply = sim.approve(j, now.date())
        out(f"{OFFICER} from the insurance desk has joined the chat.", who="system")
        out(words, who="human", name=f"{OFFICER}, insurance desk", card={**_split(after), "title": "Approved"})
        out(f"{OFFICER} has handed the chat back to AskNone.", who="system")
    if after["step"] == "tests":
        s["reports"] = False
    if after["step"] == "ready":
        s["reports"] = True
    s["journey"] = after
    if after["step"] in ("home", "over", "advised", "pharmacy"):
        s["appt"] = None
    if j["step"] == "again" and after["step"] == "booked":
        s["appt"], s["doctor"] = datetime.combine(datetime.fromisoformat(after["day"]).date(), time(10)), after["doctor"]
    card = _stage_card(j, after)
    out(_strip(reply), card=card, chips=[] if card and card["k"] == "options" else sim.chips(after))
    return True


def _question(s, j, t, out) -> bool:
    """Questions along the way, answered from what the patient has already been told."""
    case, step, chips = j["case"], j["step"], sim.chips(j)
    med, sur = sim.MEDICINE.get(case), sim.SURGERY.get(case)
    told = step in ("pharmacy", "over") if med else step in ("bill", "home", "checked", "again", "over")
    if sim.reports_trouble(t) and _complaint(t):
        return False
    if re.search(r"\b(skip|stop taking|double|side effects?|safe|alcohol|instead)\b", t):
        out(f"I can't advise on that, {NAME}, but {j['doctor']} can. Shall I book you a time?", chips=["Book an appointment", *chips])
        return True
    if told and re.search(r"\b(when|how|what|which|many|remind)\b", t) and re.search(r"\b(medicines?|tablets?|drops?|spray|gargle|rinse|syrup)\b", t):
        for name, how in (med or sur)["medicines"]:
            if name.split()[-1].lower().rstrip("s") in t:
                out(f"Your {name[0].lower() + name[1:]}, {NAME}: {how}.", card=_med_card(case), chips=chips)
                return True
        out(f"Here they are again, {NAME}.", card=_med_card(case), chips=chips)
        return True
    if med and step == "pharmacy" and re.search(r"\bpay\b|\bhow much\b|\bpharmacy\b|\bcost\b", t):
        out(f"At the pharmacy on the ground floor, {sim.inr(med['cost'])} by cash, card or UPI. Then you can head home.", chips=chips)
        return True
    if sur and step != "booked":
        m, known = sim.money(j), step in sim._AFTER[sim._AFTER.index("dates"):] and j["pay"]
        if step == sim.PERSON and re.search(r"\bcover\w*|\bhow much\b", t):
            out(f"I don't know that yet, {NAME}. The covered amount is only set once the insurance desk approves it, and the estimate is {sim.inr(m['total'])}.", chips=chips)
            return True
        if step == sim.PERSON and re.search(r"\bwho\b", t):
            out(f"A person at our insurance desk, {NAME}. I'll tell you here as soon as they reply.", chips=chips)
            return True
        if not known and re.search(r"\b(bill|cost|how much|estimate|price|expens\w*)\b", t):
            out(f"The estimate is {sim.inr(m['total'])}, {NAME}. What you pay yourself depends on how you choose to pay.", chips=chips)
            return True
        if known and re.search(r"\b(bill|pay|cost|cover\w*|how much|deposit)\b", t):
            part = f"your insurer pays {sim.inr(m['insurer'])}" if m["insurer"] else f"the deposit at admission is {sim.inr(m['deposit'])}"
            out(f"The total is {sim.inr(m['total'])} and {part}, so {'the remaining ' + sim.inr(m['now']) + ' is yours to pay when you go home' if m['now'] else 'there is nothing for you to pay'}.", card=_split(j), chips=chips)
            return True
        if re.search(r"\b(papers?|documents?)\b", t) and re.search(r"\b(which|what|need)\b", t):
            out(f"For insurance, I only need your insurance or Aarogyasri card and a photo ID, {NAME}.", chips=chips)
            return True
        if j["pay"] == "claim" and step in ("home", "checked", "over") and re.search(r"\b(send|claim|insurer)\b", t):
            out(f"Send the discharge summary, the final bill and the payment receipts to your insurer within 15 days, {NAME}.",
                card={"k": "checks", "title": "For your claim", "items": ["Discharge summary", "Final bill", "Payment receipts"], "foot": "Within 15 days"}, chips=chips)
            return True
        if step in ("tests", "ready") and re.search(r"\b(eat|drink|food|water|fast\w*)\b", t):
            out(f"Nothing to eat or drink after midnight before your surgery on **{sim._day(j['surgery'])}, 8:00 AM**, {NAME}, and that includes water.", chips=chips)
            return True
        if step in ("home",) and sim.asks_when(j, t):
            n = j["review"]
            out(f"Your next visit is **{sim._day(sim._review_day(j, n))}**, for {sur['reviews'][n][2]}.", card=_stage_card(j, j), chips=chips)
            return True
        if step in ("dates", "tests", "ready") and sim.asks_when(j, t):
            out(f"Your tests are on **{sim._day(j['tests'])}, 9:00 AM** and the surgery is on **{sim._day(j['surgery'])}, 8:00 AM**, {NAME}.", card=_dates_card(j), chips=chips)
            return True
    if step == "booked" and s["appt"] and sim._ASKS.search(t) and re.search(r"\bwhen\b|\bwhat time\b", t) and re.search(r"\b(visit|appointment)\b", t):
        out(f"You're seeing {j['doctor']} on **{_fmt(s['appt'])}**, {NAME}.", chips=chips)
        return True
    if re.search(r"\b(what(('| i)?s| happens)? next|what now|how long|diagnos\w*|what did the doctor)\b", t):
        if said := sim.lookup(j, t):
            out(said, chips=chips)
            return True
    return False


# ---------------------------------------------------------------------------------------------------------------- the menu, reports, people
def _menu(s, t, text, now, out, files) -> bool:
    j, chips = s["journey"], sim.chips(s["journey"])
    if not re.search(r"\b(last|previous|miss(ed)?|cancel|reschedul\w*|change|move|shift|postpone|book me|over|done|finished)\b", t) and (re.search(demo.MY_APPT, t) or re.search(r"\b(when|what time|which (day|doctor)|do i have|remind me)\b.*\bmy\b.*\b(appointment|visit|booking|slot)\b|\bmeri appointment\b|(मेरी|मेरा) (अपॉइंटमेंट|विज़िट)", t)):
        if s["appt"]:
            out(f"You're seeing {s['doctor']} on **{_fmt(s['appt'])}**, {NAME}.", chips=chips)
        else:
            _tell(s, out, ("You don't have an upcoming appointment, {name}. Shall I book one for you?", qa.BOOK))
        return True
    if files:
        out(f"Thank you, {NAME}, I've got your {files[0].lower() if files[0] != 'Photo ID' else 'photo ID'}. I'll keep it ready for {s['doctor']}.", chips=chips)
        return True
    if re.search(r"\b(talk|speak|connect me|chat) (to|with)\b|\b(real|human) (person|agent)\b|\bcall me\b", t):
        s["person"] = True
        out(f"Of course, {NAME}. I'm bringing in our patient relations team now.")
        out(f"{RELATIONS} from patient relations has joined the chat.", who="system")
        out(f"Hello {NAME}, this is {RELATIONS.split()[0]}. I can see your chat, so you don't need to repeat anything. How can I help?", who="human", name=f"{RELATIONS}, patient relations")
        return True
    if re.search(r"\breschedul\w*|\bcancel\b|\b(change|move|shift|postpone) (my |the )?(appointment|visit|booking|time|date)\b", t):
        if s["appt"] and re.search(r"\bcancel\b", t) and not re.search(r"\breschedul", t):
            s["ask"] = "cancel"
            out(f"Shall I cancel your visit with {s['doctor']} on **{_fmt(s['appt'])}**, {NAME}?", chips=["Yes, cancel it", "Keep it"])
        elif s["appt"] and re.search(r"\bcancel\b", t):
            out(f"Here's your visit, {NAME}. What would you like to do?", card={"k": "rows", "title": "Your appointment", "rows": [["calendar", "When", _fmt(s["appt"])], ["people", "Doctor", s["doctor"]]],
                "buttons": [["Change the time", "I want to reschedule"], ["Cancel it", "Cancel my visit"]]})
        elif s["appt"]:
            i = next((n for n, d in enumerate(_days(now)) if s["appt"] in d), 0)
            _offer(s, now, out, f"No problem, {NAME}.", picked=_days(now)[min(i + 1, 2)][0], moving=True)
        elif j and j["step"] in ("tests", "ready"):
            out(f"Here are your dates, {NAME}. I can move the surgery if you need.", card=_dates_card(j, [["Change the surgery date", "Can I change the surgery date?"]]), chips=chips)
        else:
            out(f"You don't have an upcoming appointment, {NAME}. Shall I book one for you?", chips=["Book an appointment", "No, thank you"])
        return True
    if m := re.search(r"\b(open|view|show|see) (me )?(my |the )?(sinus ct scan|nasal endoscopy|pre-surgery tests?)\b", t):
        name = {"s": "sinus CT scan", "n": "nasal endoscopy", "p": "pre-surgery tests"}[m.group(4)[0]]
        day = "this visit" if name.startswith("pre") else VISIT_DAY
        out(f"Here's your {name} from {day}, {NAME}. {JOSHI} can take you through what it says.", card={"k": "report", "title": name[0].upper() + name[1:], "sub": f"{day}  |  {JOSHI}"}, chips=chips or ["Book an appointment"])
        return True
    if re.search(r"\breports?\b|\btest results?\b|\bscan results?\b", t):
        rows = [["Sinus CT scan", VISIT_DAY, "View my sinus CT scan"], ["Nasal endoscopy", VISIT_DAY, "View my nasal endoscopy"]]
        if s["reports"]:
            rows.insert(0, ["Pre-surgery tests", "This visit", "View my pre-surgery tests"])
        out(f"These reports are ready, {NAME}. Which one would you like to see?", card={"k": "reports", "items": rows}, chips=chips)
        return True
    if re.search(r"\bdoctors?\b.*\b(available|availability|free|today|tomorrow|list)\b|\b(available|which|what) doctors?\b|\bdoctor availability\b", t):
        first = _days(now)[0]
        out(f"These doctors have free times, {NAME}. Who would you like to see?", card={"k": "doctors", "items": [[d, what, _fmt(first[_opens(d)]), f"Book {d}"] for d, what in DOCTORS.items()]})
        return True
    if doctor := next((d for d in DOCTORS if re.search(rf"\b{d.split()[-1].lower()}\b", t) and re.search(r"\b(book|see|meet|appointment)\b", t)), None):
        s["doctor"], s["chosen"] = doctor, True
        if doctor == JOSHI and not j:
            _ask_same(s, out)
        else:
            _ask_trouble(s, out, f"Of course, {NAME}.")
        return True
    if re.search(r"\bfollow ?-?up care\b|\bcare plan\b|\bafter ?care\b", t):
        if j and j["step"] == "home":
            out(f"Here's your care plan, {NAME}.", card=_stage_card(j, j), chips=chips)
        elif j and j["step"] != "booked" and (j["case"] in sim.MEDICINE or j["step"] in ("bill", "checked", "over")):
            out(f"Here's what {j['doctor']} gave you, {NAME}. Tap a bell and I'll remind you.", card={**_med_card(j["case"]), "remind": True}, chips=chips)
        elif j:
            out(sim.lookup(j, "what next") or f"You're all set, {NAME}.", chips=chips)
        else:
            s["ask"] = "still"
            _last_visit(s, out)
            out("Is it the same problem today, or something new?", chips=_next(s))
        return True
    hit = next((n for n, rx in _FAQ if re.search(rx, t)), None)
    if hit is not None:
        out(FAQ[hit][1], chips=chips)
        return True
    if re.search(r"\bfaqs?\b|\bi have a question\b|\bask a question\b", t):
        out(f"Of course, {NAME}. These are the ones people ask most, or just type yours.", card={"k": "faq", "items": FAQ}, chips=chips)
        return True
    if j and j["step"] in ("over", "home") and sim.still_bothers(j, t):
        s["same"], s["doctor"], s["care"] = False, j["doctor"], None
        _offer(s, now, out, f"Sorry that it's still troubling you, {NAME}.")
        return True
    if re.search(r"\bbook\b|\bappointment\b|\bfollow ?-?up\b|\bsee (a|the) doctor\b|\bopd\b", t):
        s["doctor"], s["chosen"] = JOSHI, False
        if j and j["step"] not in ("booked", "over"):
            _offer(s, now, out, f"Of course, {NAME}.")
        elif re.search(r"\bsinus\b|\bfollow ?-?up\b", t) or not j:
            s["ask"] = "confirm"
            out(f"Sure, {NAME}, I can help you book {'a follow-up' if 'follow' in t else 'an appointment'}.\nPlease confirm the patient details.", card={"k": "confirm", "person": PATIENT, "change": "Change", "button": ["Confirm & Proceed", "Confirm and proceed"]})
        else:
            _ask_trouble(s, out, f"Of course, {NAME}.")
        return True
    if _complaint(t):
        sinus = bool(re.search(r"\bsinus\b", t)) and not j
        _trouble(s, t, now, out)
        s["same"] = sinus
        return True
    return False


def _small(s, t, text, now, out, files) -> bool:
    chips = sim.chips(s["journey"])
    if m := re.search(r"^([1-5]) stars?$", t):
        out(f"Thank you, {NAME}, that means a lot to us." if int(m.group(1)) > 3 else f"Thank you for telling us, {NAME}. Would you like to talk to someone about it?", chips=[] if int(m.group(1)) > 3 else ["Talk to someone", "No, thank you"])
    elif re.search(r"\bremind(er)?\b", t):
        out(f"Done, {NAME}, I'll remind you here when it's time.", chips=chips)
    elif re.search(r"\b(bye|goodbye|see you)\b", t):
        out(f"Take care, {NAME}. I'm here whenever you need me.")
    elif re.search(r"\b(thanks?|thank you)\b|^no\b|^nothing\b", t):
        if re.search(r"^(no|nothing)\b", t):
            s["ask"] = None
        out(f"You're welcome, {NAME}. I'm here if anything else comes up.", chips=_next(s))
    elif re.search(r"^(hi|hello|hey|namaste|good (morning|afternoon|evening))\b|^menu$|^help$", t):
        out(f"Hi {NAME}, how can I help you today?", card={"k": "tiles", "items": TILES})
    elif re.search(r"\b(are you (a |an )?(bot|robot|human|real|ai|person)|who are you)\b", t):
        out(f"I'm AskNone, the hospital's AI assistant, {NAME}. A person from our team can join whenever you ask.", chips=chips)
    elif re.search(demo.GREETING_ONLY, t):
        out(f"Hi {NAME}, how can I help you today?", card={"k": "tiles", "items": TILES})
    elif re.search(r"^(yes|yep|ok|okay|sure|haan)\b.*\b(confirm|book|go ahead|do it|done)", t):
        out(f"I'm ready, {NAME}. What would you like me to do?", card={"k": "tiles", "items": TILES})
    elif demo.small_talk(text) in ("bye", "ok"):
        out(f"Take care, {NAME}. I'm here whenever you need me.")
    else:
        return False
    return True


def hint(s: dict) -> str:
    """The line the presenter would most likely say next: what the simulated microphone "hears"."""
    last = s["msgs"][-1]
    if last["chips"]:
        return last["chips"][0]
    kind = (last["card"] or {}).get("k")
    return {"confirm": "Confirm and proceed", "slots": "Yes please", "options": "My ear hurts" if s["ask"] == "trouble" else "Cashless", "files": "I've shared my documents", "stars": "Thank you, bye"}.get(kind, START)
