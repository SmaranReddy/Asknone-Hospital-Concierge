# Multi-tenant backend

One AskNone process and one PostgreSQL database serve many hospitals. Each hospital has its own employees, roles, departments, configuration, patients and administrator (ADR-022). Patient access needs the approval of a second, separately identified person (ADR-023).

**Status: built and tested locally, with synthetic data only. Not deployed, and it refuses to start in production** (§8). The Streamlit demo still runs on its own SQLite database and is unchanged. The separate SQLite files for Hospital A and B were never multi-tenancy: each needed its own process, and nothing managed them together.

## 1. How it fits together

| Part | Where |
|---|---|
| Schema, grants, row-level security | `backend_migrations/versions/0001_multi_tenant.py`, `0002_access_approval.py` (Alembic) |
| Connections and `PgStore` (the existing `Store` for one hospital) | `asknone_hospital/tenancy/db.py`, `sql.py` |
| Users, sign-in, sessions, switching hospital | `tenancy/identity.py` |
| Single sign-on: checks the provider's ID token, says which human it is | `tenancy/sso.py` |
| Access requests, approvals, revocation | `tenancy/access.py` |
| Role templates and field-level access | `tenancy/permissions.py` |
| `TenantStaffScope` (the existing `StaffScope` plus attributes) | `tenancy/scope.py` |
| Hospital administration | `tenancy/hospital_admin.py` |
| Platform administration | `tenancy/platform_admin.py` |
| HTTP API (FastAPI) | `tenancy/api.py` |
| Scheduled jobs | `tenancy/worker.py`, `scripts/tenant_worker.py` |
| Bootstrap, migrations, import | `scripts/backend_db.py` |
| Administration screens (Streamlit, HTTP client of the API) | `admin_app.py`, `ui/admin_console.py`, `ui/admin_client.py` |

The coordination engine is not copied. Conversations, handoffs, SLAs, escalation, roster, configuration approval, insights and `PatientScope` are the same code as in the demo, running on `PgStore`.

## 2. Schema

- **Platform:** `tenants`, `users`, `permissions` (catalogue), `platform_settings`, `platform_audit`, `user_passwords`, `login_attempts`, `staff_sessions`, `user_identities`, `used_logins`, `platform_admin_requests`.
- **Hospital administration:** `memberships`, `sites`, `departments`, `wards`, `staff_placements`, `roles`, `role_permissions`, `membership_roles`, `access_elevations`, `access_requests`, `access_grants`.
- **Coordination:** the tables of the SQLite `Store` with the same columns, plus `patient_placements` and `care_team`.

A **user** is one person's sign-in. A **membership** lets that user work at one hospital, with its own staff id, roles and placements. Somebody at two hospitals has two memberships.

Every hospital-owned table has `tenant_id` in its primary key, its unique constraints and its foreign keys. Two hospitals can both have a `PT-1001`, and a row cannot refer to a row of another hospital.

## 3. Isolation

| Layer | What it does |
|---|---|
| Session | A token belongs to one hospital. The hospital comes from the stored session, never from the request. Switching ends the old token and issues a new one. |
| Sign-in | A user ID and password open a session only for the account's own memberships. The door chosen on the screen gives nothing (§4e). |
| Service code | `sql.py` limits every table read, `UPDATE` and `DELETE` to the hospital of the connection. It refuses SQL it does not understand. A foreign row raises `TenantLeak`. |
| Database | Forced row-level security on every hospital table. Without a valid hospital the database raises an error instead of returning nothing. A suspended hospital is refused here too. |
| Keys | Foreign keys carry the hospital, because PostgreSQL does not apply row-level security to foreign-key checks. |
| Database roles | `asknone_app` cannot bypass row-level security and owns nothing. `asknone_control` (sign-in, registry) has no privilege on any table with patient data. `asknone_owner` only runs migrations. The server refuses to start on a role that row-level security does not bind. |
| Connection pool | The hospital is set per transaction, so PostgreSQL drops it at commit or rollback. |
| Jobs | The worker opens one `PgStore` per active hospital. A failure in one does not stop the others. |
| Caches and feeds | Insights are cached per hospital. Feed health is counted per hospital. Each hospital has its own source file, which names its hospital and is refused for another. |

