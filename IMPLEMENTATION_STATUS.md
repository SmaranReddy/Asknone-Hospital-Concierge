# Implementation Status

The single source of truth for what exists. **Update it in the same change that alters status.**

**Legend:**
- **Implemented**: in code and covered by tests.
- **Simulated**: present, but fakes a real system.
- **Partial**: present with known gaps.
- **Planned**: designed, not built.
- **Missing**: neither designed in detail nor built.

Last verified: **18 Dec 2026** (see the first dated entry below); earlier: **11 Dec 2026** on branch `integration/asknone-prototype` (merge of `feat/phase-1-api-contract` and `aahil/ui-ai-booking`), by reading the code and running the suite: `python -m unittest discover -s tests` → **Ran 462 tests, OK**. Also run on 11 Dec: app start + `/_stcore/health` = `ok`; real-Chrome `tests/browser/browser_smoke.py` **PASSED** and `tests/browser/live_update_smoke.py` **PASSED** (two browser sessions, reload) against scratch DBs; restart persistence checked; one launch configured only through `.env`. **Not** run: a live Anthropic API call (no credentials on the dev machine), a Docker build (daemon not running), `openapi/check_contract.py` (PyYAML not installed; contract unchanged).

**30 Dec 2026 (latest), AskNone Intelligence (ADR-027), branch `feat/asknone-intelligence-reporting`:**
- **Implemented, multi-tenant backend, synthetic data only:** one registry of metrics (`REPORT_METRIC_CATALOG.md`), overview by role, questions in words, report builder, stored and saved reports, PDF, Excel and CSV, nine `reports.*` permissions and six management roles (migration 0005, `REPORT_PERMISSION_MATRIX.md`), a page in the staff dashboard and one in the administration screens, usage page for the platform. The demo command generates 75 days of made-up history through the real services.
- **Partial:** Claude for questions the rules do not understand, and for wording. Off by default; tested with recorded and hostile answers only, **not run against the live API**. The administration screens show the overview only and link to the staff page.
- **Unavailable, and said so on the screen:** everything without a reliable source, for example collections, profit, claims, satisfaction, length of stay, occupancy, attendance, clinical outcomes (catalogue, section 4).
- **Not built:** scheduled reports and e-mail, sharing a saved report, working hours, a time zone per hospital, health of integrations for the platform.
- **Changed in the core:** five audit events carry `staff_id` or `due_at` in addition. Nothing else about requests changed.
- **Not measured:** speed with years of data. With the demo's data a 90-day overview took about 0.2 s.
- **Verified, locally:** see `TEST_REPORT.md`.

**29 Dec 2026, chat of the hospital demo without a code (ADR-026), branch `feat/maa-ent-patient-management`:**
- **Implemented, local demonstration only:** the request leads straight to the patient card of the example patient; **Change** takes another one. Look of the reference design: dimmed page, one bubble with the card, paperclip and microphone.
- **Not implemented, and said so on the screen:** file upload and voice behind those two buttons.

**29 Dec 2026 (last), staff and administrators sign in with a user ID and a password (ADR-025), same branch:**
- **Implemented, synthetic demos only, refused in production:** `POST /auth/login` and `/platform/auth/login`, Argon2id hashes, five attempts per ID in 15 minutes, HttpOnly cookie on the staff page, first password for invited people, `backend_db.py set-password`, migration 0004, fixed demo accounts (`DEMO_RUNBOOK.md` A3). The staff one-time codes are gone from the API, the pages and the database.
- **Unchanged:** permissions, tenant isolation, access approval, single sign-on. The patient chat and the older Streamlit demo still use one-time codes.
- **Found while testing, fixed:** after signing out, the administration form still held the password; the screens listened on every network; the documented command stopped at Streamlit's first-run question on a new computer; a staff tab from before the change showed an error; a NUL character in the ID caused a server error.
- **Verified, locally:** see `TEST_REPORT.md`. The installation from a fresh clone was tested in a new folder on the same computer, not on a second laptop.
- **Not built:** changing one's own password, a limit per address.

**29 Dec 2026 (earlier), administration screens fixed, same branch:**
- **Why the browser checks had failed:** (1) the test run was wrapped in a time limit that killed the browser, which reports "Target crashed"; (2) the test identity provider answered on IPv4 only, about 10 s per sign-in on Windows; (3) a real defect: the success message pushed the finished page down, so the browser rebuilt it and closed the form somebody had just opened.
- **Also fixed in the screens:** an unsent choice of an earlier form was sent while the page showed another; a form changed by somebody else meanwhile was reported as saved; reasons carried over to the next person; a role could be deleted without its own confirmation when another one was chosen at the same moment; approving needed two clicks; a reload led to a dead end; a duplicate department name gave a server error; page titles too large on phones. New: status and event filters, comparison of all roles, renaming and closing of departments, wards and sites, confirmations.
- **Verified, locally:** complete suite, 1,934 tests, 0 failures, 0 skipped (1,357 plus 577 repeated on PostgreSQL 18.4). Real Chromium: `admin_smoke.py` 15/15 on five fresh servers in a row; `admin_workflows.py`, platform and hospital parts, at 1400, 820 and 390 px; `hospital_demo_smoke.py`, all parts, plus journey and chat with the patient on 390 px and staff on 820 px; every administration page opened against the MAA ENT demo (no change was sent there).
- **Not explained:** twice, on a heavily slowed laptop, a refused form showed no message within 15 s in `admin_workflows.py`. More than 110 further tries, some on an artificially slowed server and some with browser, screens and API on one processor core, did not show it again. The cause was not found.
- **Not in the screens (API only):** configuration proposals, roster, exceptional access to one record, platform settings. The repository has no type checker and no frontend build.

