"""Operational Insights (ADR-017): aggregated, read-only coordination analytics for hospital administrators.

Every figure is computed from what the workflow itself recorded, so it cannot drift from what happened:
- `handoffs` (a request's CURRENT state): type, team, priority, status, timestamps, SLA flags. Text columns (summary, transcript,
  latest request, reviewer note, context, records) are never selected.
- `audit_events` lifecycle events (a request's HISTORY): only `handoff_id, event_type, created_at` are selected. The `details`
  column is never read (it holds, for example, the text of staff replies).
History matters because the current row forgets: a reopen clears `resolved_at` and `confirmed_at`, a re-accept overwrites
`accepted_at`, an escalation overwrites `assigned_to` and raises the priority. Definitions are in INSIGHTS_DASHBOARD.md.

Privacy: the output holds counts, durations, rates, team names, category names and data-domain names only. No patient id,
request id, staff id, name or text leaves this module. One database serves one hospital (ADR-008), so a report never mixes
tenants; it is labelled with the hospital it was computed for.

Data-port read outcomes (`ports.HEALTH`) are counted in process memory only (ADR-013): they cannot be filtered by date and are
reported as "since this app process started". The persisted, date-filterable availability signal is the `*_information_request`
requests (a family asked for information AskNone could not read, so a person was asked to answer).
"""
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass, asdict
from datetime import date, datetime, time, timedelta, timezone
from statistics import mean, median
from typing import Optional

from .scheduling import IST

DISPLAY_TZ = IST                       # no per-hospital time zone in the manifest yet (IMPLEMENTATION_STATUS.md, known gaps)
DISPLAY_TZ_LABEL = "IST"
OPEN = ("PENDING", "HUMAN_ACTIVE", "RETURNED_TO_AI")
MIN_COMPARABLE = 5                     # a previous-period change is shown only when the previous period had at least this many
MAX_RANGE_DAYS = 366

# ---------------------------------------------------------------------------------------------------------- categories
# Structured request categories (from the handoff type the workflow chose), never from message text. Order = display order.
CATEGORIES = (
    "Appointments & OPD", "Admission & beds", "Insurance", "Billing & estimates", "Diagnostics & reports", "Inpatient care",
    "Clinical questions", "Safety & urgent", "Discharge", "Recovery & follow-up", "Complaints", "General enquiries", "Other",
)
CATEGORY_OF = {
    "appointment_coordination": "Appointments & OPD", "doctor_availability": "Appointments & OPD",
    "doctor_information_request": "Appointments & OPD", "specialty_unclear": "Appointments & OPD",
    "visit_information_request": "Appointments & OPD",
    "bed_coordination": "Admission & beds", "surgery_schedule_query": "Admission & beds",
    "insurance_coverage_question": "Insurance", "insurance_enhancement": "Insurance", "insurance_escalation": "Insurance",
    "insurance_followup": "Insurance", "insurance_information_request": "Insurance", "insurance_preapproval_request": "Insurance",
    "affordability_concern": "Billing & estimates", "bill_overrun": "Billing & estimates",
    "billing_adjustment_request": "Billing & estimates", "billing_explanation": "Billing & estimates",
    "billing_information_request": "Billing & estimates",
    "diagnostics_information_request": "Diagnostics & reports", "report_delay": "Diagnostics & reports",
    "inpatient_information_request": "Inpatient care", "family_update_request": "Inpatient care",
    "clinical_question": "Clinical questions", "conflicting_information": "Clinical questions",
    "consent_discussion": "Clinical questions", "treatment_decision_question": "Clinical questions",
    "symptom_report": "Clinical questions", "plan_summary_request": "Clinical questions",
    "multidisciplinary_review": "Clinical questions",
    "urgent_safety_escalation": "Safety & urgent", "patient_deterioration": "Safety & urgent", "patient_distress": "Safety & urgent",
    "critical_result": "Safety & urgent",
    "discharge_coordination": "Discharge", "discharge_information_request": "Discharge", "pharmacy_transport": "Discharge",
    "followup_scheduling": "Recovery & follow-up", "missed_followup": "Recovery & follow-up", "recovery_followup": "Recovery & follow-up",
    "patient_complaint": "Complaints",
    "human_requested": "General enquiries", "identity_verification": "General enquiries",
    "language_support_request": "General enquiries", "logistics_request": "General enquiries", "delay_escalation": "General enquiries",
}
INFO_SUFFIX = "_information_request"
INFO_DOMAIN_LABEL = {"insurance": "Insurance", "billing": "Billing", "visit": "OPD visit & queue", "diagnostics": "Diagnostics",
                     "inpatient": "Inpatient stay", "discharge": "Discharge", "doctor": "Doctor availability"}

