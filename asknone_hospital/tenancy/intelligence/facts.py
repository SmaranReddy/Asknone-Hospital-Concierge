"""The records a report is made of, for one hospital, read-only. Every statement is fixed here and runs through PgStore (tenant filter and row-level
security); values from a question or a screen never become SQL.

A request's row holds only its CURRENT state: an escalation replaces the team and raises the priority, a missed deadline is replaced by a new one, a
reopening clears the resolution. So a request is REPLAYED from its audit events, and "pending at the end of last month" is what was pending then.
From an event's details only the scalars named in _EVENTS_SQL are read, never a note or a message (`human.replied` is not read at all).
"""
import json
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from functools import cached_property
from typing import Optional

from ... import hospital_config
from ...insights import _dt, category_of

LIFECYCLE = ("handoff.created", "handoff.accepted", "handoff.retaken", "handoff.returned_to_ai", "handoff.resolved", "handoff.confirmed_by_patient",
             "handoff.reopened", "handoff.reassigned", "handoff.escalated", "handoff.sla_breached", "handoff.unstaffed")
_ROW = ("id", "handoff_type", "priority", "status", "assigned_to", "original_assigned_to", "created_at", "accepted_at", "first_response_at", "resolved_at", "due_at", "due_kind", "accepted_by_id",
        "assigned_staff_id", "reopened_count")
_EVENT = {"due_at": "due_at", "resolve_due_at": "resolve_due_at", "assigned_to": "assigned_to", "to_team": "to", "priority": "priority", "staff_id": "staff_id", "fingerprint": "config_fingerprint"}
# One statement, so that a request and its events come from the same moment (two would let an acceptance slip in between).
_EVENTS_SQL = (f"SELECT {', '.join(f'h.{c} AS row_{c}' for c in _ROW)}, a.event_type, a.created_at, {', '.join(f"a.details::jsonb->>'{k}' AS {c}" for c, k in _EVENT.items())} "
               f"FROM handoffs h LEFT JOIN audit_events a ON a.handoff_id=h.id AND a.event_type IN ({','.join('?' * len(LIFECYCLE))}) ORDER BY h.id, a.id")
OPEN = ("PENDING", "HUMAN_ACTIVE", "RETURNED_TO_AI")
ACCEPT, RESOLVE = "accept", "resolve"
# What administrators did. A new kind of event is not counted until somebody has decided where it belongs.
ADMIN_AREAS = {"staff": ("staff.invited", "staff.roles_changed", "staff.placements_changed", "staff.deactivated", "staff.reactivated", "staff.sessions_ended"),
               "access": ("access.requested", "access.approved", "access.rejected", "access.revoked", "access.withdrawn", "access.lapsed"),
               "roles": ("role.created", "role.changed", "role.deleted"), "structure": ("structure.added", "structure.changed"),
               "configuration": ("config.proposed", "config.approved", "config.rejected", "config.registry_activated"),
               "roster": ("roster.shift_added", "roster.shift_cancelled"), "audit": ("audit.exported",)}
AREA_NAMES = {"staff": "Employees and roles", "access": "Patient access decisions", "roles": "Role definitions", "structure": "Departments and wards",
              "configuration": "Hospital configuration", "roster": "Duty roster", "audit": "Audit log exports"}


@dataclass
class Stage:
    """One promise with one deadline: to accept a request, or to resolve it. `team` is responsible for it."""
    goal: str
    start: datetime
    team: str
    deadline: Optional[datetime] = None
    done: Optional[datetime] = None          # the goal was reached
    ended: Optional[datetime] = None         # the stage ended in whatever way

    def missed_at(self, t) -> Optional[bool]:
        """At instant t: True missed, False met, None not to be judged (no deadline recorded, not due yet, or replaced by a new stage before it was due)."""
        if self.deadline is None or self.deadline > t:
            return None
        if self.done is not None and self.done <= self.deadline:
            return False
        if self.done is None and self.ended is not None and self.ended <= self.deadline:
            return None
        return True


@dataclass(frozen=True)
class State:
    at: datetime
    status: str
    team: str                                # responsible: where it was routed or given to by a person; an escalation does not change it
    holder: str                              # who has it now, escalations included
    priority: str
    owner: Optional[str]                     # staff id of the employee who accepted it
    stage: Optional[Stage]
    resolved: Optional[datetime] = None
    reopened: int = 0

    @property
    def open(self):
        return self.status in OPEN


