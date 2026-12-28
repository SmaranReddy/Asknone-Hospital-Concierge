"""Administration screens of the multi-tenant backend: hospital administration and AskNone platform administration (ADR-023).

They render what the API returns and send what the person enters. Hiding a button here protects nothing and is only a courtesy: the API refuses.
Names, reasons and other text people typed are shown as plain text or in tables, never as HTML.
"""
import json

import pandas as pd
import streamlit as st

from .admin_client import ApiError, Client

PENDING, NO_PROOF = "PENDING", ("This sign-in does not prove who somebody is, so **patient access and platform administrators cannot be approved here**. "
                                "Requests can be prepared, rejected and withdrawn. Approval needs single sign-on that identifies the person.")


def client():
    return Client(st.session_state.get("admin_token"))


def attempt(action, done=None):
    """Run one change. Success: say so and reload. Refusal: show the API's reason and keep the form."""
    try:
        out = action()
    except ApiError as exc:
        if exc.status == 401:
            raise
        st.error(plain(exc))
        return None
    st.session_state["admin_flash"] = done(out) if callable(done) else done or "Done."
    st.rerun()


def plain(value):
    """Text somebody typed, safe inside Markdown."""
    return "".join("\\" + c if c in "\\`*_{}[]()#+-.!|<>~$:" else c for c in str(value if value not in (None, "") else "—"))


def when(value):
    return (value or "—")[:16].replace("T", " ")


def table(rows, columns):
    st.dataframe(pd.DataFrame([{label: (get(r) if callable(get) else r.get(get)) for label, get in columns.items()} for r in rows], columns=list(columns)),
                 hide_index=True, width="stretch")


def pick(label, rows, name, key, ident="id"):
    """Choose one row. Two rows may have the same name, so the id decides."""
    by_id = {r[ident]: r for r in rows}
    chosen = st.selectbox(label, list(by_id), format_func=lambda i: name(by_id[i]) if i in by_id else str(i), key=key, index=None, placeholder="Choose…")
    return by_id.get(chosen)


def items_text(items, labels):
    return "\n".join(f"- {plain(labels.get(i, i))}" for i in items)


# ---------------------------------------------------------------------------------------------------------------- hospital
def hospital_overview(c, me):
    st.subheader("Overview")
    if "staff.manage" not in me["permissions"]:
        st.write("Your role here: approving patient access. Open **Access requests**.")
        return
    people, places = c.get("/hospital/employees"), c.get("/hospital/structure")
    waiting = [r for r in c.get("/hospital/access-requests") if r["status"] == PENDING]
    a, b, d, e = st.columns(4)
    a.metric("Active employees", sum(p["status"] == "ACTIVE" for p in people))
    b.metric("Invited, not yet signed in", sum(p["status"] == "INVITED" for p in people))
    d.metric("Departments", sum(bool(x["active"]) for x in places["departments"]))
    e.metric("Access requests waiting", len(waiting))
    stuck = [p for p in people if p["awaiting_approval"] and not p["pending_request"]]
    if stuck:
        st.warning(f"{len(stuck)} employee(s) hold a role whose patient access nobody has requested yet. It stays off until requested and approved.")
        table(stuck, {"Employee": "display_name", "ID": "staff_id", "Roles": lambda p: ", ".join(r["name"] for r in p["roles"])})
    old = [p for p in people if any(g["origin"] in ("import", "migration") for g in p["approved"])]
    if old:
        with st.expander(f"{len(old)} employee(s) keep patient access from before approvals existed (not independently reviewed)"):
            table(old, {"Employee": "display_name", "ID": "staff_id", "Approvals": lambda p: sum(g["origin"] in ("import", "migration") for g in p["approved"])})
    if "config.view" in me["permissions"]:
        active = next((v for v in c.get("/hospital/config/versions") if v["active"]), None)
        st.caption(f"Configuration in use: {active['config_version'] if active else 'none'}")


