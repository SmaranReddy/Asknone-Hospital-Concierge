"""Hospital configuration governance: propose, gate, approve, activate, roll back (ADR-010).

The manifest file's `approval` block is self-declared: anyone who can edit the file can write "approved". It is therefore NOT
evidence of authorisation. Authorisation lives here, in the hospital's database:

- A version is identified by the SHA-256 fingerprint of its exact content (hospital_config.fingerprint). Approvals and
  activations reference that fingerprint, so approving one text can never approve another. Stored content is re-hashed on
  every load; a mismatch (tampering) makes the version unusable.
- propose: an authenticated staff member with config.propose submits content. It is validated, and the release-gate
  conformance suite runs against a THROWAWAY database (never the live one). The changed sections are recorded for the reviewer.
- approve / reject: config.approve, by someone OTHER than the proposer (four eyes), and only after the gate passed.
- activate: config.activate, an APPROVED version only. Rolling back = activating an earlier approved version; every version is
  retained. The live process picks the new version up on its next request; each change is audited (config.activated).
- Runtime (ASKNONE_CONFIG_SOURCE): 'file' (development default) reads the manifest file; 'registry' (required in production)
  serves only the active registry version, and production additionally requires approvals by a non-demo identity provider,
  which does not exist yet (ADR-009), so production cannot activate configuration today and fails closed.

Default policy choices (founder/hospital decisions, ADR-010): one approver distinct from the proposer for every change; the
roles that may propose, approve and activate (staff/directory.py).
"""
import json
import sqlite3
from datetime import datetime, timezone
from typing import Optional

from . import hospital_config as hc

SOURCES = ("file", "registry")
SENSITIVE_SECTIONS = ("routing", "escalation", "teams", "journey", "data_domains", "thresholds")   # safety, routing, data access

SCHEMA = """
CREATE TABLE IF NOT EXISTS config_versions (
    fingerprint TEXT PRIMARY KEY, hospital_id TEXT NOT NULL, config_version TEXT NOT NULL, content_json TEXT NOT NULL,
    status TEXT NOT NULL, proposed_by TEXT NOT NULL, proposed_by_label TEXT NOT NULL, proposed_at TEXT NOT NULL,
    proposal_note TEXT, gate_passed INTEGER NOT NULL, gate_report_json TEXT NOT NULL, changed_sections_json TEXT NOT NULL,
    base_fingerprint TEXT, decided_at TEXT);
CREATE TABLE IF NOT EXISTS config_approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT, fingerprint TEXT NOT NULL REFERENCES config_versions(fingerprint),
    staff_id TEXT NOT NULL, staff_label TEXT NOT NULL, provider TEXT NOT NULL, decision TEXT NOT NULL, note TEXT,
    decided_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS config_activations (
    id INTEGER PRIMARY KEY AUTOINCREMENT, fingerprint TEXT NOT NULL REFERENCES config_versions(fingerprint),
    hospital_id TEXT NOT NULL, staff_id TEXT NOT NULL, staff_label TEXT NOT NULL, provider TEXT NOT NULL, reason TEXT,
    previous_fingerprint TEXT, activated_at TEXT NOT NULL);
"""


class RegistryError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_schema(con):
    """Statement by statement: executescript() would COMMIT the caller's open transaction."""
    for stmt in SCHEMA.split(";"):
        if stmt.strip():
            con.execute(stmt)


def source(env=None) -> str:
    import os
    from .auth import settings
    env = env if env is not None else os.environ
    default = "registry" if settings.is_production(env) else "file"
    value = (env.get("ASKNONE_CONFIG_SOURCE") or "").strip().lower() or default
    if value not in SOURCES:
        raise settings.StartupError(f"ASKNONE_CONFIG_SOURCE={value!r} is not one of {', '.join(SOURCES)}")
    return value


def changed_sections(old: Optional[dict], new: dict) -> list:
    if old is None:
        return sorted(new)
    return sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))


# ---------------------------------------------------------------------------------------------------------------- reads
def _row_config(row) -> hc.HospitalConfig:
    raw = json.loads(row["content_json"])
    if hc.fingerprint(raw) != row["fingerprint"]:
        raise RegistryError(f"stored configuration {row['fingerprint'][:12]} does not match its fingerprint (tampered or corrupt)")
    return hc.from_dict(raw, f"registry:{row['fingerprint'][:12]}")


def active_row(con, hospital_id: Optional[str] = None):
    ensure_schema(con)
    q = "SELECT * FROM config_activations" + (" WHERE hospital_id=?" if hospital_id else "") + " ORDER BY id DESC LIMIT 1"
    return con.execute(q, (hospital_id,) if hospital_id else ()).fetchone()