STATUS_FILTERS = {
    "all": "All statuses",
    "open": "Open (waiting, with staff, or returned to AI)",
    "awaiting": "Resolved: awaiting family confirmation",
    "confirmed": "Resolved: family confirmed",
}
PRIORITIES = ("URGENT", "HIGH", "NORMAL")
GRANULARITIES = {"day": 1, "week": 14, "month": 60}       # minimum range (days) for each aggregation

LIFECYCLE = ("handoff.created", "handoff.accepted", "handoff.retaken", "handoff.resolved", "handoff.reopened",
             "handoff.confirmed_by_patient", "handoff.sla_breached", "handoff.escalated", "handoff.reassigned_within_team",
             "handoff.reassigned", "handoff.duplicate_suppressed", "handoff.unstaffed")
_HANDOFF_COLS = ("id, handoff_type, priority, status, assigned_to, original_assigned_to, created_at, accepted_at, first_response_at, "
                 "resolved_at, confirmed_at, due_at, sla_breached, escalation_level, reopened_count")


# One definition per figure, shown as the card's explanation and in the dashboard's "How these figures are calculated".
DEFINITIONS = {
    "total": "Requests raised in the reporting period that match the filters. A request is one issue routed to a hospital team; a "
             "family asking again about an open issue adds to it and is not counted twice.",
    "open": "Of those, requests that are still open now: waiting for a staff member to accept, with staff, or returned to the AI "
            "while still owned.",
    "resolved": "Of those, requests staff have marked resolved (the latest resolution counts; a reopened request is open again).",
    "time_to_accept": "From the request being raised to the FIRST staff acceptance (audit history), over requests accepted at least "
                      "once. Average shown; median beside it. Requests never accepted are not in the average.",
    "time_to_first_response": "From the request being raised to the first reply a staff member wrote in the conversation, over requests "
                              "that have one.",
    "time_to_resolve": "From the request being raised to its current resolution, over requests resolved now.",
    "sla": "Requests that breached an accept or resolve SLA at least once, divided by requests whose first due time has passed (or "
           "that are no longer open). Requests not yet due are excluded so new requests do not lower the rate.",
    "escalation": "Requests escalated at least once up the hospital's escalation chain, divided by all requests in the period. Moves "
                  "to a backup in the same team are shown separately.",
    "confirmation": "Resolved requests the family confirmed as resolved in the conversation, divided by requests resolved now. An "
                    "operational closure signal, not a satisfaction score.",
    "reopened": "Requests the family reopened after staff resolved them, divided by requests resolved at least once.",
    "repeat": "Times a family raised an issue again while the same issue was already open in that conversation (absorbed into the "
              "open request).",
    "unavailable": "Requests opened because a family asked for information AskNone could not read from this hospital's systems "
                   "(not connected, stale, failed, or provided by staff), so a person was asked to answer.",
    "team": "Requests are attributed to the team they were FIRST routed to (escalation later moves them up the chain). 'Open now' "
            "counts the team holding the request now, for any date.",
}


def category_of(handoff_type: str) -> str:
    return CATEGORY_OF.get(handoff_type or "", "Other")


def info_domain(handoff_type: str) -> Optional[str]:
    t = handoff_type or ""
    return t[:-len(INFO_SUFFIX)] if t.endswith(INFO_SUFFIX) else None


# ---------------------------------------------------------------------------------------------------------- time helpers
def _dt(s) -> Optional[datetime]:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def local_day(d: datetime) -> date:
    return d.astimezone(DISPLAY_TZ).date()


def day_start(d: date) -> datetime:
    """The UTC instant a hospital-local day starts."""
    return datetime.combine(d, time.min, tzinfo=DISPLAY_TZ).astimezone(timezone.utc)


def _minutes(a: Optional[datetime], b: Optional[datetime]) -> Optional[float]:
    return (b - a).total_seconds() / 60 if a and b and b >= a else None


