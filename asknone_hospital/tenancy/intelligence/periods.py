"""Reporting periods in the hospital's time zone. A period is half-open: it includes its first instant and excludes its last.

A period that is still running is compared with THE SAME ELAPSED PART of the one before: Wednesday 10:00 of this week with last week up to Wednesday
10:00, never with a whole week. A week starts on Monday.
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from ...insights import DISPLAY_TZ, DISPLAY_TZ_LABEL, MAX_RANGE_DAYS

RANGES = {"today": "Today", "yesterday": "Yesterday", "this_week": "This week", "last_week": "Last week", "this_month": "This month", "last_month": "Last month",
          "last_7_days": "Last 7 days", "last_30_days": "Last 30 days", "last_90_days": "Last 90 days", "custom": "Chosen dates"}
_ROLLING = {"last_7_days": 7, "last_30_days": 30, "last_90_days": 90}
DAY = timedelta(days=1)


class PeriodError(ValueError):
    pass


def day_start(day: date, tz=DISPLAY_TZ) -> datetime:
    return datetime.combine(day, time.min, tzinfo=tz).astimezone(timezone.utc)


def _month_after(day: date) -> date:
    return (day.replace(day=28) + 4 * DAY).replace(day=1)


@dataclass(frozen=True)
class Period:
    key: str
    first: date                  # first day, inclusive
    last: date                   # last day, inclusive
    start: datetime              # UTC instant, inclusive
    end: datetime                # UTC instant, exclusive
    as_of: datetime              # what "at the end of the period" means: the end, or now while the period is running
    tz: object = DISPLAY_TZ

    def __contains__(self, at):
        return at is not None and self.start <= at < self.end and at <= self.as_of

    @property
    def days(self):
        return (self.last - self.first).days + 1

    @property
    def running(self):
        return self.as_of < self.end

    @property
    def whole_months(self):
        """Complete calendar months that are over."""
        return self.first.day == 1 and (self.last + DAY).day == 1 and self.end == day_start(self.last + DAY, self.tz) and not self.running

    def day_of(self, at) -> date:
        return at.astimezone(self.tz).date()

    def describe(self):
        return {"key": self.key, "label": RANGES.get(self.key, "Comparison period"), "first": self.first.isoformat(), "last": self.last.isoformat(), "days": self.days,
                "start": self.start.isoformat(), "end": self.end.isoformat(), "as_of": self.as_of.isoformat(timespec="seconds"), "running": self.running,
                "time_zone": DISPLAY_TZ_LABEL if self.tz is DISPLAY_TZ else str(self.tz)}


def _make(key, first, last, now, tz):
    start, end = day_start(first, tz), day_start(last + DAY, tz)
    return Period(key, first, last, start, end, min(end, now), tz)


def resolve(key, now, first=None, last=None, tz=DISPLAY_TZ) -> Period:
    today = now.astimezone(tz).date()
    monday, month = today - today.weekday() * DAY, today.replace(day=1)
    if key == "custom":
        if not isinstance(first, date) or not isinstance(last, date) or last < first:
            raise PeriodError("choose a first and a last day; the last day cannot be before the first")
        if first > today:
            raise PeriodError("the period has not started yet")
        if (last - first).days >= MAX_RANGE_DAYS:
            raise PeriodError(f"choose at most {MAX_RANGE_DAYS} days")
        return _make(key, first, last, now, tz)
    if key in _ROLLING:
        return _make(key, today - (_ROLLING[key] - 1) * DAY, today, now, tz)
    spans = {"today": (today, today), "yesterday": (today - DAY, today - DAY), "this_week": (monday, monday + 6 * DAY), "last_week": (monday - 7 * DAY, monday - DAY),
             "this_month": (month, _month_after(month) - DAY), "last_month": ((month - DAY).replace(day=1), month - DAY)}
    if key not in spans:
        raise PeriodError("unknown reporting period")
    return _make(key, *spans[key], now, tz)


def previous(p: Period) -> Period:
    """The period before, cut at the same local day and time while `p` is running."""
    if p.key in ("this_month", "last_month") or (p.key == "custom" and p.whole_months):
        months = 1 if p.key != "custom" else (p.last.year - p.first.year) * 12 + p.last.month - p.first.month + 1
        last, first = p.first - DAY, p.first
        for _ in range(months):
            first = (first - DAY).replace(day=1)
    else:
        last, first = p.first - DAY, p.first - p.days * DAY
    end = day_start(last + DAY, p.tz)
    if p.running:
        local = p.as_of.astimezone(p.tz)
        cut = datetime.combine(first + (local.date() - p.first), local.timetz().replace(tzinfo=None), tzinfo=p.tz).astimezone(timezone.utc)
        end = min(end, cut)
        last = min(last, first + (local.date() - p.first))
    return Period("previous", first, last, day_start(first, p.tz), end, end, p.tz)


def cut(p: Period, unit, key) -> str:
    """Why a day, week or month of a period is not a whole one; "" if it is. Beside whole ones it would look like a drop."""
    d = date.fromisoformat(key)
    whole = d if unit == "day" else d - d.weekday() * DAY if unit == "week" else d.replace(day=1)
    after = d + DAY if unit == "day" else whole + 7 * DAY if unit == "week" else _month_after(d)
    if day_start(min(after, p.last + DAY), p.tz) > p.as_of:
        return "so far"
    return f"part of a {unit}" if whole < d or after > p.last + DAY else ""


def buckets(p: Period, unit) -> list:
    """[(key, label, start, as_of)] by day, week (Monday) or month; buckets that have not started are left out."""
    out, d = [], p.first
    while d <= p.last:
        if unit == "day":
            nxt, label = d + DAY, d.strftime("%d %b")
        elif unit == "week":
            nxt = d - d.weekday() * DAY + 7 * DAY
            label = f"{d:%d %b} to {min(nxt - DAY, p.last):%d %b}"
        else:
            nxt, label = _month_after(d), d.strftime("%b %Y")
        start = day_start(d, p.tz)
        if start < p.as_of or not out:
            out.append((d.isoformat(), label, start, min(day_start(min(nxt, p.last + DAY), p.tz), p.end, p.as_of)))
        d = nxt
    return out