def _places(structure):
    """{(site, department, ward): 'Main site / Cardiology / Ward 3'} of what is open."""
    sites = {s["id"]: s for s in structure["sites"] if s["active"]}
    depts = {d["id"]: d for d in structure["departments"] if d["active"] and d["site_id"] in sites}
    out = {(s, None, None): x["name"] + " (whole site)" for s, x in sites.items()}
    out |= {(d["site_id"], i, None): f"{sites[d['site_id']]['name']} / {d['name']}" + (f" · team {d['team']}" if d["team"] else "") for i, d in depts.items()}
    out |= {(depts[w["department_id"]]["site_id"], w["department_id"], w["id"]): f"{sites[depts[w['department_id']]['site_id']]['name']} / {depts[w['department_id']]['name']} / {w['name']}"
            for w in structure["wards"] if w["active"] and w["department_id"] in depts}
    return out


def _as_places(keys):
    return [{"site_id": s, "department_id": d, "ward_id": w} for s, d, w in keys]


def _result(out):
    if out.get("access_request"):
        return "Saved. Patient access was requested and stays off until an access approver approves it."
    if out.get("awaiting_approval"):
        return "Saved. This role gives patient access, which stays off: request approval with a reason."
    return "Saved."


def employees(c, me):
    st.subheader("Employees")
    people, roles, structure = c.get("/hospital/employees"), c.get("/hospital/roles"), c.get("/hospital/structure")
    role_names, places = {r["id"]: r["name"] for r in roles}, _places(structure)
    find = st.text_input("Search by name, ID, login or role", key="emp_find").strip().lower()
    shown = [p for p in people if find in " ".join([p["display_name"], p["staff_id"], p["login"], *(r["name"] for r in p["roles"])]).lower()]
    table(shown, {"Name": "display_name", "ID": "staff_id", "Login": "login", "Status": "status", "Roles": lambda p: ", ".join(r["name"] for r in p["roles"]),
                  "Patient access": lambda p: "waiting for approval" if p["pending_request"] else "not requested" if p["awaiting_approval"] else "approved" if p["approved"] else "none",
                  "Identity proved": lambda p: "yes" if p["verified_person"] else "no"})

    with st.expander("Invite an employee"), st.form("emp_invite"):
        login = st.text_input("Login (work e-mail)", key="inv_login")
        name = st.text_input("Name", key="inv_name")
        subject = st.text_input("Subject at the identity provider", key="inv_subject", help="The person's stable account id. It ties the invitation to one account, not to an e-mail address.") \
            if me["sso"] else None
        chosen = st.multiselect("Roles", list(role_names), format_func=role_names.get, key="inv_roles")
        at = st.multiselect("Departments and wards", list(places), format_func=places.get, key="inv_places")
        reason = st.text_input("Why does this person need patient access?", key="inv_reason", help="Needed only for roles with patient permissions. Another person approves it.")
        if st.form_submit_button("Send invitation", type="primary", key="inv_send"):
            attempt(lambda: c.post("/hospital/employees", login=login, display_name=name, role_ids=chosen, placements=_as_places(at), subject=subject or None, reason=reason or None), _result)

    p = pick("Manage an employee", shown, lambda x: f"{x['display_name']} · {x['staff_id']} · {x['status']}", "emp_pick", "staff_id")
    if not p:
        return
    sid, path = p["staff_id"], f"/hospital/employees/{p['staff_id']}"
    with st.container(border=True):
        st.markdown(f"**{plain(p['display_name'])}** · {plain(p['login'])}")
        st.caption(f"Member since {when(p['created_at'])} · last changed {when(p['updated_at'])}")
        st.markdown("**What works now:** " + (", ".join(f"`{x}`" for x in p["permissions"]) or "nothing"))
        if p["awaiting_approval"]:
            st.warning("Off until approved:\n" + items_text(p["awaiting_approval"], p["labels"]))
        if sid == me["staff_id"]:
            st.info("This is you. Somebody else has to change your access.")
            return
        if p["status"] == "DEACTIVATED":
            st.caption("Coming back needs a new approval of patient access.")
            if st.button("Reactivate", key="emp_reactivate"):
                attempt(lambda: c.post(f"{path}/reactivate"), "Reactivated.")
            return
        if p["awaiting_approval"] and not p["pending_request"]:
            with st.form("emp_ask"):
                why = st.text_input("Why does this person need patient access? (at least 10 characters)", key="ask_reason")
                if st.form_submit_button("Request approval", type="primary", key="ask_send"):
                    attempt(lambda: c.post("/hospital/access-requests", staff_id=sid, reason=why), "Requested. An access approver decides.")
        with st.form(f"emp_roles_{sid}"):
            now = [r["id"] for r in p["roles"]]
            chosen = st.multiselect("Roles", list(role_names), default=now, format_func=role_names.get, key=f"roles_{sid}")
            st.caption("Taking a role away ends the approvals that came with it.")
            if st.form_submit_button("Save roles", key="roles_save"):
                attempt(lambda: c.put(f"{path}/roles", role_ids=chosen), _result)
        with st.form(f"emp_places_{sid}"):
            now = [k for k in ((x["site_id"], x["department_id"], x["ward_id"]) for x in p["placements"]) if k in places]
            at = st.multiselect("Departments and wards", list(places), default=now, format_func=places.get, key=f"places_{sid}")
            if len(now) < len(p["placements"]):
                st.caption("A closed department or ward is not shown. Saving removes it from this employee.")
            if st.form_submit_button("Save departments and wards", key="places_save"):
                attempt(lambda: c.put(f"{path}/placements", placements=_as_places(at)), _result)
        with st.form(f"emp_end_{sid}"):
            st.markdown("**Take access away** (counts at once)")
            what = st.radio("What", ["End all patient access", "Sign out everywhere", "Deactivate the employee"], key="end_what")
            why = st.text_input("Reason", key="end_reason")
            if st.form_submit_button("Do it now", key="end_send"):
                call = {"End all patient access": "revoke-access", "Sign out everywhere": "end-sessions", "Deactivate the employee": "deactivate"}[what]
                attempt(lambda: c.post(f"{path}/{call}", reason=why), f"Done: {what.lower()}.")


