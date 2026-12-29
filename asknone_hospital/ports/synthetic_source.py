"""Synthetic hospital-source adapters (ADR-015): exercise the real port contract against a generated stand-in for hospital systems.

A SYNTHETIC SOURCE is a read-only SQLite file built by `synthetic_env` (scripts/build_synthetic_env.py), never by the app. It
stands in for what a hospital would expose through approved interfaces, for ONE hospital:

    source_meta(key, value)              schema_version, hospital_id, dataset_id, generated_as_of, synthetic='true'
    patient_links(asknone_patient_id PK, source_patient_ref, link_basis)
                                         the hospital-side identity link (a real deployment gets it from the HIS)
    feeds(domain, adapter, status, last_sync_at, note)    PK (domain, adapter); status 'up' | 'down'
    ops_facts(id, asknone_patient_id, domain, field, value_json, unit, source_system, observed_at, record_ref)
                                         AskNone-generated operational facts (TPA desk, billing system, ADT, OPD queue)
    fhir_resources(resource_type, resource_id, patient_ref, origin, json)  PK (resource_type, resource_id)
                                         SYNTHETIC FHIR R4 resources: Synthea output (origin 'synthea') and AskNone-generated
                                         Appointment resources (origin 'asknone_ops')

Adapters:
- `synthetic_ops`  : any domain, from ops_facts. Each value is type- and unit-checked (FIELD_RULES); money is INR only.
- `synthea_fhir_r4`: visit and diagnostics only (fhir_r4_mapping), from fhir_resources.
Both report verification='synthetic' on every fact, and production refuses them (hospital_config.SYNTHETIC_ADAPTERS).

Fail-closed rules, each a test:
- no source configured (ASKNONE_SYNTHETIC_SOURCE_DB), unreadable file, wrong schema, not marked synthetic, or built for
  another hospital -> UNAVAILABLE;
- patient not linked -> UNAVAILABLE ("cannot see"), whereas linked with nothing recorded -> AVAILABLE with no facts
  ("not recorded"), the same distinction prototype_record makes;
- feed marked down -> UNAVAILABLE;
- a malformed value, a wrong unit, or two different values for one field -> the whole domain UNAVAILABLE (a partial billing
  picture would mislead); identical duplicates collapse to one fact;
- a FHIR resource of another patient -> the domain UNAVAILABLE.
The result's observed_at is the OLDEST fact's time, so the core's freshness limit judges the stalest value.
"""
import json
import re
import os
import sqlite3
from pathlib import Path

from . import AVAILABLE, DOMAIN_FIELDS, UNAVAILABLE, DomainResult, Fact
from . import fhir_r4_mapping as fhir

SOURCE_ENV = "ASKNONE_SYNTHETIC_SOURCE_DB"
SOURCE_DIR_ENV = "ASKNONE_SYNTHETIC_SOURCE_DIR"        # one process, several hospitals (ADR-022): <dir>/<hospital id>.sqlite
SCHEMA_VERSION = "1"
VERIFICATION = "synthetic"

# field -> (kind, unit). kind: text | text_list | int ; unit: required unit for int fields (None for text).
FIELD_RULES = {
    "insurance_status": ("text", None), "insurance_detail": ("text", None), "insurance_missing_docs": ("text_list", None),
    "estimate_inr": ("int", "INR"), "running_bill_inr": ("int", "INR"), "deposit_inr": ("int", "INR"),
    "bill_note": ("text", None), "package_inclusions": ("text_list", None), "package_exclusions": ("text_list", None),
    "room_rent_note": ("text", None),
    "appointment_status": ("text", None), "visit_date": ("text", None), "next_update": ("text", None),
    "queue_note": ("text", None), "delay_minutes": ("int", "min"),
    "diagnostics_note": ("text", None), "bed_note": ("text", None), "surgery_note": ("text", None), "pharmacy_note": ("text", None),
}
assert set(FIELD_RULES) == {f for s in DOMAIN_FIELDS.values() for f in (*s["columns"], *s["facts"])}
INT_LIMITS = {"INR": (0, 100_000_000), "min": (0, 24 * 60)}
MAX_TEXT = 600


