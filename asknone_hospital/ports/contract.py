"""Port contract checks: every adapter must pass these before a manifest may name it (release gate, tests).

Run against synthetic records only. A future hospital adapter (FHIR, HL7 v2, vendor API, file import) must pass the same checks
against recorded sandbox fixtures before it can become an active source (architecture plan §3).
"""
import copy

from . import AVAILABLE, DOMAIN_FIELDS, STATUSES, DomainResult, Fact

SYNTHETIC_FULL = {
    "id": "PT-CONTRACT", "updated_at": "2026-12-01T09:00:00+00:00",
    "insurance_status": "Pre-approval pending (synthetic)", "insurance_detail": "Synthetic detail", "estimate_inr": 100000,
    "running_bill_inr": 50000, "bill_note": "Synthetic note",
    "facts": {"insurance_missing_docs": ["Synthetic letter"], "deposit_inr": 10000, "package_inclusions": ["Room"],
              "package_exclusions": ["Implant"], "room_rent_note": "Synthetic room note", "unrelated_fact": "keep"},
}
SYNTHETIC_EMPTY = {"id": "PT-CONTRACT-EMPTY", "facts": {}}


def contract_problems(adapter) -> list:
    """Every way this adapter breaks the port contract. Empty list = passes."""
    problems = []
    name = getattr(adapter, "name", None)
    if not isinstance(name, str) or not name:
        return ["adapter has no name"]
    for domain, spec in DOMAIN_FIELDS.items():
        owned = set(spec["columns"]) | set(spec["facts"])
        for label, record in (("full", SYNTHETIC_FULL), ("empty", SYNTHETIC_EMPTY)):
            before = copy.deepcopy(record)
            try:
                r = adapter.read(domain, record)
            except Exception as exc:
                problems.append(f"{name}/{domain}/{label}: raised {exc.__class__.__name__} (must report a status instead)")
                continue
            where = f"{name}/{domain}/{label}"
            if record != before:
                problems.append(f"{where}: modified the input record")
            if not isinstance(r, DomainResult):
                problems.append(f"{where}: did not return a DomainResult")
                continue
            if r.domain != domain:
                problems.append(f"{where}: reported domain {r.domain!r}")
            if r.adapter != name:
                problems.append(f"{where}: reported adapter {r.adapter!r}")
            if r.status not in STATUSES:
                problems.append(f"{where}: unknown status {r.status!r}")
            if r.status != AVAILABLE and r.facts:
                problems.append(f"{where}: returned facts with status {r.status!r}")
            if r.status != AVAILABLE and not r.reason:
                problems.append(f"{where}: status {r.status!r} without a reason")
            for f in r.facts:
                if not isinstance(f, Fact):
                    problems.append(f"{where}: a fact is not a Fact")
                    continue
                if f.domain != domain or f.field not in owned:
                    problems.append(f"{where}: reported field {f.field!r} outside its domain")
                if not f.source or not f.verification:
                    problems.append(f"{where}: fact {f.field!r} has no source or verification status")
                if f.value is None:
                    problems.append(f"{where}: fact {f.field!r} has no value (omit missing values; never report None as a fact)")
            if label == "full" and r.status == AVAILABLE and any(f.observed_at is None for f in r.facts):
                problems.append(f"{where}: facts have no observed time although the record has one")
    return problems