def _stats(values) -> dict:
    v = sorted(x for x in values if x is not None)
    if not v:
        return {"n": 0, "mean_min": None, "median_min": None}
    return {"n": len(v), "mean_min": round(mean(v), 1), "median_min": round(median(v), 1)}


def _rate(num: int, den: int) -> Optional[float]:
    return round(num / den, 4) if den else None


def _pct_change(cur: int, prev: Optional[int]) -> Optional[float]:
    if prev is None or prev < MIN_COMPARABLE:
        return None
    return round((cur - prev) / prev, 4)


# ---------------------------------------------------------------------------------------------------------- filters
class FilterError(ValueError):
    pass


@dataclass(frozen=True)
class Filters:
    start: date                 # first hospital-local day (inclusive)
    end: date                   # last hospital-local day (inclusive)
    team: Optional[str] = None  # the team the request was first routed to
    category: Optional[str] = None
    status: str = "all"
    priority: Optional[str] = None   # CURRENT priority (escalation and reopen raise it)
    granularity: str = "day"

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def describe(self) -> dict:
        d = asdict(self)
        d["start"], d["end"] = self.start.isoformat(), self.end.isoformat()
        return d


def default_filters(now: datetime, days: int = 14, **kw) -> Filters:
    end = local_day(now)
    return Filters(start=end - timedelta(days=days - 1), end=end, **kw)


def validate_filters(f: Filters, hospital) -> Filters:
    """Every filter value must be one this hospital or this module defines (a planted value is refused, never passed to SQL)."""
    if not isinstance(f.start, date) or not isinstance(f.end, date) or f.end < f.start:
        raise FilterError("The reporting period must end on or after its start.")
    if f.days > MAX_RANGE_DAYS:
        raise FilterError(f"The reporting period can be at most {MAX_RANGE_DAYS} days.")
    if f.team is not None and f.team not in hospital.teams:
        raise FilterError("Unknown team for this hospital.")
    if f.category is not None and f.category not in CATEGORIES:
        raise FilterError("Unknown request category.")
    if f.status not in STATUS_FILTERS:
        raise FilterError("Unknown request status.")
    if f.priority is not None and f.priority not in PRIORITIES:
        raise FilterError("Unknown urgency.")
    if f.granularity not in GRANULARITIES:
        raise FilterError("Unknown aggregation.")
    if f.days < GRANULARITIES[f.granularity]:
        f = Filters(f.start, f.end, f.team, f.category, f.status, f.priority, "day")
    return f


# ---------------------------------------------------------------------------------------------------------- loading
@dataclass
class Req:
    """One request as analytics sees it. `key` is internal (never output)."""
    key: str
    handoff_type: str
    category: str
    team: str                   # routed (first) team
    current_team: str           # who holds it now (escalation moves it)
    priority: str
    status: str
    created: Optional[datetime]
    first_accept: Optional[datetime]
    first_response: Optional[datetime]
    resolved_now: Optional[datetime]       # current resolution (status RESOLVED)
    resolutions: list
    reopens: list
    confirmed_now: Optional[datetime]
    breaches: list
    escalations: list
    backup_moves: int
    duplicates: list
    unstaffed: bool
    due_at: Optional[datetime]
    history: bool                          # a handoff.created event exists (complete lifecycle history)

    @property
    def is_open(self) -> bool:
        return self.status in OPEN

    @property
    def awaiting(self) -> bool:
        return self.status == "RESOLVED" and self.confirmed_now is None

    @property
    def breached(self) -> bool:
        return bool(self.breaches)

    @property
    def escalated(self) -> bool:
        return bool(self.escalations)

    @property
    def ever_resolved(self) -> bool:
        return bool(self.resolutions) or self.resolved_now is not None

    def breach_eligible(self, now: datetime) -> bool:
        """In the SLA population: it breached, it is no longer open (it had its chance), or its due time has passed."""
        return self.breached or not self.is_open or (self.due_at is not None and self.due_at <= now)

    def breach_kind(self) -> Optional[str]:
        if not self.breaches:
            return None
        return "accept" if self.first_accept is None or self.breaches[0] < self.first_accept else "resolve"

    def open_at(self, t: datetime) -> bool:
        """Was this request open at instant t? Rebuilt from lifecycle events (created -> resolved -> reopened ...)."""
        if self.created is None or self.created > t or self.status == "CLOSED_LEGACY":
            return False
        state = True
        changes = sorted([(x, False) for x in self.resolutions] + [(x, True) for x in self.reopens])
        for at, opened in changes:
            if at > t:
                break
            state = opened
        return state


