"""A HAND-WRITTEN, Synthea-shaped FHIR R4 fixture for tests (ADR-015). Not Synthea output and not copied from it.

It reproduces the shapes the real Synthea v4.0.0 output was observed to have (16 Dec 2026): transaction bundles, urn:uuid
references, US Core profiles, Synthea identifier system, one clinical-note DiagnosticReport per encounter plus LAB reports,
UCUM quantities, Claims in USD, a payer Coverage. Ten fictional patients aged to pair with the eight AskNone demo patients,
plus two that must stay unlinked. Tests run without Java or a Synthea download.
"""
import json
from datetime import date
from pathlib import Path

SYNTHEA = "https://github.com/synthetichealth/synthea"
# birth dates chosen so that at 15 Dec 2026 the ages are 46, 58, 35, 29, 52, 61, 54, 67 (+ 12 and 88, unlinked)
BIRTHS = ["1980-06-01", "1968-03-10", "1991-01-20", "1997-05-05", "1974-02-02", "1965-07-07", "1972-09-09", "1959-04-04",
          "2014-01-01", "1938-02-02"]


def _pid(i):
    return f"00000000-fixt-0000-0000-{i:012d}"


def bundle(i, broken=None):
    pid = _pid(i)
    subj = {"reference": f"urn:uuid:{pid}"}
    entries = [{"fullUrl": f"urn:uuid:{pid}", "resource": {"resourceType": "Patient", "id": pid, "birthDate": BIRTHS[i],
                                                        "gender": "female" if i % 2 else "male",
                                                        "name": [{"family": f"Fixture{i}", "given": ["Synthetic"]}]}}]
    year = 2026 - (i % 3)
    encs = [(f"enc-{i}-amb", "AMB", f"{year}-03-1{i % 10}T09:00:00+05:30", f"{year}-03-1{i % 10}T09:30:00+05:30")]
    if i in (0, 2, 7):
        encs.append((f"enc-{i}-imp", "IMP", f"{year - 1}-08-01T10:00:00+05:30", f"{year - 1}-08-05T10:00:00+05:30"))
    for eid, cls, start, end in encs:
        entries.append({"fullUrl": f"urn:uuid:{eid}", "resource": {
            "resourceType": "Encounter", "id": eid, "meta": {"profile": ["http://hl7.org/fhir/us/core/StructureDefinition/us-core-encounter"]},
            "identifier": [{"use": "official", "system": SYNTHEA, "value": eid}], "status": "finished",
            "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": cls}, "subject": subj,
            "period": {"start": start, "end": end}}})
        entries.append({"fullUrl": f"urn:uuid:note-{eid}", "resource": {
            "resourceType": "DiagnosticReport", "id": f"note-{eid}", "status": "final",
            "category": [{"coding": [{"system": "http://loinc.org", "code": "34117-2"}, {"system": "http://loinc.org", "code": "51847-2"}]}],
            "subject": subj, "encounter": {"reference": f"urn:uuid:{eid}"}, "effectiveDateTime": start, "issued": start}})
        entries.append({"fullUrl": f"urn:uuid:obs-{eid}", "resource": {
            "resourceType": "Observation", "id": f"obs-{eid}", "status": "final", "subject": subj, "encounter": {"reference": f"urn:uuid:{eid}"},
            "effectiveDateTime": start, "valueQuantity": {"value": 5.4 + i / 10, "unit": "mmol/L", "system": "http://unitsofmeasure.org",
                                                          "code": "mmol/L"}}})
        entries.append({"fullUrl": f"urn:uuid:claim-{eid}", "resource": {
            "resourceType": "Claim", "id": f"claim-{eid}", "status": "active", "patient": subj, "total": {"value": 704.2, "currency": "USD"}}})
    amb = encs[0]
    entries.append({"fullUrl": f"urn:uuid:lab-{i}", "resource": {
        "resourceType": "DiagnosticReport", "id": f"lab-{i}", "status": "final",
        "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v2-0074", "code": "LAB"}]}],
        "code": {"text": "Fixture lab panel"}, "subject": subj, "encounter": {"reference": f"urn:uuid:{amb[0]}"},
        "effectiveDateTime": amb[2], "issued": amb[3]}})
    entries.append({"fullUrl": f"urn:uuid:cov-{i}", "resource": {
        "resourceType": "Coverage", "id": f"cov-{i}", "status": "active", "beneficiary": subj,
        "payor": [{"display": "Fixture Government Payer"}]}})
    b = {"resourceType": "Bundle", "type": "transaction", "entry": entries}
    if broken == "two_patients":
        b["entry"].append(dict(b["entry"][0]))
    if broken == "bad_unit":
        for e in b["entry"]:
            if e["resource"]["resourceType"] == "Observation":
                e["resource"]["valueQuantity"]["system"] = "local"
    if broken == "dangling_encounter":
        for e in b["entry"]:
            if e["resource"]["resourceType"] == "Observation":
                e["resource"]["encounter"] = {"reference": "urn:uuid:no-such-encounter"}
    return b