**Limit of row-level security:** the application names the hospital to the database. Somebody who can run any SQL as `asknone_app` could name another hospital. Row-level security protects against a forgotten filter or a wrong id, not against a stolen database password.

## 4. Roles and permissions

Code asks for a permission, never for a role name. A role is a row the hospital owns, so changing one needs no code change and counts from the next request. Every new hospital gets a copy of these templates. Anything not listed is denied.

| Permission | Recept. | Doctor | Nurse | Care coord. | Dept. superv. | Billing | Insurance | Hospital Super Admin | Access Approver |
|---|---|---|---|---|---|---|---|---|---|
| Own team's requests: view, create, act | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | – | – |
| Every request: view, act, reassign | – | – | – | – | ✔ | – | – | – | – |
| Patients of own requests or care team (`patient.view_assigned`) | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | – | – |
| Patients of own site, department or ward (`patient.view_placed`) | – | ✔ | ✔ | ✔ | ✔ | – | – | – | – |
| Admission details | – | ✔ | ✔ | ✔ | ✔ | – | ✔ | – | – |
| Insurance, estimate and bill | – | – | – | ✔ | – | ✔ | ✔ | – | – |
| Clinical history and updates | – | ✔ | ✔ | – | – | – | – | – | – |
| Prescriptions | – | write | read | – | – | – | – | – | – |
| Approve clinical content | – | ✔ | – | – | – | – | – | – | – |
| Register patients | ✔ | – | – | ✔ | – | – | – | – | – |
| Place patients, set care teams | – | – | – | ✔ | ✔ | – | – | – | – |
| Roster | – | – | – | – | ✔ | – | – | ✔ | – |
| Run scheduled jobs | – | – | – | – | ✔ | – | – | – | – |
| Analytics and dashboards | – | – | – | – | ✔ | – | – | ✔ | – |
| Employees, departments, roles, configuration, audit and its export, elevation decisions | – | – | – | – | – | – | – | ✔ | – |
| **Approve patient access (`grants.approve`)** 🔒 | – | – | – | – | – | – | – | – | ✔ |

In the catalogue but in no template: `patient.view_all`, `events.simulate`. The catalogue has **44 permissions**: the 31 of migration 0001, `grants.approve` of 0002, the three of 0003 (§4d) and the nine `reports.*` of 0005 (ADR-027). Six more templates came with 0005: Executive, General Manager, Operations Manager, Department Head, Finance Head, HR Manager. Who sees which report: `REPORT_PERMISSION_MATRIX.md`. Every permission in the categories patients, clinical and requests, and `grants.approve`, is **sensitive** (🔒 in the screens): a role alone does not make it work, see §4a.

**Attributes:** hospital (always), site, department and ward (`staff_placements` against `patient_placements`), care team, the request's team or owner, and on-duty status (a role marked `on_duty_only` works only during a rostered shift).

**Against escalation:**
- Nobody changes their own roles, placement or status, or a role they hold.
- Only somebody with `roles.manage` can hand out or take away an administrative role.
- Nobody adds themselves to a care team.
- The last active administrator cannot be removed.
- A configuration needs a second person to approve it.

**A request's conversation is shown whole.** A receptionist does not see bill fields, but if the family and the assistant discussed the bill in a request of the receptionist's team, that text is visible. This follows CLAUDE.md §5: staff always get the full transcript.

### The two administrators

| | Platform Super Admin (AskNone) | Hospital Super Admin |
|---|---|---|
| Door | `/api/v1/platform/...` | `/api/v1/hospital/...` |
| Scope | The registry of all hospitals | The hospital the session has entered |
| Can | Create, rename, activate, suspend and deactivate hospitals; invite the first administrator and the first access approver; view configuration in use; platform administrators (§4b); platform settings; platform audit | Employees, departments, roles, **requesting** and revoking patient access, configuration, dashboards, audit |
| Patient records | None, in the code and in the database grants | None, unless another administrator gives them such a role **and** an access approver approves it |

**Exceptional access (elevation):** a platform administrator asks for one patient, with a written reason and a time limit. An administrator of that hospital approves, rejects or revokes it. Approval needs two different, verified people. It is read-only, only for the person who asked, and every read is written to both audit logs.

## 4a. Approval of patient access

