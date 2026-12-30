"""Administration screens of the multi-tenant backend: hospital administration and AskNone platform administration (ADR-023).

They render what the API returns and send what the person enters. Hiding a button here protects nothing and is only a courtesy: the API refuses.
Names, reasons and other text people typed are shown as plain text or in tables, never as HTML.
"""
import json

import pandas as pd
import streamlit as st

from .admin_client import ApiError, Client, base_url

PENDING, NO_PROOF = "PENDING", ("This sign-in does not prove who somebody is, so **patient access and platform administrators cannot be approved here**. "
                                "Requests can be prepared, rejected and withdrawn. Approval needs single sign-on that identifies the person.")


def client():
    return Client(st.session_state.get("admin_token"))


def fresh(form, ident, **values):
    """Set the fields of a form when it is opened for something else than before (another person, another hospital, a value that changed at the API) or
    after it was sent. A reason or a "Deactivate" chosen for one person is then never offered for the next one.

    Returns key(name), the widget key of a field. Every opening has keys of its own: with the same key the browser kept the unsent choice of an earlier
    opening, showed the new value and SENT THE OLD ONE (found in a real browser, 29 Dec 2026)."""
    state = st.session_state
    n = state.get(f"opened_{form}", 0)

    def key(name):
        return f"{name}~{n}" if n else name
    state[f"reset_{form}"] = state.get(f"form_{form}") != ident or any(key(k) not in state for k in values)
    if state[f"reset_{form}"]:
        n += f"opened_{form}" in state
        state[f"opened_{form}"], state[f"form_{form}"] = n, ident
        for k, value in values.items():
            state[key(k)] = value
    return key


def panel(label, form):
    """A folded form that folds again once it was sent, and stays open after a refusal. Streamlit has no command for that, but it folds a panel whose
    label changed: an invisible character comes and goes."""
    return st.expander(label + ("\u200b" if st.session_state.get(f"sent_{form}") else ""))


def attempt(action, done=None, form=None):
    """Run one change. Success: say so, empty the form and reload. Refusal: show the API's reason and keep what was typed.

    Nothing is sent when the form was reset in this very run: somebody else changed the same thing while it was open, so its fields now hold THEIR
    values. Sending those would change nothing and still say "Saved"."""
    if st.session_state.get(f"reset_{form}"):
        st.error("Somebody changed this in the meantime, so nothing was saved. You see the current values now: please check them and choose again.")
        return None
    try:
        out = action()
    except ApiError as exc:
        if exc.status == 401:
            raise
        st.error(plain(exc))
        return None
    st.session_state["admin_flash"] = done(out) if callable(done) else done or "Done."
    st.session_state.pop(f"form_{form}", None)
    st.session_state[f"sent_{form}"] = not st.session_state.get(f"sent_{form}")
    st.rerun()


def plain(value):
    """Text somebody typed, safe inside Markdown."""
    return "".join("\\" + c if c in "\\`*_{}[]()#+-.!|<>~$:" else c for c in str(value if value not in (None, "") else "—"))


def when(value):
    return (value or "—")[:16].replace("T", " ")


def table(rows, columns):
    if not rows:
        st.caption("Nothing to show.")
        return
    st.dataframe(pd.DataFrame([{label: (get(r) if callable(get) else r.get(get)) for label, get in columns.items()} for r in rows], columns=list(columns)),
                 hide_index=True, width="stretch")


def pick(label, rows, name, key, ident="id"):
    """Choose one row. Two rows may have the same name, so the id decides. The choice is written back on every run: a changed label ("SUSPENDED" now)
    makes a new list for Streamlit, which would forget it and close what the person is working on."""
    by_id = {r[ident]: r for r in rows}
    st.session_state[key] = st.session_state.get(key) if st.session_state.get(key) in by_id else None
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
        st.caption(f"Configuration in use: {plain(active['config_version'] if active else 'none')}")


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


def _id_label(me):
    return "Login (work e-mail)" if me["sso"] else "User ID"


