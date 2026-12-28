"""SIMULATED hospital journeys for the hosted demo's front page (ADR-026): what happens after a booking, told in the chat.

    medicine visit    booked -> doctor's notes and medicines -> paid at the pharmacy -> goodbye
    surgery           booked -> surgery advised -> how to pay -> dates -> tests -> admission -> surgery -> discharge and bill -> goodbye -> check-ups
    insurance         cashless and Aarogyasri wait for a PERSON to approve (a real request, answered by simulated staff in agent.py);
                      "pay first, claim later" and paying oneself need nobody

Everything here is invented: diagnoses, medicines, prices, dates, approvals. Nothing is a real result, bill or payment, and nothing outside the
conversation's own context is written. The patient moves the story on with a button or in their own words ("I've paid"). This module is pure
data and text: `advance` returns the next state and what to say; the agent stores and sends it. English only.
"""
import re
from datetime import date, timedelta

PERSON = "PERSON"                    # `advance` returns this step's name when a person has to approve before the story goes on

# ---------------------------------------------------------------------------------------------------------------- the invented cases
MEDICINE = {
    "ear": {"finding": "a mild outer-ear infection", "cost": 420,
            "medicines": [("Ear drops", "3 drops in the sore ear, morning and night, for 7 days"), ("Pain-relief tablet", "1 after breakfast and 1 after dinner, for 3 days")]},
    "throat": {"finding": "a mild throat infection", "cost": 360,
               "medicines": [("Medicated gargle", "morning, afternoon and night, for 5 days"), ("Pain-relief tablet", "1 after breakfast and 1 after dinner, for 3 days")]},
    "nose": {"finding": "a nasal allergy", "cost": 540,
             "medicines": [("Nasal spray", "2 sprays in each side, every morning, for 14 days"), ("Allergy tablet", "1 at night, for 10 days")]},
    "stomach": {"finding": "acidity after meals", "cost": 310,
                "medicines": [("Acidity tablet", "1 before breakfast, for 7 days"), ("Antacid syrup", "2 spoons after dinner, at night, for 5 days")]},
    "fever": {"finding": "a mild viral fever", "cost": 240, "medicines": [("Fever tablet", "1 after breakfast and 1 after dinner, for 3 days")]},
    "balance": {"finding": "a mild inner-ear balance problem", "cost": 390, "medicines": [("Dizziness tablet", "1 in the morning and 1 at night, for 7 days")]},
    "sleep": {"finding": "snoring from a blocked nose", "cost": 520, "medicines": [("Nasal spray", "2 sprays in each side, every night, for 14 days")]},
    "allergy": {"finding": "a dust allergy", "cost": 460, "medicines": [("Allergy tablet", "1 at night, for 10 days"), ("Nasal spray", "2 sprays in each side, every morning, for 14 days")]},
    "neck": {"finding": "a mild swollen gland", "cost": 350, "medicines": [("Swelling tablet", "1 after breakfast and 1 after dinner, for 5 days")]},
    "hearing": {"finding": "a little wax, and your hearing test is fine", "cost": 180, "medicines": [("Ear-wax drops", "3 drops at night, for 5 days")]},
    "dental": {"finding": "a sore gum", "cost": 220, "medicines": [("Mouth rinse", "morning and night, for 7 days")]},
    "lungs": {"finding": "a mild chest cold", "cost": 430, "medicines": [("Cough syrup", "2 spoons in the morning and at night, for 5 days")]},
    "other": {"finding": "nothing serious, and medicine should settle it", "cost": 380,
              "medicines": [("Pain-relief tablet", "1 after breakfast and 1 after dinner, for 5 days")]},
}
SURGERY = {
    "sinus": {"name": "sinus surgery", "finding": "a long-term sinus problem that needs sinus surgery", "estimate": 95000, "tests": "a blood test and a sinus CT scan",
              "nights": 0, "medicines": [("Saline nose rinse", "morning and night, for 4 weeks"), ("Pain-relief tablet", "1 after breakfast and 1 after dinner, for 5 days")],
              "reviews": [(7, "It's been a week", "the first check, to clean the nose"), (42, "It's been six weeks", "the second check, to see how the nose has healed")],
              "seen": ["your nose was cleaned today and it's healing well", "your nose has healed well"]},
    "eardrum": {"name": "eardrum repair", "finding": "a hole in the eardrum that needs an eardrum repair", "estimate": 80000, "tests": "a hearing test and an ear CT scan",
                "nights": 0, "medicines": [("Ear drops", "3 drops, morning and night, for 10 days, once the dressing is out"), ("Pain-relief tablet", "1 after breakfast and 1 after dinner, for 5 days")],
                "reviews": [(14, "It's been two weeks", "the first check, to take the ear dressing out"), (56, "It's been eight weeks", "a hearing test")],
                "seen": ["the dressing is out and your ear is healing well", "your eardrum has closed and your hearing test is better than before"]},
    "implant": {"name": "a cochlear implant", "finding": "a severe hearing loss that needs a cochlear implant", "estimate": 900000, "tests": "hearing tests, a blood test and an ear scan",
                "nights": 2, "medicines": [("Pain-relief tablet", "1 after breakfast and 1 after dinner, for 5 days")],
                "reviews": [(21, "It's been three weeks", "switching the implant on"), (51, "It's been a month since switch-on", "tuning the implant"), (180, "It's been six months", "a tuning visit and a hearing test")],
                "seen": ["your implant is switched on, and listening therapy starts next, once a week", "your implant has been tuned and you're getting on well with the therapy",
                         "you're hearing speech clearly, and therapy goes on until the end of the year"]},
}
PAY = {"cashless": "cashless insurance", "claim": "paying first and claiming later", "scheme": "Aarogyasri", "self": "paying yourself"}
PAPERS = {"cashless": "your insurance card and a photo ID", "scheme": "your Aarogyasri card and a photo ID", "claim": "your insurance card and a photo ID"}
DEPOSIT, COVERED = 0.2, 0.9          # of the estimate: paid at admission without cashless cover; the part the simulated insurer approves