**29 Dec 2026 (later), patient desk, hospital website and MAA ENT demo (ADR-024), branch `feat/maa-ent-patient-management`:**
- **Implemented, synthetic only, NOT deployed:** a hospital's own website with chat (book, move, cancel, reports, follow-up, doctors, questions, a person); staff dashboard (lookup, overview, appointments, registration, queue, requests, bills, reports, settings); migration 0003; repeatable seed for two hospitals; one-command launcher.
- **Verified, locally:** complete suite, 1,928 tests, 0 failures, 0 skipped (1,351 plus 577 repeated on PostgreSQL 18.4). Real browser (`hospital_demo_smoke.py`), all passed: every part in Chromium at 1600x900; journey and chat with the patient at 390x844 and staff at 820x1180; all pages for overflow and labelling at 1600x900, 1366x768, 820x1180 and 390x844; journey, chat and pages also in WebKit. An unanswered request escalated on time in the running demo. Started from a fresh clone with its own packages, on the same computer.
- **Corrected later the same day:** this entry said that `admin_smoke.py` did not pass because the browser crashed. The browser did not crash; see the entry above.
- **Simulated:** patient identity and codes (shown in the operator's window), all records, hours, bills, approved answers.
- **Partial:** an attendant acting for a patient cannot pass the identity check on this website (no member IDs in its data); a patient whose name contains an everyday word can be misread by the older name check of the assistant.
- **Missing:** file upload and voice in the chat, payments, writing clinical records, changing registration details, request limits on the public endpoints, real sign-in, hosting. Never tested: another computer, macOS, Linux, a physical tablet or phone.

**29 Dec 2026, access approval and administration screens (ADR-023), same branch as below:**
- **Implemented, synthetic only, NOT deployed:** patient access needs approval by a second verified person; platform administrators can be invited, approved, deactivated and reactivated in the application; administration screens (`admin_app.py`); migration 0002.
- **Closed:** a Hospital Super Admin could read patient records through a second login of their own (four ways, reproduced before and refused after).
- **Partial:** single sign-on works with the test provider only. With demo sign-in no patient access can be approved, on purpose.
- **Verified, locally:** complete suite, 1,861 tests, 0 failures, 0 skipped (1,300 plus 561 repeated on PostgreSQL 18.4). Real browser: `admin_smoke.py` 15/15.
- **`data/asknone_demo.db`:** a check of the new test guard opened it once, read-only, without a query; size and timestamps are unchanged. The guard now also refuses that form. One old test used to copy this file; it now builds its own.
- **Missing:** `MULTI_TENANCY.md` §8.

**28 Dec 2026, multi-tenant backend (ADR-022, `MULTI_TENANCY.md`), commit `f11a946`:**
- **Implemented, synthetic only, NOT deployed, refuses production.** One process and one PostgreSQL database for many hospitals: onboarding, first administrator, employees, departments, custom roles, configuration, audit, switching hospital, platform administration, approved access to one record, worker, import of existing databases.
- **Verified, locally, on PostgreSQL 18.4:** 1,819 tests, 0 failures, 0 skipped: the 1,203 existing ones, 54 new ones for isolation, permissions, import and worker, and 562 existing coordination tests repeated on PostgreSQL. Hospital A, Hospital B and the hosted demo were imported and served by one running API process, with their scenarios.
- **Found and fixed while testing:** the request summary showed bill figures to roles without that permission; a sign-out at one door ended the other door's session; imported role names clashed with the templates.
- **Test side effect on `data/asknone_demo.db`, 28 Dec:** test runs opened this file twice. As at every start of the app, 16 overdue requests got a new due time and 16 audit rows, and staff accounts and the timetable were refreshed. Nothing was deleted; no earlier copy exists. `tests/__init__.py` now gives stray tests a temporary database instead.
- **Demo code:** the Streamlit app still runs on SQLite. Small additions to existing code: feed health per hospital, a source folder for several hospitals.
- **Missing (as of 28 Dec):** SSO, MFA, screens, deployment, load tests, outside security review (`MULTI_TENANCY.md` §8).

**26 Dec 2026, handover of `feat/cloud-hospital-demo`. What is left:**
- Get the patient dataset (not in Git) and create `deploy/.env` from `deploy/.env.example`: `DEPLOYMENT.md`, "The patient dataset" and the install steps.
- The owner's running demo still has the old patients. The switch (`DEPLOYMENT.md` §6b) waits for a new, capped Anthropic key in the owner's `deploy/.env`.
- After the switch: check sign-in, patients, one full scenario and Claude in the browser, and the new version through the tunnel.
- Never tested: a physical iPad, another person's computer, a rented server, ARM64 with this data.
- Before the dataset may be published: confirm the LOINC and CVX terms (`DEMO_DATA_PROVENANCE.md` §3).

**25 Dec 2026 (later), Synthea-backed patients in the hosted demo (ADR-021), same branch, not yet switched on in the running demo:**
- **Implemented, synthetic only.** 20 patients who are Synthea people, with curated histories; a staff **Patients** section (search, boards, profile, handoff history); five scenarios (claim, worried family, going home, nobody picked it up, danger signs); workload by person and team handoffs on Operations; checked, repeatable dataset installation with no fallback.
- **Fixed:** a tap made while the page was still loading could drop a person on "Patient & family" instead of the chosen section (`app.py`).
- **Verified, locally:** 1,203 tests, 0 failures, 0 skipped. Separate Compose stack from the same files: 83 browser checks passed (iPad-sized WebKit, plus the patient pages in Chromium). Backup, restore, reset, a missing file and a wrong file tested. Switching over and back rehearsed on a copy of the live data (`DEPLOYMENT.md` §6b). With Claude on: all five scenarios completed (25 calls, 0 failed, 2 opening lines rejected by validation), run in-process without a browser; three questions answered without disclosing history.
- **Not verified:** a physical iPad, a rented server, ARM64 with this data, another person's computer, this version through the tunnel. See `DEPLOYMENT_READINESS.md`.

**25 Dec 2026, temporary public demo through a Cloudflare Quick Tunnel (`DEPLOYMENT.md` §7), uncommitted:**
- **Tested on the owner's PC:** public HTTPS, access checks, both scenarios, visitor sign-in and reset, in emulated iPad WebKit. Requests came from the same PC through Cloudflare; not yet from another network or a physical iPad. No permanent deployment exists.
- **Fixed:** the shared sign-in lockout behind a proxy (`scripts/demo_gate.py`, `deploy/Caddyfile`, `TRUSTED_PROXY`). Suite: 1,176 tests, 0 failures.
- **Changed (first screen, hosted demo only):** past the gate everybody lands on the AskNone front page; Streamlit's menu, status and loading placeholder are hidden; phone layout of the front page and visitor chat fixed. Suite: 1,180 tests, 0 failures (25 Dec 2026).

**23 Dec 2026 (later), zero-cost hosting and no Synthea data (ADR-020), same branch, uncommitted:**
- **Implemented, NOT deployed.** `hospital-cloud-demo`: every record generated by AskNone on the server; no dataset mounted or uploaded; start-up guard and packer (`scripts/pack_demo.py`) refuse Synthea, FHIR and secrets. Hospitals A and B unchanged. Hosting guide is now Oracle Always Free (ARM64).
- **Verified, locally:** 1,170 tests, 0 failures; `validate` still passes for A and B; browser checks on the packed archive. Details and ARM64 results: `DEPLOYMENT_READINESS.md`.

**23 Dec 2026, hosted synthetic demo (ADR-019, `DEPLOYMENT.md`, `DEPLOYMENT_READINESS.md`), branch `feat/cloud-hospital-demo`, uncommitted:**
- **Implemented, synthetic only, NOT deployed.** Docker Compose stack (`deploy/`), access gate (`scripts/demo_gate.py`, `demo_access.py`), start-up guard, clock and reset (`public_demo.py`), presenter's panel with two scenarios (`demo_control.py`, `ui/demo_control.py`), environment tool (`scripts/demo_env.py`), worker single-instance lock, health check and restart on repeated failure.
- **Verified 23 Dec, locally:** full suite in a Linux container 1,164 tests, 0 failures (1,124 before); install guide rehearsed on a clean copy; stack built, crashed, stopped, started, backed up, reset and restored; WebKit iPad emulation of both scenarios through the HTTPS proxy, plus desktop Chromium.
- **Known failing:** `tests/browser/patient_auth_smoke.py` stops at step 7 of 12, also on the base branch (21f169c).
- **Not verified:** a real server, a physical iPad, load, live Claude calls on this stack.

**18 Dec 2026, Insights dashboard (ADR-017, `INSIGHTS_DASHBOARD.md`), branch `feat/synthetic-hospital-env`, uncommitted:**
- **Insights page (Implemented, synthetic data only).** "📊 Insights" for supervisors and auditors: summary sentences, 8 KPI cards with denominators, trends (raised vs resolutions, backlog over time, first SLA breaches; day, week or month; unfinished periods dashed), top categories with previous-period change and sparklines, department performance with SLA targets (no ranking or score), family outcomes (confirmed, awaiting, reopened, repeat requests absorbed; never called satisfaction), hospital information availability, team × category drill-down, metric definitions. Filters: period, team, category, status, urgency, aggregation. `asknone_hospital/insights.py`, `ui/insights_dashboard.py`.
- **Ask your data (Implemented; Claude optional, off by default).** `asknone_hospital/insights_ask.py`: question screening (identifiers, phone numbers, patient names), routing to 12 approved topics, computed figures, optional Claude wording with a grounding check (numbers must come from the figures; no causes, no satisfaction claims). Deterministic answer when Claude is off, unavailable or rejected, labelled as such. Two new call sites (`insights.pick_topics`, `insights.answer`), wire-tested. Not yet run against the live API.
- **Access (Implemented).** `StaffScope.insights` / `ask_insights` require `ops.view`; denials, reads and questions audited (question text not stored).
- **Synthetic request history (Implemented, synthetic).** `synthetic_env/workload.py`, `build_synthetic_env.py prepare-db --workload-days N`: seeded, through the real workflow. Opt-in: existing scenarios and validators unchanged (`validate` 64/64 checks, `scenarios` 7/7 passed on 18 Dec).
- **Fixed:** `handoff.duplicate_suppressed` audit events were stamped with `store.now()` instead of the caller's `now`.
- **Verified 18 Dec:** full suite `Ran 896 tests … OK` (549 s); one more test added afterwards (`ask_insights` isolation) passes with `tests.test_insights` + `tests.test_llm_wire` (53 tests, OK), so 897 now; `build_synthetic_env.py validate` 64/64 and `scenarios` 7/7; real Chrome `tests/browser/insights_smoke.py` 13/13 on Hospital A and 13/13 on Hospital B (supervisor view, charts, light theme, no names or ids on the page, Ask (computed), "why" without a cause, a record question refused, filters consistent with the tables, drill-down, 430 px without overflow, no browser errors, coordinator sees no figures).
- **Known limits:** port read health is process-local; days are IST for every hospital; urgency is current priority; no cancelled state; aggregation in Python (0.53 s for 6,000 requests). See `INSIGHTS_DASHBOARD.md` §9.

**17 Dec 2026, AI-enabled demo polish, same branch, uncommitted at the time of writing (`DEMO_TEST_REPORT.md`):**
- **Floating family chat live updates (Fixed, Implemented).** The landing view stopped (`st.stop()`) before the live poller was started, so the floating chat showed staff replies, "Is this resolved?" and escalation notices only after the family acted. The poller is now `start_live_updates()` in `app.py`, started on the landing view for a signed-in family and at the end of every other view. Tests:
  - `tests/test_landing.py`: an AppTest that fails on the old `app.py`, plus "a visitor starts no poller";
  - `tests/browser/floating_chat_live_smoke.py`: real Chrome, floating chat never expanded, 1400 px and 430 px, staff join, reply, "Is this resolved?" and escalation after two scheduler-panel ticks.
- **Hospital-local time display (Implemented).** Stored in UTC; shown in IST through `ui.components` (`local`, `fmt_local`, `local_to_utc`), which reuses `scheduling.IST`, the zone the banner and slots already use. Covered: chat times and day separators (local day), patient deadline cards, staff deadlines, transcript times and slots, and the scheduler tick fields, which are typed in IST and run in UTC. The roster, operations and audit pages still show UTC (G17). No manifest field was added: see G26.
- **Scheduler tick result in words (Implemented).** `ui.components.describe_tick` reports only what the tick returned, using the before and after state:
  - moved within the team, escalated up the chain, or deadline passed again;
  - check-ins posted, check-ins missed and bill overruns;
  - requests with no named person.
  It states that nothing is sent by SMS, pager or phone. The counters above the panel are redrawn after a tick.
- **Missed check-in window (Fixed).** `workflow.run_followups` measured "missed" from the due date, so an overdue check-in prompted on one tick was reported missed, and a request opened, on the next tick minutes later. It now counts from the later of the due date and the day it was prompted. The prompt is stamped with the tick's time (`Store.set_followup(..., now=)`).
- **Presenter AI indicator (Implemented).** `ui.components.ai_status` sits on the staff console: off, no call yet, on and answering, or most recent call failed.
  - It is red only for failed calls, and names the site.
  - "Latest reply wording" comes from the writer's own last outcome. An output that was not used is a neutral note.
  - `llm_client` records failed calls and unused outputs separately (`last_failed*`, `last_rejected*`, per-site `last`). Malformed responses count as failed calls. Unusable router output counts as not used (`llm_router._invalid`), but the classifier's instructed "unsure" answer is no opinion.
- **Writer instruction (Changed).** Claude may not say something is unavailable or not recorded unless the draft says so (found live).
- **Hindi insurance template (Fixed).** It no longer says "no insurance system is connected in this demo"; that was false for Hospital B's feed. Hindi wording still needs native review (G18).
- **`prepare-db`** now prints `ASKNONE_USE_LLM = "1"` and `ASKNONE_DEMO = "0"`, and its stale-data note matches simulation time.
- **Live Claude verified (synthetic only):**
  - `scripts/llm_smoke.py`: 7/7;
  - scenario matrix on both synthetic hospitals: 37 and 31 calls, 0 failed;
  - live-induced 404 and timeout fall back to the template;
  - real-Chrome walkthroughs of both hospitals with Claude on.
- **Demo freeze (17 Dec 2026, later):** developer toolbar hidden (`client.toolbarMode = "viewer"`); staff context summary shows its due and "as of" times in IST (`nlu.fmt_due`); Audit-page insurance wording corrected. Review packages are open: `discovery/CLINICAL_REVIEW_MISSED_CHECKIN.md` and `discovery/HINDI_LANGUAGE_REVIEW.md` (both PENDING), plus `discovery/AI_DEMO_BEHAVIOUR.md`.
- **Tests:** full suite **Ran 855 tests, OK**; `simulation.run` (rules only) **503/512**, held-out 155/163, safety 110/111, unchanged.
- **Not changed, by design:**
  - after the family says "no", the request is PENDING and the owner must accept again;
  - freshness limits;
  - OTP limits (5 codes per number per hour).

**16 Dec 2026 (later), demo-readiness review, same branch, uncommitted at the time of writing (ADR-016):**
- **Coordination clock and simulation time (Implemented).** `asknone_hospital/clock.py`; `store.now()` drives freshness, SLAs, escalation, roster, scheduling, follow-ups and coordination-record timestamps. Sessions, codes, OIDC and approvals stay on the real clock.
  - `ASKNONE_SIMULATED_TIME="<start>@<real anchor>"` advances at the real rate.
  - It is refused in production, on the default demo database and when malformed.
  - A database keeps one timeline (`TimelineMismatch`).
  - A "SIMULATION TIME" banner is shown on both surfaces.
  - `prepare-db` and the browser harness default to simulation time from `AS_OF`.
  - 22 tests in `tests/test_clock.py`. Full suite: **Ran 828 tests, OK**. Simulation unchanged (503/512).
  - The patient screen's freshness now uses the coordination clock. This supersedes the review fix that used the auth clock, and its test was strengthened.
- **Provenance fix (Implemented).** FHIR facts name their origin (`synthea` or `asknone_ops`). AskNone-generated appointments were labelled the same as Synthea output.
- **Synthea integration, measured (see `SYNTHETIC_ENVIRONMENT.md` §3):**
  - Patient identities are the 8 AskNone seed patients in both hospitals.
  - Hospital A has no Synthea data.
  - Hospital B serves Synthea Encounters for 2 of 8 patients' visit status and Synthea DiagnosticReports for 7 of 8 patients' diagnostics status. Everything else comes from AskNone's generator.
  - The link is age-only; sex consistency is not checked (the seed has no sex field).
- **Real-browser validation (Implemented, synthetic only).** Real Chrome, OIDC through the localhost test provider:
  - `tests/browser/synthetic_hospital_smoke.py`: Hospital A and B, parts main (13), shift (3) and night (2);
  - `tests/browser/cross_hospital_smoke.py` (4);
  - `oidc_server.py --hospital`;
  - `patient_auth_smoke.py` re-run (12/12).
  - Results: `TEST_REPORT.md`.
- **Found, not fixed (documented):**
  - On the real clock, a past "booked" FHIR appointment is still described as booked; this needs a hospital rule (`SYNTHETIC_ENVIRONMENT.md` §7).
  - Chat timestamps are shown in UTC, not IST (pre-existing).
  - The team-name phrasing "asked the billing to check" (pre-existing).

**16 Dec 2026, branch `feat/synthetic-hospital-env` (cut from `feat/platform-hardening` at `3d8fbeb`; ADR-015, `SYNTHETIC_ENVIRONMENT.md`, `DATASET_GOVERNANCE.md`):**
- **MIMIC quarantined.** The project owner is not authorised to use MIMIC for AskNone.
  - A code-level lock (`mimic.QUARANTINED`); no env var, file or identity lifts it.
  - The importer, reader and both scripts refuse to run.
  - Setting `ASKNONE_MIMIC_DB_PATH` shows a refusal to the operator.
  - Local files moved unchanged to `data/quarantine/mimic/`.
  - `data/asknone_demo.db` checked read-only: no `external_record_links` rows.
  - The 66 tests of the quarantined code still run, on the fabricated fixture only (the lock is lifted inside the test process).
- **Synthetic hospital environment.**
  - Pinned **Synthea v4.0.0** (jar SHA-256 verified against the GitHub release digest; seed, clinician seed, reference date, population, state, config and JVM time zone pinned). It was actually run: 40 patients.
  - A seeded operational generator: staff directories, three-day rosters with primary/backup and uncovered nights, TPA, billing in INR, ADT and appointments.
  - A per-hospital read-only source SQLite.
  - Two new adapters, `synthetic_ops` and `synthea_fhir_r4`, with explicit FHIR mapping: status and date only, no clinical values.
  - Two fictional hospitals: A, low maturity; B, advanced.
  - A data-quality validator and 7 deterministic journey scenarios.
- **Core changes (minimal):**
  - The tenant id goes to `tenant_aware` adapters.
  - `SYNTHETIC_ADAPTERS` is refused in production.
  - `ADAPTER_DOMAINS` validation.
  - Conformance judges domain status on its own clock.
  - **Defect found and fixed:** a future-dated observation counted as fresh, so a skewed feed would never go stale. It is now stale beyond 5 minutes when a freshness limit applies.
  - The domain model is unchanged.
- **Real-data runs:**
  - `scripts/build_synthetic_env.py all` exited 0.
  - Synthea re-run: 56 output files identical by content; `claims_transactions.csv` and `payers.csv` differ (unused).
  - Validation: Synthea 11/11, A source 14/14, B source 19/19, staffing 10/10 for each hospital.
  - Scenarios: 47/47 steps.
  - A fresh Synthea run rebuilt B's source with the identical content digest `1496cfc5df522a8b…`.
- **Release gate:** A and B development **PASSED**, with and without a source. Production **BLOCKED** by design: `demo` approval and synthetic adapters.
- **Tests:** full suite **Ran 805 tests, OK** (514 s, final tree) (750 + 55 new: `test_synthetic_env.py` 48, `test_synthetic_env_ui.py` 3, `test_mimic.py` +4 quarantine). The first full run on this branch had **1 error**: `test_synthetic_scenarios` used the MIMIC importer and hit the new lock. It now lifts the lock inside that test only (fabricated fixture). `simulation.run` (rules only): **503/512**, held-out 155/163, safety 110/111, unchanged.
- **Not done:** a real-browser run on the synthetic hospitals; Hospital A's UI via AppTest; domain-model additions (`SYNTHETIC_ENVIRONMENT.md` §7); verification of Synthea's generated-data terms (MITRE site unreadable); SPARCS and NidaanKosha-100k (terms unconfirmed). The dataset research report named in the task brief was not found in the repository, its branches or the architecture PDF.

**15 Dec 2026, branch `feat/platform-hardening`: production staff authentication (ADR-009 updated) and browser validation:**
- **OIDC staff sign-in: implemented and tested; not configured for any hospital.** `st.login` plus Authlib 1.9.11 validate the token; AskNone's policy (`staff/oidc.py`) adds the exact issuer, its `client_id` in `aud`, a subject claim and a login at most 5 minutes old. (issuer, subject) is bound to one directory account (`staff_identities`). One login opens one ordinary hashed session (30 min idle, 12 h absolute capped at the login). An "Is this you?" step before any session mitigates login CSRF. Sign-out and expiry also clear the login cookie. Separate `staff` surface. Production: the staff surface needs a complete HTTPS `[auth]` configuration or refuses to serve; the patient surface needs staff auth off; `all` is refused; config approvals must come from `oidc:<ASKNONE_STAFF_OIDC_ISSUER>`. Never falls back to demo. `StaffScope` unchanged.
- **Dependencies:** Streamlit 1.50.0 → **1.54.0** and **Authlib 1.9.11** pinned (ADR-009 explains why: Authlib ≤ 1.6.5 advisories, Streamlit SSRF advisory; 1.68 rejected as a Starlette migration). The 717 existing tests passed on 1.54.0 before any code change.
- **Tests:** full suite **Ran 750 tests, OK** (717 + 33: `test_staff_oidc.py` 25, `test_staff_oidc_flow.py` 6 real login round trips against `app.py` and a localhost test provider, 2 staff-surface AppTests). Behaviour changes made on purpose: `oidc` no longer refuses to start in development; production registry approvals must name the configured issuer (3 existing tests updated to pass it).
- **Browser checks, actually run** (Chrome via Playwright, `py -3.10`, localhost test provider, synthetic identities, per-run secrets, scratch DBs): `browser_smoke.py` **PASSED**, `live_update_smoke.py` **PASSED** (staff now sign in through the provider), and the new `staff_oidc_smoke.py` **PASSED, 9/9 checks**. The checks cover the staff surface; invalid, stale and unlinked logins; "not me"; reload; role limits; team, assignment and ownership; live update; four-eyes config approval; expiry; and sign-out. The first run found a real defect: sign-out left the provider-login cookie behind, because `st.rerun()` dropped `st.logout()`'s queued redirect. It was fixed and re-verified. G20 is closed.
- **Blocked on the hospital:** the identity provider, issuer, client registration and secret, redirect URI, subject claim, directory bindings, MFA and re-authentication policy, and an HTTPS deployment (single replica or sticky sessions, with HSTS).

**14 Dec 2026, branch `feat/platform-hardening` (cut from `feat/platform-manifest-ports` at `5929d7a`; ADR-009 to ADR-014):**
- **Independent review of the four earlier commits** (`PLATFORM_EVOLUTION_PLAN.md` §9). Eight real defects fixed in `8cc5e5a`: `domain_status` failed open; the patient scope used the wall clock; a blanked deposit read as "none"; reassignment accepted an undefined team; a malformed `approved_at` passed; the release gate missed two leak paths; plus a guard on adapters that report as another adapter. ADR-008's "Accepted" was self-recorded; its approval model is superseded by ADR-010.
- **Staff sign-in and `StaffScope`** (ADR-009, demo provider): fabricated directory, one-time codes to the local operator, hashed server-side sessions, role → permission in code, team scoping, owner checks by authenticated `staff_id`, denials and actions audited, sensitive staff reads audited. Typed staff names are gone from the console. Production: staff surfaces off until an identity provider is built.
- **Configuration registry** (ADR-010): versions bound to a SHA-256 of their content, approval by a second authenticated person, activation and rollback, tamper check at startup; production refuses file mode and demo-provider approvals.
- **Data ports for every hospital-sourced field** (ADR-011): visit, diagnostics, inpatient, discharge added to insurance and billing. Demo mode no longer invents values for unavailable domains.
- **Roster** (ADR-012): shifts, on-duty primary then backup, unstaffed handling, backup-before-chain, all audited.
- **Operations** (ADR-013): outcome metrics without patient text, adapter health, allow-listed JSON events, a background worker (`scripts/worker.py`).
- **Backend decision** (ADR-014): FastAPI + PostgreSQL as the target, build deferred behind explicit triggers.
- **Tests:** full suite **Ran 717 tests, OK** on the final tree (648 + 69 new: review fixes 8, staff auth 20, registry 11 + 1 production UI test, data-port domains 8, roster 15 incl. URGENT-skips-backup, concurrent escalation and Roster/Operations page renders, metrics/worker 7). `simulation.run` (rules only): **503/512 (98.2%)**, held-out 155/163, safety 110/111: byte-identical to the pre-branch commit `5929d7a`. Release gate: demo **PASSED** (development), hospital B **PASSED** (production eligibility; at runtime production also needs a registry activation by real staff).

**14 Dec 2026, branch `feat/platform-manifest-ports` (cut from `feat/patient-otp-auth` at `604e14d`; ADR-008, `PLATFORM_EVOLUTION_PLAN.md`):**
- **Baseline before any change:** `Ran 600 tests`, **FAILED (failures=1)**: `test_patient_auth.Delegations.test_expired_delegation_ends_the_session`.
  - Cause: identity resolution checked delegation expiry on the wall clock, not the auth service's clock, so the test's fixed 12-Dec clock stopped matching once the real date passed it.
  - Fixed in its own commit (`1ed3274`); production behaviour is unchanged.
- **Hospital capability manifest:** routing, roster, escalation, thresholds, follow-ups, hospital info and data-domain adapters moved out of `constants.py` into `config/hospitals/demo-hospital/manifest.json`.
  - Validated strictly; the safety floor stays in core code.
  - The parity test proves the demo manifest reproduces the old literals exactly.
  - Ten hard-coded team assignments in handlers and workflow were removed.
- **Data ports** for insurance and billing (`prototype_record`, `unavailable`, `staff_entered`): fail closed, with freshness and provenance in the staff brief.
- **Tenant binding** (`deployment_meta`, `config.activated` audit).
- **Production guard** for unapproved manifests and synthetic adapters.
- **Release gate** (`scripts/release_gate.py`): 12 conformance checks.
- **A second, fictional hospital** (`tests/fixtures/hospital_b`) runs on the same core with no code change.
- **Tests:** full suite **Ran 648 tests, OK** (600 earlier + 48 new: `test_hospital_manifest.py` 20, `test_data_ports.py` 21, `test_release_gate.py` 6, `test_patient_auth_ui.py` +1). Two existing production-configuration tests now point at the approved fixture manifest; their assertions are unchanged (`TEST_REPORT.md`). Also run: `compileall` OK; `streamlit run app.py` on a scratch DB answered `/_stcore/health` = `ok` (server start only; rendering is covered by the AppTest tests). **Not** run: the real-browser scripts, `simulation/run.py`, a live Claude call, a Docker build.
- **Release gate run:** demo manifest **PASSED** for development and **BLOCKED** for production (by design: approval `demo`, synthetic adapters). Hospital B **PASSED** for production.
- **Not done:** see ADR-008 "Consequences" and the new gaps G9–G12 below.

**12 Dec 2026, branch `feat/patient-otp-auth` (cut from `feat/mimic-data-validation` at `2bb9f61`):**
- **Patient sign-in, DEMO mode only (ADR-007, `PATIENT_AUTHENTICATION.md`):**
  - phone + one-time code + server-side session;
  - 8 preconfigured demo accounts on reserved fictional numbers; no SMS is ever sent; codes go only to the local operator (server console; optional staff-side panel locked by `ASKNONE_DEMO_OPERATOR_KEY`);
  - `PatientScope` service boundary; verified attendant delegations;
  - production refuses demo configuration and fails closed.
- **Tests:** full suite **Ran 600 tests, OK** (530 earlier + 70 new: `test_patient_auth.py` 53, `test_patient_auth_ui.py` 14, `test_patient_scope_static.py` 3). Existing tests that used the removed patient picker, the typed family name or the in-session staff console were migrated (listed in `TEST_REPORT.md`). Their assertions were kept, and the name-based cases now also assert that a name alone no longer verifies.
- **Browser (real Chrome, scratch DBs, Claude off):** `patient_auth_smoke.py` **PASSED** (12 steps: sign-in, wrong code, chat, refresh, continuity, sign-out, the old conversation unreachable, a second patient isolated, operator panel staff-side only and locked until the operator key is entered). `browser_smoke.py` and `live_update_smoke.py` **PASSED** after migrating to sign-in plus a separate staff session. `mimic_view_smoke.py` (6 steps) and `mimic_access_smoke.py` (11 steps) **PASSED** against the real import.
- **Claude:** `scripts/llm_smoke.py` was run against the live API on this machine on 12 Dec 2026, with the user's own key: **7/7 call sites passed**, synthetic text only.
- **Not built:** a production SMS adapter, the hospital identity resolver, staff authentication, a staff screen for delegations.

**12 Dec 2026, branch `feat/mimic-data-validation` (cut from `feat/mimic-dataset-integration` at `2745647`):**
- **Tests:** full suite **Ran 530 tests, OK** (494 earlier + 36 new in `tests/test_mimic_validation.py`). Two earlier assertions were deliberately changed for ADR-006: `test_mimic_ui` now expects lab values to be shown verbatim (the test was renamed from `..._no_values` to `..._lab_records_as_recorded`), and test-case creation no longer types a staff name.
- **Real data:** `scripts/validate_mimic.py` gave **46/46 checks passed** (counts only), including a fresh re-import that produced an identical mapping and an unchanged DB SHA256.
- **Browser:** real Chrome against the real import (localhost, scratch app DB): `mimic_access_smoke.py` **PASSED** (11 steps, two concurrent staff sessions plus an encounter-only and a no-identity session); `mimic_view_smoke.py` **PASSED** (6 steps).
- **Still missing:** staff authentication. The MIMIC staff identity is self-asserted (ADR-006).

**12 Dec 2026, branch `feat/mimic-dataset-integration` (cut from `integration/asknone-prototype`):**
- **Tests:** full suite **Ran 494 tests, OK**.
- **Real data:** the MIMIC-IV Demo v2.2 import was run on the official files. All 34 checksums match; 32 tables and 1,398,600 rows were imported; 0 failed checks. A rerun skipped all 32 tables as unchanged.
- **Browser:** real-Chrome `tests/browser/mimic_view_smoke.py` **PASSED** against the real import (assertions only, no screenshots).

## Prototype (Streamlit, single process)

| Capability | Status | Where / notes |
|---|---|---|
| Patient/family chat, staff console, journey map, audit view | Implemented | `app.py`, `ui/` (Streamlit; calls Python directly). Redesigned by Aahil: landing page with chat widget → full-screen app with sidebar sections. The customer picker was replaced by patient sign-in (ADR-007). Staff sections render only in sessions with no patient signed in (`ASKNONE_APP_SURFACE=all`). Streamlit **is** the frontend: there is no separate JS app and no HTTP API (ADR-004). |
| Front-door visitor chat (no patient record) | Implemented | `visitor.py`, `ui/visitor_widget.py`. Rules first (danger signs, clinical, injection), then Claude if on, screened; deterministic fallback. |
| Appointment booking against a mock timetable | Simulated | `scheduling.py`: synthetic 7-day timetable, atomic booking only after the patient confirms. No real scheduling system. |
| Demo mode (`ASKNONE_DEMO=1`) | Simulated | `demo.py`, `demo_data.py`: everyday questions answered from **invented** hospital data. The banner says so when on. Must be off outside demonstrations (ADR-004). |
| Indicative price list | Simulated | `tariff.py`: demo rates, not a quote |
| Per-message pipeline: safety ordering, ~40 intent handlers | Implemented | `asknone_hospital/agent.py` (`handle_message`) |
| Language understanding | Partial | `nlu.py`: keyword/regex only. Unfamiliar phrasings are often missed. |
| English + Hindi (Devanagari and romanised) replies | Partial | `replies.py`. Hindi has had no native-speaker or clinical review. Other languages get an interpreter handoff. |
| Emergency / danger-sign routing, including while a human owns the conversation | Partial | `nlu.py`, `safety.py`, `constants.py`. The keyword vocabulary is not clinically validated. |
| Clinical, consent, medication, financial and insurance boundaries | Implemented (rules) | See `SAFETY_AND_SCOPE.md` |
| Prompt-injection logging | Implemented | Logged only. Replies are templates, so behaviour cannot be hijacked. |
| Handoff state machine (accept → reply → return/resolve → confirm/reopen, reassign, de-duplicate) | Implemented | `storage.py`. Atomic within one SQLite file (`BEGIN IMMEDIATE` + conditional `UPDATE`). |
| SLA due times and escalation chain | Implemented | `storage.escalate_overdue`, now roster-aware (backup before chain, ADR-012). Runs on page render **and** in `scripts/worker.py` (timer or `--once`); not yet a durable job queue. |
| Roster and on-duty assignment | Implemented (demo + staff-entered shifts) | `roster.py`, `ui/roster_admin.py` (ADR-012). No hospital rostering adapter; UTC only. |
| Configuration registry (versions, approval, activation, rollback) | Implemented | `config_registry.py`, `ui/config_admin.py` (ADR-010). Production approval needs real staff identity. |
| Insights dashboard and Ask your data | Implemented (synthetic data; Claude optional) | `insights.py`, `insights_ask.py`, `ui/insights_dashboard.py`, `StaffScope.insights` / `ask_insights` (ADR-017, `INSIGHTS_DASHBOARD.md`). Read-only aggregates from request history; no message text; grounded AI wording with a deterministic fallback. Port read health process-local; no hospital time zone. |
| Operational metrics and events | Implemented | `metrics.py`, `ui/ops_dashboard.py`, `scripts/ops_report.py`, `observability.py` (ADR-013). No traces, alerting or cross-process aggregation. |
| Follow-ups (day 1/3/7/30), bill-overrun warning, system events | Simulated | `workflow.py`. Runs only on the "Run scheduler tick" button. Events are raised by hand. |
| Transcript + deterministic handoff summary | Implemented | `nlu.make_summary`, `handoffs.transcript_json` |
| Conversation context vs. persistent patient memory, with provenance | Implemented | `memory.py`, `Store.remember` / `correct_memory` / `forget_memory` |
| Doctor-approved content and review queue | Implemented (demo) | `clinical_content`. The approvers are synthetic. |
| Audit log | Implemented | `audit_events`. Writes; staff sensitive reads (patient, request, audit; de-duplicated per 15 min) and staff denials (ADR-009); MIMIC reads (ADR-006). Patient-side reads are not audited. |
| Patient isolation (cross-patient write blocked, other-patient queries refused) | Implemented (in code) | Tenant concept: one database = one hospital (below); no row-level tenancy |
| Hospital capability manifest (one core, many hospitals) | Implemented | `hospital_config/`, `config/hospitals/` (ADR-008). Strict validation: unknown keys, teams or adapters, missing or extra routes and bad SLAs are refused; the safety floor (URGENT, one named team, accept ≤ 15 min for urgent/deterioration/critical result) is enforced. The 15-min ceiling awaits clinical sign-off. The demo manifest is `demo` (invented values). Approval is self-declared: no sign-off workflow. |
| Data ports with provenance | Implemented | `ports/`. Domains: insurance, billing, visit, diagnostics, inpatient, discharge (ADR-008, ADR-011). Adapters: `prototype_record` (synthetic), `unavailable`, `staff_entered`, `synthetic_ops` and `synthea_fhir_r4` (generated synthetic sources, ADR-015; production refuses them). No real hospital adapter exists. Per-adapter read health in `ports.HEALTH` (in-process). |
| Tenant binding | Implemented (per database) | `deployment_meta.hospital_id`; another hospital's manifest gives `TenantMismatch`. Each configuration change is audited as `config.activated`. `handoff.created` records the config version and fingerprint. |
| Release gate | Implemented | `scripts/release_gate.py`, `conformance.py`: validation + adapter contracts + 12 conformance checks (+ production readiness). No LLM evaluation, no shadow comparison, no approval records. |
| Patient sign-in (phone + one-time code, server-side sessions) | Implemented (demo mode) | `asknone_hospital/auth/` (ADR-007, `PATIENT_AUTHENTICATION.md`). Covers: HMAC-stored codes; 5-min, single use, 5 attempts, 60-s cooldown, hourly/daily limits; generic answers; persistent challenges; 15-min idle / 8-h absolute sessions; logout; audit without codes. **Demo provider and demo accounts only. No SMS is sent.** |
| Member ID and date of birth check in the chat (attendants only since 22 Dec 2026; a signed-in patient is not asked) | Implemented (demo mode) | `auth/idcheck.py`, `PatientAuth.confirm_identity`, `PatientScope.send_message`, `agent._identity_turn` (ADR-018). Tested in `tests/test_identity_check.py`. Synthetic details only; no hospital source is connected; Hindi wording not reviewed. |
| Production SMS delivery | Missing (fails closed) | `SmsAdapter` interface; `SMS_ADAPTERS` is empty on purpose. Needs an approved gateway with Indian DLT registration. |
| Hospital identity source (phone → patient) | Missing (fails closed) | `HospitalIdentityResolver` raises. Needs the HIS-registered mobile numbers and their API. |
| Patient data boundary | Implemented | `auth/scope.PatientScope`: re-authenticates every call, ID ownership checks, no staff methods, denials audited. Static test: patient UI calls only scope methods. |
| Family/attendant verification | Implemented (service), no staff UI | `auth/delegations.py`: explicit delegation (permissions, expiry, revocation, audit); the agent requires it for record details. Typed-name matching removed. Delegations are created in code only. |
| Production configuration guard | Implemented | `auth/settings.validate_startup`: production refuses demo OTP or demo identities, `APP_SURFACE=all`, outbox or demo files, and a weak secret. The app stops with the reasons. |
| Staff identity and authorisation | Implemented (demo + OIDC); OIDC not configured for a hospital | `asknone_hospital/staff/` (ADR-009): directory with (issuer, subject) bindings, demo one-time codes (development only), OIDC sign-in via `st.login` + Authlib with AskNone's own claims policy, hashed sessions, `StaffScope` enforces role permissions and team scope on every staff read and action; `accepted_by_id` owner checks. Production staff surface refuses to serve until a hospital identity provider is configured. |
| Claude integration | Partial, off by default | `ASKNONE_USE_LLM=1`. Six patient-side call sites plus two Insights sites, all through `llm_client.call` (fail closed, counted, content-free logging): reply wording (`llm_writer`, Sonnet 5.5), visitor answers (`visitor`, Sonnet 5.5), intent fallback / slot pick / demo topic pick / follow-up rewrite (`llm_router`, Haiku 5.5), fact extraction (`memory`, Haiku 5.5); Insights topic pick (`insights.pick_topics`, Haiku 5.5, thinking disabled) and answer wording (`insights.answer`, Sonnet 5.5, effort low, grounded; aggregates only, ADR-017). The two Insights sites are wire-tested but have not been run against the live API. `anthropic==0.125.0` pinned. Request shapes verified against the real SDK over a mock transport (`tests/test_llm_wire.py`); IDs checked against current Anthropic docs. Run against the live API once (12 Dec 2026, `scripts/llm_smoke.py`, synthetic text): 7/7 call sites passed. Tests never call the API. Phone numbers, codes and tokens never reach a request (tested). Status visible in *Audit & boundaries*. |
| SQLite persistence + in-place migration | Implemented | `Store.init_db`, `_ensure_columns`, `_normalise_legacy`, `_migrate_reported` |
| Live updates across sessions | Implemented (polling) | `app.py` fragment polls a SQLite fingerprint every 3 s and reruns only on change (new message, ownership change, request update). Full-screen view only; the landing-page widget does not poll. Production design is SSE. |
| Reload / reconnection | Implemented | Every new session opens a fresh chat (owner, 23 Dec 2026). `Store.conversation_to_open` reopens a thread only while a staff member owns it (CLAUDE.md §5). Open requests stay owned and tracked; their thread is reached through "continue previous conversation", where a resolution is also confirmed. The new chat opens with the assistant's greeting (`agent.greet` via `PatientScope.greet`: model-written, template fallback). |
| MIMIC-IV Demo v2.2 test data (internal) | **Quarantined** (ADR-015) | The owner is not authorised to use MIMIC for AskNone. A code lock refuses every path, and local files are in `data/quarantine/`. The code and its fixture tests are kept for the governance review. History: `asknone_hospital/mimic/`, `ui/mimic_view.py`, `scripts/import_mimic.py`. Separate read-only SQLite (`ASKNONE_MIMIC_DB_PATH`); checksum-verified, re-runnable import with provenance and a counts-only report; opaque test IDs; a "coordination test case" with empty record fields links an encounter to the normal workflow. Never sent to Claude (tests). The staff view covers:<ul><li>exact-ID lookup of patients and admissions;</li><li>the admission/transfer/service/ICU journey ordered by parsed source time, with missing times last and marked;</li><li>**lab records verbatim** (result, unit, range, flag, comment; paginated; ADR-006);</li><li>records without an admission (ED-only transfers, outpatient labs);</li><li>`st.table` only, so there is no CSV download.</li></ul>See `DATASETS.md`, `MIMIC_IMPORT_GUIDE.md`. **Not**: clinical interpretation of any kind, or the full credentialed MIMIC-IV. |
| MIMIC access control | Partial | `mimic/access.py` (ADR-006): server-side grants file (`ASKNONE_MIMIC_ACCESS_FILE`, strict, deny by default), per-patient or per-admission scope enforced on every service read, and allowed/denied reads audited (opaque IDs). **Identity is self-asserted**: there is no staff authentication, so the boundary works but anyone who can open the page can claim any listed identity. Needs hospital staff SSO (OIDC + MFA) and a real assignment source. |
| MIMIC real-data validation | Implemented | `scripts/validate_mimic.py`: 46 counts-only checks over the real import (lookup, mapping, history including both discharge times, labs, orphans, authorization, isolation, re-import stability, DB unchanged) |
| Synthetic hospital environment (Synthea + operational generator, hospitals A/B, validator, journey scenarios) | Implemented (synthetic) | `synthetic_env/`, `scripts/build_synthetic_env.py`, `SYNTHETIC_ENVIRONMENT.md` (ADR-015). Not a validation of real workflows. |
| Synthetic coordination scenarios | Implemented | `synthetic_scenarios.py`: fabricated messages for the 9 coordination categories MIMIC lacks, routing enforced by tests. 2 phrasings documented as not understood (`KNOWN_GAPS`) |
| Doctor-recorded prescriptions (MOCK) | Implemented (mock data) | `prescriptions` table (additive, seeded per stage in `seed.py`), doctor-only `StaffScope.prescribe`/`stop_prescription` (`prescriptions.write`) and Staff console section (`ui/prescriptions_admin.py`), `PatientScope.list_prescriptions`; the chat reads the patient's own list back verbatim (`PRESCRIPTION_INFO`), everything else about medicines stays a clinical refusal. No HIS/pharmacy link; no treating-doctor assignment (a doctor may record for any patient). See `SAFETY_AND_SCOPE.md`. |
| Tests | Implemented | 1009 `unittest` tests (21 Dec 2026: 978 before, 31 for doctor-recorded prescriptions; earlier: 897 upstream, 8 for the Insights fixes, 7 for the widget and DemoPal work, 56 pilot safety, demo picker and booking routing) (incl. wire-level LLM tests, scenarios A-G with the model on, patient and staff sign-in, registry, roster, metrics), plus manual Playwright scripts in `tests/browser/` |
| Deployment | Partial | `Dockerfile` (not yet built), `.env.example`, `asknone_hospital/config.py` (`.env` / Streamlit secrets → env). Streamlit binds all interfaces by default: a local run is reachable on the LAN. |

## Production backend (see `BACKEND_ARCHITECTURE_AND_IMPLEMENTATION_PLAN.md`)

| Capability | Status |
|---|---|
| HTTP API contract (`/api/v1`) | **Drafted, not implemented** (9 Dec 2026): `API_REFERENCE.md` + `openapi/asknone-api-v1.yaml` (71 operations), ADR-003 Proposed. Passes `openapi-spec-validator` and `openapi/check_contract.py`. **Not yet reviewed by the frontend teammate**; no mock server. 15 open decisions (`API_REFERENCE.md` §15). |
| HTTP API implementation (FastAPI) | Planned |
| PostgreSQL schema + migrations | Planned |
| Patient OTP (production) / attendant delegation UI / staff MFA policy (provider side) / RBAC beyond roles | Planned (staff OIDC SSO itself: implemented, ADR-009) |
| Multi-hospital tenancy, departments, teams, staff directory | Partial: per-hospital manifest (teams, routing, escalation) and per-database binding exist in the prototype (ADR-008); row-level tenancy, roster/shift routing and a staff directory are planned |
| Claude Sonnet understanding and reply composition with validation and fallback | Prototype version exists (see above); production version planned |
| Layered safety (beyond keywords) | Planned |
| Durable background worker (SLA, follow-ups, integrations) | Planned |
| Real-time updates (SSE) | Planned |
| HIS/EMR, billing, TPA, LIS/RIS, pharmacy, roster adapters | Planned. No hospital interface details are available yet. |
| Notifications (SMS / WhatsApp / paging) | Planned |
| Read auditing, encryption, retention/deletion, consent records | Planned |
| Monitoring, deployment, backup/DR | Planned |

## Known gaps in the prototype logic (from the plan §B.10)

| # | Gap |
|---|---|
| G1 | A resolved handoff with no patient reply waits for confirmation forever. |
| G2 | Escalation rewrites the assignee but keeps `accepted_by`, so two people appear to own the handoff. |
| G3 | `RETURNED_TO_AI` issues waiting on the family still SLA-escalate. |
| G4 | ~~Reassignment targets free-text team names.~~ Fixed (`8cc5e5a`): only manifest teams are accepted. |
| G5 | ~~One fixed synthetic person per team.~~ Fixed by the roster (ADR-012); a team with no roster still uses its configured contact. |
| G6 | `STAGE_METRICS[8]` omits "30-day readmissions". |
| G7 | Partly fixed: staff sensitive reads are audited (ADR-009). Patient-side reads are not. |
| G8 | The transcript is copied into every handoff on every turn. |
| G9 | Some fixed reply wording names a demo desk ("I've sent this to the insurance desk") even when the manifest's team is named differently. Routing is correct; the wording is not configurable. |
| G10 | ~~Only insurance and billing go through ports.~~ Fixed (ADR-011). `last_doctor_update` stays outside on purpose (doctor-approved content). |
| G11 | "Cached value with its age stated" (architecture plan §3) is not offered: a stale value is treated as unavailable, because no reviewed English/Hindi wording exists for ages. |
| G12 | The visitor chat's prompt facts are demo-specific (only directions come from the manifest). |
| G13 | Staff-only screens (the *Patient records* section and the staff console in `app.py`) show the raw synthetic record, not the governed view, and the patient side panel labels record rows `hospital_record` although they come from `prototype_record`. Patient screens (`PatientScope.get_patient`) and demo-mode answers are governed (tested). |
| G14 | The `human.replied` audit event stores the full staff reply text. Metrics never read `details`, but the audit table itself holds message content; retention and access to it need a policy. |
| G15 | Adapter health counters and the event log are per process and not persisted. |
| G16 | MIMIC access identity (ADR-006) is still a self-asserted string inside a signed-in staff session. |
| G17 | Roster, operations, audit and demo-code times are still shown and entered in UTC. Patient and staff-console times are shown in IST since 17 Dec 2026 (see G26). |
| G19 | Each worker tick writes a `worker.tick` audit row (about 1,440 a day at a 60 s interval); audit retention is not defined. |
| G20 | **Closed 15 Dec 2026**: `browser_smoke.py` and `live_update_smoke.py` sign staff in through the test identity provider and passed in real Chrome. |
| G21 | Login CSRF: Streamlit 1.54 does not bind the OAuth state to the browser; mitigated by the account confirmation step, not eliminated. Signing out of AskNone does not sign out of the identity provider. |
| G22 | OAuth state is held in process memory: the staff surface needs a single replica or sticky sessions. The Streamlit login cookie has no `Secure` flag, so TLS and HSTS must be enforced at the proxy. |
| G23 | The patient sign-in screen's staff entry is still labelled "(not authenticated)" on the local `all` surface, although the staff sections behind it now require staff sign-in. The label is kept because browser scripts select it; the wording needs a follow-up. |
| G24 | The synthetic hospitals' patient records are the eight core demo patients, relabelled and cleared in scratch databases by `synthetic_env.environment.prepare`. The conformance gate's own scratch databases keep the demo values; it checks that they never show for a non-available domain. |
| G25 | One adapter per domain: an OPD queue feed cannot sit beside FHIR-backed visits (proposal in `SYNTHETIC_ENVIRONMENT.md` §7). |
| G26 | The display time zone is AskNone's single local zone (`scheduling.IST`), not a per-hospital setting. Both demo hospitals are Indian; a hospital in another zone needs a manifest time-zone field (and slot generation in that zone) before go-live. |
| G18 | The reply wording for an unavailable domain ("… status: not available to me") has no native-speaker review in Hindi. |

## Documentation drift

Fixed on 7 Dec 2026:
- The "no LLM" wording in `ARCHITECTURE.md`, `LIMITATIONS.md`, `MODEL_SELECTION.md`, `REQUIREMENTS_TRACEABILITY.md` and `TEST_REPORT.md` now describes the optional extractor.
- Test counts updated to 263.
- `TEST_REPORT.md` now opens with the current baseline and keeps the 3 Dec report as history.

Fixed on 11 Dec 2026 (integration): test count 263 → 462 in `CLAUDE.md`, `TEST_REPORT.md`; Claude rows above; `MODEL_SELECTION.md` no longer says `anthropic` is uninstalled. The `llm_router` docstrings say "only the message text is sent", which is true for the routers; the **writer** sends the record-derived draft and the transcript (see `SECURITY_AND_PRIVACY.md` §3).

Fixed on 14 Dec 2026:
- `ARCHITECTURE.md` still said the only LLM code was an optional extractor "never run against the live API". It now describes the six call sites and the manifest/ports.
- The status header's "600 tests, OK" was no longer true on 14 Dec (one clock-dependent failure, fixed).

Record new drift here as it is found.

## External dependencies (hospital-provided; blocking real use)

- HIS/EMR vendor, interface type, sandbox credentials
- Patient identifier and authoritative phone number, and an API to look them up (blocks production sign-in)
- Approved SMS gateway, sender ID and DLT template registration (blocks production sign-in)
- Attendant authorisation procedure (who verifies an attendant, with what evidence, for how long)
- Help-desk process for unknown, ambiguous or changed mobile numbers
- Department and staff directory, on-duty roster, escalation matrix, SLA policies
- Emergency protocol text
- DPA and sub-processor approval (including Anthropic) and the data-residency decision
- Clinical-governance sign-off on safety rules and templates; Hindi review
- Hosting location

The full checklist is in the plan §P.