def _password(out, login):
    """The first password of a new user ID. The API gives it out this one time."""
    if out.get("initial_password"):
        return f" Password for {plain(login.strip().lower())}: `{out['initial_password']}` (shown only now; please pass it on)."
    return ""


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
    a, b = st.columns([3, 1])
    find = a.text_input("Search by name, ID, login or role", key="emp_find").strip().lower()
    status = b.selectbox("Status", ["All", "Active", "Invited", "Deactivated"], key="emp_status")
    shown = [p for p in people if status in ("All", p["status"].capitalize()) and find in " ".join([p["display_name"], p["staff_id"], p["login"], *(r["name"] for r in p["roles"])]).lower()]
    table(shown, {"Name": "display_name", "ID": "staff_id", "Login": "login", "Status": "status", "Roles": lambda p: ", ".join(r["name"] for r in p["roles"]),
                  "Patient access": lambda p: "waiting for approval" if p["pending_request"] else "not requested" if p["awaiting_approval"] else "approved" if p["approved"] else "none",
                  "Identity proved": lambda p: "yes" if p["verified_person"] else "no"})

    k = fresh("invite", "", inv_login="", inv_name="", inv_subject="", inv_roles=[], inv_places=[], inv_reason="")
    with panel("Invite an employee", "invite"), st.form("emp_invite"):
        login = st.text_input(_id_label(me), key=k("inv_login"))
        name = st.text_input("Name", key=k("inv_name"))
        subject = st.text_input("Subject at the identity provider", key=k("inv_subject"), help="The person's stable account id. It ties the invitation to one account, not to an e-mail address.") \
            if me["sso"] else None
        chosen = st.multiselect("Roles", list(role_names), format_func=role_names.get, key=k("inv_roles"))
        at = st.multiselect("Departments and wards", list(places), format_func=places.get, key=k("inv_places"))
        reason = st.text_input("Why does this person need patient access?", key=k("inv_reason"), help="Needed only for roles with patient permissions. Another person approves it.")
        if st.form_submit_button("Send invitation", type="primary", key="inv_send"):
            attempt(lambda: c.post("/hospital/employees", login=login, display_name=name, role_ids=chosen, placements=_as_places(at), subject=subject or None, reason=reason or None),
                    lambda out: _result(out) + _password(out, login), "invite")

    p = pick("Manage an employee", shown, lambda x: f"{x['display_name']} · {x['staff_id']} · {x['status']}", "emp_pick", "staff_id")
    if not p:
        return
    sid, path = p["staff_id"], f"/hospital/employees/{p['staff_id']}"
    k = fresh("employee", (me["hospital_id"], sid), ask_reason="", end_what="End all patient access", end_reason="", end_sure=False)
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
                why = st.text_input("Why does this person need patient access? (at least 10 characters)", key=k("ask_reason"))
                if st.form_submit_button("Request approval", type="primary", key="ask_send"):
                    attempt(lambda: c.post("/hospital/access-requests", staff_id=sid, reason=why), "Requested. An access approver decides.", "employee")
        with st.form(f"emp_roles_{sid}"):
            now = [r["id"] for r in p["roles"]]
            kr = fresh("employee_roles", (me["hospital_id"], sid, now), **{f"roles_{sid}": now})
            chosen = st.multiselect("Roles", list(role_names), format_func=role_names.get, key=kr(f"roles_{sid}"))
            st.caption("Taking a role away ends the approvals that came with it.")
            if st.form_submit_button("Save roles", key="roles_save"):
                attempt(lambda: c.put(f"{path}/roles", role_ids=chosen), _result, "employee_roles")
        with st.form(f"emp_places_{sid}"):
            now = [k for k in ((x["site_id"], x["department_id"], x["ward_id"]) for x in p["placements"]) if k in places]
            kp = fresh("employee_places", (me["hospital_id"], sid, now), **{f"places_{sid}": now})
            at = st.multiselect("Departments and wards", list(places), format_func=places.get, key=kp(f"places_{sid}"))
            if len(now) < len(p["placements"]):
                st.caption("A closed department or ward is not shown. Saving removes it from this employee.")
            if st.form_submit_button("Save departments and wards", key="places_save"):
                attempt(lambda: c.put(f"{path}/placements", placements=_as_places(at)), _result, "employee_places")
        with st.form(f"emp_end_{sid}", enter_to_submit=False):
            st.markdown("**Take access away** (counts at once)")
            what = st.radio("What", ["End all patient access", "Sign out everywhere", "Deactivate the employee"], key=k("end_what"))
            why = st.text_input("Reason", key=k("end_reason"))
            sure = st.checkbox(f"To deactivate: yes, {plain(p['display_name'])} loses all access to this hospital", key=k("end_sure"))
            if st.form_submit_button("Do it now", key="end_send") and _confirmed(what == "Deactivate the employee", sure):
                call = {"End all patient access": "revoke-access", "Sign out everywhere": "end-sessions", "Deactivate the employee": "deactivate"}[what]
                attempt(lambda: c.post(f"{path}/{call}", reason=why), f"Done: {what.lower()}.", "employee")


