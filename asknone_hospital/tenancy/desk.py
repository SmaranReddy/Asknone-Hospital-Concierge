"""PatientDesk: what employees do at the patient desk of ONE hospital (ADR-024): look up, register, book, register visits, run the queue, see bills
and reports. Built on the signed-in TenantStaffScope; every method asks for its permission first and the hospital is always the session's.

Two ways to reach a patient, never mixed up:
- `patient.lookup` finds EVERY patient of the hospital, but shows identity, contact, appointments and visit dates only; together with
  `patient.view_financial` (billing) it also shows every patient's bills;
- clinical details need `clinical.view` AND a relationship or placement (TenantStaffScope._patient_allowed), exactly as before.
What is left out is named in `access`, so a screen can say "restricted" instead of looking empty.
"""
import json
import secrets
from datetime import date, timedelta

from ..auth.otp import is_fabricated_number
from ..auth.phone import InvalidPhone, normalise_phone
from ..hospital_config import CORE_HANDOFF_TYPES
from ..scheduling import to_local
from . import bookings, pdf
from .access import Conflict, _name, labels
from .scope import NotFound

MOVES = {   # queue: what may follow what
    "WAITING": ("CALLED", "SKIPPED", "CANCELLED"), "CALLED": ("IN_CONSULTATION", "WAITING", "SKIPPED", "CANCELLED"), "IN_CONSULTATION": ("DONE",),
    "SKIPPED": ("WAITING", "CANCELLED"), "DONE": (), "CANCELLED": ()}
NOTICES = ("appointment.booked", "appointment.moved", "appointment.cancelled", "visit.registered", "handoff.created", "report.released", "patient.registered")
BILL_REQUEST = "billing_explanation"
_SEES = "sees the patient in visit {}"
PLAIN_TYPES = {t.lower() for t in bookings.TYPES.values()}


def mask(mobile):
    return f"{mobile[:2]} ••• ••• ••{mobile[-2:]}" if mobile else None


def age_on(born, day):
    if not born:
        return None
    b = date.fromisoformat(born)
    return day.year - b.year - ((day.month, day.day) < (b.month, b.day))


def _local(store):
    return to_local(store.now()).isoformat(timespec="minutes")


def people(store, con, where="", args=(), order="p.name", limit=5000):
    rows = con.execute("SELECT p.id, p.name, p.age, p.specialty, f.uhid, f.title, f.sex, f.birth_date, f.mobile, f.city, f.state, f.registered_on, d.name AS doctor, "
                       "(SELECT max(v.started_at) FROM visits v WHERE v.patient_id=p.id AND v.status<>'CANCELLED') AS last_visit "
                       f"FROM patients p JOIN patient_profiles f ON f.patient_id=p.id LEFT JOIN doctors d ON d.id=f.doctor_id {where} ORDER BY {order} LIMIT {int(limit)}", args).fetchall()
    today = bookings.today(store)
    return [{"id": r["id"], "uhid": r["uhid"], "name": " ".join(filter(None, (r["title"], r["name"]))), "sex": r["sex"], "age": age_on(r["birth_date"], today) or r["age"],
             "birth_date": r["birth_date"], "mobile": mask(r["mobile"]), "city": ", ".join(filter(None, (r["city"], r["state"]))) or None, "specialty": r["specialty"],
             "doctor": r["doctor"], "registered_on": r["registered_on"], "last_visit": r["last_visit"] and r["last_visit"][:10]} for r in rows]


def report_rows(con, where="", args=()):
    return [dict(r) for r in con.execute("SELECT r.id, r.patient_id, r.title, r.category, r.report_date, r.status, r.released_by, r.released_at, r.source, r.doctor_id, d.name AS doctor "
                                         f"FROM reports r LEFT JOIN doctors d ON d.id=r.doctor_id {where} ORDER BY r.report_date DESC, r.id", args).fetchall()]


def document(store, title, patient, facts, body, source):
    site = store.hospital.website
    name = site["brand"]["name"] if site else store.hospital.hospital_name
    return pdf.render(title, [("Hospital", name), ("Patient", patient["name"]), ("UHID", patient["uhid"]), *facts], body,
                      f"Source: {source}. Printed from AskNone, which does not change, interpret or complete hospital records.", store.synthetic)


def report_pdf(store, r):
    with store.connect(False) as con:
        patient = people(store, con, "WHERE p.id=?", (r["patient_id"],))[0]
        doctor = con.execute("SELECT name FROM doctors WHERE id=?", (r["doctor_id"],)).fetchone() if r["doctor_id"] else None
    return f"{r['id']}.pdf", document(store, r["title"], patient, [("Date", r["report_date"]), ("Doctor", doctor and doctor["name"]), ("Released by", r["released_by"])], r["body"], r["source"])