def source_path(env=None, hospital_id=None):
    env = env if env is not None else os.environ
    value = (env.get(SOURCE_ENV) or "").strip()
    if value:
        return Path(value)
    folder = (env.get(SOURCE_DIR_ENV) or "").strip()
    return Path(folder) / f"{hospital_id}.sqlite" if folder and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}", hospital_id or "") else None


def _unavailable(domain, name, reason):
    return DomainResult(domain, name, UNAVAILABLE, reason=reason)


def _open(hospital_id):
    """(connection, None) or (None, reason). Read-only; checks schema, synthetic flag and tenant."""
    if not hospital_id:
        return None, "no hospital given to a tenant-aware synthetic source"
    path = source_path(hospital_id=hospital_id)
    if path is None:
        return None, f"synthetic source not configured ({SOURCE_ENV})"
    if not path.is_file():
        return None, "synthetic source file not found"
    try:
        con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
        con.row_factory = sqlite3.Row
        meta = {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM source_meta")}
    except sqlite3.Error as exc:
        return None, f"synthetic source unreadable ({exc.__class__.__name__})"
    if meta.get("schema_version") != SCHEMA_VERSION:
        con.close()
        return None, "synthetic source has an unsupported schema version"
    if meta.get("synthetic") != "true":
        con.close()
        return None, "source is not marked synthetic; this adapter serves synthetic data only"
    if meta.get("hospital_id") != hospital_id:
        con.close()
        return None, "synthetic source belongs to another hospital"
    return con, None


def _common(con, name, domain, record):
    """(source_patient_ref, None) or (None, reason): patient link and feed health."""
    pid = record.get("id")
    link = con.execute("SELECT source_patient_ref FROM patient_links WHERE asknone_patient_id=?", (pid,)).fetchone()
    if not link:
        return None, "patient not linked in the synthetic source"
    feed = con.execute("SELECT status FROM feeds WHERE domain=? AND adapter=?", (domain, name)).fetchone()
    if not feed:
        return None, f"no {domain} feed in the synthetic source"
    if feed["status"] != "up":
        return None, f"{domain} feed is down in the synthetic source"
    return link["source_patient_ref"], None


def check_value(field, value, unit):
    """The value if it satisfies FIELD_RULES, else raise ValueError with the reason."""
    kind, want_unit = FIELD_RULES[field]
    if kind == "text":
        if not (isinstance(value, str) and value.strip() and len(value) <= MAX_TEXT):
            raise ValueError(f"{field}: not non-empty text")
    elif kind == "text_list":
        if not (isinstance(value, list) and all(isinstance(v, str) and v.strip() and len(v) <= MAX_TEXT for v in value)):
            raise ValueError(f"{field}: not a list of text")
    else:
        if not (isinstance(value, int) and not isinstance(value, bool)):
            raise ValueError(f"{field}: not an integer")
        if unit != want_unit:
            raise ValueError(f"{field}: unit {unit!r}, expected {want_unit!r}")
        lo, hi = INT_LIMITS[want_unit]
        if not lo <= value <= hi:
            raise ValueError(f"{field}: out of range")
    if kind != "int" and unit not in (None, ""):
        raise ValueError(f"{field}: a unit on a non-numeric field")
    return value


def _oldest(facts):
    times = [(fhir.parse_time(f.observed_at), f.observed_at) for f in facts]
    if not times or any(t is None for t, _ in times):
        return None
    return min(times)[1]


class SyntheticOpsAdapter:
    name = "synthetic_ops"
    tenant_aware = True

    def read(self, domain: str, record: dict, hospital_id=None) -> DomainResult:
        con, why = _open(hospital_id)
        if why:
            return _unavailable(domain, self.name, why)
        try:
            _ref, why = _common(con, self.name, domain, record)
            if why:
                return _unavailable(domain, self.name, why)
            spec = DOMAIN_FIELDS[domain]
            owned = set(spec["columns"]) | set(spec["facts"])
            rows = con.execute("""SELECT field, value_json, unit, source_system, observed_at FROM ops_facts
                WHERE asknone_patient_id=? AND domain=? ORDER BY field, id""", (record.get("id"), domain)).fetchall()
            chosen = {}
            for r in rows:
                field = r["field"]
                if field not in owned:
                    return _unavailable(domain, self.name, f"malformed source record (field {field!r} is not a {domain} field)")
                try:
                    value = check_value(field, json.loads(r["value_json"]), r["unit"])
                except (ValueError, TypeError) as exc:
                    return _unavailable(domain, self.name, f"malformed source record ({exc})")
                if not (r["source_system"] or "").strip() or fhir.parse_time(r["observed_at"]) is None:
                    return _unavailable(domain, self.name, f"malformed source record ({field}: no source or observation time)")
                if field in chosen and chosen[field][0] != value:
                    return _unavailable(domain, self.name, f"conflicting duplicate records for {field}")
                chosen.setdefault(field, (value, r["source_system"], r["observed_at"]))
            facts = tuple(Fact(domain, f, v, src, VERIFICATION, seen) for f, (v, src, seen) in sorted(chosen.items()))
            observed = _oldest(facts)
            if not facts:                                   # linked, nothing recorded: the feed's last sync is the observation
                observed = con.execute("SELECT last_sync_at FROM feeds WHERE domain=? AND adapter=?",
                                       (domain, self.name)).fetchone()["last_sync_at"]
            return DomainResult(domain, self.name, AVAILABLE, facts, "synthetic_ops_export", VERIFICATION, observed)
        finally:
            con.close()


class SyntheaFhirR4Adapter:
    name = "synthea_fhir_r4"
    tenant_aware = True
    domains = tuple(fhir.MAPPERS)
    TYPES = ("Encounter", "Appointment", "DiagnosticReport")

    def read(self, domain: str, record: dict, hospital_id=None) -> DomainResult:
        if domain not in fhir.MAPPERS:
            return _unavailable(domain, self.name, f"this adapter does not map the {domain} domain")
        con, why = _open(hospital_id)
        if why:
            return _unavailable(domain, self.name, why)
        try:
            ref, why = _common(con, self.name, domain, record)
            if why:
                return _unavailable(domain, self.name, why)
            if not ref.startswith("Patient/"):
                return _unavailable(domain, self.name, "malformed patient link")
            patient_id = ref.split("/", 1)[1]
            ph = ",".join("?" for _ in self.TYPES)
            resources, origins = [], {}
            for r in con.execute(f"SELECT resource_type, resource_id, origin, json FROM fhir_resources WHERE patient_ref=? "
                                 f"AND resource_type IN ({ph})", (ref, *self.TYPES)):
                origins[f"{r['resource_type']}/{r['resource_id']}"] = r["origin"]
                try:
                    resources.append(json.loads(r["json"]))
                except ValueError:
                    resources.append(None)                  # counted as skipped by the mapper
            skipped = []
            try:
                mapped = fhir.MAPPERS[domain](resources, patient_id, skipped)
            except fhir.CrossPatientRecord:
                return _unavailable(domain, self.name, "a source record belongs to another patient")
            origin = "synthea_fhir_r4"
            # Provenance names the resource's origin: 'synthea' (Synthea output) or 'asknone_ops' (AskNone's own generator), so a
            # generated record is never presented as Synthea output, nor the other way round.
            facts = tuple(Fact(domain, field, value, f"{origin}:{origins.get(rec) or 'unknown'}:{rec}", VERIFICATION, seen)
                          for field, value, seen, rec in mapped)
            observed = _oldest(facts)
            if not facts:
                observed = con.execute("SELECT last_sync_at FROM feeds WHERE domain=? AND adapter=?",
                                       (domain, self.name)).fetchone()["last_sync_at"]
            return DomainResult(domain, self.name, AVAILABLE, facts, origin, VERIFICATION, observed)
        finally:
            con.close()