def _confirmed(needed, sure):
    if needed and not sure:
        st.error("Please tick the box to confirm the deactivation.")
    return sure or not needed


def _decide(key, words, act, form):
    """Note and decision in one form. The buttons were off until the note field lost the focus, so the first click on them did nothing."""
    k = fresh(form, key, **{f"note_{key}": ""})
    with st.form(f"decide_{key}", border=False, enter_to_submit=False):
        note = st.text_input("Note (required)", key=k(f"note_{key}"))
        for col, word in zip(st.columns(3), words):
            if col.form_submit_button(word.capitalize(), key=f"{word}_{key}", type="primary" if word == "approve" else "secondary"):
                if note.strip():
                    attempt(lambda w=word: act(w, note), "Decision recorded.", form)
                else:
                    st.error("Please write a note first.")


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
            words = [*(("approve", "reject") if may and not mine else ()), *(("withdraw",) if "staff.manage" in me["permissions"] else ())]
            if words:
                _decide(r["id"], words, lambda w, note, rid=r["id"]: c.post(f"/hospital/access-requests/{rid}/{w}", note=note), f"decide_{r['id']}")
    done = [r for r in rows if r["status"] != PENDING]
    if done:
        with st.expander(f"Decided ({len(done)})"):
            table(done, {"Employee": "employee", "Decision": "status", "Asked by": "requested_by_name", "Decided by": "decided_by_name", "Decided": lambda r: when(r["decided_at"]),
                         "Reason": "reason", "Note": "note", "Access": lambda r: "; ".join(r["labels"].values())})