@dataclass
class Request:
    key: str
    type: str
    category: str
    created: datetime
    team: str                                # first routed to
    priority: str                            # when it was raised
    complete: bool                           # its whole history is in the audit log
    states: list = field(default_factory=list)
    stages: list = field(default_factory=list)
    accepts: list = field(default_factory=list)        # (at, staff id, responsible team)
    resolutions: list = field(default_factory=list)    # (at, staff id, responsible team)
    reopenings: list = field(default_factory=list)     # (at, responsible team)
    escalations: list = field(default_factory=list)    # (at, responsible team, goal that was missed)
    transfers: list = field(default_factory=list)      # (at, from team, to team, next acceptance or None)
    first_reply: Optional[datetime] = None
    unassigned: bool = False                 # now: waiting, and the roster names nobody
    ignored: int = 0                         # events that do not fit the history (duplicates)

    def at(self, t) -> Optional[State]:
        i = bisect_right([s.at for s in self.states], t)
        return self.states[i - 1] if i else None

    def overdue_at(self, t) -> Optional[bool]:
        """None: open, but no deadline is recorded for what is waited for."""
        s = self.at(t)
        if s is None or not s.open or s.stage is None:
            return False
        return None if s.stage.deadline is None else s.stage.deadline <= t


def _from_row(r):
    """The history of a request whose events are missing (an import): only what its row still says."""
    base = {"due_at": None, "resolve_due_at": None, "assigned_to": r["original_assigned_to"] or r["assigned_to"], "to_team": None, "priority": r["priority"], "staff_id": None, "fingerprint": None}
    out = [{**base, "event_type": "handoff.created", "created_at": r["created_at"]}]
    if r["accepted_at"]:
        out.append({**base, "event_type": "handoff.accepted", "created_at": r["accepted_at"], "staff_id": r["accepted_by_id"]})
    if r["status"] == "RETURNED_TO_AI":
        out.append({**base, "event_type": "handoff.returned_to_ai", "created_at": r["accepted_at"] or r["created_at"]})
    if r["status"] == "RESOLVED" and r["resolved_at"]:
        out.append({**base, "event_type": "handoff.resolved", "created_at": r["resolved_at"], "staff_id": r["accepted_by_id"]})
    return out


