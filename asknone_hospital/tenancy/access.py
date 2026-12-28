"""Independent approval of patient access in one hospital (ADR-023).

A role says what somebody WOULD be able to do. A sensitive permission (everything about patients, clinical data and family requests, and the
right to approve access itself) works only for a person who was approved for it: one row in access_grants per person and item. The check is in
TenantStaffAuth.authenticate, on every call, so it does not matter how a role or an employee came to be as they are: an invitation, a custom
role, an edited role and a reactivated account all end at the same missing row.

An ITEM is a permission, a permission limited to rostered shifts ("handoff.act@duty"), or a place ("place:SITE/DEPT/WARD/team") for somebody
who has patient permissions, because the place decides which patients those permissions reach.

An approval needs three different, independently verified people: who asks, who approves, who receives. Two logins are not two people, and an
e-mail address proves nothing; only single sign-on with a person claim does (sso.py). Without it every approval is refused.
"""
import json

from .identity import iso, new_id
from .scope import NotFound

APPROVE = "grants.approve"
NO_PERSON = ("independent approval needs single sign-on that identifies the person (ASKNONE_STAFF_OIDC_PERSON_CLAIM); "
             "this sign-in does not prove who you are, so patient access cannot be approved")


class Conflict(ValueError):
    pass


def _name(value, what, limit=120):
    value = " ".join(str(value or "").split())
    if not value or len(value) > limit:
        raise ValueError(f"{what} is required, at most {limit} characters")
    return value


def _reason(value):
    value = _name(value, "a reason", 500)
    if len(value) < 10:
        raise ValueError("explain why (at least 10 characters)")
    return value


def needed(con, staff_id):
    """The items this employee's roles and places call for."""
    rows = con.execute("SELECT rp.permission, r.on_duty_only FROM membership_roles mr JOIN roles r ON r.id=mr.role_id JOIN role_permissions rp ON rp.role_id=r.id "
                       "JOIN permissions c ON c.key=rp.permission WHERE mr.staff_id=? AND c.sensitive", (staff_id,)).fetchall()
    always = {r["permission"] for r in rows if not r["on_duty_only"]}
    items = always | {f"{r['permission']}@duty" for r in rows if r["permission"] not in always}
    if {i.partition("@")[0] for i in items} - {APPROVE}:
        items |= {place_key(r) for r in con.execute(
            "SELECT p.site_id, p.department_id, p.ward_id, d.team FROM staff_placements p LEFT JOIN departments d ON d.id=p.department_id WHERE p.staff_id=?",
            (staff_id,)).fetchall()}
    return items


def place_key(r):
    return f"place:{r['site_id']}/{r['department_id'] or ''}/{r['ward_id'] or ''}/{r['team'] or ''}"


def live(con, staff_id):
    return {r["item"]: r for r in con.execute("SELECT * FROM access_grants WHERE staff_id=? AND ended_at IS NULL", (staff_id,)).fetchall()}


def missing(con, staff_id):
    have = set(live(con, staff_id))
    return sorted(i for i in needed(con, staff_id) if i not in have and i.removesuffix("@duty") not in have)


def labels(con, items):
    """{item: words an administrator understands}."""
    names = {t: {r["id"]: r["name"] for r in con.execute(f"SELECT id, name FROM {t}").fetchall()} for t in ("sites", "departments", "wards")}
    known = {r["key"]: r["description"] for r in con.execute("SELECT key, description FROM permissions").fetchall()}
    out = {}
    for item in set(items):
        if item.startswith("place:"):
            site, dept, ward, team = item[6:].split("/", 3)
            place = " / ".join(names[t].get(x, x) for t, x in (("sites", site), ("departments", dept), ("wards", ward)) if x)
            out[item] = f"Patients at {place}" + (f", and requests of the team {team}" if team else "")
        else:
            key, _, duty = item.partition("@")
            out[item] = known.get(key, key) + (" (only during a rostered shift)" if duty else "")
    return out