_CASES = (   # the newest matching message of the chat decides, first line first
    ("implant", re.compile(r"\b(can'?t|cannot|can not|unable to|not able to|hard to|trouble|difficulty) hear|\bhearing (loss|problem|is (bad|poor|going))|\b(lost|losing) my hearing|\bdeaf|cochlear|सुनाई नहीं")),
    ("eardrum", re.compile(r"\bear ?drums?\b|\bear\b.{0,20}\b(leak\w*|discharge|fluid|pus|oozing)|\b(fluid|pus|discharge) (from|in) (my|the) ear")),
    ("ear", re.compile(r"\bears?\b|कान|\bkaan\b")), ("throat", re.compile(r"\b(throat|tonsils?|swallow\w*|gala|gale|voice)\b|गल")),
    ("nose", re.compile(r"\b(nose|nasal|sneez\w*|sinus\w*|smell|naak)\b|नाक")),
)


def names_surgical_case(t: str) -> bool:
    """A complaint the department list may not know ("I can't hear properly"), but one of these stories does."""
    return any(rx.search(t) for key, rx in _CASES if key in SURGERY)


def inr(n: int) -> str:
    """₹9,00,000: lakhs, the way an Indian bill writes them."""
    s = str(int(n))
    head, tail = s[:-3], s[-3:]
    return "₹" + (re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head) + "," if head else "") + tail


def _day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%a} {d.day} {d:%b}"


def _working(d: date) -> str:
    return (d + timedelta(days=d.weekday() == 6)).isoformat()            # the OPD is closed on Sunday


def _medicine_after(case) -> str:
    """Back after a surgery: medicine this time, not the same surgery again."""
    return "nose" if case == "sinus" else "ear"


def start(texts, same_as_before: bool, department: str, doctor: str, when: str, day: str, before=None) -> dict:
    """The story for a visit that was just booked. `texts`: the patient's messages, oldest first. `day`: the visit's ISO date. `before`: the story so far, if one was told."""
    if before and before["step"] not in ("booked", "home", "checked", "over"):
        return before                                                       # an extra visit in the middle of a story does not restart it
    case, named = "other", next((key for t in reversed(texts) for key, rx in _CASES if rx.search(t)), None)
    if department == "ENT" and before:
        done = before["case"] in SURGERY and before["step"] != "booked"
        case = _medicine_after(before["case"]) if done and named in (None, before["case"]) else named or before["case"]
    elif department == "ENT":
        case = "sinus" if same_as_before else named or "nose"
    return {"case": case, "step": "booked", "doctor": doctor, "when": when, "day": day, "pay": None, "review": 0}