def departments(c, me):
    st.subheader("Departments")
    s, people = c.get("/hospital/structure"), c.get("/hospital/employees") if "staff.manage" in me["permissions"] else []
    sites, opened = {x["id"]: x["name"] for x in s["sites"]}, {x["id"]: x["name"] for x in s["sites"] if x["active"]}
    teams = sorted({d["team"] for d in s["departments"] if d["team"]})
    table(s["departments"], {"Department": "name", "Site": lambda d: sites[d["site_id"]], "Team": "team", "Open": "active",
                             "Wards": lambda d: ", ".join(w["name"] + ("" if w["active"] else " (closed)") for w in s["wards"] if w["department_id"] == d["id"]),
                             "Employees": lambda d: sum(any(p["department_id"] == d["id"] for p in e["placements"]) for e in people)})
    st.caption("Sites: " + plain(", ".join(x["name"] + ("" if x["active"] else " (closed)") for x in s["sites"])))
    a, b, d = st.columns(3)
    k = fresh("dept_new", (me["hospital_id"], list(opened)), dept_name="", dept_site=next(iter(opened), None), dept_team=None)
    with a, st.form("dept_new"):
        name = st.text_input("New department", key=k("dept_name"))
        site = st.selectbox("Site", list(opened), format_func=opened.get, key=k("dept_site"))
        team = st.selectbox("Handles the requests of team", [None, *teams], format_func=lambda t: t or "no team", key=k("dept_team"))
        if st.form_submit_button("Add department", key="dept_add"):
            attempt(lambda: c.post("/hospital/structure/departments", name=name, parent_id=site, team=team), "Department added.", "dept_new")
    names = {x["id"]: x["name"] for x in s["departments"] if x["active"]}
    k = fresh("ward_new", (me["hospital_id"], list(names)), ward_name="", ward_dept=next(iter(names), None))
    with b, st.form("ward_new"):
        name = st.text_input("New ward", key=k("ward_name"))
        parent = st.selectbox("Department", list(names), format_func=names.get, key=k("ward_dept"))
        if st.form_submit_button("Add ward", key="ward_add"):
            attempt(lambda: c.post("/hospital/structure/wards", name=name, parent_id=parent), "Ward added.", "ward_new")
    k = fresh("site_new", me["hospital_id"], site_name="")
    with d, st.form("site_new"):
        name = st.text_input("New site", key=k("site_name"))
        if st.form_submit_button("Add site", key="site_add"):
            attempt(lambda: c.post("/hospital/structure/sites", name=name), "Site added.", "site_new")
    depts = {x["id"]: x for x in s["departments"]}
    rows = [*({**x, "kind": "departments", "path": f"{sites[x['site_id']]} / {x['name']}"} for x in s["departments"]),
            *({**x, "kind": "wards", "path": f"{sites[depts[x['department_id']]['site_id']]} / {depts[x['department_id']]['name']} / {x['name']} (ward)"} for x in s["wards"]),
            *({**x, "kind": "sites", "path": f"{x['name']} (whole site)"} for x in s["sites"])]
    x = pick("Change a department, ward or site", rows, lambda r: r["path"] + ("" if r["active"] else " · closed"), "dept_pick")
    if x:
        i = x["id"]
        with st.form(f"dept_change_{i}"):
            k = fresh("place", (i, x["name"], x["active"], x.get("team")), **{f"dn_{i}": x["name"], f"da_{i}": bool(x["active"])}, **({f"dt_{i}": x["team"]} if x["kind"] == "departments" else {}))
            name = st.text_input("Name", key=k(f"dn_{i}"))
            team = None
            if x["kind"] == "departments":
                team = st.selectbox("Handles the requests of team", [None, *teams], format_func=lambda t: t or "no team", key=k(f"dt_{i}"))
                st.caption("Another team means other patients: the department's employees then need a new approval.")
            active = st.checkbox("Open", key=k(f"da_{i}"), help="A closed place is not offered any more. Nothing is deleted, and it can be opened again.")
            if st.form_submit_button("Save", key="dept_save"):
                change = {"name": name, "active": active, **({"team": team or ""} if team != x.get("team") else {})}
                attempt(lambda: c.patch(f"/hospital/structure/{x['kind']}/{i}", **change), "Saved.", "place")


def _permission_boxes(catalogue, key_of):
    chosen = []
    for category in sorted({p["category"] for p in catalogue}):
        st.markdown(f"**{category.capitalize()}**")
        cols = st.columns(2)
        for i, p in enumerate(x for x in catalogue if x["category"] == category):
            if cols[i % 2].checkbox(p["description"] + (" 🔒" if p["sensitive"] else ""), key=key_of(p['key']), help=p["key"]):
                chosen.append(p["key"])
    return chosen


