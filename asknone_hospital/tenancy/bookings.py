"""Doctors' slots and the appointment ledger of one hospital: the one place that books, moves or cancels for the desk and the website (ADR-024).

A slot is what can be booked. An appointment is one row of the ledger with a reference; a trigger on `slots` writes it (migration 0003), so the
chat assistant's own bookings are in it too. Availability comes from the hours the hospital recorded for a doctor, never from a guess.
"""
import json
from datetime import datetime, timedelta

from .. import scheduling
from .access import Conflict
from .scope import NotFound

HORIZON_DAYS = 14
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
TYPES = {"new": "New consultation", "followup": "Follow-up consultation", "opd": "Consultation"}
LIVE = ("BOOKED", "ARRIVED")


def today(store):
    return scheduling.to_local(store.now()).date()


def day_times(hours, minutes, day):
    """Start times (ISO, hospital local time) of one day: hours is {"mon": [["09:00", "13:00"], ...]}."""
    out = []
    for start, end in hours.get(DAYS[day.weekday()], []):
        at, stop = (datetime.fromisoformat(f"{day.isoformat()}T{t}").replace(tzinfo=scheduling.IST) for t in (start, end))
        while at + timedelta(minutes=minutes) <= stop:
            out.append(at.isoformat(timespec="minutes"))
            at += timedelta(minutes=minutes)
    return out


def fill(store, now=None):
    """Create the slots of doctors with recorded hours for the coming days. Idempotent; writes only when there is something new."""
    first = scheduling.to_local(now or store.now()).date()
    with store.connect(False) as con:
        doctors = con.execute("SELECT doctor_id, hours_json, slot_minutes FROM doctor_profiles ORDER BY doctor_id").fetchall()
    key = (first, tuple(tuple(d.values()) for d in doctors))
    filled = store.db.__dict__.setdefault("slots_filled", {})          # hospital -> what its slots were last filled for; per database
    if not doctors or filled.get(store.tenant_id) == key:
        return 0
    rows = [(d["doctor_id"], at, "free") for d in doctors for i in range(HORIZON_DAYS)
            for at in day_times(json.loads(d["hours_json"]), d["slot_minutes"], first + timedelta(days=i))]
    added = 0
    with store.connect() as con:
        for at in range(0, len(rows), 500):
            part = rows[at:at + 500]
            added += con.execute(f"INSERT OR IGNORE INTO slots(doctor_id,start_at,status) VALUES {','.join(['(?,?,?)'] * len(part))}", [v for r in part for v in r]).rowcount
    filled[store.tenant_id] = key
    return added


def doctors(store):
    with store.connect(False) as con:
        rows = con.execute("SELECT d.id, d.name, d.specialty, p.title, p.qualification, p.focus_json, p.about, p.languages, p.room, p.token_prefix, p.hours_json, p.staff_id "
                           "FROM doctors d JOIN doctor_profiles p ON p.doctor_id=d.id ORDER BY d.id").fetchall()
    return [{**{k: v for k, v in r.items() if not k.endswith("_json")}, "focus": json.loads(r["focus_json"]), "hours": json.loads(r["hours_json"])} for r in rows]


def _earliest(store, lead):
    return (scheduling.to_local(store.now()) + timedelta(minutes=lead)).isoformat(timespec="minutes")


def free_slots(store, doctor_id, day, lead=scheduling.LEAD_MINUTES):
    fill(store)
    day = datetime.fromisoformat(str(day)).date().isoformat()          # ValueError for anything that is not a date
    with store.connect(False) as con:
        return [dict(r) for r in con.execute("SELECT id, start_at FROM slots WHERE doctor_id=? AND status='free' AND start_at>=? AND start_at>? AND start_at<? ORDER BY start_at",
                                             (doctor_id, f"{day}T00:00", _earliest(store, lead), f"{day}T24:00")).fetchall()]


def free_days(store, doctor_id=None, lead=scheduling.LEAD_MINUTES):
    """{doctor: [{day, free}]} for the coming days; a day without a free slot is listed with 0, so a screen can say so."""
    fill(store)
    first = today(store)
    days = [(first + timedelta(days=i)).isoformat() for i in range(HORIZON_DAYS)]
    with store.connect(False) as con:
        rows = con.execute("SELECT s.doctor_id, substr(s.start_at,1,10) AS day, count(*) AS n FROM slots s JOIN doctor_profiles p ON p.doctor_id=s.doctor_id "
                           "WHERE s.status='free' AND s.start_at>? AND s.start_at<? GROUP BY s.doctor_id, substr(s.start_at,1,10)",
                           (_earliest(store, lead), f"{days[-1]}T24:00")).fetchall()
        known = [r["doctor_id"] for r in con.execute("SELECT doctor_id FROM doctor_profiles ORDER BY doctor_id").fetchall()]
    count = {(r["doctor_id"], r["day"]): r["n"] for r in rows}
    return {d: [{"day": x, "free": count.get((d, x), 0)} for x in days] for d in known if doctor_id in (None, d)}


# ---------------------------------------------------------------------------------------------------------------- the ledger
SELECT = ("SELECT a.*, d.name AS doctor, d.specialty, v.id AS visit_id, q.number AS token_number, q.status AS token_status, dp.token_prefix, dp.room "
          "FROM appointments a JOIN doctors d ON d.id=a.doctor_id LEFT JOIN doctor_profiles dp ON dp.doctor_id=a.doctor_id "
          "LEFT JOIN visits v ON v.appointment_id=a.id AND v.status<>'CANCELLED' LEFT JOIN queue_tokens q ON q.visit_id=v.id ")


def token_label(prefix, number):
    return f"{prefix}-{number:03d}" if number else None


