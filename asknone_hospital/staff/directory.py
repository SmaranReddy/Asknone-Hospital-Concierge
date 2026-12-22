"""Staff directory: who the hospital's staff accounts are, their roles and their teams (ADR-009).

The directory is OPERATIONAL data (people join, leave and move teams every week), so it is not part of the hospital manifest,
which is approved policy. The manifest defines the teams; the directory says who belongs to them; the roster
(`asknone_hospital/roster.py`) says who is on duty when.

Sources:
- demo: `config/hospitals/<id>/staff_directory.json` with `"demo": true`. Fabricated people labelled "(demo)". Refused in production.
- hospital directory (`"demo": false`), used with OIDC sign-in (ADR-009): the same file shape, plus explicit IDENTITY BINDINGS per
  account: `"identities": [{"issuer": "<exact iss>", "subject": "<stable subject>"}]`. A person signs in at the hospital's identity
  provider; AskNone maps the provider's (issuer, subject) to exactly one staff account here. Roles and teams come ONLY from this
  directory: group, role or email claims from the provider are never used for authorisation, and an email alone never maps.

Roles and permissions below are a conservative DEFAULT (ADR-009 "founder decisions"): a hospital may need a different matrix.
"""
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from ..hospital_config import ROOT

ENV_VAR = "ASKNONE_STAFF_DIRECTORY"

# What each role may do. Permissions are checked by StaffScope (the service boundary), never only by hiding a button.
ROLE_PERMISSIONS = {
    # front-line staff: their own teams' requests, and the patients of those requests
    # (prescriptions.read: the doctor-recorded medicine list of those patients, read-only)
    "coordinator": {"handoff.view_team", "handoff.act", "patient.view_assigned", "prescriptions.read"},
    # as coordinator, plus review of AI-drafted clinical content (CLAUDE.md §4.4: only doctor-approved content reaches families),
    # plus recording and stopping prescriptions (prescriptions.write: ONLY doctors; the assistant never prescribes)
    "doctor": {"handoff.view_team", "handoff.act", "patient.view_assigned", "content.review", "prescriptions.read", "prescriptions.write"},
    # every team in the hospital, reassignment, the roster, the scheduler, simulated events (development only) and operations
    "supervisor": {"handoff.view_team", "handoff.view_all", "handoff.act", "handoff.act_any_team", "handoff.reassign_any",
                   "patient.view_all", "audit.view", "ops.view", "scheduler.run", "events.simulate", "roster.manage", "prescriptions.read"},
    # read-only oversight; no patient conversations
    "auditor": {"audit.view", "ops.view", "config.view"},
    # hospital configuration lifecycle (config_registry): propose and activate approved versions / approve them
    "config_editor": {"config.view", "config.propose", "config.activate"},
    "config_approver": {"config.view", "config.approve"},
}
ROLES = tuple(ROLE_PERMISSIONS)
_ID_RE = re.compile(r"^[A-Z]{2}-[A-Z0-9]{2,12}$")


class DirectoryError(ValueError):
    def __init__(self, problems, source=""):
        self.problems = list(problems)
        super().__init__(f"Staff directory {source} is invalid: " + "; ".join(self.problems))


@dataclass(frozen=True)
class StaffAccount:
    staff_id: str
    display_name: str
    roles: tuple
    teams: tuple
    active: bool = True
    identities: tuple = ()          # ((issuer, subject), ...) bound to this account for OIDC sign-in

    @property
    def permissions(self) -> frozenset:
        return frozenset(p for r in self.roles for p in ROLE_PERMISSIONS.get(r, ()))


def permissions_for(roles) -> frozenset:
    return frozenset(p for r in roles for p in ROLE_PERMISSIONS.get(r, ()))


def path_for(hospital, env=None) -> Path:
    value = ((env if env is not None else os.environ).get(ENV_VAR) or "").strip()
    return Path(value) if value else ROOT / "config" / "hospitals" / hospital.hospital_id / "staff_directory.json"


