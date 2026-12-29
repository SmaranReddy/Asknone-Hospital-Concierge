"""Users, sign-in and sessions of the multi-tenant backend (ADR-022).

A USER is one person's sign-in. A MEMBERSHIP lets a user work at one hospital, with its own roles and departments. A session is opened for
the user and then ENTERS one hospital; permissions always come from the membership of that hospital.

- Two kinds of user, never both: 'staff' and 'platform'. A platform session cannot enter a hospital, a staff session cannot reach the
  platform administration. The database refuses a membership for a platform user.
- Nothing is remembered at sign-in. Every call reads the session, user, hospital, membership and roles again, so a deactivation, a
  suspension or a changed role counts from the next call.
- Entering or switching a hospital ends the old token and issues a new one. A token belongs to exactly one hospital, so a request that is
  already running can never continue with the permissions of another.
- Two ways to sign in, never both in one process: user ID and password for synthetic demos (ADR-025), or single sign-on (sso.py). A user bound to
  an identity-provider account cannot use a password. Production refuses to start: no provider is configured and MFA is not enforced yet
  (api.create_app).
- A PERSON is more than a login: `person_key` on a session comes only from a validated single sign-on token that names the human being. A
  password never sets it, so nothing that needs two different people can be approved after such a sign-in (ADR-023).
"""
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone

from ..auth import settings
from ..staff import oidc as oidc_policy
from ..staff.service import StaffPrincipal
from . import passwords
from .permissions import ADMIN_CORE

MAX_FAILURES, LOCK_WINDOW = 5, timedelta(minutes=15)      # wrong passwords per user ID, known or not
SETTINGS = {   # platform-wide settings: default, lowest, highest
    "staff_idle_minutes": (30, 5, 120), "staff_absolute_hours": (12, 1, 24), "platform_idle_minutes": (15, 5, 60), "elevation_max_minutes": (60, 5, 240)}


class NotSignedIn(PermissionError):
    pass


class SignInMismatch(ValueError):
    """The login and the identity-provider account do not belong together. Never says which part, or which hospital, knows them."""

    def __init__(self, sso=True):
        super().__init__("these sign-in details do not match; check the login and the identity-provider subject" if sso else
                         "this user ID cannot be used here; choose another one")


class TooManyAttempts(PermissionError):
    pass


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def token_hash(token):
    return hashlib.sha256(str(token or "").encode()).hexdigest()


def new_id(prefix):
    return f"{prefix}-{secrets.token_hex(5).upper()}"


def platform_audit(con, actor, event, tenant_id=None, **details):
    con.execute("INSERT INTO asknone.platform_audit(actor,event_type,tenant_id,details,created_at) VALUES(%s,%s,%s,%s,%s)",
                (actor, event, tenant_id, json.dumps(details, ensure_ascii=False), iso(datetime.now(timezone.utc))))


