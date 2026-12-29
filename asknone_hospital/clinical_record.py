"""A patient's SYNTHETIC clinical history, read-only, for authorised staff (ADR-021).

The records are Synthea output, curated into the hospital source (`synthetic_env/curate.py`) and read through the same fail-closed checks as the
data ports: right hospital, marked synthetic, patient linked, every record filed under its own patient. They are never copied into AskNone's own
database, so a reset cannot change, lose or duplicate them.

This is a DISPLAY of what is recorded: values with their unit and date. It never says whether a value is high, low, good or bad, and it never
fills a gap. Only StaffScope.clinical_record may call `read`. The family chat, the data ports and every module that can call Claude must not
import it (tests/test_clinical_record.py); the one exception is `birth_date`, for the sign-in identity check.
"""
import json
from dataclasses import dataclass, field
from datetime import datetime

from .ports import fhir_r4_mapping as fhir, synthetic_source

ORIGIN = "synthea"
CLASSES = {"AMB": "Outpatient", "EMER": "Emergency", "IMP": "Inpatient", "VR": "Telephone or video", "HH": "Home care"}
PERIODS = {"h": "hour", "d": "day", "wk": "week", "mo": "month"}
SECTIONS = {"encounters": "Encounter", "conditions": "Condition", "allergies": "AllergyIntolerance", "medications": "MedicationRequest",
            "observations": "Observation", "reports": "DiagnosticReport", "procedures": "Procedure", "immunizations": "Immunization"}


class ClinicalRecordUnavailable(RuntimeError):
    """The history cannot be shown, and why. Never replaced by other data."""


@dataclass(frozen=True)
class ClinicalRecord:
    patient_id: str
    source_ref: str                                  # the dataset's own patient id, kept for traceability
    dataset: str
    name: str
    sex: str
    birth_date: str
    encounters: list = field(default_factory=list)
    conditions: list = field(default_factory=list)
    allergies: list = field(default_factory=list)
    medications: list = field(default_factory=list)
    observations: list = field(default_factory=list)
    reports: list = field(default_factory=list)
    procedures: list = field(default_factory=list)
    immunizations: list = field(default_factory=list)


def available(store) -> bool:
    """Were this database's patients taken from a clinical dataset? Hospitals A and B keep AskNone's sample patients: no history to show."""
    return bool(store.deployment_meta().get("patient_source"))


def _load(hospital_id, patient_id, types):
    con, why = synthetic_source._open(hospital_id)
    if why:
        raise ClinicalRecordUnavailable(why)
    try:
        link = con.execute("SELECT source_patient_ref FROM patient_links WHERE asknone_patient_id=?", (patient_id,)).fetchone()
        if not link or not link[0].startswith("Patient/"):
            raise ClinicalRecordUnavailable("this patient has no linked clinical record")
        ref = link[0]
        rows = con.execute(f"SELECT resource_type, resource_id, json FROM fhir_resources WHERE patient_ref=? AND origin=? AND resource_type IN "
                           f"({','.join('?' * len(types))})", (ref, ORIGIN, *types)).fetchall()
        dataset = con.execute("SELECT value FROM source_meta WHERE key='synthea_dataset_id'").fetchone()
    finally:
        con.close()
    out = []
    for r in rows:
        try:
            body = json.loads(r["json"])
        except ValueError:
            raise ClinicalRecordUnavailable("a record in the source is malformed") from None
        owner = f"Patient/{body.get('id')}" if r["resource_type"] == "Patient" else fhir._ref_patient(body)
        if not fhir.same_patient(owner, ref.split("/", 1)[1]) or body.get("id") != r["resource_id"]:
            raise ClinicalRecordUnavailable("a source record belongs to another patient")
        out.append(body)
    return ref, dataset[0] if dataset else "", out


def birth_date(hospital_id, patient_id):
    """ISO date of birth on record, or None: then nobody can pass the identity check and staff verify instead."""
    try:
        _ref, _d, rows = _load(hospital_id, patient_id, ("Patient",))
    except ClinicalRecordUnavailable:
        return None
    return rows[0].get("birthDate") if len(rows) == 1 else None


def read(hospital_id, patient_id) -> ClinicalRecord:
    ref, dataset, rows = _load(hospital_id, patient_id, ("Patient", *SECTIONS.values()))
    by = {}
    for r in rows:
        by.setdefault(r["resourceType"], []).append(r)
    if len(by.get("Patient", [])) != 1:
        raise ClinicalRecordUnavailable("the source holds no patient record for this patient")
    p = by["Patient"][0]
    name = (p.get("name") or [{}])[0]
    visits = {e["id"]: _encounter(e) for e in by.get("Encounter", [])}
    observations = {o["id"]: _observation(o, visits) for o in by.get("Observation", [])}
    make = {"conditions": _condition, "allergies": _allergy, "medications": _medication, "procedures": _procedure, "immunizations": _immunization}
    lists = {k: _newest(f(r, visits) for r in by.get(SECTIONS[k], [])) for k, f in make.items()}
    reports = _newest({"id": r["id"], "date": r.get("effectiveDateTime") or r.get("issued"), "name": _text(r.get("code")), "status": r.get("status"),
                       "visit": _visit(r, visits), "results": [observations[x["reference"].split("/")[-1]] for x in r.get("result") or []
                                                               if x["reference"].split("/")[-1] in observations]} for r in by.get("DiagnosticReport", []))
    return ClinicalRecord(patient_id, ref, dataset, " ".join([*(name.get("given") or []), name.get("family") or ""]).strip(), p.get("gender") or "not recorded",
                          p.get("birthDate") or "", encounters=_newest(visits.values()), observations=_newest(observations.values()), reports=reports, **lists)


