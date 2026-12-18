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
from dataclasses import dataclass
from pathlib import Path

from asknone_hospital import ports, roster
from asknone_hospital.staff import runtime as staff_runtime
from asknone_hospital.staff.scope import StaffScope
from asknone_hospital.storage import Store

from . import build, operational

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
    store = Store(str(db_path), hospital=cfg)
    for p in store.list_patients():
        store.update_patient(p["id"], hospital=cfg.hospital_name, **{c: None for c in PORT_COLUMNS})
        for k in PORT_FACTS:
            if k in (p.get("facts") or {}):
                store.set_fact(p["id"], k, None)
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