def roles(c, me):
    st.subheader("Roles")
    rows, catalogue = c.get("/hospital/roles"), c.get("/hospital/permissions")
    st.caption(f"{len(catalogue)} permissions. 🔒 marks what needs the approval of a second person for every single employee, however the role is made or changed.")
    table(rows, {"Role": "name", "Description": "description", "Made from": lambda r: r["template"] or "own role", "Employees": "employees", "Permissions": lambda r: len(r["permissions"]),
                 "Only during a shift": "on_duty_only"})
    with st.expander("Compare all roles (permission matrix)"):
        table(catalogue, {"Area": lambda p: p["category"].capitalize(), "Permission": "description", "Needs approval": "sensitive",
                          **{r["name"]: (lambda p, r=r: p["key"] in r["permissions"]) for r in rows}})
    k = fresh("role_new", me["hospital_id"], role_name="", role_about="", role_duty=False, **{f"new_{p['key']}": False for p in catalogue})
    with panel("Create a role", "role_new"), st.form("role_new"):
        name, about = st.text_input("Name", key=k("role_name")), st.text_input("Description", key=k("role_about"))
        duty = st.checkbox("Works only during a rostered shift", key=k("role_duty"))
        wanted = _permission_boxes(catalogue, lambda p: k(f"new_{p}"))
        if st.form_submit_button("Create role", type="primary", key="role_add"):
            attempt(lambda: c.post("/hospital/roles", name=name, description=about, permissions=wanted, on_duty_only=duty), "Role created.", "role_new")
    r = pick("Change a role", rows, lambda x: x["name"], "role_pick")
    if not r:
        return
    if r["name"] in me["roles"]:
        st.info("You hold this role yourself, so somebody else has to change it.")
        table([p for p in catalogue if p["key"] in r["permissions"]], {"Permission": "description", "Key": "key"})
        return
    i = r["id"]
    with st.form(f"role_change_{i}"):
        now = {f"rn_{i}": r["name"], f"ra_{i}": r["description"], f"rd_{i}": bool(r["on_duty_only"]), **{f"{i}_{p['key']}": p["key"] in r["permissions"] for p in catalogue}}
        k = fresh("role", now, **now)
        name, about = st.text_input("Name", key=k(f"rn_{i}")), st.text_input("Description", key=k(f"ra_{i}"))
        duty = st.checkbox("Works only during a rostered shift", key=k(f"rd_{i}"))
        wanted = _permission_boxes(catalogue, lambda p: k(f"{i}_{p}"))
        st.caption("Taking a permission out ends its approvals. Putting it back needs new ones.")
        if st.form_submit_button("Save role", type="primary", key="role_save"):
            attempt(lambda: c.patch(f"/hospital/roles/{r['id']}", name=name, description=about, permissions=wanted, on_duty_only=duty),
                    lambda out: "Role saved." + (f" {len(out['employees_awaiting_approval'])} employee(s) now wait for approval; request it on the Employees page." if out["employees_awaiting_approval"] else ""), "role")
    if not r["employees"]:
        sure = st.checkbox(f"Yes, delete the role {plain(r['name'])}", key=f"role_sure_{i}")
        if st.button("Delete this role", key="role_delete", disabled=not sure) and sure:        # a click on the role chosen before can still arrive
            attempt(lambda: c.delete(f"/hospital/roles/{i}"), "Role deleted.")


def _audit_table(rows, key, limit, older=""):
    a, b = st.columns(2)
    find, kinds = a.text_input("Search", key=key).strip().lower(), sorted({r["event_type"] for r in rows})
    if f"{key}_kind" in st.session_state:
        st.session_state[f"{key}_kind"] = [k for k in st.session_state[f"{key}_kind"] if k in kinds]
    only = b.multiselect("Only these events", kinds, key=f"{key}_kind", placeholder="All events")
    shown = [r for r in rows if (not only or r["event_type"] in only) and find in json.dumps(r, ensure_ascii=False).lower()]
    st.caption(f"{len(shown)} of {len(rows)} entries." + (f" These are the latest {limit}.{older}" if len(rows) >= limit else ""))
    table(shown,
          {"When (UTC)": lambda r: when(r["created_at"]), "Who": lambda r: r.get("actor_name") or r["actor"], "What": "event_type", "Hospital": "tenant_id", "Details": "details"} if "tenant_id" in (rows[0] if rows else {}) else
          {"When (UTC)": lambda r: when(r["created_at"]), "Who": "actor", "What": "event_type", "Patient": "patient_id", "Request": "handoff_id", "Details": "details"})


