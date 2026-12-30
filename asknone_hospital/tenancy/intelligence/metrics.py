"""The metric catalogue: every figure AskNone Intelligence can show, with its definition and its one calculation.

A calculation returns ITEMS, one per thing counted, and what it left out. Totals, groups and the list behind a figure are all made from the same items,
so they always agree. An item belongs to exactly one group of a dimension, except where the dimension is marked as overlapping.

basis   period   things that happened in the period
        as_of    the situation at the end of the period (now, while it runs), rebuilt from history
        now      only the present situation is recorded: no earlier period, no comparison
REPORT_METRIC_CATALOG.md is written from this file by scripts/metric_catalog.py; a test compares them.
"""
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from statistics import mean, median
from typing import Callable, Optional

from ...insights import CATEGORIES, PRIORITIES
from .facts import ACCEPT, AREA_NAMES, RESOLVE

VERSION = "2026-12-30.1"
SMALL = 5                                    # fewer things than this: shown, but no comparison is drawn from them
DUE_SOON = timedelta(minutes=60)
AHEAD = timedelta(days=7)
TIME = ("day", "week", "month")
DIMENSIONS = {   # key -> (name, order of the groups if they have one)
    "department": ("Department", None), "holder": ("Currently with", None), "category": ("Request category", CATEGORIES), "priority": ("Priority", PRIORITIES),
    "status": ("Status", None), "employee": ("Employee", None), "deadline": ("Deadline", None), "doctor": ("Doctor", None), "booked_via": ("Booked through", None),
    "bill_status": ("Bill status", ("Paid", "Part paid", "Unpaid")), "membership": ("Account status", None), "role": ("Role", None), "area": ("Area", None),
    "event": ("Action", None), "day": ("Day", None), "week": ("Week", None), "month": ("Month", None)}
STATUS = {"PENDING": "Waiting for a person", "HUMAN_ACTIVE": "With a person", "RETURNED_TO_AI": "Returned to the assistant, still open", "RESOLVED": "Resolved"}
GOALS = {ACCEPT: "To accept the request", RESOLVE: "To resolve the request"}
VIA = {"desk": "Front desk", "website": "Website chat", "assistant": "Assistant"}
MEMBER = {"ACTIVE": "Active", "INVITED": "Invited, not signed in yet", "DEACTIVATED": "Deactivated"}
NOBODY, UNKNOWN = "No owner", "Not recorded"
UNITS = ("count", "percent", "minutes", "inr")
DOMAINS = {"requests": "Requests", "sla": "Response and SLA", "escalation": "Escalations and transfers", "workforce": "Workforce", "flow": "Appointments and patient flow",
           "finance": "Billing", "staffing": "Employees", "admin": "Administration"}


@dataclass
class Item:
    ref: str                                 # the record behind it (request, appointment, bill ...)
    dims: dict
    value: float = 1                         # 1 for a count, 1 or 0 for a share, minutes or rupees otherwise
    at: object = None                        # when it happened: for groups by day, week and month


@dataclass
class Found:
    items: list
    left: list = field(default_factory=list)                # [(why, Item)]: not counted, and limited to the person's view exactly like what is

    @property
    def left_out(self):
        return Counter(why for why, _i in self.left)


@dataclass(frozen=True)
class Metric:
    id: str
    name: str
    domain: str
    unit: str
    basis: str
    definition: str
    formula: str
    period_by: str                           # the timestamp that puts a thing into the period
    sources: str
    dims: tuple
    find: Callable
    department: str = ""                     # which department a thing is counted for
    limits: tuple = ()
    better: Optional[str] = None             # "up" or "down": only where one direction is plainly better
    average: bool = False
    overlapping: tuple = ()
    record: str = "request"                  # what an item is; None: there is no list behind the figure
    distinct: bool = True                    # one item per record
    records_once: bool = False               # several items can belong to one record, which the total counts once

    @property
    def availability(self):
        return "Supported with limitations" if self.limits else "Supported now"


METRICS: dict = {}


def metric(id_, name, domain, unit, basis, **kw):
    def add(find):
        METRICS[id_] = Metric(id_, name, domain, unit, basis, find=find, **kw)
        return find
    return add


# ---------------------------------------------------------------------------------------------------------------- the texts metrics share
_LOG = "audit_events (handoff.*: event_type, created_at and named scalars of details), handoffs (handoff_type, first_response_at)"
RECEIVING = "the department the request was first routed to"
RESPONSIBLE = "the responsible department: where the request was routed, or given to by a person. An escalation up the chain does not change it"
CALENDAR = "Calendar time, including nights, weekends and time a request was back with the assistant. AskNone has no working-hours calendar and no pause."
RETAKE = "Taking a request back from the assistant starts a new resolve deadline, as in the live system; the replaced one is not judged if it was not due yet."
NOT_FLAG = "Judged on the recorded times, so it can differ from the older Insights rate, which counts the alarms of the scheduler."
REQUEST_DIMS = ("department", "category", "priority", *TIME)
SNAPSHOT_DIMS = ("department", "holder", "category", "priority", *TIME)
CREATED, AT_END = "when the request was raised", "the situation at the end of the period, or now while it is running"


