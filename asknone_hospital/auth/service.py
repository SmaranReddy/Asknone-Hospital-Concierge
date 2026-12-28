"""PatientAuth: OTP challenges, verification and server-side sessions.

Rules (PATIENT_AUTHENTICATION.md):
  * 6-digit code from `secrets`, valid 5 minutes, single use, at most 5 wrong attempts, then a new code is needed.
  * A new code supersedes the previous one. 60 s between requests per number; at most 5 per hour and 10 per day per number.
  * Codes are stored as HMAC-SHA256(secret, challenge id | phone | code) and compared with hmac.compare_digest. Numbers are stored as
    HMAC too. Every check-and-update runs inside one BEGIN IMMEDIATE transaction, so two concurrent attempts cannot both use a code.
  * Unknown numbers get the same answer, the same cooldown and the same limits as registered ones, and no code is sent. Only after
    a successful verification may the user learn that the number maps to no account, several accounts or an inactive one.
  * Sessions: 256-bit random token, stored as SHA-256 only; idle expiry (default 15 min) and absolute expiry (default 8 h);
    logout and delegation revocation end them at once. Every access re-checks the session (and the delegation, for attendants).
  * Audit records hold a masked number and opaque references only: never a code, a token or a full number.
"""
import hashlib
import hmac
import json
import os
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

from . import delegations, settings
from .otp import CODE_DIGITS, OtpDeliveryError, generate_code
from .phone import InvalidPhone, mask_phone, normalise_phone

CODE_TTL = timedelta(minutes=5)
MAX_ATTEMPTS = 5
RESEND_COOLDOWN = timedelta(seconds=60)
MAX_PER_HOUR = 5
MAX_PER_DAY = 10
ID_ATTEMPTS = 3                     # wrong member ID / date of birth answers per session
ID_ATTEMPTS_PER_HOUR = 6            # ... and per patient across sessions, so signing in again does not buy unlimited guesses
PATIENT_PERMISSIONS = frozenset({"chat", "view_record"})


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


@dataclass(frozen=True)
class RequestOutcome:
    status: str                      # sent | invalid_phone | cooldown | rate_limited | unavailable
    retry_after: int = 0             # seconds (cooldown / rate_limited)
    phone: Optional[str] = None      # normalised number, for the next screen


@dataclass(frozen=True)
class VerifyOutcome:
    status: str                      # ok | invalid | expired | locked | none | ambiguous | inactive | invalid_phone
    token: Optional[str] = None
    attempts_left: int = 0


@dataclass(frozen=True)
class Principal:
    kind: str                        # patient | attendant
    patient_id: str
    session_ref: str
    permissions: frozenset = field(default_factory=frozenset)
    delegation_id: Optional[int] = None
    display_name: Optional[str] = None
    confirmed: bool = False          # member ID and date of birth confirmed in THIS session (ADR-018)
    after_message: int = 0           # messages up to this id were written before this session began

    @property
    def role(self) -> str:           # the conversation role the agent understands
        return "family" if self.kind == "attendant" else "patient"

    def can(self, permission: str) -> bool:
        return permission in self.permissions