def write(folder, n=10, broken=None, broken_index=0) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        b = bundle(i, broken if i == broken_index else None)
        (folder / f"Fixture{i}_{_pid(i)}.json").write_text(json.dumps(b), encoding="utf-8")
    if broken == "invalid_json":
        (folder / "Broken_x.json").write_text("{not json", encoding="utf-8")
    return folder


AS_OF_AGES = {i: date(2026, 12, 15).year - int(BIRTHS[i][:4]) for i in range(len(BIRTHS))}


# ---------------------------------------------------------------------------------------------------------------- the hosted demo's cohort (ADR-021)
SNOMED, ADA, LOINC, RXNORM = "http://snomed.info/sct", "http://www.ada.org/cdt", "http://loinc.org", "http://www.nlm.nih.gov/research/umls/rxnorm"
WORDS = {"Fixture check (x)": "Check-up", "Fixture pressure (x)": "High blood pressure", "Fixture pollen (x)": "Grass pollen", "Fixture social (x)": "!social",
         "Fixture scan (x)": "Chest X-ray"}
PIN = {"dataset_id": "asknone-synthea-2026-12-15.1", "synthea": {"version": "fixture"}}


def labels() -> dict:
    from synthetic_env.curate import term_key
    return {term_key(k): v for k, v in WORDS.items()}


def _coded(system, text):
    return {"coding": [{"system": system, "code": "0000", "display": text}], "text": text}