# ---------------------------------------------------------------------------------------------------------------- one record each
def _text(cc):
    return (cc or {}).get("text") or "not recorded"


def _when(value):
    return fhir.parse_time(value) or datetime.min.replace(tzinfo=fhir.timezone.utc)


def _newest(items):
    return sorted(items, key=lambda x: (_when(x.get("date")), x["id"]), reverse=True)


def _code(cc):
    return next((c.get("code") for c in (cc or {}).get("coding") or []), None)


def _visit(r, visits):
    e = visits.get(str((r.get("encounter") or {}).get("reference", "")).split("/")[-1])
    return f"{e['type']}, {e['class']}" if e else None


def _encounter(r):
    period, cls = r.get("period") or {}, (r.get("class") or {}).get("code")
    return {"id": r["id"], "date": period.get("start"), "end": period.get("end"), "class": CLASSES.get(cls, cls or "not recorded"), "class_code": cls,
            "type": _text((r.get("type") or [{}])[0]) if r.get("type") else "Visit", "reason": ", ".join(_text(x) for x in r.get("reasonCode") or []) or None, "status": r.get("status")}


def _condition(r, visits):
    return {"id": r["id"], "date": r.get("onsetDateTime") or r.get("recordedDate"), "end": r.get("abatementDateTime"), "name": _text(r.get("code")),
            "status": _code(r.get("clinicalStatus")) or "not recorded", "visit": _visit(r, visits)}


def _allergy(r, _visits):
    return {"id": r["id"], "date": r.get("recordedDate"), "name": _text(r.get("code")), "category": ", ".join(r.get("category") or []) or "not recorded",
            "criticality": r.get("criticality") or "not recorded", "status": _code(r.get("clinicalStatus")) or "not recorded"}


def _dose(d):
    if d.get("text"):
        return d["text"]
    rep, amount = (d.get("timing") or {}).get("repeat") or {}, (d.get("doseQuantity") or {}).get("value")
    if not rep.get("frequency") or rep.get("periodUnit") not in PERIODS:
        return "As needed" if d.get("asNeededBoolean") else None
    n, period, unit = rep["frequency"], rep.get("period") or 1, PERIODS[rep["periodUnit"]]
    every = f"every {unit}" if period == 1 else f"every {period:g} {unit}s"
    return (f"{amount:g} at a time, " if amount else "") + f"{n} time{'s' if n != 1 else ''} {every}" + (", as needed" if d.get("asNeededBoolean") else "")


def _medication(r, visits):
    return {"id": r["id"], "date": r.get("authoredOn"), "name": _text(r.get("medicationCodeableConcept")), "status": r.get("status") or "not recorded",
            "dose": "; ".join(filter(None, map(_dose, r.get("dosageInstruction") or []))) or "dose not recorded",
            "reason": ", ".join(_text(x) for x in r.get("reasonCode") or []) or None, "visit": _visit(r, visits)}


def _procedure(r, visits):
    period = r.get("performedPeriod") or {}
    return {"id": r["id"], "date": period.get("start") or r.get("performedDateTime"), "name": _text(r.get("code")), "status": r.get("status"), "visit": _visit(r, visits)}


def _immunization(r, visits):
    return {"id": r["id"], "date": r.get("occurrenceDateTime"), "name": _text(r.get("vaccineCode")), "status": r.get("status"), "visit": _visit(r, visits)}


def _value(r):
    q = r.get("valueQuantity")
    if q and q.get("value") is not None:
        unit = q.get("unit") or ""
        return f"{round(q['value'], 2):g}" + (unit if unit == "%" else "" if unit.startswith("{") else f" {unit}" if unit else "")
    if r.get("valueCodeableConcept"):
        return _text(r["valueCodeableConcept"])
    return r.get("valueString")


def _observation(r, visits):
    parts = [f"{_text(c.get('code'))}: {_value(c) or 'not recorded'}" for c in r.get("component") or []]
    kinds = {c.get("code") for cat in r.get("category") or [] for c in cat.get("coding") or []}
    q = r.get("valueQuantity") or {}
    return {"id": r["id"], "date": r.get("effectiveDateTime") or r.get("issued"), "name": _text(r.get("code")), "value": _value(r) or "; ".join(parts) or "not recorded",
            "number": q.get("value"), "unit": q.get("unit"), "kind": "Vital sign" if "vital-signs" in kinds else "Laboratory" if "laboratory" in kinds else "Other",
            "status": r.get("status"), "visit": _visit(r, visits)}
