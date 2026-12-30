# CLAUDE.md — AskNone Hospital Concierge

Project-wide instructions for every Claude Code session in this repo. Keep it short, under about 200 lines. Specifications belong in the documents listed in §9. **Update this file whenever a fundamental convention or the architecture changes.**

## 1. Product

AskNone is a patient and family **coordination** platform for multi-super-specialty hospitals. Its promise: **one patient-facing point of contact, no repeated storytelling, the right accountable person brought into the conversation with full context, and follow-through until the family confirms the issue is resolved.** It is not a clinical system. **It does not replace the hospital's HIS/EMR.** The hospital stays the source of truth for patient, clinical, appointment, billing and insurance data. AskNone owns the conversation, patient context, coordination workflow, issue ownership, SLAs and audit trail.

**Primary requirements** are the two PDFs in `references/`. They outrank every other document here:
- `Patient conversation pain points.pdf`: 10 pain points. The common thread is "a loop nobody closes". #1 is "nobody owns the problem".
- `AskNone patient journey flow (1).pdf`: 8 stages plus the 5-step loop-closure model.

| # | Journey stage (PDF) | Accountable person (PDF) |
|---|---|---|
| 1 | First contact and booking | Patient-relations executive |
| 2 | Pre-visit preparation | Department coordinator · insurance desk |
| 3 | OPD visit and diagnostics | OPD nurse · consulting doctor |
| 4 | Treatment plan and counselling | Financial counsellor · treating doctor |
| 5 | Admission and insurance approval | Insurance desk · admission desk |
| 6 | Inpatient stay | Ward nurse in-charge · treating doctor · billing |
| 7 | Discharge | Discharge coordinator · ward nurse |
| 8 | Recovery and long-term follow-up | Care navigator · specialist nurse |

**Loop closure (every stage):**
1. Trigger detected: red flag, dispute, low confidence, a delay past target, or a request for a person.
2. The right on-duty person is pulled in.
3. Full context is handed over: summary, transcript, records and a suggested next step.
4. The person resolves; the agent follows through and confirms with the family.
5. The loop is closed and logged. No reply in time escalates to the next person.

The PDF says "corrections train the agent". Implement that as reviewed changes to rules, prompts and eval sets, **never** as model training on patient data.

## 2. Read before you change anything

- Read `IMPLEMENTATION_STATUS.md` before claiming or planning work. It is the single record of what is implemented, simulated, planned or missing.
- Before an architectural or cross-module change, read `ARCHITECTURE.md`, `ARCHITECTURE_DECISIONS.md`, and the relevant section of `BACKEND_ARCHITECTURE_AND_IMPLEMENTATION_PLAN.md`.
- Before schema or API work, read `DATABASE_DESIGN.md` or `API_REFERENCE.md`. Before auth, data-access or LLM work, read `SECURITY_AND_PRIVACY.md` and `SAFETY_AND_SCOPE.md`.
- Read the code you are changing and its tests. When docs and code disagree, the code is the truth. Fix the docs in the same change.

## 3. Current state, in brief (detail lives in `IMPLEMENTATION_STATUS.md`)

