"""What a hospital's own administrators do: employees, departments, roles, access and audit of THEIR hospital (ADR-022).

There is no hospital parameter anywhere: the hospital is the one the signed-in session has entered, and every statement runs on that
hospital's connection. Rules that stop privilege escalation:
- nobody changes their own roles, placements or status, or a role they hold;
- giving somebody a role with an administrative permission needs roles.manage as well as staff.manage;
- patient access needs the approval of another, independently verified person (access.py), whichever way a role was given or changed;
- the hospital always keeps one active employee who can manage staff and roles.
"""
import csv
import io
import json
import secrets
from datetime import timedelta

from .access import NO_PERSON, Access, Conflict, _name, labels, live, missing
from .identity import has_admin, iso, new_id, platform_audit
from .scope import NotFound, check_place


def _name(value, what, limit=120):
    value = " ".join(str(value or "").split())
    if not value or len(value) > limit:
        raise ValueError(f"{what} is required, at most {limit} characters")
    return value


class HospitalAdmin(Access):
    def __init__(self, scope, identity):
        self.scope, self.identity, self.store = scope, identity, scope._store

    def _audit(self, con, p, event, **details):
        self.store._audit(con, None, None, None, p.label, event, {"staff_id": p.staff_id, "session": p.session_ref, **details})

    def _others(self, p, staff_id, what):
        if staff_id == p.staff_id:
            self.scope._deny(p, f"{what} of one's own account", staff_id)

    @staticmethod
    def _member(con, staff_id):
        m = con.execute("SELECT * FROM memberships WHERE staff_id=?", (staff_id,)).fetchone()
        if not m:
            raise NotFound("no such employee")
        return m

    # ------------------------------------------------------------------ employees
    def employees(self):
        self.scope.require("staff.manage")
        with self.store.connect(False) as con:
            roles = con.execute("SELECT mr.staff_id, r.id, r.name, r.on_duty_only FROM membership_roles mr JOIN roles r ON r.id=mr.role_id ORDER BY r.name").fetchall()
            perms = con.execute("SELECT DISTINCT mr.staff_id, p.permission FROM membership_roles mr JOIN role_permissions p ON p.role_id=mr.role_id "
                                "ORDER BY p.permission").fetchall()
            places = con.execute("SELECT staff_id, site_id, department_id, ward_id FROM staff_placements ORDER BY id").fetchall()
            members = con.execute("SELECT staff_id, user_id, display_name, status, created_at, updated_at FROM memberships ORDER BY staff_id").fetchall()
            grants = {m["staff_id"]: live(con, m["staff_id"]) for m in members}
            waits = {m["staff_id"]: missing(con, m["staff_id"]) for m in members if m["status"] != "DEACTIVATED"}
            pending = {r["staff_id"]: r["id"] for r in con.execute("SELECT staff_id, id FROM access_requests WHERE status='PENDING'").fetchall()}
            words = labels(con, [i for x in (*waits.values(), *grants.values()) for i in x])
            sensitive = {r["key"] for r in con.execute("SELECT key FROM permissions WHERE sensitive").fetchall()}
        people = self._identities()

        def works(staff_id, permission):
            return permission not in sensitive or permission in grants[staff_id] or f"{permission}@duty" in grants[staff_id]
        # `permissions` is what WORKS; `awaiting_approval` is what the roles and places call for and nobody approved yet
        return [{**{k: v for k, v in m.items() if k != "user_id"}, "login": people[m["user_id"]]["login"], "verified_person": people[m["user_id"]]["verified"],
                 "awaiting_approval": waits.get(m["staff_id"], []),
                 "labels": {i: words[i] for i in (*waits.get(m["staff_id"], ()), *grants[m["staff_id"]])}, "pending_request": pending.get(m["staff_id"]),
                 "approved": [{k: g[k] for k in ("item", "origin", "granted_by", "granted_at")} for g in grants[m["staff_id"]].values()], "roles": [{k: r[k] for k in ("id", "name", "on_duty_only")} for r in roles if r["staff_id"] == m["staff_id"]],
                 "permissions": [x["permission"] for x in perms if x["staff_id"] == m["staff_id"] and works(m["staff_id"], x["permission"])] if m["status"] == "ACTIVE" else [],
                 "placements": [{k: x[k] for k in ("site_id", "department_id", "ward_id")} for x in places if x["staff_id"] == m["staff_id"]]}
                for m in members]

    def add_employee(self, login, display_name, role_ids=(), placements=(), subject=None, reason=None):
        """Invite a person. The membership starts when they enter the hospital; patient access only when somebody else has approved it. With a
        `reason` the approval is requested in the same step. Returns {staff_id, awaiting_approval, access_request,
        initial_password}; the password only for a new user ID and only now."""
        p = self.scope.require("staff.manage")
        login, display_name = _name(login, "login", 200).lower(), _name(display_name, "name")
        now = iso(self.identity.now())
        with self.identity.db.control() as con:
            user_id = self.identity.find_or_add_user(con, login, display_name, subject, f"{self.store.tenant_id}:{p.staff_id}", hospital_id=self.store.tenant_id)
        staff_id = "ST-" + secrets.token_hex(4).upper()
        with self.store.connect() as con:
            if con.execute("SELECT 1 FROM memberships WHERE user_id=?", (user_id,)).fetchone():
                raise Conflict("this person is already an employee; reactivate them instead")
            con.execute("INSERT INTO memberships(staff_id,user_id,display_name,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                        (staff_id, user_id, display_name, p.staff_id, now, now))
            self._set_roles(con, p, staff_id, role_ids)
            self._set_placements(con, staff_id, placements)
            self._audit(con, p, "staff.invited", employee=staff_id, roles=list(role_ids))
            waits = missing(con, staff_id)
            out = {"staff_id": staff_id, "awaiting_approval": waits, "access_request": self._ask(con, p, staff_id, reason) if waits and reason else None}
        return out | {"initial_password": self.identity.first_password(user_id, self.store.tenant_id)}      # last: a refused invitation shows none

    def _set_roles(self, con, p, staff_id, role_ids):
        old = {r["role_id"] for r in con.execute("SELECT role_id FROM membership_roles WHERE staff_id=?", (staff_id,)).fetchall()}
        new = set(role_ids)
        for role_id in old ^ new:
            if not con.execute("SELECT 1 FROM roles WHERE id=?", (role_id,)).fetchone():
                raise NotFound("no such role")
            if not p.can("roles.manage") and con.execute("SELECT 1 FROM role_permissions rp JOIN permissions c ON c.key=rp.permission WHERE rp.role_id=? "
                                                         "AND c.administrative LIMIT 1", (role_id,)).fetchone():
                raise PermissionError("an administrative role can be given or removed only with roles.manage")
        for role_id in old - new:
            con.execute("DELETE FROM membership_roles WHERE staff_id=? AND role_id=?", (staff_id, role_id))
        for role_id in new - old:
            con.execute("INSERT INTO membership_roles(staff_id,role_id,granted_by,granted_at) VALUES(?,?,?,?)",
                        (staff_id, role_id, p.staff_id, iso(self.identity.now())))
        return sorted(old), sorted(new)

    def _set_placements(self, con, staff_id, placements):
        con.execute("DELETE FROM staff_placements WHERE staff_id=?", (staff_id,))
        for x in placements:
            check_place(con, x["site_id"], x.get("department_id"), x.get("ward_id"))
            con.execute("INSERT INTO staff_placements(staff_id,site_id,department_id,ward_id) VALUES(?,?,?,?)",
                        (staff_id, x["site_id"], x.get("department_id"), x.get("ward_id")))

    def _keep_admin(self, con):
        if not has_admin(con):
            raise Conflict("the hospital would be left without an active administrator")

    def set_roles(self, staff_id, role_ids, reason=None):
        """Patient permissions of a new role stay off until approved; `reason` asks for that at once. Approvals the new roles do not call for end."""
        p = self.scope.require("staff.manage")
        self._others(p, staff_id, "change the roles")
        with self.store.connect() as con:
            self._member(con, staff_id)
            p = self._still("staff.manage")
            old, new = self._set_roles(con, p, staff_id, role_ids)
            self._keep_admin(con)
            self._audit(con, p, "staff.roles_changed", employee=staff_id, before=old, after=new)
            self._lapse(con, p, staff_id, "roles changed")
            out = self._outcome(con, p, staff_id, reason)
        return out | {"requests_returned_to_team": self._release(p, staff_id)}

    def _outcome(self, con, p, staff_id, reason):
        waits = missing(con, staff_id)
        return {"awaiting_approval": waits, "access_request": self._ask(con, p, staff_id, reason) if waits and reason else None}

    def set_placements(self, staff_id, placements, reason=None):
        """For somebody with patient permissions a new place reaches other patients, so it needs approval like a permission."""
        p = self.scope.require("staff.manage")
        self._others(p, staff_id, "change the placement")
        with self.store.connect() as con:
            self._member(con, staff_id)
            self._set_placements(con, staff_id, placements)
            self._audit(con, p, "staff.placements_changed", employee=staff_id, placements=[dict(x) for x in placements])
            self._lapse(con, p, staff_id, "placement changed")
            return self._outcome(con, p, staff_id, reason)

    def deactivate(self, staff_id, reason):
        """Access ends with the next call. Conversations the person held go back to their team's queue, so no family waits for somebody who left."""
        p = self.scope.require("staff.manage")
        self._others(p, staff_id, "deactivate the access")
        reason = _name(reason, "a reason", 300)
        with self.store.connect() as con:
            if self._member(con, staff_id)["status"] == "DEACTIVATED":
                raise Conflict("this employee is already deactivated")
            if not p.can("roles.manage") and con.execute(
                    "SELECT 1 FROM membership_roles mr JOIN role_permissions rp ON rp.role_id=mr.role_id JOIN permissions c ON c.key=rp.permission "
                    "WHERE mr.staff_id=? AND c.administrative LIMIT 1", (staff_id,)).fetchone():
                raise PermissionError("deactivating an administrator needs roles.manage")
            con.execute("UPDATE memberships SET status='DEACTIVATED', updated_at=? WHERE staff_id=?", (iso(self.identity.now()), staff_id))
            self._keep_admin(con)
            ended = self._end(con, staff_id, live(con, staff_id), p.staff_id, "deactivated")        # coming back needs a new approval
            self._withdraw_pending(con, p, staff_id, "deactivated")
            self._audit(con, p, "staff.deactivated", employee=staff_id, reason=reason, approvals_ended=ended)
        self._end_sessions(staff_id, "deactivated")
        return self._release(p, staff_id)

    def reactivate(self, staff_id):
        p = self.scope.require("staff.manage")
        self._others(p, staff_id, "reactivate the access")
        with self.store.connect() as con:
            if self._member(con, staff_id)["status"] != "DEACTIVATED":
                raise Conflict("this employee is not deactivated")
            if not p.can("roles.manage") and con.execute(
                    "SELECT 1 FROM membership_roles mr JOIN role_permissions rp ON rp.role_id=mr.role_id JOIN permissions c ON c.key=rp.permission "
                    "WHERE mr.staff_id=? AND c.administrative LIMIT 1", (staff_id,)).fetchone():
                raise PermissionError("reactivating an administrator needs roles.manage")
            con.execute("UPDATE memberships SET status='INVITED', updated_at=? WHERE staff_id=?", (iso(self.identity.now()), staff_id))
            self._audit(con, p, "staff.reactivated", employee=staff_id)

    # ------------------------------------------------------------------ sites, departments, wards
    def structure(self):
        p = self.scope.principal
        if not any(p.can(x) for x in ("departments.manage", "staff.manage", "patient.place")):
            self.scope._deny(p, "view the hospital structure")
        with self.store.connect(False) as con:
            return {t: con.execute(f"SELECT * FROM {t} ORDER BY name, id").fetchall() for t in ("sites", "departments", "wards")}

    def add_place(self, kind, name, parent_id=None, team=None):
        p = self.scope.require("departments.manage")
        name = _name(name, "a name")
        if team is not None and team not in self.store.hospital.teams:
            raise ValueError("team must be a team of the active hospital configuration")
        new = new_id({"sites": "SITE", "departments": "DEPT", "wards": "WARD"}[kind])
        parent = {"departments": ("site_id", "sites"), "wards": ("department_id", "departments")}.get(kind)
        with self.store.connect() as con:
            if parent and not con.execute(f"SELECT 1 FROM {parent[1]} WHERE id=? AND active", (parent_id,)).fetchone():
                raise NotFound("no such site or department")
            same = f" AND {parent[0]}=?" if parent else ""
            if con.execute(f"SELECT 1 FROM {kind} WHERE name=?{same}", (name, *([parent_id] if parent else []))).fetchone():
                raise Conflict("this name is already used here")
            values = {"id": new, "name": name, **({parent[0]: parent_id} if parent else {}), **({"team": team} if kind == "departments" else {})}
            con.execute(f"INSERT INTO {kind}({','.join(values)}) VALUES({','.join('?' * len(values))})", tuple(values.values()))
            self._audit(con, p, "structure.added", kind=kind, id=new, name=name)
        return new

    def change_place(self, kind, place_id, name=None, team=None, active=None):
        """Rename, link to a team ('' unlinks), close or reopen. Nothing is deleted: patients and staff may still refer to it."""
        p = self.scope.require("departments.manage")
        changes = {}
        if name is not None:
            changes["name"] = _name(name, "a name")
        if active is not None:
            changes["active"] = bool(active)
        if team is not None:
            if kind != "departments" or (team and team not in self.store.hospital.teams):
                raise ValueError("team must be a team of the active hospital configuration, on a department")
            changes["team"] = team or None
        if not changes:
            raise ValueError("nothing to change")
        parent = {"departments": "site_id", "wards": "department_id"}.get(kind)
        with self.store.connect() as con:
            place = con.execute(f"SELECT * FROM {kind} WHERE id=?", (place_id,)).fetchone()
            if place and "name" in changes and con.execute(f"SELECT 1 FROM {kind} WHERE name=? AND id<>?" + (f" AND {parent}=?" if parent else ""),
                                                           (changes["name"], place_id, *([place[parent]] if parent else []))).fetchone():
                raise Conflict("this name is already used here")
            if con.execute(f"UPDATE {kind} SET {','.join(f'{k}=?' for k in changes)} WHERE id=?", (*changes.values(), place_id)).rowcount != 1:
                raise NotFound("no such place")
            self._audit(con, p, "structure.changed", kind=kind, id=place_id, changes=changes)
            if "team" in changes:                         # its people would reach another team's patients: their approval named the old team
                for r in con.execute("SELECT DISTINCT staff_id FROM staff_placements WHERE department_id=?", (place_id,)).fetchall():
                    self._lapse(con, p, r["staff_id"], "the department serves another team")

    # ------------------------------------------------------------------ roles
    def catalogue(self):
        self.scope.require("roles.manage")
        with self.store.connect(False) as con:
            return con.execute("SELECT * FROM permissions ORDER BY category, key").fetchall()

    def roles(self):
        p = self.scope.principal
        if not (p.can("roles.manage") or p.can("staff.manage")):
            self.scope._deny(p, "view roles")
        with self.store.connect(False) as con:
            perms = con.execute("SELECT role_id, permission FROM role_permissions ORDER BY permission").fetchall()
            held = con.execute("SELECT role_id, COUNT(*) AS n FROM membership_roles GROUP BY role_id").fetchall()
            return [{**r, "permissions": [x["permission"] for x in perms if x["role_id"] == r["id"]],
                     "employees": next((x["n"] for x in held if x["role_id"] == r["id"]), 0)}
                    for r in con.execute("SELECT * FROM roles ORDER BY name").fetchall()]

    @staticmethod
    def _set_permissions(con, role_id, wanted):
        known = {r["key"] for r in con.execute("SELECT key FROM permissions").fetchall()}
        unknown = sorted(set(wanted) - known)
        if unknown:
            raise ValueError(f"unknown permission(s): {', '.join(unknown)}")
        con.execute("DELETE FROM role_permissions WHERE role_id=?", (role_id,))
        for key in sorted(set(wanted)):
            con.execute("INSERT INTO role_permissions(role_id,permission) VALUES(?,?)", (role_id, key))

    @staticmethod
    def _free_name(con, name, role_id=""):
        if any(r["name"].lower() == name.lower() and r["id"] != role_id for r in con.execute("SELECT id, name FROM roles").fetchall()):
            raise Conflict("a role with this name exists")

    def create_role(self, name, permissions, description="", on_duty_only=False):
        p = self.scope.require("roles.manage")
        name, role_id = _name(name, "a role name", 80), new_id("ROLE")
        with self.store.connect() as con:
            self._free_name(con, name)
            con.execute("INSERT INTO roles(id,name,description,on_duty_only,updated_at) VALUES(?,?,?,?,?)",
                        (role_id, name, description, bool(on_duty_only), iso(self.identity.now())))
            self._set_permissions(con, role_id, permissions)
            self._audit(con, p, "role.created", role=role_id, name=name, permissions=sorted(set(permissions)), on_duty_only=bool(on_duty_only))
        return role_id

    def _role_of_others(self, con, p, role_id):
        role = con.execute("SELECT * FROM roles WHERE id=?", (role_id,)).fetchone()
        if not role:
            raise NotFound("no such role")
        if con.execute("SELECT 1 FROM membership_roles WHERE staff_id=? AND role_id=?", (p.staff_id, role_id)).fetchone():
            raise PermissionError("nobody can change a role they hold themselves")
        return role

    def change_role(self, role_id, name=None, permissions=None, description=None, on_duty_only=None):
        """Counts from the next call of everybody who holds the role. A patient permission added here works for nobody until each holder is approved
        for it. Returns the holders who now wait for approval."""
        p = self.scope.require("roles.manage")
        with self.store.connect() as con:
            p = self._still("roles.manage")
            role = self._role_of_others(con, p, role_id)
            before = [r["permission"] for r in con.execute("SELECT permission FROM role_permissions WHERE role_id=? ORDER BY permission", (role_id,)).fetchall()]
            name = role["name"] if name is None else _name(name, "a role name", 80)
            self._free_name(con, name, role_id)
            con.execute("UPDATE roles SET name=?, description=?, on_duty_only=?, updated_at=? WHERE id=?",
                        (name, role["description"] if description is None else description,
                         role["on_duty_only"] if on_duty_only is None else bool(on_duty_only), iso(self.identity.now()), role_id))
            if permissions is not None:
                self._set_permissions(con, role_id, permissions)
            self._keep_admin(con)
            self._audit(con, p, "role.changed", role=role_id, name=name, before=before, after=before if permissions is None else sorted(set(permissions)))
            holders = [r["staff_id"] for r in con.execute("SELECT staff_id FROM membership_roles WHERE role_id=? ORDER BY staff_id", (role_id,)).fetchall()]
            for staff_id in holders:
                self._lapse(con, p, staff_id, "the role changed")
            waits = [s for s in holders if missing(con, s)]
        for staff_id in holders:
            self._release(p, staff_id)
        return waits

    def delete_role(self, role_id):
        p = self.scope.require("roles.manage")
        with self.store.connect() as con:
            role = self._role_of_others(con, p, role_id)
            if con.execute("SELECT 1 FROM membership_roles WHERE role_id=? LIMIT 1", (role_id,)).fetchone():
                raise Conflict("employees still hold this role")
            con.execute("DELETE FROM role_permissions WHERE role_id=?", (role_id,))
            con.execute("DELETE FROM roles WHERE id=?", (role_id,))
            self._audit(con, p, "role.deleted", role=role_id, name=role["name"])

    # ------------------------------------------------------------------ audit export
    def export_audit(self, limit=10000):
        """CSV of the audit log as this person may see it. Cells a spreadsheet would run as a formula are quoted."""
        p = self.scope.require("audit.export")
        self.scope.require("audit.view")
        out = io.StringIO()
        w = csv.writer(out)
        cols = ("id", "created_at", "actor", "event_type", "patient_id", "conversation_id", "handoff_id", "details")
        w.writerow(cols)
        rows = self.scope.list_audit(limit)
        for e in rows:
            w.writerow([("'" + v) if isinstance(v, str) and v[:1] in "=+-@\t\r" else v for v in (e[c] for c in cols)])
        with self.store.connect() as con:
            self._audit(con, p, "audit.exported", rows=len(rows))
        return out.getvalue()

    # ------------------------------------------------------------------ AskNone platform access to one patient record
    def elevations(self):
        self.scope.require("elevation.approve")
        with self.store.connect(False) as con:
            return con.execute("SELECT * FROM access_elevations ORDER BY requested_at DESC").fetchall()

    def decide_elevation(self, elevation_id, decision):
        """approve | reject | revoke. Approval starts the clock; the hospital can revoke at any time."""
        p = self.scope.require("elevation.approve")
        old, new = {"approve": ("REQUESTED", "APPROVED"), "reject": ("REQUESTED", "REJECTED"), "revoke": ("APPROVED", "REVOKED")}[decision]
        now, person = self.identity.now(), self._session()["person_key"]
        with self.store.connect(False) as con:
            e = con.execute("SELECT * FROM access_elevations WHERE id=?", (elevation_id,)).fetchone()
        if decision == "approve" and e and e["status"] == "REQUESTED":      # an administrator could otherwise plant themselves on both sides
            if person is None or e["requester_person"] is None:
                self._refuse(p, elevation_id, NO_PERSON if person is None else "the requester's sign-in did not prove who they are")
            if person == e["requester_person"]:
                self._refuse(p, elevation_id, "the requester and the approver are the same person")
        with self.store.connect() as con:
            e = con.execute("SELECT * FROM access_elevations WHERE id=?", (elevation_id,)).fetchone()
            if not e:
                raise NotFound("no such access request")
            if e["status"] != old:
                raise Conflict(f"this access request is {e['status']}")
            expires = iso(now + timedelta(minutes=e["minutes"])) if new == "APPROVED" else e["expires_at"]
            con.execute("UPDATE access_elevations SET status=?, decided_by=?, decided_person=coalesce(decided_person,?), decided_at=?, expires_at=? WHERE id=?",
                        (new, p.staff_id, person, iso(now), expires, elevation_id))
            self._audit(con, p, f"elevation.{new.lower()}", elevation=elevation_id, requested_by=e["user_id"], patient=e["patient_id"], expires_at=expires)
        with self.identity.db.control() as con:
            platform_audit(con, f"{self.store.tenant_id}:{p.staff_id}", f"elevation.{new.lower()}", self.store.tenant_id, elevation=elevation_id)
        return expires


