"""Curate the EXISTING Synthea dataset for the hosted demo (ADR-021): which patients, and which parts of their records may be shown.

Input is the pinned local dataset (read-only, never changed). Output is a reduced copy of each patient's FHIR resources, with the same resource
ids and the same patient and encounter links. Nothing is added: a field the source does not have stays absent.

What is changed or left out, and why (DEMO_DATA_PROVENANCE.md; every count is in the build report):
- SNOMED CT and ICD-10 content: the code is dropped and the term is replaced by AskNone's own plain-English wording (clinical_labels.json).
  A term without wording FAILS the build, so nothing disappears unnoticed.
- American Dental Association procedure codes and copyrighted questionnaires (PHQ, GAD-7, AUDIT-C, HARK, PRAPARE, Morse ...): left out.
- Social history and abuse findings: left out; coordination staff do not need them.
- Clinical notes, claims, costs, care plans, devices; practitioner, organisation and location names (Synthea uses real Massachusetts
  hospitals); address, telephone, SSN and other identifiers: left out.
RxNorm, LOINC and CVX codes and names are kept, with their notices.
"""
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
SNOMED, ICD10, ADA = "http://snomed.info/sct", "http://hl7.org/fhir/sid/icd-10", "http://www.ada.org/cdt"
KEPT_SYSTEMS = {"http://loinc.org", "http://www.nlm.nih.gov/research/umls/rxnorm", "http://hl7.org/fhir/sid/cvx"}
SERVED = ("Patient", "Encounter", "Condition", "AllergyIntolerance", "MedicationRequest", "Observation", "DiagnosticReport", "Procedure", "Immunization")
NOTE_CATEGORIES = {"34117-2", "51847-2"}


class CurationError(ValueError):
    """The dataset is not the one this cohort was chosen from, or holds a term nobody has reviewed."""


class _Leave(Exception):
    pass


def load_cohort(path=None) -> dict:
    return json.loads(Path(path or HERE / "cohort.json").read_text(encoding="utf-8"))


def load_labels() -> dict:
    return json.loads((HERE / "clinical_labels.json").read_text(encoding="utf-8"))["labels"]