# ---------------------------------------------------------------------------------------------------------------- the story, step by step
_ASKS = re.compile(r"\?|^(what|when|where|which|who|why|how|can|could|should|shall|do|does|did|is|are|will|would)\b")
_NOT_YET = re.compile(r"\b(not|haven'?t|didn'?t|don'?t|can'?t|cannot|won'?t|never|before|until|yet to|will|going to|about to)\b|n't\b")
_YES = re.compile(r"^(yes|yeah|yep|ya|ok|okay|sure|fine|please do|go ahead|confirm|perfect|great|good|works|haan|ji)\b|\b(that works|confirm it|book it|sounds good|works for me)\b")
_OTHER_DAY = re.compile(r"^no\b|\b(another|different|other|later|next) (day|date|week|time)\b|\b(can'?t|cannot|not) (make|come|free|possible|available)\b|\bnot (that|this) day\b")
_SEEN = re.compile(r"\b(seen|saw|met|visited|finished with|done with|consulted) (the |my |a |with )*(doctor|dr)\b|\b(visit|appointment|consultation|check-?up) (is |was |has )?(now )?(over|done|finished|complete\w*)\b")
_PAID = re.compile(r"\bpaid\b|\bpayment (is |has been |was )?(now )?(done|made|complete\w*|over|finished)\b|\b(made|completed|finished|did) (the |my )?payment\b|\b(collected|got|picked up|bought) (the |my |all )*(medicines?|tablets?|drops|papers)\b")
_SELF = re.compile(r"\b(pay|paying) (it |for it |this )?(all )?(by )?my ?self\b|\bself.?pay\b|\bno insurance\b|\b(don'?t|do not) have (any )?insurance\b|\bout of pocket\b|\bi'?ll pay\b")
_CLAIM = re.compile(r"\bpay(ing)? first\b|\bclaim (it )?(later|after\w*)\b|\breimburse\w*")
_SCHEME = re.compile(r"a+ro+gya|\bgovernment (scheme|card)|\bration card")
_CASHLESS = re.compile(r"\bcash ?less\b")
_INSURANCE = re.compile(r"\binsur\w*|\bpolicy\b|\bmediclaim\b")
_SHARED = re.compile(r"\b(shared|sent|given|gave|uploaded|submitted|attached|here (are|is)|handed)\b.*\b(documents?|papers?|cards?|id|them|it)\b|\bhere (they are|you go|it is)\b")
_APPROVED = re.compile(r"\bapprov\w*|\bany (news|updates?)\b|\bwhat'?s the (status|update)\b|\bis it done\b|\bstatus\b")
_TESTED = re.compile(r"\b(tests?|scans?|blood test) (are|is|were|was|have been|got|all)? ?(all )?(now )?(done|over|finished|complete\w*)\b|\b(did|finished|completed|had|done with) (all )?(my |the )?(tests?|scans?)\b")
_HERE = re.compile(r"\b(i'?m|i am|we'?re|we are|i'?ve|i have|we'?ve|we have|just)\b.*\b(here|arrived|reached|checked in|(at|in) (the )?(hospital|reception|ward|admission\w*))\b")
_OVER = re.compile(r"\b(surgery|operation|procedure|it) (is |was |has )?(now )?(over|done|finished|complete\w*)\b|\b(i'?m|i am) awake\b|\bwoke up\b|\bout of (the )?(surgery|theatre|operation)\b")
_HOME = re.compile(r"\bready to (go|leave)\b|\b(go|going|get) home\b|\bdischarged?\b")
_WEEKS = re.compile(r"\b(been|after|later|passed|since)\b.*\b(days?|weeks?|months?|switch-?on)\b|\bhere for (my |the )?(check|review|follow)")
_BETTER = re.compile(r"\b(better|good|fine|great|well|okay|ok|no (pain|problems?|trouble))\b")
_MOVE = re.compile(r"\b(change|move|postpone|reschedule|delay|shift|another|different)\b.*\b(surgery|operation|date|day|tests?)\b")
_RISK = re.compile(r"\b(surgery|operation|procedure|anaesthe\w*|anesthe\w*|implant)\b.*\b(pain\w*|hurt|risk\w*|safe|danger\w*|necessary|needed|side effects?|complications?|successful)\b"
                   r"|\b(risks?|side effects?|complications?|success rate) (of|from|in|with)\b.*\b(surgery|operation|procedure|implant|it)\b|\b(should i|do i (really )?(need|have) to) (get|have|do|go for) (the |this )?(surgery|operation|procedure|implant)\b"
                   r"|^(is|will) it (be )?(very |really )?(risky|painful|safe|dangerous|hurt)\b|\bwill it hurt\b")
