"""Prepare a SCRATCH AskNone database for one synthetic hospital (ADR-015): manifest, staff, roster, governed patient records.

    env = prepare("hospital-b-advanced", db_path, source_path)

What it does, only through the app's own interfaces plus the roster table a rostering feed would fill:
- opens a `Store` bound to the hospital's manifest (tenant binding: one database per hospital);
- sets the patient record's hospital label to the manifest's name, and CLEARS the demo values of every port-backed field in
  AskNone's own record: in these hospitals AskNone is not the source, so staff screens (which show the raw record, G13) must not
  show demo values the ports would not provide;
- syncs the hospital's fabricated "(demo)" staff directory (staff runtime, demo mode) and loads the generated roster shifts
  (source 'synthetic_roster');
- points the synthetic adapters at `source_path` by setting ASKNONE_SYNTHETIC_SOURCE_DB in os.environ (callers that must not
  leak it wrap the call in mock.patch.dict, as the tests do).

It refuses the default demo database: a scratch path is required.
"""
import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import date, timezone
from pathlib import Path

from asknone_hospital import ports, public_demo, roster
from asknone_hospital.auth import delegations
from asknone_hospital.seed import PREP_ITEMS
from asknone_hospital.staff import runtime as staff_runtime
from asknone_hospital.staff.scope import StaffScope
from asknone_hospital.storage import Store

from . import build, curate, operational

DEMO_DB = Path(__file__).resolve().parent.parent / "data" / "asknone_demo.db"      # never prepared (CLAUDE.md section 6)
PORT_COLUMNS = sorted({c for s in ports.DOMAIN_FIELDS.values() for c in s["columns"]})
PORT_FACTS = sorted({k for s in ports.DOMAIN_FIELDS.values() for k in s["facts"]})


@dataclass
class Environment:
    hospital_id: str
    store: Store
    staff_auth: object
    source_path: Path
    directory: dict
    shifts: list

    @property
    def hospital(self):
        return self.store.hospital

    def staff(self, staff_id: str) -> StaffScope:
        """A real staff session (StaffScope enforces role, team and ownership exactly as in the app)."""
        return StaffScope(self.staff_auth, self.store, self.staff_auth._issue_session(staff_id))

    def member(self, team: str, role: str = None, index: int = 0) -> str:
        ids = [s["staff_id"] for s in self.directory["staff"] if team in s["teams"] and (role is None or role in s["roles"])]
        return ids[index]

    def writer(self):
        return build.SourceWriter(self.source_path)


def prepare(hospital_id: str, db_path, source_path, shifts=None) -> Environment:
    db_path, source_path = Path(db_path), Path(source_path)
    if db_path.resolve() == DEMO_DB.resolve():
        raise ValueError("refusing to prepare the default demo database; use a scratch ASKNONE_DB_PATH")
    if not source_path.is_file():
        raise FileNotFoundError(f"synthetic source not built: {source_path}")
    os.environ[ports.synthetic_source.SOURCE_ENV] = str(source_path.resolve())
    cfg = build.manifest_for(hospital_id)
    hosted = hospital_id in build.manifests.HOSTED
    if hosted:
        if db_path.exists():
            raise ValueError("the hosted demo's database is always built from nothing")
        _claim(db_path, public_demo.patient_source(source_path))
    store = Store(str(db_path), hospital=cfg)
    if hosted:
        _register(store, source_path)
    for p in store.list_patients():
        store.update_patient(p["id"], hospital=cfg.hospital_name, **{c: None for c in PORT_COLUMNS})
        for k in PORT_FACTS:
            if k in (p.get("facts") or {}):
                store.set_fact(p["id"], k, None)
    if hosted:
        _attendant(store)
    auth, err = staff_runtime.build(store, env={**os.environ, "ASKNONE_STAFF_AUTH": "demo", "ASKNONE_DEMO_OTP_CONSOLE": "0",
                                                "ASKNONE_STAFF_DIRECTORY": ""})
    if auth is None:
        raise RuntimeError(f"staff sign-in unavailable: {err}")
    directory = json.loads((Path(build.manifests.path_for(hospital_id)).with_name("staff_directory.json")).read_text(encoding="utf-8"))
    shifts = operational.roster(hospital_id, directory) if shifts is None else shifts
    with store.connect() as con:
        roster.ensure_schema(con)
        con.execute("DELETE FROM roster_shifts WHERE hospital_id=? AND source='synthetic_roster'", (hospital_id,))
        for s in shifts:
            con.execute("""INSERT INTO roster_shifts(hospital_id,staff_id,team,starts_at,ends_at,role,source,created_by,created_at)
                VALUES(?,?,?,?,?,?,?,?,?)""", (hospital_id, s["staff_id"], s["team"], s["starts_at"], s["ends_at"], s["role"],
                                               "synthetic_roster", "synthetic_env", operational.AS_OF.isoformat()))
    return Environment(hospital_id, store, auth, source_path, directory, shifts)


