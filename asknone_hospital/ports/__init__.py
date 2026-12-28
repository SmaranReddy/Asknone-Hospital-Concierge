"""Data ports: how the coordination core reads hospital facts, with provenance (ADR-008).

An adapter REPORTS facts and where they came from. It never decides what they mean, who owns an issue or what the family is
told; the core does (architecture plan §3). The hospital manifest names the adapter for each data domain.

Adapters in this build:
- prototype_record: the synthetic fields in AskNone's own `patients` table, labelled verification='synthetic'. They are
  demo data, never hospital records; production refuses this adapter (auth/settings.validate_startup).
- unavailable: the hospital cannot provide this domain. The core says so and routes the question to the domain's owner team.
- staff_entered: a person supplies the answer. The core opens an owned staff task and the person replies in free text. For
  billing and insurance a person never types a value that becomes a structured fact (ADR-003 D8).
- synthetic_ops / synthea_fhir_r4 (ports/synthetic_source.py, ADR-015): read a generated, read-only SYNTHETIC hospital source
  (operational exports and Synthea FHIR R4 resources) so the contract, freshness and failure paths are exercised end to end.
  verification='synthetic'; production refuses them (hospital_config.SYNTHETIC_ADAPTERS).
Known but not implemented: fhir_r4, hl7v2_inbox, vendor_api, file_import (hospital_config.PLANNED_ADAPTERS; manifests naming
them are rejected).

Failure is closed: an adapter that raises, returns the wrong shape, or reports facts it does not own is treated as unavailable.
When a domain has a freshness limit, a value older than the limit (or with no observation time) is stale and is not used.
"""
import logging
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

from .. import clock
from ..hospital_config import DATA_DOMAINS

log = logging.getLogger("asknone.ports")

FUTURE_SKEW = timedelta(minutes=5)       # tolerated clock difference between a source and AskNone
AVAILABLE, STALE, UNAVAILABLE, STAFF_TASK = "available", "stale", "unavailable", "staff_task"
STATUSES = (AVAILABLE, STALE, UNAVAILABLE, STAFF_TASK)

# Which record fields belong to each domain: columns of `patients`, and keys of patient_facts (patient["facts"]).
DOMAIN_FIELDS = {
    "insurance": {"columns": ("insurance_status", "insurance_detail"), "facts": ("insurance_missing_docs",)},
    "billing": {"columns": ("estimate_inr", "running_bill_inr", "bill_note"),
                "facts": ("deposit_inr", "package_inclusions", "package_exclusions", "room_rent_note")},
    # Grouped by the source system / desk that would provide them in a hospital (OPD queue, LIS/RIS, ADT/OT, discharge/pharmacy).
    "visit": {"columns": ("appointment_status", "visit_date", "next_update"), "facts": ("queue_note", "delay_minutes")},
    "diagnostics": {"columns": (), "facts": ("diagnostics_note",)},
    "inpatient": {"columns": (), "facts": ("bed_note", "surgery_note")},
    "discharge": {"columns": (), "facts": ("pharmacy_note",)},
}
assert set(DOMAIN_FIELDS) == set(DATA_DOMAINS)


@dataclass(frozen=True)
class Fact:
    domain: str
    field: str
    value: object
    source: str            # where the value came from (system or adapter)
    verification: str      # e.g. 'synthetic' (demo data); a hospital adapter would report e.g. 'source_system'
    observed_at: Optional[str]


@dataclass(frozen=True)
class DomainResult:
    domain: str
    adapter: str
    status: str
    facts: tuple = field(default_factory=tuple)
    source: Optional[str] = None
    verification: Optional[str] = None
    observed_at: Optional[str] = None
    reason: str = ""


class PrototypeRecordAdapter:
    name = "prototype_record"
    source = "asknone_prototype_record"
    verification = "synthetic"

    def read(self, domain: str, record: dict) -> DomainResult:
        spec = DOMAIN_FIELDS[domain]
        observed = record.get("updated_at")
        facts = []
        for col in spec["columns"]:
            if record.get(col) is not None:
                facts.append(Fact(domain, col, record[col], self.source, self.verification, observed))
        stored = record.get("facts") or {}
        for key in spec["facts"]:
            if stored.get(key) is not None:
                facts.append(Fact(domain, key, stored[key], self.source, self.verification, observed))
        # No facts is still AVAILABLE: the source answered, and nothing is recorded ("not recorded" != "cannot see").
        return DomainResult(domain, self.name, AVAILABLE, tuple(facts), self.source, self.verification, observed)


class UnavailableAdapter:
    name = "unavailable"

    def read(self, domain: str, record: dict) -> DomainResult:
        return DomainResult(domain, self.name, UNAVAILABLE, reason="the hospital provides no source for this domain")


class StaffEnteredAdapter:
    name = "staff_entered"

    def read(self, domain: str, record: dict) -> DomainResult:
        return DomainResult(domain, self.name, STAFF_TASK, reason="a person answers this; it is never stored as a structured fact")


from .synthetic_source import SyntheaFhirR4Adapter, SyntheticOpsAdapter  # noqa: E402  (needs the classes above)

ADAPTERS = {a.name: a for a in (PrototypeRecordAdapter(), UnavailableAdapter(), StaffEnteredAdapter(), SyntheticOpsAdapter(),
                                SyntheaFhirR4Adapter())}


