"""Mock doctor scheduling: a deterministic rolling 7-day timetable, preference parsing and slot choice.

Everything here is pure (no database): storage.py persists the slots and calls these functions. All slot times are HOSPITAL LOCAL TIME
(IST, UTC+05:30); callers convert `now` with `to_local`. All doctors, names and availability are fictional demo data.

Invariant the assistant relies on: a reply may say an appointment is "booked" only after storage.book_slot() succeeded for a real slot row.
"""
import hashlib
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional

IST = timezone(timedelta(hours=5, minutes=30), "IST")
WINDOW_DAYS = 7
SLOT_MINUTES = 30
LEAD_MINUTES = 30                 # a slot must start at least this far in the future to be offered

# Specialty names are EXACTLY the ones nlu.SPECIALTIES emits, so a lookup can never silently miss.
DOCTORS = [
    ("DR-CARD-1", "Dr. Anil Rao (demo)", "Cardiology"), ("DR-CARD-2", "Dr. Sneha Iyer (demo)", "Cardiology"),
    ("DR-ONCO-1", "Dr. Rohit Shah (demo)", "Oncology"), ("DR-NEUR-1", "Dr. Priya Menon (demo)", "Neurology / Neuro Sciences"),
    ("DR-NEPH-1", "Dr. Kavita Bose (demo)", "Nephrology"), ("DR-ORTH-1", "Dr. Vikram Kulkarni (demo)", "Orthopaedics"),
    ("DR-GAST-1", "Dr. Farah Khan (demo)", "Gastroenterology"), ("DR-PULM-1", "Dr. Arvind Nair (demo)", "Pulmonology"),
    ("DR-TRAN-1", "Dr. Meera Desai (demo)", "Transplant"), ("DR-OPHT-1", "Dr. Nisha Verma (demo)", "Ophthalmology"),
    ("DR-ENT-1", "Dr. Sameer Joshi (demo)", "ENT"), ("DR-DERM-1", "Dr. Ananya Reddy (demo)", "Dermatology"),
    ("DR-PAED-1", "Dr. Rajesh Pillai (demo)", "Paediatrics"), ("DR-GYNA-1", "Dr. Lakshmi Narayan (demo)", "Gynaecology"),
    ("DR-GENM-1", "Dr. Suresh Bhat (demo)", "General Medicine"),
]
# OPD days for the newer departments: weekday (0=Mon) -> "all" (09:00-12:30 and 14:00-16:30) | "am" | "pm". A doctor listed here keeps exactly these days
# (no random day off); doctors not listed use the default pattern in day_slots(). Saturday is mornings only, Sunday closed, for everyone.
OPD_DAYS = {
    "DR-ENT-1": {0: "all", 1: "all", 2: "all", 3: "all", 4: "all", 5: "am"},              # Mon-Fri full day; Sat morning
    "DR-DERM-1": {0: "pm", 1: "pm", 2: "pm", 3: "pm", 4: "pm", 5: "am"},                 # weekday afternoons; Sat morning
    "DR-PAED-1": {0: "all", 1: "all", 2: "all", 3: "all", 4: "all", 5: "am"},             # Mon-Fri full day; Sat morning
    "DR-GYNA-1": {1: "all", 3: "all", 5: "am"},                                           # Tue, Thu full day; Sat morning
}
SPECIALTIES = sorted({d[2] for d in DOCTORS})
RECORD_SPECIALTY_ALIASES = {"neuro sciences": "Neurology / Neuro Sciences", "neurology": "Neurology / Neuro Sciences"}

MORNING = [time(h, m) for h in (9, 10, 11, 12) for m in (0, 30)]                                          # 09:00 - 12:30
AFTERNOON = [time(h, m) for h in (14, 15, 16) for m in (0, 30)]                                           # 14:00 - 16:30
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def to_local(now: Optional[datetime]) -> datetime:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(IST)


def _h(*parts) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest(), 16)


def record_specialty(value: Optional[str]) -> Optional[str]:
    """Map a patient-record department ('Cardiology (enquiry)', 'Neuro Sciences') to a schedulable specialty, or None."""
    v = re.sub(r"\s*\(.*?\)\s*", "", value or "").strip()
    if v in SPECIALTIES:
        return v
    return RECORD_SPECIALTY_ALIASES.get(v.lower())