_OP = r"(surgery|operation|procedure|implant)"
_FEAR = re.compile(rf"\b(scared|afraid|nervous|worried|anxious|frightened|terrified|fear)\b.*\b{_OP}\b|\b{_OP}\b.*\b(scares|frightens|worries|scared|nervous|afraid)\b")
_REFUSES = re.compile(rf"\b(don'?t|do not) want (to (have|do|go for|get) )?(the |this |any |a )?{_OP}\b|\bcancel (the |my |this )?{_OP}\b|\bwithout (the |a |any )?{_OP}\b|\bavoid (the |this )?{_OP}\b")
_BOTHERS = re.compile(r"\b(still (bothers|hurts?|blocked|have|painful|the same)|not (better|good|well|great|fine|okay)|worse|no better|bothers me)\b")

CHIPS = {"booked": ["I've seen the doctor"], "pharmacy": ["I've paid at the pharmacy"], "advised": ["Use my insurance", "I'll pay myself"],
         "how": ["Cashless", "Pay first, claim later", "Aarogyasri"], "papers": ["I've shared my documents"], PERSON: ["Is it approved yet?"], "replied": ["It's approved", "I'll pay myself"], "dates": ["Yes, that works", "Another day"],
         "tests": ["My tests are done"], "ready": ["I'm at the hospital"], "admitted": ["My surgery is over"], "recovery": ["I'm ready to go home"], "bill": ["I've paid the bill"],
         "checked": ["I feel better", "It still bothers me"], "again": ["Yes, that works", "Another day"]}


def chips(state) -> list:
    """What the patient would most likely say next: the buttons under the chat. [] when the story is over or there is none."""
    if not state:
        return []
    if state["step"] == "home":
        return [SURGERY[state["case"]]["reviews"][state["review"]][1]]
    if state["step"] == "bill" and state["pay"] == "scheme":
        return ["I've collected my medicines"]
    return CHIPS.get(state["step"], [])


def money(s) -> dict:
    """Who pays what. `deposit` is paid at admission, `now` at discharge."""
    total = SURGERY[s["case"]]["estimate"]
    insurer = {"cashless": int(total * COVERED), "scheme": total}.get(s["pay"], 0)
    deposit = 0 if insurer else int(total * DEPOSIT)
    return {"total": total, "insurer": insurer, "deposit": deposit, "now": total - insurer - deposit}


def _list(medicines) -> str:
    return "\n".join(f"- **{name}:** {how}" for name, how in medicines)


def _dates(s, today, shift=0):
    tests = date.fromisoformat(_working(today + timedelta(days=1 + shift)))
    s.update(tests=tests.isoformat(), surgery=_working(tests + timedelta(days=2)))
    return s


def _from(s, today) -> date:
    """The story runs ahead of the clock: nothing is planned before the day of the doctor's visit."""
    return max(today, date.fromisoformat(s["day"]))


def _review_day(s, n) -> str:
    return _working(date.fromisoformat(s["surgery"]) + timedelta(days=SURGERY[s["case"]]["reviews"][n][0]))


def _ask_dates(s) -> str:
    c = SURGERY[s["case"]]
    return f"I can book {c['tests']} on **{_day(s['tests'])}, 9:00 AM** and the surgery on **{_day(s['surgery'])}, 8:00 AM**. Does that work for you?"


def approve(state, today) -> tuple:
    """The simulated person's words, and the state after their approval."""
    s = _dates({**state, "step": "dates"}, _from(state, today))
    m = money(s)
    if s["pay"] == "scheme":
        words = f"Hello {{name}}, I've checked your Aarogyasri card and your {SURGERY[s['case']]['name'].removeprefix('a ')} is approved. The full {inr(m['total'])} is covered, so there's nothing for you to pay."
    else:
        words = (f"Hello {{name}}, your insurer has approved {inr(m['insurer'])} of the {inr(m['total'])} estimate. "
                 f"The remaining {inr(m['now'])} isn't covered by your policy, so you'd pay that when you go home.")
    return words, s, f"Your approval is through, {{name}}, and {inr(m['insurer'])} is covered. {_ask_dates(s)}"