class Identity:
    def __init__(self, db, secret: bytes, provider="demo", clock=None, sso=None):
        self.db, self._secret, self.sso = db, secret, sso
        self.provider = sso.settings.provider_label if sso else provider
        self.now = clock or (lambda: datetime.now(timezone.utc))         # sessions always run on real time, never on a simulation

    def _mac(self, *parts):
        return hmac.new(self._secret, "|".join(parts).encode(), hashlib.sha256).hexdigest()

    @staticmethod
    def setting(con, key):
        row = con.execute("SELECT value FROM asknone.platform_settings WHERE key=%s", (key,)).fetchone()
        return row["value"] if row else SETTINGS[key][0]

    # ------------------------------------------------------------------ user ID and password
    def sign_in_password(self, login, password, kind="staff"):
        """(token, None) or (None, 'invalid' | 'locked'). The token has not entered a hospital yet. `kind` is the door used, staff or platform: it
        only has to fit the account, it gives nothing. Every reason for a refusal looks the same from outside.

        The attempt is written down BEFORE the password is checked and committed on its own, so guesses sent in parallel count as well."""
        if self.sso or settings.is_production():
            return None, "invalid"
        login, now = str(login or "").strip().lower().replace("\0", "\ufffd"), self.now()      # the database takes no NUL; such an ID is just unknown
        mac = self._mac("login", login)
        find = ("SELECT u.id, p.password_hash FROM asknone.users u JOIN asknone.user_passwords p ON p.user_id=u.id WHERE u.login=%s AND u.status='ACTIVE' AND u.kind=%s "
                "AND p.password_hash IS NOT NULL AND NOT EXISTS (SELECT 1 FROM asknone.user_identities i WHERE i.user_id=u.id)")
        with self.db.control() as con:
            con.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 727003))", (mac,))
            since = iso(now - LOCK_WINDOW)
            con.execute("DELETE FROM asknone.login_attempts WHERE created_at<=%s", (since,))
            if con.execute("SELECT count(*) AS n FROM asknone.login_attempts WHERE login_mac=%s", (mac,)).fetchone()["n"] >= MAX_FAILURES:
                return None, "locked"
            con.execute("INSERT INTO asknone.login_attempts(login_mac,created_at) VALUES(%s,%s)", (mac, iso(now)))
            user = con.execute(find, (login, kind)).fetchone()
        if not passwords.matches(password, user and user["password_hash"]):
            return None, "invalid"
        with self.db.control() as con:
            if con.execute(find + " FOR SHARE OF u", (login, kind)).fetchone() != user:       # deactivated, or a new password, in this very moment
                return None, "invalid"
            con.execute("DELETE FROM asknone.login_attempts WHERE login_mac=%s", (mac,))
            if kind == "platform":
                platform_audit(con, user["id"], "platform.signed_in")
            return self._issue(con, user["id"], kind), None

    def first_password(self, user_id, hospital_id):
        """The password of an account that was just made for this hospital, to be shown once to whoever made it; None if the account has one already
        or was not made for this hospital. The database lets the service do this only while there is none."""
        if self.sso:
            return None
        password = passwords.new_password()
        with self.db.control() as con:
            done = con.execute("UPDATE asknone.user_passwords SET password_hash=%s, set_at=%s WHERE user_id=%s AND claimed_by=%s AND password_hash IS NULL",
                               (passwords.hash_password(password), iso(self.now()), user_id, hospital_id)).rowcount
        return password if done else None

    # ------------------------------------------------------------------ single sign-on
    def find_or_add_user(self, con, login, display_name, subject, by, kind="staff", approval_id=None, hospital_id=None):
        """The user for an invitation. With single sign-on the ACCOUNT at the provider decides, never the login text: otherwise one hospital could
        register a colleague's address with its own account first and be let into the hospital that invites the colleague later.
        With passwords the same danger is met by a claim: whoever invited a new ID has seen its first password, so that ID stays with that hospital."""
        login, subject, now = login.strip().lower(), (subject or "").strip() or None, iso(self.now())
        if bool(subject) != bool(self.sso):
            raise ValueError("the person's subject at the identity provider is required" if self.sso else
                             "no identity provider is configured, so a subject cannot be used")
        user = con.execute("SELECT u.id, u.kind, i.issuer, i.subject FROM asknone.users u LEFT JOIN asknone.user_identities i ON i.user_id=u.id "
                           "WHERE u.login=%s", (login,)).fetchone()
        if user:
            if user["kind"] != kind or kind == "platform" or (user["subject"], user["issuer"]) != (subject, self.sso and self.sso.settings.issuer):
                raise SignInMismatch(bool(self.sso))
            claim = con.execute("SELECT claimed_by FROM asknone.user_passwords WHERE user_id=%s", (user["id"],)).fetchone()
            if not self.sso and claim and claim["claimed_by"] not in (None, hospital_id):
                raise SignInMismatch(False)
            return user["id"]
        if subject and con.execute("SELECT 1 FROM asknone.user_identities WHERE issuer=%s AND subject=%s", (self.sso.settings.issuer, subject)).fetchone():
            raise SignInMismatch()
        uid = new_id("USR")
        con.execute("INSERT INTO asknone.users(id,login,display_name,kind,created_at,approval_id) VALUES(%s,%s,%s,%s,%s,%s)",
                    (uid, login, display_name, kind, now, approval_id))
        if subject:
            con.execute("INSERT INTO asknone.user_identities(user_id,issuer,subject,bound_by,bound_at) VALUES(%s,%s,%s,%s,%s)",
                        (uid, self.sso.settings.issuer, subject, by, now))
        elif hospital_id:
            con.execute("INSERT INTO asknone.user_passwords(user_id,claimed_by,set_by,set_at) VALUES(%s,%s,%s,%s)", (uid, hospital_id, by, now))
        return uid

    def _sso_user(self, con, id_token, kind):
        """(claims, user row, person key) of a validated token, or NotSignedIn. Changes nothing."""
        from .sso import SsoError
        if not self.sso:
            raise NotSignedIn("Single sign-on is not configured.")
        try:
            claims = self.sso.verify(id_token)
        except SsoError as exc:
            raise NotSignedIn(f"Sign-in failed: {exc}.") from None
        problem = oidc_policy.claims_problem(claims, self.sso.settings, self.now().timestamp())
        if problem:
            raise NotSignedIn(f"Sign-in failed: {problem[1]}.")
        iss, sub, person = claims["iss"], claims[self.sso.settings.subject_claim], self.sso.person_key(claims)
        user = con.execute("SELECT u.*, i.person_key FROM asknone.users u JOIN asknone.user_identities i ON i.user_id=u.id WHERE i.issuer=%s AND i.subject=%s "
                           "AND u.kind=%s AND u.status='ACTIVE'", (iss, sub, kind)).fetchone()
        if user is None:
            raise NotSignedIn("This account is not linked to AskNone, or it is not active.")
        if user["person_key"] and user["person_key"] != person:
            raise NotSignedIn("This account now names another person than before. Ask your administrator.")
        if kind == "platform" and person and con.execute(
                "SELECT 1 FROM asknone.user_identities i JOIN asknone.users u ON u.id=i.user_id WHERE i.person_key=%s AND u.kind='platform' AND u.id<>%s",
                (person, user["id"])).fetchone():
            raise NotSignedIn("This person already has another platform administrator account.")
        return claims, user, person

    def preview_sso(self, id_token, kind="staff"):
        """Whose account a login opens, before anything is opened (against login CSRF: the person confirms it is them). `used`: this login has opened a
        session already, so it cannot open another; the person has to sign in at the provider again."""
        with self.db.control() as con:
            claims, user, _person = self._sso_user(con, id_token, kind)
            used = con.execute("SELECT 1 FROM asknone.used_logins WHERE login_key=%s", (self._login_key(claims),)).fetchone() is not None
            return {"display_name": user["display_name"], "login": user["login"], "used": used}

    def _login_key(self, claims):
        return oidc_policy.login_key(claims["iss"], claims[self.sso.settings.subject_claim], claims["iat"], claims["nonce"])

    def sign_in_sso(self, id_token, kind="staff"):
        with self.db.control() as con:
            con.execute("SELECT pg_advisory_xact_lock(727005)")                # two first sign-ins of one person cannot both pass the check above
            claims, user, person = self._sso_user(con, id_token, kind)
            key = self._login_key(claims)
            if con.execute("INSERT INTO asknone.used_logins(login_key,user_id,used_at) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
                           (key, user["id"], iso(self.now()))).rowcount != 1:
                raise NotSignedIn("That sign-in has already been used. Please sign in again.")
            con.execute("UPDATE asknone.user_identities SET person_key=coalesce(person_key,%s), verified_name=%s, verified_at=%s WHERE user_id=%s",
                        (person, str(claims.get("name") or "")[:200] or None, iso(self.now()), user["id"]))
            if kind == "platform":
                platform_audit(con, user["id"], "platform.signed_in", provider=self.provider, verified_person=bool(person))
            return self._issue(con, user["id"], kind, person=person, login_key=key)

    # ------------------------------------------------------------------ sessions
    def _issue(self, con, user_id, kind, tenant_id=None, staff_id=None, absolute=None, person=None, login_key=None, provider=None):
        token, now = secrets.token_urlsafe(32), self.now()
        absolute = absolute or iso(now + timedelta(hours=self.setting(con, "staff_absolute_hours")))
        idle = min(iso(now + timedelta(minutes=self.setting(con, f"{kind}_idle_minutes"))), absolute)
        con.execute("INSERT INTO asknone.staff_sessions(token_hash,session_ref,user_id,kind,provider,tenant_id,staff_id,created_at,last_seen_at,"
                    "idle_expires_at,absolute_expires_at,person_key,login_key) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (token_hash(token), "SS-" + secrets.token_hex(6), user_id, kind, provider or self.provider, tenant_id, staff_id, iso(now), iso(now), idle, absolute,
                     person, login_key))
        return token

    def session(self, token, kind="staff", touch=False, con=None, lock=False):
        """The live session row with its user, or None."""
        if con is None:
            with self.db.control() as c:
                return self.session(token, kind, touch, c, lock)
        s = con.execute("SELECT s.*, u.display_name AS user_name, u.login, u.status AS user_status FROM asknone.staff_sessions s "
                        "JOIN asknone.users u ON u.id=s.user_id WHERE s.token_hash=%s AND s.kind=%s AND s.ended_at IS NULL"
                        + (" FOR UPDATE OF s" if lock else ""), (token_hash(token), kind)).fetchone()
        now = iso(self.now())
        if not s or s["user_status"] != "ACTIVE" or now > s["idle_expires_at"] or now > s["absolute_expires_at"]:
            return None
        if touch:
            idle = iso(self.now() + timedelta(minutes=self.setting(con, f"{kind}_idle_minutes")))
            con.execute("UPDATE asknone.staff_sessions SET last_seen_at=%s, idle_expires_at=%s WHERE token_hash=%s",
                        (now, min(idle, s["absolute_expires_at"]), s["token_hash"]))
        return s

    def end(self, token, reason="logout", kind="staff") -> bool:
        with self.db.control() as con:
            return con.execute("UPDATE asknone.staff_sessions SET ended_at=%s, end_reason=%s WHERE token_hash=%s AND kind=%s AND ended_at IS NULL",
                               (iso(self.now()), reason, token_hash(token), kind)).rowcount == 1

    def hospitals_of(self, user_id, con=None):
        """The hospitals this user may enter now."""
        if con is None:
            with self.db.control() as c:
                return self.hospitals_of(user_id, c)
        return con.execute("SELECT m.tenant_id AS hospital_id, t.name, m.staff_id, m.status FROM asknone.memberships m JOIN asknone.tenants t "
                           "ON t.id=m.tenant_id WHERE m.user_id=%s AND m.status<>'DEACTIVATED' AND t.status IN ('ONBOARDING','ACTIVE') "
                           "ORDER BY m.tenant_id", (user_id,)).fetchall()

    def enter(self, token, hospital_id):
        """Enter or switch to a hospital of the signed-in user. Returns a new token; the old one ends. The requested id only selects among the
        user's own memberships. Entering accepts an invitation."""
        with self.db.control() as con:
            s = self.session(token, con=con, lock=True)
            if s is None:
                raise NotSignedIn("Please sign in again.")
            m = next((m for m in self.hospitals_of(s["user_id"], con) if m["hospital_id"] == hospital_id), None)
            if m is None:
                return None
            if m["status"] == "INVITED":
                con.execute("UPDATE asknone.memberships SET status='ACTIVE', updated_at=%s WHERE tenant_id=%s AND staff_id=%s AND status='INVITED'",
                            (iso(self.now()), hospital_id, m["staff_id"]))
            con.execute("UPDATE asknone.staff_sessions SET ended_at=%s, end_reason='switched' WHERE token_hash=%s", (iso(self.now()), s["token_hash"]))
            return self._issue(con, s["user_id"], "staff", hospital_id, m["staff_id"], s["absolute_expires_at"], s["person_key"], s["login_key"], s["provider"])


