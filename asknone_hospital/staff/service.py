"""StaffAuth: staff sign-in, server-side staff sessions and the StaffPrincipal (ADR-009).

Identity never comes from a typed name. A staff member proves control of a directory account and gets an opaque session token;
every later action derives "who" from that session.

Providers (ASKNONE_STAFF_AUTH):
- demo: fabricated "(demo)" accounts from a demo directory. A one-time code is shown to the LOCAL OPERATOR only (server
  console; ASKNONE_DEV_OTP_OUTBOX file for browser checks); the person types it in. Refused in production.
- oidc: the hospital identity provider through OpenID Connect (Streamlit st.login + Authlib validate the token; staff/oidc.py
  applies AskNone's policy). A verified, FRESH provider login whose (issuer, subject) is bound to an active directory account
  becomes exactly one AskNone session (sign_in_oidc). One-time codes are refused in this mode: there is no fallback to demo.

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
from . import directory, oidc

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


def demo_recent_codes() -> list:
    """Latest unexpired demo code per staff account, for the operator of the hosted demo only (ADR-019). Never logged or stored."""
    now = datetime.now(timezone.utc)
    with _LOCK:
        return [{"staff_id": sid, "code": codes[-1][0], "expires_at": codes[-1][1]} for sid, codes in _OUTBOX.items() if codes and codes[-1][1] > now]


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
                 absolute_hours: int = 12, oidc_settings: Optional[oidc.OidcSettings] = None):
        if demo and oidc_settings is not None:
            raise ValueError("demo accounts never sign in through OIDC (ADR-009)")
        self.store = store
        self.demo = demo
        self.oidc = oidc_settings
        self.provider = "demo" if demo else (oidc_settings.provider_label if oidc_settings else "directory")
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
            # Identity bindings mirror the directory exactly: a binding removed there stops working here at once.
            hid = self.store.hospital.hospital_id
            con.execute("UPDATE staff_identities SET active=0, updated_at=? WHERE hospital_id=?", (now, hid))
            for a in accounts:
                for issuer, subject in a.identities:
                    con.execute("""INSERT INTO staff_identities(issuer,subject,staff_id,hospital_id,active,updated_at) VALUES(?,?,?,?,1,?)
                        ON CONFLICT(issuer,subject) DO UPDATE SET staff_id=excluded.staff_id, hospital_id=excluded.hospital_id,
                        active=1, updated_at=excluded.updated_at""", (issuer, subject, a.staff_id, hid, now))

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
        """'sent' (also for unknown or inactive accounts: no enumeration), 'cooldown', or 'unavailable' outside demo mode."""
        if not self.demo:                       # one-time codes are a demo mechanism only; never a fallback for OIDC
            return "unavailable"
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
        """(status, token). status: ok | invalid | expired | locked | none | unavailable (not a demo deployment)."""
        if not self.demo:
            return "unavailable", None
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

    def _issue_session(self, staff_id: str, con=None, login_key=None, idp_ref=None, absolute_cap=None) -> str:
        token = secrets.token_urlsafe(32)
        ref = "SS-" + secrets.token_hex(6)
        now = self.now()
        absolute = now + self.absolute if absolute_cap is None else min(now + self.absolute, absolute_cap)

        def write(c):
            c.execute("""INSERT INTO staff_sessions(token_hash,session_ref,staff_id,provider,created_at,last_seen_at,idle_expires_at,
                absolute_expires_at,login_key,idp_ref) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                      (self._token_hash(token), ref, staff_id, self.provider, _iso(now), _iso(now), _iso(min(now + self.idle, absolute)),
                       _iso(absolute), login_key, idp_ref))
            self.store._audit(c, None, None, None, f"staff-auth:{staff_id}", "staff.signed_in",
                              {"session": ref, "provider": self.provider, **({"idp_ref": idp_ref} if idp_ref else {})})
        if con is not None:
            write(con)
        else:
            with self.store.connect() as c:
                write(c)
        return token

    # ---------------------------------------------------------------- OIDC (ADR-009)
    def _oidc_identity(self, claims):
        iss, sub = claims.get("iss"), claims.get(self.oidc.subject_claim)
        return iss, sub, oidc.subject_hash(str(iss), str(sub))

    def _bound_account(self, iss, sub):
        with self.store.connect(write=False) as con:
            row = con.execute("SELECT staff_id FROM staff_identities WHERE issuer=? AND subject=? AND hospital_id=? AND active=1",
                              (iss, sub, self.store.hospital.hospital_id)).fetchone()
        return self.account(row["staff_id"]) if row else None

    def _oidc_check(self, claims):
        """(status, account, reason) without side effects. status: ok | invalid | stale | replayed | unmapped | inactive."""
        if self.oidc is None:
            return "unavailable", None, "this deployment does not use the hospital identity provider"
        problem = oidc.claims_problem(claims, self.oidc, self.now().timestamp())
        if problem:
            return problem[0], None, problem[1]
        iss, sub, _ref = self._oidc_identity(claims)
        with self.store.connect(write=False) as con:
            used = con.execute("SELECT 1 FROM staff_sessions WHERE login_key=?",
                               (oidc.login_key(iss, sub, claims["iat"], claims["nonce"]),)).fetchone()
        if used:
            return "replayed", None, "this sign-in has already been used; sign in again"
        acct = self._bound_account(iss, sub)
        if acct is None:
            return "unmapped", None, "this identity is not linked to an AskNone staff account"
        if not acct.active:
            return "inactive", acct, "this staff account is not active"
        return "ok", acct, ""

    def preview_oidc(self, claims):
        """Which AskNone account a verified login would open, so the person can confirm it is them before a session exists
        (a compensating control for login CSRF: Streamlit does not bind OAuth state to the browser that started the login)."""
        return self._oidc_check(claims)

    def sign_in_oidc(self, claims):
        """(status, token, reason). Consumes the provider login: one login = at most one AskNone session (atomic, unique index)."""
        status, acct, reason = self._oidc_check(claims)
        if status != "ok":
            if status != "unavailable":
                iss, _sub, ref = self._oidc_identity(claims if isinstance(claims, dict) else {})
                self._audit(None, "staff.oidc_rejected", {"status": status, "issuer": str(iss)[:200], "idp_ref": ref})
            return status, None, reason
        iss, sub, ref = self._oidc_identity(claims)
        key = oidc.login_key(iss, sub, claims["iat"], claims["nonce"])
        cap = datetime.fromtimestamp(claims["iat"], timezone.utc) + self.absolute     # 12 h from the provider login, not from now
        try:
            with self.store.connect() as con:
                token = self._issue_session(acct.staff_id, con, login_key=key, idp_ref=ref, absolute_cap=cap)
        except Exception as exc:                                # the unique index: a concurrent tab consumed this login first
            if "UNIQUE" in str(exc).upper():
                return "replayed", None, "this sign-in has already been used; sign in again"
            raise
        return "ok", token, ""

    def oidc_session_matches(self, token, claims) -> bool:
        """The provider login behind this browser's cookie is still the one that created the AskNone session (it was not
        replaced by another person's login or removed by signing out elsewhere)."""
        if self.oidc is None or not isinstance(claims, dict) or claims.get("is_logged_in") is not True:
            return False
        iss, sub, _ref = self._oidc_identity(claims)
        try:
            key = oidc.login_key(iss, sub, claims["iat"], claims["nonce"])
        except KeyError:
            return False
        with self.store.connect(write=False) as con:
            row = con.execute("SELECT login_key FROM staff_sessions WHERE token_hash=?", (self._token_hash(str(token or "")),)).fetchone()
        return bool(row) and row["login_key"] == key

    def end_session(self, token, reason: str) -> bool:
        """End a session for a reason other than the person signing out (e.g. the provider login behind it changed)."""
        with self.store.connect() as con:
            s = con.execute("SELECT * FROM staff_sessions WHERE token_hash=? AND ended_at IS NULL",
                            (self._token_hash(str(token or "")),)).fetchone()
            if not s:
                return False
            con.execute("UPDATE staff_sessions SET ended_at=?, end_reason=? WHERE token_hash=?", (_iso(self.now()), reason, s["token_hash"]))
            self.store._audit(con, None, None, None, f"staff-auth:{s['staff_id']}", "staff.session_ended",
                              {"session": s["session_ref"], "reason": reason})
        return True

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
