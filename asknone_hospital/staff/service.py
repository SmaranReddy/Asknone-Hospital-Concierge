"""StaffAuth: staff sign-in, server-side staff sessions and the StaffPrincipal (ADR-009).

Identity never comes from a typed name. A staff member proves control of a directory account and gets an opaque session token;
every later action derives "who" from that session.

Providers (ASKNONE_STAFF_AUTH):
- demo: fabricated "(demo)" accounts from a demo directory. A one-time code is shown to the LOCAL OPERATOR only (server
  console; ASKNONE_DEV_OTP_OUTBOX file for browser checks); the person types it in. Refused in production.
- oidc: the hospital identity provider (OpenID Connect, e.g. via Streamlit's st.login). NOT BUILT and never exercised against an
  IdP, so selecting it fails closed (ADR-009 evaluates the options).

Rules (same shape as patient sign-in, PATIENT_AUTHENTICATION.md):
- 6-digit code from `secrets`, 5 minutes, single use, at most 5 wrong attempts, 60 s between requests per account.
- Codes are stored as HMAC(secret, challenge | staff id | code); tokens as SHA-256 only; comparisons are constant-time.
- Unknown or inactive accounts get the same answer as real ones, and no code.
- Sessions: idle expiry (default 30 min) and absolute expiry (default 12 h). Every access re-reads the account, so deactivating
  someone or removing a role takes effect on their next click.
- Audit records hold the staff id and an opaque session reference: never a code or a token.
"""
import hashlib
import hmac
import json
import secrets
import sys
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from ..auth.otp import generate_code
from . import directory

CODE_TTL = timedelta(minutes=5)
MAX_ATTEMPTS = 5
RESEND_COOLDOWN = timedelta(seconds=60)
DEMO_NOTICE = "DEMO STAFF SIGN-IN: fabricated accounts, not hospital-verified"

_OUTBOX = {}             # staff_id -> [(code, expires_at)] (in-process: tests and the local operator)
_LOCK = threading.Lock()


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def dev_last_code(staff_id: str):
    with _LOCK:
        codes = _OUTBOX.get(staff_id) or []
        return codes[-1][0] if codes else None


@dataclass(frozen=True)
class StaffPrincipal:
    staff_id: str
    display_name: str
    roles: tuple
    teams: tuple
    session_ref: str
    provider: str
    permissions: frozenset = field(default_factory=frozenset)

    def can(self, permission: str) -> bool:
        return permission in self.permissions

    @property
    def label(self) -> str:
        """Unique, human-readable actor string for ownership and audit (two people may share a display name)."""
        return f"{self.display_name} [{self.staff_id}]"


class DemoStaffDelivery:
    name = "demo"

    def __init__(self, outbox_path: Optional[str] = None, console: bool = True):
        self.outbox_path, self.console = outbox_path, console

    def send(self, staff_id: str, code: str, expires: datetime):
        if self.console:
            print(f"[AskNone DEMO STAFF CODE] {staff_id}: {code} (expires {expires:%H:%M:%S} UTC, single use). {DEMO_NOTICE}.",
                  file=sys.stderr, flush=True)
        with _LOCK:
            _OUTBOX.setdefault(staff_id, []).append((code, expires))
            if self.outbox_path:
                path = Path(self.outbox_path)
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"staff_id": staff_id, "code": code, "note": "demo staff code outbox"}) + "\n")