def _minutes(a, b):
    return (b - a).total_seconds() / 60


def _base(q, team, **more):
    return {"department": team, "category": q.category, "priority": q.priority, **more}


def _raised(facts, p):
    return [q for q in facts.requests if q.created in p]


def _open_at(facts, t):
    for q in facts.requests:
        s = q.at(t)
        if s is not None and s.open:
            yield q, s


def _snap(q, s, **more):
    return Item(q.key, _base(q, s.team, holder=s.holder, status=STATUS[s.status], employee=s.owner or NOBODY, **more))


# ---------------------------------------------------------------------------------------------------------------- requests
@metric("new_requests", "New requests", "requests", "count", "period",
        definition="Requests raised in the period. A family asking again about the same open issue adds to that request and is not counted twice.",
        formula="Number of requests whose creation time is in the period", period_by=CREATED, sources=_LOG, dims=(*REQUEST_DIMS, "status"), department=RECEIVING)
def _new(facts, p):
    return Found([Item(q.key, _base(q, q.team, status=STATUS[q.at(p.as_of).status]), at=q.created) for q in _raised(facts, p)])


@metric("active_requests", "Requests worked on", "requests", "count", "period",
        definition="Every request that was open at some time in the period: still open from before, newly raised, or reopened.",
        formula="Requests open at the start of the period + raised in it + reopened in it, each request once", period_by="open at any moment of the period", sources=_LOG,
        dims=("department", "category", "priority"), department=RESPONSIBLE + ", at the end of the period")
def _active(facts, p):
    out = []
    for q in facts.requests:
        before = q.at(p.start)
        if (before is not None and before.open) or q.created in p or any(at in p for at, _t in q.reopenings):
            out.append(Item(q.key, _base(q, q.at(p.as_of).team)))
    return Found(out)


@metric("pending_requests", "Pending requests", "requests", "count", "as_of",
        definition="Requests not resolved yet at the end of the period: waiting for a person, with a person, or returned to the assistant while still owned.",
        formula="Number of requests open at that moment, whenever they were raised", period_by=AT_END, sources=_LOG, dims=(*SNAPSHOT_DIMS, "status"), department=RESPONSIBLE, better="down")
def _pending(facts, p):
    return Found([_snap(q, s) for q, s in _open_at(facts, p.as_of)])


@metric("waiting_requests", "Waiting for acceptance", "requests", "count", "as_of",
        definition="Open requests that no employee has accepted yet at the end of the period, including reopened and transferred ones that wait again.",
        formula="Number of requests with the status 'waiting for a person' at that moment", period_by=AT_END, sources=_LOG, dims=SNAPSHOT_DIMS, department=RESPONSIBLE, better="down")
def _waiting(facts, p):
    return Found([_snap(q, s) for q, s in _open_at(facts, p.as_of) if s.status == "PENDING"])


@metric("unassigned_requests", "Waiting without a named employee", "requests", "count", "now",
        definition="Requests that wait for acceptance now and for which the duty roster names nobody.",
        formula="Waiting requests without an assigned employee", period_by="now", sources=_LOG + ", handoffs.assigned_staff_id", dims=("department", "holder", "category", "priority"),
        department=RESPONSIBLE, better="down", limits=("Names come from the duty roster. A hospital that keeps no roster sees every waiting request here.",))
def _unassigned(facts, p):
    return Found([_snap(q, s) for q, s in _open_at(facts, p.as_of) if q.unassigned])


@metric("overdue_requests", "Overdue requests", "requests", "count", "as_of",
        definition="Open requests whose current deadline had passed at the end of the period: not accepted in time, or accepted and not resolved in time.",
        formula="Open requests with a current deadline at or before that moment", period_by=AT_END, sources=_LOG, dims=(*SNAPSHOT_DIMS, "deadline"), department=RESPONSIBLE, better="down")
def _overdue(facts, p):
    out, left = [], []
    for q, s in _open_at(facts, p.as_of):
        late = q.overdue_at(p.as_of)
        if late is None:
            left.append(("no deadline recorded", _snap(q, s, deadline=GOALS[s.stage.goal])))
        elif late:
            out.append(_snap(q, s, deadline=GOALS[s.stage.goal]))
    return Found(out, left)


@metric("due_soon_requests", "Due within 60 minutes", "requests", "count", "now",
        definition="Open requests that are not overdue and whose deadline comes within the next 60 minutes.", formula="Open requests with now < deadline <= now + 60 minutes",
        period_by="now", sources=_LOG, dims=("department", "holder", "category", "priority", "deadline"), department=RESPONSIBLE)
def _due_soon(facts, p):
    return Found([_snap(q, s, deadline=GOALS[s.stage.goal]) for q, s in _open_at(facts, p.as_of) if s.stage.deadline and p.as_of < s.stage.deadline <= p.as_of + DUE_SOON])


def _standing(facts, p):
    """Requests resolved at the end of the period, by a resolution made in it."""
    for q in facts.requests:
        s = q.at(p.as_of)
        if s is not None and s.status == "RESOLVED" and s.resolved in p:
            yield q, s