def approvals(con, fingerprint: str) -> list:
    ensure_schema(con)
    return [dict(r) for r in con.execute("SELECT * FROM config_approvals WHERE fingerprint=? ORDER BY id", (fingerprint,)).fetchall()]


def runtime_hospital(db_path: str, env=None):
    """(HospitalConfig, []) for the version this process must serve in registry mode, or (None, problems). Fails closed."""
    import os
    from .auth import settings
    env = env if env is not None else os.environ
    try:
        con = sqlite3.connect(db_path, timeout=20)
        con.row_factory = sqlite3.Row
        try:
            act = active_row(con)
            if act is None:
                return None, ["no hospital configuration has been approved and activated in the registry (ADR-010)"]
            row = con.execute("SELECT * FROM config_versions WHERE fingerprint=?", (act["fingerprint"],)).fetchone()
            cfg = _row_config(row)
            ok = [a for a in approvals(con, row["fingerprint"]) if a["decision"] == "APPROVE"]
        finally:
            con.close()
    except (sqlite3.Error, RegistryError, hc.ConfigError) as exc:
        return None, [f"configuration registry: {exc}"]
    problems = []
    if row["status"] != "APPROVED" or not ok:
        problems.append(f"active configuration {cfg.label()} has no recorded approval")
    if settings.is_production(env):
        # Only the hospital's identity provider vouches for approvers in production (ADR-009/010): the approval and the
        # activation must name exactly that issuer. "Not demo" is not enough: a test provider's approvals must not count either.
        from .staff import oidc
        issuer = (env.get("ASKNONE_STAFF_OIDC_ISSUER") or "").strip()
        trusted = f"oidc:{issuer}"
        if not issuer or oidc.is_loopback_or_plain(issuer):
            problems.append("production needs ASKNONE_STAFF_OIDC_ISSUER (the hospital identity provider, HTTPS) to verify who "
                            "approved and activated the configuration")
        elif any(a["provider"] != trusted for a in ok) or act["provider"] != trusted:
            problems.append("production refuses a configuration approved or activated through demo staff sign-in or any identity "
                            "provider other than ASKNONE_STAFF_OIDC_ISSUER (not a hospital-verified identity, ADR-009)")
        problems += [f"production refuses {p}" for p in hc.production_blockers(cfg, check_self_declared=False)]
    return (None if problems else cfg), problems


