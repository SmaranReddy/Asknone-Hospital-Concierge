"""What AskNone's platform administrators do: the hospital registry, a new hospital's first administrator and access approver, platform
settings, and the accounts of the platform administrators themselves (ADR-022, ADR-023).

One administrator can end another's access at once, but making one, or bringing one back, needs a second administrator who is provably another
person. The first two come from the operator's command line (scripts/backend_db.py create-platform-admin), which refuses once two are active.

Everything here runs on the control connection, whose database role has no privilege on patients, conversations, requests or any other
patient data. The one way to a patient record is an ELEVATION: one patient, a written reason, approved by an administrator of that
hospital, read-only, for minutes, ended by the hospital at any time, and written to both audit logs on every read.
"""
import json
import secrets
from datetime import datetime, timedelta

from .. import hospital_config as hc, ports
from . import permissions
from .db import PgStore
from .access import Conflict, _name, _reason
from .identity import SETTINGS, NotSignedIn, iso, new_id, platform_audit
from .scope import NotFound

STARTER = hc.ROOT / "config" / "hospitals" / "hospital-b-advanced" / "manifest.json"
NO_PERSON_PLATFORM = ("independent approval needs single sign-on that identifies the person (ASKNONE_STAFF_OIDC_PERSON_CLAIM); this sign-in does not prove "
                      "who you are")
MOVES = {"ACTIVE": {"ONBOARDING", "SUSPENDED"}, "SUSPENDED": {"ACTIVE"}, "DEACTIVATED": {"ONBOARDING", "ACTIVE", "SUSPENDED"}}


def starter_manifest(hospital_id, name):
    """A valid first configuration for a new hospital: a generic team structure, no data source connected, no hospital information
    invented. Its SLAs and routing are a starting point the hospital must review and replace through its own configuration approval."""
    raw = json.loads(STARTER.read_text(encoding="utf-8"))
    raw["hospital"] = {"id": hospital_id, "name": name}
    raw["config_version"] = "starter-1"
    raw["approval"] = {"status": "draft", "approved_by": None, "approved_at": None,
                       "note": "AskNone starter configuration: generic teams and SLAs, not this hospital's policy. Review and replace it."}
    for team in raw["teams"].values():
        team["contact"] = None
    raw["hospital_info"] = dict.fromkeys(raw["hospital_info"])
    raw["data_domains"] = {d: {"adapter": "unavailable", "owner_team": v["owner_team"]} for d, v in raw["data_domains"].items()}
    return raw