class PatientDesk:
    def __init__(self, scope):
        self.scope, self.store = scope, scope._store

    # ------------------------------------------------------------------ who may do what
    def _any(self, *permissions):
        p = self.scope.principal
        if not any(p.can(x) for x in permissions):
            self.scope._deny(p, permissions[0])
        return p

    def _reach(self, p, patient_id):
        """The stored patient, if this person may at least see who it is."""
        patient = self.store.get_patient(patient_id) if isinstance(patient_id, str) else None
        if patient is None or not (p.can("patient.lookup") or self.scope._patient_allowed(p, patient_id)):
            self.scope._deny(p, "open this patient's record", patient_id)
        return patient

    def _sees(self, p):
        """Which rows of a hospital-wide list this person sees: a test on (patient, doctor)."""
        if p.can("patient.lookup"):
            return lambda _patient, _doctor: True
        reach, mine = (None if p.can("patient.view_all") else self.scope._reachable(p)), {d["id"] for d in bookings.doctors(self.store) if d["staff_id"] == p.staff_id}
        return lambda patient, doctor: reach is None or patient in reach or doctor in mine

    def _did(self, con, p, event, patient_id, **details):
        self.store._audit(con, patient_id, None, None, p.label, event, {"staff_id": p.staff_id, "session": p.session_ref, **details})

    def hospital(self):
        """The hospital's own look and public facts, its teams, and what this person may do here, in words. No patient."""
        from .patient_site import site
        p = self.scope.principal
        with self.store.connect(False) as con:
            words = labels(con, p.permissions)
        return {**site(self.store), "name": self.store.hospital.hospital_name, "teams": list(self.store.hospital.teams), "today": bookings.today(self.store).isoformat(),
                "access": [words[k] for k in sorted(p.permissions)],
                "own_requests": [t for t in CORE_HANDOFF_TYPES if self.store.hospital.team_for(t, 1) in p.teams]}

    # ------------------------------------------------------------------ look up
    def search(self, query="", limit=25):
        """By UHID, name or the digits of the mobile number. Without a query: the most recently seen patients."""
        p = self._any("patient.lookup", "patient.view_assigned", "patient.view_placed", "patient.view_all")
        q = " ".join((query or "").split())[:80]
        like = "%" + q.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        digits = "".join(c for c in q if c.isdigit())
        where, args = "", ()
        if q:
            where, args = "WHERE (lower(p.name) LIKE ? OR lower(f.uhid) LIKE ?", (like, like)
            if len(digits) >= 4 and len(digits) >= len(q.replace(" ", "").replace("+", "").replace("-", "")):
                where, args = where + " OR f.mobile LIKE ?", (*args, f"%{digits}%")
            where += ")"
        with self.store.connect(False) as con:
            rows = people(self.store, con, where, args, order="p.name" if q else "last_visit DESC NULLS LAST")
        if not p.can("patient.lookup") and not p.can("patient.view_all"):
            reach = self.scope._reachable(p)
            rows = [r for r in rows if r["id"] in reach]
        self.scope._audit_read(p, "staff.searched_patients" if q else "staff.listed_patients")
        return {"total": len(rows), "patients": rows[:limit]}

    def overview(self, patient_id):
        p = self.scope.principal
        self._reach(p, patient_id)
        full = self.scope._patient_allowed(p, patient_id)
        clinical = full and p.can("clinical.view")
        financial = p.can("patient.view_financial") and (full or p.can("patient.lookup"))
        reasons = clinical or p.can("appointments.manage") or p.can("visits.manage")      # why somebody comes: for the desk that books it, not for billing
        today = bookings.today(self.store)
        with self.store.connect(False) as con:
            who = people(self.store, con, "WHERE p.id=?", (patient_id,))
            if not who:
                raise NotFound("this patient has no registration details at this hospital")
            extra = con.execute("SELECT blood_group, patient_type, tags_json, doctor_id FROM patient_profiles WHERE patient_id=?", (patient_id,)).fetchone()
            visits = [self._visit(r, clinical, reasons) for r in con.execute(
                "SELECT v.*, d.name AS doctor, d.specialty, q.number, q.status AS token_status, dp.token_prefix FROM visits v JOIN doctors d ON d.id=v.doctor_id LEFT JOIN doctor_profiles dp "
                "ON dp.doctor_id=v.doctor_id LEFT JOIN queue_tokens q ON q.visit_id=v.id WHERE v.patient_id=? ORDER BY v.started_at DESC, v.id", (patient_id,)).fetchall()]
            entries = [dict(r) for r in con.execute("SELECT e.*, d.name AS doctor FROM clinical_entries e LEFT JOIN doctors d ON d.id=e.doctor_id WHERE e.patient_id=? "
                                                    "ORDER BY e.on_date DESC, e.id", (patient_id,)).fetchall()]
            medicines = [dict(r) for r in con.execute("SELECT id, medicine, instructions, prescribed_by_name, prescribed_at, status, stopped_at, source FROM prescriptions "
                                                      "WHERE patient_id=? ORDER BY status, id", (patient_id,)).fetchall()]
            reports = report_rows(con, "WHERE r.patient_id=?", (patient_id,))
            bills = self._bills(con, "WHERE i.patient_id=?", (patient_id,))
        seen = [v for v in visits if v["status"] != "CANCELLED"]
        done = [v for v in seen if v["status"] == "COMPLETED"]
        kind = {k: [e for e in entries if e["kind"] == k] for k in ("condition", "allergy", "alert", "summary", "investigation", "procedure", "followup")}
        planned = next(iter(sorted((e for e in kind["followup"] if e["status"] == "PLANNED"), key=lambda e: e["on_date"])), None)
        out = {"patient": who[0], "visits": visits, "appointments": [a if reasons else {**a, "reason": None, "cancel_reason": None} for a in bookings.of_patient(self.store, patient_id)],
               "glance": {"consultant": who[0]["doctor"], "consultant_id": extra["doctor_id"], "registered_on": who[0]["registered_on"], "total_visits": len(seen),
                          "last_visit": done[0]["started_at"][:10] if done else None},
               "followup": planned and {"on_date": planned["on_date"], "doctor": planned["doctor"], "doctor_id": planned["doctor_id"],
                                        "title": planned["title"] if clinical else "Follow-up review"},
               "access": {"clinical": clinical, "financial": financial, "why": None if clinical else "not_permitted" if not p.can("clinical.view") else "not_your_patient"},
               "requests": [{k: h[k] for k in ("id", "handoff_type", "status", "assigned_to", "priority", "created_at")}
                            for h in self.store.list_handoffs(patient_id=patient_id) if self.scope._visible(p, h)],
               "can": {"full": full, "book": p.can("appointments.manage"), "visit": p.can("visits.manage"), "request": p.can("handoff.create"),
                       "prescribe": full and p.can("prescriptions.write"), "release": full and p.can("content.review")}}
        if clinical:
            since = (today - timedelta(days=365)).isoformat()
            timeline = [{"on": v["started_at"][:10], "kind": "visit", "title": v["type"], "text": v["note"]} for v in done]
            told = {(t["on"], t["title"]) for t in timeline}          # an endoscopy done in a visit is one event, not two
            timeline += [{"on": e["on_date"], "kind": k, "title": e["title"], "text": e["detail"]} for k in ("investigation", "procedure") for e in kind[k] if (e["on_date"], e["title"]) not in told]
            out["glance"] |= {"blood_group": extra["blood_group"], "patient_type": extra["patient_type"]}
            out["patient"] = {**out["patient"], "tags": json.loads(extra["tags_json"])}
            out["clinical"] = {**kind, "medicines": medicines if p.can("prescriptions.read") else None, "reports": reports,
                               "timeline": sorted((t for t in timeline if t["on"] and t["on"] >= since), key=lambda t: t["on"], reverse=True)}
        if financial:
            out["bills"] = bills
        self.scope._audit_read(p, "staff.viewed_clinical_record" if clinical else "staff.viewed_patient", patient_id)
        return out

    @staticmethod
    def _visit(r, clinical, reasons):
        """Without clinical access a visit named after a procedure ("Nasal Endoscopy") is just a visit."""
        v = {"id": r["id"], "patient_id": r["patient_id"], "type": r["visit_type"] if clinical or r["visit_type"].lower() in PLAIN_TYPES else "Visit", "doctor": r["doctor"], "doctor_id": r["doctor_id"], "specialty": r["specialty"], "status": r["status"],
             "started_at": r["started_at"], "completed_at": r["completed_at"], "reason": r["reason"] if reasons else None, "appointment_id": r["appointment_id"],
             "token": bookings.token_label(r["token_prefix"], r["number"]), "token_status": r["token_status"], "source": r["source"]}
        return {**v, "note": r["clinical_note"]} if clinical else v

    # ------------------------------------------------------------------ registration
    def register(self, name, sex, birth_date, mobile, title=None, city=None, state=None, language="English", doctor_id=None):
        p = self.scope.require("patient.register")
        site = self.store.hospital.website
        if not site:
            raise Conflict("this hospital has not configured its patient desk")
        name, today = _name(name, "a name"), bookings.today(self.store)
        born = date.fromisoformat(birth_date)
        if not today - timedelta(days=130 * 366) < born <= today:
            raise ValueError("the date of birth must be a past date")
        try:
            mobile = normalise_phone(mobile)
        except InvalidPhone:
            raise ValueError("that is not a mobile number") from None
        if self.store.synthetic and not is_fabricated_number(mobile):
            raise ValueError("this is a synthetic hospital: use a fictional number (+1 NXX 555 01XX), never a real person's")
        with self.store.connect() as con:                 # one transaction: a patient without registration details never exists
            other = con.execute("SELECT uhid FROM patient_profiles WHERE mobile=?", (mobile,)).fetchone()
            if other:
                raise Conflict(f"this mobile number already belongs to {other['uhid']}")
            if doctor_id and not con.execute("SELECT 1 FROM doctors WHERE id=?", (doctor_id,)).fetchone():
                raise NotFound("no such doctor")
            offered = {r["specialty"] for r in con.execute("SELECT id, specialty FROM doctors").fetchall() if doctor_id in (None, "", r["id"])}
            made = self.scope.register_patient(name, age_on(birth_date, today), language, specialty=offered.pop() if len(offered) == 1 else None)
            prefix = site["uhid_prefix"]
            last = max([int(r["uhid"][len(prefix):]) for r in con.execute("SELECT uhid FROM patient_profiles").fetchall()
                        if r["uhid"].startswith(prefix) and r["uhid"][len(prefix):].isdigit()], default=0)
            uhid = f"{prefix}{last + 1:07d}"
            con.execute("INSERT INTO patient_profiles(patient_id,uhid,title,sex,birth_date,mobile,city,state,doctor_id,registered_on,source,updated_by,updated_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (made["id"], uhid, title or None, sex, birth_date, mobile, city or None, state or None, doctor_id or None,
                                                            today.isoformat(), "front desk", p.staff_id, self.store._ts()))
        return self.overview(made["id"])

    # ------------------------------------------------------------------ appointments
    def doctors(self):
        self.scope.principal
        return bookings.doctors(self.store)

    def availability(self, doctor_id=None):
        self._any("appointments.manage", "visits.manage", "patient.lookup")
        return bookings.free_days(self.store, doctor_id, lead=0)

    def slots(self, doctor_id, day):
        self._any("appointments.manage", "visits.manage", "patient.lookup")
        return bookings.free_slots(self.store, doctor_id, day, lead=0)

    def appointments(self, first=None, last=None, doctor_id=None, status=None):
        p = self._any("appointments.manage", "visits.manage")
        first = date.fromisoformat(first) if first else bookings.today(self.store)
        last = date.fromisoformat(last) if last else first
        if not first <= last <= first + timedelta(days=92):
            raise ValueError("choose at most three months")
        where, args = "WHERE a.start_at>=? AND a.start_at<?", [f"{first}T00:00", f"{last}T24:00"]
        if doctor_id:
            where, args = where + " AND a.doctor_id=?", [*args, doctor_id]
        if status:
            where, args = where + " AND a.status=?", [*args, status]
        sees = self._sees(p)
        with self.store.connect(False) as con:
            rows = [bookings.shape(self.store, r) for r in con.execute(bookings.SELECT + where + " ORDER BY a.start_at, a.id", tuple(args)).fetchall()]
            names = {x["id"]: x for x in people(self.store, con)}
        self.scope._audit_read(p, "staff.viewed_appointments")
        opens = self._opens(p)
        return [{**a, "patient": self._brief(names.get(a["patient_id"]), opens)} for a in rows if sees(a["patient_id"], a["doctor_id"])]

    @staticmethod
    def _brief(x, opens=None):
        """`opens` false: a doctor sees who is booked, but the record opens only when the front desk registers the visit."""
        return x and {**{k: x[k] for k in ("id", "uhid", "name", "age", "sex")}, "opens": opens is None or x["id"] in opens}

    def _opens(self, p):
        """The patients whose page this person may open; None: every one."""
        return None if p.can("patient.lookup") or p.can("patient.view_all") else self.scope._reachable(p)

    def book(self, patient_id, slot_id, kind="followup", reason=""):
        p = self.scope.require("appointments.manage")
        self._reach(p, patient_id)
        return bookings.book(self.store, slot_id, patient_id, kind, reason, p.label, "desk")

    def _appointment(self, p, appointment_id):
        with self.store.connect(False) as con:
            a = bookings.get(self.store, con, appointment_id)
        if not self._sees(p)(a["patient_id"], a["doctor_id"]):
            self.scope._deny(p, "change this appointment", a["patient_id"])
        return a

    def move(self, appointment_id, slot_id):
        p = self.scope.require("appointments.manage")
        self._appointment(p, appointment_id)
        return bookings.move(self.store, appointment_id, slot_id, p.label, "desk")

    def cancel(self, appointment_id, reason):
        p = self.scope.require("appointments.manage")
        self._appointment(p, appointment_id)
        return bookings.cancel(self.store, appointment_id, _name(reason, "a reason", 300), p.label, "desk")

    def no_show(self, appointment_id):
        p = self.scope.require("appointments.manage")
        a = self._appointment(p, appointment_id)
        if a["status"] != "BOOKED" or a["start_at"] > bookings._earliest(self.store, 0):
            raise Conflict("only a booked appointment whose time has passed can be marked as missed")
        with self.store.connect() as con:
            if con.execute("UPDATE appointments SET status='NO_SHOW', updated_at=? WHERE id=? AND status='BOOKED'", (self.store._ts(), appointment_id)).rowcount != 1:
                raise Conflict("this appointment has just been changed by somebody else")
            self._did(con, p, "appointment.no_show", a["patient_id"], appointment=appointment_id)
            return bookings.shape(self.store, bookings.get(self.store, con, appointment_id))

    # ------------------------------------------------------------------ visits and the queue
    def register_visit(self, patient_id, doctor_id=None, visit_type="followup", reason="", appointment_id=None):
        """The patient is here: a visit, a queue token and, from now on, access for the doctor they came to see."""
        p = self.scope.require("visits.manage")
        patient = self._reach(p, patient_id)
        if visit_type not in bookings.TYPES:
            raise ValueError("unknown visit type")
        now, day = self.store._ts(), bookings.today(self.store).isoformat()
        with self.store.connect() as con:
            if appointment_id:
                a = bookings.get(self.store, con, appointment_id, patient_id)
                if a["status"] != "BOOKED" or a["start_at"][:10] != day:
                    raise Conflict("only a booked appointment of today can be registered as a visit")
                doctor_id, visit_type = a["doctor_id"], a["appointment_type"]
            doctor = con.execute("SELECT d.id, d.name, p.staff_id FROM doctors d JOIN doctor_profiles p ON p.doctor_id=d.id WHERE d.id=?", (doctor_id or "",)).fetchone()
            if not doctor:
                raise NotFound("choose a doctor of this hospital")
            if not appointment_id:                        # somebody with an appointment today who is registered as a walk-in still used it
                a = con.execute("SELECT id FROM appointments WHERE patient_id=? AND doctor_id=? AND status='BOOKED' AND start_at>=? AND start_at<?",
                                (patient_id, doctor_id, f"{day}T00:00", f"{day}T24:00")).fetchone()
                appointment_id = a and a["id"]
            if con.execute("SELECT 1 FROM visits WHERE patient_id=? AND doctor_id=? AND status IN ('REGISTERED','IN_CONSULTATION')", (patient_id, doctor_id)).fetchone():
                raise Conflict(f"this patient is already registered with {doctor['name']} and has not been seen yet")
            vid = "VIS-" + secrets.token_hex(4).upper()
            con.execute("INSERT INTO visits(id,patient_id,doctor_id,appointment_id,visit_type,reason,status,started_at,registered_by,source,updated_at) VALUES(?,?,?,?,?,?,'REGISTERED',?,?,?,?)",
                        (vid, patient_id, doctor_id, appointment_id, bookings.TYPES[visit_type], " ".join((reason or "").split())[:300] or None, _local(self.store), p.label, "front desk", now))
            if appointment_id:
                con.execute("UPDATE appointments SET status='ARRIVED', updated_at=? WHERE id=?", (now, appointment_id))
            number = (con.execute("SELECT max(number) AS n FROM queue_tokens WHERE day=? AND doctor_id=?", (day, doctor_id)).fetchone()["n"] or 0) + 1
            con.execute("INSERT INTO queue_tokens(visit_id,doctor_id,day,number,updated_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?)", (vid, doctor_id, day, number, p.staff_id, now, now))
            if doctor["staff_id"] and doctor["staff_id"] != p.staff_id:      # nobody opens a patient's record to themselves
                con.execute("INSERT OR IGNORE INTO care_team(patient_id,staff_id,relationship,added_by,added_at) VALUES(?,?,?,?,?)",
                            (patient_id, doctor["staff_id"], _SEES.format(vid), p.staff_id, now))
            if patient["stage"] < 3:
                self.store.update_patient(patient_id, stage=3)
            self._did(con, p, "visit.registered", patient_id, visit=vid, doctor=doctor["name"], appointment=appointment_id, number=number)
        return next(t for t in self.queue()["tokens"] if t["visit_id"] == vid)

    def queue(self, day=None):
        p = self.scope.require("visits.manage")
        day = date.fromisoformat(day).isoformat() if day else bookings.today(self.store).isoformat()
        sees = self._sees(p)
        with self.store.connect(False) as con:
            rows = con.execute("SELECT q.*, v.patient_id, v.visit_type, v.reason, v.started_at, v.status AS visit_status, d.name AS doctor, dp.token_prefix, dp.room "
                               "FROM queue_tokens q JOIN visits v ON v.id=q.visit_id JOIN doctors d ON d.id=q.doctor_id JOIN doctor_profiles dp ON dp.doctor_id=q.doctor_id "
                               "WHERE q.day=? ORDER BY q.doctor_id, q.number", (day,)).fetchall()
            names = {x["id"]: x for x in people(self.store, con)}
        self.scope._audit_read(p, "staff.viewed_queue")
        opens = self._opens(p)
        return {"day": day, "tokens": [
            {"id": r["id"], "token": bookings.token_label(r["token_prefix"], r["number"]), "status": r["status"], "next": MOVES[r["status"]] if day == bookings.today(self.store).isoformat() else (),
             "visit_id": r["visit_id"], "type": r["visit_type"], "reason": r["reason"], "arrived_at": r["started_at"], "updated_at": r["updated_at"], "doctor": r["doctor"],
             "doctor_id": r["doctor_id"], "room": r["room"], "patient": self._brief(names.get(r["patient_id"]), opens)} for r in rows if sees(r["patient_id"], r["doctor_id"])]}

    def set_token(self, token_id, status):
        p = self.scope.require("visits.manage")
        now, find = self.store._ts(), "SELECT q.*, v.patient_id, v.appointment_id FROM queue_tokens q JOIN visits v ON v.id=q.visit_id WHERE q.id=?"
        with self.store.connect(False) as con:
            t = con.execute(find, (token_id,)).fetchone()
        if not t:
            raise NotFound("no such token")
        if not self._sees(p)(t["patient_id"], t["doctor_id"]):
            self.scope._deny(p, "change this token", t["patient_id"])
        with self.store.connect() as con:
            t = con.execute(find, (token_id,)).fetchone()     # again under the write lock: a colleague may have been faster
            if t["day"] != bookings.today(self.store).isoformat():
                raise Conflict("only today's queue can be changed")
            if status not in MOVES[t["status"]]:
                raise Conflict(f"a token that is {t['status'].lower().replace('_', ' ')} cannot become {status.lower().replace('_', ' ')}")
            con.execute("UPDATE queue_tokens SET status=?, updated_by=?, updated_at=? WHERE id=?", (status, p.staff_id, now, token_id))
            visit = {"IN_CONSULTATION": "IN_CONSULTATION", "DONE": "COMPLETED", "CANCELLED": "CANCELLED"}.get(status)
            if visit:
                con.execute("UPDATE visits SET status=?, completed_at=?, updated_at=? WHERE id=?", (visit, _local(self.store) if visit == "COMPLETED" else None, now, t["visit_id"]))
            if visit == "CANCELLED":                      # registered by mistake, or left: the access this visit gave ends with it
                con.execute("DELETE FROM care_team WHERE patient_id=? AND relationship=?", (t["patient_id"], _SEES.format(t["visit_id"])))
            if visit in ("COMPLETED", "CANCELLED") and t["appointment_id"]:
                con.execute("UPDATE appointments SET status=?, updated_at=? WHERE id=? AND status='ARRIVED'", (visit, now, t["appointment_id"]))
            self._did(con, p, "queue.updated", t["patient_id"], token=token_id, status=status, visit=t["visit_id"])
        return self.queue()

    # ------------------------------------------------------------------ bills: the hospital's figures, read-only
    @staticmethod
    def _bills(con, where="", args=()):
        rows = con.execute(f"SELECT i.* FROM invoices i {where} ORDER BY i.issued_on DESC, i.id", args).fetchall()
        return [{"id": r["id"], "patient_id": r["patient_id"], "visit_id": r["visit_id"], "issued_on": r["issued_on"], "lines": json.loads(r["lines_json"]), "total": r["total_inr"],
                 "paid": r["paid_inr"], "due": r["total_inr"] - r["paid_inr"], "source": r["source"],
                 "status": "PAID" if r["paid_inr"] == r["total_inr"] else "PART PAID" if r["paid_inr"] else "DUE"} for r in rows]

    def bills(self):
        p = self.scope.require("patient.view_financial")
        sees = self._sees(p)
        with self.store.connect(False) as con:
            names = {x["id"]: x for x in people(self.store, con)}
            rows = [{**b, "patient": self._brief(names.get(b["patient_id"]))} for b in self._bills(con) if sees(b["patient_id"], None)]
        self.scope._audit_read(p, "staff.viewed_bills")
        return rows

    def bill_file(self, invoice_id):
        b = next((b for b in self.bills() if b["id"] == invoice_id), None)
        if not b:
            raise NotFound("no such bill")
        self.scope._audit_read(self.scope.principal, "staff.viewed_bill", b["patient_id"])
        lines = "\n".join(f"{x['item']}: Rs {x['amount']:,}" for x in b["lines"])
        return f"{b['id']}.pdf", document(self.store, f"Bill {b['id']}", b["patient"], [("Issued on", b["issued_on"]), ("Status", b["status"].title())],
                                          f"{lines}\n\nTotal: Rs {b['total']:,}\nPaid: Rs {b['paid']:,}\nTo pay: Rs {b['due']:,}", b["source"])

    # ------------------------------------------------------------------ requests raised at the desk
    def request(self, patient_id, handoff_type, note):
        """Give a question or a problem to the team that owns it. Raising it gives no access to anything: a request opens the patient's
        conversation to its team, so nobody raises one that would open a patient to themselves."""
        p = self.scope.require("handoff.create")
        patient = self._reach(p, patient_id)
        if not self.scope._patient_allowed(p, patient_id) and handoff_type in CORE_HANDOFF_TYPES and (
                self.store.hospital.team_for(handoff_type, patient["stage"]) in p.teams or (p.can("handoff.view_all") and p.can("clinical.view"))):
            raise Conflict("this request would open the patient's conversation to you. Somebody outside your team, or the family in the chat, has to raise it")
        h, created = self.scope.create_request(patient_id, handoff_type, note, reached=True)
        return {"id": h["id"], "team": h["assigned_to"], "status": h["status"], "created": created}

    # ------------------------------------------------------------------ reports
    def reports(self):
        p = self.scope.require("clinical.view")
        with self.store.connect(False) as con:
            names = {x["id"]: x for x in people(self.store, con)}
            rows = report_rows(con)
        reach = None if p.can("patient.view_all") else self.scope._reachable(p)
        self.scope._audit_read(p, "staff.viewed_reports")
        return [{**r, "patient": self._brief(names.get(r["patient_id"]))} for r in rows if reach is None or r["patient_id"] in reach]

    def _report(self, p, report_id):
        with self.store.connect(False) as con:
            r = con.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
        if not r or not self.scope._patient_allowed(p, r["patient_id"]):
            self.scope._deny(p, "open this report", report_id)
        return r

    def report_file(self, report_id):
        p = self.scope.require("clinical.view")
        r = self._report(p, report_id)
        if r["body"] is None:
            raise Conflict("this report is not ready: no document exists yet")
        self.scope._audit_read(p, "staff.viewed_report", r["patient_id"])
        return report_pdf(self.store, r)

    def release_report(self, report_id):
        """A doctor makes a finished report visible to the patient (CLAUDE.md, boundary 4). Once, and never automatically."""
        p = self.scope.require("content.review")
        r = self._report(p, report_id)
        if r["status"] != "AWAITING_RELEASE":
            raise Conflict("only a finished report that is not released yet can be released")
        with self.store.connect() as con:
            if con.execute("UPDATE reports SET status='RELEASED', released_by=?, released_at=? WHERE id=? AND status='AWAITING_RELEASE'", (p.display_name, self.store._ts(), report_id)).rowcount != 1:
                raise Conflict("a colleague has just released this report")
            self._did(con, p, "report.released", r["patient_id"], report=report_id)
        return {"ok": True}

    # ------------------------------------------------------------------ activity and notifications
    def activity(self, days=14):
        """Front-desk counts: no patient, no clinical detail."""
        self._any("ops.view", "visits.manage")
        first = bookings.today(self.store) - timedelta(days=days - 1)
        with self.store.connect(False) as con:
            booked = con.execute("SELECT substr(a.start_at,1,10) AS day, a.status, count(*) AS n FROM appointments a WHERE a.start_at>=? AND a.start_at<? GROUP BY substr(a.start_at,1,10), a.status",
                                 (f"{first}T00:00", f"{first + timedelta(days=days - 1)}T24:00")).fetchall()
            visits = con.execute("SELECT substr(v.started_at,1,10) AS day, d.name AS doctor, count(*) AS n FROM visits v JOIN doctors d ON d.id=v.doctor_id WHERE v.started_at>=? AND "
                                 "v.status<>'CANCELLED' GROUP BY substr(v.started_at,1,10), d.name", (f"{first}T00:00",)).fetchall()
            via = con.execute("SELECT booked_via, count(*) AS n FROM appointments WHERE start_at>=? GROUP BY booked_via ORDER BY booked_via", (f"{first}T00:00",)).fetchall()
        every = [(first + timedelta(days=i)).isoformat() for i in range(days)]
        doctors = sorted({r["doctor"] for r in visits})
        return {"days": [{"day": d, "visits": sum(r["n"] for r in visits if r["day"] == d), "appointments": sum(r["n"] for r in booked if r["day"] == d and r["status"] not in ("CANCELLED", "RESCHEDULED")),
                          "cancelled": sum(r["n"] for r in booked if r["day"] == d and r["status"] == "CANCELLED"), "missed": sum(r["n"] for r in booked if r["day"] == d and r["status"] == "NO_SHOW")} for d in every],
                "doctors": [{"doctor": d, "visits": sum(r["n"] for r in visits if r["doctor"] == d)} for d in doctors], "booked_via": [{"via": r["booked_via"], "appointments": r["n"]} for r in via]}

    def notifications(self, limit=20):
        """What others did that this person may know about. Read from the audit log, so nothing here can be invented."""
        p = self.scope.principal
        marks = ",".join("?" * len(NOTICES))
        with self.store.connect(False) as con:
            events = con.execute(f"SELECT * FROM audit_events WHERE event_type IN ({marks}) ORDER BY id DESC LIMIT 80", NOTICES).fetchall()
            seen = con.execute("SELECT seen_id FROM notification_reads WHERE staff_id=?", (p.staff_id,)).fetchone()
            names = {x["id"]: x["name"] for x in people(self.store, con)}
        sees, desk, out = self._sees(p), p.can("appointments.manage") or p.can("visits.manage"), []
        mine = {d["name"]: d["id"] for d in bookings.doctors(self.store)}
        for e in events:
            d, kind, who = json.loads(e["details"]), e["event_type"], names.get(e["patient_id"], "A patient")
            if e["actor"] == p.label or len(out) >= limit:
                continue
            if kind == "handoff.created":
                h = self.store.get_handoff(e["handoff_id"])
                if not h or not self.scope._visible(p, h):
                    continue
                text, link = f"New request for {h['assigned_to']}: {who}", f"requests/{h['id']}"
            elif kind == "report.released":
                if not (p.can("clinical.view") and self.scope._patient_allowed(p, e["patient_id"])):
                    continue
                text, link = f"Report released: {who}", f"patients/{e['patient_id']}/documents"
            else:
                if not desk or not sees(e["patient_id"], mine.get(d.get("doctor"))):
                    continue
                words = {"appointment.booked": "Appointment booked", "appointment.moved": "Appointment moved", "appointment.cancelled": "Appointment cancelled",
                         "visit.registered": "Visit registered", "patient.registered": "New patient registered"}[kind]
                text, link = f"{words}: {who}" + (f", {d['doctor'].replace(' (demo)', '')}" if d.get("doctor") else ""), f"patients/{e['patient_id']}"
            out.append({"id": e["id"], "text": text, "at": e["created_at"], "by": e["actor"].split(" [")[0], "link": link, "start_at": d.get("start_at"),
                        "unread": e["id"] > (seen["seen_id"] if seen else 0)})
        return {"unread": sum(n["unread"] for n in out), "items": out}

    def notifications_seen(self, last_id):
        p = self.scope.principal
        with self.store.connect() as con:
            con.execute("INSERT OR REPLACE INTO notification_reads(staff_id,seen_id,updated_at) VALUES(?,?,?)", (p.staff_id, int(last_id), self.store._ts()))
        return {"ok": True}