@metric("resolved_requests", "Resolved requests", "requests", "count", "period",
        definition="Requests that staff resolved in the period and that were still resolved at its end. A request reopened before the end does not count; one resolved twice counts once.",
        formula="Requests resolved at the end of the period whose latest resolution is in the period", period_by="the latest resolution", sources=_LOG,
        dims=(*REQUEST_DIMS, "employee"), department=RESPONSIBLE)
def _resolved(facts, p):
    return Found([Item(q.key, _base(q, s.team, employee=s.owner or UNKNOWN), at=s.resolved) for q, s in _standing(facts, p)])


@metric("reopened_requests", "Reopened requests", "requests", "count", "period",
        definition="Requests that the family reopened in the period after staff had resolved them.", formula="Distinct requests with a reopening in the period",
        period_by="the reopening (the last one in the period)", sources=_LOG, dims=REQUEST_DIMS, department=RESPONSIBLE, better="down")
def _reopened(facts, p):
    out = []
    for q in facts.requests:
        mine = [(at, team) for at, team in q.reopenings if at in p]
        if mine:
            out.append(Item(q.key, _base(q, mine[-1][1]), at=mine[-1][0]))
    return Found(out)


@metric("reopen_rate", "Share of resolutions reopened", "requests", "percent", "period",
        definition="Of the resolutions made in the period, the share that the family reopened before the period ended.",
        formula="Resolutions of the period followed by a reopening / all resolutions of the period", period_by="the resolution", sources=_LOG, dims=REQUEST_DIMS, department=RESPONSIBLE,
        better="down", distinct=False, limits=("Resolutions near the end of the period have had little time to be reopened, so the share can still rise.",))
def _reopen_rate(facts, p):
    out = []
    for q in facts.requests:
        for i, (at, _who, team) in enumerate(q.resolutions):
            if at in p:
                nxt = q.reopenings[i][0] if i < len(q.reopenings) else None      # after each resolution there is at most one reopening before the next
                out.append(Item(q.key, _base(q, team), 1 if nxt is not None and nxt in p else 0, at))
    return Found(out)


# ---------------------------------------------------------------------------------------------------------------- response and SLA
def _deadlines(facts, p, goals):
    out, left = [], []
    for q in facts.requests:
        for st in q.stages:
            if st.goal not in goals:
                continue
            mine = Item(q.key, _base(q, st.team, deadline=GOALS[st.goal]))
            if st.deadline is None:
                if st.start in p:
                    left.append(("no deadline recorded", mine))
            elif p.start <= st.deadline < p.end:
                missed = st.missed_at(p.as_of)
                if missed is None:
                    left.append(("not due yet" if st.deadline > p.as_of else "replaced by a new deadline before it was due", mine))
                else:
                    out.append((q, st, missed))
    return out, left


_SLA = dict(period_by="the deadline", sources=_LOG + ", config_versions (target of an urgent request that nobody on duty could take)", department=RESPONSIBLE, distinct=False)
SLA_DIMS = (*REQUEST_DIMS, "deadline")
_SLA_LIMITS = (NOT_FLAG, CALENDAR, RETAKE)


def _share(goals, value):
    def find(facts, p):
        rows, left = _deadlines(facts, p, goals)
        return Found([Item(q.key, _base(q, st.team, deadline=GOALS[st.goal]), value(missed), st.deadline) for q, st, missed in rows], left)
    return find


metric("sla_compliance", "SLA compliance", "sla", "percent", "period", dims=SLA_DIMS, better="up", limits=_SLA_LIMITS,
       definition="Of all deadlines that fell in the period, the share that was kept. A request has a deadline to be accepted and, once accepted, one to be resolved; a reopened or transferred request gets new ones.",
       formula="Deadlines kept / (deadlines kept + deadlines missed). Without a recorded deadline, not due yet, or replaced before it was due: in neither number", **_SLA)(
    _share((ACCEPT, RESOLVE), lambda missed: int(not missed)))
metric("accept_sla_compliance", "SLA compliance: accepted in time", "sla", "percent", "period", dims=REQUEST_DIMS, better="up", limits=_SLA_LIMITS,
       definition="Of the deadlines to accept a request that fell in the period, the share that was kept.", formula="Accept deadlines kept / accept deadlines kept or missed", **_SLA)(
    _share((ACCEPT,), lambda missed: int(not missed)))
metric("resolve_sla_compliance", "SLA compliance: resolved in time", "sla", "percent", "period", dims=REQUEST_DIMS, better="up", limits=_SLA_LIMITS,
       definition="Of the deadlines to resolve an accepted request that fell in the period, the share that was kept.", formula="Resolve deadlines kept / resolve deadlines kept or missed",
       **_SLA)(_share((RESOLVE,), lambda missed: int(not missed)))
metric("sla_deadlines", "SLA deadlines judged", "sla", "count", "period", dims=SLA_DIMS, limits=_SLA_LIMITS,
       definition="The deadlines that fell in the period and could be judged: the denominator of SLA compliance.", formula="Deadlines kept + deadlines missed", **_SLA)(
    _share((ACCEPT, RESOLVE), lambda missed: 1))


@metric("sla_missed_deadlines", "Missed SLA deadlines", "sla", "count", "period", dims=SLA_DIMS, better="down", limits=_SLA_LIMITS,
        definition="Deadlines that fell in the period and were missed. One request can miss more than one.", formula="Number of missed deadlines", **_SLA)