def hospital_audit(c, me):
    st.subheader("Audit history")
    st.caption("Entries cannot be changed or removed. Details about a patient are withheld from people who may not open every patient.")
    _audit_table(c.get("/hospital/audit?limit=1000"), "audit_find", 1000, " The export holds up to 10000.")
    if "audit.export" in me["permissions"]:
        if st.button("Prepare the export (CSV)", key="audit_prepare"):
            st.session_state["admin_export"] = c.get("/hospital/audit/export")
        if st.session_state.get("admin_export"):
            st.download_button("Download audit.csv", st.session_state["admin_export"], "audit.csv", "text/csv", key="audit_download")


def intelligence(c, me):
    """The overview of AskNone Intelligence. Questions, own reports and downloads are on the hospital's staff page: one place, the same figures."""
    st.subheader("AskNone Intelligence")
    book = c.get("/intelligence/catalogue")
    keys = [k for k in book["ranges"] if k != "custom"]
    a, b = st.columns([2, 3], vertical_alignment="bottom")
    chosen = a.selectbox("Period", keys, index=keys.index("last_30_days"), format_func=book["ranges"].get, key="intel_range")
    b.link_button("Ask questions, build reports and download files", f"{base_url()}/staff#/intelligence")
    doc = c.get(f"/intelligence/overview?range={chosen}")
    st.caption(f"Counted for {doc['scope_text'] or 'you'}. Updated {doc['as_of_text']} (India time).")
    for note in doc["notes"]:
        st.info(note)
    for s in doc["sections"]:
        r = s["result"]
        st.markdown(f"**{plain(s['title'])}**")
        if s["note"]:
            st.caption(s["note"])
        if r["group_by"]:
            table([{"g": g["label"], **{m["id"]: m["groups"][i]["text"] if i < len(m["groups"]) else "" for m in r["metrics"]}} for i, g in enumerate(r["metrics"][0]["groups"])] if len(r["metrics"]) == 1 else
                  [{"g": label, **{m["id"]: next((g["text"] for g in m["groups"] if g["key"] == key), "0") for m in r["metrics"]}} for key, label in
                   dict((g["key"], g["label"]) for m in r["metrics"] for g in m["groups"]).items()], {r["group_name"]: "g", **{m["name"]: m["id"] for m in r["metrics"]}})
        else:
            table(r["metrics"], {"Figure": "name", "Value": lambda m: m["total"]["text"], "Period before": lambda m: (m.get("previous") or {}).get("text", "-"), "Change": lambda m: (m.get("change") or {}).get("text", "-"),
                                 "Meaning": lambda m: m["about"]["definition"]})


HOSPITAL_PAGES = {   # page -> (screen, permissions of which one is enough to see it in the menu)
    "Overview": (hospital_overview, ("staff.manage", "grants.approve")), "Employees": (employees, ("staff.manage",)), "Access requests": (access_requests, ("staff.manage", "grants.approve")),
    "Departments": (departments, ("departments.manage",)), "Roles": (roles, ("roles.manage",)), "Audit history": (hospital_audit, ("audit.view",)),
    "Intelligence": (intelligence, ("reports.hospital", "reports.team", "reports.own", "reports.flow", "reports.finance", "reports.staffing", "reports.admin"))}