def advance(state, t: str, today: date):
    """(new state, reply) when this message moves the story on, (state, PERSON) when a person must approve now, else None. "{name}" is left in the reply."""
    s, step, asks, today = dict(state), state["step"], bool(_ASKS.search(t)), _from(state, today)
    med, sur = MEDICINE.get(s["case"]), SURGERY.get(s["case"])
    said = lambda rx: bool(rx.search(t)) and not asks and not _NOT_YET.search(t)            # noqa: E731  a statement that it has happened

    def go(to, reply, **more):
        return {**s, "step": to, **more}, reply

    if step == "booked" and said(_SEEN):
        if med:
            return go("pharmacy", f"{s['doctor']}'s notes are in, {{name}}: it's {med['finding']}.\n{_list(med['medicines'])}\nPlease pay **{inr(med['cost'])}** and collect them at the pharmacy on the ground floor, "
                                  "then let me know.")
        return go("advised", f"{s['doctor']}'s notes are in, {{name}}: it's {sur['finding']}, and the estimate is **{inr(sur['estimate'])}**. Would you like to use insurance or pay yourself?")
    if step == "pharmacy" and said(_PAID):
        return go("over", f"Your payment of {inr(med['cost'])} is received, {{name}}, so you're free to go. Goodbye and take care, and please visit us again if you have any complications.")
    if step in ("advised", "how", "replied") and not asks:
        pay = next((k for k, rx in (("claim", _CLAIM), ("scheme", _SCHEME), ("cashless", _CASHLESS), ("self", _SELF)) if rx.search(t)), None)
        if pay == "self":
            s = _dates({**s, "pay": pay}, today)
            return go("dates", f"That's fine, {{name}}. {_ask_dates(s)}")
        if pay:
            return go("papers", f"Of course, {{name}}. I only need {PAPERS[pay]}; {s['doctor']}'s notes and the estimate are already here.", pay=pay)
        if step == "advised" and _INSURANCE.search(t):
            return go("how", "Happy to help with that, {name}. Is it cashless, pay first and claim later, or Aarogyasri?")
    if step == "papers" and said(_SHARED):
        if s["pay"] == "claim":
            s = _dates(s, today)
            return go("dates", f"Thank you, {{name}}, your papers are complete and I'll keep them ready for your claim. {_ask_dates(s)}")
        return {**s, "step": PERSON}, PERSON
    if step == PERSON and _APPROVED.search(t) and not re.search(r"\b(how|who|why|when|what if|what happens|cover\w*)\b", t):
        return s, PERSON
    if step == "replied" and not asks and not _NOT_YET.search(t) and (_APPROVED.search(t) or _YES.search(t)):
        s = _dates(s, today)
        return go("dates", f"Thank you, {{name}}. {_ask_dates(s)}")
    if step == "dates":
        if _OTHER_DAY.search(t):
            s = _dates(s, date.fromisoformat(s["tests"]), 1)
            return go("dates", f"No problem, {{name}}. {_ask_dates(s)}")
        if _YES.search(t) and not asks:
            return go("tests", f"You're all set, {{name}}: tests on **{_day(s['tests'])}, 9:00 AM** and surgery on **{_day(s['surgery'])}, 8:00 AM**. Please bring a photo ID and any old reports.")
    if step in ("tests", "ready") and _MOVE.search(t):
        if step == "tests":
            s = _dates(s, date.fromisoformat(s["tests"]), 1)
            return go("dates", f"No problem, {{name}}. {_ask_dates(s)}")
        s["surgery"] = _working(date.fromisoformat(s["surgery"]) + timedelta(days=2))
        return go("ready", f"No problem, {{name}}. Your surgery is now on **{_day(s['surgery'])} at 8:00 AM**, with nothing to eat or drink after midnight.")
    if step == "tests" and said(_TESTED):
        return go("ready", f"{s['doctor']} has seen your results and you're fit for the surgery, {{name}}. Please come on **{_day(s['surgery'])} at 8:00 AM**, with nothing to eat or drink after midnight.")
    if step == "ready" and said(_HERE):
        m = money(s)
        paid = f" and your deposit of {inr(m['deposit'])} is received" if m["deposit"] else ""
        return go("admitted", f"Welcome, {{name}}, you're checked in to bed 4{paid}. {s['doctor']} will go through the consent form with you, so please ask anything before you sign.")
    if step in ("ready", "admitted") and said(_OVER):
        stay = f"in {sur['nights']} days" if sur["nights"] else "this evening"
        return go("recovery", f"I'm so glad it's done, {{name}}. {s['doctor']}'s notes say it went well, and you can go home {stay}.")
    if step == "recovery" and (said(_HOME) or re.match(r"(can|may|shall) (i|we) (please )?(now )?(go|leave)\b", t)):
        m, rest = money(s), "Please collect your medicines at the pharmacy on the ground floor, then let me know."
        if m["now"]:
            part = f", and your insurer pays {inr(m['insurer'])}" if m["insurer"] else f", and you've paid {inr(m['deposit'])}"
            rest = f"The final bill is {inr(m['total'])}{part}. Please pay the remaining **{inr(m['now'])}** at the billing counter on Level 1, then let me know."
        elif m["insurer"]:
            rest = f"The bill of {inr(m['total'])} is fully covered. " + rest
        return go("bill", f"Your discharge summary is ready, {{name}}, with your medicines:\n{_list(sur['medicines'])}\n{rest}")
    if step == "bill" and said(_PAID):
        m = money(s)
        done = f"Your payment of {inr(m['now'])} is received" if m["now"] else "Everything is complete"
        claim = " Your claim papers are ready too; please send them to your insurer within 15 days." if s["pay"] == "claim" else ""
        return go("home", f"{done}, {{name}}, so you're free to go home.{claim} Your next visit is **{_day(_review_day(s, 0))}**, for {sur['reviews'][0][2]}.\n"
                          "Goodbye and take care, and please visit us again if you have any complications.")
    if step == "home" and said(_WEEKS):
        return go("checked", f"Welcome back, {{name}}. {s['doctor']}'s notes say {sur['seen'][s['review']]}. How are you feeling?")
    if sur and still_bothers(s, t) or step == "again" and _OTHER_DAY.search(t):      # its own date: the real timetable is weeks behind the story
        last = s["review"] - (step == "home")                                    # at home the check-up of that number is still to come
        seen = s["again"] if step == "again" else _review_day(s, last) if last >= 0 else s["surgery"]
        s["again"] = _working(date.fromisoformat(seen) + timedelta(days=1))
        lead = "No problem, {name}." if step == "again" else "Sorry that it's still troubling you, {name}."
        return go("again", f"{lead} {s['doctor']} is available to see you on **{_day(s['again'])}, 10:00 AM**, shall I book it for you?")
    if step == "again" and _YES.search(t) and not asks:
        when = f"{_day(s['again'])}, 10:00 AM"
        return {"case": _medicine_after(s["case"]), "step": "booked", "doctor": s["doctor"], "when": when, "day": s["again"], "pay": None, "review": 0}, f"You're booked, {{name}}: {s['doctor']} (ENT), **{when}**. Anything else?"
    if step == "checked" and not asks and _BETTER.search(t) and not _BOTHERS.search(t):
        n = s["review"] + 1
        if n < len(sur["reviews"]):
            return go("home", f"That's lovely to hear, {{name}}. Your next visit is **{_day(_review_day(s, n))}**, for {sur['reviews'][n][2]}.", review=n)
        return go("over", "That's lovely to hear, {name}, and there are no more visits planned. Goodbye and take care, and please visit us again if you have any complications.")
    return None