def day_slots(doctor_id: str, day: date) -> List[Dict]:
    """Deterministic timetable for one doctor on one day: [{start_at, pre_booked}]. Sunday off; one random weekday off per doctor-week;
    Saturday mornings only; roughly a third of slots are already taken by other (synthetic) patients."""
    wd = day.weekday()
    if doctor_id in OPD_DAYS:
        session = OPD_DAYS[doctor_id].get(wd)
        times = {"all": MORNING + AFTERNOON, "am": MORNING, "pm": AFTERNOON}.get(session, [])
    elif wd == 6 or _h(doctor_id, "off", day.isocalendar()[:2]) % 6 == wd:
        return []
    else:
        times = MORNING if wd == 5 else MORNING + AFTERNOON
    out = []
    for t in times:
        start = datetime.combine(day, t, tzinfo=IST)
        out.append({"start_at": start.isoformat(timespec="minutes"), "pre_booked": _h(doctor_id, start.isoformat()) % 100 < 35})
    return out


def window(now: Optional[datetime]) -> List[date]:
    today = to_local(now).date()
    return [today + timedelta(days=i) for i in range(WINDOW_DAYS)]


# ------------------------------------------------------------------------------------------------ preference parsing
def parse_preference(text: str, date_phrase: Optional[str], now: Optional[datetime]) -> Dict:
    """Day / part of day / clock time the patient asked for. Never raises; unknown parts are None."""
    body = (text or "").lower()
    refused = re.sub(r"\b(that'?s|that is|it'?s|not|can'?t|cannot|won'?t|isn'?t|no)\s+(\w+\s+){0,2}(today|tonight)\b", " ", body)   # "that's today, I can't make it" refuses today
    if refused != body and (date_phrase or "").lower() in ("today", "tonight", "आज"):
        date_phrase = None                       # the remembered "today" came from that same refused phrase
    t = f"{date_phrase or ''} {refused}"
    today = to_local(now).date()
    pref: Dict = {"date": None, "range": None, "part": None, "time": None}

    if re.search(r"day after tomorrow|परसों", t):
        pref["date"] = today + timedelta(days=2)
    elif re.search(r"\btomorrow\b|कल", t):
        pref["date"] = today + timedelta(days=1)
    elif re.search(r"\btoday\b|\btonight\b|आज", t):
        pref["date"] = today
    else:
        m = re.search(r"\bnext (monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", t)
        if m:
            wd = WEEKDAYS.index(m.group(1))
            pref["date"] = today + timedelta(days=((wd - today.weekday()) % 7) or 7) if wd != today.weekday() else today + timedelta(days=7)
        else:
            m = re.search(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", t)
            if m:
                wd = WEEKDAYS.index(m.group(1))
                pref["date"] = today + timedelta(days=(wd - today.weekday()) % 7)
            elif re.search(r"\bnext week\b", t):
                start = today + timedelta(days=7 - today.weekday())
                pref["range"] = (start, start + timedelta(days=6))
            elif re.search(r"\bthis week\b", t):
                pref["range"] = (today, today + timedelta(days=6 - today.weekday()))
            else:
                months = "jan feb mar apr may jun jul aug sep oct nov dec".split()
                m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)? (?:of )?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*", t)
                d = None
                if m:
                    d = (int(m.group(1)), months.index(m.group(2)) + 1)
                else:
                    m = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-]\d{2,4})?\b", t)
                    if m:
                        d = (int(m.group(1)), int(m.group(2)))
                if d:
                    for year in (today.year, today.year + 1):
                        try:
                            cand = date(year, d[1], d[0])
                        except ValueError:
                            break
                        if cand >= today:
                            pref["date"] = cand
                            break

    if re.search(r"morning|सुबह", t):
        pref["part"] = "morning"
    elif re.search(r"afternoon|दोपहर", t):
        pref["part"] = "afternoon"
    elif re.search(r"evening|शाम", t):
        pref["part"] = "evening"            # the clinic's last slots are 16:30, so "evening" means the latest slots, offered as the closest match
    m = re.search(r"\b(?:at |around |by )?(\d{1,2})(?::(\d{2}))?\s?(am|pm)\b|\bat (\d{1,2})(?::(\d{2}))?\b", t)
    if m:
        if m.group(1):
            hh, mm, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
            hh = hh % 12 + (12 if ap == "pm" else 0)
        else:
            hh, mm = int(m.group(4)), int(m.group(5) or 0)
            if 1 <= hh <= 6:
                hh += 12                # "at 5" in a clinic context means 5 pm
        if 0 <= hh < 24 and 0 <= mm < 60:
            pref["time"] = time(hh, mm)
    return pref