# ---------------------------------------------------------------------------------------------------------------- platform
def hospitals(c, me):
    st.subheader("Hospitals")
    rows = c.get("/platform/hospitals")
    table(rows, {"Hospital": "name", "ID": "id", "Status": "status", "Employees": "active_employees", "Administrators": "active_administrators", "Access approvers": "active_access_approvers",
                 "Configuration": "config_version", "Last staff activity (UTC)": lambda r: when(r["last_staff_activity"]), "Synthetic": "synthetic"})
    k = fresh("hosp_new", "", hosp_id="", hosp_name="")
    with panel("Create a hospital", "hosp_new"), st.form("hosp_new"):
        hid = st.text_input("Short ID (small letters, digits, hyphens)", key=k("hosp_id"))
        name = st.text_input("Name", key=k("hosp_name"))
        if st.form_submit_button("Create", type="primary", key="hosp_add"):
            attempt(lambda: c.post("/platform/hospitals", id=hid, name=name), "Hospital created. Next: invite its administrator and its access approver, then activate it.", "hosp_new")
    h = pick("Open a hospital", rows, lambda r: f"{r['name']} · {r['id']} · {r['status']}", "hosp_pick")
    if not h:
        return
    path = f"/platform/hospitals/{h['id']}"
    with st.container(border=True):
        steps = (("Created", True), ("Administrator signed in", h["active_administrators"] > 0), ("Access approver signed in", h["active_access_approvers"] > 0), ("Active", h["status"] == "ACTIVE"))
        st.markdown(" → ".join(("✅ " if ok else "⬜ ") + word for word, ok in steps))
        if h["status_reason"]:
            st.caption(f"Last status reason: {plain(h['status_reason'])}")
        for kind, title, have in (("first-admin", "Invite the first Hospital Super Admin", h["active_administrators"]), ("first-approver", "Invite the first access approver", h["active_access_approvers"])):
            if not have and h["status"] != "DEACTIVATED":
                k = fresh(kind, h["id"], **{f"{kind}_{x}": "" for x in ("login", "name", "subject")})
                with st.form(f"hosp_{kind}"):
                    st.markdown(f"**{title}**" + ("" if kind == "first-admin" else ": a different person, who approves patient access"))
                    login, name = st.text_input(_id_label(me), key=k(f"{kind}_login")), st.text_input("Name", key=k(f"{kind}_name"))
                    subject = st.text_input("Subject at the identity provider", key=k(f"{kind}_subject")) if me["sso"] else None
                    if st.form_submit_button("Invite", key=f"{kind}_send"):
                        attempt(lambda to=kind, l=login, n=name, s=subject: c.post(f"{path}/{to}", login=l, display_name=n, subject=s or None), lambda out, l=login: "Invited. The invitation counts when the person signs in." + _password(out, l), kind)
        moves = {"ONBOARDING": ["ACTIVE", "DEACTIVATED"], "ACTIVE": ["SUSPENDED", "DEACTIVATED"], "SUSPENDED": ["ACTIVE", "DEACTIVATED"]}.get(h["status"], [])
        if moves:
            k = fresh("hosp_status", (h["id"], h["status"]), hosp_to=moves[0], hosp_why="", hosp_sure=False)
            with st.form("hosp_status", enter_to_submit=False):
                to = st.radio("Change the status", moves, format_func={"ACTIVE": "Activate", "SUSPENDED": "Suspend (everybody is signed out)", "DEACTIVATED": "Deactivate for good"}.get, key=k("hosp_to"))
                why = st.text_input("Reason", key=k("hosp_why"))
                sure = st.checkbox("I know that a deactivated hospital cannot be activated again", key=k("hosp_sure")) if "DEACTIVATED" in moves else True
                if st.form_submit_button("Change status", key="hosp_move"):
                    if to == "DEACTIVATED" and not sure:
                        st.error("Confirm that this is for good.")
                    else:
                        attempt(lambda: c.post(f"{path}/status", status=to, reason=why), "Status changed.", "hosp_status")
        cfg = c.get(f"{path}/configuration")
        with st.expander(f"Configuration in use: {plain(cfg['config_version'])}"):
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
            _decide(r["id"], ("withdraw",) if r["requested_by"] == me["user_id"] else ("approve", "reject"),
                    lambda w, note, rid=r["id"]: c.post(f"/platform/administrator-requests/{rid}/{w}", note=note), f"decide_{r['id']}")
    k = fresh("adm_new", "", adm_login="", adm_name="", adm_subject="", adm_reason="")
    with panel("Ask for a new platform administrator", "adm_new"), st.form("adm_new"):
        login, name = st.text_input(_id_label(me), key=k("adm_login")), st.text_input("Name", key=k("adm_name"))
        subject = st.text_input("Subject at the identity provider", key=k("adm_subject")) if me["sso"] else None
        why = st.text_input("Reason (at least 10 characters)", key=k("adm_reason"))
        if st.form_submit_button("Send request", type="primary", key="adm_add"):
            attempt(lambda: c.post("/platform/administrator-requests", login=login, display_name=name, reason=why, subject=subject or None), "Requested. Another administrator decides.", "adm_new")
    a = pick("Open an administrator", rows, lambda r: f"{r['display_name']} · {r['login']} · {r['status']}", "adm_pick")
    if a:
        with st.container(border=True):
            path = f"/platform/administrators/{a['id']}"
            with st.form(f"adm_change_{a['id']}", enter_to_submit=False):
                options = {"Sign out everywhere": "end-sessions", "Deactivate": "deactivate"} if a["status"] == "ACTIVE" else {"Ask for reactivation": "request-reactivation"}
                k = fresh("administrator", (a["id"], a["status"]), adm_what=next(iter(options)), adm_why="", adm_sure=False)
                what, why = st.radio("What", list(options), key=k("adm_what")), st.text_input("Reason", key=k("adm_why"))
                sure = st.checkbox(f"To deactivate: yes, {plain(a['display_name'])} loses all access", key=k("adm_sure")) if "Deactivate" in options else True
                if st.form_submit_button("Do it", key="adm_do") and _confirmed(what == "Deactivate", sure):
                    attempt(lambda: c.post(f"{path}/{options[what]}", reason=why), f"Done: {what.lower()}.", "administrator")
            st.markdown("**Activity**")
            _audit_table(c.get(f"/platform/audit?limit=200&actor={a['id']}"), "adm_find", 200)
    if [x for x in asks if x["status"] != PENDING]:
        with st.expander("Decided requests"):
            table([x for x in asks if x["status"] != PENDING], {"Request": "action", "Login": "login", "Decision": "status", "Asked by": "requested_by_name", "Decided by": "decided_by_name",
                                                                "Decided": lambda r: when(r["decided_at"]), "Reason": "reason", "Note": "note"})