class TenantStaffAuth:
    """The staff authentication StaffScope works with, for one hospital. A token of any other hospital is not signed in here."""

    def __init__(self, identity, store):
        self.identity, self.store, self.provider = identity, store, identity.provider

    def authenticate(self, token, touch=False):
        tenant = self.store.tenant_id
        with self.identity.db.control() as con:
            s = self.identity.session(token, touch=touch, con=con)
            if s is None or s["tenant_id"] != tenant:
                return None
            m = con.execute("SELECT m.display_name, t.status FROM asknone.memberships m JOIN asknone.tenants t ON t.id=m.tenant_id "
                            "WHERE m.tenant_id=%s AND m.staff_id=%s AND m.user_id=%s AND m.status='ACTIVE' AND t.status IN ('ONBOARDING','ACTIVE')",
                            (tenant, s["staff_id"], s["user_id"])).fetchone()
            if m is None:
                return None
            grants = con.execute("SELECT r.name, r.on_duty_only, p.permission, c.administrative, c.sensitive FROM asknone.membership_roles mr "
                                 "JOIN asknone.roles r ON r.tenant_id=mr.tenant_id AND r.id=mr.role_id "
                                 "LEFT JOIN asknone.role_permissions p ON p.tenant_id=r.tenant_id AND p.role_id=r.id "
                                 "LEFT JOIN asknone.permissions c ON c.key=p.permission WHERE mr.tenant_id=%s AND mr.staff_id=%s",
                                 (tenant, s["staff_id"])).fetchall()
            # THE check of independent approval, on every call: a sensitive permission counts only if this very person was approved for it. An
            # approval names the verified person; a session that is not that person's (a password sign-in, another account) does not get it.
            approved = {r["item"] for r in con.execute(
                "SELECT item FROM asknone.access_grants WHERE tenant_id=%s AND staff_id=%s AND ended_at IS NULL AND (origin<>'request' OR recipient_person=%s)",
                (tenant, s["staff_id"], s["person_key"])).fetchall()}
            teams = [r["team"] for r in con.execute(
                "SELECT DISTINCT team FROM asknone.effective_placements WHERE tenant_id=%s AND staff_id=%s AND team IS NOT NULL ORDER BY 1",
                (tenant, s["staff_id"])).fetchall()]
        for g in grants:
            if g["sensitive"] and g["permission"] not in approved and not (g["on_duty_only"] and f"{g['permission']}@duty" in approved):
                g["permission"] = None
        if any(g["on_duty_only"] for g in grants) and not self._on_duty(s["staff_id"]):
            grants = [g for g in grants if not g["on_duty_only"]]
        if m["status"] == "ONBOARDING":                   # setting the hospital up; no patient work before it is activated
            grants = [g for g in grants if g["administrative"] or g["permission"] == "roster.manage"]
        return StaffPrincipal(s["staff_id"], m["display_name"], tuple(sorted({g["name"] for g in grants})), tuple(teams), s["session_ref"], s["provider"],
                              frozenset(g["permission"] for g in grants if g["permission"]))

    def _on_duty(self, staff_id):
        now = iso(self.store.now())
        with self.store.connect(False) as con:
            return con.execute("SELECT 1 FROM roster_shifts WHERE staff_id=? AND cancelled_at IS NULL AND starts_at<=? AND ends_at>? LIMIT 1",
                               (staff_id, now, now)).fetchone() is not None

    def list_accounts(self, active_only=True):
        from ..staff.directory import StaffAccount
        with self.store.connect(False) as con:
            rows = con.execute("SELECT * FROM staff_accounts ORDER BY staff_id").fetchall()
        return [StaffAccount(r["staff_id"], r["display_name"], tuple(json.loads(r["roles_json"])), tuple(json.loads(r["teams_json"])), bool(r["active"]))
                for r in rows if r["active"] or not active_only]

    def logout(self, token):
        return self.identity.end(token)


def has_admin(con) -> bool:
    """Does this hospital (a tenant connection) still have an active employee who can manage both staff and roles?"""
    marks = ",".join("?" * len(ADMIN_CORE))
    return con.execute(f"SELECT m.staff_id FROM memberships m JOIN membership_roles mr ON mr.staff_id=m.staff_id JOIN roles r ON r.id=mr.role_id "
                       f"JOIN role_permissions p ON p.role_id=mr.role_id WHERE m.status='ACTIVE' AND r.on_duty_only=FALSE AND p.permission IN ({marks}) "
                       f"GROUP BY m.staff_id HAVING COUNT(DISTINCT p.permission)={len(ADMIN_CORE)} LIMIT 1", tuple(sorted(ADMIN_CORE))).fetchone() is not None