def access_requests(c, me):
    st.subheader("Access requests")
    st.caption("Patient access needs three different people: who asks, who approves, who receives. Each must have proved who they are.")
    if not me["proves_person"]:
        st.warning(NO_PROOF)
    rows, may = c.get("/hospital/access-requests"), "grants.approve" in me["permissions"]
    waiting = [r for r in rows if r["status"] == PENDING]
    if not waiting:
        st.info("No request is waiting.")
    for r in waiting:
        with st.container(border=True):
            st.markdown(f"**{plain(r['employee'])}** · {plain(r['login'])} · {r['staff_id']}")
            st.markdown(f"Asked by {plain(r['requested_by_name'])} on {when(r['requested_at'])}. Reason: {plain(r['reason'])}")
            st.markdown(("✅ Identity proved" + (f" as {plain(r['verified_name'])}" if r["verified_name"] else "")) if r["recipient_verified"] else
                        "⚠️ The recipient has not proved who they are yet: they must sign in once with single sign-on.")
            if not r["requester_verified"]:
                st.markdown("⚠️ The requester's sign-in did not prove who they are: they must ask again after single sign-on.")
            st.markdown(items_text(r["items"], r["labels"]))
            mine = me["staff_id"] in (r["requested_by"], r["staff_id"])
            if mine and may:
                st.caption("You asked for this, or would benefit from it. Somebody else decides.")
            if (may and not mine) or "staff.manage" in me["permissions"]:
                note = st.text_input("Note (required)", key=f"note_{r['id']}")
                cols = st.columns(3)
                for col, word, show in ((cols[0], "approve", may and not mine), (cols[1], "reject", may and not mine), (cols[2], "withdraw", "staff.manage" in me["permissions"])):
                    if show and col.button(word.capitalize(), key=f"{word}_{r['id']}", type="primary" if word == "approve" else "secondary", disabled=not note.strip()):
                        attempt(lambda w=word: c.post(f"/hospital/access-requests/{r['id']}/{w}", note=note), "Decision recorded.")
    done = [r for r in rows if r["status"] != PENDING]
    if done:
        with st.expander(f"Decided ({len(done)})"):
            table(done, {"Employee": "employee", "Decision": "status", "Asked by": "requested_by_name", "Decided by": "decided_by_name", "Decided": lambda r: when(r["decided_at"]),
                         "Reason": "reason", "Note": "note", "Access": lambda r: "; ".join(r["labels"].values())})


