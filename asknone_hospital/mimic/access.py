"""Service-level authorization boundary for the MIMIC-IV Demo test data.

What this is:
* `AccessPolicy` is a server-side grants file (ASKNONE_MIMIC_ACCESS_FILE): which staff user may see which opaque test
  patients (whole patient) or test encounters (one admission only). It is never editable from the UI.
* `ScopedMimicReader` is the only way the UI reads MIMIC records. It is bound to one staff user; the grants are looked up
  in the policy by staff ID (a caller cannot hand in its own grant list), and every call checks the requested patient /
  encounter against that scope BEFORE touching the data. Out of scope -> AccessDenied, whether or not the record exists, so
  the boundary cannot be used to probe which IDs exist. Every decision can be sent to an audit sink (opaque IDs only).
* Deny by default: no policy file, an invalid policy, an unknown staff ID or an empty scope all mean no records.

What this is NOT:
* Authentication. The prototype has no trustworthy staff identity: in the UI the staff ID is SELF-ASSERTED from the policy's
  roster (identity mode "unauthenticated-local-test"), so anyone who can open the page can claim any listed identity. The
  boundary is real; the identity feeding it is not. Genuine access needs hospital staff sign-in (OIDC SSO with MFA) that
  yields the staff ID server-side (SECURITY_AND_PRIVACY.md, ADR-006).
* A sandbox. Any Python code in the same process can still open the SQLite file directly. "Direct service calls cannot
  bypass" means: every public read path of the service checks scope; tests enforce that ui/ never uses MimicReader itself.
"""
import json
import os
import re
from pathlib import Path

from . import ROOT
from .reader import MimicReader

PATIENT_ID = re.compile(r"^MIMIC-P-\d{3,}$")
ENCOUNTER_ID = re.compile(r"^MIMIC-E-\d{4,}$")
STAFF_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
IDENTITY_MODES = {"unauthenticated-local-test"}

IDENTITY_NOTICE = ("The staff identity below is SELF-ASSERTED and NOT authenticated: anyone who can open this page can pick "
                   "any listed identity. It only exercises the authorization boundary (which records each staff user may "
                   "see). Real staff sign-in (hospital SSO/OIDC with MFA) is a missing dependency, so this section must stay "
                   "on a local, internal machine.")
NO_MATCH = "No test patient or admission in your authorised scope has exactly that ID."


class AccessDenied(PermissionError):
    """The requesting staff user is not authorised for this record (or no valid identity/policy exists)."""


class PolicyError(ValueError):
    """The grants file is missing required parts or contains something unexpected. The section then denies everything."""


def policy_path():
    p = os.environ.get("ASKNONE_MIMIC_ACCESS_FILE", "").strip()
    if not p:
        return None
    path = Path(p)
    return path if path.is_absolute() else ROOT / path


class AccessPolicy:
    """Validated grants. Strict: unknown keys or malformed IDs reject the whole policy (fail closed)."""

    def __init__(self, data):
        if not isinstance(data, dict) or set(data) - {"version", "identity", "staff", "note"}:
            raise PolicyError("unexpected top-level keys in the access policy")
        if data.get("version") != 1:
            raise PolicyError("access policy version must be 1")
        if data.get("identity") not in IDENTITY_MODES:
            raise PolicyError(f"identity must be one of {sorted(IDENTITY_MODES)}")
        self.identity = data["identity"]
        staff = data.get("staff")
        if not isinstance(staff, dict) or not staff:
            raise PolicyError("the access policy lists no staff")
        self._staff = {}
        for sid, entry in staff.items():
            if not isinstance(sid, str) or not STAFF_ID.match(sid):
                raise PolicyError("invalid staff ID in the access policy")
            if not isinstance(entry, dict) or set(entry) - {"display_name", "patients", "encounters"}:
                raise PolicyError(f"unexpected keys for staff {sid}")
            name = entry.get("display_name")
            if not isinstance(name, str) or not name.strip():
                raise PolicyError(f"staff {sid} needs a display_name")
            pats, encs = entry.get("patients", []), entry.get("encounters", [])
            if not isinstance(pats, list) or not all(isinstance(x, str) and PATIENT_ID.match(x) for x in pats):
                raise PolicyError(f"staff {sid}: patients must be exact test patient IDs (MIMIC-P-…)")
            if not isinstance(encs, list) or not all(isinstance(x, str) and ENCOUNTER_ID.match(x) for x in encs):
                raise PolicyError(f"staff {sid}: encounters must be exact test encounter IDs (MIMIC-E-…)")
            self._staff[sid] = (name.strip(), frozenset(pats), frozenset(encs))

    @classmethod
    def from_file(cls, path):
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise PolicyError("the access policy file does not exist")
        except (OSError, json.JSONDecodeError):
            raise PolicyError("the access policy file cannot be read as JSON")
        return cls(data)

    @classmethod
    def from_env(cls):
        """The configured policy, or None when ASKNONE_MIMIC_ACCESS_FILE is not set (which means: deny everyone)."""
        path = policy_path()
        return None if path is None else cls.from_file(path)

    def staff(self):
        """[(staff_id, display_name)] in a stable order, for the (self-asserted) identity selector."""
        return sorted((sid, v[0]) for sid, v in self._staff.items())

    def grants(self, staff_id):
        if not isinstance(staff_id, str) or staff_id not in self._staff:
            raise AccessDenied("Unknown or missing staff identity: access denied.")
        return self._staff[staff_id]