def load(store) -> list:
    """All requests of this database's hospital, with their lifecycle history. Read-only; no text column is selected."""
    with store.connect(write=False) as con:
        rows = [dict(r) for r in con.execute(f"SELECT {_HANDOFF_COLS} FROM handoffs").fetchall()]
        ph = ",".join("?" for _ in LIFECYCLE)
        events = con.execute(f"SELECT handoff_id, event_type, created_at FROM audit_events "
                             f"WHERE handoff_id IS NOT NULL AND event_type IN ({ph}) ORDER BY id", LIFECYCLE).fetchall()
    ev = defaultdict(lambda: defaultdict(list))
    for e in events:
        t = _dt(e["created_at"])
        if t is not None:
            ev[e["handoff_id"]][e["event_type"]].append(t)
    out = []
    for r in rows:
        e = ev.get(r["id"], {})
        accepts = sorted(e.get("handoff.accepted", []) + e.get("handoff.retaken", []))
        created_ev = e.get("handoff.created", [])
        created = _dt(r["created_at"]) or (min(created_ev) if created_ev else None)
        resolutions = sorted(e.get("handoff.resolved", []))
        resolved_now = _dt(r["resolved_at"]) if r["status"] == "RESOLVED" else None
        if resolved_now and not resolutions:
            resolutions = [resolved_now]                         # incomplete history: the row is the only record
        breaches = sorted(set(e.get("handoff.sla_breached", [])))
        if r["sla_breached"] and not breaches:
            breaches = [_dt(r["due_at"]) or created]             # flagged on the row, event missing: time unknown, kept as breached
        first_accept = accepts[0] if accepts else _dt(r["accepted_at"])
        out.append(Req(
            key=r["id"], handoff_type=r["handoff_type"], category=category_of(r["handoff_type"]),
            team=r["original_assigned_to"] or r["assigned_to"], current_team=r["assigned_to"], priority=r["priority"],
            status=r["status"], created=created, first_accept=first_accept, first_response=_dt(r["first_response_at"]),
            resolved_now=resolved_now, resolutions=resolutions, reopens=sorted(e.get("handoff.reopened", [])),
            confirmed_now=_dt(r["confirmed_at"]) if r["status"] == "RESOLVED" else None,
            breaches=[b for b in breaches if b is not None], escalations=sorted(e.get("handoff.escalated", [])),
            backup_moves=len(e.get("handoff.reassigned_within_team", [])), duplicates=sorted(e.get("handoff.duplicate_suppressed", [])),
            unstaffed=bool(e.get("handoff.unstaffed")), due_at=_dt(r["due_at"]), history=bool(created_ev)))
    return out


def data_version(store) -> tuple:
    """Changes whenever the coordination record changes (cache key)."""
    with store.connect(write=False) as con:
        a = con.execute("SELECT COALESCE(MAX(id),0) FROM audit_events").fetchone()[0]
        h = con.execute("SELECT COUNT(*), COALESCE(MAX(updated_at),'') FROM handoffs").fetchone()
    return (a, h[0], h[1])


# ---------------------------------------------------------------------------------------------------------- aggregation
def _matches(r: Req, f: Filters) -> bool:
    if f.team and r.team != f.team:
        return False
    if f.category and r.category != f.category:
        return False
    if f.priority and r.priority != f.priority:
        return False
    if f.status == "open" and not r.is_open:
        return False
    if f.status == "awaiting" and not r.awaiting:
        return False
    if f.status == "confirmed" and not (r.status == "RESOLVED" and r.confirmed_now):
        return False
    return True


def _in(t: Optional[datetime], lo: datetime, hi: datetime) -> bool:
    return t is not None and lo <= t < hi