class StaffAuth:
    def __init__(self, store, accounts, demo: bool, delivery, secret: bytes, clock=None, idle_minutes: int = 30,
                 absolute_hours: int = 12):
        self.store = store
        self.demo = demo
        self.provider = "demo" if demo else "directory"
        self.delivery = delivery
        self._secret = secret
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.idle = timedelta(minutes=idle_minutes)
        self.absolute = timedelta(hours=absolute_hours)
        self.sync_accounts(accounts)

    def now(self) -> datetime:
        return self._clock()

    def _mac(self, *parts) -> str:
        return hmac.new(self._secret, "|".join(str(p) for p in parts).encode(), hashlib.sha256).hexdigest()

    @staticmethod
    def _token_hash(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def _audit(self, staff_id, event, details):
        self.store.audit(None, None, None, f"staff-auth:{staff_id}" if staff_id else "staff-auth", event, details)

    # ---------------------------------------------------------------- directory
    def sync_accounts(self, accounts):
        """Make the staff_accounts table match the directory. Accounts no longer listed are deactivated (never deleted: audit)."""
        now = _iso(self.now())
        listed = {a.staff_id for a in accounts}
        with self.store.connect() as con:
            for a in accounts:
                con.execute("""INSERT INTO staff_accounts(staff_id,hospital_id,display_name,roles_json,teams_json,active,source,updated_at)
                    VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(staff_id) DO UPDATE SET display_name=excluded.display_name,
                    roles_json=excluded.roles_json, teams_json=excluded.teams_json, active=excluded.active, source=excluded.source,
                    updated_at=excluded.updated_at""",
                            (a.staff_id, self.store.hospital.hospital_id, a.display_name, json.dumps(list(a.roles)),
                             json.dumps(list(a.teams)), 1 if a.active else 0, self.provider, now))
            for row in con.execute("SELECT staff_id FROM staff_accounts WHERE active=1").fetchall():
                if row["staff_id"] not in listed:
                    con.execute("UPDATE staff_accounts SET active=0, updated_at=? WHERE staff_id=?", (now, row["staff_id"]))

    def account(self, staff_id: str) -> Optional[directory.StaffAccount]:
        with self.store.connect(write=False) as con:
            r = con.execute("SELECT * FROM staff_accounts WHERE staff_id=? AND hospital_id=?",
                            (staff_id, self.store.hospital.hospital_id)).fetchone()
        if not r:
            return None
        return directory.StaffAccount(r["staff_id"], r["display_name"], tuple(json.loads(r["roles_json"])),
                                      tuple(json.loads(r["teams_json"])), bool(r["active"]))

    def list_accounts(self, active_only: bool = True) -> list:
        with self.store.connect(write=False) as con:
            rows = con.execute("SELECT staff_id FROM staff_accounts WHERE hospital_id=? ORDER BY staff_id",
                               (self.store.hospital.hospital_id,)).fetchall()
        accounts = [self.account(r["staff_id"]) for r in rows]
        return [a for a in accounts if a and (a.active or not active_only)]

    # ---------------------------------------------------------------- sign-in
    def request_code(self, staff_id: str) -> str:
        """'sent' (also for unknown or inactive accounts: no enumeration), or 'cooldown'."""
        staff_id = (staff_id or "").strip().upper()
        now = self.now()
        acct = self.account(staff_id)
        with self.store.connect() as con:
            last = con.execute("SELECT created_at FROM staff_challenges WHERE staff_key=? ORDER BY created_at DESC LIMIT 1",
                               (self._mac("staff", staff_id),)).fetchone()
            if last and now - datetime.fromisoformat(last["created_at"]) < RESEND_COOLDOWN:
                return "cooldown"
            con.execute("UPDATE staff_challenges SET status='SUPERSEDED', closed_at=? WHERE staff_key=? AND status='ACTIVE'",
                        (_iso(now), self._mac("staff", staff_id)))
            cid = secrets.token_hex(8)
            code = generate_code() if acct and acct.active else None
            con.execute("""INSERT INTO staff_challenges(id,staff_key,code_hmac,attempts,status,created_at,expires_at)
                VALUES(?,?,?,0,'ACTIVE',?,?)""", (cid, self._mac("staff", staff_id),
                                                   self._mac(cid, staff_id, code) if code else None, _iso(now), _iso(now + CODE_TTL)))
        if code:
            self.delivery.send(staff_id, code, now + CODE_TTL)
            self._audit(staff_id, "staff.code_sent", {"challenge": cid})
        return "sent"

    def verify_code(self, staff_id: str, code: str):
        """(status, token). status: ok | invalid | expired | locked | none."""
        staff_id = (staff_id or "").strip().upper()
        code = (code or "").strip()
        now = self.now()
        with self.store.connect() as con:
            ch = con.execute("""SELECT * FROM staff_challenges WHERE staff_key=? AND status='ACTIVE' ORDER BY created_at DESC LIMIT 1""",
                             (self._mac("staff", staff_id),)).fetchone()
            if not ch:
                return "none", None
            if now > datetime.fromisoformat(ch["expires_at"]):
                con.execute("UPDATE staff_challenges SET status='EXPIRED', closed_at=? WHERE id=?", (_iso(now), ch["id"]))
                return "expired", None
            ok = ch["code_hmac"] is not None and hmac.compare_digest(ch["code_hmac"], self._mac(ch["id"], staff_id, code))
            if not ok:
                attempts = ch["attempts"] + 1
                locked = attempts >= MAX_ATTEMPTS
                con.execute("UPDATE staff_challenges SET attempts=?, status=?, closed_at=? WHERE id=?",
                            (attempts, "LOCKED" if locked else "ACTIVE", _iso(now) if locked else None, ch["id"]))
                # same transaction as the attempt counter (a second connection would wait on this one's write lock)
                self.store._audit(con, None, None, None, f"staff-auth:{staff_id}", "staff.code_rejected",
                                  {"challenge": ch["id"], "attempts": attempts})
                return ("locked" if locked else "invalid"), None
            con.execute("UPDATE staff_challenges SET status='USED', closed_at=? WHERE id=?", (_iso(now), ch["id"]))
        acct = self.account(staff_id)
        if not acct or not acct.active:
            return "invalid", None
        return "ok", self._issue_session(staff_id)

    def _issue_session(self, staff_id: str) -> str:
        token = secrets.token_urlsafe(32)
        ref = "SS-" + secrets.token_hex(6)
        now = self.now()
        with self.store.connect() as con:
            con.execute("""INSERT INTO staff_sessions(token_hash,session_ref,staff_id,provider,created_at,last_seen_at,idle_expires_at,
                absolute_expires_at) VALUES(?,?,?,?,?,?,?,?)""",
                        (self._token_hash(token), ref, staff_id, self.provider, _iso(now), _iso(now), _iso(now + self.idle),
                         _iso(now + self.absolute)))
        self._audit(staff_id, "staff.signed_in", {"session": ref, "provider": self.provider})
        return token

    def authenticate(self, token, touch: bool = True) -> Optional[StaffPrincipal]:
        if not token:
            return None
        now = self.now()
        with self.store.connect(write=False) as con:
            peek = con.execute("SELECT staff_id FROM staff_sessions WHERE token_hash=?", (self._token_hash(str(token)),)).fetchone()
        acct = self.account(peek["staff_id"]) if peek else None
        with self.store.connect() as con:
            s = con.execute("SELECT * FROM staff_sessions WHERE token_hash=?", (self._token_hash(str(token)),)).fetchone()
            if not s or s["ended_at"]:
                return None
            reason = ("idle" if now > datetime.fromisoformat(s["idle_expires_at"]) else
                      "absolute" if now > datetime.fromisoformat(s["absolute_expires_at"]) else None)
            if reason is None and (not acct or not acct.active):
                reason = "account_inactive"
            if reason:
                con.execute("UPDATE staff_sessions SET ended_at=?, end_reason=? WHERE token_hash=?", (_iso(now), reason, s["token_hash"]))
                return None
            if touch:
                idle = min(now + self.idle, datetime.fromisoformat(s["absolute_expires_at"]))
                con.execute("UPDATE staff_sessions SET last_seen_at=?, idle_expires_at=? WHERE token_hash=?",
                            (_iso(now), _iso(idle), s["token_hash"]))
        return StaffPrincipal(acct.staff_id, acct.display_name, acct.roles, acct.teams, s["session_ref"], s["provider"],
                              directory.permissions_for(acct.roles))

    def logout(self, token) -> bool:
        with self.store.connect() as con:
            s = con.execute("SELECT * FROM staff_sessions WHERE token_hash=? AND ended_at IS NULL",
                            (self._token_hash(str(token or "")),)).fetchone()
            if not s:
                return False
            con.execute("UPDATE staff_sessions SET ended_at=?, end_reason='logout' WHERE token_hash=?", (_iso(self.now()), s["token_hash"]))
        self._audit(s["staff_id"], "staff.signed_out", {"session": s["session_ref"]})
        return True
