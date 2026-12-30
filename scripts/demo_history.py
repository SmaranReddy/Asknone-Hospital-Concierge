"""Weeks of synthetic request history for a demo or test hospital (ADR-027), made by the real services on a stepping clock: nothing is written into the
request tables or the audit log by hand, so the figures of AskNone Intelligence are calculated from the same records a hospital would have.

Not evidence of how a hospital performs: how often people are late here is a random number.
"""
import heapq
import json
import random
from datetime import datetime, time, timedelta, timezone
from types import SimpleNamespace

from asknone_hospital.scheduling import IST

# handoff type, weight, what the family asks (synthetic; no medical content)
ASKS = (("billing_explanation", 26, "Could somebody explain the items on our bill?"), ("human_requested", 24, "I would like to talk to a person, please."),
        ("appointment_coordination", 14, "Can the appointment be on another day?"), ("insurance_followup", 12, "The insurer asks for one more document."), ("affordability_concern", 8, "We have a question about the estimate."),
        ("report_delay", 9, "When will the report be ready?"), ("discharge_coordination", 5, "We are still waiting for the discharge papers."), ("patient_complaint", 6, "We waited very long today."))
QUIET = 0.35                                              # share of requests in the evening, at night or early in the morning


class Stepping:
    """The coordination clock of a store while its history is written. Same timeline as the hospital, so the two can never be mixed."""

    def __init__(self, like, at):
        self.mode, self.simulated, self.at = like.mode, like.simulated, at

    def now(self):
        return self.at

    def describe(self):
        return "synthetic history"


def reach(store, people):
    """{staff_id: patients they reach already, or None for everybody}: the history must not open a patient to somebody new."""
    from asknone_hospital.tenancy.scope import TenantStaffScope
    from asknone_hospital.staff.service import StaffPrincipal
    out = {}
    with store.connect(False) as con:
        rights = {}
        for r in con.execute("SELECT mr.staff_id, rp.permission FROM membership_roles mr JOIN role_permissions rp ON rp.role_id=mr.role_id").fetchall():
            rights.setdefault(r["staff_id"], set()).add(r["permission"])
        teams = {}
        for r in con.execute("SELECT p.staff_id, d.team FROM staff_placements p JOIN departments d ON d.id=p.department_id").fetchall():
            teams.setdefault(r["staff_id"], []).append(r["team"])
    for s in people:
        can = frozenset(rights.get(s, ()))
        p = StaffPrincipal(s, s, (), tuple(teams.get(s, ())), "history", "demo", can)
        out[s] = None if can & {"patient.lookup", "patient.view_all", "handoff.view_all"} else TenantStaffScope._reachable(SimpleNamespace(_store=store), p)
    return out