def _buckets(f: Filters, now: datetime) -> list:
    """[(label, start_utc, end_utc)] for the period, by hospital-local day, ISO week (Monday) or calendar month."""
    out = []
    if f.granularity == "day":
        d = f.start
        while d <= f.end:
            out.append((d.isoformat(), d, d))
            d += timedelta(days=1)
    elif f.granularity == "week":
        d = f.start - timedelta(days=f.start.weekday())
        while d <= f.end:
            out.append((f"Week of {d.isoformat()}", max(d, f.start), min(d + timedelta(days=6), f.end)))
            d += timedelta(days=7)
    else:
        d = f.start.replace(day=1)
        while d <= f.end:
            nxt = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
            out.append((d.strftime("%b %Y"), max(d, f.start), min(nxt - timedelta(days=1), f.end)))
            d = nxt
    # (label, start, end, partial): a bucket still running at `now` (or cut by the period end mid-week/month) is marked partial,
    # so a chart never presents an unfinished day as a drop in activity.
    res = []
    for label, a, b in out:
        if day_start(a) > now:
            continue
        natural_end = day_start(b + timedelta(days=1))
        partial = natural_end > now or (f.granularity == "week" and (b - a).days < 6) or (
            f.granularity == "month" and (a.day != 1 or (b + timedelta(days=1)).day != 1))
        res.append((label, day_start(a), min(natural_end, now), partial))
    return res


def _team_targets(hospital) -> dict:
    """Per team: the accept and resolve SLA targets (minutes) of the request types that can be routed to it, from the manifest.
    A route without a team goes to the journey stage's owner (or its team_by_stage); escalation-chain teams work to the escalated SLA."""
    acc, res = defaultdict(set), defaultdict(set)
    for t, prof in hospital.profiles.items():
        team, _prio, a, r = prof[:4]
        teams = {team} if team else set(hospital.stage_owners.values())
        teams |= set((hospital.stage_teams.get(t) or {}).values())
        for tm in teams:
            if a:
                acc[tm].add(a)
            if r:
                res[tm].add(r)
    for tm in hospital.escalation_chain:
        acc[tm].add(hospital.escalated_sla_minutes)
    return {t: {"accept_min": sorted(acc[t]), "resolve_min": sorted(res[t])} for t in set(acc) | set(res)}


def _range_label(values) -> Optional[str]:
    if not values:
        return None
    lo, hi = min(values), max(values)
    return f"{lo} min" if lo == hi else f"{lo}–{hi} min"


def build(store, filters: Optional[Filters] = None, now: Optional[datetime] = None, reqs: Optional[list] = None,
          adapter_health: Optional[dict] = None) -> dict:
    """The whole Insights report for one hospital and one set of filters. Pure aggregation over `load(store)`."""
    now = now or store.now()
    hospital = store.hospital
    f = validate_filters(filters or default_filters(now), hospital)
    reqs = load(store) if reqs is None else reqs
    lo, hi = day_start(f.start), min(day_start(f.end + timedelta(days=1)), now)
    universe = [r for r in reqs if _matches(r, f)]                       # dimension filters, any date
    cohort = [r for r in universe if _in(r.created, lo, hi)]              # ... raised in the period
    earliest = min((r.created for r in reqs if r.created), default=None)

    # previous equivalent period (comparison only when the record covers it fully and it is large enough)
    plo, phi = day_start(f.start - timedelta(days=f.days)), lo
    prev_covered = earliest is not None and earliest <= plo
    prev = [r for r in universe if _in(r.created, plo, phi)] if prev_covered else None

    kpis = _kpis(cohort, now)
    report = {
        "hospital": {"id": hospital.hospital_id, "name": hospital.hospital_name},
        "config_fingerprint": hospital.fingerprint[:16],
        "computed_at": now.isoformat(timespec="seconds"),
        "display_tz": DISPLAY_TZ_LABEL,
        "filters": f.describe(),
        "period": {"start": f.start.isoformat(), "end": f.end.isoformat(), "days": f.days,
                   "ends_now": hi < day_start(f.end + timedelta(days=1)),
                   "previous": {"start": (f.start - timedelta(days=f.days)).isoformat(), "end": (f.start - timedelta(days=1)).isoformat(),
                                "covered": prev_covered, "requests": len(prev) if prev is not None else None}},
        "record": {"requests_total": len(reqs), "earliest": earliest.isoformat(timespec="seconds") if earliest else None,
                   "without_history": sum(1 for r in reqs if not r.history)},
        "granularities": {g: f.days >= d for g, d in GRANULARITIES.items()},
        "kpis": kpis,
        "volume_change": _pct_change(len(cohort), len(prev) if prev is not None else None),
        "trends": _trends(universe, f, now),
        "categories": _categories(cohort, prev, universe, f, now),
        "teams": _teams(cohort, universe, hospital, now),
        "outcomes": _outcomes(cohort, universe, lo, hi),
        "data_availability": _availability(cohort, hospital, adapter_health),
        "breakdowns": _breakdowns(cohort, now),
        "options": {"teams": sorted(hospital.teams), "categories": list(CATEGORIES), "statuses": STATUS_FILTERS,
                    "priorities": list(PRIORITIES)},
    }
    report["summary"] = executive_summary(report)
    return report