def _missed(facts, p):
    rows, left = _deadlines(facts, p, (ACCEPT, RESOLVE))
    return Found([Item(q.key, _base(q, st.team, deadline=GOALS[st.goal]), at=st.deadline) for q, st, missed in rows if missed], left)


@metric("breached_requests", "Requests that breached their SLA", "sla", "count", "period", dims=SLA_DIMS, better="down", limits=_SLA_LIMITS,
        definition="Requests that missed at least one deadline in the period, whenever they were raised and whatever happened afterwards.",
        formula="Distinct requests with a missed deadline in the period; counted at the first one", **{**_SLA, "distinct": True})
def _breached(facts, p):
    rows, left = _deadlines(facts, p, (ACCEPT, RESOLVE))
    first = {}
    for q, st, missed in rows:
        if missed and (q.key not in first or st.deadline < first[q.key][1].deadline):
            first[q.key] = (q, st)
    return Found([Item(k, _base(q, st.team, deadline=GOALS[st.goal]), at=st.deadline) for k, (q, st) in first.items()], left)


@metric("time_to_accept", "Average time to acceptance", "sla", "minutes", "period", average=True, better="down", limits=(CALENDAR,),
        definition="From a request being raised to its first acceptance by an employee.", formula="Sum of (first acceptance - creation) / requests of the period accepted by its end",
        period_by=CREATED, sources=_LOG, dims=REQUEST_DIMS, department=RECEIVING)
def _accept_time(facts, p):
    out, left = [], []
    for q in _raised(facts, p):
        if q.accepts and q.accepts[0][0] <= p.as_of:
            out.append(Item(q.key, _base(q, q.team), _minutes(q.created, q.accepts[0][0]), q.created))
        else:
            left.append(("not accepted yet", Item(q.key, _base(q, q.team))))
    return Found(out, left)


@metric("first_response_time", "Average time to first reply", "sla", "minutes", "period", average=True, better="down", limits=(CALENDAR,),
        definition="From a request being raised to the first message an employee wrote to the family. Automatic messages, the assistant and accepting alone do not count. Later replies do not change it.",
        formula="Sum of (first employee reply - creation) / requests with a reply by the end of the period", period_by=CREATED, sources="handoffs (created_at, first_response_at), audit_events",
        dims=REQUEST_DIMS, department=RECEIVING)
def _reply_time(facts, p):
    out, left = [], []
    for q in _raised(facts, p):
        if q.first_reply and q.created <= q.first_reply <= p.as_of:
            out.append(Item(q.key, _base(q, q.team), _minutes(q.created, q.first_reply), q.created))
        else:
            left.append(("no reply yet", Item(q.key, _base(q, q.team))))
    return Found(out, left)


@metric("resolution_time", "Average resolution time", "sla", "minutes", "period", average=True, better="down", limits=(CALENDAR,),
        definition="From a request being raised to its resolution, for the requests counted under 'Resolved requests'. A reopened request counts once, with the whole time until its latest resolution.",
        formula="Sum of (latest resolution - creation) / resolved requests", period_by="the latest resolution", sources=_LOG, dims=(*REQUEST_DIMS, "employee"), department=RESPONSIBLE)
def _resolution_time(facts, p):
    return Found([Item(q.key, _base(q, s.team, employee=s.owner or UNKNOWN), _minutes(q.created, s.resolved), s.resolved) for q, s in _standing(facts, p)])


# ---------------------------------------------------------------------------------------------------------------- escalations and transfers
@metric("escalations", "Escalations", "escalation", "count", "period", better="down", distinct=False,
        definition="Times a request went up the hospital's escalation chain after a missed deadline. One request can be escalated more than once.",
        formula="Number of escalation events", period_by="the escalation", sources=_LOG, dims=SLA_DIMS, department=RESPONSIBLE,
        limits=("The only reason the system records is which deadline was missed. Moves to a colleague of the same team are not escalations.",))
def _escalations(facts, p):
    return Found([Item(q.key, _base(q, team, deadline=GOALS[goal]), at=at) for q in facts.requests for at, team, goal in q.escalations if at in p])


@metric("escalated_requests", "Escalated requests", "escalation", "count", "period", better="down",
        definition="Requests that were escalated at least once in the period.", formula="Distinct requests with an escalation in the period", period_by="the first escalation in the period",
        sources=_LOG, dims=REQUEST_DIMS, department=RESPONSIBLE)
def _escalated(facts, p):
    out = []
    for q in facts.requests:
        mine = [(at, team) for at, team, _g in q.escalations if at in p]
        if mine:
            out.append(Item(q.key, _base(q, mine[0][1]), at=mine[0][0]))
    return Found(out)


@metric("transfers", "Transfers between departments", "escalation", "count", "period", distinct=False,
        definition="Times an employee gave a request to another department.", formula="Number of transfers", period_by="the transfer", sources=_LOG, dims=REQUEST_DIMS,
        department="the department that gave the request away")
def _transfers(facts, p):
    return Found([Item(q.key, _base(q, a), at=at) for q in facts.requests for at, a, _b, _n in q.transfers if at in p])