**The hole this closes.** Until 28 Dec 2026 a Hospital Super Admin could invite a second login of their own, give it the Doctor role, and read patient records. It worked in four ways: a template role, a custom role, an edited role and a reactivated account. Two causes: one person decided alone, and nothing knew whether two logins were two people.

**The rule.** Roles say what a person is meant to do. A sensitive permission works only if **this person** also has a live approval for it. The check is in one place (`TenantStaffAuth.authenticate`), runs on every request, and does not depend on how the role came about.

| Step | Who | What |
|---|---|---|
| 1. Request | Somebody with `staff.manage` | Invites an employee or changes roles or places, with a reason. The change is saved; the patient part stays off |
| 2. Proof | The recipient | Signs in once with single sign-on |
| 3. Decision | Somebody with `grants.approve` | Approves or rejects, with a note |
| 4. Use | The recipient | Works from the next request |
| 5. End | Administrator or approver | Revokes; works from the next request |

- **Three different people.** Requester, approver and recipient must each have a *verified person*: a claim in the identity provider's signed token that identifies the human (`ASKNONE_STAFF_OIDC_PERSON_CLAIM`, for example an employee number). Two accounts of one human have the same value and are refused. E-mail, user name and `sub` are refused as this claim, because they identify an account.
- **Fails closed.** Demo codes prove no person. In demo mode requests can be made, rejected and withdrawn, but **never approved**. The same holds for single sign-on without the claim.
- **What an approval covers:** exactly the listed permissions, "only during a shift" if the role says so, and, for people with patient permissions, each site, department, ward and team. A larger role, another place or a department's new team needs a new approval.
- **Approvals end** when the role or place no longer needs them, on revocation and on deactivation. Putting the permission back or reactivating the person needs a new one. Requests the person was handling go back to the team.
- **The approver role is sensitive too.** An administrator cannot make their own approver. The platform invites the first one, only while the hospital has none.
- **An invitation belongs to one provider account** (issuer and subject), not to an e-mail address. A linked account never opens with a password, and not when the provider names another human.
- **Record:** requester, approver, recipient, hospital, permissions, reason, note, times and outcome, in `access_requests` and the audit log. Refused attempts are logged too.
- **Second lock in the database:** the service's roles cannot insert a decided request, a grant without an approved request, or a decision whose people are not three different ones. They cannot edit a decision or reopen an ended grant.

**Existing employees.** Migration 0002 keeps the access people had, for **synthetic hospitals only**, marked `migration`. Imported databases are marked `import`. The Overview page lists both as "not independently reviewed". A non-synthetic hospital keeps none.

**What changed for existing use of this backend**
- With password sign-in, new employees, reactivated employees and new places get no patient access, because nobody can approve it.
- With password sign-in, elevations can no longer be approved.
- Adding an employee and saving roles or places return more fields (`API_REFERENCE.md`).
- The Streamlit demo and the hosted demo on SQLite are not affected.

**What this does not cover**
- Two people who agree to misuse it.
- An identity provider that gives one human two person values, or lets a hospital administrator edit the claim.
- Configuration approval still separates people by staff id only, so one human with two accounts can approve their own configuration. Configuration opens no patient record, but it does route requests.

## 4b. Platform administrators

| Action | Rule |
|---|---|
| Invite, reactivate | Requested by one administrator, approved by a **second verified** one, who must be another human |
| Deactivate, end sessions | One administrator, with a reason, at once. Sessions end immediately |
| Last one | The last active administrator who has ever signed in cannot be deactivated, also when two deactivate each other at the same moment |
| View | Active and deactivated accounts, last sign-in, open sessions, each one's activity, full platform audit |
| First two | `backend_db.py create-platform-admin`, only while fewer than two are active. It needs the database owner's password, and is also the recovery path |

A platform administrator is never an employee account, and the other way round. The control database role cannot add or reactivate one without an approved request. Both audit logs refuse `UPDATE`, `DELETE` and `TRUNCATE`, also from the owner role. (A database superuser can still remove that protection.)

## 4c. Administration screens

`admin_app.py` is a second Streamlit app. It only calls the API with the signed-in person's token, has no database access and decides nothing. `app.py` does not contain it.

