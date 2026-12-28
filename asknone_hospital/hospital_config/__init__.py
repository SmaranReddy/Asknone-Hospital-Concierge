"""Hospital capability manifest: the versioned, validated description of ONE hospital (ADR-008).

The coordination core is the same for every hospital. Everything hospital-specific that the core needs lives in a manifest,
`config/hospitals/<hospital-id>/manifest.json`:
- teams and their on-duty contact;
- routing per handoff type (team, priority, accept and resolve SLAs, reason, next step);
- stage owners, escalation chain, thresholds, follow-up days and hospital information;
- which adapter serves each data domain.

What is NOT in a manifest, because it is core safety policy that a hospital must not be able to configure away: danger-sign
vocabulary, clinical/consent/injection patterns (constants.py), the set of handoff types the core raises, and the safety
floor below.

Validation is strict and fails closed. Unknown keys, unknown teams, missing routes and unimplemented adapters are errors, and
every problem is reported at once. Plain Python with no Streamlit, SQLite or web-framework dependency, so a future backend can
reuse it unchanged.

    ASKNONE_HOSPITAL_CONFIG   path to a manifest.json (default: config/hospitals/demo-hospital/manifest.json)
"""
import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path
from types import MappingProxyType

from . import website

ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_MANIFEST = ROOT / "config" / "hospitals" / "demo-hospital" / "manifest.json"
ENV_VAR = "ASKNONE_HOSPITAL_CONFIG"
SCHEMA_VERSION = 1

# Every handoff type the core can raise. A manifest must route exactly these: a missing route would silently fall back, an extra
# one would never be used (and usually means a typo).
CORE_HANDOFF_TYPES = frozenset({
    "urgent_safety_escalation", "symptom_report", "patient_deterioration", "critical_result", "consent_discussion",
    "treatment_decision_question", "clinical_question", "conflicting_information", "human_requested", "insurance_escalation",
    "insurance_enhancement", "insurance_coverage_question", "insurance_preapproval_request", "insurance_followup",
    "billing_explanation", "billing_adjustment_request", "appointment_coordination", "specialty_unclear",
    "multidisciplinary_review", "plan_summary_request", "family_update_request", "identity_verification",
    "doctor_information_request", "doctor_availability", "delay_escalation", "report_delay", "surgery_schedule_query",
    "bed_coordination", "discharge_coordination", "pharmacy_transport", "followup_scheduling", "recovery_followup",
    "missed_followup", "patient_complaint", "patient_distress", "language_support_request", "bill_overrun",
    "affordability_concern", "logistics_request",
    # Raised for a port-backed data domain that is unavailable, stale or staff-entered; routed to the domain's owner team.
    "insurance_information_request", "billing_information_request", "visit_information_request",
    "diagnostics_information_request", "inpatient_information_request", "discharge_information_request",
})
# Safety floor (core policy, not configuration): these must stay URGENT, name a team, and be accepted within the ceiling.
# The ceiling is an engineering guard, not a clinical standard; clinical governance must confirm it (IMPLEMENTATION_STATUS.md).
SAFETY_CRITICAL_TYPES = frozenset({"urgent_safety_escalation", "patient_deterioration", "critical_result"})
SAFETY_ACCEPT_SLA_CEILING_MINUTES = 15
PRIORITIES = ("URGENT", "HIGH", "NORMAL")
CORE_LANGUAGES = ("English", "Hindi")            # languages the templates exist in; English is the fallback
HOSPITAL_INFO_KEYS = ("directions", "accommodation", "visiting_rules", "food")
APPROVAL_STATUSES = ("demo", "draft", "approved")