# ------------------------------------------------------------------------------------------------ an answer to a time on offer
_V = "[vw]a+r"
_WORDS = [(re.compile(p), w) for p, w in (
    (rf"\b(mon|mondays|som{_V})\b|सोमवार", "monday"), (rf"\b(tues?|tuesdays|mangal{_V})\b|मंगलवार", "tuesday"),
    (rf"\b(weds?|wednesdays|wensday|wednsday|wedne?sdy|budh{_V})\b|बुधवार", "wednesday"), (rf"\b(thur?s?|thursdays|thrusday|guru{_V})\b|गुरुवार|गुरूवार|बृहस्पतिवार", "thursday"),
    (rf"\b(fri|fridays|shukra?{_V})\b|शुक्रवार", "friday"), (rf"\b(sat|saturdays|weekends?|shani{_V})\b|शनिवार", "saturday"), (rf"\b(sun|sundays|ravi{_V}|itwar)\b|रविवार|इतवार", "sunday"),
    (r"\b(tmrw|tmr|tomm?orr?ow|kal)\b", "tomorrow"), (r"\b(aaj|2day)\b", "today"), (r"\bparso+n?\b", "day after tomorrow"),
    (r"\b(subah|mornings)\b", "morning"), (r"\b(dopahar|afternoons|after lunch)\b", "afternoon"), (r"\b(sha+m|evenings|after (work|office))\b", "evening"),
    (r"\bthis (morning|afternoon|evening)\b", r"today \1"), (r"\bnoon\b", "12 pm"), (r"\b([ap])\.m\b\.?", r"\1m"), (r"\b(anything but|except|other than|apart from|instead of)\b", " , not "),
    (r"\b(why|if) not\b|\bnot (bad|a problem)\b|\bno problem\b|\bcan'?t wait\b|\b(ca|wo|do|does|is|are)n'?t (we|i|you|it|there|she|he)\b", " "))]
_CLAUSE = re.compile(r"[,;!?।]+|\.(?:\s|$)|\bbut\b|\b(?:how|what) about\b|\binstead\b|\bprefer\b|\brather\b|\blekin\b|लेकिन|(?=\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|tomorrow)"
                     r" (?:is |are |would be |will be )?(?:better|fine|good|ok|okay|works|possible)\b)")
_REFUSES = re.compile(r"\bnot\b|\b(ca|wo|do|does|is|are|did|could|would|should)n'?t\b|\bcannot\b|\bunavailable\b|\bbusy\b|\bimpossible\b|\bno good\b|\bbad\b|\bavoid\b|\baway\b|\btravell?ing\b|\bworking\b"
                      r"|\bout of town\b|\bhave (a |an |to )?(work|office|meeting|class|exam|school)\b|\btoo (early|late|soon|far)\b|\bnahi+n?\b|\bmat\b|नहीं|नही|व्यस्त")
_DAY = r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|tomorrow|\d{1,2}(?:st|nd|rd|th)?(?: of)? (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*|\d{1,2}[/-]\d{1,2}|\d{1,2}(?:st|nd|rd|th))\b"
_CLOCK = r"(\d{1,2})(?:[:.](\d{2}))?\s?(am|pm)?\b(?![/-]|\s?(?:st|nd|rd|th|days?|weeks?|hours?|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|bookings?|people))"
OTHER_DAY = re.compile(r"\b((an|any|some )?other|different) (days?|dates?)\b|\b(doosr[ei]|dusr[ei]) din\b|दूसरे दिन|किसी और दिन")
_FILLER = set("""a an the is it its it's i i'm im i'd i'll we me my he she they there anything something any some available free possible at on in of for to from by around about after before until till only just please
 can could would will may might be do does have has you your u got get come book make take see visit go want need like prefer suits suit work works better best good fine ok okay great perfect then maybe actually sorry
 yes yeah yep sure no nope time times slot slots appointment appointments day days date week next this that am pm and or so hi hey mr hmm how what when which late early later earlier sooner earliest latest
 ko ka ke ki me mein par hai haan ha theek thik aa sakta sakti hoon hun kya baje din chahiye को का के की में पर है हैं हाँ हां ठीक क्या बजे दिन चाहिए आ सकता सकती हूँ हूं मैं कोई समय""".split())


