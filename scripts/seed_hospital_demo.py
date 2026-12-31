r"""Seeds the synthetic patient-management demo (ADR-024): MAA ENT Hospitals, and Sunrise ENT Clinic as the second, separate hospital.

    python scripts\seed_hospital_demo.py            needs ASKNONE_PG_OWNER_URL, ASKNONE_PG_APP_URL, ASKNONE_PG_CONTROL_URL (scripts\hospital_demo.py sets them)

Run it as often as you like. People, their access and their history are written once per database: a later run never gives back access that somebody
has removed, and never approves anything. "Today" (the queue and the appointments of the day)
is written once per calendar day: the first run on another day fills that day too and closes what the day before left open.
Everything comes from config/hospitals/<id>/demo_data.json. It refuses a hospital that is not marked synthetic, and any real-looking number.
"""
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402

HOSPITALS = ("maa-ent-hospitals", "sunrise-ent-clinic")
PLATFORM_ADMIN = ("platform-admin", "Platform Administrator (demo)")
# Hashes only. The public demo password that belongs to them is in DEMO_RUNBOOK.md; it opens synthetic demo accounts and nothing else.
PLATFORM_HASH = "$argon2id$v=19$m=19456,t=2,p=1$k2MO0fnsHy5fHme5kD7ltQ$I2/8vmW88JN7EPcVCZxgwxwBLj9M9sXXIWBO2S4A65g"
SOURCE = "demo fixture (synthetic)"
ACTOR = "demo seed"
TABLES = ("doctors", "doctor_profiles", "departments", "sites", "patients", "patient_profiles", "patient_placements", "care_team", "visits", "appointments", "clinical_entries",
          "prescriptions", "reports", "invoices", "deployment_meta", "memberships", "membership_roles", "roles", "staff_placements")


def fixture(hospital_id):
    data = json.loads((ROOT / "config" / "hospitals" / hospital_id / "demo_data.json").read_text(encoding="utf-8"))
    if data.get("synthetic") is not True or data.get("version") != 1:
        raise SystemExit(f"{hospital_id}: the fixture must say version 1 and synthetic: true")
    from asknone_hospital.auth.otp import is_fabricated_number
    for p in data["patients"]:
        if not is_fabricated_number(p["mobile"]):
            raise SystemExit(f"{p['id']}: only fictional numbers (+1 NXX 555-01XX) are allowed")
    return data


def _iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def create_hospital(db, hospital_id, now, clock_spec=None):
    from asknone_hospital import hospital_config as hc
    from asknone_hospital.tenancy import platform_admin
    cfg = hc.load(ROOT / "config" / "hospitals" / hospital_id / "manifest.json")
    with db.control() as c:
        row = c.execute("SELECT synthetic FROM asknone.tenants WHERE id=%s", (hospital_id,)).fetchone()
        if row is None:
            platform_admin.create_tenant(c, ACTOR, hospital_id, cfg.hospital_name, now, raw=cfg.raw, clock_spec=clock_spec)
            c.execute("UPDATE asknone.tenants SET status='ACTIVE', status_reason='synthetic demo', updated_at=%s WHERE id=%s", (now, hospital_id))
        elif not row["synthetic"]:
            raise SystemExit(f"{hospital_id} is not a synthetic hospital; nothing was changed")
    return cfg


