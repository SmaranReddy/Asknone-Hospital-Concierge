"""Explicit FHIR R4 -> AskNone port-field mapping (ADR-015). Pure functions: FHIR resource dicts in, facts out.

Used by the `synthea_fhir_r4` adapter over SYNTHETIC FHIR R4 resources (Synthea output, plus AskNone-generated Appointment
resources). A future real `fhir_r4` adapter (hospital_config.PLANNED_ADAPTERS) can reuse these rules once a hospital sandbox
exists; nothing here talks to a server.

What is mapped, and what is deliberately NOT (MAPPING_TABLE below is the reviewable form; tests pin it):
- visit.visit_date / visit.appointment_status: an active Appointment (booked / arrived / checked-in), else the most recent
  Encounter, stated as "last recorded" so a historical encounter is never presented as today's visit.
- diagnostics.diagnostics_note: the STATUS and DATE of the most recent DiagnosticReport only. Never the report's name, code,
  conclusion, or any Observation value: interpreting results is a doctor's job (CLAUDE.md section 4.2/4.4), and port facts
  reach patient screens.
- Not mapped to any port field: Observation values, Condition, MedicationRequest, Procedure, Claim/ExplanationOfBenefit (US
  costs in USD, never INR), Coverage/payer (a payer category is not an insurance approval status), Practitioner.
  The dataset validator uses them for consistency checks only.

Defensive rules: a resource that is not a dict, has the wrong type, or has no parseable time is skipped and counted. A
resource whose subject/patient is another patient raises CrossPatientRecord, and the adapter fails the whole domain closed.
"""
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))      # display zone of the prototype (scheduling.IST); the manifest has none yet (G17)

ACTIVE_APPOINTMENT = {"booked": "Appointment booked", "arrived": "Arrived; waiting for the consultation",
                      "checked-in": "Checked in; waiting for the consultation"}
CURRENT_ENCOUNTER = ("in-progress", "arrived", "triaged", "onleave")
FINAL_REPORT = ("final", "amended", "corrected", "appended")
PENDING_REPORT = ("registered", "partial", "preliminary")
# Only laboratory and radiology reports count as "test reports". Synthea also emits a DiagnosticReport per encounter for the
# clinical NOTE (LOINC 34117-2 / 51847-2) and uncategorised ones; those are narrative, not test status, and are ignored.
REPORT_CATEGORIES = {"LAB", "RAD"}
ENCOUNTER_CLASS = {"AMB": "outpatient visit", "IMP": "inpatient stay", "EMER": "emergency visit", "ACUTE": "inpatient stay",
                   "HH": "home-health visit", "VR": "virtual visit", "OBSENC": "observation stay", "SS": "short-stay visit"}

MAPPING_TABLE = (
    # (domain, AskNone field, FHIR source, rule)
    ("visit", "visit_date", "Appointment.start | Encounter.period.start",
     "active Appointment (booked/arrived/checked-in), earliest start; else most recent Encounter"),
    ("visit", "appointment_status", "Appointment.status | Encounter.class + status",
     "plain status text; an Encounter is stated as 'last recorded', never as a current visit"),
    ("diagnostics", "diagnostics_note", "DiagnosticReport (category LAB or RAD).status + effectiveDateTime|issued",
     "status and date of the most recent lab/radiology report only; no name, code, conclusion or value; notes ignored"),
)
NOT_MAPPED = {
    "Observation": "result values: clinical interpretation is out of scope; used only for dataset validation (units, ranges)",
    "Condition": "diagnoses never drive a coordination workflow and are not port facts",
    "MedicationRequest": "medication is clinical; discharge pharmacy status is operational data (staff/ops), not a FHIR inference",
    "Procedure": "historical procedures are not surgery schedules",
    "Claim": "US costs in USD; never converted or presented as INR",
    "ExplanationOfBenefit": "US adjudication data in USD; not an Indian cashless pre-authorisation status",
    "Coverage": "payer category (e.g. government/private) is not an insurance approval status",
    "Practitioner": "not a port field; AskNone's staff directory is separate operational data",
}


class CrossPatientRecord(ValueError):
    """A resource handed to the mapper belongs to a different patient: never map it (isolation)."""