def departments(c, me):
    st.subheader("Departments")
    s, people = c.get("/hospital/structure"), c.get("/hospital/employees") if "staff.manage" in me["permissions"] else []
    sites = {x["id"]: x["name"] for x in s["sites"]}
    teams = sorted({d["team"] for d in s["departments"] if d["team"]})
    table(s["departments"], {"Department": "name", "Site": lambda d: sites[d["site_id"]], "Team": "team", "Open": "active",
                             "Wards": lambda d: ", ".join(w["name"] for w in s["wards"] if w["department_id"] == d["id"]),
                             "Employees": lambda d: sum(any(p["department_id"] == d["id"] for p in e["placements"]) for e in people)})
    a, b, d = st.columns(3)
    with a, st.form("dept_new"):
        name = st.text_input("New department", key="dept_name")
        site = st.selectbox("Site", list(sites), format_func=sites.get, key="dept_site")
        team = st.selectbox("Handles the requests of team", [None, *teams], format_func=lambda t: t or "no team", key="dept_team")
        if st.form_submit_button("Add department", key="dept_add"):
            attempt(lambda: c.post("/hospital/structure/departments", name=name, parent_id=site, team=team), "Department added.")
    with b, st.form("ward_new"):
        names = {x["id"]: x["name"] for x in s["departments"] if x["active"]}
        name = st.text_input("New ward", key="ward_name")
        parent = st.selectbox("Department", list(names), format_func=names.get, key="ward_dept")
        if st.form_submit_button("Add ward", key="ward_add"):
            attempt(lambda: c.post("/hospital/structure/wards", name=name, parent_id=parent), "Ward added.")
    with d, st.form("site_new"):
        name = st.text_input("New site", key="site_name")
        if st.form_submit_button("Add site", key="site_add"):
            attempt(lambda: c.post("/hospital/structure/sites", name=name), "Site added.")
    x = pick("Change a department", s["departments"], lambda r: f"{sites[r['site_id']]} / {r['name']}", "dept_pick")
    if x:
        with st.form(f"dept_change_{x['id']}"):
            name = st.text_input("Name", x["name"], key=f"dn_{x['id']}")
            options = [None, *sorted({*teams, *([x["team"]] if x["team"] else [])})]
            team = st.selectbox("Handles the requests of team", options, index=options.index(x["team"]), format_func=lambda t: t or "no team", key=f"dt_{x['id']}")
            active = st.checkbox("Open", bool(x["active"]), key=f"da_{x['id']}")
            st.caption("Another team means other patients: the department's employees then need a new approval.")
            if st.form_submit_button("Save department", key="dept_save"):
                change = {"name": name, "active": active, **({"team": team or ""} if team != x["team"] else {})}
                attempt(lambda: c.patch(f"/hospital/structure/departments/{x['id']}", **change), "Department saved.")


def _permission_boxes(catalogue, have, key):
    chosen = []
    for category in sorted({p["category"] for p in catalogue}):
        st.markdown(f"**{category.capitalize()}**")
        cols = st.columns(2)
        for i, p in enumerate(x for x in catalogue if x["category"] == category):
            if cols[i % 2].checkbox(p["description"] + (" 🔒" if p["sensitive"] else ""), p["key"] in have, key=f"{key}_{p['key']}", help=p["key"]):
                chosen.append(p["key"])
    return chosen