def _kpis(cohort: list, now: datetime) -> dict:
    eligible = [r for r in cohort if r.breach_eligible(now)]
    return {
        "total": len(cohort),
        "open": sum(1 for r in cohort if r.is_open),
        "resolved": sum(1 for r in cohort if r.status == "RESOLVED"),
        "awaiting_confirmation": sum(1 for r in cohort if r.awaiting),
        "closed_legacy": sum(1 for r in cohort if r.status == "CLOSED_LEGACY"),
        "time_to_accept": _stats(_minutes(r.created, r.first_accept) for r in cohort),
        "time_to_first_response": _stats(_minutes(r.created, r.first_response) for r in cohort),
        "time_to_resolve": _stats(_minutes(r.created, r.resolved_now) for r in cohort if r.status == "RESOLVED"),
        "sla": {"breached": sum(1 for r in eligible if r.breached), "eligible": len(eligible),
                "rate": _rate(sum(1 for r in eligible if r.breached), len(eligible)),
                "not_yet_due": len(cohort) - len(eligible)},
        "escalation": {"escalated": sum(1 for r in cohort if r.escalated), "of": len(cohort),
                       "rate": _rate(sum(1 for r in cohort if r.escalated), len(cohort)),
                       "backup_moves": sum(1 for r in cohort if r.backup_moves), "unstaffed": sum(1 for r in cohort if r.unstaffed)},
        "never_accepted_open": sum(1 for r in cohort if r.is_open and r.first_accept is None),
    }


def _trends(universe: list, f: Filters, now: datetime) -> dict:
    rows = []
    for label, a, b, partial in _buckets(f, now):
        rows.append({
            "bucket": label, "start": a.isoformat(timespec="seconds"), "partial": partial,
            "raised": sum(1 for r in universe if _in(r.created, a, b)),
            "resolutions": sum(1 for r in universe for t in r.resolutions if _in(t, a, b)),
            "first_breaches": sum(1 for r in universe if r.breaches and _in(r.breaches[0], a, b)),
            "open_at_end": sum(1 for r in universe if r.open_at(b - timedelta(microseconds=1))),
        })
    return {"granularity": f.granularity, "rows": rows}


def _daily_counts(reqs: list, f: Filters, now: datetime) -> list:
    out = []
    d = f.start
    while d <= f.end and day_start(d) <= now:
        a, b = day_start(d), day_start(d + timedelta(days=1))
        out.append(sum(1 for r in reqs if _in(r.created, a, b)))
        d += timedelta(days=1)
    return out


def _categories(cohort: list, prev: Optional[list], universe: list, f: Filters, now: datetime) -> list:
    cur = Counter(r.category for r in cohort)
    pc = Counter(r.category for r in prev) if prev is not None else None
    total = len(cohort)
    rows = []
    for cat, n in sorted(cur.items(), key=lambda kv: (-kv[1], CATEGORIES.index(kv[0]))):
        p = pc.get(cat, 0) if pc is not None else None
        rows.append({"category": cat, "count": n, "share": _rate(n, total), "previous": p, "change": _pct_change(n, p),
                     "daily": _daily_counts([r for r in cohort if r.category == cat], f, now),
                     "open": sum(1 for r in cohort if r.category == cat and r.is_open),
                     "breached": sum(1 for r in cohort if r.category == cat and r.breached),
                     "time_to_resolve": _stats(_minutes(r.created, r.resolved_now) for r in cohort
                                               if r.category == cat and r.status == "RESOLVED")})
    return rows