# ---------------------------------------------------------------------------------------------------------------- lifecycle
class Registry:
    """Lifecycle operations. Every method takes a StaffScope: identity and permission come from the staff session."""

    def __init__(self, store):
        self.store = store
        with store.connect() as con:
            ensure_schema(con)

    def _audit(self, p, event, details, con=None):
        details = {"staff_id": p.staff_id, "session": p.session_ref, **details}
        if con is not None:
            self.store._audit(con, None, None, None, p.label, event, details)
        else:
            self.store.audit(None, None, None, p.label, event, details)

    def versions(self, scope) -> list:
        scope.require("config.view")
        with self.store.connect(write=False) as con:
            rows = [dict(r) for r in con.execute(
                "SELECT * FROM config_versions WHERE hospital_id=? ORDER BY proposed_at DESC, rowid DESC",
                (self.store.hospital.hospital_id,)).fetchall()]
            act = active_row(con, self.store.hospital.hospital_id)
            for r in rows:
                r["approvals"] = approvals(con, r["fingerprint"])
                r["active"] = act is not None and act["fingerprint"] == r["fingerprint"]
                r["changed_sections"] = json.loads(r["changed_sections_json"])
                r.pop("content_json")
        return rows

    def active(self) -> Optional[dict]:
        with self.store.connect(write=False) as con:
            act = active_row(con, self.store.hospital.hospital_id)
            return dict(act) if act else None

    def content(self, scope, fingerprint) -> dict:
        scope.require("config.view")
        with self.store.connect(write=False) as con:
            row = con.execute("SELECT * FROM config_versions WHERE fingerprint=?", (fingerprint,)).fetchone()
        if not row:
            raise RegistryError("unknown configuration version")
        return _row_config(row).raw

    def propose(self, scope, raw: dict, note: str = "") -> dict:
        """Validate, gate on a throwaway database, and store as PROPOSED. Raises ConfigError / RegistryError."""
        from . import conformance
        p = scope.require("config.propose")
        cfg = hc.from_dict(raw, "proposal")                          # raises ConfigError with every problem
        if cfg.hospital_id != self.store.hospital.hospital_id:
            raise RegistryError(f"this database belongs to {self.store.hospital.hospital_id!r}, not {cfg.hospital_id!r}")
        report = [{"name": c.name, "passed": c.passed, "detail": c.detail} for c in conformance.run(cfg)]
        passed = all(c["passed"] for c in report)
        with self.store.connect() as con:
            ensure_schema(con)
            if con.execute("SELECT 1 FROM config_versions WHERE fingerprint=?", (cfg.fingerprint,)).fetchone():
                raise RegistryError("this exact configuration was already proposed")
            act = active_row(con, cfg.hospital_id)
            base = None
            if act:
                base = json.loads(con.execute("SELECT content_json FROM config_versions WHERE fingerprint=?",
                                              (act["fingerprint"],)).fetchone()["content_json"])
            changed = changed_sections(base, cfg.raw)
            con.execute("""INSERT INTO config_versions(fingerprint,hospital_id,config_version,content_json,status,proposed_by,
                proposed_by_label,proposed_at,proposal_note,gate_passed,gate_report_json,changed_sections_json,base_fingerprint)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (cfg.fingerprint, cfg.hospital_id, cfg.config_version,
                         json.dumps(cfg.raw, sort_keys=True, ensure_ascii=False), "PROPOSED", p.staff_id, p.label, _now(), note,
                         1 if passed else 0, json.dumps(report), json.dumps(changed), act["fingerprint"] if act else None))
            self._audit(p, "config.proposed", {"fingerprint": cfg.fingerprint, "config_version": cfg.config_version,
                                               "gate_passed": passed, "changed_sections": changed,
                                               "sensitive": sorted(set(changed) & set(SENSITIVE_SECTIONS))}, con)
        return {"fingerprint": cfg.fingerprint, "gate_passed": passed, "report": report, "changed_sections": changed}

    def _decide(self, scope, fingerprint, decision, note):
        p = scope.require("config.approve")
        with self.store.connect() as con:
            ensure_schema(con)
            row = con.execute("SELECT * FROM config_versions WHERE fingerprint=? AND hospital_id=?",
                              (fingerprint, self.store.hospital.hospital_id)).fetchone()
            if not row:
                raise RegistryError("unknown configuration version")
            if row["status"] != "PROPOSED":
                raise RegistryError(f"version is {row['status']}, not PROPOSED")
            if row["proposed_by"] == p.staff_id:
                raise RegistryError("the proposer cannot approve or reject their own change (four eyes)")
            if decision == "APPROVE" and not row["gate_passed"]:
                raise RegistryError("the release gate failed for this version; it cannot be approved")
            if decision == "APPROVE" and not (note or "").strip():
                raise RegistryError("an approval needs a note: what was reviewed")
            _row_config(row)                                             # tamper check before anyone signs it
            con.execute("""INSERT INTO config_approvals(fingerprint,staff_id,staff_label,provider,decision,note,decided_at)
                VALUES(?,?,?,?,?,?,?)""", (fingerprint, p.staff_id, p.label, p.provider, decision, note, _now()))
            status = "APPROVED" if decision == "APPROVE" else "REJECTED"
            con.execute("UPDATE config_versions SET status=?, decided_at=? WHERE fingerprint=?", (status, _now(), fingerprint))
            self._audit(p, "config.approved" if decision == "APPROVE" else "config.rejected",
                        {"fingerprint": fingerprint, "note": note, "provider": p.provider}, con)
        return True

    def approve(self, scope, fingerprint, note) -> bool:
        return self._decide(scope, fingerprint, "APPROVE", note)

    def reject(self, scope, fingerprint, note="") -> bool:
        return self._decide(scope, fingerprint, "REJECT", note)

    def activate(self, scope, fingerprint, reason: str = "") -> dict:
        """Make an APPROVED version live (also how a rollback is done). Takes effect on the next request."""
        p = scope.require("config.activate")
        with self.store.connect() as con:
            ensure_schema(con)
            row = con.execute("SELECT * FROM config_versions WHERE fingerprint=? AND hospital_id=?",
                              (fingerprint, self.store.hospital.hospital_id)).fetchone()
            if not row:
                raise RegistryError("unknown configuration version")
            if row["status"] != "APPROVED":
                raise RegistryError(f"only an APPROVED version can be activated (this one is {row['status']})")
            _row_config(row)
            prev = active_row(con, row["hospital_id"])
            if prev and prev["fingerprint"] == fingerprint:
                raise RegistryError("this version is already active")
            con.execute("""INSERT INTO config_activations(fingerprint,hospital_id,staff_id,staff_label,provider,reason,
                previous_fingerprint,activated_at) VALUES(?,?,?,?,?,?,?,?)""",
                        (fingerprint, row["hospital_id"], p.staff_id, p.label, p.provider, reason,
                         prev["fingerprint"] if prev else None, _now()))
            self._audit(p, "config.registry_activated", {"fingerprint": fingerprint, "previous": prev["fingerprint"] if prev else None,
                                                         "reason": reason, "provider": p.provider}, con)
        return {"fingerprint": fingerprint, "previous": prev["fingerprint"] if prev else None}