There is **one Streamlit prototype process** (`app.py`, `ui/`) that calls the Python package `asknone_hospital/` directly. Streamlit is its only frontend; the hospital demo has its own pages in `web/` (ADR-024). It uses SQLite with deterministic keyword/regex NLU and English and Hindi templates; optional Claude wording/understanding through `llm_client.py`. **MIMIC is QUARANTINED** (ADR-015): the owner is not authorised to use it; `asknone_hospital/mimic` has a code-level lock (`QUARANTINED = True`) that no setting lifts, the scripts refuse to run, local files sit in `data/quarantine/` (`DATASET_GOVERNANCE.md`). **Synthetic hospital environment** (ADR-015, `SYNTHETIC_ENVIRONMENT.md`): `synthetic_env/` (dataset tooling, never imported by the app) runs pinned Synthea v4.0.0 and a seeded operational generator into a read-only per-hospital source; adapters `synthetic_ops` and `synthea_fhir_r4` (`ports/synthetic_source.py`, `ports/fhir_r4_mapping.py`) read it via `ASKNONE_SYNTHETIC_SOURCE_DB`; fictional `hospital-a-low-maturity` and `hospital-b-advanced` manifests; production refuses every synthetic adapter (`hospital_config.SYNTHETIC_ADAPTERS`). **Patient sign-in** (`asknone_hospital/auth/`, ADR-007, `PATIENT_AUTHENTICATION.md`): phone plus one-time code plus a server-side session, **demo mode only**. It uses 8 fabricated accounts on reserved fictional numbers (+1 202 555 0101 … 0108 → PT-1001 … PT-1008). No SMS is ever sent; codes go to the local operator only (server console; optional staff-side panel locked by `ASKNONE_DEMO_OPERATOR_KEY`). Patient screens reach data only through `PatientScope`. A signed-in patient sees their record at once; an attendant with `view_record` must first confirm the patient's member ID and date of birth in the chat (ADR-018, revised 22 Dec 2026). Family access needs a verified delegation. **Hospital manifest and data ports** (ADR-008, `PLATFORM_EVOLUTION_PLAN.md`):
- Everything hospital-specific (teams, contacts, routing and SLAs per handoff type, stage owners, escalation, thresholds, follow-up days, hospital info, the adapter per data domain) lives in `config/hospitals/<id>/manifest.json`, validated by `asknone_hospital/hospital_config` and read by core code as `store.hospital`, **never** from `constants.py`, whose old names are a read-only view of the demo manifest.
- Insurance and billing facts come through `asknone_hospital/ports`:
  - `prototype_record` (synthetic);
  - `unavailable`;
  - `staff_entered`;
  - `synthetic_ops`, `synthea_fhir_r4` (generated synthetic sources, ADR-015; production refuses them).
- A database is bound to one hospital id. `scripts/release_gate.py` checks a manifest.
- Production refuses an unapproved manifest or synthetic adapters.

**Staff sign-in** (ADR-009, `asknone_hospital/staff/`): `ASKNONE_STAFF_AUTH` off|demo|oidc.
- demo: a fabricated "(demo)" directory, one-time codes to the operator console; refused in production.
- oidc: built and tested, no hospital provider configured. `st.login` plus Authlib validate the token; AskNone's own policy (`staff/oidc.py`) adds the exact issuer, its `client_id` in `aud`, and a login at most 5 minutes old. (issuer, subject) is bound in the directory to exactly one account; claims never grant roles. One provider login opens one hashed session (30 min idle, 12 h absolute). Never falls back to demo. Secrets live in `[auth]` via `--secrets.files`, outside the repo.
- Surfaces: `ASKNONE_APP_SURFACE` all (local only) | patient (production: staff auth off) | staff (production: oidc required).
- Every staff read and action goes through `StaffScope` (role permissions in code, team scope, owner = authenticated `staff_id`); staff UI must not call Store acting methods (static test). Production config approvals must come from `oidc:<ASKNONE_STAFF_OIDC_ISSUER>`.
- Pinned: Streamlit 1.54.0, Authlib 1.9.11 (vetted; OIDC refuses older versions). **Configuration registry** (ADR-010): `ASKNONE_CONFIG_SOURCE=file|registry`; production runs only a version approved by a second authenticated person and bound to its content hash. Data ports cover insurance, billing, visit, diagnostics, inpatient and discharge (ADR-011). **Roster** (ADR-012) assigns on-duty people. **Metrics** (ADR-013) never read message text or audit details. ADR-014: FastAPI/PostgreSQL is the target, built only when a trigger is real.