def _teams(cohort: list, universe: list, hospital, now: datetime) -> list:
    targets = _team_targets(hospital)
    teams = sorted({r.team for r in cohort} | {r.current_team for r in universe if r.is_open})
    total = len(cohort)
    rows = []
    for t in teams:
        mine = [r for r in cohort if r.team == t]
        elig = [r for r in mine if r.breach_eligible(now)]
        rows.append({
            "team": t, "incoming": len(mine), "share": _rate(len(mine), total),
            "open_now": sum(1 for r in universe if r.is_open and r.current_team == t),
            "open_unaccepted_now": sum(1 for r in universe if r.is_open and r.current_team == t and r.status == "PENDING"),
            "time_to_accept": _stats(_minutes(r.created, r.first_accept) for r in mine),
            "time_to_resolve": _stats(_minutes(r.created, r.resolved_now) for r in mine if r.status == "RESOLVED"),
            "sla_breached": sum(1 for r in elig if r.breached), "sla_eligible": len(elig),
            "breach_rate": _rate(sum(1 for r in elig if r.breached), len(elig)),
            "escalated": sum(1 for r in mine if r.escalated),
            "accept_target": _range_label(targets.get(t, {}).get("accept_min")),
            "resolve_target": _range_label(targets.get(t, {}).get("resolve_min")),
            "in_escalation_chain": t in getattr(hospital, "escalation_chain", ()),
            "categories": dict(Counter(r.category for r in mine).most_common()),
        })
    rows.sort(key=lambda x: (-x["incoming"], -x["open_now"], x["team"]))
    return rows


def _outcomes(cohort: list, universe: list, lo: datetime, hi: datetime) -> dict:
    resolved_now = [r for r in cohort if r.status == "RESOLVED"]
    ever = [r for r in cohort if r.ever_resolved]
    confirmed = sum(1 for r in resolved_now if r.confirmed_now)
    reopened = sum(1 for r in cohort if r.reopens)
    return {
        "resolved_now": len(resolved_now),
        "family_confirmed": confirmed,
        "confirmation_rate": _rate(confirmed, len(resolved_now)),
        "awaiting_confirmation": sum(1 for r in resolved_now if not r.confirmed_now),
        "ever_resolved": len(ever),
        "reopened": reopened,
        "reopen_rate": _rate(reopened, len(ever)),
        "reopen_events": sum(len(r.reopens) for r in cohort),
        "repeat_requests_absorbed": sum(1 for r in universe for t in r.duplicates if _in(t, lo, hi)),
    }


def _availability(cohort: list, hospital, adapter_health: Optional[dict]) -> dict:
    info = Counter(info_domain(r.handoff_type) for r in cohort if info_domain(r.handoff_type))
    domains = []
    for name in sorted(getattr(hospital, "data_domains", {}) or {}):
        pol = hospital.domain(name)
        domains.append({"domain": name, "label": INFO_DOMAIN_LABEL.get(name, name), "adapter": pol.adapter,
                        "owner_team": pol.owner_team, "max_age_minutes": pol.max_age_minutes,
                        "unavailable_requests": info.get(name, 0)})
    health = []
    for key, counts in sorted((adapter_health or {}).items()):
        adapter, _, domain = key.partition("/")
        if domain not in (getattr(hospital, "data_domains", {}) or {}):
            continue
        if hospital.domain(domain).adapter != adapter:
            continue                                   # another hospital's adapter in this process: never shown here
        c = dict(counts)
        health.append({"domain": domain, "adapter": adapter, "reads": sum(c.values()), "available": c.get("available", 0),
                       "stale": c.get("stale", 0), "unavailable": c.get("unavailable", 0), "staff_task": c.get("staff_task", 0),
                       "failed": c.get("failed", 0)})
    total = len(cohort)
    return {"requests_routed": sum(info.values()), "share_of_requests": _rate(sum(info.values()), total),
            "by_domain": [{"domain": d, "label": INFO_DOMAIN_LABEL.get(d, d), "requests": n} for d, n in info.most_common()],
            "domains": domains, "process_reads": health, "process_reads_scope": "since this app process started (not persisted)"}