def generate(store_at, staff, patients, first, until, per_day=4, seed=20261230):
    """`store_at(clock)` gives the hospital's store on a clock; `staff` {team: [(staff id, name)]}, where None is whoever may act for every team;
    `patients` ids. Returns {what happened: how often}."""
    rnd = random.Random(seed)
    clock = Stepping(store_at(None).clock, first)
    store = store_at(clock)
    everyone = [s for people in staff.values() for s, _n in people]
    may = reach(store, everyone)
    done, queue, order = {}, [], 0
    hospital = store.hospital

    def plan(at, what, *args):
        nonlocal order
        order += 1
        if at < until:
            heapq.heappush(queue, (at, order, what, args))

    def count(what):
        done[what] = done.get(what, 0) + 1

    def watch(hid):
        """The scheduler looks every five minutes: an overdue request escalates at its next look, not at the minute it is due."""
        h = store.get_handoff(hid)
        if h and h["due_at"] and h["status"] != "RESOLVED":
            due = datetime.fromisoformat(h["due_at"])
            plan(due + timedelta(minutes=5 - due.minute % 5, seconds=1), "tick")
        return h

    def who(team, patient):
        for s, name in rnd.sample(staff.get(team, []), len(staff.get(team, []))) + staff.get(None, []):
            if may[s] is None or patient in may[s]:
                return s, name
        return None

    day = first.astimezone(IST).date()
    while datetime.combine(day, time.min, tzinfo=IST) < until:
        busy = per_day * (0.4 if day.weekday() == 6 else 1.25 if day.weekday() == 0 else 1)
        for _ in range(int(busy) + (rnd.random() < busy % 1)):
            hour = rnd.choice((6, 7, 19, 20, 21, 22, 23)) if rnd.random() < QUIET else rnd.randint(9, 18)
            at = datetime.combine(day, time(hour, rnd.randrange(60), rnd.randrange(60)), tzinfo=IST).astimezone(timezone.utc)
            if at >= first:
                plan(at, "raise", rnd.choice(patients), *rnd.choices([(a[0], a[2]) for a in ASKS], [a[1] for a in ASKS])[0])
        day += timedelta(days=1)

    while queue:
        at, _n, what, args = heapq.heappop(queue)
        clock.at = at
        if what == "raise":
            patient, kind, text = args
            row = store.get_patient(patient)
            team, priority, _a, _r, reason, step = hospital.profile(kind)
            team = hospital.team_for(kind, row["stage"])
            if not staff.get(None):
                continue                                  # nobody could ever take it once it has escalated
            allowed = [s for s, _name in staff.get(team, [])]
            if any(may[s] is not None and patient not in may[s] for s in allowed):
                continue                                  # everybody of the team would reach this patient through the request
            conv = store.create_conversation(patient)
            store.append_message(conv, "patient", text)
            h, new = store.create_handoff(row, conv, kind, priority, team, f"{text} (synthetic history)", text, reason=reason, next_step=step)
            count("raised" if new else "already open")
            if new:
                due = datetime.fromisoformat(watch(h["id"])["due_at"])
                wait = (due - at).total_seconds() / 60 * rnd.lognormvariate(-0.9, 0.7) * (1.8 if hour_of(at) < 8 or hour_of(at) >= 20 else 1)
                plan(at + timedelta(minutes=wait), "accept", h["id"])
        elif what == "tick":
            for hid in store.escalate_overdue(at):
                count("deadline missed")
                watch(hid)
        else:
            h = store.get_handoff(args[0])
            if what == "accept" and h["status"] == "PENDING":
                person = who(h["assigned_to"], h["patient_id"])
                if person and store.accept_handoff(h["id"], person[1], at, reviewer_id=person[0]):
                    count("accepted")
                    watch(h["id"])
                    if rnd.random() < 0.9:
                        plan(at + timedelta(minutes=rnd.uniform(1, 15)), "reply", h["id"])
                    target = hospital.profile(h["handoff_type"])[3] or 480
                    plan(at + timedelta(minutes=target * rnd.lognormvariate(-1.0, 0.7)), "pass on" if rnd.random() < 0.06 else "resolve", h["id"])
            elif what == "reply" and h["status"] == "HUMAN_ACTIVE":
                store.human_reply(h["id"], h["accepted_by"], "Thank you for asking. I am looking into this for you.", at, reviewer_id=h["accepted_by_id"])
            elif what == "pass on" and h["status"] == "HUMAN_ACTIVE":
                other = [t for t in staff if t and t != h["assigned_to"] and all(may[s] is None or h["patient_id"] in may[s] for s, _x in staff[t])]
                if other and store.reassign_handoff(h["id"], rnd.choice(other), h["accepted_by"], "Belongs to this department (synthetic history).", at):
                    count("transferred")
                    watch(h["id"])
                    plan(at + timedelta(minutes=rnd.lognormvariate(2.8, 0.8)), "accept", h["id"])
            elif what == "resolve" and h["status"] in ("HUMAN_ACTIVE", "RETURNED_TO_AI"):
                if h["status"] == "HUMAN_ACTIVE" and rnd.random() < 0.08:
                    store.return_to_ai(h["id"], h["accepted_by"], "", at, reviewer_id=h["accepted_by_id"])
                    plan(at + timedelta(minutes=rnd.uniform(20, 120)), "resolve", h["id"])
                elif store.resolve_handoff(h["id"], h["accepted_by"], "Done (synthetic history).", at, reviewer_id=h["accepted_by_id"]):
                    count("resolved")
                    if rnd.random() < 0.07:
                        plan(at + timedelta(minutes=rnd.uniform(30, 1500)), "reopen", h["id"])
                    elif rnd.random() < 0.7:
                        plan(at + timedelta(minutes=rnd.uniform(5, 600)), "confirm", h["id"])
            elif what == "confirm":
                store.confirm_resolution(h["id"], at)
            elif what == "reopen" and store.reopen_handoff(h["id"], reason="Not solved yet", now=at):
                count("reopened")
                watch(h["id"])
                plan(at + timedelta(minutes=rnd.lognormvariate(2.6, 0.7)), "accept", h["id"])
    return done