def validate(raw, hospital) -> list:
    """Every reason this directory must not be used with this hospital. Teams must exist in the hospital's manifest."""
    p = []
    if not isinstance(raw, dict) or set(raw) != {"hospital_id", "demo", "staff"}:
        return ["the directory must be an object with exactly hospital_id, demo and staff"]
    if raw["hospital_id"] != hospital.hospital_id:
        p.append(f"hospital_id {raw['hospital_id']!r} is not {hospital.hospital_id!r}")
    if not isinstance(raw["demo"], bool):
        p.append("demo must be true or false")
    seen, bound = set(), {}
    for i, s in enumerate(raw["staff"] if isinstance(raw["staff"], list) else []):
        where = f"staff[{i}]"
        if not isinstance(s, dict) or set(s) - {"staff_id", "display_name", "roles", "teams", "active", "identities"} or \
                not {"staff_id", "display_name", "roles", "teams"} <= set(s):
            p.append(f"{where} must have staff_id, display_name, roles, teams (and optionally active)")
            continue
        if not (isinstance(s["staff_id"], str) and _ID_RE.match(s["staff_id"])):
            p.append(f"{where}.staff_id must look like ST-001")
        elif s["staff_id"] in seen:
            p.append(f"{where}.staff_id {s['staff_id']} repeats")
        seen.add(s.get("staff_id"))
        if not (isinstance(s["display_name"], str) and s["display_name"].strip()):
            p.append(f"{where}.display_name must be text")
        elif raw["demo"] is True and "(demo)" not in s["display_name"]:
            p.append(f"{where}.display_name must be labelled (demo) in a demo directory")
        if not (isinstance(s["roles"], list) and s["roles"] and all(r in ROLES for r in s["roles"])):
            p.append(f"{where}.roles must be a non-empty list drawn from {list(ROLES)}")
        if not isinstance(s["teams"], list) or any(t not in hospital.teams for t in s["teams"]):
            p.append(f"{where}.teams must be teams defined in the hospital manifest")
        if not isinstance(s.get("active", True), bool):
            p.append(f"{where}.active must be true or false")
        idents = s.get("identities", [])
        if not isinstance(idents, list):
            p.append(f"{where}.identities must be a list")
            idents = []
        for j, ident in enumerate(idents):
            if not (isinstance(ident, dict) and set(ident) == {"issuer", "subject"} and all(
                    isinstance(ident[k], str) and ident[k].strip() and ident[k] == ident[k].strip() for k in ident)):
                p.append(f"{where}.identities[{j}] must be {{issuer, subject}} with non-empty text and no surrounding spaces")
                continue
            key = (ident["issuer"], ident["subject"])
            if key in bound:                     # one person, two accounts would defeat four-eyes approval (ADR-010)
                p.append(f"{where}.identities[{j}] is already bound to {bound[key]}: an identity maps to exactly one account")
            bound[key] = s.get("staff_id")
    if not isinstance(raw["staff"], list) or not raw["staff"]:
        p.append("staff must be a non-empty list")
    return p


def load(hospital, env=None):
    """(accounts, demo) from the configured directory file. Raises DirectoryError (fail closed)."""
    path = path_for(hospital, env)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise DirectoryError([f"cannot read the file ({exc.__class__.__name__})"], path) from None
    except ValueError as exc:
        raise DirectoryError([f"not valid JSON ({exc})"], path) from None
    problems = validate(raw, hospital)
    if problems:
        raise DirectoryError(problems, path)
    accounts = [StaffAccount(s["staff_id"], s["display_name"].strip(), tuple(s["roles"]), tuple(s["teams"]), s.get("active", True),
                             tuple((i["issuer"], i["subject"]) for i in s.get("identities", [])))
                for s in raw["staff"]]
    return accounts, raw["demo"]