def _breakdowns(cohort: list, now: datetime) -> dict:
    """Aggregated drill-down tables behind the KPI cards: team x category counts only, never individual requests."""
    def table(rows, pred):
        c = Counter((r.team, r.category) for r in rows if pred(r))
        return [{"team": t, "category": cat, "count": n} for (t, cat), n in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))]
    elig = [r for r in cohort if r.breach_eligible(now)]
    kinds = Counter(r.breach_kind() for r in elig if r.breached)
    by_prio = Counter(r.priority for r in cohort)
    return {
        "sla_breaches": table(elig, lambda r: r.breached),
        "sla_breach_kinds": {"accept": kinds.get("accept", 0), "resolve": kinds.get("resolve", 0)},
        "escalations": table(cohort, lambda r: r.escalated),
        "open": table(cohort, lambda r: r.is_open),
        "awaiting_confirmation": table(cohort, lambda r: r.awaiting),
        "reopened": table(cohort, lambda r: bool(r.reopens)),
        "by_priority": {p: by_prio.get(p, 0) for p in PRIORITIES},
        "open_by_status": dict(Counter(r.status for r in cohort if r.is_open)),
    }


# ---------------------------------------------------------------------------------------------------------- summary
def fmt_minutes(m: Optional[float]) -> str:
    if m is None:
        return "not available"
    if m < 90:
        return f"{m:.0f} min"
    if m < 48 * 60:
        return f"{m / 60:.1f} h"
    return f"{m / 1440:.1f} days"


def plural(n: int, word: str, many: Optional[str] = None) -> str:
    return f"{n} {word if n == 1 else (many or word + 's')}"


def fmt_pct(x: Optional[float]) -> str:
    return "not available" if x is None else f"{x * 100:.0f}%"


def executive_summary(r: dict) -> list:
    """Short statements, each derived from one aggregate in the report. No cause is ever claimed."""
    k, p = r["kpis"], r["period"]
    if not k["total"]:
        return [f"No requests were raised between {p['start']} and {p['end']} for the selected filters."]
    out = [f"{plural(k['total'], 'request')} {'was' if k['total'] == 1 else 'were'} raised between {p['start']} and {p['end']}." + (
        f" That is {'up' if r['volume_change'] > 0 else 'down' if r['volume_change'] < 0 else 'level'}"
        f"{'' if r['volume_change'] == 0 else ' ' + fmt_pct(abs(r['volume_change']))} on the previous {p['days']} days "
        f"({plural(p['previous']['requests'], 'request')})." if r["volume_change"] is not None else "")]
    if r["categories"]:
        top = r["categories"][0]
        out.append(f"{top['category']} was the most common category ({plural(top['count'], 'request')}, {fmt_pct(top['share'])}).")
    busiest = max(r["teams"], key=lambda t: t["open_now"], default=None)
    if busiest and busiest["open_now"]:
        out.append(f"{busiest['team']} holds the most open requests now ({busiest['open_now']}).")
    sla = k["sla"]
    if sla["eligible"]:
        out.append(f"{sla['breached']} of {sla['eligible']} requests whose first due time has passed breached an SLA "
                   f"({fmt_pct(sla['rate'])}); {k['escalation']['escalated']} went up the escalation chain.")
    o = r["outcomes"]
    if o["resolved_now"]:
        out.append(f"Families confirmed {o['family_confirmed']} of {o['resolved_now']} resolved requests; "
                   f"{o['awaiting_confirmation']} await confirmation and {o['reopened']} were reopened.")
    a = r["data_availability"]
    if a["requests_routed"]:
        top = a["by_domain"][0]
        out.append(f"{a['requests_routed']} requests were routed to staff because AskNone could not read the information, "
                   f"most often {top['label'].lower()} ({top['requests']}).")
    return out


# ---------------------------------------------------------------------------------------------------------- cache
_CACHE: dict = {}
_CACHE_LOCK = threading.Lock()
_CACHE_MAX = 32


def cached_build(store, filters: Filters, now: datetime, adapter_health: Optional[dict] = None) -> dict:
    """`build`, memoised on (database, hospital configuration, data version, filters, minute, adapter counters). Callers check
    permission first (StaffScope.insights); the cache holds aggregates only."""
    key = (str(store.db_path), store.hospital.fingerprint, data_version(store), filters,
           now.replace(second=0, microsecond=0), repr(sorted((adapter_health or {}).items())))
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
    if hit is not None:
        return hit
    report = build(store, filters, now, adapter_health=adapter_health)
    with _CACHE_LOCK:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = report
    return report