def platform_audit(c, me):
    st.subheader("Platform audit history")
    st.caption("Entries cannot be changed or removed.")
    _audit_table(c.get("/platform/audit?limit=1000"), "paudit_find", 1000)


def platform_usage(c, me):
    st.subheader("Platform usage")
    out = c.get("/platform/usage")
    for column, (state, n) in zip(st.columns(len(out["hospitals_by_status"])), out["hospitals_by_status"].items()):
        column.metric(state.capitalize(), n)
    st.caption(f"Hospitals by state. Sign-ins of the last {out['days']} days. Requests, patients and reports of a hospital are not visible here.")
    table(out["hospitals"], {"Hospital": "name", "ID": "id", "Status": "status", "Active employees": "active_employees", "Invited": "invited_employees", "Staff sign-ins": "sessions", "People who signed in": "people_signed_in",
                             "Last staff activity (UTC)": lambda r: when(r["last_staff_activity"]), "Created (UTC)": lambda r: when(r["created_at"]), "Synthetic": "synthetic"})
    st.markdown("**Administrative actions**")
    if out["administrative_actions"]:
        table(out["administrative_actions"], {"Action": "event_type", "Number": "n"})
    else:
        st.caption("None in this period.")
    st.info(out["not_available"])


PLATFORM_PAGES = {"Hospitals": hospitals, "Usage": platform_usage, "Platform administrators": administrators, "Audit history": platform_audit}