def _parse(ts):
    try:
        dt = datetime.fromisoformat(str(ts))
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _owned(result: DomainResult, domain: str) -> bool:
    spec = DOMAIN_FIELDS[domain]
    allowed = set(spec["columns"]) | set(spec["facts"])
    return all(isinstance(f, Fact) and f.domain == domain and f.field in allowed and f.source and f.verification for f in result.facts)


# Integration health, per (adapter, domain): how reads ended in THIS process (ADR-013). Counts only, never values; not
# persisted (a multi-process deployment needs a metrics backend). "failed" = the adapter raised or returned an invalid result.
HEALTH: dict = {}
HEALTH_BY_HOSPITAL: dict = {}             # the same counts per hospital, for a process that serves several (ADR-022)
_HEALTH_LOCK = threading.Lock()


def read_domain(policy, record: dict, now: Optional[datetime] = None, adapters=None, hospital_id: Optional[str] = None) -> DomainResult:
    """Read one domain through its configured adapter. Never raises: any failure is reported as UNAVAILABLE.

    `hospital_id` is passed only to tenant-aware adapters (`tenant_aware = True`), which must refuse a source built for another
    hospital; other adapters keep the original read(domain, record) signature."""
    result = _read_domain(policy, record, now, adapters, hospital_id)
    outcome = "failed" if result.reason.startswith(("adapter error", "adapter returned", "adapter not available")) else result.status
    with _HEALTH_LOCK:
        HEALTH.setdefault((policy.adapter, policy.name), Counter())[outcome] += 1
        HEALTH_BY_HOSPITAL.setdefault(hospital_id, {}).setdefault((policy.adapter, policy.name), Counter())[outcome] += 1
    return result


def _read_domain(policy, record: dict, now: Optional[datetime] = None, adapters=None, hospital_id=None) -> DomainResult:
    adapters = ADAPTERS if adapters is None else adapters
    domain = policy.name
    adapter = adapters.get(policy.adapter)
    if adapter is None:
        return DomainResult(domain, policy.adapter, UNAVAILABLE, reason="adapter not available in this build")
    try:
        if getattr(adapter, "tenant_aware", False):
            result = adapter.read(domain, dict(record), hospital_id=hospital_id)
        else:
            result = adapter.read(domain, dict(record))
    except Exception as exc:                                     # never let an integration failure become a guess or a crash
        log.warning("adapter %s failed for domain %s: %s", policy.adapter, domain, exc.__class__.__name__)
        return DomainResult(domain, policy.adapter, UNAVAILABLE, reason=f"adapter error ({exc.__class__.__name__})")
    if (not isinstance(result, DomainResult) or result.domain != domain or result.adapter != policy.adapter
            or result.status not in STATUSES or not _owned(result, domain)):
        log.warning("adapter %s returned an invalid result for domain %s", policy.adapter, domain)
        return DomainResult(domain, policy.adapter, UNAVAILABLE, reason="adapter returned an invalid result")
    if result.status != AVAILABLE and result.facts:
        return DomainResult(domain, policy.adapter, UNAVAILABLE, reason="adapter returned facts with a non-available status")
    if result.status == AVAILABLE and policy.max_age_minutes:
        observed = _parse(result.observed_at)
        current = now or clock.now()                    # the coordination clock: real time unless a simulation is configured (ADR-016)
        if observed is None or current - observed > timedelta(minutes=policy.max_age_minutes):
            return DomainResult(domain, policy.adapter, STALE, source=result.source, verification=result.verification,
                                observed_at=result.observed_at, reason=f"older than {policy.max_age_minutes} min or undated")
        if observed - current > FUTURE_SKEW:            # a clock-skewed or mis-stamped source would otherwise never go stale (ADR-015)
            return DomainResult(domain, policy.adapter, STALE, source=result.source, verification=result.verification,
                                observed_at=result.observed_at, reason="observation time is in the future")
    return result


def governed_view(patient: dict, hospital, now: Optional[datetime] = None, adapters=None) -> dict:
    """The patient record as the core may use it this turn: every port-backed field comes from its domain's adapter.

    Fields of a domain that is not AVAILABLE are blanked, so no handler, summary or records snapshot can show them.
    `view['data_domains'][domain]` carries the status and provenance. The stored record is not modified.
    """
    view = dict(patient)
    view["facts"] = dict(patient.get("facts") or {})
    domains = {}
    for domain in DATA_DOMAINS:
        spec = DOMAIN_FIELDS[domain]
        policy = hospital.domain(domain)
        result = read_domain(policy, patient, now, adapters, hospital_id=hospital.hospital_id)
        for col in spec["columns"]:
            view[col] = None
        for key in spec["facts"]:
            view["facts"].pop(key, None)
        if result.status == AVAILABLE:
            for f in result.facts:
                if f.field in spec["columns"]:
                    view[f.field] = f.value
                else:
                    view["facts"][f.field] = f.value
        domains[domain] = {"status": result.status, "adapter": result.adapter, "source": result.source,
                           "verification": result.verification, "observed_at": result.observed_at,
                           "owner_team": policy.owner_team, "reason": result.reason}
    view["data_domains"] = domains
    return view


def domain_status(patient: dict, domain: str) -> str:
    """Status of a domain in a governed view. Fails closed: a record that was never governed (no `data_domains`), or a domain the
    view does not describe, is UNAVAILABLE, so a caller that forgot `governed_view` can never present raw values as current."""
    return ((patient.get("data_domains") or {}).get(domain) or {}).get("status", UNAVAILABLE)