class Access:
    """Mixed into HospitalAdmin."""

    def _session(self):
        return self.identity.session(self.scope._token)

    def _still(self, permission):
        """Asked again inside the write lock: a right that was withdrawn a moment ago must not finish the job."""
        p = self.scope.principal
        if not p.can(permission):
            raise PermissionError(f"Not permitted: {permission}.")
        return p

    def _end(self, con, staff_id, items, by, why):
        for item in sorted(items):
            con.execute("UPDATE access_grants SET ended_at=?, ended_by=?, end_reason=? WHERE staff_id=? AND item=? AND ended_at IS NULL",
                        (iso(self.identity.now()), by, why, staff_id, item))
        return sorted(items)

    def _lapse(self, con, p, staff_id, why):
        """An approval ends when the roles and places no longer call for it. Giving the role back later needs a new approval."""
        need = needed(con, staff_id)
        gone = self._end(con, staff_id, [i for i in live(con, staff_id) if i not in need and f"{i}@duty" not in need], p.staff_id, why)
        if gone:
            self._audit(con, p, "access.lapsed", employee=staff_id, items=gone, reason=why)
        return gone

    def _withdraw_pending(self, con, p, staff_id, why):
        for r in con.execute("SELECT id FROM access_requests WHERE staff_id=? AND status='PENDING'", (staff_id,)).fetchall():
            con.execute("UPDATE access_requests SET status='WITHDRAWN', decided_by=?, decided_at=?, note=? WHERE id=? AND status='PENDING'",
                        (p.staff_id, iso(self.identity.now()), why, r["id"]))
            self._audit(con, p, "access.withdrawn", request=r["id"], employee=staff_id, reason=why)

    def _ask(self, con, p, staff_id, reason):
        items = missing(con, staff_id)
        if not items:
            raise Conflict("this employee's roles and places need no further approval")
        if con.execute("SELECT 1 FROM access_requests WHERE staff_id=? AND status='PENDING'", (staff_id,)).fetchone():
            raise Conflict("a request for this employee is already waiting; withdraw it first")
        if APPROVE in {i.partition("@")[0] for i in items} and not p.can("roles.manage"):
            raise PermissionError("asking for an access approver needs roles.manage")
        rid, person = new_id("ACC"), self._session()["person_key"]
        con.execute("INSERT INTO access_requests(id,staff_id,items_json,reason,requested_by,requested_person,requested_at) VALUES(?,?,?,?,?,?,?)",
                    (rid, staff_id, json.dumps(items), _reason(reason), p.staff_id, person, iso(self.identity.now())))
        self._audit(con, p, "access.requested", request=rid, employee=staff_id, items=items, reason=reason, requester_verified=bool(person))
        return rid

    def _release(self, p, staff_id):
        """Conversations of somebody who may no longer handle them go back to their team's queue, so no family waits for them."""
        with self.store.connect(False) as con:
            have = live(con, staff_id)
            if con.execute("SELECT 1 FROM memberships WHERE staff_id=? AND status<>'DEACTIVATED'", (staff_id,)).fetchone() and (
                    "handoff.act" in have or "handoff.act@duty" in have):
                return []
            held = con.execute("SELECT id, assigned_to FROM handoffs WHERE accepted_by_id=? AND status IN ('HUMAN_ACTIVE','RETURNED_TO_AI')", (staff_id,)).fetchall()
        for h in held:
            self.store.reassign_handoff(h["id"], h["assigned_to"], p.label, "The owner can no longer handle requests here.")
        return [h["id"] for h in held]

    # ------------------------------------------------------------------ what administrators and approvers call
    def access_requests(self):
        p = self.scope.principal
        if not (p.can("staff.manage") or p.can(APPROVE)):
            self.scope._deny(p, "view access requests")
        with self.store.connect(False) as con:
            names = {m["staff_id"]: m for m in con.execute("SELECT staff_id, user_id, display_name FROM memberships").fetchall()}
            rows = con.execute("SELECT * FROM access_requests ORDER BY requested_at DESC, id").fetchall()
            words = labels(con, [i for r in rows for i in json.loads(r["items_json"])])
        people = self._identities()
        out = []
        for r in rows:
            who = people.get(names[r["staff_id"]]["user_id"], {})
            out.append({"id": r["id"], "status": r["status"], "reason": r["reason"], "items": json.loads(r["items_json"]),
                        "labels": {i: words[i] for i in json.loads(r["items_json"])}, "staff_id": r["staff_id"],
                        "employee": names[r["staff_id"]]["display_name"], "login": who.get("login"), "verified_name": who.get("verified_name"),
                        "requested_by": r["requested_by"], "requested_by_name": names[r["requested_by"]]["display_name"], "requested_at": r["requested_at"],
                        "requester_verified": r["requested_person"] is not None, "recipient_verified": bool(who.get("verified")),
                        "decided_by": r["decided_by"], "decided_by_name": r["decided_by"] and names[r["decided_by"]]["display_name"],
                        "decided_at": r["decided_at"], "note": r["note"]})
        return out

    def _identities(self):
        """Sign-in details of THIS hospital's employees, by user id."""
        with self.identity.db.control() as con:
            return {r["id"]: r for r in con.execute(
                "SELECT u.id, u.login, i.verified_name, i.person_key, i.person_key IS NOT NULL AS verified FROM asknone.memberships m JOIN asknone.users u ON u.id=m.user_id "
                "LEFT JOIN asknone.user_identities i ON i.user_id=u.id WHERE m.tenant_id=%s", (self.store.tenant_id,)).fetchall()}

    def request_access(self, staff_id, reason):
        p = self.scope.require("staff.manage")
        self._others(p, staff_id, "ask for patient access")
        with self.store.connect() as con:
            p = self._still("staff.manage")
            if self._member(con, staff_id)["status"] == "DEACTIVATED":
                raise Conflict("this employee is deactivated")
            return self._ask(con, p, staff_id, reason)

    def withdraw_access_request(self, request_id, note=""):
        p = self.scope.require("staff.manage")
        with self.store.connect() as con:
            r = con.execute("SELECT * FROM access_requests WHERE id=?", (request_id,)).fetchone()
            if not r:
                raise NotFound("no such access request")
            if r["status"] != "PENDING":
                raise Conflict(f"this access request is {r['status']}")
            self._withdraw_pending(con, p, r["staff_id"], note or "withdrawn")

    def decide_access(self, request_id, decision, note):
        """approve | reject, by somebody who neither asked nor receives. Approval grants exactly the items that were asked for, and only those the
        employee's roles still call for: a role widened in the meantime adds nothing."""
        p = self.scope.require(APPROVE)
        note, person = _name(note, "a note", 500), self._session()["person_key"]
        with self.store.connect(False) as con:
            r = con.execute("SELECT * FROM access_requests WHERE id=?", (request_id,)).fetchone()
            if not r:
                raise NotFound("no such access request")
            recipient = self._identities().get(self._member(con, r["staff_id"])["user_id"], {}).get("person_key")
        if p.staff_id in (r["requested_by"], r["staff_id"]):
            self.scope._deny(p, "decide on an access request one made or would benefit from", request_id)
        if decision == "approve" and r["status"] == "PENDING":
            if person is None:
                self._refuse(p, request_id, NO_PERSON)
            if r["requested_person"] is None:
                self._refuse(p, request_id, "the requester's sign-in did not prove who they are; they must ask again after signing in with single sign-on")
            if recipient is None:
                self._refuse(p, request_id, "the recipient has not yet proved who they are; they must sign in once with single sign-on")
            if len({person, r["requested_person"], recipient}) != 3:
                self._refuse(p, request_id, "the requester, the approver and the recipient must be three different people; two of these accounts belong to the same person")
        granted = []
        with self.store.connect() as con:
            p = self._still(APPROVE)
            r = con.execute("SELECT * FROM access_requests WHERE id=?", (request_id,)).fetchone()
            if r["status"] != "PENDING":
                raise Conflict(f"this access request is {r['status']}")
            if decision == "approve":
                asks = con.execute("SELECT 1 FROM memberships m JOIN membership_roles mr ON mr.staff_id=m.staff_id JOIN role_permissions rp ON rp.role_id=mr.role_id "
                                   "WHERE m.staff_id=? AND m.status='ACTIVE' AND rp.permission='staff.manage' LIMIT 1", (r["requested_by"],)).fetchone()
                if not asks or self._member(con, r["staff_id"])["status"] == "DEACTIVATED":
                    raise Conflict("the requester is no longer an administrator, or the employee is deactivated; ask again")
                granted = sorted(set(json.loads(r["items_json"])) & set(missing(con, r["staff_id"])))
                if not granted:
                    raise Conflict("the employee's roles changed and no longer call for this access; ask again")
            con.execute("UPDATE access_requests SET status=?, recipient_person=?, decided_by=?, decided_person=?, decided_at=?, note=? WHERE id=?",
                        ("APPROVED" if granted else "REJECTED", recipient if granted else None, p.staff_id, person, iso(self.identity.now()), note, request_id))
            for item in granted:
                con.execute("INSERT INTO access_grants(staff_id,item,origin,request_id,recipient_person,granted_by,granted_at) VALUES(?,?,'request',?,?,?,?)",
                            (r["staff_id"], item, request_id, recipient, p.staff_id, iso(self.identity.now())))
            self._audit(con, p, "access.approved" if granted else "access.rejected", request=request_id, requested_by=r["requested_by"], employee=r["staff_id"],
                        items=granted or json.loads(r["items_json"]), reason=r["reason"], note=note)
        return granted

    def _refuse(self, p, request_id, why):
        self.store.audit(None, None, None, p.label, "access.approval_refused", {"staff_id": p.staff_id, "session": p.session_ref, "request": request_id, "why": why})
        raise PermissionError(f"Not approved: {why}.")

    def revoke_access(self, staff_id, reason, items=None):
        """Ends approvals at once, all or the given ones. Needs no second person: it only takes away."""
        p = self.scope.principal
        if not (p.can("staff.manage") or p.can(APPROVE)):
            self.scope._deny(p, "revoke access", staff_id)
        reason = _name(reason, "a reason", 300)
        with self.store.connect() as con:
            self._member(con, staff_id)
            have = set(live(con, staff_id))
            ended = self._end(con, staff_id, have if items is None else have & set(items), p.staff_id, reason)
            if items is None:
                self._withdraw_pending(con, p, staff_id, reason)
            if not ended:
                raise Conflict("this employee has no such approved access")
            self._audit(con, p, "access.revoked", employee=staff_id, items=ended, reason=reason)
        return {"ended": ended, "requests_returned_to_team": self._release(p, staff_id)}

    def end_sessions(self, staff_id, reason):
        """Signs the person out of THIS hospital on every device."""
        p = self.scope.require("staff.manage")
        reason = _name(reason, "a reason", 300)
        with self.store.connect() as con:
            self._member(con, staff_id)
            self._audit(con, p, "staff.sessions_ended", employee=staff_id, reason=reason)
        return self._end_sessions(staff_id, "ended_by_administrator")

    def _end_sessions(self, staff_id, why):
        with self.identity.db.control() as con:
            return con.execute("UPDATE asknone.staff_sessions SET ended_at=%s, end_reason=%s WHERE tenant_id=%s AND staff_id=%s AND ended_at IS NULL",
                               (iso(self.identity.now()), why, self.store.tenant_id, staff_id)).rowcount
