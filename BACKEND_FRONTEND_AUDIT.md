# AskNone: backend, git push and frontend–backend integration audit

**Date:** 18 Dec 2026 · **Branch:** `feat/synthetic-hospital-env` @ `bd961ce` plus uncommitted Insights work
**Type:** inspection only. No application code, test, config or database was changed. Nothing was committed, pushed, merged,
rebased or deployed. No paid Claude call was made. MIMIC was not touched. `data/asknone_demo.db` was not modified (MD5
`d8c50bdfb5dc1059fd5179cd02292ec9` before and after).

**Evidence labels used throughout**

| Label | Meaning |
|---|---|
| **[RE-VERIFIED]** | Run or traced during this audit (code read, test suite run, probe scripts on throwaway databases) |
| **[REPORTED]** | Claimed by an earlier session's records (`IMPLEMENTATION_STATUS.md`, `TEST_REPORT.md`); not re-run here |
| **[NOT VERIFIED]** | No evidence that it has been exercised |
| **[SHAPE-ONLY]** | LLM request shape checked against the real `anthropic` SDK over a mock HTTP transport. This is **not** a provider integration test |

---

## 1. Executive summary

AskNone is an **integrated full-stack application in one process**. It does **not** have a separate backend service. A single
Streamlit server (`app.py` + `ui/`) imports the Python package `asknone_hospital/` and calls it **in process**, as ordinary
function calls. All state is kept in **one SQLite file per hospital**. There is **no REST/HTTP API**: `API_REFERENCE.md` §v1
and `openapi/asknone-api-v1.yaml` are a draft contract. **There is no FastAPI, Flask or uvicorn** in the code or in
`requirements.txt`. The only other process is an optional CLI worker (`scripts/worker.py`). It opens the same SQLite file.

The frontend **is genuinely connected** to the backend business logic. Every major patient and staff workflow was traced from a
UI widget, through `PatientScope` / `StaffScope`, to `Store` SQL and back. These flows were driven end to end on a
throwaway database during this audit: sign-in session → message → agent → request created → staff accept → staff reply visible
to the family → AI silent while a person owns the chat → resolve → family "yes" closes the loop. Insights permissions are
enforced inside `StaffScope`, not only by hiding the navigation entry.

What it is **not**: a deployed system, an API backend, or a production platform. Patient sign-in, staff demo sign-in, the
synthetic data adapters and the demo hospital are **demo-only by design**, and production configuration refuses them. Staff OIDC
and the configuration registry are built and tested, but they are **blocked by hospital dependencies**: an identity provider,
real approvers, HIS interfaces, an SMS provider, policies and SLAs.

**Git:** `feat/synthetic-hospital-env` **is pushed**. Local and `origin` are identical at `bd961ce`, with 0 commits ahead or
behind (checked against the live remote with `git ls-remote`). That includes the three demo commits and all earlier
platform-hardening and synthetic-environment commits. **The Insights dashboard is not committed and so not pushed.** That is 7
untracked files plus 15 modified tracked files. `origin/main` still holds only the initial commit: 45 commits sit on the
feature branch and have not been merged.

**Most important findings** (detail in §6, §10 and §13):
1. Insights *Ask your data*: a question that **names a team gets hospital-wide figures**. The team is detected but never applied
   as a filter, and the answer does not say the figures are hospital-wide. Confirmed by probe.
