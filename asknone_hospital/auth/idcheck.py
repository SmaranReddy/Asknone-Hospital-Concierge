"""Finds a member ID and a date of birth in a chat message and masks them (ADR-018).

Runs in PatientScope.send_message BEFORE anything is stored, logged or sent to a model: only the masked text goes any further.
Pure text handling. The comparison with the record is in PatientAuth.confirm_identity.
"""
import re
from dataclasses import dataclass
from datetime import date
from typing import Optional

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_YEAR = r"['’]?(\d{4}|\d{2})(?!\d)"
_DATES = [   # (pattern, group order of day, month, year)
    (re.compile(r"(?<!\d)(\d{4})[/.\-](\d{1,2})[/.\-](\d{1,2})(?!\d)"), (3, 2, 1)),
    (re.compile(rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?[\s\-]+(?:of\s+)?{_MON},?[\s\-]+{_YEAR}", re.I), (1, 2, 3)),
    (re.compile(rf"\b{_MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+{_YEAR}", re.I), (2, 1, 3)),
    (re.compile(rf"(?<!\d)(\d{{1,2}})\s?[/.\-\s]\s?(\d{{1,2}})\s?[/.\-\s]\s?{_YEAR}"), (1, 2, 3)),        # numeric dates are day first
]
_MEMBER = re.compile(r"\bAN[\s\-–]*\d{4}[\s\-–]*\d{4}\b", re.I)                                          # this hospital's format, always recognised
_MEMBER_LOOSE = re.compile(r"\b(?:[a-z]{2,4}[\s\-–]?)?\d(?:[\s\-–]?\d){4,11}\b", re.I)                   # any ID-like number, only once we have asked
MASKED_DATE = "••/••/••••"
_HOLD = "\ue000"
_WISH = "\ue001"                          # stands in for a day still to come while the ID is looked for
_TIME_AFTER = re.compile(rf"(\s?\d{{1,2}})?\s?([ap]\.?m\b|{_MON}(?![a-z]))", re.I)      # "16 17 18 dec", "9 30 am": days and times, not an ID
_FILLER = re.compile(r"•[•/\-\d]*|\b(sure|yes|yeah|yep|ok(ay)?|here|it'?s|its|it is|this is|the|my|is|and|id|member|number|no|dob|date of birth|date|birth|birthday|born( on)?|on|"
                     r"thanks?|thank you|please|you go|are|they|patient'?s|her|his|mum'?s|dad'?s)\b", re.I)


@dataclass(frozen=True)
class Found:
    masked: str                              # the only version of the message that may be stored
    member_digits: Optional[str] = None      # digits only, so spaces, dashes and a missing "AN" do not matter
    birth: Optional[str] = None              # ISO date, or "invalid" for something date-like that is not a real date


def _iso(day: str, month: str, year: str) -> str:
    m = _MONTHS.index(month[:3].lower()) + 1 if month[:3].lower() in _MONTHS else int(month)
    d, y = int(day), int(year)
    if y < 100:
        y += 2000 if y <= date.today().year % 100 else 1900
    if m > 12 >= d:                          # 02/27/1974 can only be month first
        d, m = m, d
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return "invalid"


def find(text: str, asked: bool, today: Optional[date] = None) -> Found:
    """asked: the chat has asked for the details. Until then only this hospital's own ID format counts, so a phone number, a policy number
    or an appointment date in an ordinary message is left alone. today: the hospital's date, which can be behind the computer's (ADR-016)."""
    today = today or date.today()
    out = text or ""
    member = birth = None

    def mask_member(m):
        nonlocal member
        if m.re is _MEMBER_LOOSE and _TIME_AFTER.match(m.string, m.end()):
            return m.group(0)
        digits = "".join(str(int(c)) for c in m.group(0) if c.isdigit())       # int() also reads Devanagari digits
        member = member or digits
        return f" {_HOLD}{chr(0xE100 + int(digits[-2:]))} "       # no digits yet: a date typed right after the ID must not run into the masked tail

    out = _MEMBER.sub(mask_member, out)
    wishes = []
    if asked or member:
        for pattern, (d, m, y) in _DATES:
            def mask_date(hit):
                nonlocal birth
                if len(hit.group(y)) == 2 and _TIME_AFTER.match(hit.string, hit.end()):
                    return hit.group(0)              # "wed 16 dec 9 30 am", "16 17 18 dec"
                iso = _iso(hit.group(d), hit.group(m), hit.group(y))
                if iso != "invalid" and iso > today.isoformat():
                    wishes.append(hit.group(0))      # a day still to come is an appointment wish, not a birth date and not an ID
                    return _WISH
                birth = birth or iso
                return MASKED_DATE
            out = pattern.sub(mask_date, out)
    if asked and not member:
        out = _MEMBER_LOOSE.sub(mask_member, out)
    out = re.sub(_WISH, lambda _m: wishes.pop(0), out)
    if member:
        out = re.sub(rf" {_HOLD}(.) ", lambda m: f"••••-••{ord(m.group(1)) - 0xE100:02d}", out)
    return Found(out, member, birth)


def rest(masked: str) -> str:
    """What is left of a masked message besides the details and small talk around them ("... and what's my bill?"), or ""."""
    left = _FILLER.sub(" ", masked)
    return masked if len(re.findall(r"[^\W\d_]{2,}", left)) >= 2 else ""