| Hospital | Platform |
|---|---|
| Overview: employees, waiting requests, access nobody requested yet, access from before approvals | Hospitals: list, create, first administrator and approver, activate, suspend, deactivate, configuration in use |
| Employees: search, filter by status, invite, roles, departments and wards, request approval, revoke, sign out, deactivate, reactivate | Platform administrators: list, request, approve, reject, withdraw, sign out, deactivate, reactivate, activity |
| Access requests: approve, reject, withdraw, history | Audit history: search, filter by event |
| Departments: add, rename, close and reopen sites, departments and wards; teams | |
| Roles: templates, custom roles, all 44 permissions, comparison of all roles | |
| Audit history (latest 1,000): search, filter by event; CSV export (up to 10,000) | Usage: hospitals by state, accounts, staff sign-ins of 30 days, administrative actions |
| Intelligence: the overview, with a link to the staff page (ADR-027) | |

A new hospital: *create → invite administrator and access approver (two people) → both sign in → activate → the administrator adds departments and employees → the approver decides about patient access*.

**Not in the screens:** configuration proposals, roster, elevations and platform settings. They exist in the API.

- **Reload:** it signs the person out of the page, on purpose: the session token is kept nowhere in the browser, and one login at the provider opens one session. The page says so and offers *Sign in again*.
- **Deactivating** an employee or a platform administrator and deleting a role need a tick as confirmation.
- **Changed meanwhile:** if somebody else changed the same employee, role or place while a form was open, nothing is saved and the page says so.
- **For whoever changes these screens:** give every form field a key from `admin_console.fresh`. With a fixed key, the browser kept the unsent choice of an earlier opening, showed the new value and *sent the old one* (29 Dec 2026).
- **On a phone** the menu covers part of the page until it is closed with «. Streamlit 1.54 offers no way to close it from code.

## 4d. Patient desk and hospital website (ADR-024)

`web/` holds plain HTML, CSS and JavaScript modules without a build step or a dependency. The API serves them from the same address, with a strict content policy. The pages hold no data and decide nothing: every rule below is enforced by the API.

| Part | Code |
|---|---|
| Website and patient chat, `/h/{hospital}` | `web/site.html`, `patient_site.py` |
| Staff dashboard, `/staff` | `web/staff.html`, `desk.py` |
| Booking, moving, cancelling: one place for desk, website and assistant | `bookings.py` |
| Routes | `desk_api.py` |
| Name, colours, texts, specialities, approved answers | `website` section of the hospital's manifest |
| A synthetic patient's number or UHID → patient | `profiles.py` (demo sign-in only) |

**Three new sensitive permissions** (approved per person, like every patient permission):

| Permission | Recept. | Doctor | Nurse | Care coord. | Superv. | Billing |
|---|---|---|---|---|---|---|
| `patient.lookup`: find any patient; identity, contact, appointments, visit dates | ✔ | – | – | – | ✔ | ✔ |
| `appointments.manage` | ✔ | own patients | – | patients in their care | ✔ | – |
| `visits.manage`: register visits, run the queue | ✔ | own patients | own department | – | ✔ | – |

- **Lookup is not access to the record.** Without `clinical.view` *and* a relationship, the answer has no diagnosis, allergy, medicine, report, note or procedure name. The screen says "restricted".
- **`patient.lookup` with `patient.view_financial`** (billing) shows every patient's bills. A care coordinator has no lookup and sees the bills of patients in their care.
- **A registered visit gives the visit's doctor access.** Cancelling it takes that access away. Nobody gets access from a visit they registered themselves, or by raising a request for their own team.
- **Reports:** the patient sees released ones only, a doctor releases, and the database refuses every other change.
- **Read-only for the service, by database grants:** clinical entries, bills, doctors' profiles, report texts.
- **The website's public part** knows no patient. A UHID that does not exist gets the same answer as one that does.
- **Chat order:** danger signs first (typed messages and the reason for a visit), then a person if one owns the chat, then a guided step, then the assistant of the core.

## 4e. Sign-in with a user ID and a password (ADR-025)

For synthetic demos. Single sign-on replaces it completely, and production refuses to start with it.