_REFUSAL_WORDS = set("""not don't dont can't cant cannot won't wont doesn't doesnt isn't isnt aren't couldn't wouldn't unavailable busy impossible bad avoid away travelling traveling working work office meeting class exam school out town
 too soon far able because due other another different doctor same that's thats rather husband wife son daughter mother father mom mum dad family both either any free convenient suitable nahi nahin nahii mat paega payega paunga paungi
 नहीं नही हो पाएगा पाऊँगा पाऊँगी व्यस्त आऊँगा दूसरे किसी और""".split())


def _named_days(t: str, today: date) -> List[date]:
    out = []
    for m in re.finditer(r"day after tomorrow|" + _DAY, t):
        w = m.group(0)
        if re.fullmatch(r"\d{1,2}(st|nd|rd|th)", w):                 # "the 18th": the next one
            d = next((today + timedelta(days=i) for i in range(32) if (today + timedelta(days=i)).day == int(w[:-2])), None)
        else:
            d = parse_preference(w, None, datetime.combine(today, time(12), tzinfo=IST))["date"]
        if d:
            out.append(d)
    return out


def _clock(m) -> Optional[time]:
    hh, mm, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    hh = hh % 12 + (12 if ap == "pm" else 0) if ap else hh + 12 if 1 <= hh <= 6 else hh        # "after 2" in a clinic means 2 pm
    return time(hh, mm) if hh < 24 and mm < 60 else None


def time_words(text: str) -> str:
    """Short, plural, misspelt and Hindi day words in the spelling the rest of this module reads. Only for an answer about a time: "sat" is also a verb."""
    t = (text or "").lower().replace("’", "'")
    for pattern, word in _WORDS:
        t = pattern.sub(word, t)
    return t