class PatientAuth:
    def __init__(self, store, provider, resolver, secret: bytes = None, clock=None, idle_minutes: int = None, absolute_hours: int = None):
        self.store = store
        self.provider = provider
        self.resolver = resolver
        self._secret = secret or settings.auth_secret()
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.idle = timedelta(minutes=idle_minutes or settings.session_idle_minutes())
        self.absolute = timedelta(hours=absolute_hours or settings.session_absolute_hours())

    # ------------------------------------------------------------------ helpers
    def now(self) -> datetime:
        return self._clock()

    def _mac(self, *parts) -> str:
        return hmac.new(self._secret, "|".join(parts).encode("utf-8"), hashlib.sha256).hexdigest()

    def _audit(self, patient_id, event, details, actor="patient-auth"):
        self.store.audit(patient_id, None, None, actor, event, details)

    @staticmethod
    def _token_hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    # ------------------------------------------------------------------ request a code
    def request_code(self, raw_phone) -> RequestOutcome:
        try:
            phone = normalise_phone(raw_phone)
        except InvalidPhone:
            return RequestOutcome("invalid_phone")
        ph = self._mac("phone", phone)
        now = self.now()
        known = self.resolver.is_known(phone, self.now())            # decided before the transaction: the resolver may read the database
        with self.store.connect() as con:
            rows = con.execute("SELECT created_at FROM otp_challenges WHERE phone_hmac=? AND created_at>=? ORDER BY created_at DESC",
                               (ph, _iso(now - timedelta(days=1)))).fetchall()
            if rows:
                wait = (_dt(rows[0]["created_at"]) + RESEND_COOLDOWN - now).total_seconds()
                if wait > 0:
                    return RequestOutcome("cooldown", int(wait) + 1, phone)
            hour = [r for r in rows if _dt(r["created_at"]) >= now - timedelta(hours=1)]
            if len(hour) >= MAX_PER_HOUR or len(rows) >= MAX_PER_DAY:
                oldest = _dt((hour if len(hour) >= MAX_PER_HOUR else rows)[-1]["created_at"])
                window = timedelta(hours=1) if len(hour) >= MAX_PER_HOUR else timedelta(days=1)
                self.store._audit(con, None, None, None, "patient-auth", "auth.otp_rate_limited", {"phone": mask_phone(phone)})
                return RequestOutcome("rate_limited", int((oldest + window - now).total_seconds()) + 1, phone)
            con.execute("UPDATE otp_challenges SET status='SUPERSEDED', closed_at=? WHERE phone_hmac=? AND status='ACTIVE'", (_iso(now), ph))
            cid = secrets.token_hex(16)
            code = generate_code() if known else None
            con.execute("INSERT INTO otp_challenges(id,phone_hmac,code_hmac,has_account,status,attempts,created_at,expires_at) "
                        "VALUES(?,?,?,?, 'ACTIVE', 0, ?, ?)",
                        (cid, ph, self._mac("code", cid, phone, code) if code else None, int(known), _iso(now), _iso(now + CODE_TTL)))
        if code is None:
            self._audit(None, "auth.otp_requested", {"challenge": cid[:8], "phone": mask_phone(phone), "account_found": False})
            return RequestOutcome("sent", phone=phone)
        try:
            delivery = self.provider.send(phone, code, int(CODE_TTL.total_seconds()))
        except OtpDeliveryError as exc:
            with self.store.connect() as con:
                con.execute("UPDATE otp_challenges SET status='UNDELIVERED', closed_at=? WHERE id=?", (_iso(self.now()), cid))
            self._audit(None, "auth.otp_delivery_failed", {"challenge": cid[:8], "phone": mask_phone(phone), "error": str(exc)})
            return RequestOutcome("unavailable", phone=phone)
        finally:
            code = None
        with self.store.connect() as con:
            con.execute("UPDATE otp_challenges SET delivery_ref=? WHERE id=?", (delivery.reference, cid))
        self._audit(None, "auth.otp_requested", {"challenge": cid[:8], "phone": mask_phone(phone), "account_found": True,
                                                 "provider": delivery.provider})
        return RequestOutcome("sent", phone=phone)

    def cooldown_left(self, raw_phone) -> int:
        """Seconds until another code may be requested for this number (0 = now). For the resend button only."""
        try:
            phone = normalise_phone(raw_phone)
        except InvalidPhone:
            return 0
        with self.store.connect(False) as con:
            r = con.execute("SELECT MAX(created_at) AS t FROM otp_challenges WHERE phone_hmac=?", (self._mac("phone", phone),)).fetchone()
        if not r or not r["t"]:
            return 0
        return max(0, int((_dt(r["t"]) + RESEND_COOLDOWN - self.now()).total_seconds()) + 1)

    def code_status(self, raw_phone, code) -> str:
        """For the demo-operator panel only: is this issued code still usable? 'waiting', 'used', 'replaced', 'locked',
        'expired' or 'unknown'. Matches by HMAC; never reveals anything the operator does not already hold."""
        try:
            phone = normalise_phone(raw_phone)
        except InvalidPhone:
            return "unknown"
        with self.store.connect(False) as con:
            rows = con.execute("SELECT id, code_hmac, status, expires_at FROM otp_challenges WHERE phone_hmac=? "
                               "ORDER BY created_at DESC LIMIT 20", (self._mac("phone", phone),)).fetchall()
        r = next((x for x in rows if x["code_hmac"]
                  and hmac.compare_digest(x["code_hmac"], self._mac("code", x["id"], phone, str(code)))), None)
        if not r:
            return "unknown"
        if r["status"] == "ACTIVE":
            return "waiting" if _dt(r["expires_at"]) > self.now() else "expired"
        return {"VERIFIED": "used", "SUPERSEDED": "replaced", "LOCKED": "locked"}.get(r["status"], r["status"].lower())

    # ------------------------------------------------------------------ verify a code
    def verify_code(self, raw_phone, code) -> VerifyOutcome:
        try:
            phone = normalise_phone(raw_phone)
        except InvalidPhone:
            return VerifyOutcome("invalid_phone")
        code = (str(code or "")).strip().replace(" ", "")
        ph = self._mac("phone", phone)
        now = self.now()
        with self.store.connect() as con:
            ch = con.execute("SELECT * FROM otp_challenges WHERE phone_hmac=? AND status='ACTIVE' ORDER BY created_at DESC LIMIT 1",
                             (ph,)).fetchone()
            if ch is None:
                outcome = VerifyOutcome("invalid")
            elif now >= _dt(ch["expires_at"]):
                con.execute("UPDATE otp_challenges SET status='EXPIRED', closed_at=? WHERE id=?", (_iso(now), ch["id"]))
                outcome = VerifyOutcome("expired")
            else:
                attempts = ch["attempts"] + 1
                well_formed = len(code) == CODE_DIGITS and code.isdigit()
                ok = bool(ch["code_hmac"]) and well_formed and hmac.compare_digest(ch["code_hmac"], self._mac("code", ch["id"], phone, code))
                if ok:
                    con.execute("UPDATE otp_challenges SET status='VERIFIED', attempts=?, closed_at=? WHERE id=?", (attempts, _iso(now), ch["id"]))
                    outcome = VerifyOutcome("ok")
                elif attempts >= MAX_ATTEMPTS:
                    con.execute("UPDATE otp_challenges SET status='LOCKED', attempts=?, closed_at=? WHERE id=?", (attempts, _iso(now), ch["id"]))
                    outcome = VerifyOutcome("locked")
                else:
                    con.execute("UPDATE otp_challenges SET attempts=? WHERE id=?", (attempts, ch["id"]))
                    outcome = VerifyOutcome("invalid", attempts_left=MAX_ATTEMPTS - attempts)
            ref = ch["id"][:8] if ch is not None else None
        if outcome.status != "ok":
            self._audit(None, "auth.otp_failed", {"challenge": ref, "phone": mask_phone(phone), "reason": outcome.status})
            return outcome
        res = self.resolver.resolve(phone, self.now())           # resolved again now: the mapping may have changed since the code was sent
        if not res.may_sign_in:
            self._audit(res.patient_id, "auth.no_account", {"challenge": ref, "phone": mask_phone(phone), "reason": res.status})
            return VerifyOutcome(res.status)
        token = self._issue_session(res.patient_id, res.status, res.delegation_id, challenge_ref=ref, phone=phone)
        return VerifyOutcome("ok", token=token)

    # ------------------------------------------------------------------ sessions
    def _issue_session(self, patient_id: str, kind: str, delegation_id: int = None, challenge_ref: str = None, phone: str = None) -> str:
        if kind not in ("patient", "attendant"):
            raise ValueError("kind must be patient or attendant")
        if kind == "attendant" and delegation_id is None:
            raise ValueError("an attendant session needs a delegation")
        token = secrets.token_urlsafe(32)
        ref = secrets.token_hex(6)
        now = self.now()
        with self.store.connect() as con:
            con.execute("INSERT INTO auth_sessions(token_hash,session_ref,kind,patient_id,delegation_id,created_at,last_seen_at,"
                        "idle_expires_at,absolute_expires_at,after_message) VALUES(?,?,?,?,?,?,?,?,?,(SELECT COALESCE(MAX(id),0) FROM messages))",
                        (self._token_hash(token), ref, kind, patient_id, delegation_id, _iso(now), _iso(now), _iso(now + self.idle),
                         _iso(now + self.absolute)))
            self.store._audit(con, patient_id, None, None, f"{kind} session {ref}", "auth.signed_in",
                              {"session": ref, "kind": kind, "delegation_id": delegation_id, "challenge": challenge_ref,
                               "phone": mask_phone(phone) if phone else None})
        return token

    def demo_sign_in(self, patient_id: str) -> Optional[str]:
        """DEMO ONLY: a session for one of the synthetic patients chosen from the demo list (ui/patient_login._demo_picker), with no code, so
        testers can switch patients freely without the one-code-a-minute limit. None unless demo mode AND ASKNONE_DEMO_PICKER=1 (production
        refuses both: auth.settings). The session, its audit record and PatientScope are the same as after a code sign-in."""
        from . import settings
        if not settings.is_demo() or os.environ.get("ASKNONE_DEMO_PICKER") != "1" or not self.store.get_patient(patient_id):
            return None
        return self._issue_session(patient_id, "patient", challenge_ref="demo-picker")

    def site_sign_in(self, token) -> str:
        """HOSTED DEMO ONLY: the front page is always signed in as its one fabricated patient, with no code (ADR-023). Returns `token` while it
        is a live session of that patient, else a new one. The caller has already checked the access account; nobody else can be named here."""
        from .. import public_demo
        from . import settings
        if not public_demo.requested() or not settings.is_demo():
            raise PermissionError("only the hosted demo signs a patient in without a code")
        p = self.authenticate(token, touch=False)
        if p and (p.kind, p.patient_id) == ("patient", public_demo.SITE_PATIENT):
            return token
        return self._issue_session(public_demo.site_patient(self.store), "patient", challenge_ref="demo-front-page")

    def authenticate(self, token, touch: bool = True) -> Optional[Principal]:
        """The principal for a live session, or None. touch=True counts this as user activity (extends the idle window)."""
        if not token or not isinstance(token, str) or len(token) > 200:
            return None
        from . import settings
        th = self._token_hash(token)
        now = self.now()
        with self.store.connect() as con:
            s = con.execute("SELECT * FROM auth_sessions WHERE token_hash=?", (th,)).fetchone()
            if s is None or s["ended_at"]:
                return None
            reason = None
            if now >= _dt(s["absolute_expires_at"]):
                reason = "absolute_timeout"
            elif now >= _dt(s["idle_expires_at"]):
                reason = "idle_timeout"
            deleg = None
            if reason is None and s["kind"] == "attendant":
                r = con.execute("SELECT * FROM patient_delegations WHERE id=?", (s["delegation_id"],)).fetchone()
                deleg = delegations._row(r) if r else None
                if not delegations.is_active(deleg, now) or deleg["patient_id"] != s["patient_id"]:
                    reason = "delegation_inactive"
            if reason is None and con.execute("SELECT 1 FROM patients WHERE id=?", (s["patient_id"],)).fetchone() is None:
                reason = "patient_missing"
            if reason:
                con.execute("UPDATE auth_sessions SET ended_at=?, end_reason=? WHERE token_hash=? AND ended_at IS NULL", (_iso(now), reason, th))
                self.store._audit(con, s["patient_id"], None, None, f"{s['kind']} session {s['session_ref']}", "auth.session_ended",
                                  {"session": s["session_ref"], "reason": reason})
                return None
            if touch:
                con.execute("UPDATE auth_sessions SET last_seen_at=?, idle_expires_at=? WHERE token_hash=?",
                            (_iso(now), _iso(min(now + self.idle, _dt(s["absolute_expires_at"]))), th))
        if s["kind"] == "attendant":
            return Principal("attendant", s["patient_id"], s["session_ref"], frozenset(deleg["permissions"]), deleg["id"],
                             deleg["attendant_name"], bool(s["identity_confirmed_at"]) or not settings.relative_id_check(), s["after_message"])
        # The signed-in patient's own session is proof enough: no member ID / date of birth check in the chat (ADR-018, reversed 22 Dec 2026).
        return Principal("patient", s["patient_id"], s["session_ref"], PATIENT_PERMISSIONS, confirmed=True,
                         after_message=s["after_message"])

    # ------------------------------------------------------------------ identity check in the chat (ADR-018)
    def confirm_identity(self, token, member_digits: Optional[str], birth: Optional[str]) -> str:
        """Compare what the person typed with the details on record for THIS session's patient (never a lookup by typed ID).
        Returns ok | need_birth | need_member | wrong | locked. The caller is never told which detail was wrong; the first half of a
        two-message answer is kept only as "right" or "wrong", never as the value."""
        th, now = self._token_hash(token), self.now()
        with self.store.connect() as con:
            s = con.execute("SELECT * FROM auth_sessions WHERE token_hash=? AND ended_at IS NULL", (th,)).fetchone()
            if s is None:
                return "locked"
            known = self.resolver.identifiers(s["patient_id"])
            if known is None or self._identity_locked(con, s, now):
                return "locked"
            half = json.loads(s["identity_part"] or "{}")
            if member_digits:
                half["member"] = hmac.compare_digest(member_digits, "".join(c for c in known[0] if c.isdigit()))
            if birth:
                half["birth"] = hmac.compare_digest(birth, known[1])
            if len(half) < 2:
                con.execute("UPDATE auth_sessions SET identity_part=? WHERE token_hash=?", (json.dumps(half), th))
                return "need_birth" if "member" in half else "need_member"
            actor = f"{s['kind']} session {s['session_ref']}"
            if half["member"] and half["birth"]:
                con.execute("UPDATE auth_sessions SET identity_confirmed_at=?, identity_part=NULL WHERE token_hash=?", (_iso(now), th))
                self.store._audit(con, s["patient_id"], None, None, actor, "auth.identity_confirmed", {"session": s["session_ref"]})
                return "ok"
            con.execute("UPDATE auth_sessions SET identity_failures=identity_failures+1, identity_failed_at=?, identity_part=NULL WHERE token_hash=?",
                        (_iso(now), th))
            self.store._audit(con, s["patient_id"], None, None, actor, "auth.identity_failed", {"session": s["session_ref"], "attempt": s["identity_failures"] + 1})
            s = con.execute("SELECT * FROM auth_sessions WHERE token_hash=?", (th,)).fetchone()
            return "locked" if self._identity_locked(con, s, now) else "wrong"

    @staticmethod
    def _identity_locked(con, s, now) -> bool:
        recent = con.execute("SELECT COALESCE(SUM(identity_failures),0) AS n FROM auth_sessions WHERE patient_id=? AND identity_failed_at>=?",
                             (s["patient_id"], _iso(now - timedelta(hours=1)))).fetchone()["n"]
        return s["identity_failures"] >= ID_ATTEMPTS or recent >= ID_ATTEMPTS_PER_HOUR

    def identity_blocked(self, token) -> bool:
        """True when this session can no longer (or never could) pass the check: the chat then brings in staff instead of asking."""
        with self.store.connect(False) as con:
            s = con.execute("SELECT * FROM auth_sessions WHERE token_hash=?", (self._token_hash(token),)).fetchone()
            return s is None or self.resolver.identifiers(s["patient_id"]) is None or self._identity_locked(con, s, self.now())

    def logout(self, token) -> bool:
        if not token or not isinstance(token, str):
            return False
        th = self._token_hash(token)
        now = self.now()
        with self.store.connect() as con:
            s = con.execute("SELECT * FROM auth_sessions WHERE token_hash=?", (th,)).fetchone()
            if s is None or s["ended_at"]:
                return False
            con.execute("UPDATE auth_sessions SET ended_at=?, end_reason='logout' WHERE token_hash=?", (_iso(now), th))
            self.store._audit(con, s["patient_id"], None, None, f"{s['kind']} session {s['session_ref']}", "auth.signed_out",
                              {"session": s["session_ref"]})
        return True