def shape(store, r):
    """One appointment as every screen shows it."""
    return {"id": r["id"], "patient_id": r["patient_id"], "doctor_id": r["doctor_id"], "doctor": r["doctor"], "specialty": r["specialty"], "room": r["room"],
            "start_at": r["start_at"], "type": r["appointment_type"], "type_label": TYPES.get(r["appointment_type"], r["appointment_type"]), "reason": r["reason"],
            "status": r["status"], "via": r["booked_via"], "booked_by": r["booked_by"], "created_at": r["created_at"], "cancel_reason": r["cancel_reason"],
            "replaced_by": r["replaced_by"], "visit_id": r["visit_id"], "token": token_label(r["token_prefix"], r["token_number"]), "token_status": r["token_status"],
            "can_change": r["status"] == "BOOKED" and r["start_at"] > _earliest(store, 0)}


def get(store, con, appointment_id, patient_id=None):
    r = con.execute(SELECT + "WHERE a.id=?", (appointment_id,)).fetchone()
    if r is None or (patient_id and r["patient_id"] != patient_id):
        raise NotFound("no such appointment")
    return r


def of_patient(store, patient_id):
    """Upcoming first, then the most recent."""
    with store.connect(False) as con:
        rows = [shape(store, r) for r in con.execute(SELECT + "WHERE a.patient_id=? ORDER BY a.start_at DESC, a.id", (patient_id,)).fetchall()]
    now = today(store).isoformat()
    ahead = [a for a in rows if a["status"] in LIVE and a["start_at"] >= now]
    return sorted(ahead, key=lambda a: a["start_at"]) + [a for a in rows if a not in ahead]


def _take(store, con, slot_id, patient_id, kind, reason, actor, via, replacing=None):
    if kind not in TYPES:
        raise ValueError(f"type must be one of {', '.join(TYPES)}")
    reason = " ".join((reason or "").split())[:300] or None
    slot = con.execute("SELECT s.*, d.name AS doctor FROM slots s JOIN doctors d ON d.id=s.doctor_id WHERE s.id=?", (slot_id,)).fetchone()
    if slot is None:
        raise NotFound("no such time")
    if slot["start_at"] <= _earliest(store, 0):
        raise Conflict("that time has passed; choose another one")
    for r in con.execute("SELECT id, start_at FROM appointments WHERE patient_id=? AND doctor_id=? AND status IN ('BOOKED','ARRIVED')", (patient_id, slot["doctor_id"])).fetchall():
        if r["start_at"][:10] == slot["start_at"][:10] and r["id"] != replacing:
            raise Conflict(f"there is already an appointment with {slot['doctor']} on that day ({r['id']}); move that one instead")
    now = store._ts()
    if con.execute("UPDATE slots SET status='booked', patient_id=?, appointment_type=?, booked_at=? WHERE id=? AND status='free'", (patient_id, kind, now, slot_id)).rowcount != 1:
        raise Conflict("that time was just taken; choose another one")
    new = con.execute("SELECT id FROM appointments WHERE slot_id=? AND status='BOOKED'", (slot_id,)).fetchone()["id"]
    con.execute("UPDATE appointments SET reason=?, booked_via=?, booked_by=?, updated_at=? WHERE id=?", (reason, via, actor, now, new))
    return new, slot


def book(store, slot_id, patient_id, kind, reason, actor, via):
    with store.connect() as con:
        new, slot = _take(store, con, slot_id, patient_id, kind, reason, actor, via)
        store._audit(con, patient_id, None, None, actor, "appointment.booked", {"appointment": new, "doctor": slot["doctor"], "start_at": slot["start_at"], "type": kind, "via": via})
        return shape(store, get(store, con, new))


def _changeable(store, con, appointment_id, patient_id):
    old = get(store, con, appointment_id, patient_id)
    if old["status"] != "BOOKED":
        raise Conflict(f"this appointment is {old['status'].lower().replace('_', ' ')} and can no longer be changed")
    if old["start_at"] <= _earliest(store, 0):
        raise Conflict("this appointment has already started; please speak to the front desk")
    return old


def _free(store, con, old, status, **fields):
    con.execute("UPDATE slots SET status='free', patient_id=NULL, appointment_type=NULL, booked_at=NULL WHERE id=? AND patient_id=?", (old["slot_id"], old["patient_id"]))
    sets = {"status": status, "updated_at": store._ts(), **fields}
    con.execute(f"UPDATE appointments SET {','.join(f'{k}=?' for k in sets)} WHERE id=?", (*sets.values(), old["id"]))


def move(store, appointment_id, slot_id, actor, via, patient_id=None):
    """The new time and the end of the old one are one transaction: nobody is ever left with both, or with neither."""
    with store.connect() as con:
        old = _changeable(store, con, appointment_id, patient_id)
        if old["slot_id"] == slot_id:
            raise Conflict("the appointment already has this time")
        new, slot = _take(store, con, slot_id, old["patient_id"], old["appointment_type"], old["reason"], actor, via, replacing=old["id"])
        _free(store, con, old, "RESCHEDULED", replaced_by=new)
        store._audit(con, old["patient_id"], None, None, actor, "appointment.moved",
                     {"appointment": new, "replaces": old["id"], "doctor": slot["doctor"], "start_at": slot["start_at"], "was": old["start_at"], "via": via})
        return shape(store, get(store, con, new))


def cancel(store, appointment_id, reason, actor, via, patient_id=None):
    with store.connect() as con:
        old = _changeable(store, con, appointment_id, patient_id)
        _free(store, con, old, "CANCELLED", cancel_reason=" ".join((reason or "").split())[:300] or None)
        store._audit(con, old["patient_id"], None, None, actor, "appointment.cancelled", {"appointment": old["id"], "doctor": old["doctor"], "start_at": old["start_at"], "via": via})
        return shape(store, get(store, con, old["id"]))