def still_bothers(state, t: str) -> bool:
    return state["step"] in ("checked", "home", "over") and bool(_BOTHERS.search(t))


def for_the_surgeon(state, t: str):
    """The risks, the pain, whether to have it at all: only the doctor may answer, and does so before the consent form."""
    if state["case"] not in SURGERY or state["step"] not in ("advised", "how", "papers", PERSON, "dates", "tests", "ready", "admitted"):
        return None
    if _FEAR.search(t) and not re.search(r"\b(die|dying|death|dead|kill\w*|end it)\b", t):
        return f"It's completely normal to feel nervous, {{name}}. {state['doctor']} will go through everything with you before you sign the consent form, so ask anything you like."
    if _REFUSES.search(t):
        return f"That's entirely your decision, {{name}}, and nothing goes ahead without your consent. {state['doctor']} can talk it through with you first."
    if _RISK.search(t):
        return f"That's one for {state['doctor']}, {{name}}, who'll go through it with you before you sign the consent form."
    return None


_HURTS = re.compile(r"\b(hurts?|hurting|pain\w*|aches?|aching|sore|blocked|bleed\w*|swollen|swelling|itch\w*|burn\w*|ringing|leak\w*|fluid|pus|discharge|infect\w*|fever|cough\w*|sneez\w*"
                    r"|hoarse|lump|hole|trouble|problem|can'?t|cannot|unable|lost|losing|loss)\b")


