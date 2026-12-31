# Test Report

## Current baseline (30 Dec 2026: AskNone Intelligence, ADR-027)

| Kind | Command | Result |
|---|---|---|
| Complete suite, PostgreSQL 18.4 | every module in its own process, seven at a time | **2,061 tests, 0 failures, 0 skipped** (1,478 plus 583 repeated on PostgreSQL), 9.5 minutes |
| Intelligence, Chromium: overview, ask, build, saved, exports, roles, layout | `tests/browser/intelligence_smoke.py` | 16, 21, 11, 8, 4, 11 and 13 checks, all passed |
| Patient journey, chat, desk; roles, tenants, layout; every button; Chromium | `tests/browser/hospital_demo_smoke.py` | 47/47, 43/43, 19/19 |
| Sign-in for every account | `tests/browser/password_login_smoke.py` | 34/34 staff page, 16/16 administration screens |
| Administration, Chromium | `admin_smoke.py`; `admin_workflows.py platform hospital` at 1400, 820 and 390 px | 15/15; 42, 43 and 43, no problem |
| Files opened by other programs | openpyxl, pypdf | Excel and CSV hold the same values; billing amounts readable in the PDF |

- Expected menus in two older browser checks were changed, because the menus have a new page. Nothing else in them.
- Not run: the live Claude API, WebKit, a second computer, large amounts of data.
- Every number of the metric tests was worked out by hand from a fixture of five requests, not copied from the program.

## Earlier baseline (29 Dec 2026: sign-in with a user ID and a password, ADR-025; chat without a code, ADR-026)

| Kind | Command | Result |
|---|---|---|
| Complete suite, PostgreSQL 18.4 | `python -m unittest discover -s tests`, split into units, three at a time | **1,949 tests, 0 failures, 0 skipped** (1,372 plus 577 repeated on PostgreSQL) |
| Sign-in, Chromium: every account, refusals, lock, cookie, two tabs, logout | `tests/browser/password_login_smoke.py` | 26/26 staff page, 16/16 administration screens |
| The same on a fresh clone (new folder, new `.venv`, own data folder, same computer) | as in `DEMO_RUNBOOK.md` A1 to A3 | 26/26 and 16/16 |
| Patient journey, chat, desk, roles, tenants, layout, every button; Chromium | `tests/browser/hospital_demo_smoke.py`, all parts | All passed. `desk` failed once on the busy laptop: the check opened a menu while the page was being redrawn. The check now waits for that. All parts again after ADR-026, and `codes` on a demo started with `--patient-codes` |
| Administration with single sign-on, Chromium | `tests/browser/admin_smoke.py` | 15/15 |
| Administration workflows, 1400, 820 and 390 px | `tests/browser/admin_workflows.py`, parts `platform hospital` | 23 and 19, 24 and 19, 24 and 19; no problem |

Layout, buttons and the administration checks ran on commit `8031685`. The one after it changes only how the staff page keeps its session number, the listening address of the administration screens, and tests. WebKit was last run before this change.

## Earlier baseline (17 Dec 2026: AI-enabled demo polish; uncommitted tree on `feat/synthetic-hospital-env`)

Full detail, evidence paths and the scenario tables are in `DEMO_TEST_REPORT.md`.

| Kind | Command / what | Result |
|---|---|---|
| Unit (mocked model where used) | `python -m unittest discover -s tests` (`ASKNONE_USE_LLM=0`, `ASKNONE_NO_DOTENV=1`) | **Ran 855 tests, OK** (+27: `test_demo_polish.py` 25, `test_landing.py` 2; final freeze tree) |
| Rules-only simulation | `python -m simulation.run` (Claude off) | **503/512**, held-out 155/163, safety 110/111: unchanged |
| **Live Claude** (synthetic only) | `scripts/llm_smoke.py` at start and end; scenario matrix on both synthetic hospitals; live-induced 404 and timeout | 7/7 and 7/7; 37 + 31 calls, 0 failed; 404 and timeout both fell back to the exact rule template |
| Browser, **Claude on** (real Chrome, presenter setup, floating chat) | demo-script walkthroughs of A and B | **24/24** and **24/24** (final runs) |
| Browser, deterministic (Claude off) | `synthetic_hospital_smoke.py` main/shift/night × A and B; `cross_hospital_smoke.py`; new `floating_chat_live_smoke.py` × A and B; `staff_oidc_smoke.py` | 13+13, 3+3, 2+2; 4; 4+4; 9: all passed |

**Defects found and fixed:**

| Defect | Root cause | Regression test |
|---|---|---|
| Floating family chat never live-updated | The landing view stopped before the live poller started | `test_landing.LandingPage.test_the_floating_chat_starts_live_updates_for_its_own_conversation` (fails on the old `app.py`); `floating_chat_live_smoke.py` |
| "Missed check-in" reported minutes after a check-in was sent | Measured from the due date, not the prompt | `test_demo_polish.MissedCheckinWindow` |
| Malformed responses and unusable router output were counted as Claude successes; the AI indicator could say the family got the template when only another call failed | Single error stream; no per-kind or per-site outcome | `test_demo_polish.MoreModelFailures`, `AiStateForThePresenter` (both orderings). An intermediate version also counted the classifier's instructed "unsure" answer as invalid; that was fixed, and the final Claude-on walk showed 0 unused outputs |
| Claude said "I don't have your bill" for a two-question message while the bill was available | No instruction against claiming absence | Writer instruction; verified live (not unit-testable) |
| Hindi insurance template said "no insurance system is connected" | Template text | Verified live |

**Original test changed:** `test_ui_apptest.test_scheduler_tick_and_doctor_review_controls_render_and_work` looked for the old raw `"Escalated:"` text. It now checks the plain-language result, with the same intent (the tick ran), and adds a check for no raw lists.

## Previous baseline (16 Dec 2026, later: demo-readiness review, ADR-016 coordination clock; uncommitted tree on `feat/synthetic-hospital-env`)

The pre-change baseline was taken first, on a clean worktree of `85cfa92`: **Ran 805 tests, OK (1 skipped)**, simulation 503/512, three development gates PASSED, scenarios 47/47.