@metric("transfer_delay", "Average delay after a transfer", "escalation", "minutes", "period", average=True, better="down", distinct=False, limits=(CALENDAR,),
        definition="From a transfer to the next acceptance by an employee.", formula="Sum of (next acceptance - transfer) / transfers accepted by the end of the period",
        period_by="the transfer", sources=_LOG, dims=REQUEST_DIMS, department="the department that received the request")
def _transfer_delay(facts, p):
    out, left = [], []
    for q in facts.requests:
        for at, _a, b, nxt in q.transfers:
            if at in p:
                if nxt is not None and nxt <= p.as_of:
                    out.append(Item(q.key, _base(q, b), _minutes(at, nxt), at))
                else:
                    left.append(("not accepted yet", Item(q.key, _base(q, b))))
    return Found(out, left)


# ---------------------------------------------------------------------------------------------------------------- workforce
_WORKLOAD = ("Not a measure of performance: requests differ in difficulty, and working time is not recorded.",)


@metric("accepted_requests", "Requests accepted", "workforce", "count", "period", limits=_WORKLOAD, overlapping=("employee", "department", *TIME), records_once=True, distinct=False,
        definition="Requests that an employee accepted in the period. If two employees or two departments accepted the same request, each has it once; the total counts it once.",
        formula="Distinct requests with an acceptance in the period", period_by="the acceptance (the last one by this employee)", sources=_LOG, dims=("employee", "department", "category", "priority", *TIME),
        department="the department that was responsible when the employee accepted it")
def _accepted(facts, p):
    out = []
    for q in facts.requests:
        mine = {(who or UNKNOWN, team): at for at, who, team in q.accepts if at in p}
        out += [Item(q.key, _base(q, team, employee=who), at=at) for (who, team), at in mine.items()]
    return Found(out)


@metric("owned_requests", "Open requests with an owner", "workforce", "count", "as_of", limits=_WORKLOAD,
        definition="Open requests that an employee had accepted and still owned at the end of the period.", formula="Open requests with an owner at that moment", period_by=AT_END, sources=_LOG,
        dims=("employee", "department", "category", "priority", *TIME), department=RESPONSIBLE)
def _owned(facts, p):
    return Found([Item(q.key, _base(q, s.team, employee=s.owner or UNKNOWN)) for q, s in _open_at(facts, p.as_of) if s.status != "PENDING"])


@metric("rostered_employees", "Employees on the duty roster", "staffing", "count", "period", record=None, overlapping=("department",),
        definition="Employees with at least one shift that overlaps the period.", formula="Distinct employees with a shift that is not cancelled", period_by="any overlap of the shift with the period",
        sources="roster_shifts (staff_id, team, starts_at, ends_at)", dims=("department",), department="the team of the shift",
        limits=("Planned duty, not attendance. Without a roster there is nothing to count.",))
def _rostered(facts, p):
    teams = {}
    for s in facts.shifts:
        if s["start"] and s["stop"] and s["start"] < p.end and s["stop"] > p.start:
            teams.setdefault(s["staff_id"], set()).add(s["team"])
    return Found([Item(k, {"department": sorted(v)}) for k, v in teams.items()])


# ---------------------------------------------------------------------------------------------------------------- appointments and patient flow
_APPT = "appointments (doctor_id, start_at, status, booked_via, created_at, updated_at)"
_DESK = "Only what was booked or registered in AskNone; nothing is read from a hospital system."
_CURRENT = "An appointment keeps its latest status only, so an earlier period shows what is known today."
FLOW_DIMS = ("doctor", "booked_via", *TIME)


def _appt(a, at, value=1, **more):
    return Item(a["id"], {"doctor": a["doctor_id"], "booked_via": VIA.get(a["booked_via"], a["booked_via"]), **more}, value, at)


@metric("appointments", "Appointments", "flow", "count", "period", record="appointment", limits=(_DESK, _CURRENT), definition="Appointments whose time came in the period, without cancelled and moved ones. While the period is running, later ones are not included; see 'Appointments in the next 7 days'.",
        formula="Appointments by start time, status not cancelled or moved", period_by="the time of the appointment", sources=_APPT, dims=FLOW_DIMS)
def _appointments(facts, p):
    return Found([_appt(a, a["start"]) for a in facts.appointments if a["start"] in p and a["status"] not in ("CANCELLED", "RESCHEDULED")])


@metric("appointments_booked", "Appointments booked", "flow", "count", "period", record="appointment", limits=(_DESK, "Moving an appointment makes a new one, which counts again."),
        definition="Appointments that were made in the period, whenever they take place.", formula="Appointments by the time they were made", period_by="when it was booked", sources=_APPT, dims=FLOW_DIMS)
def _booked(facts, p):
    return Found([_appt(a, a["created"]) for a in facts.appointments if a["created"] in p])


@metric("appointment_cancellations", "Appointment cancellations", "flow", "count", "period", record="appointment", better="down",
        limits=(_DESK, "The time of a cancellation is the last change of the appointment. Moved appointments are counted separately."),
        definition="Appointments that were cancelled in the period, whenever they would have taken place.", formula="Cancelled appointments by the time of the cancellation",
        period_by="when it was cancelled", sources=_APPT, dims=FLOW_DIMS)