def roles(c, me):
    st.subheader("Roles")
    rows, catalogue = c.get("/hospital/roles"), c.get("/hospital/permissions")
    st.caption(f"{len(catalogue)} permissions. 🔒 marks what needs the approval of a second person for every single employee, however the role is made or changed.")
    table(rows, {"Role": "name", "Description": "description", "Made from": lambda r: r["template"] or "own role", "Employees": "employees", "Permissions": lambda r: len(r["permissions"]),
                 "Only during a shift": "on_duty_only"})
    with st.expander("Create a role"), st.form("role_new"):
        name, about = st.text_input("Name", key="role_name"), st.text_input("Description", key="role_about")
        duty = st.checkbox("Works only during a rostered shift", key="role_duty")
        wanted = _permission_boxes(catalogue, set(), "new")
        if st.form_submit_button("Create role", type="primary", key="role_add"):
            attempt(lambda: c.post("/hospital/roles", name=name, description=about, permissions=wanted, on_duty_only=duty), "Role created.")
    r = pick("Change a role", rows, lambda x: x["name"], "role_pick")
    if not r:
        return
    if r["name"] in me["roles"]:
        st.info("You hold this role yourself, so somebody else has to change it.")
        table([p for p in catalogue if p["key"] in r["permissions"]], {"Permission": "description", "Key": "key"})
        return
    with st.form(f"role_change_{r['id']}"):
        name, about = st.text_input("Name", r["name"], key=f"rn_{r['id']}"), st.text_input("Description", r["description"], key=f"ra_{r['id']}")
        duty = st.checkbox("Works only during a rostered shift", bool(r["on_duty_only"]), key=f"rd_{r['id']}")
        wanted = _permission_boxes(catalogue, set(r["permissions"]), r["id"])
        st.caption("Taking a permission out ends its approvals. Putting it back needs new ones.")
        if st.form_submit_button("Save role", type="primary", key="role_save"):
            attempt(lambda: c.patch(f"/hospital/roles/{r['id']}", name=name, description=about, permissions=wanted, on_duty_only=duty),
                    lambda out: "Role saved." + (f" {len(out['employees_awaiting_approval'])} employee(s) now wait for approval; request it on the Employees page." if out["employees_awaiting_approval"] else ""))
    if not r["employees"] and st.button("Delete this role", key="role_delete"):
        attempt(lambda: c.delete(f"/hospital/roles/{r['id']}"), "Role deleted.")


def _audit_table(rows, key):
    find = st.text_input("Search", key=key).strip().lower()
    table([r for r in rows if find in json.dumps(r, ensure_ascii=False).lower()],
          {"When (UTC)": lambda r: when(r["created_at"]), "Who": lambda r: r.get("actor_name") or r["actor"], "What": "event_type", "Hospital": "tenant_id", "Details": "details"} if "tenant_id" in (rows[0] if rows else {}) else
          {"When (UTC)": lambda r: when(r["created_at"]), "Who": "actor", "What": "event_type", "Patient": "patient_id", "Request": "handoff_id", "Details": "details"})


def hospital_audit(c, me):
    st.subheader("Audit history")
    st.caption("Entries cannot be changed or removed. Details about a patient are withheld from people who may not open every patient.")
    _audit_table(c.get("/hospital/audit?limit=1000"), "audit_find")
    if "audit.export" in me["permissions"]:
        if st.button("Prepare the export (CSV)", key="audit_prepare"):
            st.session_state["admin_export"] = c.get("/hospital/audit/export")
        if st.session_state.get("admin_export"):
            st.download_button("Download audit.csv", st.session_state["admin_export"], "audit.csv", "text/csv", key="audit_download")


HOSPITAL_PAGES = {   # page -> (screen, permissions of which one is enough to see it in the menu)
    "Overview": (hospital_overview, ("staff.manage", "grants.approve")), "Employees": (employees, ("staff.manage",)), "Access requests": (access_requests, ("staff.manage", "grants.approve")),
    "Departments": (departments, ("departments.manage",)), "Roles": (roles, ("roles.manage",)), "Audit history": (hospital_audit, ("audit.view",))}