2. The grounding check accepts **numbers written as words** ("forty-five") and **mismatched pairings** ("Billing breached 12 of
   7"). It only checks that each digit-number appears somewhere in the bundle. Confirmed by probe.
3. The Operations page (ADR-013) and the Insights page (ADR-017) **define "the same" metrics differently**: time to accept, SLA
   breach rate and reopen rate. They can show different numbers side by side.
4. The staff-side "no direct Store calls" guarantee is narrower than documented. The test cited in `staff/scope.py`
   (`tests/test_staff_scope_static.py`) **does not exist**. The real check is a regex denylist over `app.py` only. Two demo-only
   exceptions call `Store` directly.
5. The **Audit & boundaries page still says "no background scheduler"**, but `scripts/worker.py` (ADR-013) exists.
6. Live Claude for Insights has **not** been run. Its two call sites are [SHAPE-ONLY].

---

## 2. Git push and deployment status

### 2.1 Remote and branches [RE-VERIFIED]

| Item | Finding |
|---|---|
| Remote | `origin` → `https://github.com/SmaranReddy/Asknone-Hospital-Concierge.git` (HTTPS; no credentials embedded in the URL) |
| Current branch | `feat/synthetic-hospital-env`, upstream `origin/feat/synthetic-hospital-env` |
| Local vs remote | Both at `bd961ce`. `git ls-remote` (live, read-only) confirms the remote head is `bd961ce96cdc…`. **0 ahead, 0 behind** |
| Remote heads | `main` (e5da889, initial commit), `feat/synthetic-hospital-env`, `integration/asknone-prototype`, `feat/phase-1-api-contract`, `feat/mimic-dataset-integration`, `aahil/ui-ai-booking` |
| Local-only branches | `feat/platform-hardening`, `feat/platform-manifest-ports`, `feat/patient-otp-auth`, `feat/mimic-data-validation`, `docs/asknone-project-baseline`. **All are ancestors of `origin/feat/synthetic-hospital-env`**, so their commits are on the remote even though the branch names are not |
| `origin/main` | Initial commit only. `feat/synthetic-hospital-env` is **45 commits ahead of main and not merged** |
| `aahil/ui-ai-booking` | A teammate's remote branch ("…demo mode and hosting setup"). It is an ancestor of HEAD, so already merged into this line. Among the files it changed, the only deployment-related one is `.streamlit/config.toml`, plus localhost run instructions in the README. It added no Dockerfile or platform config |

### 2.2 The questions asked

| # | Question | Answer |
|---|---|---|
| 1 | Is `feat/synthetic-hospital-env` pushed? | **Yes**, identical to the remote at `bd961ce` |
| 2 | Are the three demo commits on the remote? | **Yes**: `7bedb7a`, `1dcad79`, `54d44fb` (and `bd961ce` after them) |
| 3 | Are the earlier platform-hardening and synthetic-environment commits on the remote? | **Yes**: `cf5a217`…`3d8fbeb` (registry, ports, roster, metrics, OIDC), `49e257d`…`a17fd07` (quarantine, synthetic env, clock), all ancestors of the remote head |
| 4 | Any unpushed commits? | **None.** But the **Insights work is uncommitted**: untracked `INSIGHTS_DASHBOARD.md`, `asknone_hospital/insights.py`, `asknone_hospital/insights_ask.py`, `synthetic_env/workload.py`, `tests/browser/insights_smoke.py`, `tests/test_insights.py`, `ui/insights_dashboard.py`; modified `app.py`, `staff/scope.py`, `storage.py`, `ui/theme.py`, `scripts/build_synthetic_env.py`, `scripts/llm_smoke.py`, 3 test files and 6 docs. **The remote is therefore not the build that was last tested** |
| 5 | Deployment configuration? | A `Dockerfile` (one Streamlit process, SQLite on a `/data` volume, `ASKNONE_DEMO=1`, LLM off) and `.dockerignore`. README: "Docker (not yet built and tested on the dev machine)". No CI workflows, compose, Kubernetes, Terraform, Procfile, `render.yaml`, `fly.toml` or app-platform config. No hosted URL anywhere in the repo |
| 6 | Is a backend running as an independently deployed service? | **No evidence of any.** There is no separate backend to deploy. Whether someone runs the Docker image somewhere cannot be proven from the repo alone, but nothing in it points to that |

### 2.3 Status by layer

| Layer | Status |
|---|---|
| Committed locally | Everything except the Insights increment |
| Pushed to the Git remote | Everything committed (feature branch only; not merged to `main`) |
| Deployed and running | Nothing known. Local runs only (`run_demo.bat`, `streamlit run app.py`) |
| Not implemented | HTTP API, separate backend service, FastAPI/PostgreSQL, CI/CD, hosted environment |

---

## 3. Current architecture

### 3.1 Diagram (as built)

```
 Browser (patient)            Browser (staff / supervisor)                 Operator console / cron
       │  WebSocket                    │  WebSocket                                  │
       ▼                               ▼                                             ▼
┌────────────────────────── ONE Streamlit server process (app.py) ─────────────┐  ┌──────────────────────┐
│ ui/ (presentation)                                                           │  │ scripts/worker.py    │
│  patient_login · landing · concierge          staff_login · console (app.py) │  │  (separate OS process│
│  visitor_widget                               roster_admin · config_admin    │  │   optional, timer)   │
│                                               ops_dashboard · insights_dash. │  │ scripts/ops_report.py│
│        │ PatientScope (session token)              │ StaffScope (session)    │  │ scripts/release_gate │
│        ▼                                           ▼                         │  └─────────┬────────────┘
│ asknone_hospital/ (in-process Python calls, no HTTP)                         │            │
│  auth/ (OTP, sessions, delegations)   staff/ (directory, demo codes, OIDC)   │            │
│  agent.py ─ nlu · replies · memory · scheduling · demo · tariff · visitor    │            │
│     │  ports/ (insurance, billing, visit, diagnostics, inpatient, discharge) │            │
│     │     └─ prototype_record | unavailable | staff_entered | synthetic_*   ─┼──► read-only synthetic
│     │                                                                        │    source DB (ADR-015)
│  workflow.py (events, follow-ups, bill check) · roster.py · clock.py         │            │
│  hospital_config/ + config_registry.py (manifest / approved versions)        │            │
│  metrics.py · insights.py · insights_ask.py · observability.py               │            │
│  llm_client.py ── llm_router · llm_writer · memory · visitor · insights_ask ─┼──► Anthropic API
│        │                                                                     │    (only if ASKNONE_USE_LLM=1)
│        ▼ storage.Store (sqlite3, BEGIN IMMEDIATE per write)                  │            │
└────────┼─────────────────────────────────────────────────────────────────────┘            │
         ▼                                                                                  │
   SQLite file (ASKNONE_DB_PATH; default data/asknone_demo.db)  ◄───────────────────────────┘
   one database = one hospital (deployment_meta.hospital_id) and one timeline (real | simulated)

 Optional, local only: tests/oidc_test_idp.py (fake identity provider for OIDC tests). Hospital IdP: not configured.
 Not connected: HIS/EMR, LIS/RIS, insurer/TPA, billing, SMS/WhatsApp, telephony, paging, staff HR roster.
```

### 3.2 What runs where

| Component | Runs in | Communicates via |
|---|---|---|
| Patient UI, staff UI, supervisor UI, Insights, login screens | Streamlit server process | Streamlit WebSocket to the browser; Python calls inward |
| Agent, NLU, coordination, handoff state machine, roster, SLA, ports, config, metrics, Insights | **Same process** (imported package) | Python function calls |
| SQLite | File on local disk | `sqlite3` from each process |
| Background worker | **Separate optional process** (`scripts/worker.py --interval N` or `--once` under cron) | The same SQLite file. No IPC and no queue |
| Page-render escalation | Streamlit process. `store.escalate_overdue()` runs on **every page render** (`app.py:103`) | SQLite |
| Live updates | Streamlit fragment polling every 3 s (`app.py:253-277`) | SQLite fingerprint query; reruns the page on change |
| Claude | External HTTPS API, only when `ASKNONE_USE_LLM=1` | `anthropic` SDK through `llm_client.call` |
| Synthetic source | Read-only SQLite file built by `synthetic_env/` | Adapter reads (`ASKNONE_SYNTHETIC_SOURCE_DB`) |
| Test identity provider | Local test process only | HTTP on localhost |

There is no REST API, message broker, job queue, cache server or second application server.

---

## 4. Frontend component inventory

| Surface | Module / location | Entry gate | Talks to |
|---|---|---|---|
| Patient sign-in (OTP) | `ui/patient_login.py` | `view == "select"` | `auth.request_code`, `auth.verify_code` (`auth/service.py:97,173`) |
| Landing page + floating chat | `ui/landing.py` | `view == "landing"` | `PatientScope` only (static test) |
| Full-screen patient concierge | `ui/concierge.py` (+ `suggestions`, `journey_panel`, `i18n`) | signed-in patient | `PatientScope` only (static test) |
| Visitor (not signed in) | `ui/visitor_widget.py` → `asknone_hospital/visitor.py` | none | general hospital info, no record data |
| Staff sign-in (demo codes / OIDC) | `ui/staff_login.py` | staff sections without a session | `staff/service.py` (`request_code`, `verify_code`, `sign_in_oidc`) |
| Staff console | `app.py:393-557` (inline) | `staff and nav == Staff console` | `StaffScope` |
| Journey map | `app.py:560-611` | staff session | static content + `store.hospital.stage_owners` |
| Audit & boundaries | `app.py:614-660` | staff session; data needs `audit.view` | `StaffScope.list_audit`, `llm_client.status()` |
| Roster | `ui/roster_admin.py` | `roster.manage` or `ops.view` | `StaffScope.roster_*`, `add_shift`, `cancel_shift` |
| Insights (new) | `ui/insights_dashboard.py` | `ops.view` (checked in app **and** in the scope) | `StaffScope.insights`, `StaffScope.ask_insights` |
| Operations | `ui/ops_dashboard.py` | `ops.view` | `StaffScope.ops_report` |
| Hospital configuration | `ui/config_admin.py` | staff session; each action checks its own permission | `config_registry.Registry(store)` methods that take the `StaffScope` |
| Demo sign-in codes (operator) | `app.py:692-733` | `SURFACE == all` + demo OTP + `ASKNONE_DEMO_OPERATOR_KEY` | `otp.demo_recent_codes`; **`store.list_patients()` directly** (see §9.4) |
| MIMIC test data | `ui/mimic_view.py` | quarantined: `mimic.enabled()` is always False | not reachable (ADR-015) |

Surfaces are selected by `ASKNONE_APP_SURFACE`: `all` (local), `patient`, or `staff`. Production refuses `all`
(`auth/settings.py:154`).

---

## 5. Backend component inventory

| Component | Module(s) | Persistence |
|---|---|---|
| Agent / intent understanding | `agent.py` (`handle_message`, `_route`, ~60 handlers), `nlu.py` (keyword/regex), `replies.py` (EN/HI templates), `llm_router.py` (optional fallback) | messages, context, audit in SQLite |
| Coordination / handoff state machine | `storage.py` (`create_handoff`, `accept_handoff`, `human_reply`, `return_to_ai`, `resolve_handoff`, `confirm_resolution`, `reopen_handoff`, `reassign_handoff`, `escalate_overdue`) | `handoffs`, `conversations`, `audit_events` |
| Patient memory | `memory.py` + `Store.remember` (provenance, validators) | `patient_facts` |
| Scheduling / booking | `scheduling.py`, `Store.find_free_slots/book_slot` | `doctors`, `slots` (synthetic timetable) |
| Simulated hospital events, follow-ups, bill check | `workflow.py` | handoffs, followups |
| Roster and on-duty assignment | `roster.py` | `roster_shifts` |
| SLA and escalation | `Store.escalate_overdue` + manifest `escalation`, profiles | handoffs, audit |
| Patient auth | `auth/` (OTP, sessions, delegations, `PatientScope`) | `otp_challenges`, `auth_sessions`, `patient_delegations` |
| Staff auth + authorization | `staff/` (directory, demo codes, OIDC policy, `StaffScope`) | `staff_accounts`, `staff_sessions`, `staff_challenges`, `staff_identities` |
| Hospital configuration | `hospital_config/`, `config_registry.py`, `conformance.py`, `scripts/release_gate.py` | `deployment_meta`, `config_versions`, `config_approvals`, `config_activations` |
| Data ports | `ports/__init__.py`, `ports/synthetic_source.py`, `ports/fhir_r4_mapping.py`, `ports/contract.py` | reads only; health counters in memory |
| Coordination clock | `clock.py` | `deployment_meta.timeline` |
| Metrics | `metrics.py` (ADR-013), `observability.py` (JSON event logger, off by default) | read-only queries; adapter health in memory |
| Insights | `insights.py`, `insights_ask.py` (ADR-017) | read-only queries; process-local cache |
| LLM integration | `llm_client.py` (single call site), `llm_writer.py`, `llm_router.py`, `memory.py`, `visitor.py`, `insights_ask.py` | call counters in memory |
| Worker | `scripts/worker.py` → `workflow.run_all` | SQLite |

---

## 6. Frontend-to-backend execution paths

Classification key: **FC** fully connected and verified · **CP** connected, partially verified · **UI-only** UI exists, backend
missing · **SYN** works only on hardcoded, placeholder or synthetic data · **NI** not implemented.

### 6.1 Patient interface

| # | Workflow | UI entry → handler | Backend call chain | Data / storage | AuthZ | Tests | Class |
|---|---|---|---|---|---|---|---|
| 1 | Authentication | `patient_login.render` → `auth.request_code(phone)` → `auth.verify_code(phone, code)` → `signed_in(token)` (`app.py:223`) | `auth/service.py` → `otp.py` (demo outbox; `SMS_ADAPTERS = {}`) → `_issue_session` | `otp_challenges` (HMAC'd phone/code), `auth_sessions` (SHA-256 token); token kept in server-side `st.session_state` only | rate limits, attempts, single use, idle/absolute expiry | `test_patient_auth.py` (53), `test_patient_auth_ui.py` (17), `patient_auth_smoke.py` 12/12 [REPORTED] | **SYN / demo-only.** Real in code; demo accounts and console codes only. No SMS provider or hospital identity source |
| 2 | Send a message | `st.chat_input` (`concierge.py:255/268`) → `send()` = `patient_send` (`app.py:189`) | `PatientScope.send_message` → re-authenticates, checks conversation ownership, chat permission, active delegation → `agent.handle_message` | `messages` insert, `conversations.context_json`, `audit_events` | identity only from the session; arguments ignored | `test_prototype`, `test_ui_apptest`, probe [RE-VERIFIED] | **FC** |
| 3 | Intent understanding | inside `handle_message` | `nlu.classify_intent` / `extract_slots` (deterministic); optional `llm_router.classify_fallback` from a fixed list when `ASKNONE_USE_LLM=1`; urgency checked first (`agent.py:195`, `_route:381`) | audit `routing.llm_fallback` | the model can only choose from the fixed handler list | `test_safety` (25), `test_pain_points` (56), `test_journey_stages` (44), `test_llm_router`, `test_scenarios_with_llm` (mocked) | **FC** (rules); LLM fallback [SHAPE-ONLY] and live smoke [REPORTED 12 & 17 Dec] |
| 4 | Data through hospital ports | `handle_message:171` `ports.governed_view(...)`; patient screens via `PatientScope.get_patient` | `ports.read_domain` per domain → adapter from the manifest → validate, ownership, freshness → blank unavailable fields | reads `patients`/`patient_facts` (prototype_record) or the synthetic source; health counters in memory | adapter failure fails closed to "unavailable" | `test_data_ports` (21), `test_data_ports_domains` (8), `test_synthetic_env` (49) | **SYN.** Connected; only synthetic/prototype adapters exist |
| 5 | Response generation | `_route` handler → `replies.say(lang, key)` template → optional `llm_writer.rewrite` for an allow-listed status (`agent.py:260-296`) | grounding: digits in the rewrite must come from the draft; booking-offer guard | `messages` (assistant), audit `reply.llm_rewrite` | the model never rewrites safety, clinical or escalation replies | `test_writer` (12), `test_tone`, `test_llm_wire` | **FC** (templates); rewording [SHAPE-ONLY]/[REPORTED live] |
| 6 | Create operational requests | `Turn.open(htype)` (`agent.py:115`) | `hospital.profile` + `team_for` → `Store.create_handoff` (dedupe same type and conversation; `roster.assign`; SLA due time; never changes ownership) | `handoffs`, audit `handoff.created` / `duplicate_suppressed` / `unstaffed` | conversation must belong to the patient (re-checked in SQL) | `test_human_handoff` (27), `test_roster`, probe | **FC** |
| 7 | Receive staff updates | `start_live_updates` fragment (3 s) compares `_live_fingerprint`; rerun → `concierge.render` lists messages via `PatientScope.list_messages`; staff name from `PatientScope.list_audit` (`human.replied` events only) | `Store.list_messages` | `messages` (`human`, `system`) | own conversation only | `live_update_smoke.py`, `floating_chat_live_smoke.py` [REPORTED]; probe confirms the human message reaches the patient's scope [RE-VERIFIED] | **CP.** Works by **polling**, not push; browser behaviour [REPORTED] |
| 8 | Resolution confirmation | staff `resolve` sets `context.awaiting_confirmation`; the family types yes/no → confirmation branch in `agent._route` (`agent.py:401-409`) | `Store.confirm_resolution` or `Store.reopen_handoff` (PENDING, HIGH, SLA restarted) | `handoffs.confirmed_at`, `reopened_count`, audit | own conversation | `test_reopen` (8), probe: "yes" → `RESOLUTION_CONFIRMED`, `confirmed_at` set [RE-VERIFIED] | **FC** |

### 6.2 Staff interface

| # | Workflow | UI entry → handler | Backend | AuthZ | Tests | Class |
|---|---|---|---|---|---|---|
| 1 | Staff OIDC sign-in | `staff_login.render` → `st.login` (Streamlit + Authlib) → `staff_auth.preview_oidc` / `sign_in_oidc(st.user)` → `staff_signed_in(token)` | `staff/oidc.py` policy (exact issuer, `aud` contains client_id, `auth_time` ≤ 5 min, (iss, sub) bound to exactly one account; claims never grant roles) → one hashed session per login | session 30 min idle / 12 h absolute; `oidc_session_matches` ends the session when the provider login changes (`app.py:157`) | `test_staff_oidc` (25), `test_staff_oidc_flow` (6, localhost round trip), `staff_oidc_smoke.py` 9/9 [REPORTED] | **CP / blocked.** Exercised only against the local test IdP. No hospital IdP is configured. Demo-code sign-in is the path actually used |
| 2 | View requests | `staff.list_handoffs()` (`app.py:394,447`) | `Store.list_handoffs` → filtered by `_visible` (team, owner, `view_all`) | per-row visibility | `test_staff_auth` (20), probe (a coordinator of another team does not see it) | **FC** |
| 3 | Accept | "Accept and take over" → `staff.accept(id)` | `require(handoff.act)` + team check → `Store.accept_handoff`: conditional `UPDATE … WHERE status IN ('PENDING','RETURNED_TO_AI')` inside `BEGIN IMMEDIATE`; sets `owner_mode='HUMAN'` | team or `act_any_team` | concurrency test (6 threads, exactly one wins), probe (second accept fails) | **FC** |
| 4 | Reply to the patient | reply form → `staff.reply(id, body)` | `_owned` (staff id) → `Store.human_reply` (owner re-checked in SQL; duplicate guard) → message `human`, `first_response_at` | owner only | probe, `test_human_handoff` | **FC** |
| 5 | Ownership enforcement | every reply / return / resolve | id-based `_not_owner` inside the transaction; the AI's `append_message` refuses while HUMAN | owner only; the AI cannot post | `test_human_handoff`, `test_staff_auth:173` (spoofed name refused) | **FC** |
| 6 | Reassignment | "Reassign" → `staff.reassign(id, team)` | team / owner / `reassign_any` → `Store.reassign_handoff` (must be a manifest team; resets to PENDING; `roster.assign`) | checked | `test_review_fixes`, `test_staff_auth` | **FC** (team level only; no "reassign to a named person" action) |
| 7 | Shift handoffs | Roster page (`add_shift` / `cancel_shift`) | `roster.assign` picks the on-duty person at creation; on a missed accept, `escalate_overdue` moves the request to the next on-duty team member, then up the chain | `roster.manage` | `test_roster` (15, incl. concurrent escalation runs once) | **CP.** There is no explicit staff-to-staff end-of-shift handover of owned requests. An accepted request stays with its owner across shift changes until resolved, returned or reassigned. Hospital policy needed |
| 8 | Request resolution | "Resolve" → `staff.resolve(id, note)` | owner → `Store.resolve_handoff` (RESOLVED, `awaiting_confirmation` in the conversation context) | owner only | probe, `test_reopen` | **FC** |
| 9 | Escalation visibility | console labels ("⚠ SLA BREACHED", escalation level, due time), per-request audit expander (`staff.handoff_audit`), "Scheduler tick" | `Store.escalate_overdue` on every render + worker | visibility rules | `test_metrics:114` (worker tick without a page render), `test_roster` | **FC**. Escalation **notifies nobody outside the app** (no paging, SMS or e-mail) |

### 6.3 Supervisor / admin interface

| # | Workflow | Path | AuthZ | Tests | Class |
|---|---|---|---|---|---|
| 1 | Operational overview | console metric row (`app.py:399-404`) from `staff.list_handoffs` / `list_patients` | scope-filtered | `StaffSignInUi` AppTest | **FC** |
| 2 | Staff and roster management | `roster_admin.render` → `StaffScope.roster_coverage/roster_shifts/add_shift/cancel_shift/seed_demo_roster` → `roster.py` (`require("roster.manage")`, active team member check, audit) | `roster.manage` / `ops.view` | `test_roster` | **FC** for shifts. Staff **accounts** come from a JSON directory file; there is no admin UI to add or remove staff |
| 3 | Configuration governance | `config_admin.render` → `Registry.propose/approve/reject/activate(staff, …)`, each `scope.require(...)`; four eyes (proposer ≠ approver), approval note, gate must pass, tamper check, activation = rollback | per action | `test_config_registry` (11), `test_release_gate` (6) | **CP / blocked.** Works with demo staff. Production accepts approvals only from `oidc:<issuer>`, which needs the hospital IdP |
| 4 | Metrics and reporting | `ops_dashboard.render` → `StaffScope.ops_report` (`ops.view`, audited) → `metrics.operational`; CLI `scripts/ops_report.py` | `ops.view` | `test_metrics` (7) | **FC** (definitions differ from Insights, see §10.4) |
| 5 | Insights dashboard | `insights_dashboard.render` → `StaffScope.insights(filters, now)` → `validate_filters` → `insights.cached_build` → `insights.load` (SQL: handoff non-text columns + lifecycle audit `event_type, created_at`) | `require("ops.view")` in the scope; app check is a second layer | `test_insights` (41), `insights_smoke.py` 13/13 A and B [REPORTED]; probe [RE-VERIFIED] | **FC (synthetic data)** |
| 6 | Conversational analytics | form / example pills → `StaffScope.ask_insights(question, filters)` → `insights_ask.answer` (screen → route → build → per-topic facts → optional Claude wording → `grounded`) | `require("ops.view")`; audited without question text | `test_insights`, `test_llm_wire` [SHAPE-ONLY] | **CP.** Deterministic path verified; Claude wording **[NOT VERIFIED] live**; team-scoping and grounding gaps (§10) |

### 6.4 Background processes

| Process | How it runs | Class |
|---|---|---|
| Scheduler | `scripts/worker.py --interval N` (loop) or `--once` (cron / Task Scheduler) → `workflow.run_all`; also the staff "Run scheduler tick" button (`scheduler.run`) | **CP.** Built and tested (`test_metrics:114`); **not supervised**: no service definition, restart policy or durable queue. Nothing starts it automatically, including in the Dockerfile |
| SLA escalation | `Store.escalate_overdue` from (a) every page render of either surface, (b) the worker, (c) the manual tick. Rows are re-selected inside `BEGIN IMMEDIATE`, so concurrent runs escalate once | **FC** (concurrency test in `test_roster`) |
| Follow-up check-ins, missed follow-ups, bill overrun | `workflow.run_followups`, `check_bill_overruns` (billing read through its port; no data, no comparison) | **FC / SYN** (synthetic records) |
| Background metrics | None. Metrics are computed on demand at page load; adapter health is counted in process memory | **NI** as a background job (by design) |
| Audit logging | Synchronous `Store._audit` inside the same transaction as each change, plus `observability.event` (allow-listed JSON line; printed only if `ASKNONE_EVENT_LOG=1`) | **FC** (store); log pipeline **NI** |
| Other jobs | Synthetic environment build/validate/scenarios (`scripts/build_synthetic_env.py`, dataset tooling, never imported by the app); release gate | Tooling, not runtime |

---

## 7. Backend completeness assessment

Key: **Impl** implemented? · **Conn** connected to the app? · **Persist** persistent? · **Prod** production-ready?

| Component | Impl | Conn | Persist | Prod | Tested | External config | Missing |
|---|---|---|---|---|---|---|---|
| Deterministic coordination engine | Yes | Yes | SQLite | Demo-grade | Yes, broad | manifest | clinically validated danger-sign list; real channels |
| Agent + optional AI | Yes | Yes | n/a | No (off by default) | rules yes; AI shape-only + live smoke [REPORTED] | `ASKNONE_USE_LLM`, key | data-processing agreement; eval sets; residency decisions |
| Patient authentication | Yes | Yes | SQLite | **No** (demo only) | Yes | auth secret, demo flags | SMS provider adapter; hospital identity source; production refuses demo |
| Staff authentication | Yes (demo + OIDC) | Yes | SQLite | OIDC built; not live | Yes (local IdP) | `[auth]` secrets, directory with identity bindings | hospital IdP, client, claims, bindings |
| Authorization / StaffScope | Yes | Yes | n/a | Default role matrix only | Yes (dynamic); static check limited to `app.py` | directory roles | hospital-approved role matrix; static test over `ui/*` |
| Configuration registry | Yes | Yes | SQLite | Blocked | Yes | `ASKNONE_CONFIG_SOURCE` | verified approvers (OIDC); real policy content |
| Approvals and rollback | Yes | Yes | SQLite | Blocked (as above) | Yes | — | — |
| Six data ports | Yes (contract, freshness, fail-closed) | Yes | read-only | Contract yes; adapters no | Yes | manifest `data_domains` | **every real adapter**: `fhir_r4`, `hl7v2_inbox`, `vendor_api`, `file_import` are only names in `PLANNED_ADAPTERS` (rejected if configured) |
| Synthetic adapters | Yes | Yes | read-only file | **Refused in production** (by design) | Yes | `ASKNONE_SYNTHETIC_SOURCE_DB` | n/a (demo tooling) |
| Roster and routing | Yes | Yes | SQLite | Logic yes; data manual | Yes | manifest teams | HR/rota integration; shift handover policy |
| SLA and escalation | Yes | Yes | SQLite | Logic yes; values are assumptions | Yes | manifest profiles, chain | hospital SLAs and escalation matrix; notifications/paging |
| Database persistence | Yes | Yes | SQLite file | Single-node demo | Yes | `ASKNONE_DB_PATH` | versioned migrations, backups, encryption, HA (see §8) |
| Background worker | Yes | Optional | SQLite | No (no supervisor or queue) | Yes (`--once`) | cron or loop | durable job queue, health/alerting |
| Metrics and observability | Yes | Yes | queries; adapter health in memory | Partial | Yes | `ASKNONE_EVENT_LOG` | log shipping, traces, alerting, persisted adapter health |
| Audit logging | Yes | Yes | same SQLite table | Not compliance-grade | Yes | — | append-only/immutability, retention policy, export; `details` holds message text |
| Insights aggregation | Yes (uncommitted) | Yes | read-only | Demo (synthetic) | Yes | — | hospital time zone; persisted adapter health; commit + push |
| Conversational analytics | Yes (uncommitted) | Yes | none (answers held in session state) | Not verified live | Deterministic yes; AI shape-only | `ASKNONE_USE_LLM` | live check; team scoping; stronger grounding (§10) |

Passing tests is **not** production readiness. Every row above runs on synthetic data, with fabricated staff and no hospital
system connected.

---

## 8. Database and persistence assessment

| Aspect | Finding |
|---|---|
| Technology | SQLite via Python `sqlite3`, one connection per operation (`Store.connect`, `storage.py:83`) |
| Location | `ASKNONE_DB_PATH`, default `data/asknone_demo.db` (migrated in place when opened); Docker: `/data/asknone.db` on a volume |
| Schema | `storage.py:104-232` plus `roster.ensure_schema` and `config_registry.ensure_schema`. About 22 tables: patients, patient_facts, conversations, messages, handoffs, audit_events, clinical_content, followups, prep_items, doctors, slots, external_record_links, otp_challenges, auth_sessions, patient_delegations, deployment_meta, staff_accounts/challenges/sessions/identities, roster_shifts, config_versions/approvals/activations |
| Migrations | **Additive and idempotent** (`CREATE TABLE IF NOT EXISTS`, `_ensure_columns` → `ALTER TABLE ADD COLUMN`, `_normalise_legacy`). **No schema version table and no down-migrations.** CLAUDE.md §6 asks for versioned, reversible migrations "once the backend exists" (Alembic); that is not in place |
| Transactions | Every write is `BEGIN IMMEDIATE … COMMIT`, with rollback on any exception (`test_reliability:175`) |
| Concurrency | Database-level write lock (20 s busy timeout). Ownership changes use conditional `UPDATE … WHERE status IN (…)` plus `rowcount` (`accept_handoff:783`), so exactly one accept wins across threads **and processes** (same file). The app never sets `journal_mode`, so the database uses SQLite's default rollback journal, not WAL. The only `journal_mode` pragma in the package is in the quarantined MIMIC importer. Suitable for one host with a handful of writers |
| Tenant isolation | **One database = one hospital** (`deployment_meta.hospital_id`; `bind_hospital` raises `TenantMismatch`). Tables have **no `hospital_id` column** except staff/roster/config tables. Correct for the demo; a shared multi-tenant database would need row-level tenancy |
| Patient isolation | Enforced in Python (`PatientScope`) and re-checked in SQL on writes (`create_handoff`, `handle_message`). Refusals are audited (`privacy.patient_scope_denied`, `privacy.cross_patient_write_blocked`). Probe: a cross-patient send is refused [RE-VERIFIED] |
| Audit retention | `audit_events` in the same file, mutable, no retention or archival policy, no hash chain. `details` holds free text for some events (`human.replied` stores the reply text; `message.queued_for_human` and `routing.followup_rewrite` store patient text). Insights and metrics never read `details` |
| Same authoritative storage? | **Yes.** Patient UI, staff UI, supervisor pages, the worker and the CLIs all open the same SQLite file through `Store`. There is no second copy or cache of record data (the Insights cache holds aggregates only, keyed by a data version) |
| Persistence across restart | **Persisted:** patients, memory, conversations, messages, requests, audit, sessions (token hashes), delegations, roster, config registry. Checked in **two separate OS processes** on a throwaway database: the second process saw the same requests and messages, and the first process's session token was still valid [RE-VERIFIED] |
| Lost on restart | `st.session_state`. **A browser reload already loses it**: the patient signs in again and a staff member signs in again; with OIDC a fresh provider login (≤ 5 min old) may be needed. Also lost: `otp._OUTBOX` (demo code copies), `settings._PROCESS_SECRET` (outstanding demo codes become invalid when no `ASKNONE_AUTH_SECRET` is set), `ports.HEALTH` (adapter read counts), `llm_client._stats`, the Insights `_CACHE`, Insights answers in session state |
| Fit for the demonstrated environment | **Appropriate.** One process, one hospital, synthetic data, a few users |
| For a real hospital deployment | Managed PostgreSQL (ADR-014 target) or at minimum WAL, backups and restore drills; encryption at rest; versioned migrations (Alembic); row-level tenancy if databases are shared; an append-only audit store with retention; a durable job queue; data-residency decisions; DB-level access control per service account. **No migration was started in this audit** |

---

## 9. Authentication and authorization integration

### 9.1 Patient
- Identity comes **only** from a server-side session token in `st.session_state` (never a URL, cookie or typed name;
  `app.py:113-141`). `PatientScope` re-authenticates on **every** call and exposes no staff operation.
- Static test `tests/test_patient_scope_static.py`: every `store.<attr>` used in `ui/concierge.py`, `ui/landing.py` and
  `ui/patient_login.py` must be a `PatientScope` method, and those modules cannot import `storage`, `mimic` or `agent`.
- Attendants: active delegation re-read on each send; an unverified requester sees no record data.

### 9.2 Staff
- `StaffScope` re-authenticates on every property access, checks the permission and visibility, acts with the authenticated
  `staff_id`, and audits (`staff.action`, `staff.denied`, read events throttled to one per 15 minutes).
- The Store re-checks ownership by staff id inside the transaction, so a spoofed display name is refused (`test_staff_auth:173`).
- Default role matrix (`staff/directory.py:27-39`). The probe confirmed: a coordinator is refused `insights` and `ask_insights`; an
  auditor and a supervisor are allowed; a coordinator cannot accept another team's request [RE-VERIFIED].

### 9.3 Production fail-closed rules (code-read [RE-VERIFIED], tested in `test_patient_auth`, `test_staff_oidc`, `test_config`)
Production refuses: surface `all`; demo OTP or demo identity; staff demo auth; staff sign-in on the patient surface; a staff
surface without OIDC; `AUTHLIB_INSECURE_TRANSPORT`; an OTP outbox file; a demo operator key; `ASKNONE_CONFIG_SOURCE=file`;
simulation time; synthetic adapters; an unapproved manifest. **With today's code, a production configuration therefore serves
nothing** until the hospital supplies an SMS provider, an identity source, an IdP and approvers. This is intended.

### 9.4 Gaps
1. **Staff static guarantee is narrower than documented.** `StaffScope`'s docstring cites `tests/test_staff_scope_static.py`,
   which does not exist. The actual check (`tests/test_staff_auth.py:233-240`) is a regex **denylist** of 10 Store methods over
   **`app.py` only**. The `ui/*` staff modules are not scanned (they do use `StaffScope` today). Known direct uses:
   - `app.py:721`: the **demo sign-in codes panel** calls `store.list_patients()` and shows demo patient names **without a staff
     session**. It appears only on the local `all` surface with demo OTP; production refuses both. It is a demo exception, not a
     production bypass, but it does contradict "staff sections need a staff session".
   - `app.py:707`: the same panel writes `store.audit` directly (only a denial event).
   - `ui/mimic_view.py` calls `store` directly. It is unreachable while MIMIC is quarantined.
   - `app.py:510`: reads `store.hospital.teams` (configuration, not patient data).
2. The Hospital configuration page renders for **any** signed-in staff member and shows the serving fingerprint and the
   active-version metadata (`Registry.active()` has no permission check). Version history and every action do check permissions.
   Low sensitivity.

---

## 10. Insights dashboard integration assessment

**Trace [RE-VERIFIED]:** `app.py:670` (`staff.can("ops.view")`) → `ui/insights_dashboard.render(staff)` → `_filters` →
`StaffScope.insights(f, now)` (`require("ops.view")`, `validate_filters`, audited once per window) → `insights.cached_build`
(key: db path, config fingerprint, data version, filters, minute, adapter counters) → `insights.build` → `insights.load`:

```sql
SELECT id, handoff_type, priority, status, assigned_to, original_assigned_to, created_at, accepted_at, first_response_at,
       resolved_at, confirmed_at, due_at, sla_breached, escalation_level, reopened_count FROM handoffs;
SELECT handoff_id, event_type, created_at FROM audit_events
 WHERE handoff_id IS NOT NULL AND event_type IN (<12 lifecycle events>) ORDER BY id;
```

### 10.1 The required checks

| Check | Result | Evidence |
|---|---|---|
| KPIs use stored operational events | **Yes.** Current handoff state plus lifecycle audit history (first accept, resolutions, reopens, breaches, escalations, backup moves, duplicates, unstaffed) | `insights.py:281-316` |
| Charts use the aggregation results | **Yes.** `_chart_frame(r["trends"]["rows"])`; tables from `r["categories"]`, `r["teams"]`, `r["breakdowns"]`. Nothing is computed in the UI except display formatting | `insights_dashboard.py:202-290` |
| Filters affect metrics consistently | **Yes, with one documented nuance.** All sections use the same `universe` (dimension filters) and `cohort` (raised in the period). "Open now" per team and the trend's open-at-end use `universe` (any creation date, by definition). With `status=open`, the resolutions trend is naturally ~0 because only currently-open requests are in the population | `build:412-446` |
| Drill-down uses the correct hospital scope | **Yes.** Teams come from `store.hospital.teams`; filter values outside that set are refused (`FilterError`); one database = one hospital; adapter health rows are kept only if they match this hospital's configured adapter | `validate_filters:192`, `_availability:568` |
| No hardcoded demo numbers shown as live | **Yes.** No literal metric values in the UI. History in a demo comes from `synthetic_env/workload.py` (`prepare-db --workload-days N`), which writes **through the real workflow** into a scratch DB and is labelled synthetic | code read |
| No patient message contents read | **Yes.** No text column is selected, and `audit_events.details` is never read | SQL above; `test_insights` |
| No identifiable patient information in analytics | **Yes.** Probe: the report JSON contained no `PT-`/`HN-`/`ST-`/`CONV-` id, no patient name and no message text [RE-VERIFIED]. The UI escapes every value |
| Claude only words approved computed figures | **Mostly.** The bundle holds aggregates only. Topics come from rules, or from a Claude pick validated against `TOPICS`. The answer passes through `grounded()` before display | `insights_ask.py:347-377` |
| Grounding validation works | **Partially. Two confirmed gaps** (§10.2) | probe |
| Fallback if Claude is unavailable | **Yes.** Probe with the LLM enabled and the client raising: `source="computed"`, `ai="unavailable"`, deterministic answer shown and labelled [RE-VERIFIED] | probe |
| Permissions at the backend function | **Yes.** `require("ops.view")` inside `StaffScope.insights` / `ask_insights`; a coordinator calling them directly is refused [RE-VERIFIED] | probe, `test_insights` |
| Live Claude check for Insights | **[NOT VERIFIED].** `insights.pick_topics` and `insights.answer` are [SHAPE-ONLY] (`test_llm_wire.py` new test). `scripts/llm_smoke.py` gained two checks but has not been run with them. **Do not call this capability verified** | — |

### 10.2 Confirmed issues (not fixed; inspection only)

1. **Team-named questions are answered with hospital-wide figures.** `route()` detects a team name, but `answer()` never puts it
   into the filters. `_topic` filters only the per-team list, and the headline sentence (e.g. SLA) uses hospital-wide
   `kpis`. Probe: "How many SLA breaches did *<another team>* have?" returned "0 of 1 requests whose due time passed breached an
   SLA…", the hospital-wide figure, with `filters = {}` and no mention of the team. An administrator would read it as that team's
   figure.
2. **Grounding is digit-presence only.** `grounded()` returned `None` (accepted) for "Forty-five requests breached; Billing had
   twenty." (numbers in words are not checked) and for "Billing breached 12 of 7 requests." (numbers present in the bundle but
   attached to the wrong things). It does reject unknown digits ("9"), causal wording and identifiers.
3. Minor: the answer is kept in `st.session_state["ins_answer"]` after the filters change, so it can sit above figures computed
   for a different period. Its own period and filters are printed with it.
4. Minor: `ports.HEALTH` counts every `governed_view` call, page renders included, so "reads" measure renders as well as
   questions. It is labelled process-local.

### 10.3 What `ask_insights` sends to Claude (when enabled)
The question (after screening for identifiers, phone numbers and this hospital's patient names) and an aggregates bundle (hospital
display name, period, filters, topic figures, topic definitions). Staff names and free text typed by the administrator are not
screened beyond those patterns.

### 10.4 Inconsistency with the Operations page
`metrics.operational` (Operations) and `insights.build` (Insights) compute similar figures differently:

| Metric | Operations (ADR-013) | Insights (ADR-017) |
|---|---|---|
| Time to accept | `accepted_at` on the row (overwritten by a re-accept) | first accept from audit history |
| SLA breach rate | breached ÷ **all** requests | breached ÷ requests whose due time passed |
| Reopen rate | reopened ÷ requests resolved **now** (can exceed 100%) | reopened ÷ requests resolved at least once |
| Period | optional `since`, otherwise all time | filtered reporting period |

Both are shown to the same supervisor. Align them, or label the difference.

---

## 11. Test and verification evidence

### 11.1 Run in this audit [RE-VERIFIED]

| What | Result |
|---|---|
| Full unit suite (`python -m unittest discover -s tests`, `ANTHROPIC_API_KEY` unset, scratch `ASKNONE_DB_PATH`) | **`Ran 897 tests in 739.220s` · `OK`** (exit 0), run on the working tree that includes the uncommitted Insights files. The log shows `OverloadedError (HTTP 529)` lines. Those 529 responses are injected over a mock HTTP transport by `tests/test_llm_wire.py:148` and `tests/test_scenarios_with_llm.py:118`. The repo's `.env` does set `ASKNONE_USE_LLM=1` and a non-empty `ANTHROPIC_API_KEY`, but `tests/__init__.py` sets `ASKNONE_NO_DOTENV=1`, so `config.load()` skips `.env` during tests. The suite was also run with `ANTHROPIC_API_KEY` and `ASKNONE_USE_LLM` unset in the shell, and there is no `.streamlit/secrets.toml`. Remaining caveat: a test that switched the LLM on without mocking `make_client` could still reach an `ant auth login` profile. No such test was found, but this was not proven by network capture |
| Probe 1 (throwaway DB, Claude off): patient → agent → request → staff accept / reply / resolve → family confirm; cross-patient send refused; duplicate accept refused; coordinator refused another team's request and Insights; report leak scan; team-question scoping; grounding cases; Claude-failure fallback | All as reported in §6 and §10. Two Insights defects confirmed |
| Probe 2 (two OS processes, throwaway DB): persistence and session validity across a restart | Same requests and messages; session token valid; in-memory counters and outbox reset |
| `git` remote inspection (`ls-remote`, ancestry) | §2 |
| `data/asknone_demo.db` checksum before and after | Unchanged |

Scripts: `C:\Users\Asus\AppData\Local\Temp\claude\s\712252576717\scratchpad\audit_probe.py` and
`C:\Users\Asus\AppData\Local\Temp\claude\s\712252576717\scratchpad\restart_probe.py` (outside the repo).

### 11.2 Reported by earlier sessions, not re-run here [REPORTED]
- Insights `tests/browser/insights_smoke.py`: 13/13 on Hospital A and 13/13 on Hospital B, real Chrome (18 Dec).
- `scripts/llm_smoke.py` **live** Claude: 7/7 on 12 and 17 Dec, synthetic text, patient-side call sites only.
- `staff_oidc_smoke.py` 9/9; `patient_auth_smoke.py` 12/12 (16 Dec); synthetic hospital, cross-hospital and live-update browser
  smokes; `build_synthetic_env.py validate` 64/64 and `scenarios` 7/7.

### 11.3 Mocked AI vs provider integration
- **Mocked / shape-only:** `tests/test_llm_wire.py` (real SDK, mock HTTP transport; request shape, model ids, thinking/effort,
  cache control, aggregates-only content); `test_scenarios_with_llm.py`, `test_writer.py`, `test_llm_router.py` (mocked
  responses). **The test suite never calls the API.**
- **Provider integration:** only the reported live `llm_smoke.py` runs above. **None covers Insights.**

### 11.4 Coverage notes
- Concurrency: threads on one SQLite file (accept race, concurrent conversations, OTP verification race, concurrent escalation).
  No multi-process load test.
- Doc mismatch: CLAUDE.md says 896 tests, IMPLEMENTATION_STATUS says 897. This audit ran 897, so CLAUDE.md is one behind.

---

## 12. Production limitations

1. Single Streamlit process with a server-side session per WebSocket. Horizontal scaling needs sticky sessions, and state is lost
   on reload.
2. SQLite: single host, database-level write lock, no backups or encryption configured, additive migrations only.
3. Live updates poll every 3 s per open browser (one query per tab per poll). Server-sent events are designed but not built.
4. SLA escalation depends on page renders or an unsupervised worker. Nothing pages or notifies a person.
5. No real channels: no SMS, WhatsApp, telephony, e-mail or push.
6. No hospital system is connected. All facts come from synthetic or prototype adapters. Hospital events are simulated by staff.
7. Patient sign-in and demo staff sign-in are demo-only. OIDC is built but no IdP is configured.
8. The LLM is off by default; there is no data-processing agreement; only synthetic text may be sent.
9. The audit log is mutable, stores some free text, and has no retention policy.
10. One display time zone (IST) is hard-coded for Insights. The manifest has no time-zone field.
11. The danger-sign keyword list is not clinically validated (CLAUDE.md §4.3).
12. Dockerfile not built or tested. No CI pipeline.

---

## 13. Missing integrations

| Integration | State | Blocked by |
|---|---|---|
| HIS/EMR, ADT, LIS/RIS, pharmacy (FHIR R4 / HL7 v2 / vendor API) | Port contract built; adapters are names only | Hospital interface details and approval (CLAUDE.md §4.8) |
| Insurer / TPA, billing system | Same | Hospital + TPA interfaces |
| SMS / OTP provider | `SMS_ADAPTERS = {}` | Approved provider, contract, DLT/regulatory set-up |
| Hospital patient identity source | Demo registry only | Hospital |
| Staff identity provider (OIDC) | Built, unconfigured | Hospital IdP: issuer, client, subject claim, bindings |
| Staff directory / HR roster | JSON file plus manual shifts | Hospital HR / rota system |
| Paging / notifications for escalation | None | Hospital channel choice |
| WhatsApp / telephony front door | None (UI only) | Business decision, provider |
| HTTP API for a separate frontend | Draft contract only (`API_REFERENCE.md` v1, OpenAPI) | Engineering, once a trigger is real (ADR-014) |
| Log / metrics pipeline | JSON event hook only | Deployment target |
| Claude for Insights (live) | Shape-only | A live smoke run (cost-approved) |

---

## 14. Architecture assessment (questions answered)

1. **Is AskNone currently a full-stack application?** Yes: an integrated, single-process full-stack application (UI, business
   logic and persistence in one deployable).
2. **Is its frontend connected to backend business logic?** Yes. Every major workflow was traced to `Store` SQL and back (§6).
3. **Does it have a separate backend service?** No.
4. **Is a REST API implemented?** No. There is a draft v1 contract only.
5. **Is the backend deployed independently?** No. It is not deployed at all as far as the repo shows, and there is no separate
   backend to deploy.
6. **Is database persistence implemented?** Yes. SQLite, persistent across restarts (verified in two processes).
7. **Are the core patient and staff workflows connected end to end?** Yes, on synthetic data: sign-in session → message → request
   → accept → reply → resolve → family confirmation, plus escalation and Insights.
8. **Implemented but demo-only:** patient OTP sign-in, demo staff sign-in, synthetic adapters and hospitals, the demo hospital
   manifest and directory, simulated hospital events, simulation time, the demo-operator code panel, the mock doctor timetable,
   demo-mode hospital information.
9. **Blocked by hospital dependencies:** OIDC go-live, registry approvals in production, every real data adapter, SMS, the
   patient identity source, SLAs and the escalation matrix, the role matrix, the shift-handover policy, roster integration, the
   LLM data-processing agreement, clinical validation of danger signs.
10. **What a separate frontend over FastAPI would need:** the v1 HTTP layer over the existing package (routes calling
    `PatientScope` / `StaffScope`, not `Store`); token-based auth replacing `st.session_state` (cookie or bearer sessions, CSRF
    protection, OIDC code flow on the API); SSE for live updates (replacing the polling fragment); PostgreSQL with row locks and
    versioned migrations; a durable job queue for escalation and follow-ups; idempotency keys on writes; contract tests against
    `openapi/asknone-api-v1.yaml`; parity tests against the Streamlit prototype (the behavioural reference).

**Three architecture types, for clarity**
- *Integrated full-stack application* (**AskNone today**): one server process renders the UI and runs the business logic and
  data access by direct function calls. Simplest to build, test and demo; scaling and multiple clients are limited.
- *Frontend connected to an API backend:* a separate client (web or mobile) calls a backend over HTTP/JSON. Contract, auth and
  state cross a network boundary; several clients can share it.
- *Separately deployed enterprise backend:* the API backend runs as its own service(s) with managed database, queue,
  observability, CI/CD, HA and security controls. Hospital integrations attach to it.

**Recommendation:** do **not** split frontend and backend now. ADR-014's triggers still apply: build the API only when there is a
concrete need, such as a separately developed frontend actually consuming it, a mobile or WhatsApp channel, multiple app
instances, or a hospital pilot that requires them. The in-process scopes already sit where API handlers would go.

---

## 15. Module classification table

| Module | Classification |
|---|---|
| Coordination engine and handoff state machine (`agent`, `storage`) | **Implemented and verified** |
| Patient isolation (`PatientScope`) | **Implemented and verified** |
| Staff authorization (`StaffScope`) | **Implemented and verified** (static coverage narrower than documented) |
| SLA escalation and roster assignment | **Implemented and verified** (values are assumptions) |
| Persistence (SQLite) | **Implemented and verified** (demo scale) |
| Audit logging (store) | **Implemented and verified** (not compliance-grade) |
| Insights aggregation | **Implemented and verified** on synthetic data (**uncommitted**) |
| Insights Ask your data: deterministic | **Implemented but partially verified** (team-scoping defect) |
| Insights Ask your data: Claude wording | **Implemented but partially verified** (shape-only; live not run; grounding gaps) |
| Patient-side Claude call sites | **Implemented but partially verified** (live smoke reported, not re-run) |
| Operations metrics | **Implemented and verified** (definitions differ from Insights) |
| Background worker | **Implemented but partially verified** (no supervisor or queue) |
| Live updates (polling) | **Implemented but partially verified** (browser checks reported) |
| Configuration registry, approvals, rollback | **Implemented and verified** in demo; production approvals **blocked by external dependency** |
| Staff OIDC | **Implemented but partially verified** (local IdP); **blocked by external dependency** |
| Patient OTP sign-in | **Demo-only** (production blocked by SMS and identity source) |
| Demo staff sign-in, demo-operator panel | **Demo-only** |
| Synthetic adapters and hospitals, simulated events, simulation time | **Demo-only** (by design) |
| Data-port contract (6 domains) | **Implemented and verified** |
| Real data adapters (FHIR, HL7 v2, vendor, file) | **Missing**, **blocked by external dependency** |
| SMS / notifications / paging | **Missing**, **blocked by external dependency** |
| REST/HTTP API, FastAPI, PostgreSQL, job queue, SSE | **Missing** (accepted future direction, ADR-014) |
| Hosted deployment, CI/CD | **Missing** (Dockerfile unbuilt) |
| Observability pipeline | **Missing** (event hook only) |

---

## 16. Recommended next steps (in order; none were done in this audit)

1. **Commit and push the Insights increment**, after a fresh full-suite pass, so the remote matches the tested build. Consider
   merging the feature branch into `main` (45 commits behind).
2. Fix the two Insights defects: apply a named team as a filter (or say the figures are hospital-wide), and strengthen
   `grounded()` (reject spelled-out numbers, or require numbers to match their keys). Add tests for both.
3. Run `scripts/llm_smoke.py` once with the two new Insights checks (synthetic bundle, cost-approved) and record the result.
   Until then, keep "not verified live".
4. Align or label the Operations and Insights metric definitions (§10.4).
5. Replace the regex check with an AST static test over `app.py` **and** the staff `ui/*` modules (as on the patient side). Fix
   the docstring that cites the missing test. Decide whether the demo-codes panel should require a staff session.
6. Update the Audit & boundaries "SLA escalation" row: a worker exists, and say how it is run.
7. Reconcile the test count in CLAUDE.md and IMPLEMENTATION_STATUS.md.
8. For a pilot: a supervised worker (service or scheduled task) plus alerting; backups; a decision on audit-log text and retention;
   a hospital time-zone field; build and test the Dockerfile.
9. Hospital dependencies (only the hospital can provide them): IdP and bindings, SMS provider, identity source, SLA and escalation
   matrix, role matrix, HIS interface specification, and the data-processing agreement for Claude.