def replay(row, events, accept_minutes=lambda fingerprint, kind: None) -> Optional[Request]:
    """One request from its row and its events (in the order they were written). None: nothing usable is recorded."""
    events = [dict(e) for e in events]
    first = next((i for i, e in enumerate(events) if e["event_type"] == "handoff.created"), None)
    complete = first is not None
    events = events[first:] if complete else _from_row(row)
    if row["status"] == "CLOSED_LEGACY" or _dt(events[0]["created_at"]) is None:
        return None
    made = events[0]
    at = _dt(made["created_at"])
    q = Request(row["id"], row["handoff_type"], category_of(row["handoff_type"]), at, made["assigned_to"] or row["original_assigned_to"] or row["assigned_to"],
                made["priority"] or row["priority"], complete, first_reply=_dt(row["first_response_at"]))
    unstaffed = any(e["event_type"] == "handoff.unstaffed" for e in events)
    due = _dt(made["due_at"])
    if unstaffed and due is not None and due <= at:       # due at once is how the core reaches the next person; the hospital's target is another figure
        minutes = accept_minutes(made["fingerprint"], q.type)
        due = at + timedelta(minutes=minutes) if minutes else None
    stage = Stage(ACCEPT, at, q.team, due)
    s = State(at, "PENDING", q.team, q.team, q.priority, None, stage)
    q.stages.append(stage)
    q.states.append(s)
    breached = set()

    def begin(goal, team, deadline):
        s.stage.ended = s.stage.ended or at
        q.stages.append(Stage(goal, at, team, deadline))
        return q.stages[-1]
    for e in events[1:]:
        when, kind = _dt(e["created_at"]), e["event_type"].partition(".")[2]
        if when is None:
            q.ignored += 1
            continue
        at = max(when, s.at)
        if kind in ("accepted", "retaken") and s.status in ("PENDING", "RETURNED_TO_AI"):
            who = e["staff_id"]
            if s.stage.goal == ACCEPT:
                s.stage.done = at
                if q.transfers and q.transfers[-1][3] is None:
                    q.transfers[-1] = (*q.transfers[-1][:3], at)
            s = replace(s, at=at, status="HUMAN_ACTIVE", owner=who, stage=begin(RESOLVE, s.team, _dt(e["resolve_due_at"])))
            q.accepts.append((at, who, s.team))
        elif kind == "returned_to_ai" and s.status == "HUMAN_ACTIVE":
            s = replace(s, at=at, status="RETURNED_TO_AI")                       # still open and owned, and its clock keeps running
        elif kind == "resolved" and s.status in ("HUMAN_ACTIVE", "RETURNED_TO_AI"):
            s.stage.done = s.stage.ended = at
            q.resolutions.append((at, e["staff_id"] or s.owner, s.team))
            s = replace(s, at=at, status="RESOLVED", stage=None, resolved=at, owner=e["staff_id"] or s.owner)
        elif kind == "reopened" and s.status == "RESOLVED":
            q.reopenings.append((at, s.team))
            q.stages.append(Stage(ACCEPT, at, s.team, _dt(e["due_at"])))
            s = replace(s, at=at, status="PENDING", stage=q.stages[-1], resolved=None, owner=None, priority="HIGH", reopened=s.reopened + 1)
        elif kind == "reassigned" and s.open and e["to_team"]:
            if e["to_team"] != s.team:
                q.transfers.append((at, s.team, e["to_team"], None))
            s = replace(s, at=at, status="PENDING", owner=None, team=e["to_team"], holder=e["to_team"], stage=begin(ACCEPT, e["to_team"], _dt(e["due_at"])))
        elif kind == "sla_breached" and s.open:
            if id(s.stage) not in breached:                                      # the first missed deadline of a stage is the stage's own
                breached.add(id(s.stage))
                if s.stage.deadline is None and not (unstaffed and s.stage is q.stages[0]):
                    s.stage.deadline = _dt(e["due_at"])
        elif kind == "escalated" and s.open and e["to_team"]:
            q.escalations.append((at, s.team, s.stage.goal))
            s = replace(s, at=at, holder=e["to_team"], priority="HIGH" if s.priority == "NORMAL" else s.priority)
        else:
            q.ignored += kind not in ("confirmed_by_patient", "unstaffed")
            continue
        if s is not q.states[-1]:
            q.states.append(s)
    if s.stage and s.stage.deadline is None and id(s.stage) not in breached and row["due_at"] and row["due_kind"] == s.stage.goal.upper() and not (unstaffed and s.stage is q.stages[0]):
        s.stage.deadline = _dt(row["due_at"])                                    # written before events carried it, and never missed since
    if s.owner is None and s.status in ("HUMAN_ACTIVE", "RETURNED_TO_AI", "RESOLVED") and row["accepted_by_id"]:
        s = q.states[-1] = replace(s, owner=row["accepted_by_id"])
    q.unassigned = s.status == "PENDING" and not row["assigned_staff_id"]
    return q


def disagreements(row, q) -> list:
    """Where the replayed history ends somewhere else than the row. Always empty, or a figure would be wrong (tests, and the note on a report)."""
    s = q.states[-1]
    now = {"status": s.status, "assigned_to": s.holder, "priority": s.priority, "reopened_count": s.reopened}
    return [k for k, v in now.items() if v != (row[k] or 0 if k == "reopened_count" else row[k])]