# Data domains served through ports (asknone_hospital/ports): every hospital-sourced field of the patient record. Journey stage,
# specialty and identity are core; last_doctor_update is clinical narrative, not a port domain (PLATFORM_EVOLUTION_PLAN §9).
DATA_DOMAINS = ("insurance", "billing", "visit", "diagnostics", "inpatient", "discharge")
IMPLEMENTED_ADAPTERS = ("prototype_record", "unavailable", "staff_entered", "synthetic_ops", "synthea_fhir_r4")
# Adapters that serve SYNTHETIC data (demo records, generated sources). A manifest may name them for development and testing;
# production refuses every one of them (production_blockers, the startup guard and the release gate share this set).
SYNTHETIC_ADAPTERS = frozenset({"prototype_record", "synthetic_ops", "synthea_fhir_r4"})
# Adapters that can serve only some domains. Naming one for another domain is a manifest error, not a silent "unavailable"
# (ADR-015: incompatible external data is never forced into a domain).
ADAPTER_DOMAINS = {"synthea_fhir_r4": ("visit", "diagnostics")}
PLANNED_ADAPTERS = ("fhir_r4", "hl7v2_inbox", "vendor_api", "file_import")     # in the architecture plan; no code exists

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
_TOP_KEYS = {"schema_version", "hospital", "config_version", "approval", "languages", "journey", "teams", "routing", "escalation",
             "thresholds", "followup_days", "hospital_info", "data_domains"}
_ROUTE_KEYS = {"team", "priority", "accept_sla_minutes", "resolve_sla_minutes", "reason", "next_step"}
_ROUTE_OPTIONAL = {"team_by_stage"}         # {"1".."8": team}: overrides `team` for those journey stages


class ConfigError(ValueError):
    """The manifest cannot be used. `problems` lists every reason, so one run shows them all."""
    def __init__(self, problems, source=""):
        self.problems = list(problems)
        self.source = str(source)
        super().__init__(f"Hospital manifest {self.source or ''} is invalid: " + "; ".join(self.problems))


class DomainPolicy:
    __slots__ = ("name", "adapter", "owner_team", "max_age_minutes")

    def __init__(self, name, adapter, owner_team, max_age_minutes):
        self.name, self.adapter, self.owner_team, self.max_age_minutes = name, adapter, owner_team, max_age_minutes

    def __repr__(self):
        return f"DomainPolicy({self.name!r}, adapter={self.adapter!r}, owner_team={self.owner_team!r}, max_age={self.max_age_minutes})"


class HospitalConfig:
    """A validated, read-only manifest. Build it with `load()` or `from_dict()`, never by hand."""

    def __init__(self, raw: dict, source: str = ""):
        problems = validate(raw)
        if problems:
            raise ConfigError(problems, source)
        self.source = str(source)
        self.raw = json.loads(json.dumps(raw))                       # private deep copy
        self.fingerprint = fingerprint(raw)
        self.schema_version = raw["schema_version"]
        self.hospital_id = raw["hospital"]["id"]
        self.hospital_name = raw["hospital"]["name"]
        self.config_version = raw["config_version"]
        self.approval = MappingProxyType(dict(raw["approval"]))
        self.languages = tuple(raw["languages"])
        self.stage_owners = MappingProxyType({int(k): v for k, v in raw["journey"]["stage_owners"].items()})
        self.teams = MappingProxyType({name: t["contact"] for name, t in raw["teams"].items()})
        self.profiles = MappingProxyType({k: _route_tuple(r) for k, r in raw["routing"]["handoff_types"].items()})
        self.stage_teams = MappingProxyType({k: MappingProxyType({int(s): t for s, t in r["team_by_stage"].items()})
                                             for k, r in raw["routing"]["handoff_types"].items() if r.get("team_by_stage")})
        self.fallback_profile = _route_tuple(raw["routing"]["fallback"])
        self.escalation_chain = tuple(raw["escalation"]["chain"])
        self.escalated_sla_minutes = raw["escalation"]["escalated_sla_minutes"]
        self.wait_escalation_minutes = raw["thresholds"]["wait_escalation_minutes"]
        self.bill_overrun_percent = raw["thresholds"]["bill_overrun_percent"]
        self.followup_days = tuple(raw["followup_days"])
        self.website = self.raw.get("website")                       # None: this hospital has no website and patient desk (ADR-024)
        self.hospital_info = MappingProxyType(dict(raw["hospital_info"]))
        self.data_domains = MappingProxyType({name: DomainPolicy(name, d["adapter"], d["owner_team"], d.get("max_age_minutes"))
                                              for name, d in raw["data_domains"].items()})

    # -- the accessors core code uses
    def profile(self, handoff_type: str) -> tuple:
        """(team or None, priority, accept-SLA min, resolve-SLA min, reason, next step). None team = the stage owner decides."""
        return self.profiles.get(handoff_type, self.fallback_profile)

    def team_for(self, handoff_type: str, stage: int) -> str:
        """The team a handoff of this type goes to at this journey stage: team_by_stage, else the route's team, else the stage owner."""
        by_stage = self.stage_teams.get(handoff_type)
        if by_stage and stage in by_stage:
            return by_stage[stage]
        return self.profile(handoff_type)[0] or self.stage_owners[stage]

    def contact_for(self, team):
        """The on-duty contact configured for a team, or None (unknown team, or no contact configured)."""
        return self.teams.get(team)

    @property
    def contacts(self) -> tuple:
        return tuple(c for c in self.teams.values() if c)

    def domain(self, name: str) -> DomainPolicy:
        return self.data_domains[name]

    @property
    def approved(self) -> bool:
        return self.approval.get("status") == "approved"

    def label(self) -> str:
        return f"{self.hospital_id} {self.config_version} ({self.approval.get('status')}, {self.fingerprint[:12]})"

    def __repr__(self):
        return f"HospitalConfig({self.label()})"