def reports_trouble(t: str) -> bool:
    """A complaint said as a statement: "my throat hurts", not "when do I take the ear drops?" or "I've finished the ear drops"."""
    return bool(_HURTS.search(t)) and not _ASKS.search(t)


def asks_when(state, t: str) -> bool:
    """A question about a date of the story, not a wish to book."""
    return state["case"] in SURGERY and state["step"] != "booked" and bool(re.search(r"\bwhen\b|\bwhat (day|date|time)\b|\bnext (visit|appointment|check)", t)) and not re.search(r"\bbook\b", t)


# ---------------------------------------------------------------------------------------------------------------- questions along the way
_AFTER = ("booked", "advised", "how", "papers", PERSON, "replied", "dates", "tests", "ready", "admitted", "recovery", "bill", "home", "checked", "again", "over")


def facts(state) -> dict:
    """What the patient has been told so far, by topic. Nothing that has not happened yet, except the plan."""
    s = state
    if s["step"] == "booked":
        return {"next": f"They have a visit with {s['doctor']} on {s['when']}. After it, the doctor's notes and the next step appear in this chat."}
    med, sur = MEDICINE.get(s["case"]), SURGERY.get(s["case"])
    if med:
        return {"doctor": f"{s['doctor']} found {med['finding']}.", "medicines": "Medicines: " + "; ".join(f"{n}, {h}" for n, h in med["medicines"]) + ".",
                "money": f"The medicines cost {inr(med['cost'])}" + (", paid." if s["step"] == "over" else ", to be paid at the pharmacy on the ground floor by cash, card or UPI."),
                "next": "The visit is complete; they can go home." if s["step"] == "over" else "Next they pay and collect the medicines at the pharmacy, then they can go home."}
    at, m = _AFTER.index(s["step"]), money(s)
    out = {"doctor": f"{s['doctor']} found {sur['finding']}.",
           "stay": f"They stay {sur['nights']} nights after the surgery." if sur["nights"] else "It is day care: they go home the same evening.",
           "tests": f"Tests before the surgery: {sur['tests']}."}
    if s["pay"]:
        papers = f" Papers needed: {PAPERS[s['pay']]}. The doctor's notes and the estimate are already here." if s["pay"] in PAPERS else ""
        out["insurance"] = f"They chose {PAY[s['pay']]}.{papers}"
        if s["pay"] in ("cashless", "scheme"):
            out["insurance"] += (" The insurance desk has the papers, and a person there must approve them; this usually takes about an hour. Nothing is approved yet and the covered amount is not known yet." if s["step"] == PERSON
                                 else " The insurance desk has replied in this chat; only their own words say what was decided." if s["step"] == "replied" else " Not sent for approval yet." if at < _AFTER.index(PERSON) else f" Approved: {inr(m['insurer'])} is covered.")
        elif s["pay"] == "claim":
            out["insurance"] += " They pay the hospital, then send the discharge summary, the bill and the receipts to the insurer within 15 days. The insurer decides how much is paid back."
    else:
        out["insurance"] = ("They can choose cashless insurance (the insurer pays the hospital after a person at the insurance desk approves it), pay first and claim later, Aarogyasri, or paying themselves. "
                            "Papers for insurance: the insurance or Aarogyasri card and a photo ID.")
    out["money"] = f"The estimate is {inr(m['total'])}."
    if at >= _AFTER.index("dates"):
        out["money"] += (f" The insurer pays {inr(m['insurer'])}." if m["insurer"] else f" A deposit of {inr(m['deposit'])} is paid at admission.")
        out["money"] += (" Everything is paid." if at > _AFTER.index("bill") else f" They pay {inr(m['now'])} when they go home, at the billing counter on Level 1, by cash, card or UPI." if m["now"] else " They pay nothing.")
        out["dates"] = f"Tests on {_day(s['tests'])} at 9:00 AM and surgery on {_day(s['surgery'])} at 8:00 AM" + (", waiting for their yes." if s["step"] == "dates" else ".")
    if at >= _AFTER.index("tests"):
        out["prepare"] = "Before the surgery: nothing to eat or drink after midnight, and bring a photo ID and old reports."
    if at >= _AFTER.index("bill"):
        out["medicines"] = "Medicines at home: " + "; ".join(f"{n}, {h}" for n, h in sur["medicines"]) + "."
        left = [f"{_day(_review_day(s, n))}, {r[2]}" for n, r in enumerate(sur["reviews"]) if n >= s["review"] + (s["step"] in ("checked", "again", "over"))]
        out["reviews"] = f"Check-ups still to come: {'; '.join(left)}." if left else "No more check-ups are planned."
    out["next"] = {"advised": "Next they choose between insurance and paying themselves.", "how": "Next they say which kind of insurance.", "papers": "Next they share their papers here.",
                   PERSON: "Next a person at the insurance desk approves it, and then the dates are set.", "replied": "Next they say whether it was approved, or pay another way.", "dates": "Next they agree the dates.", "tests": "Next are the tests.",
                   "ready": "Next is the surgery.", "admitted": "Next is the surgery, once the doctor has gone through the consent form with them.", "recovery": "Next they rest, then get the discharge summary and the bill.",
                   "bill": "Next they settle the bill and collect the medicines, then go home.", "over": "Nothing more is planned."}.get(s["step"], "Next is their check-up.")
    return out