def desk(owner_url, hospital_id, data, first, until, skip=(), per_day=7, seed=20261230):
    """Appointments, visits and bills of the weeks before, each patient with their own doctor only, so nobody reaches a patient they did not reach before.
    As the owner role, like the rest of the fixture: the running service cannot write bills, and past appointments cannot be booked."""
    import psycopg
    from asknone_hospital.tenancy import bookings
    from asknone_hospital.tenancy.sql import TenantConnection
    rnd, source, actor = random.Random(seed), "demo history (synthetic)", "demo seed"
    doctors, patients = {d["id"]: d for d in data["doctors"]}, [p for p in data["patients"] if p["id"] not in skip]
    if not patients:
        return {}
    tables, n, bills = ("appointments", "visits", "invoices"), 0, 0
    with psycopg.connect(owner_url, cursor_factory=psycopg.ClientCursor) as own:
        own.execute("SELECT set_config('app.tenant_id', %s, true)", (hospital_id,))
        for t in tables:                                  # the lock keeps everybody out until the commit
            own.execute(f"ALTER TABLE asknone.{t} NO FORCE ROW LEVEL SECURITY")
        con, day, taken = TenantConnection(own, hospital_id), first.astimezone(IST).date(), set()
        while day < until.astimezone(IST).date():
            for _ in range(rnd.randint(per_day - 2, per_day + 2)):
                p = rnd.choice(patients)
                doc = doctors[p["doctor"]]
                times = [t for t in bookings.day_times(doc["hours"], doc["slot_minutes"], day) if (doc["id"], day, t) not in taken]
                if not times or day.isoformat() < p["registered_on"] or (p["id"], day) in taken:
                    continue
                t = rnd.choice(times)
                taken |= {(doc["id"], day, t), (p["id"], day)}
                start = datetime.fromisoformat(t)
                booked = start - timedelta(days=rnd.randint(1, 9), hours=rnd.randint(0, 6))
                status = rnd.choices(("COMPLETED", "CANCELLED", "NO_SHOW"), (84, 11, 5))[0]
                changed = {"COMPLETED": start + timedelta(minutes=25), "CANCELLED": booked + (start - booked) * rnd.uniform(.2, .9), "NO_SHOW": start + timedelta(hours=2)}[status]
                n += 1
                key, iso = f"H{day:%y%m%d}{n:04d}", lambda x: x.astimezone(timezone.utc).isoformat(timespec="seconds")
                con.execute("INSERT INTO appointments(id,patient_id,doctor_id,start_at,appointment_type,reason,status,booked_via,booked_by,created_at,updated_at) VALUES(?,?,?,?,'followup','Follow-up',?,?,?,?,?)",
                            (f"APT-{key}", p["id"], doc["id"], start.isoformat(timespec="minutes"), status, rnd.choice(("desk", "desk", "website")), actor, iso(booked), iso(changed)))
                if status == "COMPLETED":
                    con.execute("INSERT INTO visits(id,patient_id,doctor_id,appointment_id,visit_type,reason,status,started_at,completed_at,registered_by,source,updated_at) VALUES(?,?,?,?,'Follow-up consultation','Follow-up','COMPLETED',?,?,?,?,?)",
                                (f"VIS-{key}", p["id"], doc["id"], f"APT-{key}", start.isoformat(timespec="minutes"), (start + timedelta(minutes=20)).isoformat(timespec="minutes"), actor, source, iso(changed)))
                    lines = [{"item": "Consultation", "amount": 800}] + ([{"item": "Dressing and medicines", "amount": rnd.choice((350, 600, 950))}] if rnd.random() < .4 else [])
                    total = sum(x["amount"] for x in lines)
                    con.execute("INSERT INTO invoices(id,patient_id,issued_on,lines_json,total_inr,paid_inr,source) VALUES(?,?,?,?,?,?,?)",
                                (f"INV-{key}", p["id"], day.isoformat(), json.dumps(lines), total, rnd.choices((total, 0, 500), (68, 20, 12))[0], source))
                    bills += 1
            day += timedelta(days=1)
        for t in tables:
            own.execute(f"ALTER TABLE asknone.{t} FORCE ROW LEVEL SECURITY")
    return {"appointments": n, "bills": bills}


def for_demo(db, owner_url, hospital_id, data, days=75):
    """The history of one hospital of the demo, before its first demo day. The example patient and those who write on that day keep their fixture record."""
    from asknone_hospital.tenancy.db import PgStore
    store = PgStore(db, hospital_id)
    until = store.now().astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    first, skip = until - timedelta(days=days), {data["patients"][0]["id"], *(m["patient"] for m in data["messages"]), *(t["patient"] for t in data["today"]), *(u["patient"] for u in data["upcoming"])}
    acting = {"receptionist", "nurse", "billing", "care_coordinator", "insurance", "doctor"}
    staff = {None: [(s["id"], s["name"]) for s in data["staff"] if s["template"] == "department_supervisor"]}
    for s in data["staff"]:
        for d in s["departments"] if s["template"] in acting else ():
            if d in store.hospital.teams:
                staff.setdefault(d, []).append((s["id"], s["name"]))
    rest = [p["id"] for p in data["patients"] if p["id"] not in skip] or [p["id"] for p in data["patients"][1:]]
    done = generate(lambda clock: PgStore(db, hospital_id, clock=clock) if clock else store, staff, rest, first, until)
    return {**done, **desk(owner_url, hospital_id, data, first, until, skip)}


def hour_of(at):
    return at.astimezone(IST).hour