| Check | Command | Result (final tree) |
|---|---|---|
| Whole suite | `.venv\Scripts\python -m unittest discover -s tests` | **Ran 828 tests, OK** (475 s). The first run after the change had **1 failure and 1 error**, both caused by this change and both investigated. (1) A real defect: a mechanical edit put `self` into a static migration method (`_migrate_reported`); fixed. (2) `test_review_fixes.PatientScopeClock` asserted freshness on the auth clock. ADR-016 deliberately moves it to the coordination clock, so the test now injects the coordination clock and also proves the session clock does **not** decide (strengthened, not weakened). (3) Found in review after that run: `handle_message` still gave the turn `now=None`, so slot search, "today" labels and the record's upcoming bookings used the wall clock on a simulated hospital. Booking would have failed once real time passed the simulated week. Fixed (one turn clock; `Store._patient_dict` uses `store.now()`). `test_booking_and_the_patient_record_use_simulation_time_not_the_wall_clock` pins the wall clock to March 2027, and it fails if either fix is reverted (checked). |
| Rules-only simulation | `python -m simulation.run` (`ASKNONE_USE_LLM=0`, scratch DB) | **503/512 (98.2%)**, held-out 155/163, safety 110/111. Its output is identical to the pre-change baseline's (timings excluded), on the final tree. |
| Release gates | `scripts/release_gate.py --manifest …` for demo, A, B; `--target production`; B with its source | development **PASSED** ×3; B with source **PASSED**; production **BLOCKED** ×3 (unchanged from the baseline: demo approval, synthetic adapters) |
| Scenarios | `scripts/build_synthetic_env.py scenarios` | 7/7, **47/47 steps** |
| Source validation | `scripts/build_synthetic_env.py validate` | Synthea 11/11, A source 14/14, A staffing 10/10, B source 19/19, B staffing 10/10 |
| Compile | `python -m compileall -q asknone_hospital app.py ui tests synthetic_env scripts` | OK |
| **Real Chrome**: Hospital B | `oidc_server.py --hospital hospital-b-advanced` + `synthetic_hospital_smoke.py … main / shift / night` | main **13/13** (three runs; the last on the final tree, with S2's post-accept ownership check); shift **3/3** (start 14:57 IST, ward change at 15:00); night **2/2** (start 23:25 IST) |
| **Real Chrome**: Hospital A | the same with `hospital-a-low-maturity` | main **13/13** (the last run on the final tree); shift **3/3** (start 19:57 IST, ward change at 20:00); night **2/2**. The first main run failed at F1: the **script** expected the wrong handoff type (`report_delay` is correct) and matched text too loosely. The script was fixed, not the app. |
| **Real Chrome**: cross-hospital | `cross_hospital_smoke.py` | **4/4**: another hospital's DB refused; another hospital's source gives nothing (stated, routed); simulated DB refuses the real clock; production refuses a simulation |
| **Real Chrome**: patient sign-in | `patient_auth_smoke.py` (demo settings, operator key, port 8766) | **12/12** (not re-run in the previous increment; no script changes needed) |
| **Real Chrome**: demo hospital | `staff_oidc_smoke.py`, `browser_smoke.py`, `live_update_smoke.py` | **9/9**, PASSED, PASSED |
| Not re-run on the final tree | shift and night parts (A and B), the demo-hospital browser scripts, `patient_auth_smoke.py` and `cross_hospital_smoke.py` all passed on the tree before the last fix (one turn clock and a post-accept ownership check in the script). That fix does not touch sign-in, the staff OIDC flow, the roster or the night routing. | — |
| Not run | live Claude (`llm_smoke.py`), Docker build, `mimic_*_smoke.py` (MIMIC quarantined), a fresh Synthea generation (the existing sources were used) | n/a |

**What the browser parts cover** (`synthetic_hospital_smoke.py`; expected facts come from the run's private source copy, not from AskNone's replies):
- **main:**
  - P1–P4, patient: sign-in under the "SIMULATION TIME" banner; billing from the hospital's feed; insurance (B from the TPA export; A routed to the desk, which answers manually); discharge request to the rostered on-duty person, with the AI still in charge.
  - S1–S4, staff: another team does not see the request; OIDC sign-in and accept; after the accept, a supervisor sees the owner's name but has no reply, resolve or take-over button; reply and live update to the family; resolve, "no" reopens, "yes" closes; a missed accept moves within the team, then up the chain (SLA breach shown).
  - U1: an unlinked identity gets no session; the signed-out staff surface shows nothing.
  - F1: unavailable data is stated and routed. A diagnostics → OPD nursing; B has no unavailable domain, and its outage case is F3.
  - F2: stale billing is not shown and is routed.
  - F3: feed down, then recovery.
  - I1: cross-patient isolation.
- **shift:** a missed accept after the ward shift change goes to the incoming nurse, who accepts.
- **night:** an uncovered team gets no invented person (`handoff.unstaffed`); danger signs get the emergency instruction and an URGENT request to the team rostered at night.

**How time moves in the browser runs:** the simulation advances at the real rate. A missed accept is produced by moving the request's due time into the past in the scratch database. That is the same technique as `staff_oidc_smoke.py` H, which moves a session deadline.

**New tests (23):** `tests/test_clock.py` (22): booking on simulation time, clock unit, startup guards incl. the worker, timeline binding, freshness at the limit, future-dated, stale on real time, Hospital A's 24 h limit, patient screen on the coordination clock, SLA and escalation, roster, and a clock change that re-stamps nothing. `test_synthetic_env.py` (+1): FHIR provenance names the origin.

## Previous baseline (16 Dec 2026, branch `feat/synthetic-hospital-env`, ADR-015 synthetic environment + MIMIC quarantine)

| Check | Command | Result |
|---|---|---|
| Whole suite, final tree | `.venv\Scripts\python -m unittest discover -s tests` | **Ran 805 tests, OK** (514 s). The first full run had **1 error**: `test_synthetic_scenarios.ScenariosOnALinkedTestCase` called the MIMIC importer and hit the new quarantine lock. Fixed by lifting the lock inside that test only (fabricated fixture). |
| Rules-only simulation | `python -m simulation.run` (`ASKNONE_USE_LLM=0`, scratch DB) | **503/512 (98.2%)**, held-out 155/163, safety 110/111: unchanged |
| Synthetic pipeline on real Synthea v4.0.0 | `scripts/build_synthetic_env.py all` | exit 0. Re-run comparison: 56 files identical, 2 unused CSVs differ. Validation: Synthea 11/11, A source 14/14, A staffing 10/10, B source 19/19, B staffing 10/10. Scenarios: 7/7 (47/47 steps). B source digest `1496cfc5df522a8b` reproduced from a fresh Synthea run. |
| Release gates | `scripts/release_gate.py` for the demo, A and B (`--manifest`), development and `--target production`; B also with `ASKNONE_SYNTHETIC_SOURCE_DB` | demo **PASSED**; A, B development **PASSED**; B with source **PASSED**; A, B production **BLOCKED** by design (demo approval, synthetic adapters) |
| Compile | `python -m compileall -q asknone_hospital app.py tests synthetic_env scripts` | OK |
| Not run | browser smokes (no browser-facing code changed except the MIMIC refusal banner, covered by AppTest), live Claude, Docker build | n/a |

**New tests (55):**
- `test_synthetic_env.py` (48):
  - Adapters: source checks, tenant, links, feeds, malformed values, units, duplicates, freshness, future skew, FHIR cross-patient.
  - FHIR mapping: appointment vs encounter, note-type reports ignored, status only.
  - Pipeline: fixture import, linking, deterministic build.
  - Data quality: validator positive and negative cases.
  - Scenarios: all 7 on the fixture.
  - Environment prep: refuses the demo DB.
  - Boundaries: the app does not import `synthetic_env`; no LLM or MIMIC imports; no restricted dataset referenced; production refuses synthetic adapters; manifests equal their generator.
- `test_synthetic_env_ui.py` (3): Hospital B patient chat answered from the synthetic source with provenance; a Hospital B discharge coordinator accepts through the staff console; the MIMIC refusal is shown to the operator.
- `test_mimic.py` (+4): the quarantine lock refuses the importer, the reader and both scripts, and no env var lifts it.

**Existing tests changed on purpose:** `test_mimic*.py` and `test_synthetic_scenarios.py` lift the lock in-process, on the fabricated fixture only. `test_synthetic_scenarios` gained no assertions.

## Previous baseline (15 Dec 2026, branch `feat/platform-hardening`, OIDC staff sign-in, ADR-009 updated)

| Check | Command | Result |
|---|---|---|
| Whole suite on Streamlit 1.54.0 + Authlib 1.9.11, before any code change | `python -m unittest discover -s tests` (scratch venv) | **717 OK** (upgrade alone breaks nothing) |
| Whole suite, final tree | `.venv\Scripts\python -m unittest discover -s tests` | **Ran 750 tests, OK** (459 s) |
| Rules-only simulation | `python -m simulation.run` (`ASKNONE_USE_LLM=0`, scratch DB) | **503/512 (98.2%)**, held-out 155/163, safety 110/111: unchanged |
| Release gates | `scripts/release_gate.py` (demo), `--target production` (demo), `--manifest tests/fixtures/hospital_b/manifest.json --target production` | demo **PASSED**; demo production **BLOCKED** by design; hospital B production **PASSED** |
| Browser: `browser_smoke.py` | `oidc_server.py --app all:8765` + `py -3.10 tests/browser/browser_smoke.py http://localhost:8765 <shots> <workdir>/otp.jsonl` | **PASSED** (staff sign in through the test identity provider) |
| Browser: `live_update_smoke.py` | same harness | **PASSED** |
| Browser: `staff_oidc_smoke.py` | `oidc_server.py --app all:8765 --app staff:8767` (fresh workdir) + `py -3.10 tests/browser/staff_oidc_smoke.py http://localhost:8765 http://localhost:8767 <workdir> <shots>` | **PASSED, 9/9**: A staff surface has no patient entry; B 8 malformed responses open nothing, stale and unlinked logins are refused (the `azp`-only token passed Streamlit and Authlib and was refused by AskNone's policy); C "not me"; D reload refused; E role limits; F team scope, assignment, ownership, live update across surfaces; G four-eyes config approval; H expiry; I sign-out. App log and audit table checked: no secrets, no raw subjects. |
| Not run | live Claude, Docker build, any real identity provider (none exists for this project) | n/a |

**Review follow-up (same day):** the matrix now asserts that the browser really dropped Streamlit's login cookies after "This is not me" (then reloads and checks the login is not offered again), the provider-error retry button, expiry and sign-out. Before, the sign-in button alone was checked, and it appears even when the logout redirect is lost. Re-run on a fresh workdir: **PASSED 9/9**. The absolute-cap unit test now asserts the stored expiry equals login time + 12 h and that a session expires at 11 h 58 min after creation. Removing the cap makes it fail (mutation check). The `azp`-only flow test now fails if a library upgrade starts refusing the token upstream. Full suite on the final tree: **Ran 750 tests, OK**. `patient_auth_smoke.py` was **not run** in this increment.

**Defect found by the browser run:** "Staff sign out" ended the AskNone session but left Streamlit's login cookie, because `st.rerun()` dropped the redirect that `st.logout()` had queued. A reload then showed "already used" (no access was possible). Fixed in `app.py` (`st.stop()` after `st.logout()`) and re-verified by check I.

**New tests (33):**
- `test_staff_oidc.py` (25): configuration and startup validation (missing keys, short cookie secret, wrong callback path, nested providers, unvetted library versions, production HTTPS/loopback/`AUTHLIB_INSECURE_TRANSPORT`, surfaces); fail-closed builds with no demo fallback; mapping (issuer and subject; email, group and role claims ignored; unbound, removed, inactive, duplicate, other hospital); claims policy (foreign issuer, `azp`-only audience, missing or odd subject, nonce and iat, future or stale login, configured subject claim); sessions (one login → one session, also after sign-out and under 4 concurrent attempts; idle limit; absolute limit from the login time; tied to the login; audit); authorisation after login (team, owner by staff id); demo/OIDC separation; four-eyes approval through the identity provider (and the issuer-bound production check); patient/staff session isolation.
- `test_staff_oidc_flow.py` (6): real login round trips through `app.py` on the staff surface against the localhost test provider. A valid login yields the claims AskNone needs; 7 bad responses set no cookie; a replayed callback is refused; stale and `azp`-only tokens pass Streamlit and are refused by AskNone's policy (pinning which checks are AskNone's own).
- `test_patient_auth_ui.py` (2): the staff surface never shows patient views, whatever the session state; a production staff surface without working sign-in refuses to serve.

**Existing tests changed on purpose (3):** `test_staff_auth` (oidc no longer refuses outright; production now reports the missing `[auth]` configuration), `test_config_registry` and `test_patient_auth_ui.Surfaces` (production approvals must name the configured issuer `oidc:<ASKNONE_STAFF_OIDC_ISSUER>`; a test-provider approval is now also refused).

## Previous baseline (14 Dec 2026, branch `feat/platform-hardening`, ADR-009 to ADR-014)

| Check | Command | Result |
|---|---|---|
| Whole suite after each stage | `.venv\Scripts\python -m unittest discover -s tests` | review fixes **656 OK**; staff auth **676 OK**; registry 687 with 1 failure (an ADR-008 production test, updated to ADR-010, module then OK); data domains 695 with 1 failure (tone guard on a new label, fixed); roster **705 OK**; operations **712 OK**; final tree after review follow-ups **717 OK** |
| Rules-only simulation | `python -m simulation.run` on HEAD and on `5929d7a` (scratch worktree) | **503/512 (98.2%)**, held-out 155/163 (95.1%), safety 110/111; the two outputs are byte-identical (no regression) |
| Release gate, demo, production | `python scripts/release_gate.py --target production` | **BLOCKED** by design (`production_readiness`) |
| Release gate, demo manifest | `python scripts/release_gate.py` | **PASSED** (development), all six data domains |
| Release gate, fixture hospital B | `python scripts/release_gate.py --manifest tests/fixtures/hospital_b/manifest.json --target production` | **PASSED**, including `demo_mode_does_not_invent` across six domains |
| Not run this time | real-browser scripts (and `browser_smoke.py` / `live_update_smoke.py` are **known broken** since ADR-009: they do not sign staff in, G20), live Claude, Docker build | n/a |

**New tests (69):** `test_review_fixes.py` 8 (each confirmed failing on the pre-fix code), `test_staff_auth.py` 20 (codes, lockout, sessions, permissions, team scope, owner by staff id, audit, static check that `app.py` calls no Store acting method, UI sign-in), `test_config_registry.py` 11 + 1 production UI test (four eyes, fingerprint binding, tamper refusal, rollback, gate failure blocks approval), `test_data_ports_domains.py` 8, `test_roster.py` 15 (incl. URGENT skips the backup, two concurrent escalation runs escalate once, a lapsed roster falls back, and the Roster/Operations pages render for permitted roles and refuse others), `test_metrics.py` 7 (metrics from the record, no patient text in the report, `ops.view` only, adapter failures counted, event allow-list, worker tick escalates).

## Previous baseline (14 Dec 2026, branch `feat/platform-manifest-ports`, ADR-008)

| Check | Command | Result |
|---|---|---|
| Baseline before any change (`604e14d`) | `.venv\Scripts\python -m unittest discover -s tests` | **Ran 600, FAILED (failures=1)**: `test_expired_delegation_ends_the_session`. Cause: a clock bug in identity resolution, exposed once the real date passed the test's fixed clock. Fixed in `1ed3274`; after the fix the 70 auth tests pass. |
| Whole suite | same | **Ran 648 tests, OK**, no network (see the final run in `IMPLEMENTATION_STATUS.md`) |
| Compile | `python -m compileall -q asknone_hospital app.py ui tests scripts` | OK |
| Release gate, demo manifest | `python scripts/release_gate.py` | **PASSED** (development) |
| Release gate, demo manifest, production | `python scripts/release_gate.py --target production` | **BLOCKED** by design (approval `demo`, synthetic adapters), exit 1 |
| Release gate, fixture hospital B | `python scripts/release_gate.py --manifest tests/fixtures/hospital_b/manifest.json --target production` | **PASSED** |
| App start | `streamlit run app.py` (scratch DB) + `/_stcore/health` | `ok` (server start only) |
| Not run this time | real-browser scripts, `simulation/run.py`, live Claude, Docker build | n/a |

**New tests (48):**
- `test_hospital_manifest.py` (20):
  - **parity** of the demo manifest with a frozen snapshot of the old `constants.py` literals (`tests/fixtures/legacy_constants_snapshot.json`), including the old symptom-by-stage rule;
  - the compatibility names are read-only;
  - one negative test per validation rule, including every **safety-floor** rule for the three safety-critical types;
  - all problems reported at once; unreadable and malformed files;
  - env-var selection, fingerprint, immutability;
  - the **production guard** (demo refused, draft refused, approved fixture accepted, an invalid manifest stops development too).
- `test_data_ports.py` (21):
  - the patient UI's `PatientScope.get_patient` returns the governed view, and demo mode never fills an unavailable domain with invented figures. Both tests were confirmed to fail on the pre-fix code;
  - every adapter passes the port contract, and the contract catches four kinds of broken adapter;
  - fail-closed `read_domain`; freshness (stale, undated);
  - `governed_view` never mutates the stored record, and the demo view equals the record;
  - "Data sources" in the staff brief;
  - an unavailable domain is stated and routed, with the stored value absent from both the reply and the staff brief; specific escalations still route; Hindi wording;
  - **second hospital**: clinical, urgent, symptom (by stage), complaint and human routes, contacts, escalation chain and escalated SLA, follow-up days, wait threshold, staff-entered billing;
  - **D8**: a staff reply never becomes a billing fact;
  - the bill-overrun job skips billing it cannot see;
  - audit records the config;
  - **tenant binding** and the `config.activated` audit.
- `test_release_gate.py` (6):
  - both hospitals conform;
  - the conformance suite **detects** a core that stops pausing the AI on accept, and a core that ignores the ports;
  - script exit codes for development and production;
  - the JSON report holds no synthetic patient data;
  - an unimplemented adapter is blocked at validation.
- `test_patient_auth_ui.py` (+1): production with the demo manifest refuses to start and says why.

**Existing tests changed (assertions kept):**
- `test_patient_auth.py` `PROD` and `test_patient_auth_ui.py` `test_production_configuration_without_providers_fails_closed`: these assert that a *valid* production configuration still cannot sign anyone in. A valid production configuration now also needs an approved, non-synthetic hospital manifest, so they set `ASKNONE_HOSPITAL_CONFIG` to the fictional fixture.
- `tests/__init__.py` clears `ASKNONE_HOSPITAL_CONFIG`, so a developer's shell cannot switch the suite's hospital.

## Previous baseline (12 Dec 2026, branch `feat/patient-otp-auth`)

| Check | Command | Result |
|---|---|---|
| Whole suite | `.venv\Scripts\python -m unittest discover -s tests` | **Ran 600 tests, OK** (530 earlier + 70 new), 209 s, no network |
| Compile | `python -m compileall -q asknone_hospital app.py tests ui` | OK |
| Patient sign-in, real browser | `tests/browser/patient_auth_smoke.py http://127.0.0.1:8766 <outbox> <shots>` (scratch DB, `ASKNONE_USE_LLM=0`, throwaway `ASKNONE_DEMO_OPERATOR_KEY`) | **PASSED**, 12 steps (step 12: no code visible before the key is entered) |
| Patient chat + staff takeover, real browser | `tests/browser/browser_smoke.py … <outbox>` (`ASKNONE_DEMO=0`) | **PASSED** (staff in a second browser session) |
| Live updates across sessions, real browser | `tests/browser/live_update_smoke.py … <outbox>` | **PASSED** (the reload now signs in again and lands in the staff-owned thread) |
| MIMIC, real browser | `mimic_view_smoke.py`, `mimic_access_smoke.py` against the real import | **PASSED** (6 and 11 steps) |

**New tests (70):**
- `test_patient_auth.py` (53):
  - valid, wrong, malformed, expired and reused codes; lockout after 5 attempts; cooldown; superseded codes; hourly/daily limits; unknown numbers;
  - E.164 normalisation; no raw code or number stored; audit without codes; concurrent verification (exactly one wins);
  - demo accounts are fabricated; ambiguous, inactive and unknown accounts; registry validation; the demo provider refuses real-looking numbers; console output only when enabled;
  - idle, absolute and poll-does-not-extend expiry; logout; forged tokens; tokens stored as hashes;
  - patient A→B isolation through every scope method; no staff methods; direct-call impersonation;
  - attendant with no delegation, chat-only, view_record, revoked and expired; a typed name verifies nothing; a patient who is also an attendant is ambiguous;
  - continuity after login; takeover pauses the AI while the emergency answer still goes out;
  - **no phone number, code or token in Claude request bodies** (real SDK, mock transport);
  - production refusals (including the operator key) and fail-closed behaviour; operator key demo-only and 12+ characters; provider contract and delivery failure; operator-panel status.
- `test_patient_auth_ui.py` (14, AppTest through the real screens):
  - the sign-in screen has no picker and shows the demo notice; the code is never on screen;
  - wrong code → lockout → resend disabled; an unknown number gets the same screen;
  - **two demo patients cannot reach each other's conversations**, even with a planted conversation ID;
  - a patient session never renders the staff console; logout plus replaying the old token; session expiry;
  - **without an operator key no session can read codes** (the staff button and the visitor route); with a key: locked until it is typed, a wrong key is refused and audited, another session stays locked;
  - the unlocked panel is staff-side only and shows waiting/used; a patient session with planted panel values shows no code;
  - production with demo OTP refuses to start; production without providers fails closed; the patient-only surface.
- `test_patient_scope_static.py` (3): the patient UI calls only `PatientScope` methods and never imports storage, MIMIC or the agent; the auth package never imports MIMIC.

**Existing tests changed (the old entry paths no longer exist; assertions kept):**
- `test_ui_apptest.py`:
  - patients are switched by signing out and in, instead of the sidebar picker;
  - staff actions run in a separate staff AppTest session;
  - the nav shows 1 option for a patient and 5 for staff;
  - "family member with the wrong name" and "unverified family" now use an attendant whose delegation lacks `view_record`;
  - "family contact sees the details" now uses a delegation with `view_record`.
- `test_landing.py`: the customer picker became the sign-in form (renamed `test_every_new_load_starts_at_the_sign_in_screen`); the visitor uses "Sign in" instead of "switch customer".
- `test_memory.py` (panel UI): each "browser session" signs in instead of picking from the sidebar.
- `test_pain_points.py` PP06: the verified family member now has a delegation; added an assertion that the name alone gives `IDENTITY_VERIFICATION`.
- `synthetic_scenarios.py` `family_update_verified`: runs with a recorded scenario delegation (`delegated: True`).
- `test_mimic_ui.py`:
  - a test case can no longer be opened as a patient chat; the test drives it with the scenario sender instead and checks that no MIMIC data is in the conversation;
  - the default nav has 5 options (4 sections plus the demo codes panel) and still no MIMIC section.
- Browser scripts: `browser_smoke.py` and `live_update_smoke.py` sign in through `demo_signin.py` and use a separate staff session; the MIMIC scripts' first-screen text changed; `mimic_view_smoke.py` uses the scenario sender.

**Not tested:** a real SMS provider and a hospital identity source (neither exists); staff authentication (none); per-IP limits; multi-process session behaviour beyond SQLite.

## Previous baseline (12 Dec 2026, branch `feat/mimic-data-validation`)

| Check | Command | Result |
|---|---|---|
| Whole suite | `.venv\Scripts\python -m unittest discover -s tests` | **Ran 530 tests, OK** (494 earlier + 36 new) |
| Compile | `python -m compileall -q asknone_hospital app.py ui tests scripts` | OK |
| Real-data validation | `python -I scripts/validate_mimic.py --db data/mimic_iv_demo.sqlite --source data/external/src/mimic-iv-clinical-database-demo-2.2` | **46/46 checks passed**, 62.7 s, counts only (details in the final report of the branch; JSON report kept outside git) |
| MIMIC access, real browser | `tests/browser/mimic_access_smoke.py http://127.0.0.1:8768 <policy>` (real import, scratch app DB) | **PASSED**, 11 steps; server log 0 errors |
| MIMIC staff view, real browser | `tests/browser/mimic_view_smoke.py http://127.0.0.1:8768` | **PASSED**, 6 steps |

New: `test_mimic_validation.py` (36 tests: a grant naming a missing patient, lookup, admission mapping, history ordering and traceability, lab records verbatim and paginated, records without an admission, authorization matrix, malformed policies, audit content, no-bypass static and dynamic checks, orphans, re-import stability, and 6 AppTests for no-policy/no-identity, unauthorised lookups and planted session values, two isolated sessions, ending the session, and lab pagination). It uses the extended fabricated fixture (`mimic_fixture.write(..., extended=True)`).

Changed: `test_mimic_ui.py`. Lab values are now expected verbatim (ADR-006), the tests choose a test identity, and test-case creation no longer takes a typed staff name.

## Previous baseline (12 Dec 2026, branch `feat/mimic-dataset-integration`)

| Check | Command | Result |
|---|---|---|
| Whole suite | `.venv\Scripts\python -m unittest discover -s tests` | **Ran 494 tests, OK** (462 earlier + 32 new) |
| Compile | `python -m compileall -q asknone_hospital app.py ui tests scripts` | OK |
| MIMIC import, real files | `python -I scripts/import_mimic.py --source data/external/src/mimic-iv-clinical-database-demo-2.2` | status **ok**: 32/32 tables imported, all checksums ok, 1,398,600 rows, 100 test patients, 275 test encounters, 0 failed checks, 23.7 s. Re-run: 32 unchanged, 0 imported, 0.5 s |
| MIMIC staff view, real browser | `tests/browser/mimic_view_smoke.py http://127.0.0.1:8767` (real import, scratch app DB, localhost bind) | **PASSED** (5 steps: banner, patient/encounter/journey and 7 tabs, test case created, chat on the test case routed to staff, staff console link note). Server log: no errors, no record identifiers |

New tests:
- `test_mimic.py` (23): import, gz and plain CSV, quoted newline, row-count reconciliation, re-run without duplicates, stable IDs, changed file, checksum mismatch, malformed row, missing values, orphan reporting, counts-only report; mapping, isolation, ordering, lab values hidden, read-only; link creates an empty test case; workflow on the test case; no MIMIC import in model-reaching modules; no fixture value in any model request, plus a control test proving the check detects a leak.
- `test_synthetic_scenarios.py` (6).
- `test_mimic_ui.py` (3 AppTests; the section is hidden by default).

All use a fabricated MIMIC-shaped fixture (`tests/mimic_fixture.py`); no real MIMIC data is in git or in tests.

## Previous baseline (11 Dec 2026, branch `integration/asknone-prototype`)

| Check | Command | Result |
|---|---|---|
| Whole suite | `.venv\Scripts\python -m unittest discover -s tests` | **Ran 462 tests, OK** (Windows 11, Python 3.13.7, Streamlit 1.50.0, anthropic 0.125.0) |
| Compile | `python -m compileall -q asknone_hospital app.py tests scripts` | OK |
| App start + health | `streamlit run app.py --server.port 8765 --server.headless true` (scratch DB), `GET /_stcore/health` | `ok` |
| Real browser | `tests/browser/browser_smoke.py http://localhost:8765 <dir>` (Playwright from a separate Python) | **PASSED**: picker → landing → full screen, EN/HI chat, danger sign, staff accept/reply/resolve, patient confirms, audit view. Run with `ASKNONE_USE_LLM=1` and no credentials: every model call failed closed and patients got templates |
| Live updates + reload | `tests/browser/live_update_smoke.py http://localhost:8766 <dir>` (server configured only through `.env`, demo mode on) | **PASSED**: staff reply in session B appears in patient session A without action; after reload A is back in the staff-owned thread |
| Scenario tests in demo mode | `ASKNONE_DEMO=1 python -m unittest tests.test_scenarios_with_llm tests.test_llm_wire` | 23 tests OK |
| Restart persistence | stop server, restart on the same DB | earlier messages and handoffs still present |
| Live Claude | `scripts/llm_smoke.py` | **Not run**: no credentials on the dev machine |
| Docker | `docker build .` | **Not run**: Docker daemon not running |
| Contract check | `openapi/check_contract.py` | **Not run**: PyYAML not installed (contract unchanged) |
| Lint / type check | — | None configured in the repo |

New in this baseline: `test_llm_wire.py` (11: the real SDK over a mock HTTP transport; request shape per call site; 401/400/500/529, timeout, network error, refusal, truncation, invalid JSON; log hygiene; no reply while a human owns; danger signs never sent), `test_scenarios_with_llm.py` (10: scenarios A-G, restart persistence, unverified family member, all with the model on), `test_config.py` (5). The 19 UI AppTest failures inherited from both branches were a Streamlit 1.50 AppTest bug (`tests/apptest_compat.py`) and tests not updated for the sidebar layout; fixed without weakening assertions.

## Previous baseline (7 Dec 2026)

`.venv\Scripts\python -m unittest discover -s tests` → **Ran 263 tests in 112 s, OK** (Windows 11, Python 3.13.7). The SHA-256 of `data/asknone_demo.db` was the same before and after the run.

| File | Tests (`def test_`) |
|---|---|
| `test_pain_points.py` | 52 |
| `test_journey_stages.py` | 44 |
| `test_prototype.py` | 32 |
| `test_human_handoff.py` | 27 |
| `test_language_context.py` | 26 |
| `test_safety.py` | 25 |
| `test_memory.py` | 21 |
| `test_ui_apptest.py` | 20 |
| `test_reliability.py` | 16 |
| **Total** | **263** |

The browser smoke test and the app health check were **not** re-run on 7 Dec. The sections below are the **historical** report from 3 Dec 2026 (231 tests, then 256 after the memory work) and are kept unchanged as a record.

---

Date of run: 3 Dec 2026 · Windows 11 · Python 3.13.7 · Streamlit 1.68.0 · Chrome 158 (installed on the machine).

## Results

| Check | Command | Result |
|---|---|---|
| Compile | `python -m compileall -q asknone_hospital app.py tests` | OK, no errors |
| Whole automated suite | `python -m unittest discover -s tests` (the README command) | **Ran 231 tests, OK** (256 after the memory work, see the addendum) (83–98 s over four runs) |
| Baseline before any change | same command on the original code | 32 tests, OK — they passed while the bugs below existed |
| Application start-up and health | `streamlit run app.py --server.headless true --server.port 8765` then `GET /_stcore/health` | HTTP 200, body `ok`; no traceback in the server log |
| Real browser (Chrome via Playwright) | `tests/browser/browser_smoke.py` against the running app | **PASSED** (≈30 s) — see "What the browser run covered" |
| Migration of the shipped demo database | `Migration.test_the_shipped_demo_database_opens_and_works` (on a copy) | OK. The shipped `data/asknone_demo.db` itself was never opened by the tests or by the launched app (all used temporary copies); it will be migrated on your first launch |

### Tests by file

| File | Tests | What it covers |
|---|---|---|
| `test_prototype.py` | 32 | Original suite (2 tests changed, see below) |
| `test_pain_points.py` | 52 | PP1–PP10 (every pain point, several tests each) |
| `test_journey_stages.py` | 44 | All 8 stages individually + stage accountability + bill-overrun warning |
| `test_human_handoff.py` | 27 | Takeover, return, resolve, confirm/reopen, repeated accept, wrong owner, duplicates, 6-thread race, approval vs takeover, SLA chain, reassignment, context transfer, audit order |
| `test_safety.py` | 25 | Danger signs EN/HI/romanised (incl. during human takeover), clinical/consent/decision phrases, prompt injection, financial boundaries, no fabricated approvals |
| `test_language_context.py` | 26 | The four-turn spec conversation, corrections, topic change, roles, reset, persistence, patient isolation, privacy, 8 Hindi query types, every handler in Hindi **and** English, unsupported languages |
| `test_reliability.py` | 16 | Persistence, reset, legacy-DB migration (incl. silenced conversations and legacy closures), hostile input, invalid values, rollback, clocks, concurrency |
| `test_ui_apptest.py` | 9 | Streamlit **AppTest** (headless, in-process): start-up, EN/HI chat, danger sign, end-to-end takeover through the UI, return to AI, wrong-name family member, patient switching, every patient renders |
| **Total** | **231** | |

AppTest is headless and in-process; it is **not** a browser. The one real-browser run is described below.

## What the browser run covered (and did not)

Chrome 158 driven by Playwright (installed in a scratch virtualenv; **Playwright is not a project dependency**) against a freshly created database: page renders (title, demo notice), English chat, Hindi chat, danger-sign message, human request, staff console accept (scoped to the *human requested* item — an URGENT danger-sign item was also open and was left untouched), staff reply, patient seeing the staff reply with the "AI replies paused" banner, resolve, patient "yes", audit tab; 8 screenshots were inspected. It is one end-to-end flow, not exhaustive visual QA, and it was run on one machine at one viewport (1500×1100). It found two defects headless tests could not (below).

## Bugs found, root cause, regression test

Honesty note: reproductions of the first three were done with a scratch script against the original code. Regression tests were then written alongside the fixes (not strictly before each fix), and I did **not** re-run every one of them against the original code to watch it fail; I confirmed the original behaviour directly for bugs 1–3 (scratch script) and for the rest by reading the code and by the tests failing while the feature was being built.

| # | Bug (original code) | Root cause | Fix | Regression test |
|---|---|---|---|---|
| 1 | **Every Hindi reply with no handoff crashed** (`TypeError: 'NoneType' object is not subscriptable`) — Hindi greeting, insurance status, waiting, billing info… | `hindi_replies` was a dict of **f-strings built eagerly**, several reading `handoff['id']` while `handoff` was `None` | Lazy templates (`replies.say`), one entry per language per key | `HindiAndEnglishQuality.test_every_handler_answers_in_hindi_without_crashing`, `test_every_template_exists_in_both_languages…` |
| 2 | **Any routine handoff silenced the AI before any human accepted** (booking, billing, discharge…): the four-turn context scenario died at turn 2 | `create_handoff` set `owner_mode='HUMAN'` | Ownership changes only on accept; return/resolve restore AI only when no other handoff is human-active | `test_pending_handoff_does_not_pause_ai_until_staff_accepts`, `ContextualConversation.test_the_specified_four_turn_conversation`, `HF test_conversation_stays_human_until_every_active_handoff_is_closed` |
| 3 | **Danger-sign text during a human takeover got no emergency instruction** | The "human owns it" short-circuit ran before urgency detection | Urgent/deterioration checked first; notice stored as a `system` message with an URGENT handoff | `DangerSigns.test_danger_sign_during_human_takeover_still_gets_safety_notice`, `…after_pending_handoff_is_not_swallowed` |
| 4 | Two staff could both accept/close the same handoff | read-then-write without a guard | Conditional `UPDATE … WHERE status…` in `BEGIN IMMEDIATE`, `rowcount` checked; owner-only reply/return/resolve | `HF test_simultaneous_acceptance_exactly_one_winner` (6 threads), `test_only_owner_can_reply_resolve_or_return`, `test_repeated_accept_and_invalid_transitions` |
| 5 | **"Return to AI" closed the issue** (it set `resolved_at`) and could return AI while another handoff was still human-owned | Return and resolve were one operation | `RETURNED_TO_AI` is an open, owned state; separate resolve; patient confirmation / reopen | `test_return_to_ai_keeps_issue_open_and_owned`, `test_resolution_requires_patient_confirmation_and_can_be_reopened` |
| 6 | A conversation could be used for another patient; a stale patient dict from the caller was trusted | no `conversation.patient_id == patient.id` check | Guard + audit; patient reloaded from the DB | `PatientIsolation.test_writing_to_another_patients_conversation_is_blocked_and_audited`, `test_stale_patient_dict_from_caller_is_ignored` |
| 7 | New schema would crash existing databases; edited seeds never reached old DBs; old conversations stayed silenced | `CREATE TABLE IF NOT EXISTS` adds no columns; legacy semantics (see 2, 5) | `PRAGMA table_info` + `ALTER TABLE`, idempotent `_normalise_legacy` (`CLOSED_LEGACY`, release un-owned HUMAN conversations) | `Migration.test_legacy_database_is_migrated…`, `…silenced_conversations_are_released…`, `…new_style_return_to_ai_is_not_mistaken…` |
| 8 | Cost handler crashed on a patient with no estimate (`TypeError` formatting `None`) — latent; no seeded patient had that shape | unguarded `f"₹{value:,}"` | `_money`, `COST_NOT_AVAILABLE` (no number is ever guessed) | `NoInventedNumbers…`, `PP02`, `Stage1` (PT-1005) |
| 9 | Safety gaps: no Hindi/romanised clinical terms; "stop taking", "skip my dose", "do I need ICU", "is my report normal", "was that test needed", implant/upsell, pressure-to-sign, deterioration language not recognised; fever got a normal-priority note with no safety line | short keyword lists | Broader vocabulary + patterns; symptom handler (HIGH, callback time, "do not wait") | `ClinicalBoundaries.*`, `DangerSigns.*`, `PP09.test_concerning_symptom…` |
| 10 | No prompt-injection handling | not considered | Detected, logged, never alters behaviour; real content still routed | `PromptInjection.*` |
| 11 | No accountability data: no named owner, due time, SLA escalation, reassignment, status query, patient-facing closure | missing features | `due_at`, `assigned_person`, `escalate_overdue`, `reassign_handoff`, `STATUS_CHECK`, closure message inside `resolve_handoff` | `AccountabilityAndLoopClosure.*`, `PP01`, `PP10` |
| 12 | Stateless single-turn agent (no slot memory, no corrections, no roles); summary lacked reason / next step / due / reported facts | missing feature | context table, slot extraction, `make_summary` rebuilt on every turn | `ContextualConversation.*`, `HF test_full_context_reaches_the_human` |
| 13 | `get_latest_conversation` ordered by second-resolution `created_at` (ties picked an arbitrary conversation) | no tie-break | `ORDER BY created_at DESC, rowid DESC` | exercised by `Stage8` / `Migration` tests that create several conversations in the same second |
| 14 | UI: reply box not cleared (double-send), "Buyer / family context summary" copy-paste label, no error handling around the agent, `use_container_width` deprecated (removed from Streamlit after 2025-12-31), LIMITATIONS claimed Streamlit was unavailable | — | `st.form(clear_on_submit)`, label fixed, `safe_send`, `width="stretch"`, docs corrected | `UiAppTest.*`; the reply-form clear and deprecation fix were also seen in the browser |
| 15 | **Found only by the real browser:** metric tiles unreadable in a light-theme browser (dark text on dark panels); multi-line handoff summary collapsed into one paragraph | CSS assumed a dark theme; markdown needs two trailing spaces for line breaks | `.streamlit/config.toml` pins the dark theme; metric text colour; summary line breaks | `browser_smoke.py` screenshots (no automated assertion for colour) |
| 16 | Found by the independent review of the finished work: the privacy guard blocked a patient who typed the **name of their own accountable staff member** ("Meera Nair") because "Meera" is also a demo patient's first name; and any message starting with "ok" confirmed a resolved request while dropping the real question, "still waiting…" reopened it | first-name matching ignored the staff roster; `yes_no` accepted a free-text tail | Staff-roster tokens excluded; confirmation only for short non-question replies on non-topical intents | `PatientIsolation.test_naming_the_accountable_staff_member…`, `HF test_only_short_answers_confirm_or_reopen…` |
| 17 | Own-code defects caught by the new tests while building: audit event named `content.editd`; "Can you speak Tamil?" not recognised as a language request; Hindi "डॉक्टर कब आएंगे" classified as availability instead of waiting; "wound care instructions" treated as a symptom; room-rent dispute treated as a bill question | typos / pattern gaps | fixed | `PP04`, `LANG`, `SAFE`, `PP09`, `Stage5` tests |

## Original tests that were changed (and why)

1. `test_seeds_four_synthetic_patients` → `test_seeds_eight_synthetic_patients_covering_all_stages`: four demo patients were added so each of the eight stages has one (the original four covered stages 3, 5, 6, 8).
2. `test_pending_handoff_also_pauses_ai` → `test_pending_handoff_does_not_pause_ai_until_staff_accepts`: the original asserted behaviour that contradicts the specification (conversation becomes `HUMAN_ACTIVE` when staff **accept**; approval/routing is not takeover; an unaccepted request must not leave the family unanswered). Its replacement also asserts that the AI pauses after acceptance.

The assertion of the financial-counsellor team name was kept by retaining the original team label ("Financial counsellor / treating billing team").

## Not tested / residual risk

- Hindi wording has not been reviewed by a native speaker or clinician; tests check structure (Devanagari present, safety lines preserved, original words preserved in summaries), not translation quality.
- Safety routing is keyword/pattern based and cannot be proven complete (see `SAFETY_AND_SCOPE.md`).
- Concurrency was tested with threads on one machine against SQLite, not with multiple server processes.
- The browser run is a single flow in one browser; there is no cross-browser, mobile-width or accessibility testing.
- No real integration exists, so there is nothing to test against (insurer, HIS, WhatsApp, paging…).
- LLM timeouts / API keys / malformed model output: not applicable to replies (all replies are templates). The optional memory extractor's failure handling is tested with fakes only (see the addendum).


## Addendum: patient-memory investigation and fix

**Why the panel said "Nothing recorded yet".** Traced with a scratch script against the real code and the shipped database: (1) messages *were* stored separately in `messages`; (2) the panel displayed a fixed whitelist of 7 keys from `conversations.context_json` merged with a 4-key flat `patient_facts['reported']` blob, so a fresh conversation (or any patient who had only asked questions) legitimately showed `{}` — with a misleading "Nothing recorded yet" and no hint of what is remembered; (3) extraction was narrow — insurer, employer, travel origin, accommodation, attendant, contact method were all dropped; (4) there was no provenance or status, and one wrong fact was recorded (*"I have my reports but not my ID yet"* stored the ID as available, ignoring the negation). Storage and retrieval themselves worked (`language` was persisted); the defect was the shallow model plus the placeholder display, not lost writes, wrong IDs or Streamlit reruns.

**Fix:** `memory.py` (new), `Store.remember/get_memory/correct_memory/forget_memory`, migration of the old blob, agent wiring (`_remember_from_message`, `memory_note` acknowledgement, per-document `_documents`), summaries, a real panel with source/status/staff correction, and an honest empty state. Also corrected: "coming from <city>" no longer claims "another state".

Tests: `tests/test_memory.py` (23) — insurance and travel recorded with provenance; documents with negation; language only from an explicit request; nothing invented from vague text; clinical words rejected; unverified senders cannot write; new conversation keeps memory but resets topic; conversation context is not memory; cross-patient isolation; corrections (patient and staff) and conflict blocking; restart persistence; handoff gets transcript + remembered facts; legacy-blob migration; Claude unavailable / garbage / fill-empty-only (fakes, no network); UI panel empty state, populated state, fresh-session refresh, other patient empty. Full suite: **256 tests, OK** (about 110 s). The optional Claude path was **not** run against the live API.