def _route_tuple(r: dict) -> tuple:
    return (r["team"], r["priority"], r["accept_sla_minutes"], r["resolve_sla_minutes"], r["reason"], r["next_step"])


def fingerprint(raw: dict) -> str:
    """SHA-256 of the canonical JSON: the identity of one exact configuration (recorded with every handoff it routes)."""
    canonical = json.dumps(raw, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------------------------------------------- validation
def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _text(v) -> bool:
    return isinstance(v, str) and v.strip() != ""


def _keys(problems, where, obj, required, optional=()):
    if not isinstance(obj, dict):
        problems.append(f"{where} must be an object")
        return False
    missing = sorted(set(required) - set(obj))
    unknown = sorted(set(obj) - set(required) - set(optional))
    if missing:
        problems.append(f"{where} is missing {missing}")
    if unknown:
        problems.append(f"{where} has unknown keys {unknown}")
    return not missing


def _route(problems, where, r, teams, safety_critical=False):
    if not _keys(problems, where, r, _ROUTE_KEYS, _ROUTE_OPTIONAL):
        return
    team = r["team"]
    if team is not None and team not in teams:
        problems.append(f"{where}.team {team!r} is not a defined team")
    if "team_by_stage" in r:
        by_stage = r["team_by_stage"]
        if not (isinstance(by_stage, dict) and by_stage and set(by_stage) <= {str(i) for i in range(1, 9)}):
            problems.append(f"{where}.team_by_stage must map some of the stages '1' to '8' to teams")
        else:
            for s, t in by_stage.items():
                if t not in teams:
                    problems.append(f"{where}.team_by_stage[{s}] {t!r} is not a defined team")
        if safety_critical:
            problems.append(f"{where}: safety floor: team_by_stage is not allowed (one named team handles every stage)")
    if r["priority"] not in PRIORITIES:
        problems.append(f"{where}.priority must be one of {list(PRIORITIES)}")
    a, res = r["accept_sla_minutes"], r["resolve_sla_minutes"]
    if not (_is_int(a) and a > 0):
        problems.append(f"{where}.accept_sla_minutes must be a positive integer")
    if not (_is_int(res) and res > 0):
        problems.append(f"{where}.resolve_sla_minutes must be a positive integer")
    if _is_int(a) and _is_int(res) and res < a:
        problems.append(f"{where}: resolve SLA is shorter than accept SLA")
    for k in ("reason", "next_step"):
        if not _text(r[k]):
            problems.append(f"{where}.{k} must be non-empty text")
    if safety_critical:
        if r["priority"] != "URGENT":
            problems.append(f"{where}: safety floor: priority must stay URGENT")
        if team is None:
            problems.append(f"{where}: safety floor: a named team is required")
        if _is_int(a) and a > SAFETY_ACCEPT_SLA_CEILING_MINUTES:
            problems.append(f"{where}: safety floor: accept SLA must be at most {SAFETY_ACCEPT_SLA_CEILING_MINUTES} minutes")


def validate(raw) -> list:
    """Every reason this manifest must not be used. Empty list = valid."""
    p = []
    if not _keys(p, "manifest", raw, _TOP_KEYS, {"website"}):
        return p
    if "website" in raw:
        p += website.validate(raw["website"], _text, _keys)
    if raw["schema_version"] != SCHEMA_VERSION:
        p.append(f"schema_version must be {SCHEMA_VERSION}")
    if _keys(p, "hospital", raw["hospital"], {"id", "name"}):
        if not (isinstance(raw["hospital"]["id"], str) and _ID_RE.match(raw["hospital"]["id"])):
            p.append("hospital.id must be lower-case letters, digits and hyphens (2-63 characters)")
        if not _text(raw["hospital"]["name"]):
            p.append("hospital.name must be non-empty text")
    if not _text(raw["config_version"]):
        p.append("config_version must be non-empty text")
    ap = raw["approval"]
    if _keys(p, "approval", ap, {"status", "approved_by", "approved_at"}, {"note"}):
        if ap["status"] not in APPROVAL_STATUSES:
            p.append(f"approval.status must be one of {list(APPROVAL_STATUSES)}")
        if ap["status"] == "approved":
            if not _text(ap["approved_by"]):
                p.append("approval.approved_by is required when status is 'approved'")
            try:
                datetime.fromisoformat(str(ap["approved_at"]))           # a whole ISO date or date-time, not just a valid prefix
            except ValueError:
                p.append("approval.approved_at must be an ISO date when status is 'approved'")
    langs = raw["languages"]
    if not (isinstance(langs, list) and langs and all(l in CORE_LANGUAGES for l in langs) and "English" in langs
            and len(set(langs)) == len(langs)):
        p.append(f"languages must be a list drawn from {list(CORE_LANGUAGES)} that includes English")

    teams = raw["teams"]
    if not (isinstance(teams, dict) and teams):
        p.append("teams must be a non-empty object")
        teams = {}
    for name, t in teams.items():
        if not _text(name):
            p.append("team names must be non-empty text")
        if _keys(p, f"teams[{name!r}]", t, {"contact"}) and not (t["contact"] is None or _text(t["contact"])):
            p.append(f"teams[{name!r}].contact must be text or null")

    if _keys(p, "journey", raw["journey"], {"stage_owners"}):
        owners = raw["journey"]["stage_owners"]
        if not isinstance(owners, dict) or set(owners) != {str(i) for i in range(1, 9)}:
            p.append("journey.stage_owners must have exactly the keys '1' to '8'")
        else:
            for k, v in owners.items():
                if v not in teams:
                    p.append(f"journey.stage_owners[{k}] {v!r} is not a defined team")

    if _keys(p, "routing", raw["routing"], {"fallback", "handoff_types"}):
        _route(p, "routing.fallback", raw["routing"]["fallback"], teams)
        if isinstance(raw["routing"]["fallback"], dict) and raw["routing"]["fallback"].get("team") is None:
            p.append("routing.fallback.team is required")
        types = raw["routing"]["handoff_types"]
        if not isinstance(types, dict):
            p.append("routing.handoff_types must be an object")
        else:
            missing, extra = sorted(CORE_HANDOFF_TYPES - set(types)), sorted(set(types) - CORE_HANDOFF_TYPES)
            if missing:
                p.append(f"routing.handoff_types has no route for {missing}")
            if extra:
                p.append(f"routing.handoff_types has types the core never raises: {extra}")
            for k, r in types.items():
                _route(p, f"routing.handoff_types[{k!r}]", r, teams, safety_critical=k in SAFETY_CRITICAL_TYPES)

    if _keys(p, "escalation", raw["escalation"], {"chain", "escalated_sla_minutes"}):
        chain = raw["escalation"]["chain"]
        if not (isinstance(chain, list) and chain):
            p.append("escalation.chain must be a non-empty list")
        else:
            if len(set(chain)) != len(chain):
                p.append("escalation.chain repeats a team")
            for t in chain:
                if t not in teams:
                    p.append(f"escalation.chain team {t!r} is not a defined team")
        if not (_is_int(raw["escalation"]["escalated_sla_minutes"]) and raw["escalation"]["escalated_sla_minutes"] > 0):
            p.append("escalation.escalated_sla_minutes must be a positive integer")

    if _keys(p, "thresholds", raw["thresholds"], {"wait_escalation_minutes", "bill_overrun_percent"}):
        w, b = raw["thresholds"]["wait_escalation_minutes"], raw["thresholds"]["bill_overrun_percent"]
        if not (_is_int(w) and w > 0):
            p.append("thresholds.wait_escalation_minutes must be a positive integer")
        if not (isinstance(b, (int, float)) and not isinstance(b, bool) and 0 < b <= 100):
            p.append("thresholds.bill_overrun_percent must be a number above 0 and at most 100")

    days = raw["followup_days"]
    if not (isinstance(days, list) and days and all(_is_int(d) and d > 0 for d in days) and days == sorted(set(days))):
        p.append("followup_days must be a non-empty, strictly increasing list of positive integers")

    if _keys(p, "hospital_info", raw["hospital_info"], set(HOSPITAL_INFO_KEYS)):
        for k in HOSPITAL_INFO_KEYS:
            v = raw["hospital_info"][k]
            if not (v is None or _text(v)):
                p.append(f"hospital_info.{k} must be text or null (null = not loaded; the assistant says so)")

    domains = raw["data_domains"]
    if _keys(p, "data_domains", domains, set(DATA_DOMAINS)):
        for name in DATA_DOMAINS:
            d = domains[name]
            where = f"data_domains.{name}"
            if not _keys(p, where, d, {"adapter", "owner_team"}, {"max_age_minutes"}):
                continue
            if d["adapter"] in PLANNED_ADAPTERS:
                p.append(f"{where}.adapter {d['adapter']!r} is not implemented in this build (implemented: {list(IMPLEMENTED_ADAPTERS)})")
            elif d["adapter"] not in IMPLEMENTED_ADAPTERS:
                p.append(f"{where}.adapter {d['adapter']!r} is unknown")
            elif name not in ADAPTER_DOMAINS.get(d["adapter"], DATA_DOMAINS):
                p.append(f"{where}.adapter {d['adapter']!r} cannot serve {name} (it serves {list(ADAPTER_DOMAINS[d['adapter']])})")
            if d["owner_team"] not in teams:
                p.append(f"{where}.owner_team {d['owner_team']!r} is not a defined team")
            age = d.get("max_age_minutes")
            if age is not None and not (_is_int(age) and age > 0):
                p.append(f"{where}.max_age_minutes must be a positive integer or null")
    return p


def production_blockers(cfg: "HospitalConfig", check_self_declared: bool = True) -> list:
    """Why a VALID manifest still must not serve production. Shared by the startup guard, the registry and the release gate.

    The file's own `approval` block is only a declaration (ADR-010): the registry records real approvals, so it passes
    check_self_declared=False and checks its approval records instead."""
    problems = []
    if check_self_declared and not cfg.approved:
        problems.append(f"hospital manifest {cfg.hospital_id} {cfg.config_version}: approval status is {cfg.approval.get('status')!r}, "
                        "not 'approved' (demo roster, SLAs and escalation are not hospital policy)")
    synthetic = sorted(f"{d} ({pol.adapter})" for d, pol in cfg.data_domains.items() if pol.adapter in SYNTHETIC_ADAPTERS)
    if synthetic:
        problems.append(f"a synthetic adapter (demo or generated data, never hospital records) serves data domain(s) {synthetic}")
    return problems


# ---------------------------------------------------------------------------------------------------------------- loading
def from_dict(raw: dict, source: str = "<dict>") -> HospitalConfig:
    return HospitalConfig(raw, source)


def load(path) -> HospitalConfig:
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError([f"cannot read the file ({exc.__class__.__name__})"], path) from None
    except ValueError as exc:
        raise ConfigError([f"not valid JSON ({exc})"], path) from None
    return HospitalConfig(raw, str(path))


def configured_path(env=None) -> Path:
    value = ((env if env is not None else os.environ).get(ENV_VAR) or "").strip()
    return Path(value) if value else DEFAULT_MANIFEST


_cache = {}


def active(env=None) -> HospitalConfig:
    """The manifest this process serves (ASKNONE_HOSPITAL_CONFIG, else the bundled demo). Re-read when the file changes."""
    path = configured_path(env)
    try:
        key = (str(path.resolve()), path.stat().st_mtime_ns)
    except OSError:
        key = (str(path), None)
    if key not in _cache:
        _cache.clear()
        _cache[key] = load(path)
    return _cache[key]


def default() -> HospitalConfig:
    """The bundled demo manifest, whatever ASKNONE_HOSPITAL_CONFIG says (used for the constants.py compatibility names)."""
    return load(DEFAULT_MANIFEST)
