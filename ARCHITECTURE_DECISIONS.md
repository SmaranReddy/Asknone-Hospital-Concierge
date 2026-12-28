# Architecture Decision Records

Record every significant technical decision here: what was decided, why, and what it costs. Supersede a record with a new ADR; don't edit history.

**Template:**
- **ADR-NNN: Title**
- **Status:** Proposed | Accepted | Superseded by ADR-NNN
- **Date:**
- **Context:** the requirement, and the constraints that are actually known
- **Options considered:** with their trade-offs
- **Decision:**
- **Consequences:** costs, risks, follow-ups

---

## ADR-001: Prototype is the behavioural reference during migration

- **Status:** Accepted
- **Date:** 2026-12-07
- **Context:** The Streamlit prototype encodes handoff, safety and memory rules backed by 263 tests. A production backend is to be built.
- **Decision:** Keep the prototype running, unchanged, until the new backend reaches parity under equivalent tests. Port its tested invariants rather than rewriting them from memory.
- **Consequences:** Two codebases exist for a while. Parity tests are required before the prototype is retired.

## ADR-002: Production backend stack (open proposal)

- **Status:** Proposed. Not yet evaluated for adoption.
- **Date:** 2026-12-07
- **Context:** `BACKEND_ARCHITECTURE_AND_IMPLEMENTATION_PLAN.md` proposes:
  - a FastAPI modular monolith;
  - PostgreSQL with SQLAlchemy 2.x and Alembic;
  - a Postgres-backed job queue (no Redis);
  - SSE;
  - ports-and-adapters integrations, read-only first;
  - Claude Sonnet behind a deterministic safety floor.
- **Decision:** Pending. Before implementation, evaluate each choice against the requirements, then accept it, change it, or reject it in separate ADRs.

## ADR-003: API contract v1 (draft) for the patient app and staff dashboard

- **Status:** Proposed. Draft for review by the frontend teammate; not implemented.
- **Date:** 2026-12-09
- **Context:** Phase 1 of the plan (§O) requires an agreed HTTP contract before any backend is built. The plan's §F was the input. Reviewing it found gaps and contradictions: no way to chat without a patient record (stage-1 enquirers, attendants awaiting verification); accept described both as always pausing the AI (§F.6) and as optional (§I.2/I.4); `assign` and reopen created named people who were not owners (a variant of the two-apparent-owners gap G2); no endpoints for ending a wait, releasing, supervisor force-release, deciding memory corrections, patient-side access grants, or setting the journey stage; staff replies keyed on the conversation but versioned on the issue; SSE replay from two unrelated sequences; `client_message_id` and `Idempotency-Key` as two dedupe mechanisms that could disagree.
- **Options considered:**
  - Source of truth: (a) a FastAPI-generated `openapi.json` (plan §F.1), which cannot exist before code and would make the implementation define the contract; (b) a hand-written contract-first OpenAPI 3.1 YAML plus a behavioural markdown reference. Chose (b).
  - Ownership model: (a) the prototype's several human-active handoffs per conversation; (b) one holder per conversation with collaborators. Chose (b) (plan §E.6); confirmed by decision D4 (see below).
  - Version conflicts: (a) RFC 9110 order (412 before state); (b) state check first (409 with the specific reason), then 412. Chose (b), because a stale accept should say who won.
  - Real-time: SSE (plan §F.9) kept; WebSocket rejected for now (no bidirectional need).
- **Decision:**
  - `API_REFERENCE.md` is canonical for behaviour; `openapi/asknone-api-v1.yaml` for wire shapes. When code exists, CI compares the spec generated from code against the YAML and fails on drift.
  - Issue lifecycle and conversation control are separate state machines, with one `owner` field, separate `offered_to`, `collaborators` and `escalation.contacts`, and one derived `accountable` party (resolves G2). Transitions T1–T20 (T14 removed) and forbidden actions F1–F18 are normative.
  - `If-Match` on state transitions only; replies and collaborator changes are state-checked so SLA ticks cannot reject them.
  - `Idempotency-Key` (IETF draft semantics: 422 mismatch, 409 in progress) on every mutating POST; for messages the key is also the permanent per-conversation message key.
  - SSE event ids are opaque; ordering is per aggregate; delivery is at least once within a replay window; `stream.reset` forces a REST refetch. No exactly-once promise.
  - Appointment, billing and insurance endpoints return `200 { integration_status: "not_connected" }` until approved integrations exist.
- **Consequences:** The contract differs from plan §F and §I.2–I.4 in the ways above (both sections now point here). Phase 3 must change the §E.6 DDL sketch to match: add `offered_to_staff_id`, `resolved_by_staff_id` and `holds_conversation` (renaming `human_active`); add `raised_in_error` to `closure_reason`; clear `owner_staff_id` on `CLOSED`/`CANCELLED` (CHECK constraint per invariant I1); add `version` to conversations, journeys, memory facts and content drafts; store idempotency keys (and the permanent message key, unique per conversation); and add a commit-ordered stream-event log for SSE replay. Retention windows (idempotency 24 h, SSE replay 24 h) are assumptions to confirm. Open product/hospital decisions are listed in `API_REFERENCE.md` §15. Acceptance requires the frontend teammate's sign-off; until then the contract may change without a version bump.
- **Decisions applied (2026-12-09).** The founder decided D2, D4, D8 and D11, and asked for three technical corrections. Applied to `API_REFERENCE.md` and the YAML:
  - **D2, staff authentication.** The browser dashboard uses only a backend session cookie (`__Host-asknone_staff`: `HttpOnly; Secure; SameSite=Lax; Path=/`) created after the hospital OIDC login (authorisation code + PKCE, MFA via `amr`/`acr`). IdP tokens stay on the server. New operations `staffLogin`, `staffAuthCallback`, `staffLogout`. CSRF: session-bound synchronizer token plus `Origin`/`Sec-Fetch-Site` checks. Session id rotated at login and on role or team change. SSE uses the same cookie. The `staffBearer` scheme was removed. Alternative rejected: OIDC bearer tokens in the browser (tokens exposed to page JavaScript, and `EventSource` cannot send them). `Lax` rather than `Strict` because the IdP redirect is a cross-site navigation.
  - **D4, ownership.** One active owner per conversation (the owner of the issue that holds it). Collaborators view and add internal notes (`listInternalNotes`, `addInternalNote`) only. Direct takeover (`takeoverIssue`, T14) was removed: ownership moves only by reassignment (T12) followed by accept (T3). Issue accountability, active conversation control and collaborator permissions are documented as three separate concepts (§6.1). New invariant I9 and forbidden actions F16–F17. D7 (collaborator replies) is closed: no.
  - **D8, billing and insurance.** Structured status stays `not_connected` until a genuine integration exists; no staff-entered substitute. Staff messages are free text and are never parsed into, cited as, or shown as structured billing or insurance data (F18). Billing and insurance `FactCitation`s require `source: hospital_record` from a connected integration.
  - **D11, privacy.** Conversations belong to the patient. Attendant access is granted scope by scope, time-bound, audited and revocable; verification grants nothing by itself. New scope `view_conversations` for reading conversations the attendant did not start; messages whose `disclosure_scopes` the reader lacks are returned `withheld: true` with `text: null`; `disclosure_scopes` is set deterministically from the holding issue's type, never from message text. Conversations record `started_by`. Patients flagged `minor` or `lacks_decision_making_capacity` (`authorisation_flags`) cannot receive new grants (`409 AUTHORISATION_POLICY_REQUIRED`) until a hospital-approved authorisation policy exists (D15, hospital legal).
  - **SSE ordering.** PostgreSQL sequence values are not commit-ordered, so they are not relied on. Per-conversation `conversation_event_seq` is assigned under the conversation row lock in the change's transaction, which also writes a transactional outbox row. A single relay (advisory lock) assigns durable stream positions to committed outbox rows; event ids derive from them. Replay by position within 24 h; recovery is at least once. Alternative noted: `xid8`/snapshot-watermark reading of the outbox without a relay; rejected for v1 as harder to get right. `EventEnvelope` gains `conversation_id` and `conversation_event_seq`; gap detection on it applies to the patient stream only (staff use message `seq` and issue `version`).
  - **Idempotency.** The 24-hour response cache and permanent message uniqueness are separate mechanisms. Messages carry the key under a permanent unique constraint on (conversation, sender, key) with a text hash, so a retry after the cache expires returns the existing message and never duplicates it.
  - **Phase 3 DDL additions:** `conversations.last_event_seq`, `conversation_event_seq` on outbox and stream-event rows, a stream-event table keyed by position, `message_key` plus `text_hash` with a unique constraint on messages, `messages.disclosure_scopes`, `conversations.started_by_*`, an `internal_notes` table, the `view_conversations` scope, patient `authorisation_flags`, and server-side staff sessions with OIDC sign-in transactions.

## ADR-005: MIMIC-IV Demo as separate, read-only internal test data

- **Status:** Accepted (2026-12-12). **Amended by ADR-006** (2026-12-12): lab values are now shown verbatim to authorised staff, and the section has a service-level authorization boundary.
- **Requirement:** Make the prototype more realistic with real (de-identified) admission, transfer and service histories, without turning AskNone into an EMR, mixing them with AskNone data, or sending them to an LLM.
- **Options considered:**
  - (a) Load MIMIC rows into the AskNone `patients` table, so the concierge answers from them. Rejected: it presents historical data as current status, the writer would send it to Claude, and it mixes datasets.
  - (b) Use a separate read-only SQLite file and an internal staff view, linked to the workflow only through opaque test IDs. Chosen.
  - (c) A separate service or database server. Rejected: no requirement justifies the extra infrastructure.
- **Decisions:**
  - All source columns are kept as TEXT, verbatim, with row-level provenance.
  - The service layer uses opaque test IDs only.
  - Lab values, flags, diagnoses and medications are never displayed; only references and counts are shown.
  - A "coordination test case" is a normal AskNone patient row with every record field empty and a stage chosen by staff, so the concierge states that data is missing.
  - The integration is off unless `ASKNONE_MIMIC_DB_PATH` is set.
- **Consequences:**
  - The default app is unchanged.
  - The MIMIC section has no access control beyond "can open the staff UI". That is acceptable for local internal testing, and it blocks any shared deployment until real auth exists (ADR-002). *(Superseded by ADR-006.)*