def term_key(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def clean_name(value) -> str:
    """Synthea adds digits to every name part so that it cannot be a real person's; they are dropped for display only."""
    return re.sub(r"\d+", "", str(value or "")).strip()


class _Curator:
    def __init__(self, labels):
        self.labels, self.left_out, self.unknown = labels, Counter(), set()

    def words(self, text):
        label = self.labels.get(term_key(text))
        if label is None:
            self.unknown.add(text)
            raise _Leave("unreviewed term")
        if label.startswith("!"):
            raise _Leave(label[1:])
        return label

    def concept(self, cc):
        """A CodeableConcept as {text, coding?}. Decides by code system; a system nobody has reviewed is refused."""
        codings = [c for c in cc.get("coding") or [] if isinstance(c, dict)]
        systems = {c.get("system") for c in codings}
        text = cc.get("text") or (codings[0].get("display") if codings else None)
        if ADA in systems:
            raise _Leave("ADA dental code")
        if systems & {SNOMED, ICD10}:
            return {"text": self.words(text)}
        if not text or not systems or systems - KEPT_SYSTEMS:
            raise CurationError(f"unreviewed code system: {sorted(map(str, systems))}")
        return {"text": text, "coding": [{k: c[k] for k in ("system", "code") if c.get(k)} for c in codings]}

    def concepts(self, items):
        out = []
        for x in items or []:
            try:
                out.append(self.concept(x))
            except _Leave:
                pass
        return out

    # ---------------------------------------------------------------- one resource
    def resource(self, r, pid, medications):
        t = r["resourceType"]
        out = {"resourceType": t, "id": r["id"], "patient" if t in ("AllergyIntolerance", "Immunization") else "subject": {"reference": f"Patient/{pid}"}}
        enc = (r.get("encounter") or {}).get("reference")
        if enc:
            out["encounter"] = {"reference": "Encounter/" + enc.rsplit(":", 1)[-1].rsplit("/", 1)[-1]}
        for k in ("status", "intent", "clinicalStatus", "verificationStatus", "criticality", "period", "onsetDateTime", "abatementDateTime", "recordedDate",
                  "authoredOn", "effectiveDateTime", "issued", "performedPeriod", "performedDateTime", "occurrenceDateTime"):
            if r.get(k) is not None:
                out[k] = r[k]
        getattr(self, "_" + t.lower())(r, out, medications)
        return out

    def _encounter(self, r, out, _m):
        out["class"] = {"code": (r.get("class") or {}).get("code")}
        out["type"] = self.concepts(r.get("type"))
        if r.get("reasonCode"):
            out["reasonCode"] = self.concepts(r["reasonCode"])

    def _condition(self, r, out, _m):
        out["code"] = self.concept(r["code"])

    def _procedure(self, r, out, _m):
        out["code"] = self.concept(r["code"])

    def _immunization(self, r, out, _m):
        out["vaccineCode"] = self.concept(r["vaccineCode"])

    def _allergyintolerance(self, r, out, _m):
        out["code"] = self.concept(r["code"])
        if r.get("category"):
            out["category"] = r["category"]

    def _medicationrequest(self, r, out, medications):
        cc = r.get("medicationCodeableConcept") or medications.get((r.get("medicationReference") or {}).get("reference", "").rsplit(":", 1)[-1])
        if not cc:
            raise CurationError(f"MedicationRequest/{r['id']} names no medicine")
        out["medicationCodeableConcept"] = self.concept(cc)
        if r.get("reasonCode"):
            out["reasonCode"] = self.concepts(r["reasonCode"])
        doses = []
        for d in r.get("dosageInstruction") or []:
            x = {k: d[k] for k in ("asNeededBoolean", "timing") if d.get(k) is not None}
            if d.get("text"):
                x["text"] = self.words(d["text"])
            q = next((a["doseQuantity"] for a in d.get("doseAndRate") or [] if a.get("doseQuantity")), None)
            if q:
                x["doseQuantity"] = {"value": q.get("value")}
            doses.append(x)
        if doses:
            out["dosageInstruction"] = doses

    def _observation(self, r, out, _m):
        cats = {c.get("code") for cat in r.get("category") or [] for c in cat.get("coding") or []}
        if "survey" in cats:
            raise _Leave("questionnaire")
        out["category"] = [{"coding": [{"code": c}]} for c in sorted(filter(None, cats))]
        out["code"] = self.concept(r["code"])
        self._value(r, out)
        if r.get("component"):
            out["component"] = []
            for c in r["component"]:
                part = {"code": self.concept(c["code"])}
                self._value(c, part)
                out["component"].append(part)

    def _value(self, r, out):
        if r.get("valueQuantity"):
            out["valueQuantity"] = {k: r["valueQuantity"][k] for k in ("value", "unit") if k in r["valueQuantity"]}
        elif r.get("valueCodeableConcept"):
            out["valueCodeableConcept"] = self.concept(r["valueCodeableConcept"])
        elif r.get("valueString"):
            out["valueString"] = r["valueString"]

    def _diagnosticreport(self, r, out, _m):
        cats = {c.get("code") for cat in r.get("category") or [] for c in cat.get("coding") or []}
        if cats & NOTE_CATEGORIES:
            raise _Leave("clinical note")
        if not cats & {"LAB", "RAD"}:
            raise _Leave("questionnaire")
        out["category"] = [{"coding": [{"code": c}]} for c in sorted(cats)]
        out["code"] = self.concept(r["code"])
        out["result"] = [{"reference": "Observation/" + x["reference"].rsplit(":", 1)[-1]} for x in r.get("result") or [] if x.get("reference")]


def curate(records, cohort, dataset_id=None, labels=None) -> tuple:
    """({asknone id: [resource, ...]}, report). Resources keep the dataset's ids; the patient is first."""
    if dataset_id is not None and dataset_id != cohort["dataset_id"]:
        raise CurationError(f"the cohort was chosen from {cohort['dataset_id']}, not {dataset_id}")
    c, out = _Curator(load_labels() if labels is None else labels), {}
    by_id = {r.patient_id: r for r in records}
    missing = sorted(p for p, x in cohort["patients"].items() if x["synthea_id"] not in by_id)
    if missing:
        raise CurationError(f"patients missing from the Synthea dataset: {', '.join(missing)}")
    for pid, spec in sorted(cohort["patients"].items()):
        rec = by_id[spec["synthea_id"]]
        name = (rec.patient.get("name") or [{}])[0]
        kept = [{"resourceType": "Patient", "id": rec.patient_id, "gender": rec.gender, "birthDate": rec.birth_date.isoformat(),
                 "name": [{"given": [clean_name((name.get("given") or [""])[0])], "family": clean_name(name.get("family"))}]}]
        for t in SERVED[1:]:
            for r in rec.resources.get(t, []):
                try:
                    kept.append(c.resource(r, rec.patient_id, rec.medications))
                except _Leave as why:
                    c.left_out[f"{t}: {why}"] += 1
        obs = {f"Observation/{r['id']}" for r in kept if r["resourceType"] == "Observation"}
        for r in kept:
            if r["resourceType"] == "DiagnosticReport":
                r["result"] = [x for x in r["result"] if x["reference"] in obs]
        out[pid] = kept
    if c.unknown:
        raise CurationError(f"{len(c.unknown)} terms have no reviewed wording in clinical_labels.json: " + "; ".join(sorted(c.unknown)[:8]))
    return out, {"left_out": dict(sorted(c.left_out.items())), "kept": dict(sorted(Counter(r["resourceType"] for rs in out.values() for r in rs).items()))}
