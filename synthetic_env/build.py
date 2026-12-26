"""Build one hospital's SYNTHETIC source (the read-only SQLite the synthetic adapters read; schema in
asknone_hospital/ports/synthetic_source.py) from the operational generator and, for FHIR-backed hospitals, Synthea output.

Deterministic: same manifest + same Synthea output + same generator version => same content digest (`content_digest`, a
SHA-256 over every table's rows in key order; SQLite file bytes are not compared because page layout may differ).
"""
import hashlib
import json
import sqlite3
from pathlib import Path

from asknone_hospital import hospital_config
from asknone_hospital.seed import DEMO_PATIENTS as SEED_PATIENTS

from . import curate, fhir_import, manifests, operational

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "synthetic" / "sources"
GENERATOR_VERSION = "asknone-synthetic-env-1"
SYNTHETIC_ADAPTERS = ("synthetic_ops", "synthea_fhir_r4")
TOLERANCE_YEARS = 3

SCHEMA = """
CREATE TABLE source_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE patient_links (asknone_patient_id TEXT PRIMARY KEY, source_patient_ref TEXT NOT NULL UNIQUE, link_basis TEXT NOT NULL);
CREATE TABLE feeds (domain TEXT NOT NULL, adapter TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('up','down')),
                    last_sync_at TEXT, note TEXT, PRIMARY KEY (domain, adapter));
CREATE TABLE ops_facts (id INTEGER PRIMARY KEY AUTOINCREMENT, asknone_patient_id TEXT NOT NULL, domain TEXT NOT NULL,
                        field TEXT NOT NULL, value_json TEXT NOT NULL, unit TEXT, source_system TEXT NOT NULL,
                        observed_at TEXT NOT NULL, record_ref TEXT);
CREATE INDEX idx_ops_facts ON ops_facts(asknone_patient_id, domain);
CREATE TABLE fhir_resources (resource_type TEXT NOT NULL, resource_id TEXT NOT NULL, patient_ref TEXT NOT NULL, origin TEXT NOT NULL,
                             json TEXT NOT NULL, PRIMARY KEY (resource_type, resource_id));
CREATE INDEX idx_fhir_patient ON fhir_resources(patient_ref, resource_type);
"""


def demo_ages() -> dict:
    return {p["id"]: p["age"] for p in SEED_PATIENTS}


def manifest_for(hospital_id: str):
    return hospital_config.load(manifests.path_for(hospital_id))


def _paired(records, report):
    """Hospital B: each AskNone seed patient is paired by age with a Synthea patient; encounter and report records only."""
    linked, unmatched = fhir_import.link_patients(records, demo_ages(), operational.STAGES, operational.AS_OF, TOLERANCE_YEARS)
    report["unmatched"] = unmatched
    report["links"] = {pid: {"synthea_patient": rec.patient_id, "synthea_age": rec.age_at(operational.AS_OF),
                             "asknone_age": demo_ages()[pid]} for pid, rec in sorted(linked.items())}
    basis = f"age-matched synthetic pairing (|age difference| <= {TOLERANCE_YEARS} y at {operational.AS_OF.date()})"
    served = [(f"Patient/{rec.patient_id}", r) for rec in records for rtype in fhir_import.SERVED       # every Synthea patient, linked or not
              for r in rec.resources.get(rtype, [])]                                                    # (isolation is testable)
    return {pid: rec.patient_id for pid, rec in linked.items()}, basis, served