# ---------------------------------------------------------------------------------------------------------------- platform
def hospitals(c, me):
    st.subheader("Hospitals")
    rows = c.get("/platform/hospitals")
    table(rows, {"Hospital": "name", "ID": "id", "Status": "status", "Employees": "active_employees", "Administrators": "active_administrators", "Access approvers": "active_access_approvers",
                 "Configuration": "config_version", "Last staff activity (UTC)": lambda r: when(r["last_staff_activity"]), "Synthetic": "synthetic"})
    with st.expander("Create a hospital"), st.form("hosp_new"):
        hid = st.text_input("Short ID (small letters, digits, hyphens)", key="hosp_id")
        name = st.text_input("Name", key="hosp_name")
        if st.form_submit_button("Create", type="primary", key="hosp_add"):
            attempt(lambda: c.post("/platform/hospitals", id=hid, name=name), "Hospital created. Next: invite its administrator and its access approver, then activate it.")
    h = pick("Open a hospital", rows, lambda r: f"{r['name']} · {r['id']} · {r['status']}", "hosp_pick")
    if not h:
        return
    path = f"/platform/hospitals/{h['id']}"
    with st.container(border=True):
        steps = (("Created", True), ("Administrator signed in", h["active_administrators"] > 0), ("Access approver signed in", h["active_access_approvers"] > 0), ("Active", h["status"] == "ACTIVE"))
        st.markdown(" → ".join(("✅ " if ok else "⬜ ") + word for word, ok in steps))
        if h["status_reason"]:
            st.caption(f"Last status reason: {h['status_reason']}")
        for kind, title, have in (("first-admin", "Invite the first Hospital Super Admin", h["active_administrators"]), ("first-approver", "Invite the first access approver", h["active_access_approvers"])):
            if not have and h["status"] != "DEACTIVATED":
                with st.form(f"hosp_{kind}"):
                    st.markdown(f"**{title}**" + ("" if kind == "first-admin" else ": a different person, who approves patient access"))
                    login, name = st.text_input("Login (work e-mail)", key=f"{kind}_login"), st.text_input("Name", key=f"{kind}_name")
                    subject = st.text_input("Subject at the identity provider", key=f"{kind}_subject") if me["sso"] else None
                    if st.form_submit_button("Invite", key=f"{kind}_send"):
                        attempt(lambda k=kind, l=login, n=name, s=subject: c.post(f"{path}/{k}", login=l, display_name=n, subject=s or None), "Invited. The invitation counts when the person signs in.")
        moves = {"ONBOARDING": ["ACTIVE", "DEACTIVATED"], "ACTIVE": ["SUSPENDED", "DEACTIVATED"], "SUSPENDED": ["ACTIVE", "DEACTIVATED"]}.get(h["status"], [])
        if moves:
            with st.form("hosp_status"):
                to = st.radio("Change the status", moves, format_func={"ACTIVE": "Activate", "SUSPENDED": "Suspend (everybody is signed out)", "DEACTIVATED": "Deactivate for good"}.get, key="hosp_to")
                why = st.text_input("Reason", key="hosp_why")
                sure = st.checkbox("I know that a deactivated hospital cannot be activated again", key="hosp_sure") if "DEACTIVATED" in moves else True
                if st.form_submit_button("Change status", key="hosp_move"):
                    if to == "DEACTIVATED" and not sure:
                        st.error("Confirm that this is for good.")
                    else:
                        attempt(lambda: c.post(f"{path}/status", status=to, reason=why), "Status changed.")
        cfg = c.get(f"{path}/configuration")
        with st.expander(f"Configuration in use: {cfg['config_version']}"):
            st.caption(f"Approval of its content: {cfg['approval'] or 'none'}. The hospital changes it, not AskNone.")
            table([{"d": k, "a": v} for k, v in cfg["data_sources"].items()], {"Data": "d", "Source": "a"})
            st.markdown("Teams: " + plain(", ".join(cfg["teams"])))
            table(cfg["activations"], {"Version": "config_version", "Activated (UTC)": lambda r: when(r["activated_at"]), "By": "activated_by", "Reason": "reason"})