## ADR-006: MIMIC validation — verbatim lab records and a service-level authorization boundary

- **Status:** Accepted (2026-12-12), branch `feat/mimic-data-validation`.
- **Requirements:**
  - Staff must be able to retrieve real historical lab records, including the recorded result, unit, reference range and flag.
  - Every patient and admission read must enforce the requesting staff user's authorised scope, including direct service calls.
  - The prototype has no trustworthy staff identity, and this must not be disguised.
- **Lab values (reverses part of ADR-005):**
  - Hiding values made the data useless for validating retrieval.
  - Showing source values to internal staff is not interpretation, provided nothing is calculated, compared or summarised.
  - Decision: `MimicReader.lab_records` returns `value`, `valuenum`, `valueuom`, `ref_range_lower/upper`, `flag`, `priority` and `comments` verbatim, with the source row and `labevent_id`.
  - The UI labels everything "as recorded". A missing flag is "no flag recorded", never "normal". Values are never compared to ranges.
  - Diagnoses, medications and charted observations stay counts-only. Nothing from MIMIC reaches an LLM (unchanged and tested).
- **Authorization options considered:**
  - (a) Checks in the UI only. Rejected: a direct service call bypasses them.
  - (b) Grants in the AskNone app DB. Rejected for now: it needs a migration and an admin UI, and buys no security without authentication.
  - (c) Chosen: a server-side grants file (`ASKNONE_MIMIC_ACCESS_FILE`, strict schema, deny by default) plus `access.ScopedMimicReader`, which is bound to one staff ID.
    - Grants are looked up from the policy, never accepted from the caller.
    - Every read checks patient or encounter scope before touching data.
    - Out of scope gives `AccessDenied` whether or not the record exists. Exact-ID lookup answers "no match" for both.
    - Encounter-level grants exist. Records with no admission need a whole-patient grant.
    - Every decision is written to `audit_events` with opaque test IDs only.
    - The UI must never call `MimicReader` directly. A static test and a dynamic caller guard enforce this.
- **Identity:**
  - The UI identity is a selector over the policy's roster, labelled on screen as self-asserted and not authenticated.
  - Policy `identity` must be `unauthenticated-local-test`. No other mode is accepted until a real identity provider exists.
  - Switching or ending the identity clears every MIMIC session key.
- **Other decisions:**
  - Exact-ID matching only: trim and upper-case, with no partial, fuzzy, numeric or name matching.
  - Missing timestamps sort last everywhere and are marked.
  - The transfers table's discharge marker is shown as its own event beside `admissions.dischtime`. In the real demo data the marker is later in all 275 admissions, by 6 s to about 27.6 h, so neither time is dropped.
  - The journey is ordered by parsed source times.
  - MIMIC tables use `st.table`, because `st.dataframe` has a CSV download.
- **Consequences:**
  - The boundary is real, but the identity feeding it is not.
  - Genuine access needs hospital staff SSO (OIDC with MFA) that sets the staff ID server-side, plus grants from a real roster or assignment source. Both are missing dependencies.
  - Until then the section stays on a local machine bound to 127.0.0.1.
  - Any code in the same Python process can still open the SQLite file. The boundary covers the service API, not the process.

## ADR-007: Patient sign-in with one-time codes, verified delegations and a patient scope (demo mode first)

- **Status:** Accepted (2026-12-12), branch `feat/patient-otp-auth`. Detail: `PATIENT_AUTHENTICATION.md`.
- **Requirements:**
  - Replace patient selection (a dropdown) and family "verification" by typed name with real authentication.
  - Enforce it in the service layer, not only the UI.
  - The product demo must work with no hospital phone numbers and no SMS provider, and it must not bypass authentication.
  - Production must refuse demo configuration and fail closed without an approved SMS provider and hospital identity source.
- **Options considered:**
  - (a) Passwords. Rejected: patients and families will not keep hospital passwords, and the hospital already has their mobile numbers.
  - (b) A third-party identity service (Auth0, Cognito, Firebase). Rejected for now: it adds infrastructure and a data processor, the backend does not exist yet, and SMS delivery and the hospital mobile source are still the real dependencies.
  - (c) Chosen: phone plus one-time code, implemented in `asknone_hospital/auth`, built from three replaceable parts: an OTP provider, an identity resolver and a server-side session store in the existing SQLite.
- **Decisions:**
  - Codes come from `secrets`, are HMAC-hashed, last 5 minutes, work once, allow 5 attempts, have a 60-second resend cooldown and per-number hourly and daily limits. Verification is one `BEGIN IMMEDIATE` transaction.
  - Answers are generic: registration is revealed only after a correct code. Unknown numbers get the same flow and the same counters.
  - The identity resolver is separate from OTP. **Demo:** 8 built-in accounts on reserved fictional numbers (+1 202 555-0101 … 0108) mapped to the synthetic PT-1001 … PT-1008; never MIMIC. **Hospital:** an interface that raises until it is built.
  - The OTP provider: **demo** never sends an SMS. It accepts fictional numbers only, and the code goes to the local operator through the console (the default), an optional test file, or a staff-side panel. The panel is off unless `ASKNONE_DEMO_OPERATOR_KEY` is set and must be unlocked with it per session, because the unauthenticated staff sections are reachable from the sign-in screen and an open panel would bypass the code check. **provider** wraps a registered `SmsAdapter`. The registry is empty, so this mode fails closed.
  - `PatientScope` is the patient UI's only data access. It re-authenticates on every call, checks every ID against the session's patient, has no staff operations, and audits denials. Static and dynamic tests guard it.
  - **Family verification by matching the typed name against `family_contact` is removed.** The agent treats a family requester as verified only with an active delegation for that patient that includes `view_record`. Tests that encoded name matching were changed to create a delegation, and each also asserts that the name alone no longer verifies.
  - The patient surface no longer renders the staff console, the journey/audit views, MIMIC, or the staff memory-correction form. They appear only in sessions with no patient signed in, and only when `ASKNONE_APP_SURFACE=all`. Production requires `patient`.
  - MIMIC "coordination test cases" can no longer be opened as a patient chat (that injected a staff-chosen identity into the patient chat). They are driven by the scenario sender and the staff console.
  - `settings.validate_startup` lists every production refusal. `app.py` shows them and stops.
- **Consequences:**
  - A browser refresh means signing in again. The Streamlit session is not an HTTP-only cookie, and this is documented, not disguised. Conversations persist and reopen after sign-in.
  - Staff are still unauthenticated (unchanged; now confined to the `all` surface).
  - Delegations have a service API but no staff screen yet.
  - Missing dependencies for production, all from the hospital or a vendor: an approved SMS gateway (with Indian DLT registration), the hospital source of registered mobile numbers and its API, the help-desk process for mismatches, the attendant-verification procedure, and staff SSO.

## ADR-004: Integration of the two branches; Streamlit stays the frontend for the demo

- **Status:** Accepted for the working demo (2026-12-11). Revisit at the start of the pilot backend (ADR-002/003).
- **Context:** `feat/phase-1-api-contract` (docs, the draft v1 HTTP contract) and `aahil/ui-ai-booking` (new Streamlit UI, Claude wording/routing, mock booking, demo mode) were merged into `integration/asknone-prototype`. The brief asked to "connect the frontend and backend". In the code there is one Streamlit process calling the Python package directly; the 71-operation HTTP contract has no implementation and no client.
- **Options considered:**
  - (a) Build the FastAPI backend from the contract now and rewire the UI to it: weeks of work, a second app to keep in parity, no user-visible gain for a demo.
  - (b) Keep Streamlit as the single frontend+backend for the demo and harden it; build the HTTP API when the pilot needs real auth, a separate frontend or channels. **Chosen.**
- **Decisions:**
  - All model calls go through `asknone_hospital/llm_client.py`: off by default, fail closed on any error, refusal (`stop_reason=refusal`) or truncation (`max_tokens`), failures counted and logged without content, status shown to staff. Defaults `claude-sonnet-5-5` (wording) and `claude-haiku-5-5` (labels/JSON, thinking off), configurable.
  - The model may add an escalation, never remove one: a follow-up rewrite that drops a billing/insurance escalation trigger present in the patient's words is discarded and audited (`routing.followup_rewrite_rejected`).
  - Demo mode (invented hospital facts) is kept because it makes the demo useful, but it conflicts with CLAUDE.md §4.7 outside a demo: it is labelled in the banner and the audit view, defaults to on only in the demo launch scripts and the Dockerfile, and must be off for any pilot.
  - Settings come from the environment, then `.env`, then Streamlit secrets (`config.py`); nothing secret is committed.
  - Reopening the chat (browser reload, switching back to a patient) reopens the conversation that holds a pending, staff-owned, returned or awaiting-confirmation request; only idle threads give way to a fresh chat. This overrides one deliberate choice from `aahil/ui-ai-booking` (fresh chat even with an open request, "Continue" to go back) because staff reply in the request's thread: a fresh chat hid their reply and let the AI answer while a person owned the issue (CLAUDE.md §5). Carried context and the Continue button are unchanged.
  - When the model places a message the rules did not understand (`classify_fallback`, `standalone`), the "two unrecognised messages" low-confidence escalation does not fire for it. That is intended: the trigger is low confidence, and the model resolved it. The model can never remove a rule-decided escalation (safety intents are never sent; billing/insurance triggers must survive a rewrite).
- **Consequences:** The demo works end to end in one process. Everything in ADR-002/003 (auth, tenancy, HTTP API, SSE, background worker, PostgreSQL) is still required before a hospital pilot. Patient double-submit idempotency is not needed over Streamlit's websocket but is required by the HTTP contract (`Idempotency-Key`).


## ADR-008: Hospital capability manifest, data ports and a release gate, inside the existing package

- **Status:** Accepted (2026-12-14), branch `feat/platform-manifest-ports`. Plan: `PLATFORM_EVOLUTION_PLAN.md`. Input: `AskNone_Architecture_Plan_Complete.pdf`.
- **Requirement:** The architecture plan's success criterion is that a new hospital is onboarded through configuration and reusable adapters, without changing core code. The code did not meet it:
  - this demo hospital's routing for 39 handoff types, its roster, escalation chain, thresholds, follow-up days and hospital information were literals in `constants.py`;
  - ten handler call sites hard-coded demo team names;
  - the agent read billing and insurance values from AskNone's own synthetic table, with no source, verification, freshness or "this hospital has no such source".