**Coordination clock** (ADR-016, `asknone_hospital/clock.py`): `store.now()` drives freshness, SLAs, escalation, roster and scheduling. It is real time unless `ASKNONE_SIMULATED_TIME="<start>@<real anchor>"` sets an advancing simulation for synthetic demos. A simulation is refused in production and on the demo DB, and a database keeps one timeline. Sessions, codes and OIDC always use the real clock. Never re-stamp data to look fresh.

**Insights** (ADR-017, `INSIGHTS_DASHBOARD.md`): `asknone_hospital/insights.py` aggregates request rows plus lifecycle audit events (never text columns or `details`) for supervisors and auditors through `StaffScope.insights` / `ask_insights` (`ops.view`); "Ask your data" routes to fixed topics, computes the figures in code, and shows Claude's wording only if every number is grounded (no causes, no satisfaction claims). Family confirmation is never called satisfaction.

**Hosted demo** (ADR-019, 020, 021, `DEPLOYMENT.md`): `ASKNONE_PUBLIC_DEMO=1` runs `hospital-cloud-demo` on 20 Synthea-backed patients (`synthetic_env/cohort.json`, curated by `curate.py` into the read-only source; histories are staff-only through `StaffScope.clinical_record`, never the chat or Claude; the file is not in Git, the image or the package; **it goes to a rented server only after the owner confirms**; upload only what `scripts/pack_demo.py` packs; free hosting only) behind Caddy and a cookie gate (`scripts/demo_gate.py`); `public_demo.py` guards start-up, keeps the clock in the database and resets from a baseline; `demo_control.py` runs scenarios through the real services, operator accounts only. Past the gate everybody lands on the AskNone front page (`?view=app` reopens the operator's panel); `scripts/demo_loading_page.py` brands Streamlit's loading page in the image. Built and tested locally, also through a temporary Cloudflare Quick Tunnel (`DEPLOYMENT.md` §7); **not deployed**.

**Multi-tenant backend** (ADR-022, `MULTI_TENANCY.md`; local only, synthetic only, refuses production): `asknone_hospital/tenancy/` runs the same core for many hospitals on one PostgreSQL database. `PgStore` inherits `Store`; `sql.py` scopes every statement to one hospital and refuses SQL it does not know; row-level security enforces it again. Users have memberships; roles are rows, permissions a catalogue; `TenantStaffScope` adds relationship and field-level rules. **Access approval (ADR-023):** patient permissions (`permissions.sensitive`) do nothing until another verified person approves them; requester, approver and recipient must be three people proved by a claim in a validated ID token, so the demo sign-in can never approve. **Staff sign-in there (ADR-025, §4e):** user ID and password (`passwords.py`, Argon2id), demo only; the public demo password is written in `DEMO_RUNBOOK.md` only, everything else holds hashes. The one-command demo opens its synthetic patients in the chat without a code (ADR-026; `--patient-codes` turns codes on). Keep that one check in `TenantStaffAuth.authenticate`; never add another way to grant. Platform administrators have no database privilege on patient data (one record only through a hospital-approved elevation); adding one needs a second one. FastAPI in `tenancy/api.py`, jobs in `scripts/tenant_worker.py`, screens in `admin_app.py` (an HTTP client of the API without database access; never import it from `app.py`). The hospital always comes from the session, never from a request. The Streamlit demo stays on SQLite. **Patient desk and hospital website (ADR-024, §4d there):** `web/` is static HTML/CSS/JS without a build, served by the API; it decides nothing, puts data on the page as text only, and names no hospital (static tests). `desk.py` (staff), `patient_site.py` (chat), `bookings.py` (the one place that books). `patient.lookup` finds a patient but never opens clinical details; clinical entries, bills and report texts are read-only for the service. Fixtures: `config/hospitals/{maa-ent-hospitals,sunrise-ent-clinic}`; presenting: `DEMO_RUNBOOK.md` Part A.

**AskNone Intelligence (ADR-027, `INTELLIGENCE_REPORTING.md`):** `tenancy/intelligence/` answers every report, dashboard and question from one metric registry. A figure exists in `metrics.py` or nowhere: never put SQL, a formula or a limit elsewhere, and never let the model choose either. A changed metric needs a hand-calculated test, a new `VERSION` and `scripts/metric_catalog.py` (writes `REPORT_METRIC_CATALOG.md` and `REPORT_PERMISSION_MATRIX.md`; a test compares). Requests are replayed from audit events: keep `staff_id` and `due_at` in the `handoff.*` details.

1949 `unittest` tests exist (577 of them are existing tests repeated on PostgreSQL).

**It does not have:**
- the draft v1 HTTP contract (the multi-tenant backend has its own, smaller API);
- a real identity provider or enforced MFA on the multi-tenant backend (single sign-on is tested with the test provider only);
- production patient sign-in (no SMS provider and no hospital identity source exist; production refuses demo settings and fails closed);
- a configured hospital identity provider (OIDC staff sign-in is built, but the issuer, client, subject claim and account bindings are hospital decisions; until they exist the production staff surface refuses to serve);
- a durable job queue (`scripts/worker.py` runs the jobs on a timer; page renders still run SLA escalation too);
- any real hospital integration (system events are simulated);
- a production-ready LLM layer (Claude is optional, off by default, `anthropic` is pinned, request shapes are tested against the real SDK over a mock transport; `scripts/llm_smoke.py` passed 7/7 against the live API on 12 and 17 Dec 2026, with synthetic text only; the administrator demo runs with Claude on, see `discovery/ASKNONE_DEMO_SCRIPT.md`).

The production backend in `BACKEND_ARCHITECTURE_AND_IMPLEMENTATION_PLAN.md` is a **proposal**. Built from it so far: FastAPI and PostgreSQL with row-level security (ADR-022). Not built: the job queue, SSE, real adapters.

## 4. Non-negotiable boundaries

1. **The LLM is never the authority.** Python code enforces identity, permissions, data access, urgency, ownership and state transitions. The model is advisory: it may add an escalation, never remove one, and cannot invent actions outside a fixed action policy. Validate model output before storing or showing it. Keep a deterministic fallback for timeouts, refusals and invalid output.
2. **Never** diagnose, triage, interpret results, prescribe or change medication, recommend or reject treatment, take or record clinical consent, decide insurance coverage or eligibility, or change, waive or negotiate charges. Route these to people.
3. **Emergency first.** Danger signs get the emergency instruction immediately, **even while a human owns the conversation**. It is sent as a `system` message. Safety must be layered. The current keyword list is not clinically validated and is not enough on its own.
4. **Only doctor-approved clinical content reaches families.** AI drafts stay hidden until a doctor approves them.
5. **Provenance on every fact:** source plus verification status. An LLM inference is never stored as a verified fact. Patient memory holds administrative facts only. A lower-trust source never overwrites a higher-trust one.
6. **Isolation.** A conversation is never used for another patient. Always reload the patient from storage. An unverified requester sees no record data and cannot write memory. Patient identity comes only from the server-side session (`PatientScope`), never from the browser, a URL, a typed name or a model. Patient-facing UI must not call `Store` directly (static test). Never put demo OTP codes on a patient screen or in logs, except the demo console line. Production adds hospital (tenant) isolation.
7. **Missing data is stated as missing** and routed to a person. Never invent waits, bills, rules or updates, and never claim an action happened when it has not.
8. **HIS/EMR:** connect only through hospital-approved APIs, interface engines or standards (FHIR, HL7 v2, vendor APIs). **Never write to undocumented hospital tables.** Start read-only. Writes need hospital approval, idempotency and an audit trail.
9. **MIMIC is quarantined (ADR-015): do not access, import, process or display it, and never lift the lock without a recorded governance decision.** SPARCS and NidaanKosha-100k must not be downloaded or processed until their terms are verified (`DATASET_GOVERNANCE.md`). Synthetic data stays labelled synthetic. Historically: **MIMIC data never reaches an LLM.** Modules that can call Claude must not import `asknone_hospital.mimic`. MIMIC records are historical and internal: never show them to patients or families, and never present them as current status. The raw files and the imported DB stay out of git and Docker (`DATASETS.md`).
10. **No identifiable patient data goes to Anthropic or any other external provider** without an approved arrangement (`SECURITY_AND_PRIVACY.md`). Use synthetic data and authorised sandboxes only.
11. **Never do these without explicit approval:** access real patient records, connect to hospital production systems, deploy to production, change live databases, invent hospital policy or clinical instructions, or make legal or clinical approval decisions. Never claim compliance, certification or clinical validation without evidence.

## 5. Human handoff invariants (protected by tests; must never regress)

- Creating, routing or approving something **never** changes ownership. **Only a staff accept** pauses the AI. (Pausing on creation was a real bug: it silenced families before anyone accepted.)
- Accept is atomic: exactly one concurrent accept wins. Only the owner can reply, return or resolve. The AI cannot post while a human owns the conversation.
- Return-to-AI keeps the issue **open and owned**. Resolve asks the family to confirm: "no" reopens, "yes" closes. **Accepting is not resolving. Approving is not taking over.**
- Open issues of the same type in the same conversation are de-duplicated. Overdue issues escalate. Every transition is audited.
- Staff always receive the full transcript plus a deterministic summary. An AI summary may only sit beside these, labelled as a draft.
- Production ownership must be safe across processes. Use database conditional updates or row locks plus version checks, never in-process locks.

## 6. Engineering rules

**Decisions**
- **Challenge earlier decisions,** including the backend plan and this file. For each major choice: state the real requirement, compare alternatives, choose, justify, and record an ADR in `ARCHITECTURE_DECISIONS.md`. If a decision proves wrong, revise it openly.
- **Choose the simplest reliable option.** No microservices, extra infrastructure or fashionable components without a concrete requirement.
- Make routine technical decisions yourself. Ask only for what only the hospital or founder can provide: policies, SLAs, escalation matrix, HIS interface details, legal or clinical sign-off. When blocked, name the exact missing dependency and build everything else.

**Preserving behaviour and data**
- **Keep the prototype working.** It is the behavioural reference until the new backend reaches tested parity. Port its tested rules (memory validators, source ranking, state-machine invariants, handoff profiles, safety floor) rather than discarding them. Use compatibility layers or feature flags during migration.
- **Never fabricate status.** Nothing is called implemented, tested, integrated or compliant unless it is in code and was actually exercised. Report real test output, failures included. Update `IMPLEMENTATION_STATUS.md` when status changes.

**Database and migrations**
- Every schema change is a versioned, reversible migration (Alembic, `backend_migrations/`). A new column in the SQLite `Store` needs one too: the parity tests and the import fail without it. New core SQL must pass `tenancy/sql.py`. Never edit a migration that has already been applied.
- Back up before migrating, and never run destructive operations on `data/asknone_demo.db`.

**API contracts**
- `API_REFERENCE.md` is the contract with the separately developed frontend. Change it in the same commit as the code. Breaking changes need a new version or a deprecation path.

**Security**
- Secrets only come from environment variables or a secret manager, never from the repo.
- Keep dev, test, staging and production configuration separate.
- Audit sensitive reads as well as writes.
- Treat patient text as untrusted data, never as instructions.

**Anthropic API**
- Verify model IDs, structured-output, thinking/effort and data-residency details against current official documentation. Do not rely on memory or the plan's snapshot.

**Tests**
- Run the full suite after every change. Add tests for each new behaviour: isolation, auth, concurrency, LLM failure modes, jobs and SLAs, integration failures, emergency routing, and the 8-stage journey. Use synthetic data and mocks where no live system exists.

## 7. Commands (Windows PowerShell, from the repo root; `.venv` is Python 3.13.7)

```powershell
.\run_demo.bat                                            # create .venv, install requirements, start the app
.venv\Scripts\python -m streamlit run app.py              # http://localhost:8501  (health: /_stcore/health)
.venv\Scripts\python -m unittest discover -s tests -v     # full suite: 1949 tests, ~8-20 min in 3 parallel parts, longer in one process, no network (localhost only for the OIDC round-trip test)
.venv\Scripts\python scripts\worker.py --once                # one scheduler tick (SLA, follow-ups, bill check) on ASKNONE_DB_PATH
.venv\Scripts\python scripts\ops_report.py                  # outcome metrics as JSON (no patient text)
# MIMIC import/validate scripts are QUARANTINED (ADR-015): they refuse to run
.venv\Scripts\python scripts\build_synthetic_env.py all       # synthetic env: fetch Synthea jar, generate, build sources, validate, scenarios (Java 17+)
.venv\Scripts\python scripts\build_synthetic_env.py prepare-db --hospital hospital-b-advanced --db "$PWD\scratch_b.db"   # app on a synthetic hospital, on simulation time (prints ASKNONE_SIMULATED_TIME; --clock real to opt out); add --workload-days 28 for Insights history
.venv\Scripts\python scripts\build_synthetic_env.py build --hospital hospital-cloud-demo   # the hosted demo's patient dataset (then: validate)
.venv\Scripts\python scripts\llm_smoke.py                 # LIVE Claude check, synthetic text, needs credentials
.venv\Scripts\python -m compileall -q asknone_hospital app.py tests
.venv\Scripts\python scripts\release_gate.py [--manifest <path>] [--target production]   # manifest + adapter contracts + conformance
$env:ASKNONE_DB_PATH = "$PWD\scratch.db"                  # ALWAYS set before a manual run
```

- **Opening the default DB migrates `data/asknone_demo.db` in place.** Tests use temporary DBs (`tests/helpers.py`). Manual runs must set `ASKNONE_DB_PATH`.
- Synthetic-hospital browser checks: `.venv\Scripts\python tests\browser\oidc_server.py --app all:8765 --app staff:8767 --workdir <dir> --hospital <id> [--sim-start <ISO>]`, then `py -3.10 tests\browser\synthetic_hospital_smoke.py <id> http://localhost:8765 http://localhost:8767 <dir> <shots outside the repo> main|shift|night`. Use a fresh workdir per part; shift needs `--sim-start` 14:57 (B) or 19:57 (A) IST, night 23:25 IST. `py -3.10 tests\browser\cross_hospital_smoke.py <dir>` starts its own apps. `py -3.10 tests\browser\floating_chat_live_smoke.py http://localhost:8765 http://localhost:8767 <dir> <shots>` (same harness, either hospital) checks live updates in the never-expanded family chat at 1400 and 430 px. Insights: run the app on a `prepare-db --workload-days 28` database with `ASKNONE_STAFF_AUTH=demo` and `ASKNONE_DEV_OTP_OUTBOX=<file>`, then `py -3.10 tests\browser\insights_smoke.py <url> <outbox> <shots> <supervisor id> <coordinator id>` (13 checks; A: ST-A14 ST-A01, B: ST-B31 ST-B01).
- Optional browser checks (Playwright is not a dependency; `py -3.10` has it): `.venv\Scripts\python tests\browser\oidc_server.py --app all:8765 --app staff:8767 --workdir <scratch dir outside the repo>` starts the localhost test identity provider plus the app, with per-run secrets. Then run `py -3.10 tests\browser\staff_oidc_smoke.py http://localhost:8765 http://localhost:8767 <workdir> <outdir>` (9 checks). Use a fresh workdir per script, because their patient requests would merge. `browser_smoke.py` and `live_update_smoke.py` take `<url> <outdir> <workdir>\otp.jsonl`. `patient_auth_smoke.py` (demo staff panel, default demo settings) passed 12/12 on 16 Dec 2026; since the llm-layer branch it stops at step 7 (needs updating).
- Hosted demo locally: `DEPLOYMENT.md` §6, then `py -3.10 tests\browser\public_demo_smoke.py <https url> <passwords.json> <shots> scenario|guest|layout|patients|stories|gate|emergency` (WebKit; emergency last, it resets).
- Demo sign-in: type a demo number (+1 202 555 0101 … 0108). The code is printed to the server console. The staff-side "🔑 Demo sign-in codes (operator)" panel shows it only when `ASKNONE_DEMO_OPERATOR_KEY` is set and typed in. The browser check needs the same key in its environment.
- Demo staff sign-in: pick a demo staff account (e.g. ST-012 Harish Bhatt (demo), supervisor); the code is printed to the server console as `[AskNone DEMO STAFF CODE]`. Tests mint sessions with `tests/auth_helpers.mint_staff_token`.
- Hospital demo, one command (needs PostgreSQL 15+ installed; own private server, data outside the repo): `.venv\Scripts\python scripts\hospital_demo.py --at 10:05`. Browser checks: start it with `--code-file <codes>`, then `py -3.10 tests\browser\hospital_demo_smoke.py http://127.0.0.1:8800 <codes> <shots> [parts]`; use a new start and code file per group, and never sign in the same patient from two parts at once. `password_login_smoke.py <url> <admin url> <shots>` checks both sign-in pages for every account; `intelligence_smoke.py <url> <shots> [parts]` the reports.
- Multi-tenant backend (needs PostgreSQL 15+; `MULTI_TENANCY.md` §6): `pip install -r requirements-backend.txt`; `scripts\backend_db.py bootstrap | upgrade | create-platform-admin | bind-identity | set-password | import-sqlite | load-demo`; `python -m uvicorn asknone_hospital.tenancy.api:from_env --factory --port 8800`; `scripts\tenant_worker.py --once`; `python -m streamlit run admin_app.py --server.port 8510 --server.address 127.0.0.1 --server.headless true --theme.base light --theme.primaryColor "#0b4db5"`.
- Administration in a real browser: `.venv\Scripts\python tests\browser\admin_server.py --workdir <scratch dir outside the repo>` (temporary database, API, screens, test identity provider), then `py -3.10 tests\browser\admin_smoke.py http://localhost:8510 <workdir> <shots>` (15 checks), and on a fresh server `admin_workflows.py http://localhost:8510 <shots> platform hospital` (42 checks; `ASKNONE_ADMIN_SIZE=tablet|mobile`). Never wrap a browser check in a short `timeout`: the killed browser reports "Target crashed".
- Tests may never open `data/asknone_demo.db`: `tests/__init__.py` refuses it.
- Its tests start a private temporary PostgreSQL and are **skipped without its programs** (`ASKNONE_PG_BIN`): zero skips are needed to claim isolation. `ASKNONE_PARITY=<module>[:<class>],...` runs part of the parity suite.

## 8. Prototype conventions (until superseded; record any change in `DATABASE_DESIGN.md`)

- ID formats: patients `PT-1001`, conversations `CONV-…`, handoffs `HN-…`.
- Handoff statuses: `PENDING`, `HUMAN_ACTIVE`, `RETURNED_TO_AI`, `RESOLVED`, plus `CLOSED_LEGACY` for migrated rows only.
- Conversation `owner_mode` is `AI` or `HUMAN`.
- Message senders: `patient`, `assistant`, `human`, `system`.
- All synthetic people are labelled "(demo)" or "(synthetic)". Keep that labelling.
- Auth tables: `otp_challenges`, `auth_sessions`, `patient_delegations` (codes, phone numbers and tokens are stored only as HMACs or hashes). Demo phone numbers stay in the fictional 555-01XX range; never map an account to a MIMIC ID.

## 9. Documentation map

| Document | Holds |
|---|---|
| `IMPLEMENTATION_STATUS.md` | What is implemented, simulated, planned or missing. Known gaps. Test baseline. |
| `PLATFORM_EVOLUTION_PLAN.md` | How the architecture plan PDF (`AskNone_Architecture_Plan_Complete.pdf`) is being brought into this code: done, next, deferred |
| `config/hospitals/README.md` | Hospital manifests: what they hold, how to onboard a hospital, what they cannot change |
| `ARCHITECTURE.md` | Prototype architecture: pipeline, handoff state machine, memory model |
| `ARCHITECTURE_DECISIONS.md` | ADRs: accepted decisions and open proposals (ADR-009 staff auth, 010 config registry, 011 data domains, 012 roster, 013 metrics/worker, 014 backend timing, 015 synthetic environment + MIMIC quarantine, 016 coordination clock and simulation time, 017 insights dashboard, 018 member ID check in the chat, 019 hosted demo, 020 its free hosting, 021 its Synthea-backed patients, 022 multi-tenant backend, 023 access approval and administration screens, 024 patient desk and hospital website, 025 user ID and password sign-in, 026 demo chat without a code, 027 AskNone Intelligence) |
| `MULTI_TENANCY.md` | Multi-tenant backend: design, role matrix, access approval, administration screens, endpoints, run, import and rollback, production blockers, tests |
| `INTELLIGENCE_REPORTING.md`, `REPORT_METRIC_CATALOG.md`, `REPORT_PERMISSION_MATRIX.md` | Reports: design, HTTP, limits; every metric; which role sees what (the last two are generated) |
| `DEPLOYMENT.md`, `DEPLOYMENT_READINESS.md`, `DEMO_RUNBOOK.md`, `DEMO_DATA_PROVENANCE.md` | Presenting (Part A: MAA ENT on a laptop, Part B: iPad). Hosted synthetic demo: install and operate, tested or not, data origin and licence |
| `DATABASE_DESIGN.md` | Current SQLite schema and the planned production schema direction |
| `API_REFERENCE.md` | Current in-process interface, and the **draft v1** HTTP contract: behaviour, ownership state machine, SSE, auth matrix (not implemented) |
| `openapi/asknone-api-v1.yaml` | Draft v1 wire shapes (OpenAPI 3.1). Check with `openapi/check_contract.py` |
| `DATASETS.md`, `DATASET_GOVERNANCE.md` | Source inventory; provenance, terms, quarantine (MIMIC), unconfirmed sources (SPARCS, NidaanKosha-100k) |
| `SYNTHETIC_ENVIRONMENT.md` | Synthetic hospital environment: architecture, mappings, hospitals A/B, scenarios, workload history, how to run, implementation report |
| `INSIGHTS_DASHBOARD.md` | Insights page and Ask your data: metric definitions, data sources, filters, permissions, AI boundaries, demo, limitations |
| `DATA_DICTIONARY.md`, `MIMIC_IMPORT_GUIDE.md` | MIMIC-IV Demo history (quarantined) |
| `SECURITY_AND_PRIVACY.md` | Current controls, gaps, production requirements, LLM data gate |
| `PATIENT_AUTHENTICATION.md` | Patient sign-in: demo mode, OTP rules, sessions, delegations, `PatientScope`, configuration, known limits |
| `SAFETY_AND_SCOPE.md` | Clinical and financial safety boundaries and routing behaviour |
| `BACKEND_ARCHITECTURE_AND_IMPLEMENTATION_PLAN.md` | Full production proposal, hospital discovery checklist (§P), legal research (§K.10, re-verify) |
| `PATIENT_JOURNEY.md`, `REQUIREMENTS_TRACEABILITY.md` | Journey and requirement mapping for the prototype |
| `discovery/` | Hospital discovery package (16 Dec 2026): strategy, interview guide, assumptions register for the A/B manifests, design-partner criteria, pilot proposal, demo script, outreach templates. Preparation only, nothing validated by a hospital |
| `TEST_REPORT.md`, `LIMITATIONS.md`, `MODEL_SELECTION.md`, `DEMO_SCRIPT.md`, `README.md` | Prototype reports and guides. They describe the prototype only. |