def build_source(hospital_id: str, out_path=None, fhir_dir=None, synthea_pin=None, cohort=None, labels=None) -> dict:
    cfg = manifest_for(hospital_id)
    raw = cfg.raw
    adapters = {d: p.adapter for d, p in cfg.data_domains.items()}
    needs_fhir = "synthea_fhir_r4" in adapters.values()
    out_path = Path(out_path) if out_path else OUT_DIR / f"{hospital_id}.sqlite"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".building")
    if tmp.exists():
        tmp.unlink()
    report = {"hospital_id": hospital_id, "generator": GENERATOR_VERSION, "as_of": operational.AS_OF.isoformat(),
              "adapters": adapters, "fhir_problems": [], "unmatched": []}
    con = sqlite3.connect(tmp)
    try:
        con.executescript(SCHEMA)
        meta = {"schema_version": "1", "hospital_id": hospital_id, "synthetic": "true", "generator": GENERATOR_VERSION,
                "generated_as_of": operational.AS_OF.isoformat(), "operational_seed": str(operational.SEED)}
        if needs_fhir:
            if not fhir_dir:
                raise ValueError(f"{hospital_id} serves domains from synthea_fhir_r4: a Synthea FHIR directory is required")
            records, problems, stats = fhir_import.load(fhir_dir)
            report["fhir_problems"], report["fhir_stats"] = problems, stats
            if hospital_id in manifests.HOSTED:              # chosen patients, reduced records (curate.py)
                cohort = cohort or curate.load_cohort()
                curated, report["curation"] = curate.curate(records, cohort, synthea_pin and synthea_pin["dataset_id"], labels)
                links = {pid: x["synthea_id"] for pid, x in cohort["patients"].items()}
                meta["patients"] = str(len(links))
                basis = f"chosen from {cohort['dataset_id']} (synthetic_env/cohort.json)"
                served = [(f"Patient/{links[pid]}", r) for pid, rs in sorted(curated.items()) for r in rs]
            else:
                links, basis, served = _paired(records, report)
            for pid in sorted(links):
                con.execute("INSERT INTO patient_links VALUES (?,?,?)", (pid, f"Patient/{links[pid]}", basis))
            con.executemany("INSERT INTO fhir_resources VALUES (?,?,?,?,?)",
                            [(r["resourceType"], r["id"], ref, "synthea", json.dumps(r, sort_keys=True, separators=(",", ":"))) for ref, r in served])
            for rtype, rid, ref, origin, r in operational.generated_fhir(hospital_id, links):
                con.execute("INSERT INTO fhir_resources VALUES (?,?,?,?,?)",
                            (rtype, rid, ref, origin, json.dumps(r, sort_keys=True, separators=(",", ":"))))
            if synthea_pin:
                meta["synthea_version"] = synthea_pin["synthea"]["version"]
                meta["synthea_dataset_id"] = synthea_pin["dataset_id"]
        else:
            for n, pid in enumerate(sorted(demo_ages()), start=1):
                con.execute("INSERT INTO patient_links VALUES (?,?,?)",
                            (pid, f"MRN-{hospital_id[9].upper()}-{n:05d}", "synthetic MRN assigned by the environment"))
        sync = operational.AS_OF.replace(minute=0).isoformat()
        for domain, adapter in sorted(adapters.items()):
            if adapter in SYNTHETIC_ADAPTERS:
                con.execute("INSERT INTO feeds VALUES (?,?,?,?,?)", (domain, adapter, "up", sync, "synthetic feed"))
        for pid, domain, fld, value, unit, system, seen, ref in operational.ops_facts(hospital_id, raw):
            con.execute("""INSERT INTO ops_facts(asknone_patient_id,domain,field,value_json,unit,source_system,observed_at,record_ref)
                VALUES (?,?,?,?,?,?,?,?)""", (pid, domain, fld, json.dumps(value, ensure_ascii=False), unit, system, seen, ref))
        con.executemany("INSERT INTO source_meta VALUES (?,?)", sorted(meta.items()))
        con.commit()
        report["content_digest"] = content_digest(con)
        report["counts"] = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                            for t in ("patient_links", "feeds", "ops_facts", "fhir_resources")}
    finally:
        con.close()
    tmp.replace(out_path)
    report["path"] = str(out_path)
    out_path.with_suffix(".report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return report


def content_digest(con) -> str:
    h = hashlib.sha256()
    for table, order in (("source_meta", "key"), ("patient_links", "asknone_patient_id"), ("feeds", "domain, adapter"),
                         ("ops_facts", "asknone_patient_id, domain, field, observed_at, value_json"),
                         ("fhir_resources", "resource_type, resource_id")):
        cols = [c[1] for c in con.execute(f"PRAGMA table_info({table})") if c[1] != "id"]
        for row in con.execute(f"SELECT {', '.join(cols)} FROM {table} ORDER BY {order}"):
            h.update(json.dumps([table, *row], ensure_ascii=False).encode("utf-8"))
    return h.hexdigest()


class SourceWriter:
    """Scenario tool: change a built source the way a hospital feed would (new fact value, feed outage). Environment-only; the
    app opens sources read-only and never writes them."""

    def __init__(self, path):
        self.path = Path(path)

    def _con(self):
        return sqlite3.connect(self.path)

    def put_fact(self, patient_id, domain, field, value, observed_at, unit=None, source_system="synthetic_feed_update"):
        con = self._con()
        try:
            con.execute("DELETE FROM ops_facts WHERE asknone_patient_id=? AND domain=? AND field=?", (patient_id, domain, field))
            con.execute("""INSERT INTO ops_facts(asknone_patient_id,domain,field,value_json,unit,source_system,observed_at,record_ref)
                VALUES (?,?,?,?,?,?,?,?)""", (patient_id, domain, field, json.dumps(value, ensure_ascii=False), unit, source_system,
                                              observed_at, f"{source_system}:{patient_id}:{field}"))
            con.commit()
        finally:
            con.close()

    def sync_domain(self, patient_id, domain, observed_at, drop=()):
        """A feed resend: every remaining row of this patient's domain is re-stamped `observed_at`; fields in `drop` are removed
        (e.g. the OT note once the patient is admitted). Freshness is judged on the oldest fact, so a partial update would read stale."""
        con = self._con()
        try:
            for f in drop:
                con.execute("DELETE FROM ops_facts WHERE asknone_patient_id=? AND domain=? AND field=?", (patient_id, domain, f))
            con.execute("UPDATE ops_facts SET observed_at=? WHERE asknone_patient_id=? AND domain=?", (observed_at, patient_id, domain))
            con.commit()
        finally:
            con.close()

    def add_raw_fact(self, patient_id, domain, field, value_json, unit, observed_at, source_system="synthetic_feed_update"):
        """Insert a row exactly as given (malformed and duplicate edge cases)."""
        con = self._con()
        try:
            con.execute("""INSERT INTO ops_facts(asknone_patient_id,domain,field,value_json,unit,source_system,observed_at,record_ref)
                VALUES (?,?,?,?,?,?,?,?)""", (patient_id, domain, field, value_json, unit, source_system, observed_at, "edge-case"))
            con.commit()
        finally:
            con.close()

    def set_feed(self, domain, adapter, status, last_sync_at=None):
        con = self._con()
        try:
            con.execute("UPDATE feeds SET status=?, last_sync_at=COALESCE(?, last_sync_at) WHERE domain=? AND adapter=?",
                        (status, last_sync_at, domain, adapter))
            con.commit()
        finally:
            con.close()

    def add_fhir(self, resource_type, resource_id, patient_ref, resource, origin="asknone_ops"):
        con = self._con()
        try:
            con.execute("INSERT OR REPLACE INTO fhir_resources VALUES (?,?,?,?,?)",
                        (resource_type, resource_id, patient_ref, origin, json.dumps(resource)))
            con.commit()
        finally:
            con.close()

    def patient_ref(self, patient_id):
        con = self._con()
        try:
            r = con.execute("SELECT source_patient_ref FROM patient_links WHERE asknone_patient_id=?", (patient_id,)).fetchone()
            return r[0] if r else None
        finally:
            con.close()