- **Options considered:**
  - (a) **Start the FastAPI/PostgreSQL backend first and build the manifest there.** Rejected for now. ADR-002 (stack) is still Proposed, staff SSO needs an IdP decision, and ADR-001 makes the prototype the behavioural reference until parity. A second app would double the parity burden before the platform model is settled.
  - (b) **Build the platform model now as plain Python inside `asknone_hospital/`, with no Streamlit, SQLite or framework dependency, so the backend can port it unchanged.** Chosen.
  - Format: **JSON**. YAML was rejected because PyYAML is not installed and adds nothing here.
  - Validation: a **hand-written strict validator** in the style of `mimic/access.py`. A JSON-Schema library was rejected: it is an extra dependency, and it cannot express cross-references (teams, stage owners, escalation targets) or the safety floor.
- **Decisions:**
  - **Manifest.** `config/hospitals/<id>/manifest.json`, selected by `ASKNONE_HOSPITAL_CONFIG` (default: the bundled demo).
    - Holds: hospital id and name, `config_version`, an approval block (`demo` | `draft` | `approved`), languages, stage owners, teams with their on-duty contact, a route per core handoff type (team or `null` = stage owner, optional `team_by_stage`, priority, accept/resolve SLAs, reason, next step), fallback route, escalation chain and escalated SLA, thresholds, follow-up days, hospital information, and **data domains** (adapter, owner team, optional `max_age_minutes`).
    - A manifest must route **exactly** the core's handoff types (`CORE_HANDOFF_TYPES`).
    - Unknown keys, unknown teams, non-positive SLAs, resolve < accept and similar errors are all reported together, and the manifest is refused.
  - **Safety floor in code, not configuration.**
    - Routes for `urgent_safety_escalation`, `patient_deterioration` and `critical_result` must stay `URGENT`, name one team (no `team_by_stage`), and have an accept SLA ≤ 15 minutes.
    - The 15-minute ceiling is an engineering guard. It awaits clinical-governance confirmation.
    - Danger-sign vocabulary and the clinical, consent and injection patterns stay in `constants.py`.
  - **Compatibility.** `constants.py` keeps every old name as a read-only view of the demo manifest, in the old shapes. Core modules no longer import those names: they read `store.hospital`. A parity test compares the demo manifest with a frozen snapshot of the old literals (`tests/fixtures/legacy_constants_snapshot.json`).
  - **Ports** (`asknone_hospital/ports/`).
    - `Fact` and `DomainResult` carry value, source, verification status and observed time.
    - Statuses: `available` | `stale` | `unavailable` | `staff_task`.
    - Adapters:
      - `prototype_record`: today's synthetic fields, labelled `synthetic`;
      - `unavailable`;
      - `staff_entered`.
    - `fhir_r4`, `hl7v2_inbox`, `vendor_api` and `file_import` are known names but are **rejected** as not implemented. Nothing pretends they exist.
    - Any adapter exception, wrong shape, or fact outside its domain becomes `unavailable` (fail closed). A value older than `max_age_minutes`, or undated when a limit is set, is `stale` and is not used.
    - A port contract suite (`ports/contract.py`) is what any future adapter must pass.
  - **Pilot domains: `insurance` and `billing`.**
    - `ports.governed_view` projects the patient record once per turn, so handlers, the staff summary, the records snapshot and the bill-overrun job see only what the adapter provided. The staff summary also shows a "Data sources" line.
    - An unavailable or stale domain gets "I can't see your … from here, so I won't guess". A `staff_entered` domain gets "the … team gives you this directly". Both open an owned `<domain>_information_request` handoff to the domain's owner team, one per domain, so de-duplication never files a billing question under the insurance desk.
    - "Unavailable" is deliberately not "not recorded": the old "no insurance details yet, tell me your cover" reply is wrong when the source is missing.
  - **`staff_entered` follows ADR-003 D8.** For billing and insurance, a person never types a value that becomes a structured fact: the task is answered in free text (tested).
  - **Hard-coded routes removed.** Ten handler and workflow call sites named demo teams. They now use the manifest:
    - symptom reports use `team_by_stage` (the demo reproduces the old stage rule exactly);
    - complaints about billing, insurance or discharge go to the team of the `billing_explanation`, `insurance_escalation` or `discharge_coordination` route;
    - the rest use their own route.
    - Demo mode's "Front desk" stays as before (demo only).
  - **Tenant binding.** A new `deployment_meta` table binds a database to the first hospital id that opens it. Another hospital's manifest raises `TenantMismatch`. A changed manifest for the same hospital is audited once as `config.activated` (old and new fingerprint). `handoff.created` audit details record `hospital_id`, `config_version` and the fingerprint prefix.
  - **Production guard.** `validate_startup` refuses, in every environment, a manifest that does not load. In production it also refuses any manifest that is not `approved` or that uses `prototype_record` (`hospital_config.production_blockers`, shared with the gate).
  - **Release gate** (`scripts/release_gate.py`, `asknone_hospital/conformance.py`). It runs manifest validation, the adapter contracts, and 12 configuration-agnostic conformance checks on a throwaway database with the model off. The checks:
    - danger sign, both with the AI and with a human owning the conversation;
    - clinical routing;
    - creation does not pause the AI;
    - accept, silence, resolve, confirm;
    - escalation along the manifest chain;
    - cross-patient refusal;
    - each data domain;
    - every route resolves;
    - safety floor.

    With `--target production` it also applies the production blockers. Exit 0 or 1, with an optional JSON report that holds no patient data.
- **Consequences:**
  - A second, fictional hospital (`tests/fixtures/hospital_b`) has different teams, contacts, SLAs and escalation, unavailable insurance and staff-entered billing, and is approved by a synthetic fixture approver. It runs the same core with no code change and passes the gate for production. The demo passes for development and is **blocked for production by design**.
  - **Not done:**
    - Only two domains are port-backed. Queue, diagnostics, inpatient and discharge fields still come straight from the record.
    - Some fixed reply wording still names a demo desk, e.g. "I've sent this to the insurance desk" even when the manifest calls it "Insurance cell". Routing is correct; wording is not configurable yet.
    - The approval block is self-declared, with no approval records or sign-off workflow.
    - There is no roster or shift routing: one contact per team, so G4/G5 remain.
    - The visitor chat's prompt facts are still demo-specific apart from directions.
    - New Hindi strings are unreviewed.
    - Tenant isolation is a per-database guard, not row-level; row-level isolation belongs to the PostgreSQL backend.
    - The governed view is applied in the turn pipeline, the workflow jobs, `PatientScope.get_patient` (all patient screens) and demo-mode answers. Staff-only screens still show the raw synthetic record (G13).
  - **One pre-existing defect fixed on the way** (separate commit): delegation expiry in identity resolution used the wall clock instead of the auth service's clock, which made `test_expired_delegation_ends_the_session` fail once the real date passed its fixed clock.

- **Status note (2026-12-14, ADR-010):** "Accepted" above was recorded by the engineering session that built it, not by the founder or clinical governance. The engineering design stands. Two parts are superseded or pending: the self-declared `approval` block is no longer evidence of approval in production (**ADR-010**); the 15-minute safety-floor ceiling and the safety vocabulary still await clinical-governance confirmation. The independent review of this work and its fixes are in `PLATFORM_EVOLUTION_PLAN.md` §9.

## ADR-009: Staff sign-in, sessions and a StaffScope service boundary (demo provider, then OIDC)

- **Status:** Accepted. Demo provider: 2026-12-14. **OIDC through the hospital identity provider: built and tested 2026-12-15** (unit, end-to-end HTTP and real-browser runs against a localhost test provider). **No hospital identity provider is configured**, so production staff sign-in stays blocked until a hospital supplies one (see "Hospital decisions" below).
- **Requirement:** Staff identity was a free-text name typed into the console. Anyone could accept, reply, resolve, approve doctor content, run jobs or read the audit log, and the audit trail recorded whatever name was typed. Authorisation must be enforced at the service boundary, not in the UI, and must not rest on a typed or self-declared identity. Production needs a genuine, standards-based staff identity that works with a hospital's own identity provider, or a managed one for a pilot hospital without SSO.
- **Options considered (identity source):**
  - (a) **OIDC through Streamlit's `st.login`, token validation by Authlib.** Works with Entra ID, Google Workspace, Okta, Keycloak, Auth0 and any standards-compliant provider. **Chosen.** AskNone builds no protocol and validates no token signatures itself.
  - (b) **Reverse-proxy headers** (oauth2-proxy and similar). Simple, but the app must then trust a header, and a misconfigured proxy means a forged identity. Rejected as the primary option.
  - (c) **SAML.** Not implemented in AskNone. A hospital that has only SAML (for example AD FS) puts an established broker in front (Keycloak, Entra ID, Okta, Auth0), which presents OIDC to AskNone. A second protocol stack inside the app would double the attack surface for no gain.
  - (d) **Own passwords.** Rejected: password storage, reset and MFA are a liability we do not need. MFA belongs to the identity provider.
  - (e) **Demo provider.** A fabricated staff directory plus one-time codes delivered to the local operator only. Kept for local demos, and **refused in production**.
- **Decision: the boundary (unchanged).** `asknone_hospital/staff/`:
  - `directory.py`: accounts, roles, teams. A role maps to permissions in **code** (`ROLE_PERMISSIONS`); the directory cannot invent a permission. Teams must be manifest teams; demo accounts must be labelled "(demo)".
  - `scope.py` (`StaffScope`, **not changed** by the OIDC work): every staff read and action goes through it. Permission and team checks; the Store is called with the authenticated `staff_id`; denials, actions and sensitive reads are audited.
  - The Store records `accepted_by_id`; reply, return and resolve require the same `staff_id` that accepted.
  - Roles (demo): coordinator, doctor, supervisor, auditor, config_editor, config_approver.