def normalise_id(query):
    """Exact-ID normalisation only: trim surrounding whitespace and upper-case. Never partial, fuzzy or numeric matching."""
    return (query or "").strip().upper()


class ScopedMimicReader:
    """MimicReader seen through one staff user's authorised scope. Same method names and arguments as MimicReader."""

    def __init__(self, reader, policy, staff_id, audit=None):
        if not isinstance(reader, MimicReader):
            raise TypeError("ScopedMimicReader needs a MimicReader")
        if not isinstance(policy, AccessPolicy):
            raise AccessDenied("No valid MIMIC access policy is configured: access is denied to everyone.")
        self.display_name, self._patients, self._encounters = policy.grants(staff_id)
        self.staff_id = staff_id
        self.identity = policy.identity
        self._r = reader
        self._audit = audit

    # ------------------------------------------------------------------ scope checks
    @property
    def actor(self):
        return f"{self.display_name} [{self.staff_id}] ({self.identity})"

    def _log(self, action, outcome, tpid=None, teid=None):
        if self._audit:
            self._audit(action=action, outcome=outcome, staff_id=self.staff_id, actor=self.actor,
                        test_patient_id=tpid, test_encounter_id=teid)

    def _deny(self, action, tpid, teid=None):
        self._log(action, "denied", tpid, teid)
        raise AccessDenied("You are not authorised for this test record.")

    def _visible_patients(self):
        owners = {self._r.encounter_owner(e) for e in self._encounters}
        return set(self._patients) | {o for o in owners if o}

    def _check_patient(self, action, tpid):
        if not isinstance(tpid, str) or tpid not in self._visible_patients():
            self._deny(action, tpid)
        self._log(action, "allowed", tpid)

    def _check_patient_level(self, action, tpid):
        """Records that are not tied to one admission need a whole-patient grant (an encounter grant is not enough)."""
        if not isinstance(tpid, str) or tpid not in self._patients:
            self._deny(action, tpid)
        self._log(action, "allowed", tpid)

    def _check_encounter(self, action, tpid, teid):
        ok = isinstance(tpid, str) and isinstance(teid, str) and (tpid in self._patients or teid in self._encounters)
        if not ok:
            self._deny(action, tpid, teid)
        owner = self._r.encounter_owner(teid)
        if owner is not None and owner != tpid:          # authorised for one, asked with another patient's ID
            self._deny(action, tpid, teid)
        self._log(action, "allowed", tpid, teid)

    def scope_summary(self):
        return {"patients": len(self._patients), "encounters": len(self._encounters)}

    # ------------------------------------------------------------------ lookup
    def find(self, query):
        """Exact lookup by test patient ID or test encounter ID within scope.

        Returns {"status": "empty" | "invalid" | "no_match" | "found", "test_patient_id", "test_encounter_id"}.
        "no_match" is returned both for IDs that do not exist and for IDs outside the scope (same answer, so the lookup
        cannot be used to enumerate records); the audit log records which it was."""
        q = normalise_id(query)
        out = {"status": "empty", "test_patient_id": None, "test_encounter_id": None, "query": q}
        if not q:
            return out
        if PATIENT_ID.match(q):
            if q in self._visible_patients():
                if not self._exists_patient(q):         # a grant may name an ID the dataset does not contain
                    self._log("lookup", "not_found", q)
                    return {**out, "status": "no_match"}
                self._log("lookup", "allowed", q)
                return {**out, "status": "found", "test_patient_id": q}
            exists = self._exists_patient(q)
            self._log("lookup", "denied" if exists else "not_found", q)
            return {**out, "status": "no_match"}
        if ENCOUNTER_ID.match(q):
            owner = self._r.encounter_owner(q)
            if owner is not None and (owner in self._patients or q in self._encounters):
                self._log("lookup", "allowed", owner, q)
                return {**out, "status": "found", "test_patient_id": owner, "test_encounter_id": q}
            self._log("lookup", "denied" if owner else "not_found", None, q)
            return {**out, "status": "no_match"}
        self._log("lookup", "invalid")
        return {**out, "status": "invalid"}

    def _exists_patient(self, tpid):
        try:
            self._r.patient(tpid)
            return True
        except KeyError:
            return False

    # ------------------------------------------------------------------ patients and encounters
    def list_patients(self):
        visible = self._visible_patients()
        out = []
        for p in self._r.list_patients():
            if p["test_patient_id"] not in visible:
                continue
            if p["test_patient_id"] not in self._patients:          # encounter-level grant: count only granted admissions
                p = {**p, "admissions": sum(1 for e in self._encounters
                                            if self._r.encounter_owner(e) == p["test_patient_id"]), "scope": "encounter"}
            else:
                p = {**p, "scope": "patient"}
            out.append(p)
        self._log("list_patients", "allowed")
        return out

    def patient(self, tpid):
        self._check_patient("patient", tpid)
        return self._r.patient(tpid)

    def encounters(self, tpid):
        self._check_patient("encounters", tpid)
        encs = self._r.encounters(tpid)
        if tpid in self._patients:
            return encs
        return [e for e in encs if e["test_encounter_id"] in self._encounters]

    def encounter_owner(self, teid):
        """Owner of an encounter, only if that encounter is in scope; otherwise None (same as unknown)."""
        owner = self._r.encounter_owner(teid)
        if owner is not None and (owner in self._patients or teid in self._encounters):
            return owner
        return None

    def has_patient_scope(self, tpid):
        return tpid in self._patients

    # ------------------------------------------------------------------ per-encounter records
    def _enc_call(self, name, tpid, teid, *args, **kw):
        self._check_encounter(name, tpid, teid)
        return getattr(self._r, name)(tpid, teid, *args, **kw)

    def encounter(self, tpid, teid):
        return self._enc_call("encounter", tpid, teid)

    def transfers(self, tpid, teid):
        return self._enc_call("transfers", tpid, teid)

    def services(self, tpid, teid):
        return self._enc_call("services", tpid, teid)

    def icu_stays(self, tpid, teid):
        return self._enc_call("icu_stays", tpid, teid)

    def journey(self, tpid, teid):
        return self._enc_call("journey", tpid, teid)

    def event_counts(self, tpid, teid):
        return self._enc_call("event_counts", tpid, teid)

    def lab_references(self, tpid, teid, limit=200):
        return self._enc_call("lab_references", tpid, teid, limit=limit)

    def lab_records(self, tpid, teid, itemid=None, limit=100, offset=0):
        return self._enc_call("lab_records", tpid, teid, itemid=itemid, limit=limit, offset=offset)

    def lab_tests(self, tpid, teid):
        return self._enc_call("lab_tests", tpid, teid)

    # ------------------------------------------------------------------ patient-level records without an admission
    def labs_without_admission(self, tpid, itemid=None, limit=100, offset=0):
        self._check_patient_level("labs_without_admission", tpid)
        return self._r.labs_without_admission(tpid, itemid=itemid, limit=limit, offset=offset)

    def lab_tests_without_admission(self, tpid):
        self._check_patient_level("lab_tests_without_admission", tpid)
        return self._r.lab_tests_without_admission(tpid)

    def transfers_without_admission(self, tpid):
        self._check_patient_level("transfers_without_admission", tpid)
        return self._r.transfers_without_admission(tpid)

    # ------------------------------------------------------------------ dataset (counts and checksums only, no records)
    def dataset_info(self):
        return self._r.dataset_info()
