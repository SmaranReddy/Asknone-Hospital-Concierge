"""Verified attendant (family) delegations.

A delegation says: this attendant, identified by a mobile number the hospital has verified, may act for this patient with these
permissions until this time, unless revoked. It is created by staff after the hospital verifies the relationship (or by the
development seed script, for fabricated data only). A name or a claimed relationship typed into the chat never creates one.

Permissions:
  chat         sign in, read the patient's AskNone conversations and send messages for them (required)
  view_record  see record details (appointment, insurance, bill, next update) and the remembered administrative facts
"""
import json
from datetime import datetime, timezone

from .phone import mask_phone, normalise_phone

PERMISSIONS = ("chat", "view_record")


def _iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _row(r) -> dict:
    d = dict(r)
    d["permissions"] = tuple(json.loads(d["permissions"] or "[]"))
    return d


def _validate_permissions(permissions) -> list:
    perms = sorted(set(permissions or ()))
    unknown = [p for p in perms if p not in PERMISSIONS]
    if unknown:
        raise ValueError(f"unknown permission(s): {unknown}")
    if "chat" not in perms:
        raise ValueError("a delegation needs the 'chat' permission")
    return perms


def create_delegation(store, patient_id: str, attendant_phone: str, attendant_name: str, permissions, verified_by: str,
                      relationship: str = None, expires_at: datetime = None, verification_note: str = None, now: datetime = None) -> int:
    phone = normalise_phone(attendant_phone)
    name = " ".join((attendant_name or "").split())
    if not name:
        raise ValueError("attendant name is required")
    if not (verified_by or "").strip():
        raise ValueError("verified_by is required: a delegation records who verified the relationship")
    perms = _validate_permissions(permissions)
    now = now or datetime.now(timezone.utc)
    if expires_at is not None and expires_at <= now:
        raise ValueError("expires_at is in the past")
    if store.get_patient(patient_id) is None:
        raise KeyError(f"unknown patient {patient_id}")
    with store.connect() as con:
        cur = con.execute(
            "INSERT INTO patient_delegations(patient_id,attendant_phone,attendant_name,relationship,permissions,verified_by,"
            "verification_note,created_at,expires_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (patient_id, phone, name, relationship, json.dumps(perms), verified_by.strip(), verification_note, _iso(now),
             _iso(expires_at) if expires_at else None))
        did = cur.lastrowid
        store._audit(con, patient_id, None, None, verified_by.strip(), "delegation.created",
                     {"delegation_id": did, "attendant": mask_phone(phone), "permissions": perms,
                      "expires_at": _iso(expires_at) if expires_at else None})
    return did


def revoke_delegation(store, delegation_id: int, revoked_by: str, reason: str = "", now: datetime = None) -> bool:
    now = now or datetime.now(timezone.utc)
    with store.connect() as con:
        row = con.execute("SELECT patient_id FROM patient_delegations WHERE id=?", (delegation_id,)).fetchone()
        cur = con.execute("UPDATE patient_delegations SET revoked_at=?, revoked_by=?, revoke_reason=? WHERE id=? AND revoked_at IS NULL",
                          (_iso(now), revoked_by, reason or None, delegation_id))
        if cur.rowcount != 1:
            return False
        # Open sessions that rely on this delegation end immediately, not at their next expiry.
        con.execute("UPDATE auth_sessions SET ended_at=?, end_reason='delegation_revoked' WHERE delegation_id=? AND ended_at IS NULL",
                    (_iso(now), delegation_id))
        store._audit(con, row["patient_id"], None, None, revoked_by, "delegation.revoked",
                     {"delegation_id": delegation_id, "reason": reason or None})
    return True


def get_delegation(store, delegation_id: int):
    with store.connect(False) as con:
        r = con.execute("SELECT * FROM patient_delegations WHERE id=?", (delegation_id,)).fetchone()
    return _row(r) if r else None


def is_active(delegation: dict, now: datetime = None) -> bool:
    if not delegation or delegation.get("revoked_at"):
        return False
    if delegation.get("expires_at"):
        now = now or datetime.now(timezone.utc)
        return _iso(now) < delegation["expires_at"]
    return True


def active_delegations_for_phone(store, phone: str, now: datetime = None) -> list:
    with store.connect(False) as con:
        rows = con.execute("SELECT * FROM patient_delegations WHERE attendant_phone=? AND revoked_at IS NULL ORDER BY id",
                           (phone,)).fetchall()
    return [d for d in map(_row, rows) if is_active(d, now)]


def list_delegations(store, patient_id: str) -> list:
    with store.connect(False) as con:
        rows = con.execute("SELECT * FROM patient_delegations WHERE patient_id=? ORDER BY id", (patient_id,)).fetchall()
    return [_row(r) for r in rows]