def seed_people(db, owner_url, hospital_id, data, now):
    """Staff, doctors, patients and their history. As the owner role: the running service cannot write clinical entries, reports or bills."""
    from asknone_hospital.tenancy.desk import age_on
    from asknone_hospital.tenancy.sql import TenantConnection
    from scripts import backend_db
    users = {s["login"]: backend_db._user(db, s["login"], s["name"], now, []) for s in data["staff"]}
    from asknone_hospital import hospital_config as hc
    cfg = hc.load(ROOT / "config" / "hospitals" / hospital_id / "manifest.json")
    today = date.fromisoformat(now[:10])
    with psycopg.connect(owner_url, cursor_factory=psycopg.ClientCursor) as own:
        own.execute("SELECT set_config('app.tenant_id', %s, true)", (hospital_id,))
        for t in TABLES:                                  # the owner has no policy; the lock keeps everybody out until the commit
            own.execute(f"ALTER TABLE asknone.{t} NO FORCE ROW LEVEL SECURITY")
        con = TenantConnection(own, hospital_id)
        site = con.execute("SELECT id FROM sites ORDER BY id").fetchone()["id"]
        for name in data["departments"]:
            con.execute("INSERT OR IGNORE INTO departments(id,site_id,name) VALUES(?,?,?)", ("DEPT-" + "".join(c for c in name.upper() if c.isalnum())[:20], site, name))
        dept = {r["name"]: r["id"] for r in con.execute("SELECT id, name FROM departments").fetchall()}
        role = {r["template"]: r["id"] for r in con.execute("SELECT id, template FROM roles").fetchall()}
        for s in data["staff"]:
            con.execute("INSERT OR IGNORE INTO memberships(staff_id,user_id,display_name,status,created_by,created_at,updated_at) VALUES(?,?,?,'ACTIVE',?,?,?)",
                        (s["id"], users[s["login"]], s["name"], ACTOR, now, now))
            con.execute("INSERT OR IGNORE INTO membership_roles(staff_id,role_id,granted_by,granted_at) VALUES(?,?,?,?)", (s["id"], role[s["template"]], ACTOR, now))
            have = {r["department_id"] for r in con.execute("SELECT department_id FROM staff_placements WHERE staff_id=?", (s["id"],)).fetchall()}
            for d in s["departments"]:
                if dept[d] not in have:
                    con.execute("INSERT INTO staff_placements(staff_id,site_id,department_id) VALUES(?,?,?)", (s["id"], site, dept[d]))
        doctors = {d["id"]: d for d in data["doctors"]}
        for d in data["doctors"]:
            con.execute("INSERT OR IGNORE INTO doctors(id,name,specialty) VALUES(?,?,'ENT')", (d["id"], d["name"]))
            con.execute("INSERT OR IGNORE INTO doctor_profiles(doctor_id,staff_id,title,qualification,focus_json,about,languages,room,token_prefix,hours_json,slot_minutes,source) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (d["id"], d["staff_id"], d["title"], d["qualification"], json.dumps(d["focus"]), d["about"], d["languages"], d["room"],
                                                          d["token_prefix"], json.dumps(d["hours"]), d["slot_minutes"], SOURCE))
        for p in data["patients"]:
            pid, doc = p["id"], doctors[p["doctor"]]
            stage = 8 if len(p["visits"]) > 1 else 3
            con.execute("INSERT OR IGNORE INTO patients(id,name,age,language,hospital,specialty,stage,owner,updated_at) VALUES(?,?,?,'English',?,'ENT',?,?,?)",
                        (pid, p["name"], age_on(p["birth_date"], today), cfg.hospital_name, stage, cfg.stage_owners[stage], now))
            con.execute("INSERT OR IGNORE INTO patient_profiles(patient_id,uhid,title,sex,birth_date,mobile,city,state,blood_group,patient_type,doctor_id,registered_on,tags_json,source,"
                        "updated_by,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (pid, p["uhid"], p["title"], p["sex"], p["birth_date"], p["mobile"], p["city"], p["state"], p["blood_group"], p["patient_type"], p["doctor"], p["registered_on"],
                         json.dumps(p["tags"]), SOURCE, ACTOR, now))
            con.execute("INSERT OR IGNORE INTO patient_placements(patient_id,site_id,department_id,updated_by,updated_at) VALUES(?,?,?,?,?)", (pid, site, dept[doc["department"]], ACTOR, now))
            con.execute("INSERT OR IGNORE INTO care_team(patient_id,staff_id,relationship,added_by,added_at) VALUES(?,?,'primary consultant',?,?)", (pid, doc["staff_id"], ACTOR, now))
            for i, v in enumerate(p["visits"]):
                start = datetime.fromisoformat(f"{v['date']}T{v['time']}:00+05:30")
                at, end, appt = start.isoformat(timespec="minutes"), (start + timedelta(minutes=20)).isoformat(timespec="minutes"), None
                if v["date"] >= "2026-01-01":             # this year's visits were booked: they belong to the appointment history too
                    appt, kind = f"APT-{pid[3:]}-{i + 1:02d}", "new" if v["type"].startswith("New") else "followup"
                    con.execute("INSERT OR IGNORE INTO appointments(id,patient_id,doctor_id,start_at,appointment_type,reason,status,booked_via,booked_by,created_at,updated_at) "
                                "VALUES(?,?,?,?,?,?,'COMPLETED','desk',?,?,?)", (appt, pid, v["doctor"], at, kind, v["reason"], ACTOR, _iso(start - timedelta(days=5)), _iso(start)))
                con.execute("INSERT OR IGNORE INTO visits(id,patient_id,doctor_id,appointment_id,visit_type,reason,clinical_note,status,started_at,completed_at,registered_by,source,updated_at) "
                            "VALUES(?,?,?,?,?,?,?,'COMPLETED',?,?,?,?,?)", (f"VIS-{pid[3:]}-{i + 1:02d}", pid, v["doctor"], appt, v["type"], v["reason"], v["note"], at, end, ACTOR, SOURCE, _iso(start)))
            entries = [("condition", t, None, s, d) for t, d, s in p.get("conditions", [])] + [("allergy", a, None, "Recorded", p["registered_on"]) for a in p.get("allergies", [])]
            entries += [("alert", a, None, "Active", p["registered_on"]) for a in p.get("alerts", [])]
            entries += [("summary", "Clinical summary", p["summary"][0], "Recorded", p["summary"][1])] if p.get("summary") else []
            entries += [("investigation", t, x, "Recorded", d) for d, t, x in p.get("investigations", [])] + [("procedure", t, x, "Completed", d) for d, t, x in p.get("procedures", [])]
            entries += [("followup", p["followup"][1], None, "PLANNED", p["followup"][0])] if p.get("followup") else []
            for i, (kind, title, detail, status, on) in enumerate(entries):
                con.execute("INSERT OR IGNORE INTO clinical_entries(id,patient_id,kind,title,detail,status,on_date,doctor_id,source) VALUES(?,?,?,?,?,?,?,?,?)",
                            (f"CE-{pid[3:]}-{i + 1:02d}", pid, kind, title, detail, status, on, p["doctor"], SOURCE))
            for i, (medicine, dose, on) in enumerate(p.get("medicines", [])):
                con.execute("INSERT OR IGNORE INTO prescriptions(seed_key,patient_id,medicine,instructions,prescribed_by,prescribed_by_name,prescribed_at,status,source,source_ref) "
                            "VALUES(?,?,?,?,?,?,?,'ACTIVE','seed_demo',?)", (f"rx:{pid}:{i}", pid, medicine, dose, doc["staff_id"], doc["name"], f"{on}T10:00:00+05:30", SOURCE))
            for rid, on, title, category, status, body in p.get("reports", []):
                out = (doc["name"], f"{on}T18:00:00+05:30") if status == "RELEASED" else (None, None)
                con.execute("INSERT OR IGNORE INTO reports(id,patient_id,doctor_id,title,category,report_date,status,body,released_by,released_at,source) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                            (rid, pid, p["doctor"], title, category, on, status, body, *out, SOURCE))
            for bid, on, lines, paid in p.get("bills", []):
                con.execute("INSERT OR IGNORE INTO invoices(id,patient_id,issued_on,lines_json,total_inr,paid_inr,source) VALUES(?,?,?,?,?,?,?)",
                            (bid, pid, on, json.dumps(lines), sum(x["amount"] for x in lines), paid, SOURCE))
        con.execute("INSERT OR IGNORE INTO deployment_meta(key,value,updated_at) VALUES('patient_identity','profiles',?)", (now,))
        con.execute("INSERT OR IGNORE INTO deployment_meta(key,value,updated_at) VALUES('demo_patient',?,?)", (data["patients"][0]["id"], now))
        for t in TABLES:
            own.execute(f"ALTER TABLE asknone.{t} FORCE ROW LEVEL SECURITY")
    backend_db.record_access(owner_url, hospital_id, ACTOR, now, [s["id"] for s in data["staff"]])


def _once(con, key, now):
    """True the first time only."""
    return con.execute("INSERT OR IGNORE INTO deployment_meta(key,value,updated_at) VALUES(?,'done',?)", (key, now)).rowcount == 1


def seed_day(store, data, now=None):
    """Today's queue and the coming appointments, once per calendar day, through the same service functions the desk uses."""
    from asknone_hospital import agent
    from asknone_hospital.tenancy import bookings
    now = now or store.now()
    local = bookings.scheduling.to_local(now)
    day, stamp = local.date().isoformat(), _iso(now)
    doctors = {d["id"]: d for d in data["doctors"]}
    bookings.fill(store, now)
    with store.connect() as con:
        if not _once(con, f"demo_day:{day}", stamp):
            return False
        for v in con.execute("SELECT id, appointment_id FROM visits WHERE status IN ('REGISTERED','IN_CONSULTATION') AND started_at<?", (f"{day}T00:00",)).fetchall():
            con.execute("UPDATE visits SET status='CANCELLED', updated_at=? WHERE id=?", (stamp, v["id"]))        # left open when the last demo day ended
            con.execute("UPDATE queue_tokens SET status='CANCELLED', updated_by=?, updated_at=? WHERE visit_id=?", (ACTOR, stamp, v["id"]))
            if v["appointment_id"]:
                con.execute("UPDATE appointments SET status='CANCELLED', updated_at=? WHERE id=? AND status='ARRIVED'", (stamp, v["appointment_id"]))
        number = {}
        for i, t in enumerate(data["today"]):
            if not bookings.day_times(doctors[t["doctor"]]["hours"], doctors[t["doctor"]]["slot_minutes"], local.date()):
                continue                                  # this doctor has no clinic today: an empty queue is the truth
            at = max(local - timedelta(minutes=t["arrived_minutes_ago"]), local.replace(hour=0, minute=0))
            state = {"DONE": "COMPLETED", "IN_CONSULTATION": "IN_CONSULTATION"}.get(t["status"], "REGISTERED")
            vid, number[t["doctor"]] = f"VIS-{day.replace('-', '')}-{i + 1}", number.get(t["doctor"], 0) + 1
            con.execute("INSERT INTO visits(id,patient_id,doctor_id,visit_type,reason,status,started_at,completed_at,registered_by,source,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (vid, t["patient"], t["doctor"], "Follow-up consultation", t["reason"], state, at.isoformat(timespec="minutes"),
                         local.isoformat(timespec="minutes") if state == "COMPLETED" else None, ACTOR, SOURCE, stamp))
            con.execute("INSERT INTO queue_tokens(visit_id,doctor_id,day,number,status,updated_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                        (vid, t["doctor"], day, number[t["doctor"]], t["status"], ACTOR, _iso(at), stamp))
        talk = _once(con, "demo_messages", stamp)
    for i, u in enumerate(data["upcoming"]):
        if any(a["can_change"] for a in bookings.of_patient(store, u["patient"])):
            continue
        for ahead in range(u["days"], bookings.HORIZON_DAYS):
            free = bookings.free_slots(store, u["doctor"], (local.date() + timedelta(days=ahead)).isoformat(), lead=5)
            if free:
                bookings.book(store, free[(i * 2) % len(free)]["id"], u["patient"], u["type"], u["reason"], ACTOR, "desk")
                break
    for m in data["messages"] if talk else ():
        agent.handle_message(store, store.get_patient(m["patient"]), store.create_conversation(m["patient"]), m["text"])
    return True


def seed(db, owner_url, hospitals=HOSPITALS, clock_spec=None, history=False):
    """{hospital: {patients, new_day}}. `history`: also weeks of generated requests, appointments and bills for AskNone Intelligence, for NEW hospitals only (demo_history.py). `clock_spec` (ADR-016) puts NEW hospitals on a simulated time, e.g. to show a morning clinic in the evening."""
    from asknone_hospital.auth import settings
    from asknone_hospital.tenancy.db import PgStore
    from scripts import backend_db
    if settings.is_production():
        raise SystemExit("the synthetic demo is never loaded in production")
    backend_db.need_owner(owner_url)
    now, out = _iso(datetime.now(timezone.utc)), {}
    for h in hospitals:
        data = fixture(h)
        create_hospital(db, h, now, clock_spec)
        store = PgStore(db, h)
        if "demo_people" not in store.deployment_meta():
            seed_people(db, owner_url, h, data, now)
            if history:
                from scripts import demo_history
                with store.connect() as con:
                    if not _once(con, "demo_history", now):      # history cannot be written twice without counting everything twice
                        raise SystemExit("The first start was interrupted while the demo history was written. Start again with --fresh (or --at).")
                demo_history.for_demo(db, owner_url, h, data)
            with store.connect() as con:                  # last: a run that was interrupted is repeated, unless it had begun the history
                _once(con, "demo_people", now)
        fresh = seed_day(store, data)
        with store.connect(False) as con:
            out[h] = {"patients": con.execute("SELECT count(*) AS n FROM patients").fetchone()["n"], "new_day": fresh}
    with db.control() as c:
        known = c.execute("SELECT 1 FROM asknone.users WHERE login=%s", (PLATFORM_ADMIN[0],)).fetchone()
    if not known:
        backend_db.create_platform_admin(owner_url, *PLATFORM_ADMIN)
    with psycopg.connect(owner_url) as own:               # once: a password that somebody has replaced stays
        for login, hashed in [(PLATFORM_ADMIN[0], PLATFORM_HASH), *((s["login"], s["password_hash"]) for h in hospitals for s in fixture(h)["staff"])]:
            own.execute("INSERT INTO asknone.user_passwords(user_id,password_hash,set_by,set_at) SELECT id,%s,%s,%s FROM asknone.users WHERE login=%s ON CONFLICT DO NOTHING",
                        (hashed, ACTOR, now, login))
    return out


def main():
    os.environ["ASKNONE_USE_LLM"] = "0"
    from asknone_hospital.tenancy.db import Database
    db = Database.from_env()
    try:
        print(json.dumps(seed(db, os.environ.get("ASKNONE_PG_OWNER_URL") or ""), indent=1))
    finally:
        db.close()


if __name__ == "__main__":
    main()