_TOPICS = (("medicines", r"\bmedicines?\b|\btablets?\b|\bdrops?\b|\bspray\b|\bgargle\b|\brinse\b"), ("insurance", r"\binsur\w*|\bdocuments?\b|\bpapers?\b|\bclaim\b|\bcashless\b|\baarogyasri\b|\bapprov\w*|\bcover\w*"),
           ("money", r"\bcosts?\b|\bbill\b|\bpay\w*\b|\bhow much\b|\bprice\b|\bdeposit\b|\bestimate\b|\bexpensive\b"), ("prepare", r"\beat\b|\bdrink\b|\bbring\b|\bprepare\b|\bfast(ing)?\b"),
           ("stay", r"\bhow long\b|\bstay\b|\bovernight\b"), ("reviews", r"\bcheck-?ups?\b|\bfollow-?ups?\b|\bnext visit\b|\breview\b"), ("dates", r"\bwhen\b|\bwhat (day|date|time)\b"),
           ("tests", r"\btests?\b|\bscans?\b"), ("doctor", r"\bdiagnos\w*|\bdoctor (say|said|find|found)\b|\bwhat('?s| is) wrong\b|\bwhat do i have\b"), ("next", r"\bnext\b|\bwhat now\b|\bwhat happens\b"))
_QUESTION_INTENTS = {"insurance", "cost", "afford", "waiting", "status_check", "discharge", "discharge_instructions", "discharge_pharmacy", "followup", "prep", "documents", "plan_summary", "prescription",
                     "clinical_question", "doctor_info", "report_status", "general_coordination", "memory_note", "logistics_bed"}


def is_question(intent: str) -> bool:
    """Everything the story can answer. A person, a complaint, distress, a new symptom, a booking, a decision about treatment: the ordinary rules."""
    return intent in _QUESTION_INTENTS


_MEDICAL = re.compile(r"\b(skip|stop|miss(ed)?|double|instead|safe|side effects?|too (much|many)|along with|together with|allerg\w*|pain\w*|hurts?)\b")


def lookup(state, t: str):
    """The plain answer when Claude is off: the fact on the topic asked about, turned to the patient; None when nothing fits or only a doctor can say."""
    if _MEDICAL.search(t):
        return None
    have = facts(state)
    if state["step"] == PERSON and re.search(r"\bhow long\b|\bwhen\b", t):
        t = "insurance"
    if "reviews" in have and asks_when(state, t) and not re.search(r"\b(surgery|operation|tests?)\b", t):
        t = "next visit"
    for topic, rx in _TOPICS:
        if topic in have and re.search(rx, t):
            line = have[topic]
            for a, b in ((r"\bThey have\b", "You have"), (r"\bThey stay\b", "You'd stay"), (r"\bthey (go|pay|can|say|agree|choose|share|settle|rest)\b", r"you \1"), (r"\bThey (pay|chose|can)\b", r"You \1"),
                         (r"\bpaying themselves\b", "paying yourself"), (r"\bwith them\b", "with you"), (r"\btheir\b", "your"), (r"\bthem\b", "them"), (r"\bThey\b", "You"), (r"\bthey\b", "you")):
                line = re.sub(a, b, line)
            return line
    return None