def parse_time(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def fmt(dt: datetime) -> str:
    return dt.astimezone(IST).strftime("%d %b %Y, %H:%M")


def _ref_patient(resource) -> str:
    """The patient reference of a resource ('Patient/<id>' or a urn:uuid), or ''."""
    for key in ("subject", "patient"):
        ref = resource.get(key)
        if isinstance(ref, dict) and isinstance(ref.get("reference"), str):
            return ref["reference"]
    for p in resource.get("participant") or []:          # Appointment.participant[].actor
        actor = (p or {}).get("actor") if isinstance(p, dict) else None
        if isinstance(actor, dict) and str(actor.get("reference", "")).startswith(("Patient/", "urn:uuid:")):
            return actor["reference"]
    return ""


def same_patient(ref: str, patient_id: str) -> bool:
    return ref in (f"Patient/{patient_id}", f"urn:uuid:{patient_id}")


def _resources(resources, rtype, patient_id, skipped):
    out = []
    for r in resources:
        if not isinstance(r, dict) or r.get("resourceType") != rtype:
            continue
        ref = _ref_patient(r)
        if not ref:
            skipped.append(f"{rtype} without a patient reference")
            continue
        if not same_patient(ref, patient_id):
            raise CrossPatientRecord(f"{rtype}/{r.get('id')} belongs to another patient")
        out.append(r)
    return out


def map_visit(resources, patient_id: str, skipped: list) -> list:
    """[(field, value, observed_at_iso, record_ref)] for the visit domain."""
    _count_junk(resources, skipped)
    appts = []
    for a in _resources(resources, "Appointment", patient_id, skipped):
        start = parse_time(a.get("start"))
        if start is None:
            skipped.append("Appointment without a valid start")
            continue
        if a.get("status") in ACTIVE_APPOINTMENT:
            appts.append((start, a))
    if appts:
        start, a = min(appts, key=lambda x: (x[0], str(x[1].get("id"))))
        seen = _last_updated(a) or start.isoformat()
        ref = f"Appointment/{a.get('id')}"
        return [("visit_date", fmt(start), seen, ref), ("appointment_status", ACTIVE_APPOINTMENT[a["status"]], seen, ref)]
    encs = []
    for e in _resources(resources, "Encounter", patient_id, skipped):
        start = parse_time((e.get("period") or {}).get("start"))
        if start is None:
            skipped.append("Encounter without a valid period.start")
            continue
        encs.append((start, e))
    if not encs:
        return []
    start, e = max(encs, key=lambda x: (x[0], str(x[1].get("id"))))
    code = ((e.get("class") or {}).get("code") or "").upper()
    kind = ENCOUNTER_CLASS.get(code, "encounter")
    status = e.get("status") if isinstance(e.get("status"), str) else "unknown"
    seen = _last_updated(e) or ((e.get("period") or {}).get("end") or start.isoformat())
    ref = f"Encounter/{e.get('id')}"
    if status in CURRENT_ENCOUNTER:
        text = f"Recorded as a current {kind} since {fmt(start)}"
    else:
        text = f"No upcoming appointment on record. Last recorded {kind}: {status} ({fmt(start)})"
    return [("visit_date", fmt(start), seen, ref), ("appointment_status", text, seen, ref)]


def map_diagnostics(resources, patient_id: str, skipped: list) -> list:
    _count_junk(resources, skipped)
    reports = []
    for d in _resources(resources, "DiagnosticReport", patient_id, skipped):
        cats = {c.get("code") for cat in (d.get("category") or []) if isinstance(cat, dict)
                for c in (cat.get("coding") or []) if isinstance(c, dict)}
        if not cats & REPORT_CATEGORIES:
            continue
        when = parse_time(d.get("effectiveDateTime")) or parse_time(d.get("issued"))
        if when is None:
            skipped.append("DiagnosticReport without a valid date")
            continue
        reports.append((when, d))
    if not reports:
        return []
    when, d = max(reports, key=lambda x: (x[0], str(x[1].get("id"))))
    status = d.get("status")
    if status in FINAL_REPORT:
        text = (f"The most recent report on record ({fmt(when)}) is complete and available to your doctor. "
                "Only your doctor can explain results.")
    elif status in PENDING_REPORT:
        text = f"The most recent test on record ({fmt(when)}) does not have a final report yet."
    else:                                             # cancelled, entered-in-error, unknown: say nothing about results
        skipped.append(f"DiagnosticReport status {status!r} not mapped")
        return []
    seen = _last_updated(d) or (d.get("issued") or when.isoformat())
    return [("diagnostics_note", text, seen, f"DiagnosticReport/{d.get('id')}")]


def _count_junk(resources, skipped):
    skipped.extend("not a FHIR resource" for r in resources if not (isinstance(r, dict) and isinstance(r.get("resourceType"), str)))


def _last_updated(resource):
    lu = (resource.get("meta") or {}).get("lastUpdated") if isinstance(resource.get("meta"), dict) else None
    return lu if parse_time(lu) else None


MAPPERS = {"visit": map_visit, "diagnostics": map_diagnostics}