def administrators(c, me):
    st.subheader("Platform administrators")
    st.caption("They manage hospitals and have no access to patient records. A new or returning administrator needs the approval of a second one. Ending access is immediate.")
    if not me["proves_person"]:
        st.warning(NO_PROOF)
    rows, asks = c.get("/platform/administrators"), c.get("/platform/administrator-requests")
    show = st.radio("Show", ["Active", "Deactivated", "All"], horizontal=True, key="adm_show")
    table([r for r in rows if show == "All" or (r["status"] == "ACTIVE") == (show == "Active")],
          {"Name": lambda r: r["display_name"] + (" (you)" if r["you"] else ""), "Login": "login", "Status": "status", "Identity proved": lambda r: "yes" if r["verified_person"] else "no",
           "Last sign-in (UTC)": lambda r: when(r["last_sign_in"]), "Open sessions": "open_sessions"})
    for r in (x for x in asks if x["status"] == PENDING):
        with st.container(border=True):
            st.markdown(f"**{'New administrator' if r['action'] == 'INVITE' else 'Reactivation'}: {plain(r['display_name'])}** · {plain(r['login'])}")
            st.markdown(f"Asked by {plain(r['requested_by_name'])} on {when(r['requested_at'])}. Reason: {plain(r['reason'])}")
            if not r["requester_verified"]:
                st.markdown("⚠️ The requester's sign-in did not prove who they are: they must ask again after single sign-on.")
            note, cols = st.text_input("Note (required)", key=f"note_{r['id']}"), st.columns(3)
            mine = r["requested_by"] == me["user_id"]
            for col, word in zip(cols, ("withdraw",) if mine else ("approve", "reject")):
                if col.button(word.capitalize(), key=f"{word}_{r['id']}", type="primary" if word == "approve" else "secondary", disabled=not note.strip()):
                    attempt(lambda w=word: c.post(f"/platform/administrator-requests/{r['id']}/{w}", note=note), "Decision recorded.")
    with st.expander("Ask for a new platform administrator"), st.form("adm_new"):
        login, name = st.text_input("Login (work e-mail)", key="adm_login"), st.text_input("Name", key="adm_name")
        subject = st.text_input("Subject at the identity provider", key="adm_subject") if me["sso"] else None
        why = st.text_input("Reason (at least 10 characters)", key="adm_reason")
        if st.form_submit_button("Send request", type="primary", key="adm_add"):
            attempt(lambda: c.post("/platform/administrator-requests", login=login, display_name=name, reason=why, subject=subject or None), "Requested. Another administrator decides.")
    a = pick("Open an administrator", rows, lambda r: f"{r['display_name']} · {r['login']} · {r['status']}", "adm_pick")
    if a:
        with st.container(border=True):
            path = f"/platform/administrators/{a['id']}"
            with st.form(f"adm_change_{a['id']}"):
                options = {"Sign out everywhere": "end-sessions", "Deactivate": "deactivate"} if a["status"] == "ACTIVE" else {"Ask for reactivation": "request-reactivation"}
                what, why = st.radio("What", list(options), key="adm_what"), st.text_input("Reason", key="adm_why")
                if st.form_submit_button("Do it", key="adm_do"):
                    attempt(lambda: c.post(f"{path}/{options[what]}", reason=why), f"Done: {what.lower()}.")
            st.markdown("**Activity**")
            _audit_table(c.get(f"/platform/audit?limit=200&actor={a['id']}"), "adm_find")
    if [x for x in asks if x["status"] != PENDING]:
        with st.expander("Decided requests"):
            table([x for x in asks if x["status"] != PENDING], {"Request": "action", "Login": "login", "Decision": "status", "Asked by": "requested_by_name", "Decided by": "decided_by_name",
                                                                "Decided": lambda r: when(r["decided_at"]), "Reason": "reason", "Note": "note"})


def platform_audit(c, me):
    st.subheader("Platform audit history")
    st.caption("Entries cannot be changed or removed.")
    _audit_table(c.get("/platform/audit?limit=1000"), "paudit_find")


PLATFORM_PAGES = {"Hospitals": hospitals, "Platform administrators": administrators, "Audit history": platform_audit}