- **Decision: OIDC sign-in** (`staff/oidc.py`, `staff/service.py`, `staff/runtime.py`, `ui/staff_login.py`, `app.py`):
  - **Who validates what.** Streamlit runs the authorization-code flow (state, nonce). Authlib validates the ID token: signature against the provider's JWKS, issuer from discovery, `exp`, `iat`, `nonce`, audience and `azp`. AskNone then applies its **own policy** on the verified claims (`oidc.claims_problem`), because the library accepts things AskNone must not:
    - `iss` must equal `ASKNONE_STAFF_OIDC_ISSUER`;
    - `aud` must contain AskNone's `client_id`. Authlib accepts a token whose audience is another client if `azp` names ours, and the browser run confirmed it (`B_azp_only_refused_by_asknone`);
    - the subject claim must be present (`sub` by default, configurable with `ASKNONE_STAFF_OIDC_SUBJECT_CLAIM`, for example Entra ID `oid`), plus a nonce and a numeric `iat`;
    - **freshness:** `iat` at most 5 minutes old (2 minutes of clock skew). Streamlit keeps verified claims in a signed cookie for about 30 days and accepted a token issued 3 hours earlier in testing. AskNone never treats that cookie as a session.
  - **Identity mapping.** The directory binds `(issuer, subject)` pairs to accounts (`identities`); each pair maps to **exactly one** account (validated; one person with two accounts would defeat four-eyes approval). Bindings are mirrored to `staff_identities`, scoped by hospital, and re-synced on start; a removed binding stops new sign-ins. **Email, name, group and role claims are never used**: roles, teams and permissions come only from AskNone's directory and code.
  - **Bridge to a normal session.** A verified, fresh, mapped login opens one ordinary `StaffAuth` session (the same hashed token, 30-minute idle limit and 12-hour absolute limit as before, both kept). Further rules:
    - the absolute limit is capped at `iat` + 12 h;
    - **one login opens at most one session.** `login_key` = sha256(iss, sub, iat, nonce) is stored under a unique index, so a reload, a second tab or the old cookie after sign-out is refused ("already used"). Each new session needs a new provider round trip;
    - the session is tied to the login that created it (`oidc_session_matches`). If the cookie disappears or changes, the session is ended;
    - sign-out, expiry or a mismatch also clears Streamlit's login cookie (`st.logout`). This does not sign the person out of the identity provider itself.
  - **Login-CSRF compensating control.** Streamlit 1.54 stores the OAuth state in a server-side cache that is not bound to the browser that started the login. Before any session exists, AskNone shows the staff account a login maps to and asks "Is this you?"; "This is not me" signs out without creating a session.
  - **Audit.** `staff.signed_in` (provider `oidc:<issuer>`), `staff.oidc_rejected` (status plus a 16-character hash of issuer and subject, never the raw subject), `staff.session_ended`, `staff.signed_out`. Secrets, tokens and raw subjects are never logged; the browser run checked the app log and the audit table for this.
- **Decision: surfaces and fail-closed startup** (`auth/settings.py`):
  - `ASKNONE_APP_SURFACE` = `all` (local demo only) | `patient` | `staff`. **Production refuses `all`**: patient and staff surfaces are separate deployments.
  - The production patient surface requires `ASKNONE_STAFF_AUTH=off`, so the identity-provider client secret never reaches the patient-facing process.
  - The production staff surface requires `ASKNONE_STAFF_AUTH=oidc` plus a complete `[auth]` secrets section that passes `oidc.validate` (HTTPS, non-loopback redirect URI, metadata URL and issuer; no `AUTHLIB_INSECURE_TRANSPORT`; a cookie secret of at least 32 characters; the vetted library versions). It needs no patient SMS or identity settings.
  - At runtime, OIDC mode refuses the demo directory, a directory with no account bound to the configured issuer, and (in production) loopback or plain-HTTP bindings. Any failure means **no staff sign-in at all**: there is never a fallback to demo, and a production staff surface without working sign-in refuses to serve.
  - Demo and OIDC cannot both be active: `StaffAuth` raises, and one-time codes return `unavailable` in OIDC mode.
- **Decision: library versions.** Streamlit **1.50.0 → 1.54.0**; **Authlib 1.9.11** pinned (it brings `joserfc`).
  - Streamlit 1.50 works only with Authlib ≤ 1.6.5. Those Authlib releases carry the JWS signature-bypass (CVE-2026-96760), HMAC algorithm-confusion (CVE-2026-114615) and login-CSRF (CVE-2025-68158) advisories, all fixed in 1.9.x. Streamlit 1.50 and 1.52 also carry CVE-2026-33682 (Windows SSRF) and CVE-2026-10804.
  - 1.54.0 is the smallest Tornado-based release that runs Authlib 1.9 and has no known advisories (checked on OSV). 1.68 moves to Starlette and was rejected as too large a change.
  - The full suite (717 tests) passed on 1.54.0 before any code change. `oidc.dependency_problems` refuses OIDC mode on older versions.
- **Deployment requirements (engineering, not hospital policy):**
  - TLS termination plus HSTS at the proxy: the Streamlit login cookie has no `Secure` flag of its own.
  - **A single replica, or sticky sessions**: the OAuth state cache is in-process.
  - Minimal scopes (`openid` plus what the provider needs): the claims cookie is limited to about 4 KB.
  - Secrets come from `--secrets.files <path>` (a TOML file or a Kubernetes secrets directory) or the platform secret store, never from the repository or `.env`. `config.load` copies only allow-listed `ASKNONE_*` keys into the environment, never `[auth]`.
- **Testing without real credentials:**
  - `tests/oidc_test_idp.py` is a localhost-only provider with synthetic users and deliberately bad tokens. Its key and client secret are generated per run.
  - `tests/test_staff_oidc.py` covers policy, mapping, sessions, separation, four-eyes approval and isolation.
  - `tests/test_staff_oidc_flow.py` runs real login round trips against `app.py`.
  - `tests/browser/oidc_server.py` plus `staff_oidc_smoke.py` form the browser matrix.