- **Storage:** Argon2id (19 MiB, 2 passes), a salt per hash, in `user_passwords`. The hospital database role cannot read that table, and no endpoint returns a hash.
- **One answer** for an unknown ID, a wrong password, a deactivated account and the wrong door. The time is the same too.
- **Limit:** five wrong passwords lock an ID for 15 minutes, known or not. An attempt is recorded before the password is checked, so parallel guesses count. Somebody can lock another person's ID on purpose.
- **Session:** on the server, 30 minutes idle, 12 hours at most. Deactivation, ended access and a new password end it at once.
- **Staff page:** the token is in a cookie no script can read (`HttpOnly`, `SameSite=Strict`, `Secure` over HTTPS). The page keeps only the number of its cookie and sends it as `X-AskNone-Session`. A sign-in or change with a cookie must come from the same address (`Origin`). Each tab has its own session.
- **Administration screens:** Streamlit's server keeps the token. They refuse password sign-in unless started with `--server.address 127.0.0.1`: Streamlit otherwise listens on every network of the computer, and the demo password is public. API clients send it as a bearer token.
- **New employees:** inviting a new ID shows a generated first password once. Because the inviter has seen it, that ID works at that hospital only. An invitation never changes an existing password.
- **Lost password:** the operator runs `backend_db.py set-password --login <ID>`. The running service cannot replace a password (database trigger). People cannot change their own yet.
- **No proof of person:** patient access and platform administrators still cannot be approved after this sign-in (§4a).
- **Patients** use a phone number and a one-time code. The one-command hospital demo skips this for its synthetic patients (`patient/auth/demo`, ADR-026).

## 5. Endpoints

All under `/api/v1`; interactive reference at `/docs`. Bodies refuse unknown fields, so a submitted `hospital_id` is an error.

| Area | Paths |
|---|---|
| Sign-in | `auth/methods`, `auth/login` (user ID and password), `auth/sso`, `auth/sso/preview` (single sign-on), `auth/logout`, `me`, `me/hospital` (enter or switch) |
| Platform | `platform/auth/*`, `platform/me`, `platform/hospitals`, `.../{hospital}`, `.../status`, `.../first-admin`, `.../first-approver`, `.../configuration`, `platform/administrators` (`{id}/deactivate`, `request-reactivation`, `end-sessions`), `platform/administrator-requests` (`{id}/approve`, `reject`, `withdraw`), `platform/settings`, `platform/audit`, `platform/elevations` |
| Hospital administration | `hospital/employees` (add, `roles`, `placements`, `deactivate`, `reactivate`, `revoke-access`, `end-sessions`), `hospital/access-requests` (`{id}/approve`, `reject`, `withdraw`), `hospital/structure/{sites,departments,wards}`, `hospital/permissions`, `hospital/roles`, `hospital/audit`, `hospital/audit/export`, `hospital/elevations` |
| Configuration | `hospital/config/versions` (propose, approve, reject, activate) |
| Operations | `hospital/dashboard`, `hospital/insights`, `hospital/roster` |
| Patients | `patients` (list, register), `patients/{id}`, `clinical-history`, `requests`, `placement`, `care-team/{staff}`, `prescriptions`, `clinical-drafts` |
| Requests | `requests`, `requests/{id}`, `audit`, `accept`, `reply`, `return`, `resolve`, `reassign` |
| Patients and attendants | `h/{hospital}/patient/...`: the hospital in the path only says where to look the session up |

| Patient desk | `desk/hospital`, `desk/patients` (search, register, `{id}`), `desk/doctors`, `desk/availability`, `desk/slots`, `desk/appointments` (`{id}/move`, `cancel`, `no-show`), `desk/visits`, `desk/queue` (`{token}/status`), `desk/bills` (`{id}/file`), `desk/requests`, `desk/reports` (`{id}/file`, `release`), `desk/activity`, `desk/notifications` (`seen`) |
| Intelligence (ADR-027) | `intelligence/catalogue`, `overview`, `ask`, `reports` (`{id}`, `file`, `records`), `saved` (`{id}`, `run`); `platform/usage`. Contract: `INTELLIGENCE_REPORTING.md` §5 |
| Website, no sign-in | `h/{hospital}/site`, `doctors`, `slots`, `ask` |
| Signed-in patient, added | `h/{hospital}/patient/home`, `chat` (open, `{conversation}`), `appointments` (`{id}/move`, `cancel`), `followup-requests`, `reports/{id}/file` |