def _cancellations(facts, p):
    return Found([_appt(a, a["changed"]) for a in facts.appointments if a["status"] == "CANCELLED" and a["changed"] in p])


@metric("cancellation_rate", "Appointment cancellation rate", "flow", "percent", "period", record="appointment", better="down", limits=(_DESK, _CURRENT),
        definition="Of the appointments that were due to take place in the period, the share that was cancelled. Moved ones are left out.",
        formula="Cancelled / all appointments by start time, without moved ones", period_by="the time of the appointment", sources=_APPT, dims=FLOW_DIMS)
def _cancel_rate(facts, p):
    mine = [a for a in facts.appointments if a["start"] in p]
    return Found([_appt(a, a["start"], int(a["status"] == "CANCELLED")) for a in mine if a["status"] != "RESCHEDULED"],
                 [("moved to another time", _appt(a, a["start"])) for a in mine if a["status"] == "RESCHEDULED"])


@metric("appointments_moved", "Appointments moved", "flow", "count", "period", record="appointment", limits=(_DESK,), definition="Appointments that were moved to another time in the period.",
        formula="Moved appointments by the time of the change", period_by="when it was moved", sources=_APPT, dims=FLOW_DIMS)
def _moved(facts, p):
    return Found([_appt(a, a["changed"]) for a in facts.appointments if a["status"] == "RESCHEDULED" and a["changed"] in p])


@metric("appointments_missed", "Missed appointments", "flow", "count", "period", record="appointment", better="down",
        limits=(_DESK, "Only appointments that the front desk marked as missed. Unmarked ones are not guessed."), definition="Appointments in the period that were marked as missed.",
        formula="Appointments by start time with the status 'missed'", period_by="the time of the appointment", sources=_APPT, dims=FLOW_DIMS)
def _no_shows(facts, p):
    return Found([_appt(a, a["start"]) for a in facts.appointments if a["status"] == "NO_SHOW" and a["start"] in p])


@metric("upcoming_appointments", "Appointments in the next 7 days", "flow", "count", "now", record="appointment", limits=(_DESK,), definition="Booked appointments from now to 7 days ahead.",
        formula="Booked appointments with now < start <= now + 7 days", period_by="now", sources=_APPT, dims=("doctor", "booked_via"))
def _upcoming(facts, p):
    return Found([_appt(a, None) for a in facts.appointments if a["status"] == "BOOKED" and a["start"] and p.as_of < a["start"] <= p.as_of + AHEAD])


@metric("registrations", "New patient registrations", "flow", "count", "period", record=None, limits=(_DESK, "Only the day is recorded."), definition="Patients who were registered in the period.",
        formula="Patients by registration day", period_by="the registration day", sources="patient_profiles (registered_on, doctor_id)", dims=("doctor", *TIME))
def _registrations(facts, p):
    return Found([Item(r["id"], {"doctor": r["doctor_id"] or UNKNOWN}, at=r["day"]) for r in facts.registrations if r["day"] and p.first <= r["day"] <= min(p.last, p.day_of(p.as_of))])


@metric("visits", "Visits", "flow", "count", "period", record=None, limits=(_DESK, "Outpatient visits registered at the front desk, not admissions."),
        definition="Visits registered in the period, without cancelled ones.", formula="Visits by start time, status not cancelled", period_by="the start of the visit", sources="visits (doctor_id, started_at, status)",
        dims=("doctor", *TIME))
def _visits(facts, p):
    return Found([Item(v["id"], {"doctor": v["doctor_id"]}, at=v["start"]) for v in facts.visits if v["status"] != "CANCELLED" and v["start"] in p])


QUEUE = {"WAITING": "Waiting", "CALLED": "Called", "IN_CONSULTATION": "In consultation", "DONE": "Done", "SKIPPED": "Skipped", "CANCELLED": "Cancelled"}


@metric("queue_tokens", "Queue tokens", "flow", "count", "period", record=None, limits=(_DESK, "A token keeps its latest status only."), definition="Queue tokens given out in the period, whatever became of them.",
        formula="Tokens by day", period_by="the day of the token", sources="queue_tokens (doctor_id, day, status)", dims=("doctor", "status", *TIME))
def _tokens(facts, p):
    return Found([Item(str(t["id"]), {"doctor": t["doctor_id"], "status": QUEUE.get(t["status"], t["status"])}, at=t["date"]) for t in facts.tokens
                  if t["date"] and p.first <= t["date"] <= min(p.last, p.day_of(p.as_of))])


@metric("queue_waiting_time", "Average waiting time in the queue", "flow", "minutes", "period", average=True, record=None, better="down",
        limits=("From registration at the desk to the first call that was entered on the screen. Tokens without such a call are left out and counted.", _DESK),
        definition="From a queue token being given out to the patient being called for the first time.", formula="Sum of (first call - token given out) / tokens that were called",
        period_by="the day of the token", sources="queue_tokens (created_at), audit_events (queue.updated: token, status, created_at)", dims=("doctor", *TIME))
