"""Read Synthea FHIR R4 transaction bundles into per-patient records, reporting every structural problem (ADR-015).

Only what the environment needs is kept per patient: the Patient resource and the resource types listed in KEEP (the adapter
maps Encounter, Appointment and DiagnosticReport; the validator also inspects Observation, Claim and Coverage). The importer
never repairs a record: problems are listed and the record is excluded if it cannot be trusted (no Patient, two Patients).
"""
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

KEEP = ("Encounter", "DiagnosticReport", "Observation", "Claim", "ExplanationOfBenefit", "Coverage", "Condition",
        "MedicationRequest", "Procedure", "AllergyIntolerance", "Immunization")
SERVED = ("Encounter", "DiagnosticReport")         # copied into the hospital source (the adapter reads these)


@dataclass
class PatientRecord:
    patient_id: str
    birth_date: date
    gender: str
    file: str
    resources: dict = field(default_factory=dict)  # type -> [resource]
    patient: dict = field(default_factory=dict)    # the Patient resource
    medications: dict = field(default_factory=dict)  # Medication id -> code (some requests refer to one)

    def age_at(self, when: datetime) -> int:
        d = when.date()
        return d.year - self.birth_date.year - ((d.month, d.day) < (self.birth_date.month, self.birth_date.day))

    def has_inpatient_history(self) -> bool:
        return any((e.get("class") or {}).get("code") == "IMP" for e in self.resources.get("Encounter", []))


def load(fhir_dir) -> tuple:
    """(records sorted by patient id, problems, stats). Files are read in sorted order (deterministic)."""
    records, problems = [], []
    stats = {"bundles": 0, "resources": 0, "by_type": {}}
    seen_ids = {}
    for path in sorted(Path(fhir_dir).glob("*.json")):
        if path.name.startswith(("hospitalInformation", "practitionerInformation")):
            continue
        stats["bundles"] += 1
        try:
            bundle = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            problems.append(f"{path.name}: not valid JSON")
            continue
        if not isinstance(bundle, dict) or bundle.get("resourceType") != "Bundle" or not isinstance(bundle.get("entry"), list):
            problems.append(f"{path.name}: not a FHIR Bundle with entries")
            continue
        resources = [e.get("resource") for e in bundle["entry"] if isinstance(e, dict) and isinstance(e.get("resource"), dict)]
        patients = [r for r in resources if r.get("resourceType") == "Patient"]
        if len(patients) != 1:
            problems.append(f"{path.name}: {len(patients)} Patient resources (expected exactly 1); bundle excluded")
            continue
        p = patients[0]
        try:
            birth = date.fromisoformat(p.get("birthDate", ""))
        except ValueError:
            problems.append(f"{path.name}: Patient without a valid birthDate; bundle excluded")
            continue
        rec = PatientRecord(str(p.get("id")), birth, str(p.get("gender") or "unknown"), path.name, patient=p)
        for r in resources:
            rtype, rid = r.get("resourceType"), r.get("id")
            stats["resources"] += 1
            stats["by_type"][rtype] = stats["by_type"].get(rtype, 0) + 1
            key = (rtype, rid)
            if key in seen_ids:
                problems.append(f"{path.name}: duplicate {rtype}/{rid} (also in {seen_ids[key]})")
                continue
            seen_ids[key] = path.name
            if rtype == "Medication":
                rec.medications[str(rid)] = r.get("code")
            if rtype in KEEP:
                rec.resources.setdefault(rtype, []).append(r)
        records.append(rec)
    records.sort(key=lambda r: r.patient_id)
    stats["by_type"] = dict(sorted(stats["by_type"].items()))
    return records, problems, stats


def link_patients(records, demo_ages: dict, stages: dict, as_of: datetime, tolerance_years: int = 3) -> tuple:
    """Deterministic pairing of AskNone demo patients with Synthea patients of a similar age (within `tolerance_years`).

    Demo patients are paired oldest-first; among candidates the smallest age gap wins, then (for stages 5-8) a patient with
    inpatient history, then the Synthea id. Unmatched demo patients are reported, never forced. Returns (links, unmatched)."""
    free = list(records)
    links, unmatched = {}, []
    for pid in sorted(demo_ages, key=lambda k: (-demo_ages[k], k)):
        want = demo_ages[pid]
        cands = [r for r in free if abs(r.age_at(as_of) - want) <= tolerance_years]
        if not cands:
            unmatched.append(pid)
            continue
        best = min(cands, key=lambda r: (abs(r.age_at(as_of) - want), not (stages.get(pid, 0) >= 5 and r.has_inpatient_history()),
                                         r.patient_id))
        free.remove(best)
        links[pid] = best
    return links, unmatched