The screens of §4c use the administration endpoints, the pages of §4d the desk, website and patient ones.

## 6. Run it

The hospital demo needs one command, `scripts\hospital_demo.py` (`DEMO_RUNBOOK.md` Part A). The steps below are the manual way.

Needs PostgreSQL 15 or later (tested on 18.4). From the repo root:

```powershell
.venv\Scripts\python -m pip install -r requirements-backend.txt
# 1. Roles and database, once. Writes the three connection URLs (secrets) to a file outside the repo.
.venv\Scripts\python scripts\backend_db.py bootstrap --admin-url "postgresql://postgres:...@127.0.0.1:5432/postgres" --database asknone --env-file C:\secrets\asknone.env
# 2. Set ASKNONE_PG_OWNER_URL, ASKNONE_PG_APP_URL and ASKNONE_PG_CONTROL_URL from that file, then:
.venv\Scripts\python scripts\backend_db.py upgrade
.venv\Scripts\python scripts\backend_db.py create-platform-admin --login root@asknone.example --name "Root (demo)"
.venv\Scripts\python scripts\backend_db.py set-password --login root@asknone.example
# 3. Hospital A, Hospital B and the cloud demo as three hospitals of this one database (needs data\synthetic\sources)
$env:ASKNONE_SYNTHETIC_SOURCE_DIR = "$PWD\data\synthetic\sources"
.venv\Scripts\python scripts\backend_db.py load-demo --workdir C:\scratch\asknone-load
# 4. API and worker
.venv\Scripts\python -m uvicorn asknone_hospital.tenancy.api:from_env --factory --port 8800
.venv\Scripts\python scripts\tenant_worker.py --interval 60
# 5. Administration screens, http://localhost:8510
$env:ASKNONE_BACKEND_URL = "http://127.0.0.1:8800"
.venv\Scripts\python -m streamlit run admin_app.py --server.port 8510 --server.address 127.0.0.1 --server.headless true --theme.base light --theme.primaryColor "#0b4db5"
```

**See an approval succeed.** Password sign-in cannot approve. This starts everything on a temporary database, with a test identity provider on this computer:

```powershell
.venv\Scripts\python tests\browser\admin_server.py --workdir C:\scratch\asknone-admin
```

**With a real identity provider** (never tried with one):
- *API:* `ASKNONE_BACKEND_AUTH=oidc`, `ASKNONE_STAFF_OIDC_ISSUER`, `ASKNONE_STAFF_OIDC_CLIENT_ID`, `ASKNONE_STAFF_OIDC_PERSON_CLAIM`, optionally `ASKNONE_STAFF_OIDC_SUBJECT_CLAIM`.
- *Screens:* Streamlit's `[auth]` settings with `expose_tokens = "id"`, in a file outside the repo (`--secrets.files`).
- *Existing accounts:* `backend_db.py bind-identity --login <login> --subject <subject>`, once each. Only the operator can do this.

- Running `bootstrap` again gives the three roles new passwords. A second AskNone database on the same PostgreSQL server therefore changes the first one's.
- Patients' one-time codes are printed to the server console, as in the demo.
- After `load-demo`: `admin@<hospital id>.example` is the hospital's administrator, and every demo employee signs in as `<staff id>@<hospital id>.example`, for example `st-b31@hospital-b-advanced.example`. Give each account you want to use a password first: `backend_db.py set-password --login <login>`.

## 7. Migration and rollback

**Import an existing database** (one SQLite file becomes one new hospital):

```powershell
.venv\Scripts\python scripts\backend_db.py import-sqlite --db <file> --backups <folder> [--clock "<ASKNONE_SIMULATED_TIME>"]
```

1. Stop the app that writes to the file.
2. The command takes a checked backup, upgrades a **copy**, and imports that. The original is only read.
3. Every table is compared with the source, by row count and content hash. Any error cancels the import and removes the new hospital and the users created for it.
4. The hospital stays `ONBOARDING` until its first administrator is assigned and it is activated.

What changes on import:
- Sessions and codes are not copied, so everybody signs in again.
- Old roles become custom roles named "… (imported)", with the permissions they had.
- **Doctors:** the prototype let any doctor prescribe for, and review drafts of, any patient. Here a doctor needs a relationship. The import records one for patients whose drafts are waiting; for others use a placement or care team.