def _queue_wait(facts, p):
    out, left = [], []
    for t in facts.tokens:
        if t["date"] and p.first <= t["date"] <= min(p.last, p.day_of(p.as_of)):
            if t["called"] and t["created"] and t["created"] <= t["called"] <= p.as_of:
                out.append(Item(str(t["id"]), {"doctor": t["doctor_id"]}, _minutes(t["created"], t["called"]), t["date"]))
            else:
                left.append(("no call recorded", Item(str(t["id"]), {"doctor": t["doctor_id"]})))
    return Found(out, left)


# ---------------------------------------------------------------------------------------------------------------- bills
_BILL = "invoices (issued_on, total_inr, paid_inr)"
_BILLS = ("The hospital's own bills as recorded in AskNone. Not an audited financial statement.",)
_PAID = "The amount paid is known as of today only: payments have no date, so nothing can be said about when money came in."
BILL_DIMS = ("bill_status", *TIME)


def _bill(value):
    def find(facts, p):
        return Found([Item(b["id"], {"bill_status": "Paid" if b["paid_inr"] >= b["total_inr"] else "Part paid" if b["paid_inr"] else "Unpaid"}, value(b), b["day"]) for b in facts.invoices
                      if b["day"] and p.first <= b["day"] <= min(p.last, p.day_of(p.as_of)) and value(b) is not None])
    return find


_MONEY = dict(record="bill", period_by="the day the bill was issued", sources=_BILL, dims=BILL_DIMS)
metric("bills_issued", "Bills issued", "finance", "count", "period", limits=_BILLS, definition="Bills issued in the period.", formula="Number of bills", **_MONEY)(_bill(lambda b: 1))
metric("amount_billed", "Amount billed", "finance", "inr", "period", limits=(*_BILLS, "Billed, not collected: this is not revenue."), definition="The sum of the bills issued in the period.",
       formula="Sum of the bill totals", **_MONEY)(_bill(lambda b: b["total_inr"]))
metric("amount_paid", "Recorded as paid", "finance", "inr", "period", limits=(*_BILLS, _PAID), definition="What is recorded today as paid on the bills issued in the period.",
       formula="Sum of the paid amounts of these bills", **_MONEY)(_bill(lambda b: b["paid_inr"]))
metric("amount_outstanding", "Outstanding balance", "finance", "inr", "period", limits=(*_BILLS, _PAID), definition="What is still to pay today on the bills issued in the period.",
       formula="Sum of (bill total - paid amount)", **_MONEY)(_bill(lambda b: b["total_inr"] - b["paid_inr"]))
metric("bills_outstanding", "Bills with an amount to pay", "finance", "count", "period", limits=(*_BILLS, _PAID), definition="Bills issued in the period that are not fully paid today.",
       formula="Bills with a total above the paid amount", **_MONEY)(_bill(lambda b: 1 if b["total_inr"] > b["paid_inr"] else None))


# ---------------------------------------------------------------------------------------------------------------- employees and administration
@metric("employees", "Employees", "staffing", "count", "now", record=None, overlapping=("role", "department"),
        definition="People with an account at this hospital now, by account status. Somebody with two roles or two departments is in both groups, and once in the total.",
        formula="Number of accounts", period_by="now", sources="memberships, membership_roles, roles, staff_placements, departments", dims=("membership", "role", "department"),
        department="every department the employee is placed in", limits=("Accounts in AskNone, not the payroll. Attendance, leave and vacancies are not recorded.",))
def _employees(facts, _p):
    return Found([Item(e["staff_id"], {"membership": MEMBER.get(e["status"], e["status"]), "role": e["roles"] or [UNKNOWN], "department": e["departments"] or [UNKNOWN]}) for e in facts.employees])


def _admin(only=None):
    def find(facts, p):
        return Found([Item(str(e["id"]), {"area": AREA_NAMES[e["area"]], "event": EVENTS[e["type"]]}, at=e["at"]) for e in facts.admin_events if e["at"] in p and (only is None or e["area"] in only)])
    return find


EVENTS = {"staff.invited": "Employee invited", "staff.roles_changed": "Roles changed", "staff.placements_changed": "Departments changed", "staff.deactivated": "Employee deactivated",
          "staff.reactivated": "Employee reactivated", "staff.sessions_ended": "Employee signed out", "access.requested": "Patient access requested", "access.approved": "Patient access approved",
          "access.rejected": "Patient access rejected", "access.revoked": "Patient access revoked", "access.withdrawn": "Access request withdrawn", "access.lapsed": "Patient access ended by a role change",
          "role.created": "Role created", "role.changed": "Role changed", "role.deleted": "Role deleted", "structure.added": "Department or ward added", "structure.changed": "Department or ward changed",
          "config.proposed": "Configuration proposed", "config.approved": "Configuration approved", "config.rejected": "Configuration rejected", "config.registry_activated": "Configuration activated",
          "roster.shift_added": "Shift added", "roster.shift_cancelled": "Shift cancelled", "audit.exported": "Audit log exported"}
_ADMIN = dict(record=None, period_by="when it was done", sources="audit_events (event_type, created_at)", dims=("area", "event", *TIME))
metric("admin_actions", "Administrative actions", "admin", "count", "period", definition="What administrators changed: employees, access, roles, departments, configuration, roster and audit exports.",
       formula="Number of audit events of these kinds", **_ADMIN)(_admin())