def time_answer(text: str, now: Optional[datetime], offered: Optional[Dict] = None) -> Dict:
    """What a message says about when they can come: {"rules", "pref", "step", "refuses", "unknown"}.

    rules: days, parts, clock times refused ("avoid") and limits (min/max date and time), all JSON values so they can be kept in the chat context.
    pref: the day or time they DO want, never one they refused. step: "earlier" | "later" than the time on offer.
    unknown: words that have nothing to do with a time ("parking"), so the caller can tell an answer from another question."""
    t, today = time_words(text), to_local(now).date()
    start = _dt(offered) if offered else None
    rules: Dict = {"avoid": []}
    step, wanted, refused, refuses = None, [], [], False
    if start and OTHER_DAY.search(t):
        rules["avoid"].append({"date": start.date().isoformat()}); refuses = True
    if start and re.search(r"\b(another|other|different) doctor\b", t):
        rules["avoid"].append({"doctor": offered["doctor_id"]}); refuses = True
    for clause in _CLAUSE.split(t):
        no, days = bool(_REFUSES.search(clause)), _named_days(clause, today)
        if start and not no and re.match(r"\s*no\b", clause) and start.date() in days:
            no = True                                                # "no wednesday" to a Wednesday
        if start and re.search(r"\blater\b.{0,8}\bday\b", clause):
            wanted.append(start.strftime("%d %b").lower())
        elif start and no and re.search(r"\b(that|the|same) day\b", clause):
            days.append(start.date())
        near = _named_days(m.group(0), today) if (m := re.search(rf"\b(before|by|until|till|after|from) (?!tomorrow\b.*day after)(?:the |on )?{_DAY}", clause)) else []
        if near:                                                     # "not before friday", "after wednesday", "from thursday"
            word, d = m.group(1), near[0]
            low = word in ("after", "from") or (no and word in ("before", "until", "till"))
            rules["min_date" if low else "max_date"] = (d + timedelta(days=1 if word == "after" else 0 if low or word == "by" else -1)).isoformat()
            refuses = refuses or no
            continue
        if m := re.search(r"\b(?:after|in) (\d) days?\b", clause):
            rules["min_date"] = (today + timedelta(days=int(m.group(1)))).isoformat()
            continue
        if (m := re.search(rf"\b(before|by|until|till|after|post|from)(?: the)? {_CLOCK}", clause)) and (at := _clock(re.search(_CLOCK, m.group(0)))):
            low = m.group(1) in ("after", "post", "from") or no
            rules["min_time" if low else "max_time"] = at.strftime("%H:%M")
            clause = clause.replace(m.group(0), " ")
            no = no and not low
        if not no:
            wanted.append(clause)
            continue
        refused.append(clause)
        too = re.search(r"\btoo (early|soon|late|far)\b", clause)
        part = next((p for p in ("morning", "afternoon", "evening") if re.search(rf"\b{p}\b", clause) or {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम"}[p] in clause), None)
        m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s?(am|pm)\b|\b(\d{1,2}):(\d{2})\b|\b(?:at )?(\d{1,2})(?= (?:is|baje|बजे))", clause)
        at = _clock(re.match(_CLOCK, m.group(0).replace("at ", ""))) if m else None
        if days and too:
            late = too.group(1) in ("late", "far")
            rules["max_date" if late else "min_date"] = (days[0] + timedelta(days=-1 if late else 1)).isoformat()
        elif at and too:
            rules["max_time" if too.group(1) == "late" else "min_time"] = (datetime.combine(today, at) + timedelta(minutes=-1 if too.group(1) == "late" else 1)).strftime("%H:%M")
        elif days or part or at:
            for d in days or [None]:
                entry = {"date": d and d.isoformat(), "part": part, "time": at and at.strftime("%H:%M")}
                rules["avoid"].append({k: v for k, v in entry.items() if v})
        elif too:
            step = "later" if too.group(1) in ("early", "soon") else "earlier"
        else:
            continue
        refuses = True
    pos = " , ".join(wanted)
    if m := re.search(r"\b(\d{1,2})(st|nd|rd|th)\b(?! (?:of )?(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec))", pos):
        pos = pos.replace(m.group(0), "".join(d.strftime(" %d %b ").lower() for d in _named_days(m.group(0), today)[:1]))
    if not step and (m := re.search(r"\b(earlier|sooner|earliest|asap|later|जल्दी)\b", pos)):
        step = "later" if m.group(1) == "later" else "earlier"
    said = " ".join([pos] + refused)
    known = _FILLER | _REFUSAL_WORDS | {w for _p, w in _WORDS} | set(WEEKDAYS) | {"today", "tomorrow", "morning", "afternoon", "evening", "asap", "आज", "कल", "परसों", "सुबह", "दोपहर", "शाम", "जल्दी"}
    unknown = [w for w in re.findall(r"[a-z'\u0900-\u097f]{2,}", said) if w not in known and w[:3] not in "jan feb mar apr may jun jul aug sep oct nov dec".split()]
    return {"rules": rules, "pref": parse_preference(pos, None, now), "step": step, "refuses": refuses, "unknown": unknown}


def merge_rules(old: Optional[Dict], new: Dict, pref: Dict) -> Dict:
    """What they said earlier in this chat still holds ("not wednesday"), until they ask for that very day or time."""
    old = old or {}
    day, at = pref.get("date") and pref["date"].isoformat(), pref.get("time") and pref["time"].strftime("%H:%M")
    keep = [a for a in old.get("avoid", []) if not (day and a.get("date") == day) and not (at and a.get("time") == at) and not (pref.get("part") and a.get("part") == pref["part"])]
    out = {**{k: v for k, v in old.items() if k != "avoid"}, **{k: v for k, v in new.items() if k != "avoid"}}
    if at or pref.get("part"):
        out = {k: v for k, v in out.items() if k not in ("min_time", "max_time") or k in new}
    if day or pref.get("range"):
        out = {k: v for k, v in out.items() if k not in ("min_date", "max_date") or k in new}
    return {**out, "avoid": keep + [a for a in new.get("avoid", []) if a not in keep]}


def to_come(slots: List[Dict], now: Optional[datetime]) -> List[Dict]:
    """Slots that start late enough to be offered."""
    cutoff = to_local(now) + timedelta(minutes=LEAD_MINUTES)
    return [s for s in slots if _dt(s) > cutoff]


def fits(slot: Dict, rules: Dict) -> bool:
    """False for any slot on a day, part of day or time they said they cannot do."""
    d = _dt(slot)
    day, hm = d.date().isoformat(), d.strftime("%H:%M")
    here = {"date": day, "time": hm, "part": "morning" if d.hour < 13 else "afternoon", "doctor": slot.get("doctor_id")}
    refused = any(all(here[k] == v or (k == "part" and v == "evening" and d.hour >= 15) for k, v in a.items()) for a in rules.get("avoid", []) if a)
    return not refused and rules.get("min_date", day) <= day <= rules.get("max_date", day) and rules.get("min_time", hm) <= hm <= rules.get("max_time", hm)


# ------------------------------------------------------------------------------------------------ slot choice
def _dt(slot) -> datetime:
    return datetime.fromisoformat(slot["start_at"])


def fmt_when(slot) -> str:
    d = _dt(slot)
    return f"{d:%a %d %b}, {d.strftime('%I:%M %p').lstrip('0')}"


def fmt_near(slot, now: Optional[datetime], lang: str = "English") -> str:
    """'**today at 2:00 PM**' for a time today, otherwise 'on **Wed 16 Dec, 9:00 AM**'."""
    if _dt(slot).date() != to_local(now).date():
        return f"**{fmt_when(slot)}**" if lang == "Hindi" else f"on **{fmt_when(slot)}**"
    return ("**आज {}**" if lang == "Hindi" else "**today at {}**").format(_dt(slot).strftime("%I:%M %p").lstrip("0"))


def choose(free: List[Dict], pref: Dict, now: Optional[datetime], max_alternatives: int = 3) -> Dict:
    """Pick the best free slot for a preference.

    Returns {"slot", "alternatives", "match": exact|nearest|earliest|none, "outside_window": bool}. `free` rows need start_at + doctor info.
    """
    local = to_local(now)
    pool = sorted(to_come(free, now), key=lambda s: (_dt(s), s.get("doctor_id", "")))
    last_day = window(now)[-1]
    out = {"slot": None, "alternatives": [], "match": "none", "outside_window": False}
    if not pool:
        return out
    if pref.get("date") and pref["date"] > last_day or (pref.get("range") and pref["range"][0] > last_day):
        out["outside_window"] = True

    def in_part(s):
        if not pref.get("part"):
            return True
        h = _dt(s).hour
        if pref["part"] == "evening":
            return h >= 15
        return h < 13 if pref["part"] == "morning" else h >= 14

    def target_dist(s):                    # minutes from the requested clock time (0 when none requested)
        if not pref.get("time"):
            return 0
        d = _dt(s)
        return abs((d.hour * 60 + d.minute) - (pref["time"].hour * 60 + pref["time"].minute))

    cands, match = [], "earliest"
    if pref.get("date") and not out["outside_window"]:
        day_pool = [s for s in pool if _dt(s).date() == pref["date"]]
        cands = [s for s in day_pool if in_part(s)] or []
        match = "exact" if cands else "nearest"
        if cands and pref.get("time"):
            cands.sort(key=lambda s: (target_dist(s), _dt(s)))
            match = "exact" if target_dist(cands[0]) <= 30 else "nearest"
    elif pref.get("range") and not out["outside_window"]:
        lo, hi = pref["range"]
        cands = [s for s in pool if lo <= _dt(s).date() <= hi and in_part(s)]
        match = "exact" if cands else "nearest"
    elif pref.get("part") or pref.get("time"):
        cands = [s for s in pool if in_part(s)]
        if pref.get("time"):
            cands.sort(key=lambda s: (_dt(s).date(), target_dist(s)))
        match = "exact" if cands else "nearest"
    else:
        cands, match = pool[:1], "earliest"
    if not cands:                           # nothing matches: offer the nearest day/part, else simply the earliest
        ref = pref.get("date") or (pref.get("range") or (None,))[0]
        pool2 = sorted(pool, key=lambda s: (abs((_dt(s).date() - ref).days) if ref else 0, _dt(s)))
        cands = [s for s in pool2 if in_part(s)] or pool2
        match = "earliest" if out["outside_window"] or not ref else "nearest"
    best = cands[0]
    if pref.get("part") == "evening" and match == "exact":
        match = "nearest"                    # no true evening clinic: say so instead of calling a 3 pm slot an exact match
    rest = [s for s in pool if s["id"] != best["id"]]
    rest.sort(key=lambda s: (abs((_dt(s) - _dt(best)).total_seconds()), _dt(s)))
    alts, used = [], {best["start_at"]}
    by_day = {}
    for s in rest:                           # one alternative per day first (closest to the best slot), so the options differ
        by_day.setdefault(_dt(s).date(), s)
    for s in sorted(by_day.values(), key=lambda x: abs((_dt(x) - _dt(best)).total_seconds())):
        if s["start_at"] not in used:
            alts.append(s); used.add(s["start_at"])
        if len(alts) == max_alternatives:
            break
    for s in rest:                           # top up with the nearest remaining times
        if len(alts) == max_alternatives:
            break
        if s["start_at"] not in used:
            alts.append(s); used.add(s["start_at"])
    out.update(slot=best, alternatives=alts, match=match)
    return out