- **Consequences and hospital decisions:**
  - **Hospital/founder decisions needed** (nothing here is invented):
    - which identity provider (the hospital's own, or a managed one for a pilot);
    - the issuer, client registration and redirect URI;
    - which claim is the stable subject;
    - the directory bindings (who maps to which AskNone account);
    - whether to force re-authentication or MFA (`client_kwargs` such as `prompt`, `max_age`, `acr_values`);
    - the role-to-permission matrix;
    - whether doctors need a second factor;
    - whether 30-minute idle and 12-hour absolute limits fit the hospital's policy.
  - **Residual risks:**
    - login CSRF is reduced by the confirmation step, not eliminated;
    - signing out of AskNone does not sign out of the identity provider;
    - provider-side account disablement takes effect only at the next sign-in or when the directory binding is removed (sessions still end within 12 hours, and within 30 minutes of inactivity).
  - The MIMIC access identity (ADR-006) is still self-asserted, behind `patient.view_all`.

## ADR-010: Configuration registry: versions bound to a content hash, four-eyes approval, activation and rollback

- **Status:** Accepted (2026-12-14). The two-person rule for safety-relevant sections is an engineering default that **needs founder confirmation**.
- **Requirement:** ADR-008's `approval` block was a self-declared field in the file. Anyone who could edit the file could mark it approved. In file mode, a changed file was picked up on the next request with no review. Production must not depend on an editable self-declared field, and an approval must bind to the exact content approved.
- **Options considered:**
  - (a) Sign the manifest file (detached signature). Needs key management and still leaves no workflow. Rejected for now.
  - (b) Approvals in git (pull-request review). Good for engineering changes, but it does not bind a running database to a version, and hospitals' operational staff do not use git.
  - (c) **A registry in the deployment database**, with immutable versions keyed by the SHA-256 of their canonical content, separate approval records by authenticated staff, and an explicit activation pointer. Chosen.
- **Decision** (`asknone_hospital/config_registry.py`; tables `config_versions`, `config_approvals`, `config_activations`):
  - **propose** (`config.propose`): validates, runs the conformance gate on a throwaway database, stores the content and its fingerprint, and records which sections changed. A proposal that fails the gate cannot be approved.
  - **approve / reject** (`config.approve`): the approver must not be the proposer, a note is required, and the approval names the fingerprint. Sensitive sections (`routing`, `escalation`, `teams`, `journey`, `data_domains`, `thresholds`) are flagged for the approver.
  - **activate** (`config.activate`): only an approved version. **Rollback is activating an earlier approved version**; history is never rewritten.
  - **Runtime** (`ASKNONE_CONFIG_SOURCE` = `file` | `registry`; default `registry` in production): the app loads the active version, **re-hashes it** and refuses it if the content no longer matches (tampering), or if it has no approval row. In production it also refuses synthetic adapters, and accepts an approval or activation only if it was made through the configured hospital identity provider: provider `oidc:<ASKNONE_STAFF_OIDC_ISSUER>`, an HTTPS, non-loopback issuer (2026-12-15; demo or test-provider approvals are refused). Production refuses `file` mode.
- **Consequences:**
  - Production can only run configuration approved by two authenticated people, so production needs ADR-009's real identity provider first. That is intended.
  - The `approval` block in the file is now informational.
  - **Founder decisions:** whether two people are enough for safety-relevant changes (or whether clinical governance must be one of them), and who holds `config.approve`.

## ADR-011: All hospital-sourced patient fields go through the data ports

- **Status:** Accepted (2026-12-14).
- **Requirement:** ADR-008 ported only insurance and billing. Queue and appointment status, delays, diagnostics, bed and surgery notes and pharmacy notes still came straight from AskNone's synthetic table, so a hospital without those feeds would have been shown invented values.
- **Decision:**
  - Four more domains, grouped by the **source system** that would provide them:
    - `visit`: appointment status, visit date, next update, queue note, delay;
    - `diagnostics`: report status;
    - `inpatient`: bed and surgery notes;
    - `discharge`: pharmacy note.
  - Each has an adapter, an owner team and an `<domain>_information_request` route in every manifest (a manifest missing them is refused with a clear reason).
  - An unavailable domain is **stated** ("… status: not available to me") and the question still reaches its owner team. A patient-reported long wait still escalates when the queue feed is unavailable.
  - Demo mode's invented per-patient text never answers for a domain the hospital cannot provide (a leak found while testing).
  - The release gate checks each domain with a synthetic patient that holds that domain's data, in normal and demo mode.
- **Not ported, on purpose:** `last_doctor_update` is clinical narrative. It belongs to the doctor-approved content workflow (CLAUDE.md §4.4), not to a data feed.

## ADR-012: Staff roster and deterministic on-duty assignment

- **Status:** Accepted (2026-12-14). Default timings are engineering defaults; real shift patterns, cover rules and the escalation matrix **need the hospital**.
- **Requirement:** The manifest named one contact per team. Nothing knew who was actually working, what happens at night or at weekends, or what happens when the assigned person does not accept (pain point #1: "nobody owns the problem").
- **Options considered:** (a) integrate a hospital rostering system: no interface exists to integrate with; (b) roster data in the manifest: shifts change daily, and the manifest is an approved, slow-moving configuration; (c) **a roster table entered by supervisors**, with a demo seed. Chosen, with a future adapter in mind.
- **Decision** (`asknone_hospital/roster.py`; table `roster_shifts`, UTC; handoff columns `assigned_staff_id`, `assignment_basis`, `tried_staff_json`):
  - The on-duty primary is assigned, then the backup; ties are broken by shift start, then staff id. Only active members of the team are assigned.
  - **No roster for a team** (no shift ending within the last 7 days): the manifest contact is kept, which is the pre-roster behaviour. A lapsed roster therefore falls back rather than reporting the team uncovered forever.
  - **Roster exists but nobody is on duty:** the request stays with the team queue and is audited `handoff.unstaffed`. An URGENT request is due at once, so the escalation chain is reached without waiting.
  - **A missed accept** moves to the next on-duty member of the same team first, then up the chain; chain steps are also assigned through the roster. **URGENT requests skip the backup** and go straight up the chain, as before the roster: a backup would get the escalated SLA window, which can exceed the safety floor's accept limit.
  - Supervisors add or cancel shifts (`roster.manage`). A cancelled shift means "unavailable now".
  - Time zones: everything is stored and compared in UTC. Display in hospital local time is a UI task (the manifest has no time-zone field yet).
- **Consequences:**
  - **Hospital inputs needed:** shift patterns, cover and on-call rules, holiday handling, the real escalation matrix, and whether urgent items should ever try a same-team backup before the chain (the default is no).

## ADR-013: Operational metrics, structured events and a background worker

- **Status:** Accepted (2026-12-14).
- **Requirement:** Measure whether loops close (the PDF's promise), not chatbot volume. Make integration failures visible. Stop SLA escalation depending on someone having the staff console open. Keep patient content and tenants out of analytics.
- **Decision:**
  - `metrics.operational` computes from `handoffs` and `audit_events` only:
    - time to accept, first staff reply and resolve (median and p90);
    - open and overdue requests; SLA breaches; chain escalations; backup reassignments; requests created with nobody on duty;
    - family confirmation and reopen rates; repeat requests absorbed by de-duplication;
    - data-unavailable requests per domain; workload per team and staff id; assignment basis; security denials.
  - It never reads message text, summaries, audit details text or patient names. It is labelled with the hospital id and configuration fingerprint. Staff read it through `StaffScope.ops_report` (`ops.view`, audited); `scripts/ops_report.py` prints it as JSON.
  - `ports.HEALTH` counts adapter read outcomes (available / stale / unavailable / staff_task / failed) per adapter and domain, in-process.
  - `observability.event` writes JSON lines with an **allow-list** of scalar fields (ids, types, statuses, counts). Every audit event emits one; it is off unless `ASKNONE_EVENT_LOG=1`.
  - `scripts/worker.py` runs `workflow.run_all` on a timer, or once with `--once` for cron or Task Scheduler. It is safe to run beside the app because every job runs in `BEGIN IMMEDIATE` transactions.
  - **AI and agent evaluation** stays where it already is: the synthetic scenario sets (`synthetic_scenarios.py`, `simulation/`, with held-out and fresh sets), the conformance gate, and the live smoke script. Corrections become reviewed changes to rules and eval sets (CLAUDE.md §1).
- **Consequences:** In-process health counters and a JSON-lines log are not a monitoring system. Traces, alerting and multi-process aggregation come with the production backend (ADR-014).

## ADR-014: Production backend (revisits ADR-002): when, not whether

- **Status:** Accepted as the direction, **build deferred** behind explicit triggers (2026-12-14). Supersedes ADR-002's "pending".
- **Requirement:** ADR-002 proposed FastAPI, PostgreSQL, a Postgres job queue and SSE without evaluating them. We need to decide whether and when to build them, and how, without rewriting working, tested logic or running two diverging implementations.
- **What changed since ADR-002:**
  - The platform model (manifest, ports, registry, roster, metrics) and both service boundaries (`PatientScope`, `StaffScope`) now exist as **framework-free Python**.
  - A worker exists.
  - What Streamlit plus SQLite still cannot give:
    - an HTTP API for a separately developed frontend or mobile app;
    - multi-host writers;
    - row-level tenant isolation;
    - managed backups, encryption at rest and point-in-time recovery for real patient data;
    - SSE or push at scale.
- **Options considered:**
  - (a) Build FastAPI and PostgreSQL now. Rejected now: no consumer of the API exists, no hospital or identity provider is chosen, and it would double the parity burden (ADR-001).
  - (b) Django. Mature admin, but its ORM and app structure would mean re-housing the Store rather than wrapping it. No gain over (c).
  - (c) **FastAPI as a thin HTTP layer over the existing service boundaries, plus a PostgreSQL implementation of the Store behind the same interface.** Chosen as the target.
  - (d) A rewrite in another language, or a backend-as-a-service. Rejected: it discards the tested Python rules, and a BaaS puts health data and authorisation logic in a vendor's hands.
- **Triggers** (build starts when the **first** one is real):
  1. A separately developed frontend or mobile app needs the v1 HTTP contract (`API_REFERENCE.md`, `openapi/`).
  2. A pilot with real patient data is approved. It needs Postgres-grade backups, encryption, row-level tenancy and audit retention.
  3. More than one application host, or a real HIS feed that needs a durable inbound queue.
- **Migration strategy (strangler, no duplicated logic):**
  1. Extract a `Store` protocol from the current SQLite class. Add a Postgres implementation. Run the **same** unit suite and conformance gate against both.
  2. Take an Alembic baseline from the current schema. Copy data with a one-off, verified script.
  3. FastAPI routes call `PatientScope`, `StaffScope`, `Registry` and the roster as they are. No business rule moves into a route.
  4. The worker moves to a Postgres job table (`SKIP LOCKED`).
  5. Streamlit becomes an internal console that calls the API, or is retired once a frontend reaches parity.
- **Consequences:** Nothing is built now. **Founder question:** does a separately developed frontend exist or have a date? That is the most likely first trigger.

## ADR-015: Synthetic hospital environment, synthetic source adapters and the MIMIC quarantine

- **Status:** Accepted (2026-12-16). Details: `SYNTHETIC_ENVIRONMENT.md`, `DATASET_GOVERNANCE.md`.
- **Requirement:** Exercise the six data ports, the patient and staff interfaces, roster assignment, SLAs and escalation against realistic, reproducible data for hospitals of different digital maturity, without real patient data, without rewriting the core, and without using datasets we are not authorised to use.
- **Decision 1: quarantine MIMIC.** The project owner is not authorised to use MIMIC for AskNone.
  - A code-level lock (`mimic.QUARANTINED`) replaces the env-var switch.
  - The importer, reader and scripts refuse to run, and the operator sees a refusal.
  - Local files move to `data/quarantine/`.
  - Options rejected:
    - deleting the code: irreversible before the review;
    - an env-var override: self-asserted, the same weakness as ADR-006's identity.
  - The quarantined code's tests stay, on fabricated data.
- **Decision 2: data sources.**
  - **Synthea v4.0.0** for synthetic clinical records (FHIR R4 preferred over CSV: it is what a hospital interface would expose, and the mapping can be reused by a future `fhir_r4` adapter). The jar, seed, reference date and **JVM time zone** are pinned.
  - **AskNone's own seeded operational generator** covers what clinical data lacks: staff, rosters, TPA, billing in INR, ADT and appointments.
  - Rejected for now: SPARCS and NidaanKosha-100k (terms unconfirmed).
- **Decision 3: adapters, not a demo database.** Two new adapters read a generated, read-only, per-hospital source SQLite:
  - `synthetic_ops`, for any domain;
  - `synthea_fhir_r4`, for visit and diagnostics only.
  - They report `verification='synthetic'`. They fail closed on unlinked, foreign-tenant, malformed, conflicting or cross-patient data.
  - Options rejected:
    - (a) filling `prototype_record` columns from Synthea: it would bypass the port contract and push USD and payer data into INR and insurance fields;
    - (b) a FHIR server (HAPI) in Docker: infrastructure without a requirement; the mapping, not the transport, is what needs testing.
- **Decision 4: minimal core changes.**
  - `read_domain` passes the hospital id to `tenant_aware` adapters only.
  - `SYNTHETIC_ADAPTERS` is refused in production by `production_blockers`, which the startup guard, the registry and the release gate share.
  - `ADAPTER_DOMAINS` validation.
  - Conformance judges domains by port status on its own clock.
  - Future-dated observations are stale when a freshness limit applies (a defect found by the environment).
- **Decision 5: separation.**
  - Generation lives in `synthetic_env/`, which the app never imports (test).
  - Generated output stays local and git-ignored. Synthea output is not redistributed, because its generated-data terms are unverified. Tests use a hand-written fixture.
- **Consequences:**
  - Two fictional hospitals run on one core with no workflow code of their own.
  - Seven deterministic scenarios and a validator cover the requested quality dimensions.
  - The domain model is unchanged. Proposals for `inpatient.admitted_at` and `discharge.expected_at`, and for per-field adapters, are recorded and not built.
  - None of this validates real hospital workflows.

## ADR-016: A coordination clock with an explicit simulation time for synthetic demonstrations

- **Status:** Accepted (2026-12-16).
- **Context:** The synthetic sources (ADR-015) are a snapshot stamped around 15 Dec 2026 10:00 IST. The app judged freshness, SLAs, the roster and scheduling on the real clock. So the snapshot went stale a few hours after it was built. The generated roster (14–17 Dec 2026) also lapsed, and every team then read as unstaffed. "Booked" appointments became past appointments. A reproducible demonstration therefore needed a rebuild every day. Two constraints apply: freshness validation must not be weakened, and stale data must never look fresh in production.
- **Options considered:**
  - (a) Re-stamp the source's timestamps to "now" on startup. **Rejected.** It fabricates freshness: a record would claim an observation that never happened. It also breaks the content digest that proves reproducibility, and the same code path could one day make stale hospital data look current.
  - (b) Disable or widen the freshness limits for synthetic hospitals. **Rejected.** It weakens exactly the checks the environment exists to exercise.
  - (c) Rebuild the source daily. This is reproducible only per day, and it still leaves the roster and appointments out of step during a demo.
  - (d) **An injectable coordination clock.** It runs on real time by default. An explicit simulation time can be configured for synthetic demonstrations only. **Chosen.**
- **Decision** (`asknone_hospital/clock.py`):
  - **Two clocks.** The *security* clock is always real. It governs patient and staff sessions, one-time codes, OIDC `iat` freshness, configuration-registry approvals and log timestamps. The *coordination* clock (`store.now()`) governs data-port freshness, SLA due times and escalation, roster coverage and assignment, scheduling, follow-ups, the scheduler tick and the timestamps of coordination records (messages, handoffs, their audit events). In a simulation the whole coordination timeline is in simulation time, so every SLA comparison is simulation time against simulation time.
  - **Configuration.** `ASKNONE_SIMULATED_TIME="<simulation start>@<real anchor>"`, both ISO 8601 with an offset. The clock *advances* at the real rate from that pair: `now = start + (real now − real anchor)`.
    - Both anchors are explicit, so the patient surface, the staff surface and `scripts/worker.py` compute the same time on a shared database. Anchoring on process start would let them drift apart.
    - It never freezes (a frozen clock never breaches an SLA) and has no rate setting.
    - Without the variable, behaviour is unchanged.
  - **Guards** (`auth.settings.coordination_clock`, in `validate_startup` and the worker):
    - production refuses any simulation;
    - a simulation needs an explicit scratch `ASKNONE_DB_PATH`, never `data/asknone_demo.db`;
    - a malformed value refuses to start and never falls back to real time.
  - **A database keeps one timeline** (`deployment_meta.timeline`, `Store.bind_timeline`, `TimelineMismatch`):
    - simulated records are never read on the real clock, and real-time records never on a simulated clock;
    - databases from before ADR-016 that hold records count as `system`;
    - the binding is audited as `clock.simulated`.
  - **Freshness rules are unchanged.** `ports.read_domain` still applies the domain's age limit and the 5-minute future-skew rule. They are judged against the coordination clock. Nothing is re-stamped: a snapshot reads as it did at generation time, and goes stale in simulation time exactly as a feed would in real time.
  - **Visibility.** Every page of both surfaces shows a "SIMULATION TIME" banner with the simulated time (IST and UTC) beside the real time. `prepare-db` and the browser harness start the simulation at the environment's `AS_OF` by default; `--clock real` opts out.
- **Consequences:**
  - The synthetic hospitals can be demonstrated on any day, reproducibly. Shift changes and night cover can be shown by starting the simulation at that time (`--sim-start`).
  - A simulation moves forward only at the real rate. To demonstrate a missed accept, an operator either waits for the SLA or moves the request's due time in the scratch database, as the browser checks do. A fast-forward control was not built: no requirement yet.
  - **Supersedes one review fix** (`PLATFORM_EVOLUTION_PLAN.md`: "PatientScope.get_patient evaluated freshness on the wall clock … uses the auth clock"). The patient screen now judges freshness on the coordination clock. In production both clocks are the real clock, so behaviour there is unchanged. On a simulated clock the session clock would have made every synthetic domain stale. The test now also proves the session clock does *not* decide (`test_review_fixes.PatientScopeClock`).
  - Message and audit timestamps of a simulated database are simulation time. That is consistent within the scratch database, and production can never be in that mode.
  - Still open: the FHIR visit mapping has no clock. On the *real* clock, a generated "booked" appointment whose date has passed is still described as booked, with its date. Hospital B's visit domain has no freshness limit. A future `fhir_r4` adapter that reuses the mapping needs a hospital decision on how to treat past appointments (`SYNTHETIC_ENVIRONMENT.md` §7).

## ADR-017: Insights dashboard: read-only aggregates from request history, with a grounded "Ask your data"

- **Status:** Accepted (2026-12-18). Details: `INSIGHTS_DASHBOARD.md`.
- **Requirement:** Customers asked for an insights dashboard for hospital administrators (pattern of a customer-experience insights page): summary, KPIs, trends, categories, department performance, family outcomes, data availability, filters, and natural-language questions. Constraints: no new backend or API; tenant isolation; the coordination clock (ADR-016); no message text, identifiers or clinical records; the LLM never the authority; no invented satisfaction measures; read-only analytics.
- **Options considered:**
  - (a) Extend `metrics.py` (ADR-013). It reads current rows and aggregate event counts, which lose facts this page needs: a reopen clears `resolved_at`, escalation overwrites `assigned_to`, and the escalation tick re-logs `handoff.sla_breached` on every pass. Kept for the Operations page, unchanged.
  - (b) Summary tables maintained on write. Faster at scale, but a second source of truth, a migration, and every lifecycle method would need to keep it right. No scale requirement yet.
  - (c) Text-to-SQL for questions. Rejected: the model would choose what to read, so it could reach text columns or other tables; answers would not be checkable.
  - (d) **A pure aggregator over `handoffs` plus lifecycle `audit_events` (event type and time only), and questions routed to a fixed set of topics whose figures are computed in code. Chosen.**
- **Decision:**
  - `asknone_hospital/insights.py` builds one in-memory record per request from its history (first acceptance, every resolution and reopen, first breach, escalations, duplicates), falling back to the row when history is missing and reporting how many did. Two fixed `SELECT`s; never `details` (staff reply text), never text columns. Requests are attributed to the team they were first routed to.
  - Filters are validated against this hospital's manifest (a team or category from elsewhere is refused). Days are hospital-local (IST); "now" is `store.now()`; nothing after "now" counts; unfinished trend buckets are flagged.
  - Access only through `StaffScope.insights` / `ask_insights`, permission `ops.view` (supervisor, auditor). Reads and questions are audited; the question text is not stored.
  - "Ask your data" (`insights_ask.py`): screen (identifiers, phone numbers, patient names refused before any read) → route to at most 4 of 12 topics (keyword rules; optionally the fast model picks, validated) → compute those figures → optionally the main model words them → a grounding check rejects any number not in the figures, causal claims, satisfaction claims and identifiers. Claude off, unavailable or rejected: the computed answer, labelled as such. Two new call sites, `insights.pick_topics` (Haiku 5.5, thinking disabled) and `insights.answer` (Sonnet 5.5, effort low, cached system prompt), through `llm_client.call` (fail closed), wire-tested.
  - Family confirmation is labelled an operational closure signal, never satisfaction. No composite or AI score.
  - Synthetic history for the demonstrations is generated through the real workflow (`synthetic_env/workload.py`, opt-in `--workload-days`), never by inserting rows.
- **Consequences:**
  - Figures survive reopen, escalation and repeated ticks without double counting; definitions are documented and tested.
  - Aggregation is O(requests) in Python per filter change (0.53 s for 6,000 requests), cached per data version. At hospital scale the production backend needs SQL aggregation or summary tables (ADR-014); the definitions carry over.
  - Port read health on the page is process-local (`ports.HEALTH`); the persisted availability signal is the information-request count. Persisting read outcomes is planned.
  - Fixed along the way: `handoff.duplicate_suppressed` was stamped with `store.now()` instead of the caller's `now`, so on a replayed or simulated timeline it landed at the wrong time.

## ADR-018: Member ID and date of birth check inside the patient chat

- **Revised 2026-12-26:** the owner removed the check for relatives too, in the hosted synthetic demo (`ASKNONE_RELATIVE_ID_CHECK=off`): a relative's own sign-in opens the record they were given access to. What this gives up: somebody holding a relative's unlocked phone sees the bill, insurance and reports. The code default stays `on`, and production refuses `off`.
- **Revised 2026-12-22 (same day):** the owner removed the check for a signed-in patient: their own session (the one-time code, or the demo picker) is enough. It now applies only to an attendant with `view_record`. `PatientAuth.session` marks a patient session confirmed; the attempt limits, masking and staff fallback are unchanged for attendants.

- **Status:** Accepted (2026-12-22), demo mode. The founder asked for it: the assistant must ask for a member ID, so that someone pretending to be the patient cannot pull out their information.
- **Problem:** After sign-in nothing checked who was typing. A phone left unlocked, or the demo picker (which skips the code), opened the whole record.
- **Options considered:** (a) let the front-door chat find a patient by a typed ID: rejected, identity would then come from typed text (CLAUDE.md §4.6); (b) ask on the sign-in screen: less natural, and general questions would need an ID too; (c) **a second check inside the signed-in chat, only when the record is needed. Chosen.**
- **Decision:**
  - The session still decides which patient this is. The typed details are only compared with that patient's own, in code and in constant time. The model never asks for, sees or judges them.
  - Everything that says nothing about the patient stays open: emergencies, symptoms, complaints, a person, hospital information, listed prices. Any other intent, including a new one, asks first (`agent.OPEN_INTENTS`). The original question is answered straight after the check.
  - The result is stored on `auth_sessions`, never on the conversation, because conversations are reopened by later sessions. Until it passes, `PatientScope` hides the record, memory, bookings, requests and earlier messages.
  - 3 wrong answers per session and 6 per patient per hour, then staff verify (`identity_verification`). The reply never says which detail was wrong.
  - `auth/idcheck.py` masks both details before the message is stored, logged or sent to a model.
  - An attendant is asked for the patient's details and still needs `view_record`.
- **Consequences:**
  - A member ID and a date of birth can be known by family or by anyone holding the card. The one-time code is the stronger proof; this check adds to it and does not replace it.
  - Someone with a signed-in session can use up the hourly attempts and send the real patient to staff for up to an hour.
  - The details are synthetic (`identity.DEMO_ACCOUNTS`). Which details to use, where they come from and the limits are hospital decisions. Without a source the check fails closed.
  - The Hindi wording has not been reviewed by a native speaker.

## ADR-019: Hosted synthetic demonstration: one server, an access gate and a presenter's control panel

- **Status:** Accepted (2026-12-23), demonstrations only. Built and tested locally; not deployed.
- **Problem:** Show the real application to hospitals from an iPad, over a public address, with data that survives restarts and can be reset between meetings. Demo sign-in alone cannot face the internet: its accounts are listed on screen. Simulated feeds also go stale 78 minutes after the clock starts, and the clock was fixed when the process started.
- **Options considered:** (a) FastAPI and PostgreSQL: no demo needs them, ADR-014 still holds; (b) `ASKNONE_ENV=production`: refuses synthetic adapters, rightly, and must keep doing so; (c) HTTP basic authentication: no sign-out or roles, and unreliable for Safari WebSockets; (d) **the existing app and worker in Docker Compose, behind Caddy and a small cookie gate. Chosen.**
- **Decision:**
  - `ASKNONE_PUBLIC_DEMO=1` marks the deployment. Start-up then refuses any configuration that is not this exact demo (`public_demo.problems`): synthetic manifest and marked database, strong separate secrets, no code in the logs, no picker, both Claude caps.
  - **Two locks.** The gate (`scripts/demo_gate.py`) checks every request, and the app verifies the same signed cookie before it draws anything. Staff and patient sign-in stay unchanged behind it. Roles: `operator` and `guest`.
  - **The clock lives in the database** (`deployment_meta.simulated_time`), so app and worker agree without a restart. A reset copies the untouched baseline back and starts a new clock. No timestamp in the data is rewritten.
  - A lock file shared by worker tick, page escalation, reset and restore stops an old clock from escalating a new baseline. A second lock allows one worker.
  - **Scenarios act through the real services** (`demo_control.py`): one-time-code sign-in, `PatientScope`, `StaffScope`. Each step checks its result in the database before it is shown as done. Steps are audited as simulated.
- **Consequences:**
  - One shared hospital: a reset affects every viewer.
  - The presenter can read all demo codes. That is acceptable only because every account is invented.
  - This says nothing about production readiness. ADR-014 is unchanged.

## ADR-020: The hosted demo uses only AskNone-generated data and Always Free hosting

- **Status:** Data source superseded by ADR-021 (2026-12-25); hosting still applies. Accepted 2026-12-23, project owner. Changes ADR-019's data source and hosting. Not deployed.
- **Problem:** ADR-019 needed a paid server and an upload of a Synthea-derived file. The owner allows neither.
- **Options considered:** (a) strip the Synthea rows from Hospital B's file: easy to get wrong, and leaves its links and labels; (b) switch Hospital B to other adapters: breaks the local environment; (c) **a separate fictional hospital served only by AskNone's generator, built on the server. Chosen.**
- **Decision:**
  - `hospital-cloud-demo` copies Hospital B's invented teams and targets, but serves visit and diagnostics from `synthetic_ops`. It is defined in `manifests.HOSTED`, outside `HOSPITALS`, so the A/B tooling never sees it.
  - `demo_env.py init` generates the source itself. The compose file mounts no dataset.
  - The start-up guard refuses the Synthea adapter and any source with FHIR or Synthea content. `pack_demo.py` uploads an allowlist.
  - Host: one Oracle Always Free A1 (ARM64) server, never upgraded to Pay As You Go, with an `sslip.io` name.
- **Consequences:**
  - The hosted demo no longer shows the FHIR adapter. That stays a local demonstration.
  - Free hosting has no guarantee: capacity may be missing, and Oracle may reclaim an idle server. Data can be regenerated in seconds, and backups can be copied off.

- **Update, 25 Dec 2026 (gate limits, Quick Tunnel):** behind a tunnel every visitor had one address, so one person's wrong passwords locked out all. Caddy now passes the visitor address to the gate in `X-Demo-Client`, taken from `Cf-Connecting-Ip` only when the sender is in `TRUSTED_PROXY` (default: nobody). Limits are per visitor and account, per visitor, and in total. Attempts are counted before the password check, so parallel guesses cannot pass, and one account's sign-in no longer clears another's count. Trade-off: about 100 wrong passwords from several addresses can still pause new sign-ins for up to 10 minutes. Accepted, because removing the total would remove the bound on guessing.
- **Update, 25 Dec 2026 (first screen):** past the gate, everybody now lands on the AskNone front page instead of the sign-in card (visitors) or the dark control panel (presenter). Presenters open the panel with one button, or `?view=app`; the URL only picks a screen, every role and session check is unchanged. Streamlit shows its own placeholder and controls before `app.py` runs, so the image build puts an AskNone loading screen in Streamlit's `index.html` (`scripts/demo_loading_page.py`; the build fails if a new version no longer fits). Rejected: another frontend framework, since the page already existed and only the starting view was wrong. The minimum access password is 8 characters for the temporary demo (owner's request); use 14 or more on a server that stays up.

## ADR-021: The hosted demo runs on Synthea-backed patients

- **Status:** Accepted (2026-12-25, project owner's request). Replaces ADR-020's data source.
- **Problem:** the hosted demo showed eight hand-written patients with no medical history. The owner asked for the existing Synthea dataset to be the clinical foundation of the demo people actually open, with no silent fallback to invented patients.
- **Options considered:** (a) import the clinical rows into AskNone's own database: needs a migration, and a reset could lose or duplicate them; (b) pair the old invented names with Synthea records by age, as Hospital B does: the name and the history would describe different people; (c) **make the patients the Synthea people, and extend the existing read-only per-hospital source. Chosen.**
- **Decision:**
  - `synthetic_env/cohort.json` names 20 of the 40 patients. `curate.py` writes a reduced copy of their records into the source that already serves insurance, billing and beds. Dataset ids, links and dates are kept. The original dataset is only read.
  - `asknone_hospital/clinical_record.py` reads it, fail-closed, through `StaffScope.clinical_record` (same rule as the patient record, audited). The family chat, `PatientScope` and every module that can call Claude cannot reach it (static test).
  - A database records where its patients come from (`deployment_meta.patient_source`) before first use, so the prototype's sample patients never enter it.
  - `demo_env.py init` checks the supplied file with the full validator, installs a copy, and builds the baseline. Missing or incomplete data stops the start with the command that fixes it. A database built from other data is kept under another name, never deleted.
  - Operational facts (stage, admission, bed, insurance, bill, requests) stay AskNone's own, and the screens keep the two apart.
  - SNOMED CT and ICD-10 text is replaced by our own wording, and ADA codes, copyrighted questionnaires, social history, notes, names of real hospitals and costs are left out. A term nobody has reviewed fails the build.
- **Consequences:**
  - The dataset is not in Git, the image or the upload package. Whoever runs the demo builds it (same pinned Synthea release, same digest) or receives the file.
  - ADR-020 said no Synthea-derived file may go to a server. This decision covers the owner's PC, with or without the tunnel. **Copying the file to a rented server needs the owner's explicit confirmation first.**
  - The histories are American: names, vaccines and medicines follow Synthea's US model.

## ADR-022: In the hosted demo, a staff request opens only when somebody asks for a person

- **Status:** Accepted for the hosted demo (2026-12-26, requested by the person preparing the client demo). Off everywhere else. Uncommitted; the branch owner has not reviewed it.
- **Problem:** AskNone opened a request for 234 of the 579 practice messages, among them "I want to see an ENT doctor" and "where is the pharmacy". A symptom always went to a nurse. The client demo should let AskNone finish the conversation, and suggest the right doctor for a symptom.
- **Options considered:** (a) change each rule that opens a request: many places, easy to miss one, and every other hospital changes too; (b) let Claude decide: against "the LLM is never the authority"; (c) **one switch checked in `Turn.open`, the only place a chat opens a request. Chosen.**
- **Decision** (`ASKNONE_HANDOFF=on_request`, `asknone_hospital/self_service.py`):
  - A chat opens a request only for danger signs, deterioration, a locked identity check, an explicit wish for a person, or a "yes" to "Would you like me to pass this to the … team?". That yes opens the same type, for the same team, that the rule wanted.
  - A symptom gets a department, a free time with its doctor (today first), and a kind first sentence. The line "if it gets severe, go to Emergency" was removed at the demo owner's request (2026-12-27); it stays when the chat already had a danger sign and the message names no other complaint. **Put it back before any real patient uses this.** Fixed text: no cause, no severity, no advice. The department comes from the patient's words. The record's department is used only for medicine, treatment or result questions, and for wounds after surgery. Oncology and Transplant are never inferred. An admitted patient is told to tell the ward nurse.
  - When nothing was opened, the reply uses a `self_…` text that claims nothing, and a sentence from Claude that claims staff were told is dropped.
  - Hospital-wide demo facts (visiting hours, parking, pharmacy) may be used when the manifest is marked as a demo. The mock patient facts may not.
  - Replies are one or two sentences, with the person's first name and their own word for the complaint (`asknone_hospital/brief.py`). Emergency, self-harm and overdose instructions and doctor-approved text keep their full length. A longer rewrite from Claude is dropped.
  - A doctor and a free time are named before the identity check, because the timetable is public. Booking still needs the check, and nothing is held.
  - A time they refuse or change ("wed is not possible", "after 11", "friday is better") is read by `scheduling.time_answer`, before and after the identity check. A refused day is not offered again in that chat, the time agreed before the check is the one offered after it, and nothing here books.
  - Misspelt danger signs, symptoms and "appointment" are corrected before the emergency check. This part is on for everybody.
- **Consequences:**
  - It moves away from the product promise that AskNone brings in the accountable person. A family that does not say yes is not followed up. Do not use it with real patients before a hospital has decided this.
  - The symptom-to-department list is **not reviewed by a clinician**. Suggesting a department is close to triage: a hospital must approve the list.
  - The background jobs (check-ins, bill check, overdue requests) still open and escalate requests by themselves.

## ADR-023: The hosted demo opens on a hospital website, already signed in as one fabricated patient

- **Revised 2026-12-28 (ADR-025):** the chat opens on one simulated old visit, and every session has its own chat. The points below about one shared, continuing conversation no longer apply.

- **Status:** Accepted for the hosted demo (2026-12-27, requested by the person preparing the client demo). Does not exist anywhere else. Uncommitted; the branch owner has not reviewed it.
- **Problem:** The client should see AskNone the way a family would meet it: a help button on the hospital's own website, with no sign-in, no patient list and no demo wording around it.
- **Options considered:** (a) a static copy of the page with the chat in a frame: a second app to serve and a session passed between them; (b) turn on `ASKNONE_DEMO_PICKER`: it signs in as *any* patient without a code; (c) **the same Streamlit app draws the page (`ui/site.py`) and signs in one hard-coded patient. Chosen.**
- **Decision:**
  - `ui/site.py` follows the layout, colours and headings of maaent.com. Its logo, photos, videos, accreditation badge, success figures and text are **not** copied: they belong to the hospital, and some videos name real patients. The drawings and wording are ours. The page says "Demonstration website" at the top and "This is not the official MAA E.N.T. website" at the bottom.
  - The chat window is the DemoPal window of `website/asknone-landing.html`, with one suggestion ("Need an OPD appointment") and a message box. It has no service journey. Sending, replies and rules are the ordinary ones: no file of the assistant changed.
  - The patient is Imroze (`PT-2001`), added to the live demo database when the page opens. There is no hospital record behind them, so the assistant says it cannot see a bill or a report.
  - `PatientAuth.site_sign_in` opens a session for that patient only, only when `ASKNONE_PUBLIC_DEMO=1` and in demo mode, after the access account was checked. Every other patient still needs a one-time code, and that sign-in now opens the full-screen view.
  - There is one conversation, kept in the database. A page opened within 30 minutes of the last message carries on; later it greets first. The transcript always holds everything.
  - The words "synthetic data" are on the presenter's and staff pages, not on this one. This is the one exception to "synthetic stays labelled", allowed because the page is behind the access account and says it is a demonstration.
- **Consequences:**
  - Everybody with an access account shares Imroze's chat: what one person types, the next one can read. Never type real patient details there.
  - The presenter's panel has no button on the page. Its address is `?view=app`.
  - Showing the page to anyone outside the client meeting, or making it public, needs MAA E.N.T.'s agreement.

## ADR-024: With self-service on, Claude answers a message no rule understood in its own words

- **Status:** Accepted for the hosted demo (2026-12-27, requested by the person preparing the client demo). Off everywhere else. Uncommitted; the branch owner has not reviewed it.
- **Problem:** Claude could only reword a fixed reply or pick a label. An open question ("what is the capital of France", "tell me a joke") got "Sorry, I didn't catch that", then "I'm still not following", also with Claude on. "A dog bit me" got the same, because no danger rule named bites.
- **Options considered:** (a) more fixed replies: never enough; (b) Claude answers everything: against "the LLM is never the authority"; (c) **the rules decide first, and Claude answers only what is left. Chosen.**
- **Decision** (`llm_writer.answer`, called from `agent._open_answer`; needs `ASKNONE_HANDOFF=on_request` and `ASKNONE_USE_LLM=1`):
  - It runs after the danger, clinical, consent, privacy, booking and record rules. It sees the chat, the first name, the date and the demo hospital's public facts, not the record.
  - For a medical message it returns `MEDICAL`, and the fixed doctor suggestion is sent. While a visit is on offer it returns `BOOKING` for a message about that visit, and the booking rules reply. After any other answer the offer stays open.
  - Its answer is refused when it holds a medicine, a dose, a new clinical label, a claim that something was done or passed on, an unknown name, or a price, clock time, phone number or visit day it was not given. It gets one more try, then the fixed reply is sent. At most two sentences are shown.
  - With the policy on, the label picker calls only health messages clinical. Before, everything unclear was "clinical".
  - Animal and snake bites, stings by scorpions and animal scratches (English, Hinglish, Hindi) are danger signs, by rule, for every hospital, with Claude on or off.
- **Consequences:**
  - General-knowledge answers are not checked for truth. Do not use this with real patients before a hospital has decided it.
  - The bite rule is **not reviewed by a clinician**. It also fires for an old bite ("a dog bit me last year"). Insect bites are not included.
  - An open question uses three or four model calls, five when the answer is refused once. With 400 calls a day that is about 100 open questions; over a limit the fixed replies come back. It takes about three to six seconds.
  - What is typed in the chat goes to Anthropic. Type no real patient details.

## ADR-025: The hosted demo simulates a patient who returns after years: the chat starts from the old visit

- **Status:** Accepted for the hosted demo (2026-12-28, asked for by the person preparing the client demo: an ENT hospital wants returning patients recognised after years). Simulation only. Uncommitted; the branch owner has not reviewed it.
- **Problem:** Show how a patient last seen in 2022 would chat in 2026: AskNone names the old visit and continues from it.
- **Options considered:** (a) a `visit_records` table with a doctor's form: that is the real product, and it needs the hospital's answers first (where the 2022 records are, who owns them); (b) read the synthetic hospital source: ADR-021 keeps those histories away from the chat; (c) **one fictional visit in code (`public_demo.SITE_VISIT`). Chosen.** No schema change, no patient data.
- **Decision:**
  - **Revised the same day:** the first version asked for member ID and date of birth. The owner removed that step for the simulation: the page is signed in as Imroze, as in ADR-023, and says the old visit at once.
  - The first message is fixed text with the doctor, date and problem of the recorded visit, and asks "the same problem today, or something new?". "Same" offers a time in that visit's department. "New" asks what it is. Rules decide this, not the model.
  - Questions about the old visit are answered from the record. Whether to take an old medicine again goes to the doctor.
  - Every signed-in session has its own chat, so a reload is a new visit. Old chats are not shown or continued. They stay stored: staff handoffs and the audit trail need them.
- **Consequences:**
  - This is a narrow exception to "histories never reach the chat or Claude": once the old visit is named in the chat, later model calls see it as conversation history. Acceptable only because it is fictional. Real records need an approved arrangement first.
  - AskNone never says it is the same illness. It repeats the patient's answer as a booking; the doctor decides.
  - Whoever opens the demo sees the old visit. Real patients must be verified first (one-time code sign-in, ADR-007) before any past visit is named.
  - Recording visits, importing old files and a doctor's history page are not built.

## ADR-026: The hosted demo plays whole hospital journeys in the chat, with a person only where one must approve

- **Status:** Accepted for the hosted demo (2026-12-28, asked for by the person preparing the client demo). Simulation only. Uncommitted; the branch owner has not reviewed it.
- **Problem:** Show a client the way from a booking to going home (medicine visit, surgery, insurance, long-term follow-up) without a hospital system behind it and without handing the chat to a person at every step.
- **Options considered:** (a) `demo_control.py` scenarios: they need an operator, and staff take over; (b) let Claude play the hospital: it could invent a diagnosis, a dose or a price; (c) **a fixed story in code (`sim_journey.py`), moved on by the patient's words or a button. Chosen.**
- **Decision:**
  - A booking on the front page starts the story. The complaint picks it: ear, throat or nose pain is a medicine visit; the old sinus problem, a hole in the eardrum and hearing loss are surgery stories with check-ups. The state is kept in the conversation's context. No table, record or bill is written.
  - Diagnosis, medicines, prices, dates, consent step and approval are fixed text. Claude only answers questions, from what the patient has already been told. A changed amount, an unknown medicine or a claim of approval is refused, and the fixed fact is sent.
  - **Cashless insurance and Aarogyasri need a person.** A real `insurance_escalation` request is opened. When the patient asks for news and nobody has taken it, the officer on the demo roster accepts, writes and hands back through the ordinary methods. A real staff member can take it first; AskNone then asks the patient what was decided and claims no approval itself. Until then AskNone keeps answering and never says it is approved.
  - Danger signs, new symptoms, complaints and a wish for a person keep their ordinary route. Whether to have the surgery, its risks and its pain are left to the doctor.
  - It works only with `ASKNONE_PUBLIC_DEMO=1` and only for the front page's patient.
- **Consequences:**
  - A deliberate exception, for fiction only, to "never invent bills or updates" and "only doctor-approved clinical content". **No clinician has reviewed the findings, medicines or timings.** With real patients every one of these must come from the hospital's systems.
  - "I've paid" is believed. Nothing is charged or checked.
  - The story runs ahead of the demo clock, so its later dates are its own and are not in the timetable or the staff console.
  - The simulated approval is written under a demo officer's name in the audit trail.
  - English only. A story step uses no model call; a question uses one or two.

## ADR-027: A rich, scripted front-page chat that a presenter drives

- **Status:** Accepted for the hosted demo as a prototype (2026-12-28, asked for by the person preparing the client demo, from a reference picture of another hospital's widget). Off by default. Uncommitted; the branch owner has not reviewed it.
- **Problem:** Show rich content (cards, buttons, time slots) in AskNone's look, with the approved tone, while no Claude credits are available, and with the presenter in control of what happens.
- **Options considered:** (a) restyle the ordinary chat: it cannot draw cards, and its slots run out between rehearsals; (b) write the whole script in JavaScript: a second copy of the approved wording that drifts; (c) **a small Python script engine that reuses `sim_journey.py`, drawn by one Streamlit component. Chosen.**
- **Decision:**
  - `ASKNONE_SITE_CHAT=script` turns it on. The ordinary chat is unchanged and stays the default.
  - `ui/site_script.py` decides every word and card; `ui/site_widget.js` only draws them and sets all text as text. The state lives in the browser session. Nothing is stored, no staff request is opened and no model is called.
  - Danger signs are checked first with the ordinary rules, also while the simulated person is in the chat. It does not claim that anybody was alerted.
  - It runs on the real clock and offers fixed times on the next three outpatient days, so rehearsals look alike.
  - The patient is Imroze and the doctors are fictional. The doctor named on the page never gets invented times or findings.
- **Consequences:**
  - **Not a safe front end for patients.** Every booking, report, approval, reminder and payment in it is made up, and no clinician has reviewed the content.
  - An unknown message gets a short apology and the next buttons, not an answer. English only.