def cohort_bundle(n, pid, extra=()):
    """One invented patient under a cohort id, with everything the curation must keep, reword or leave out."""
    who, subj, enc = f"Kin{chr(97 + n)}{n}", {"reference": f"urn:uuid:{pid}"}, {"reference": f"urn:uuid:e-{pid}"}
    at, cat = "2026-03-10T09:00:00+05:30", lambda c: [{"coding": [{"code": c}]}]
    rs = [{"resourceType": "Patient", "id": pid, "birthDate": f"19{50 + n}-06-01", "gender": "female" if n % 2 else "male", "name": [{"family": f"Fixfam{chr(97 + n)}7", "given": [who]}],
           "address": [{"line": ["1 Secret Street"]}], "telecom": [{"value": "555-0000"}], "identifier": [{"system": "http://hl7.org/fhir/sid/us-ssn", "value": "999-00-0000"}]},
          {"resourceType": "Encounter", "id": f"e-{pid}", "identifier": [{"system": SYNTHEA, "value": pid}], "status": "finished", "class": {"code": "AMB"}, "subject": subj,
           "type": [_coded(SNOMED, "Fixture check (x)")], "period": {"start": at, "end": at}, "serviceProvider": {"display": "A REAL HOSPITAL"},
           "participant": [{"individual": {"display": "Dr. Provider"}}]},
          {"resourceType": "Condition", "id": f"c-{pid}", "subject": subj, "encounter": enc, "code": _coded(SNOMED, "Fixture pressure (x)"), "onsetDateTime": at,
           "clinicalStatus": {"coding": [{"code": "active"}]}},
          {"resourceType": "Condition", "id": f"s-{pid}", "subject": subj, "encounter": enc, "code": _coded(SNOMED, "Fixture social (x)"), "onsetDateTime": at},
          {"resourceType": "AllergyIntolerance", "id": f"a-{pid}", "patient": subj, "code": _coded(SNOMED, "Fixture pollen (x)"), "category": ["environment"], "criticality": "low"},
          {"resourceType": "Medication", "id": f"m-{pid}", "code": _coded(RXNORM, "Fixtamol 10 MG Oral Tablet")},
          {"resourceType": "MedicationRequest", "id": f"r-{pid}", "subject": subj, "encounter": enc, "status": "active", "authoredOn": at, "medicationReference": {"reference": f"urn:uuid:m-{pid}"},
           "dosageInstruction": [{"timing": {"repeat": {"frequency": 2, "period": 1, "periodUnit": "d"}}, "doseAndRate": [{"doseQuantity": {"value": 1}}]}]},
          {"resourceType": "Observation", "id": f"o-{pid}", "status": "final", "subject": subj, "encounter": enc, "category": cat("vital-signs"), "code": _coded(LOINC, "Fixture weight"),
           "effectiveDateTime": at, "valueQuantity": {"value": 70.126, "unit": "kg", "system": "http://unitsofmeasure.org", "code": "kg"}},
          {"resourceType": "Observation", "id": f"q-{pid}", "status": "final", "subject": subj, "encounter": enc, "category": cat("survey"), "code": _coded(LOINC, "Fixture questionnaire"),
           "effectiveDateTime": at, "valueQuantity": {"value": 9, "unit": "{score}", "system": "http://unitsofmeasure.org"}},
          {"resourceType": "DiagnosticReport", "id": f"l-{pid}", "status": "final", "subject": subj, "encounter": enc, "category": cat("LAB"), "code": _coded(LOINC, "Fixture panel"),
           "effectiveDateTime": at, "issued": at, "result": [{"reference": f"urn:uuid:o-{pid}"}, {"reference": f"urn:uuid:q-{pid}"}]},
          {"resourceType": "DiagnosticReport", "id": f"n-{pid}", "status": "final", "subject": subj, "category": cat("34117-2"), "effectiveDateTime": at, "presentedForm": [{"data": "bm90ZQ=="}]},
          {"resourceType": "Procedure", "id": f"p-{pid}", "status": "completed", "subject": subj, "encounter": enc, "code": _coded(SNOMED, "Fixture scan (x)"), "performedPeriod": {"start": at, "end": at}},
          {"resourceType": "Procedure", "id": f"d-{pid}", "status": "completed", "subject": subj, "encounter": enc, "code": _coded(ADA, "Fixture dental code"), "performedPeriod": {"start": at, "end": at}},
          {"resourceType": "Immunization", "id": f"i-{pid}", "status": "completed", "patient": subj, "encounter": enc, "vaccineCode": _coded("http://hl7.org/fhir/sid/cvx", "Fixture vaccine"), "occurrenceDateTime": at},
          *extra]
    return {"resourceType": "Bundle", "type": "transaction", "entry": [{"fullUrl": f"urn:uuid:{r['id']}", "resource": r} for r in rs]}


def write_cohort(folder, extra=()) -> Path:
    from synthetic_env.curate import load_cohort
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for n, x in enumerate(load_cohort()["patients"].values()):
        (folder / f"{x['synthea_id']}.json").write_text(json.dumps(cohort_bundle(n, x["synthea_id"], extra if n == 0 else ())), encoding="utf-8")
    return folder


def build_cohort_source(out, folder, **kw) -> dict:
    from synthetic_env import build
    return build.build_source("hospital-cloud-demo", out, fhir_dir=write_cohort(folder, **kw), synthea_pin=PIN, labels=labels())