**Upgrade an existing backend database:** `pg_dump`, stop API and worker, `backend_db.py upgrade`, start again. Then invite an access approver per hospital, link accounts, and review the access marked `migration`.

**Roll back:**
- *Only Intelligence (0005):* `backend_db.py downgrade --revision 0004 --yes`, together with the older code. This deletes stored and saved reports and the `reports.*` permissions; a new role that somebody already has stays, without them. Tested down and up.
- *Only the password sign-in (0004):* `backend_db.py downgrade --revision 0003 --yes`, together with the older code. This deletes every password; people, roles and patients stay. Tested with data in both directions.
- *To the demo:* nothing to undo. It never stopped using its SQLite file. Work done in the backend after the import is not copied back.
- *Only access approval (0002):* `pg_dump` first, then `backend_db.py downgrade --revision 0001 --yes`, together with the older code. This deletes requests, approvals and provider links, and **opens the hole of §4a again**. Tested with data in both directions.
- *The schema:* `pg_dump` first, then `backend_db.py downgrade --revision base --yes`. This deletes **every** hospital in that database.
- *The code:* the changes to existing files are small and optional (per-hospital feed health and source folder). Without the new settings they do nothing.

## 8. Production blockers

1. **No real identity provider.** Single sign-on is built and tested against a test provider only. A hospital must supply its provider and a claim that identifies the human. Until then no patient access can be approved. One backend knows **one** provider for all hospitals and AskNone staff; one per hospital is not built.
2. **MFA is not enforced or checked.** It would come from the identity provider. The administration screens do not force a new password either: after an ended session, *Sign in again* may pass silently while the provider still has its own session (no `prompt=login` or `max_age` is set). Platform administrators, hospital administrators and approvers need it first.
3. **No real patient sign-in:** no SMS provider and no hospital identity source.
4. **No real hospital integration.** New hospitals start with every data source "unavailable".
5. **Not deployed or operated:** no TLS setup, managed secrets, tested `pg_dump` restore, point-in-time recovery, monitoring or alerting.
6. **No outside security review or penetration test,** and no legal review of shared storage, retention and deletion per hospital, or data residency.
7. **Load is untested.** Writes of one hospital run one after another, as in SQLite. That is safe, but it limits a busy hospital.
8. **No request rate limit** except per user ID at the sign-in and on patients' one-time codes. Trying one password on many IDs is not limited. The website's public endpoints (`site`, `slots`, `ask`) need one before they face the internet.
9. **Configuration approval** does not check that two accounts are two people (§4a).
10. **A provider account can be claimed early:** if another hospital has already linked a person's provider account to a wrong login, the invitation is refused and the operator has to sort it out. Nobody gains access through this.
11. **Test status is not a security review.** The rules above were tested by the people who wrote them.

| | Status |
|---|---|
| Approval rules, revocation, platform administrator lifecycle, screens, database guards | Implemented and tested, synthetic data |
| Single sign-on, verified person | Partial: works with the test provider; no real provider |
| Approving patient access with password sign-in | Unavailable on purpose |
| MFA, one provider per hospital, patient sign-in, periodic access review | Not built |

Known smaller gap: if an employee is deactivated in the same instant as they accept a request, the request can stay in their name. They cannot act on it; a supervisor can reassign it. The same goes for an employee whose place is approved but whose right to handle requests is not: the roster can still name them.

## 9. Tests

| File | Covers |
|---|---|
| `tests/test_tenancy_isolation.py` | Row-level security with the application bypassed, the application with row-level security bypassed, grants, pool reuse, concurrency |
| `tests/test_tenancy_rbac.py` | The security requirements through the HTTP API; each docstring has its number |
| `tests/test_tenancy_demo.py` | Hospital A, Hospital B and the hosted demo in one database with their scenarios; worker; migrations; import; configuration |
| `tests/test_patient_desk.py` | Patient desk, website, chat, demo seed, separation of the new tables, migration 0003 down and up |
| `tests/browser/hospital_demo_smoke.py` | The same in a real browser: the whole journey, roles, two hospitals, four screen sizes, every button |
| `tests/test_intelligence_*.py`, `tests/browser/intelligence_smoke.py` | Reports: `INTELLIGENCE_REPORTING.md` §7 |
| `tests/test_tenancy_parity.py` | 23 existing test modules, unchanged, on PostgreSQL. `NOT_APPLICABLE` lists what is left out, and why. A test that opens a SQLite store fails |

