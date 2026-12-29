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
    "DR-ENT-1": {0: "all", 2: "all", 4: "all", 5: "am"},                                   # Mon, Wed, Fri full day; Sat morning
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


# ------------------------------------------------------------------------------------------------ slot choice
def _dt(slot) -> datetime:
    return datetime.fromisoformat(slot["start_at"])


def fmt_when(slot) -> str:
    d = _dt(slot)
    return f"{d:%a %d %b}, {d.strftime('%I:%M %p').lstrip('0')}"


def choose(free: List[Dict], pref: Dict, now: Optional[datetime], max_alternatives: int = 3) -> Dict:
    """Pick the best free slot for a preference.

    Returns {"slot", "alternatives", "match": exact|nearest|earliest|none, "outside_window": bool}. `free` rows need start_at + doctor info.
    """
    local = to_local(now)
    cutoff = local + timedelta(minutes=LEAD_MINUTES)
    pool = sorted((s for s in free if _dt(s) > cutoff), key=lambda s: (_dt(s), s.get("doctor_id", "")))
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