# ---------------------------------------------------------------------------------------------------------------- Synthea-backed patients (ADR-021)
STORY = {   # stage -> (next update, note). Coordination only: nothing here says anything about the patient's health.
    1: (None, "New enquiry; no appointment has been booked yet."),
    2: ("Pre-visit checklist reminder due the day before the visit", "The family is getting ready for the visit."),
    3: ("OPD queue update due by 11:45 AM", "At the OPD today; the family needs a clear queue update."),
    4: ("Financial counsellor meeting booked", "The doctor has explained the plan; the family is reviewing cost and cover."),
    5: ("Insurance desk update due by 12:30 PM", "Planned admission: pre-authorisation and bed are being tracked."),
    6: ("Ward-family update due by 6:00 PM", "Admitted. Family updates and the running bill are being followed."),
    7: ("Discharge coordinator update due by 4:00 PM", "Discharge preparation: summary approval, final bill, pharmacy and transport are being coordinated."),
    8: ("Recovery check-in scheduled", "Discharged. The care navigator tracks the follow-up check-ins."),
}
RELATIVES = ("Lan", "Sheila", "Mona", "Carla", "Peter", "Hector", "Joanne", "Rose", "Lucia", "Ernst", "Mateo", "Nora", "Judy", "Clara", "Neil", "Anita",
             "Gwen", "Doris", "Leon", "Fred")
ATTENDANT = {"patient_id": "PT-1003", "phone": "+12025550111", "relationship": "spouse"}      # scenario A: a verified family member, own number
DR = "Dr. Demo (synthetic)"
CONTENT = (
    ("PT-1003", "family_update", "APPROVED", "doctor_note", DR, DR,
     "[Synthetic demo update] The morning ward round is complete. The treating team will update the family again by 6:00 PM."),
    ("PT-1007", "plan_summary", "APPROVED", "ai_draft", "AskNone draft", DR,
     "[Synthetic demo summary, approved by the treating doctor] The doctor has explained the recommended plan to you. Please use the counselling "
     "meeting to ask about risks, alternatives and timing. Consent is taken by the doctor only."),
    ("PT-1004", "discharge_instructions", "APPROVED", "doctor_note", DR, DR,
     "[Synthetic demo content, approved by the treating doctor] Follow the instructions written on your signed discharge summary. "
     "Contact the care navigator for any question."),
    ("PT-1008", "discharge_summary", "DRAFT", "ai_draft", "AskNone draft", None,
     "[Synthetic demo content] Discharge summary prepared from the recorded admission details. Follow the instructions written on the signed copy; "
     "the discharge coordinator explains the next steps and the follow-up visit."),
)
FOLLOWUPS = ((1, "2026-12-14", "COMPLETED", "Patient-reported: no concerns (recorded word for word by the care navigator)."),
             (3, "2026-12-16", "SCHEDULED", None), (7, "2026-12-20", "SCHEDULED", None), (30, "2027-01-12", "SCHEDULED", None))


def _claim(db_path, dataset):
    """Say where the patients come from BEFORE the app first opens the file, so its own sample patients never enter it."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    try:
        with con:
            con.execute("CREATE TABLE deployment_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL)")
            con.execute("INSERT INTO deployment_meta VALUES (?,?,?)", (public_demo.PATIENTS_KEY, dataset, operational.AS_OF.isoformat()))
    finally:
        con.close()


def _register(store, source_path):
    """The patient register: name and age from each Synthea patient, stage and department from cohort.json, the rest operational."""
    cohort, cfg = curate.load_cohort()["patients"], store.hospital
    now = operational.AS_OF.astimezone(timezone.utc).isoformat(timespec="seconds")
    con = sqlite3.connect(f"{source_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        people = {pid: json.loads(body) for pid, body in con.execute("SELECT l.asknone_patient_id, f.json FROM patient_links l JOIN fhir_resources f "
                  "ON f.patient_ref=l.source_patient_ref AND f.resource_type='Patient' AND f.origin='synthea'")}
    finally:
        con.close()
    if set(people) != set(cohort):
        raise ValueError(f"the source and the cohort name different patients: {sorted(set(people) ^ set(cohort))}")
    with store.connect() as con:
        for relative, (pid, x) in zip(RELATIVES, sorted(cohort.items())):
            name, born = people[pid]["name"][0], date.fromisoformat(people[pid]["birthDate"])
            age = operational.AS_OF.year - born.year - ((operational.AS_OF.month, operational.AS_OF.day) < (born.month, born.day))
            due, note = STORY[x["stage"]]
            con.execute("""INSERT INTO patients(id,name,age,language,hospital,specialty,stage,owner,family_contact,next_update,last_doctor_update,
                journey_note,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (pid, f"{name['given'][0]} {name['family']}", age, "English", cfg.hospital_name, x["specialty"], x["stage"],
                         cfg.stage_owners[x["stage"]], f"{relative} {name['family']}", due, "The treating team has not posted a family update.", note, now))
            if x["stage"] == 8:
                for day, due_date, status, text in FOLLOWUPS:
                    con.execute("INSERT INTO followups(patient_id,day,due_date,status,reported_text,updated_at) VALUES(?,?,?,?,?,?)",
                                (pid, day, due_date, status, text, now))
            if x["stage"] in (2, 5):
                for item in PREP_ITEMS:
                    con.execute("INSERT INTO prep_items(patient_id,item,status,updated_at) VALUES(?,?,?,?)", (pid, item, "PENDING", now))
        for pid, kind, status, source, author, reviewer, body in CONTENT:
            con.execute("""INSERT INTO clinical_content(seed_key,patient_id,kind,body,status,source,author,reviewed_by,reviewed_at,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?)""", (f"{pid}:{kind}", pid, kind, body, status, source, author, reviewer, now if reviewer else None, now))


def _attendant(store):
    p = store.get_patient(ATTENDANT["patient_id"])
    delegations.create_delegation(store, p["id"], ATTENDANT["phone"], p["family_contact"], ("chat", "view_record"), "Patient relations (demo)",
                                  relationship=ATTENDANT["relationship"], verification_note="Fabricated demo delegation")