metric("access_changes", "Access and permission changes", "admin", "count", "period", definition="Decisions about patient access, changed role assignments and changed role definitions.",
       formula="Number of audit events in the areas employees, access and roles", **_ADMIN)(_admin(("staff", "access", "roles")))
metric("configuration_changes", "Configuration activity", "admin", "count", "period", definition="Proposals, decisions and activations of the hospital's configuration.",
       formula="Number of configuration events", **_ADMIN)(_admin(("configuration",)))


# ---------------------------------------------------------------------------------------------------------------- what cannot be answered
@dataclass(frozen=True)
class Unavailable:
    id: str
    name: str
    why: str
    needs: str
    instead: tuple = ()


UNAVAILABLE = {u.id: u for u in (
    Unavailable("business_hours_time", "Response or resolution time in working hours", "No working-hours calendar is configured for the teams. Doctors' clinic hours are not the hours of the teams that answer requests.",
                "A working-hours calendar per team in the hospital's configuration", ("resolution_time", "time_to_accept")),
    Unavailable("sla_pause_time", "Paused SLA time", "AskNone does not pause a deadline, also not while a request is back with the assistant.", "A pause rule decided by the hospital", ("sla_compliance",)),
    Unavailable("cancelled_requests", "Cancelled requests", "A request cannot be cancelled: it stays open until somebody resolves it.", "A cancel action with a reason", ("resolved_requests", "pending_requests")),
    Unavailable("patient_satisfaction", "Patient satisfaction", "No survey exists. A family confirming that an issue is solved is not a satisfaction score.", "A survey", ("reopened_requests",)),
    Unavailable("staff_performance", "Employee performance or ranking", "Requests differ in difficulty and working time is not recorded, so counts do not measure how well somebody works. No ranking is offered.",
                "Working time and an agreed measure of difficulty", ("accepted_requests", "owned_requests")),
    Unavailable("staff_attendance", "Attendance and availability", "Only planned shifts can be recorded. Nobody records who came.", "An attendance or HR system", ("rostered_employees",)),
    Unavailable("admissions", "Admissions, discharges and bed occupancy", "AskNone holds requests ABOUT admission and discharge, not the admissions themselves.", "The hospital's admission system", ("new_requests",)),
    Unavailable("length_of_stay", "Length of stay", "No admission and discharge times are connected.", "The hospital's admission system"),
    Unavailable("clinical_outcomes", "Clinical outcomes", "AskNone does not measure or judge treatment.", "Not planned: outside the scope of AskNone"),
    Unavailable("collections", "Revenue and collections by date", "Bills carry the amount paid so far, without payment dates. Billed is not collected.", "Payment records with dates", ("amount_billed", "amount_paid")),
    Unavailable("profit", "Profit and costs", "No cost data is connected.", "The hospital's accounting system", ("amount_billed",)),
    Unavailable("escalation_causes", "Why requests were escalated", "The system records which deadline was missed, not why.", "A reason entered by staff", ("escalations",)),
    Unavailable("billing_by_department", "Billing by department or doctor", "The bills do not say which department or doctor they belong to.", "Bills linked to visits", ("amount_billed",)),
)}


# ---------------------------------------------------------------------------------------------------------------- from items to a figure
def rupees(n):
    """1234567 -> ₹12,34,567"""
    digits, sign = str(abs(round(n))), "-" if n < 0 else ""
    head, tail = digits[:-3], digits[-3:]
    while len(head) > 2:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return f"{sign}₹{head + ',' if head else ''}{tail}"


def duration(minutes):
    n, sign = round(abs(minutes)), "-" if minutes < 0 and round(abs(minutes)) else ""
    if n < 60:
        return f"{sign}{n} min"
    if n < 48 * 60:
        return f"{sign}{n // 60} h" + (f" {n % 60} min" if n % 60 else "")
    hours = round(n / 60)
    return f"{sign}{hours // 24} d" + (f" {hours % 24} h" if hours % 24 else "")


def words(unit, value):
    """The figure as every screen, sentence and PDF shows it."""
    if value is None:
        return "No data"
    return {"count": lambda: f"{value:,}", "percent": lambda: f"{value:g}%", "inr": lambda: rupees(value), "minutes": lambda: duration(value)}[unit]()


def figure(m: Metric, items) -> dict:
    out = _figure(m, items)
    return {**out, "text": words(m.unit, out["value"])}


def _figure(m: Metric, items) -> dict:
    """{value, n, ...}. No items: a count is 0, everything else has no value."""
    n = len({i.ref for i in items}) if m.records_once else len(items)
    if m.unit == "count":
        return {"value": n, "n": n}
    if m.unit == "percent":
        hit = sum(i.value for i in items)
        return {"value": round(100 * hit / n, 1) if n else None, "n": n, "numerator": hit, "denominator": n}
    if m.unit == "inr":
        return {"value": sum(i.value for i in items) if n else None, "n": n}
    return {"value": round(mean(i.value for i in items), 1) if n else None, "n": n, "median": round(median(i.value for i in items), 1) if n else None}