| # | Requirement | Test |
|---|---|---|
| 1 | A's employees cannot read B's records | `CrossTenant.test_reads_of_another_hospitals_objects` |
| 2 | Nor create, edit, delete or export | `CrossTenant.test_writes_to_another_hospitals_objects` |
| 3 | A changed id, header or parameter does not help | `CrossTenant.test_a_submitted_hospital_id_never_selects_the_hospital` |
| 4 | A's administrator cannot manage B | `CrossTenant.test_a_hospital_administrator_sees_and_manages_only_their_own_hospital` |
| 5 | Platform administrator creates and manages hospitals | `PlatformAdministration.test_onboarding_a_hospital_from_nothing_to_its_first_patient` |
| 6 | Platform administrator has no patient access | `PlatformAdministration.test_no_patient_record_without_an_elevation`, `test_elevation_is_explicit_approved_limited_revocable_and_audited` |
| 7 | Only the active membership counts | `Memberships.test_only_the_active_membership_counts`, `test_switching_while_requests_run_never_mixes_the_two` |
| 8 | Role changes count without code changes | `RolesAndPermissions.test_a_custom_role_and_every_change_to_it_count_from_the_next_request` |
| 9 | Nobody grants themselves permissions | `RolesAndPermissions.test_nobody_can_raise_their_own_permissions` |
| 10 | A deactivated employee loses access at once | `Memberships.test_a_deactivated_employee_loses_access_at_once` |
| 11 | Jobs cannot process another hospital's records | `test_tenancy_demo.Worker` (3 tests) |
| 12 | The database blocks access when the application is bypassed | `test_tenancy_isolation.RowLevelSecurity` (8 tests) |

**Access approval and administration (ADR-023)**

| Requirement | Test in `tests/test_tenancy_access.py` |
|---|---|
| Administrator invites another account they control | `Approval.test_1_…`, `test_1b_…` |
| Administrator approves their own request | `test_2_…`, `test_2b_…` |
| Second account gets patient access without approval | `test_3_…` (every kind of change, one after another) |
| Custom and changed roles, shift flag, places, teams | `test_4_…`, `test_4b_…`, `test_4c_…` |
| Revocation counts at once | `test_5_…`, `test_5b_…` |
| Direct API calls without the right | `test_6_…` |
| Approval across hospitals; taking over an account by an invitation | `test_7_…`, `test_7b_…`, `test_7c_…` |
| Approval and role change at the same moment | `test_8_…`, `test_8b_…` |
| Demo sign-in, missing or unsuitable claim, forged or reused tokens, elevation | `FailsClosed` |
| The database without the application; audit rows cannot change | `DatabaseRefuses` |
| Platform administrators, last one, two at once, first approver | `PlatformAdministrators`, `Operator` |

`tests/test_tenancy_admin_ui.py` drives the screens against the real API. `tests/test_tenancy_demo.py` checks migration 0001 → 0002 → 0001 → 0002 with data. `tests/browser/admin_workflows.py` runs every workflow of the screens, also at tablet and phone size. `tests/browser/admin_smoke.py` is a real-browser run with real single sign-on against the test provider: 15 of 15 checks on five fresh servers in a row on 29 Dec 2026.

Last full run, 30 Dec 2026: **2,061 tests, 0 failures, 0 skipped** (`TEST_REPORT.md`). Run of 29 Dec 2026, on PostgreSQL 18.4: **1,861 tests, 0 failures, 0 skipped** (1,203 existing, 97 for this backend, 561 parity), in 3 parallel parts on unchanged code, 13 minutes. The complete run before it had 3 failures, all in test code: a comparison that relied on row order (2) and an outdated entry in the parity exclusion list (1).

The tests start their own temporary PostgreSQL and never touch an installed service. They need its programs (`initdb`, `pg_ctl`; set `ASKNONE_PG_BIN` if they are not found). **Without them these tests are skipped, and isolation is then not proven: a release needs zero skips.** To run parts in parallel, use `ASKNONE_PARITY=<module>[:<class>],...`.