def create_tenant(con, actor, hospital_id, name, now, raw=None, synthetic=True, clock_spec=None):
    """The registry row, the first configuration, the role templates and one department per team, in the caller's control transaction."""
    raw = raw or starter_manifest(hospital_id, name)
    cfg = hc.from_dict(raw, "onboarding")
    if cfg.hospital_id != hospital_id:
        raise ValueError("the configuration names another hospital")
    if con.execute("SELECT 1 FROM asknone.tenants WHERE id=%s", (hospital_id,)).fetchone():
        raise Conflict("a hospital with this id exists")
    con.execute("INSERT INTO asknone.tenants(id,name,synthetic,clock_spec,created_by,created_at,updated_at) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                (hospital_id, name, synthetic, clock_spec, actor, now, now))
    by = f"platform:{actor}"
    gate = [{"name": "onboarding", "passed": True, "detail": "schema and safety floor validated; not reviewed by the hospital"}]
    con.execute("INSERT INTO asknone.config_versions(tenant_id,fingerprint,hospital_id,config_version,content_json,status,proposed_by,proposed_by_label,"
                "proposed_at,proposal_note,gate_passed,gate_report_json,changed_sections_json,decided_at) VALUES(%s,%s,%s,%s,%s,'APPROVED',%s,%s,%s,%s,1,%s,'[]',%s)",
                (hospital_id, cfg.fingerprint, hospital_id, cfg.config_version, json.dumps(cfg.raw, sort_keys=True, ensure_ascii=False), by, by, now,
                 "First configuration, created with the hospital", json.dumps(gate), now))
    con.execute("INSERT INTO asknone.config_approvals(tenant_id,fingerprint,staff_id,staff_label,provider,decision,note,decided_at) "
                "VALUES(%s,%s,%s,%s,'platform-onboarding','APPROVE','Onboarding only: the hospital has not reviewed this configuration',%s)",
                (hospital_id, cfg.fingerprint, by, by, now))
    con.execute("INSERT INTO asknone.config_activations(tenant_id,fingerprint,hospital_id,staff_id,staff_label,provider,reason,activated_at) "
                "VALUES(%s,%s,%s,%s,%s,'platform-onboarding','onboarding',%s)", (hospital_id, cfg.fingerprint, hospital_id, by, by, now))
    for key, (role, description, perms) in permissions.TEMPLATES.items():
        role_id = new_id("ROLE")
        con.execute("INSERT INTO asknone.roles(tenant_id,id,name,description,template,updated_at) VALUES(%s,%s,%s,%s,%s,%s)",
                    (hospital_id, role_id, role, description, key, now))
        for perm in sorted(perms):
            con.execute("INSERT INTO asknone.role_permissions(tenant_id,role_id,permission) VALUES(%s,%s,%s)", (hospital_id, role_id, perm))
    site = new_id("SITE")
    con.execute("INSERT INTO asknone.sites(tenant_id,id,name) VALUES(%s,%s,'Main site')", (hospital_id, site))
    for team in cfg.teams:
        con.execute("INSERT INTO asknone.departments(tenant_id,id,site_id,name,team) VALUES(%s,%s,%s,%s,%s)", (hospital_id, new_id("DEPT"), site, team, team))
    platform_audit(con, actor, "hospital.created", hospital_id, name=name, synthetic=synthetic, config=cfg.fingerprint[:16])


def _invite_first(con, identity, actor, hospital_id, template, login, display_name, subject, now, event):
    role = con.execute("SELECT id FROM asknone.roles WHERE tenant_id=%s AND template=%s", (hospital_id, template)).fetchone()
    if not role:
        raise NotFound("no such hospital")
    user_id = identity.find_or_add_user(con, login, display_name, subject, f"platform:{actor}", hospital_id=hospital_id)
    if con.execute("SELECT 1 FROM asknone.memberships WHERE tenant_id=%s AND user_id=%s", (hospital_id, user_id)).fetchone():
        raise Conflict("this person already has an account at this hospital")
    # an earlier invitation of the same kind nobody accepted (a mistyped login) stops working
    for old in con.execute("UPDATE asknone.memberships m SET status='DEACTIVATED', updated_at=%s WHERE tenant_id=%s AND status='INVITED' AND created_by LIKE "
                           "'platform:%%' AND EXISTS (SELECT 1 FROM asknone.membership_roles mr WHERE mr.tenant_id=m.tenant_id AND mr.staff_id=m.staff_id AND "
                           "mr.role_id=%s) RETURNING staff_id", (now, hospital_id, role["id"])).fetchall():
        con.execute("UPDATE asknone.access_grants SET ended_at=%s, ended_by=%s, end_reason='invitation replaced' WHERE tenant_id=%s AND staff_id=%s AND ended_at IS NULL",
                    (now, f"platform:{actor}", hospital_id, old["staff_id"]))
    staff_id = "ST-" + secrets.token_hex(4).upper()
    con.execute("INSERT INTO asknone.memberships(tenant_id,staff_id,user_id,display_name,created_by,created_at,updated_at) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                (hospital_id, staff_id, user_id, display_name, f"platform:{actor}", now, now))
    con.execute("INSERT INTO asknone.membership_roles(tenant_id,staff_id,role_id,granted_by,granted_at) VALUES(%s,%s,%s,%s,%s)",
                (hospital_id, staff_id, role["id"], f"platform:{actor}", now))
    platform_audit(con, actor, event, hospital_id, staff_id=staff_id, user_id=user_id)
    return staff_id


def assign_first_admin(con, identity, actor, hospital_id, login, display_name, now, subject=None):
    """Invite the first Hospital Super Admin. Refused once an administrator is active: from then on only the hospital manages its people."""
    con.execute("SELECT 1 FROM asknone.tenants WHERE id=%s FOR UPDATE", (hospital_id,))
    if active_admins(con, hospital_id):
        raise Conflict("this hospital already has an active administrator; only the hospital can add more")
    return _invite_first(con, identity, actor, hospital_id, permissions.ADMIN_TEMPLATE, login, display_name, subject, now, "hospital.first_admin_invited")


def assign_first_approver(con, identity, actor, hospital_id, login, display_name, now, subject=None):
    """Invite the first person who may approve patient access, so that the hospital's administrator never appoints their own approver. Refused once
    one is active: further approvers need the approval of an existing one."""
    con.execute("SELECT 1 FROM asknone.tenants WHERE id=%s FOR UPDATE", (hospital_id,))
    if approvers(con, hospital_id):
        raise Conflict("this hospital already has an active access approver; only the hospital can add more")
    staff_id = _invite_first(con, identity, actor, hospital_id, permissions.APPROVER_TEMPLATE, login, display_name, subject, now, "hospital.first_approver_invited")
    con.execute("INSERT INTO asknone.access_grants(tenant_id,staff_id,item,origin,granted_by,granted_at) VALUES(%s,%s,'grants.approve','platform',%s,%s)",
                (hospital_id, staff_id, f"platform:{actor}", now))
    return staff_id


def approvers(con, hospital_id):
    return [r["staff_id"] for r in con.execute(
        "SELECT DISTINCT g.staff_id FROM asknone.access_grants g JOIN asknone.memberships m USING (tenant_id, staff_id) JOIN asknone.users u ON u.id=m.user_id "
        "JOIN asknone.membership_roles mr USING (tenant_id, staff_id) JOIN asknone.role_permissions rp ON rp.tenant_id=mr.tenant_id AND rp.role_id=mr.role_id AND "
        "rp.permission='grants.approve' WHERE g.tenant_id=%s AND g.item='grants.approve' AND g.ended_at IS NULL AND m.status='ACTIVE' AND u.status='ACTIVE'",
        (hospital_id,)).fetchall()]


def active_admins(con, hospital_id):
    core = sorted(permissions.ADMIN_CORE)
    return [r["staff_id"] for r in con.execute(
        "SELECT m.staff_id FROM asknone.memberships m JOIN asknone.membership_roles mr USING (tenant_id, staff_id) JOIN asknone.role_permissions p "
        "ON p.tenant_id=mr.tenant_id AND p.role_id=mr.role_id JOIN asknone.users u ON u.id=m.user_id WHERE m.tenant_id=%s AND m.status='ACTIVE' AND "
        "u.status='ACTIVE' AND p.permission=ANY(%s) GROUP BY m.staff_id HAVING count(DISTINCT p.permission)=%s", (hospital_id, core, len(core))).fetchall()]


class PlatformAdmin:
    def __init__(self, identity, token):
        self.identity, self.db, self._token = identity, identity.db, token
        self.user                                         # fail now if this is not a live platform session

    @property
    def user(self):
        s = self.identity.session(self._token, "platform")
        if s is None:
            raise NotSignedIn("Please sign in as a platform administrator.")
        return s

    def _now(self):
        return iso(self.identity.now())

    # ------------------------------------------------------------------ hospitals
    def hospitals(self, hospital_id=None):
        """Operational metadata only: state, configuration version and head counts. Nothing about patients: this role cannot read them."""
        self.user
        with self.db.control() as con:
            rows = con.execute("SELECT t.*, (SELECT count(*) FROM asknone.memberships m WHERE m.tenant_id=t.id AND m.status='ACTIVE') AS active_employees, "
                               "(SELECT count(*) FROM asknone.departments d WHERE d.tenant_id=t.id AND d.active) AS departments, "
                               "(SELECT v.config_version FROM asknone.config_activations a JOIN asknone.config_versions v USING (tenant_id, fingerprint) "
                               "WHERE a.tenant_id=t.id ORDER BY a.id DESC LIMIT 1) AS config_version, "
                               "(SELECT max(s.last_seen_at) FROM asknone.staff_sessions s WHERE s.tenant_id=t.id) AS last_staff_activity "
                               "FROM asknone.tenants t WHERE %s::text IS NULL OR t.id=%s ORDER BY t.id", (hospital_id, hospital_id)).fetchall()
            for r in rows:
                r["active_administrators"] = len(active_admins(con, r["id"]))
                r["active_access_approvers"] = len(approvers(con, r["id"]))
        if hospital_id and not rows:
            raise NotFound("no such hospital")
        return rows

    def usage(self, days=30):
        """Adoption of the platform: hospitals by state, accounts and staff sign-ins. Registry data only; this role cannot read a request, a patient or a hospital's reports."""
        self.user
        since = iso(self.identity.now() - timedelta(days=days))
        with self.db.control() as con:
            hospitals = con.execute(
                "SELECT t.id, t.name, t.status, t.synthetic, t.created_at, (SELECT count(*) FROM asknone.memberships m WHERE m.tenant_id=t.id AND m.status='ACTIVE') AS active_employees, "
                "(SELECT count(*) FROM asknone.memberships m WHERE m.tenant_id=t.id AND m.status='INVITED') AS invited_employees, "
                "(SELECT count(*) FROM asknone.staff_sessions s WHERE s.tenant_id=t.id AND s.created_at>=%s) AS sessions, "
                "(SELECT count(DISTINCT s.staff_id) FROM asknone.staff_sessions s WHERE s.tenant_id=t.id AND s.created_at>=%s) AS people_signed_in, "
                "(SELECT max(s.last_seen_at) FROM asknone.staff_sessions s WHERE s.tenant_id=t.id) AS last_staff_activity FROM asknone.tenants t ORDER BY t.id", (since, since)).fetchall()
            events = con.execute("SELECT event_type, count(*) AS n FROM asknone.platform_audit WHERE created_at>=%s GROUP BY event_type ORDER BY n DESC, event_type", (since,)).fetchall()
        states = {s: sum(h["status"] == s for h in hospitals) for s in ("ONBOARDING", "ACTIVE", "SUSPENDED", "DEACTIVATED")}
        return {"days": days, "since": since, "hospitals_by_status": states, "hospitals": hospitals, "administrative_actions": events,
                "not_available": "Health of a hospital's integrations is known only inside the hospital's own service and is not collected here."}

    def create_hospital(self, hospital_id, name, synthetic=True):
        u = self.user
        with self.db.control() as con:
            create_tenant(con, u["user_id"], hospital_id, _name(name, "a hospital name"), self._now(), synthetic=synthetic)
        return self.hospitals(hospital_id)[0]

    def rename_hospital(self, hospital_id, name):
        u, name = self.user, _name(name, "a hospital name")
        with self.db.control() as con:
            if con.execute("UPDATE asknone.tenants SET name=%s, updated_at=%s WHERE id=%s", (name, self._now(), hospital_id)).rowcount != 1:
                raise NotFound("no such hospital")
            platform_audit(con, u["user_id"], "hospital.renamed", hospital_id, name=name)

    def set_status(self, hospital_id, status, reason):
        """Activate, suspend or deactivate. A suspended or deactivated hospital is refused by the database itself from the next statement."""
        u, reason = self.user, _name(reason, "a reason", 300)
        with self.db.control() as con:
            t = con.execute("SELECT status FROM asknone.tenants WHERE id=%s FOR UPDATE", (hospital_id,)).fetchone()
            if not t:
                raise NotFound("no such hospital")
            if t["status"] not in MOVES[status]:
                raise Conflict(f"a hospital that is {t['status']} cannot become {status}")
            if status == "ACTIVE" and not active_admins(con, hospital_id):
                raise Conflict("the hospital needs an administrator who has signed in before it can be activated")
            con.execute("UPDATE asknone.tenants SET status=%s, status_reason=%s, updated_at=%s WHERE id=%s", (status, reason, self._now(), hospital_id))
            if status != "ACTIVE":
                con.execute("UPDATE asknone.staff_sessions SET ended_at=%s, end_reason='hospital_unavailable' WHERE tenant_id=%s AND ended_at IS NULL",
                            (self._now(), hospital_id))
            platform_audit(con, u["user_id"], f"hospital.{status.lower()}", hospital_id, before=t["status"], reason=reason)

    def assign_first_admin(self, hospital_id, login, display_name, subject=None):
        u = self.user
        with self.db.control() as con:
            return assign_first_admin(con, self.identity, u["user_id"], hospital_id, _name(login, "login", 200).lower(), _name(display_name, "name"), self._now(), subject)

    def assign_first_approver(self, hospital_id, login, display_name, subject=None):
        u = self.user
        with self.db.control() as con:
            return assign_first_approver(con, self.identity, u["user_id"], hospital_id, _name(login, "login", 200).lower(), _name(display_name, "name"), self._now(), subject)

    def first_password(self, hospital_id, staff_id):
        """For the first administrator or approver who was just invited: shown once."""
        self.user
        with self.db.control() as con:
            m = con.execute("SELECT user_id FROM asknone.memberships WHERE tenant_id=%s AND staff_id=%s AND status='INVITED'", (hospital_id, staff_id)).fetchone()
        return self.identity.first_password(m["user_id"], hospital_id) if m else None

    def configuration(self, hospital_id):
        """The hospital's active configuration, read-only: versions, teams, connected data sources. The hospital changes it, not the platform."""
        self.user
        with self.db.control() as con:
            rows = con.execute("SELECT v.config_version, v.content_json, v.fingerprint, a.activated_at, a.staff_label AS activated_by, a.reason FROM asknone.config_activations a "
                               "JOIN asknone.config_versions v USING (tenant_id, fingerprint) WHERE a.tenant_id=%s ORDER BY a.id DESC", (hospital_id,)).fetchall()
        if not rows:
            raise NotFound("no such hospital")
        raw = json.loads(rows[0]["content_json"])
        return {"config_version": rows[0]["config_version"], "fingerprint": rows[0]["fingerprint"], "approval": raw.get("approval", {}).get("status"),
                "teams": sorted(raw["teams"]), "data_sources": {k: v["adapter"] for k, v in raw["data_domains"].items()},
                "activations": [{k: r[k] for k in ("config_version", "activated_at", "activated_by", "reason")} for r in rows]}

    # ------------------------------------------------------------------ platform administrators
    def administrators(self):
        me = self.user["user_id"]
        with self.db.control() as con:
            now = self._now()
            return [{**r, "you": r["id"] == me} for r in con.execute(
                "SELECT u.id, u.login, u.display_name, u.status, u.created_at, i.verified_name, i.person_key IS NOT NULL AS verified_person, "
                "(SELECT max(s.created_at) FROM asknone.staff_sessions s WHERE s.user_id=u.id) AS last_sign_in, "
                "(SELECT count(*) FROM asknone.staff_sessions s WHERE s.user_id=u.id AND s.ended_at IS NULL AND s.idle_expires_at>%s AND s.absolute_expires_at>%s) AS open_sessions "
                "FROM asknone.users u LEFT JOIN asknone.user_identities i ON i.user_id=u.id WHERE u.kind='platform' ORDER BY u.status, u.login", (now, now)).fetchall()]

    def administrator_requests(self):
        self.user
        with self.db.control() as con:
            return con.execute("SELECT r.id, r.action, r.user_id, r.login, r.display_name, r.subject, r.reason, r.status, r.requested_by, q.display_name AS requested_by_name, "
                               "r.requested_at, r.requested_person IS NOT NULL AS requester_verified, r.decided_by, d.display_name AS decided_by_name, r.decided_at, r.note "
                               "FROM asknone.platform_admin_requests r JOIN asknone.users q ON q.id=r.requested_by LEFT JOIN asknone.users d ON d.id=r.decided_by "
                               "ORDER BY r.requested_at DESC, r.id").fetchall()

    def _change(self, con):
        """One change to platform administrators at a time, by somebody who still is one."""
        con.execute("SELECT pg_advisory_xact_lock(727006)")
        s = self.identity.session(self._token, "platform", con=con)
        if s is None:
            raise NotSignedIn("Please sign in as a platform administrator.")
        return s

    @staticmethod
    def _administrator(con, user_id):
        a = con.execute("SELECT * FROM asknone.users WHERE id=%s AND kind='platform'", (user_id,)).fetchone()
        if a is None:
            raise NotFound("no such platform administrator")
        return a

    def request_administrator(self, login, display_name, reason, subject=None):
        """Ask for a new platform administrator. Nothing exists until another administrator approves."""
        login, display_name, reason, subject = _name(login, "login", 200).lower(), _name(display_name, "name"), _reason(reason), (subject or "").strip() or None
        if bool(subject) != bool(self.identity.sso):
            raise ValueError("the person's subject at the identity provider is required" if self.identity.sso else "no identity provider is configured, so a subject cannot be used")
        return self._request("INVITE", None, login, display_name, subject, reason)

    def request_reactivation(self, user_id, reason):
        reason = _reason(reason)
        with self.db.control() as con:
            a = self._administrator(con, user_id)
        if a["status"] == "ACTIVE":
            raise Conflict("this administrator is active")
        return self._request("REACTIVATE", user_id, a["login"], a["display_name"], None, reason)

    def _request(self, action, user_id, login, display_name, subject, reason):
        rid = new_id("PADM")
        with self.db.control() as con:
            u = self._change(con)
            if action == "INVITE" and con.execute("SELECT 1 FROM asknone.users WHERE login=%s", (login,)).fetchone():
                raise Conflict("this login cannot be used")
            if con.execute("SELECT 1 FROM asknone.platform_admin_requests WHERE login=%s AND status='PENDING'", (login,)).fetchone():
                raise Conflict("a request for this login is already waiting")
            con.execute("INSERT INTO asknone.platform_admin_requests(id,action,user_id,login,display_name,issuer,subject,reason,requested_by,requested_person,requested_at) "
                        "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", (rid, action, user_id, login, display_name, subject and self.identity.sso.settings.issuer, subject, reason,
                                                                     u["user_id"], u["person_key"], self._now()))
            platform_audit(con, u["user_id"], f"platform_admin.{action.lower()}_requested", request=rid, login=login, reason=reason, requester_verified=bool(u["person_key"]))
        return rid

    def decide_administrator_request(self, request_id, decision, note):
        """approve | reject by another administrator, withdraw by the one who asked."""
        note, refused = _name(note, "a note", 500), None
        with self.db.control() as con:
            u = self._change(con)
            r = con.execute("SELECT * FROM asknone.platform_admin_requests WHERE id=%s FOR UPDATE", (request_id,)).fetchone()
            if r is None:
                raise NotFound("no such request")
            if r["status"] != "PENDING":
                raise Conflict(f"this request is {r['status']}")
            if decision == "withdraw":
                refused = None if r["requested_by"] == u["user_id"] else "only the administrator who asked can withdraw a request"
            elif r["requested_by"] == u["user_id"]:
                refused = "nobody decides on their own request"
            elif decision == "approve":
                refused = (NO_PERSON_PLATFORM if u["person_key"] is None else
                           "the requester's sign-in did not prove who they are; they must ask again after signing in with single sign-on" if r["requested_person"] is None else
                           "the requester and the approver are the same person" if r["requested_person"] == u["person_key"] else
                           "the requester is no longer an active administrator" if self._administrator(con, r["requested_by"])["status"] != "ACTIVE" else None)
            if refused is None:
                new = {"approve": "APPROVED", "reject": "REJECTED", "withdraw": "WITHDRAWN"}[decision]
                con.execute("UPDATE asknone.platform_admin_requests SET status=%s, decided_by=%s, decided_person=%s, decided_at=%s, note=%s WHERE id=%s",
                            (new, u["user_id"], u["person_key"], self._now(), note, request_id))
                user_id = r["user_id"]
                if new == "APPROVED" and r["action"] == "INVITE":
                    user_id = self.identity.find_or_add_user(con, r["login"], r["display_name"], r["subject"], f"platform:{r['requested_by']}", "platform", request_id)
                elif new == "APPROVED":
                    con.execute("UPDATE asknone.users SET status='ACTIVE', approval_id=%s WHERE id=%s", (request_id, user_id))
                platform_audit(con, u["user_id"], f"platform_admin.{r['action'].lower()}_{new.lower()}", request=request_id, user_id=user_id, login=r["login"],
                               requested_by=r["requested_by"], reason=r["reason"], note=note)
        if refused:
            with self.db.control() as con:                # written although the decision itself failed
                platform_audit(con, u["user_id"], "platform_admin.approval_refused", request=request_id, decision=decision, why=refused)
            raise PermissionError(f"Not approved: {refused}.")
        return {"status": new, "user_id": user_id}

    def deactivate_administrator(self, user_id, reason):
        """At once, by one administrator, because taking a lost or misused account away must not wait for a second person. Never the last one."""
        reason = _name(reason, "a reason", 300)
        with self.db.control() as con:
            u = self._change(con)
            a = self._administrator(con, user_id)
            if a["status"] != "ACTIVE":
                raise Conflict("this administrator is already deactivated")
            if not con.execute("SELECT 1 FROM asknone.users u WHERE u.kind='platform' AND u.status='ACTIVE' AND u.id<>%s AND EXISTS (SELECT 1 FROM asknone.staff_sessions s "
                               "WHERE s.user_id=u.id) LIMIT 1", (user_id,)).fetchone():       # an administrator who never signed in may be a mistyped login
                raise Conflict("this is the last active platform administrator who has signed in; AskNone would be locked out")
            con.execute("UPDATE asknone.users SET status='DISABLED' WHERE id=%s", (user_id,))
            ended = self._end_sessions(con, user_id, "deactivated")
            platform_audit(con, u["user_id"], "platform_admin.deactivated", user_id=user_id, login=a["login"], reason=reason, sessions_ended=ended)

    def end_administrator_sessions(self, user_id, reason):
        reason = _name(reason, "a reason", 300)
        with self.db.control() as con:
            u = self._change(con)
            a = self._administrator(con, user_id)
            ended = self._end_sessions(con, user_id, "ended_by_administrator")
            platform_audit(con, u["user_id"], "platform_admin.sessions_ended", user_id=user_id, login=a["login"], reason=reason, sessions_ended=ended)
        return ended

    def _end_sessions(self, con, user_id, why):
        return con.execute("UPDATE asknone.staff_sessions SET ended_at=%s, end_reason=%s WHERE user_id=%s AND ended_at IS NULL", (self._now(), why, user_id)).rowcount

    # ------------------------------------------------------------------ settings and audit
    def settings(self):
        self.user
        with self.db.control() as con:
            return {k: {"value": self.identity.setting(con, k), "min": lo, "max": hi} for k, (_d, lo, hi) in SETTINGS.items()}

    def change_setting(self, key, value):
        u = self.user
        if key not in SETTINGS:
            raise NotFound("no such setting")
        _default, lo, hi = SETTINGS[key]
        if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
            raise ValueError(f"{key} must be a whole number from {lo} to {hi}")
        with self.db.control() as con:
            con.execute("INSERT INTO asknone.platform_settings(key,value,updated_by,updated_at) VALUES(%s,%s,%s,%s) ON CONFLICT (key) DO UPDATE SET "
                        "value=excluded.value, updated_by=excluded.updated_by, updated_at=excluded.updated_at", (key, value, u["user_id"], self._now()))
            platform_audit(con, u["user_id"], "setting.changed", key=key, value=value)

    def audit(self, limit=200, actor=None):
        self.user
        with self.db.control() as con:
            return con.execute("SELECT a.*, u.display_name AS actor_name FROM asknone.platform_audit a LEFT JOIN asknone.users u ON u.id=a.actor "
                               "WHERE %s::text IS NULL OR a.actor=%s ORDER BY a.id DESC LIMIT %s", (actor, actor, limit)).fetchall()

    # ------------------------------------------------------------------ exceptional access to one patient record
    def request_elevation(self, hospital_id, patient_id, reason, minutes):
        u, reason = self.user, _name(reason, "a reason", 500)
        if len(reason) < 10:
            raise ValueError("explain why the access is needed (at least 10 characters)")
        with self.db.control() as con:
            top = self.identity.setting(con, "elevation_max_minutes")
            if not 1 <= minutes <= top:
                raise ValueError(f"at most {top} minutes")
            if not con.execute("SELECT 1 FROM asknone.tenants WHERE id=%s AND status='ACTIVE'", (hospital_id,)).fetchone():
                raise NotFound("no such active hospital")
            eid = new_id("ELEV")
            con.execute("INSERT INTO asknone.access_elevations(tenant_id,id,user_id,requester_name,patient_id,reason,minutes,requested_at,requester_person) "
                        "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)", (hospital_id, eid, u["user_id"], u["user_name"], patient_id, reason, minutes, self._now(), u["person_key"]))
            platform_audit(con, u["user_id"], "elevation.requested", hospital_id, elevation=eid, minutes=minutes, reason=reason)
        return eid

    def elevations(self):
        u = self.user
        with self.db.control() as con:
            return con.execute("SELECT * FROM asknone.access_elevations WHERE user_id=%s ORDER BY requested_at DESC", (u["user_id"],)).fetchall()

    def elevated_patient(self, elevation_id):
        """The one record an approved, unexpired elevation of THIS administrator names. Checked, and audited in both logs, on every read."""
        u, now = self.user, self.identity.now()
        with self.db.control() as con:
            e = con.execute("SELECT * FROM asknone.access_elevations WHERE id=%s AND user_id=%s", (elevation_id, u["user_id"])).fetchone()
            live = e and e["status"] == "APPROVED" and now < datetime.fromisoformat(e["expires_at"])
            platform_audit(con, u["user_id"], "elevation.read" if live else "elevation.denied", e and e["tenant_id"], elevation=str(elevation_id)[:40])
        if not live:
            raise PermissionError("there is no approved, unexpired access for this request")
        store = PgStore(self.db, e["tenant_id"])
        with store.connect() as con:                      # the hospital's log first: no record is read that the hospital cannot see was read
            store._audit(con, e["patient_id"], None, None, f"AskNone platform: {u['user_name']} [{u['user_id']}]", "elevation.viewed_patient",
                         {"elevation": e["id"], "approved_by": e["decided_by"], "expires_at": e["expires_at"]})
        patient = store.get_patient(e["patient_id"])
        if patient is None:
            raise NotFound("no such patient")
        return permissions.redact(ports.governed_view(patient, store.hospital, store.now()), lambda _p: True)