class Facts:
    """Everything one report needs, each kind read once, on first use."""

    def __init__(self, store):
        self.store, self.now = store, store.now()

    def _rows(self, sql, args=()):
        with self.store.connect(False) as con:
            return [dict(r) for r in con.execute(sql, args).fetchall()]

    @cached_property
    def _targets(self):
        made = {}

        def minutes(fingerprint, kind):
            if not fingerprint:
                return None
            if not made:
                for r in self._rows("SELECT fingerprint, content_json FROM config_versions"):
                    made[r["fingerprint"][:16]] = r["content_json"]
            cfg = made.get(fingerprint[:16])
            if isinstance(cfg, str):
                cfg = made[fingerprint[:16]] = hospital_config.from_dict(json.loads(cfg), "history")
            return cfg.profile(kind)[2] if cfg else None
        return minutes

    @cached_property
    def requests(self):
        rows, events = {}, defaultdict(list)
        for e in self._rows(_EVENTS_SQL, LIFECYCLE):
            rows[e["row_id"]] = {c: e[f"row_{c}"] for c in _ROW}
            if e["event_type"]:
                events[e["row_id"]].append(e)
        out, self.incomplete, self.unusable, self.inconsistent = [], 0, 0, 0
        for r in rows.values():
            q = replay(r, events[r["id"]], self._targets)
            if q is None:
                self.unusable += 1
                continue
            self.incomplete += not q.complete
            self.inconsistent += bool(disagreements(r, q))
            out.append(q)
        return out

    # ------------------------------------------------------------------ appointments, visits, queue: what the patient desk recorded
    @cached_property
    def doctors(self):
        return {r["id"]: r for r in self._rows("SELECT d.id, d.name, p.staff_id FROM doctors d LEFT JOIN doctor_profiles p ON p.doctor_id=d.id")}

    def doctors_of(self, staff_id):
        """Doctors who are placed where this person's APPROVED placements are (a clinical department has no request team)."""
        placed = {r["staff_id"] for r in self._rows("SELECT d.staff_id FROM staff_placements d JOIN effective_placements p ON p.site_id=d.site_id AND (p.department_id IS NULL OR p.department_id=d.department_id) "
                                                    "AND (p.ward_id IS NULL OR p.ward_id=d.ward_id) WHERE p.staff_id=?", (staff_id,))}
        return frozenset(k for k, d in self.doctors.items() if d["staff_id"] in placed)

    @cached_property
    def appointments(self):
        return [{**r, "start": _dt(r["start_at"]), "created": _dt(r["created_at"]), "changed": _dt(r["updated_at"])} for r in
                self._rows("SELECT id, patient_id, doctor_id, start_at, status, booked_via, created_at, updated_at FROM appointments ORDER BY id")]

    @cached_property
    def visits(self):
        return [{**r, "start": _dt(r["started_at"])} for r in self._rows("SELECT id, patient_id, doctor_id, started_at, status FROM visits ORDER BY id")]

    @cached_property
    def registrations(self):
        return [{"id": r["patient_id"], "patient_id": r["patient_id"], "doctor_id": r["doctor_id"], "day": _day(r["registered_on"])} for r in
                self._rows("SELECT patient_id, doctor_id, registered_on FROM patient_profiles ORDER BY patient_id")]

    @cached_property
    def tokens(self):
        """Queue tokens with the moment of the first call, which only the audit log keeps."""
        called = {}
        for e in self._rows("SELECT created_at, details::jsonb->>'token' AS token, details::jsonb->>'status' AS status FROM audit_events WHERE event_type='queue.updated' ORDER BY id"):
            if e["status"] in ("CALLED", "IN_CONSULTATION") and e["token"]:
                called.setdefault(e["token"], _dt(e["created_at"]))
        return [{**r, "date": _day(r["day"]), "created": _dt(r["created_at"]), "called": called.get(str(r["id"]))} for r in
                self._rows("SELECT q.id, q.doctor_id, q.day, q.status, q.created_at, v.patient_id FROM queue_tokens q JOIN visits v ON v.id=q.visit_id ORDER BY q.id")]

    # ------------------------------------------------------------------ bills, employees, administration
    @cached_property
    def invoices(self):
        return [{**r, "day": _day(r["issued_on"])} for r in self._rows("SELECT id, patient_id, issued_on, total_inr, paid_inr FROM invoices ORDER BY id")]

    @cached_property
    def employees(self):
        roles, places = defaultdict(set), defaultdict(set)
        for r in self._rows("SELECT mr.staff_id, r.name FROM membership_roles mr JOIN roles r ON r.id=mr.role_id"):
            roles[r["staff_id"]].add(r["name"])
        for r in self._rows("SELECT p.staff_id, d.name FROM staff_placements p JOIN departments d ON d.id=p.department_id"):
            places[r["staff_id"]].add(r["name"])
        return [{**r, "roles": sorted(roles[r["staff_id"]]), "departments": sorted(places[r["staff_id"]])} for r in
                self._rows("SELECT staff_id, display_name, status FROM memberships ORDER BY staff_id")]

    @cached_property
    def shifts(self):
        return [{**r, "start": _dt(r["starts_at"]), "stop": _dt(r["ends_at"])} for r in
                self._rows("SELECT id, staff_id, team, starts_at, ends_at FROM roster_shifts WHERE cancelled_at IS NULL ORDER BY id")]

    @cached_property
    def admin_events(self):
        area = {e: a for a, events in ADMIN_AREAS.items() for e in events}
        return [{"id": r["id"], "type": r["event_type"], "area": area[r["event_type"]], "at": _dt(r["created_at"])} for r in
                self._rows(f"SELECT id, event_type, created_at FROM audit_events WHERE event_type IN ({','.join('?' * len(area))}) ORDER BY id", tuple(area))]


def _day(text) -> Optional[date]:
    try:
        return date.fromisoformat(str(text)[:10])
    except ValueError:
        return None
