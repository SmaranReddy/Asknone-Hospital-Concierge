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
