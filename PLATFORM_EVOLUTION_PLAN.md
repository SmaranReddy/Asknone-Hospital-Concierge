# Platform Evolution Plan: from prototype to a hospital-agnostic platform

**Input:** `AskNone_Architecture_Plan_Complete.pdf` (13 pages, received 14 Dec 2026; called "the architecture plan" below).
**Base:** branch `feat/patient-otp-auth` at `604e14d`. On 14 Dec the suite gave 600 tests, **1 failure**: a pre-existing clock bug, fixed separately in `1ed3274`. **Work branch:** `feat/platform-manifest-ports`.
**Decision record:** ADR-008 in `ARCHITECTURE_DECISIONS.md`.

The architecture plan sets the destination. This document decides what to build now, what to build next, and what to defer, given the code that already exists. It does not replace `BACKEND_ARCHITECTURE_AND_IMPLEMENTATION_PLAN.md`; it orders the work.

## 1. What the architecture plan asks for, in one paragraph

Build **one deterministic coordination core** that is identical in every hospital. Describe each hospital in a **versioned, schema-validated capability manifest**. Reach hospital data only through **typed port contracts** served by **adapters** (`fhir_r4`, `hl7v2_inbox`, `vendor_api`, `file_import`, `staff_entered`, `unavailable`). Adapters return **facts with provenance** (source, verification, observed time, freshness) and make no workflow decisions. When data is missing, never guess: state the age of a cached value, create an owned staff task, or say the data is unavailable and route the request. The LLM is optional and advisory. On top of that sits a **build-and-test layer**: schema validation, config versioning, contract tests, scenario simulation, evaluation, and a **release gate**. Generated configuration is always a draft until a human approves it. The success criterion is that **a new hospital is onboarded through configuration and reusable adapters, without changing core code.**

## 2. Where the repository actually is (verified by reading the code, 14 Dec 2026)

| Area | Reality |
|---|---|
| Coordination core | **Strong.** `storage.py` has the handoff state machine (atomic accept, owner-only actions, return-to-AI keeps the issue open, resolve, then confirm or reopen, de-duplication, SLA escalation, full audit). `agent.py` has the safety-first turn pipeline. 600 tests protect these. |
| Safety and policy | Deterministic floor (danger signs even while a human owns the conversation, clinical, consent and financial boundaries). The model may add an escalation, never remove one (ADR-004). |
| Understanding and wording | Keyword/regex NLU and English/Hindi templates. Optional Claude behind one fail-closed client (`llm_client.py`). This matches the architecture plan's §4 shape already. |
| Identity | Patient sign-in in demo mode, `PatientScope`, verified delegations (ADR-007). **Staff are unauthenticated.** |
| **Hospital configuration** | **Hard-coded.** `constants.py` holds this demo hospital's routing for 39 handoff types (team, priority, SLAs, reason, next step), its roster (`DEMO_STAFF`), escalation chain, thresholds, follow-up days and hospital info. `storage`, `agent`, `workflow`, `nlu`, `app` and `ui` import them directly. **A second hospital means editing core code.** This is the largest gap against the architecture plan. |
| **Hospital data access** | **No port layer.** The agent reads about 22 record fields (`insurance_status`, `estimate_inr`, `running_bill_inr` …) straight from AskNone's own synthetic `patients` table, with no source, verification status, observed time or freshness. Nothing can say "this hospital has no billing feed". |
| Missing data | The "not recorded, so I won't guess" behaviour exists for each handler, but it is not driven by configuration, and "not recorded" is not the same as "unavailable from this hospital". |
| Tenancy | Single tenant by construction. Nothing binds a database to a hospital. |
| Build-and-test layer | Unit tests plus `simulation/run.py` (scenario runner tuned to demo mode). No configuration validation and no release gate. |
| Backend | FastAPI, PostgreSQL, jobs, SSE: **proposal only** (ADR-002 Proposed, ADR-003 draft contract). |
| Channels, knowledge packs, tool registry, observability | Not built. One "tool" exists (mock appointment booking). |

## 3. Strategy and the main decision

**Build the architecture plan's portable core pieces inside the existing package now, as plain Python with no Streamlit, SQLite or web-framework dependency. Do not start the FastAPI/PostgreSQL backend in this increment.**

Why:
1. The architecture plan's Phase 0 has two halves: *infrastructure* (PostgreSQL, durable jobs, staff auth) and *platform model* (port contracts, capability manifest, staff-entered/unavailable adapters, safety baseline). The platform model has no dependency on the infrastructure, and it is what makes AskNone hospital-agnostic. The infrastructure has open decisions (ADR-002 is still Proposed; staff SSO needs a hospital or IdP decision).
2. ADR-001 makes the prototype the behavioural reference until a backend reaches parity. Moving the hospital-specific policy out of core code **now** means the backend later ports one manifest model and one port layer, not hard-coded constants.
3. Starting a second application in parallel is the "start over" the brief rules out, and it would double the parity burden before any decision on the stack is made.

Alternatives considered: (a) start the FastAPI backend first: rejected for now (above); (b) YAML manifests: rejected because PyYAML is not installed and JSON needs no new dependency; (c) a JSON-Schema library for validation: rejected for the same reason; a strict hand-written validator in the style of `mimic/access.py` gives better error messages and enforces cross-references and the safety floor, which JSON Schema cannot express.

## 4. This increment (implemented on `feat/platform-manifest-ports`)

### 4.1 Hospital capability manifest (`asknone_hospital/hospital_config/`, `config/hospitals/<id>/manifest.json`)
- JSON, `schema_version` 1, selected by `ASKNONE_HOSPITAL_CONFIG` (path), default `config/hospitals/demo-hospital/manifest.json`.
- Holds what is hospital-specific today: hospital id and name, config version, approval block, languages, stage owners, teams and their on-duty contact, routing per handoff type (team, or `null` for the stage owner, optional `team_by_stage`, priority, accept and resolve SLAs, reason, next step), fallback route, escalation chain and escalated SLA, thresholds, follow-up days, hospital information, and **data domains** (adapter and owner team for each domain, optional maximum age).
- **Strict validation that fails closed:** unknown keys, unknown or unimplemented adapters, unknown teams, missing stage owners, missing or extra routes for the core's handoff types, non-positive SLAs and bad priorities are all errors, and every problem is reported at once.
- **Safety floor in core code, not in the manifest:** routes for `urgent_safety_escalation`, `patient_deterioration` and `critical_result` must stay `URGENT`, name a team, and keep the accept SLA at or under a core ceiling. Danger-sign vocabulary, clinical, consent and injection patterns stay in `constants.py`. A hospital cannot configure them away.
- **Fingerprint:** a SHA-256 of the canonical manifest identifies exactly which configuration produced a handoff (it is recorded in `handoff.created` audit details) and is audited as `config.activated` when it changes.
- **Approval status:** `demo` | `draft` | `approved`. The demo manifest is `demo`, with no approver, because its roster, SLAs and escalation chain are invented (CLAUDE.md §4.11).
- **Hard-coded routes found while wiring:** ten handler and workflow call sites named demo teams directly, which the second-hospital probe exposed. All now come from the manifest:
  - symptom reports use `team_by_stage`, reproducing the old stage rule exactly;
  - complaints use the team of the matching department route;
  - the others use their own route.
- **Compatibility:** `constants.py` keeps every old name (`HANDOFF_PROFILES`, `DEMO_STAFF`, `ESCALATION_CHAIN` …) as a read-only view of the default manifest, in the same shapes. Core modules stop importing them and read the `Store`'s configuration instead. A parity test compares the demo manifest with a frozen snapshot of the old literals.

### 4.2 Data ports with provenance (`asknone_hospital/ports/`)
- `DomainResult` and `Fact` types: value, source, verification status, observed time, and a status of `available`, `stale`, `unavailable` or `staff_task`.
- Adapters in this build:
  - `prototype_record`: today's synthetic fields, labelled `verification: synthetic`;
  - `unavailable`;
  - `staff_entered`.
  Any adapter error is treated as unavailable (fail closed). `fhir_r4`, `hl7v2_inbox`, `vendor_api` and `file_import` are **known but rejected** by the validator as "not implemented in this build". Nothing pretends they exist.
- **`staff_entered` follows ADR-003 D8:** for billing and insurance, a person never types a value that becomes a structured fact. `staff_entered` means "open an owned staff task; the person answers the family in free text".
- **Pilot domains wired end to end: `insurance` and `billing`.** These match the architecture plan's pilot focus (admission/insurance) and are the highest-risk "never guess" facts. The resolver projects the patient record through the manifest once per turn, so handlers, handoff summaries and records snapshots all see the governed view. When a domain is unavailable, stale or staff-entered, the agent states that it cannot see the information, does not guess, and opens an owned `insurance_information_request` or `billing_information_request` handoff to the domain's owner team. There is one type per domain, so same-type de-duplication never files a billing question under the insurance desk. The bill-overrun job skips patients whose billing is not available.
- The other record fields (queue, diagnostics, discharge, bed …) still come straight from the record. They are listed as the next increment.

### 4.3 Tenant binding (single-tenant guard)
A `deployment_meta` table (additive, created with `CREATE TABLE IF NOT EXISTS`) binds a database to the hospital id that first opened it. Opening it with a different hospital's manifest raises an error. This prevents one hospital's conversations from being served under another hospital's configuration in the prototype. Row-level tenant isolation belongs to the PostgreSQL backend.

### 4.4 Production startup guard
`auth/settings.validate_startup` now also refuses, in production:
- a manifest that does not load or validate;
- a manifest whose approval status is not `approved` with an approver and an approval date;
- any domain served by `prototype_record` (synthetic data).

### 4.5 Release gate (`asknone_hospital/conformance.py`, `scripts/release_gate.py`)
The architecture plan's build stage A says: "schema validation, config versioning, contract tests, workflow fixtures and a release-gate runner".

The gate runs:
1. manifest validation;
2. the port contract suite against every adapter;
3. **configuration-agnostic conformance scenarios** on a throwaway database with that manifest. Each check reads its expectations from the manifest, so it works for any hospital. The scenarios cover:
   - a danger sign, both while the AI owns the conversation and while a human does;
   - a clinical question routed to a person;
   - a request for a person creating a handoff without pausing the AI;
   - accept pausing the AI;
   - resolve, then confirm;
   - an overdue issue escalating along the manifest's chain;
   - each data domain answered from data or stated unavailable and routed;
   - a cross-patient write blocked;
   - every route reaching a team.

It prints a report and exits non-zero on any failure. With `--target production` it also fails unless the manifest is `approved`. The demo manifest therefore **passes for development and is blocked for production, by design**.

Not in the gate yet: `simulation/run.py` (tuned to demo-mode data), LLM evaluation sets, shadow comparison.

### 4.6 A second hospital proves the criterion
`tests/fixtures/hospital_b/manifest.json` is a fictional hospital with different teams, contacts, SLAs and escalation chain. Its insurance domain is `unavailable` and its billing domain is `staff_entered`. Tests show that routing, escalation, wording and data handling all change **with no code change**, and that the conformance suite passes for both hospitals.

## 5. Protecting existing behaviour

- The demo manifest reproduces the old constants exactly (parity test against the frozen snapshot). Every existing test runs unchanged against it.
- The handoff invariants (CLAUDE.md §5) are untouched: no change to the state machine's transitions. Only where the routing table, roster and escalation chain come from has changed.
- The full suite runs before each commit. New tests cover:
  - manifest validation, one negative test per rule;
  - the safety floor;
  - parity;
  - the production guard;
  - port contracts and fail-closed adapter errors;
  - freshness;
  - unavailable and staff-entered routing;
  - D8 (no staff-entered fact);
  - tenant binding;
  - the config-activation audit;
  - bill-overrun skipping;
  - the second hospital;
  - the release gate's exit codes.
- No change to LLM data flow: the ports package does not import MIMIC and sends nothing to a model.

## 6. Risks and how they are handled

| Risk | Mitigation |
|---|---|
| Hidden reliance on the old constants | Compatibility names stay; parity test; full suite |
| A manifest weakens safety routing | Safety floor enforced in code; negative tests |
| Demo values mistaken for hospital policy | Approval status `demo`; production refuses it; docs say so |
| New Hindi templates unreviewed | Recorded as unreviewed, like the existing Hindi (`IMPLEMENTATION_STATUS.md`) |
| Tenant binding blocks a developer DB | Only on a hospital-id mismatch; the error names both ids and the fix (use another `ASKNONE_DB_PATH`) |

## 7. Next increments, in order (not built here)

1. **Staff authentication** (architecture plan §4, Phase 0 exit gate). Today's biggest security gap: staff sections are unauthenticated, MIMIC identity is self-asserted, and owner checks compare strings. Needs the IdP decision (hospital OIDC or a managed IdP).
2. **Route the remaining record domains through ports** (appointments/queue, diagnostics, inpatient, discharge), and support "cached value with its age stated" once reviewed English and Hindi wording exists.
3. **Roster-based routing:** teams map to on-duty people by shift (`Roster` port), with a fallback queue and an admin alert when the roster is missing (architecture plan §10, step 3). Fixes gaps G4 and G5.
4. **Pilot measures** from handoffs and audit (time to acceptance, resolution, overdue, escalation rate, confirmation rate), for the zero-integration pilot (architecture plan §5).
5. **Backend decision (ADR-002) and Phase 0 infrastructure:** PostgreSQL with tenant ID and row-level security, a durable job runner (replaces render-time SLA escalation), the HTTP API from the ADR-003 contract. Port `hospital_config`, `ports` and `conformance` across unchanged.
6. **Config lifecycle:** approval records (who and when), staged promotion and rollback by fingerprint, evaluation sets for any enabled LLM mode.
7. Later: knowledge packs with approval, a tool registry with typed outcomes (when there is more than one tool), channel gateway (WhatsApp/SMS), observability (traces and metrics), SOP-to-configuration drafting (architecture plan §7 says not to start there).

## 9. Independent review of the first increment, and the hardening increment (14 Dec 2026, `feat/platform-hardening`)

**Review method:** every claim of commits `1ed3274`, `6295538`, `5d40c11` and `5929d7a` was checked against the code, with a failing test written first for each defect.

| Finding | Severity | Fix |
|---|---|---|
| `ports.domain_status` returned "available" for a domain missing from the view (fail open) | High | Defaults to unavailable (`8cc5e5a`) |
| `PatientScope.get_patient` evaluated freshness on the wall clock, not the service clock | Medium | Uses the auth clock; since ADR-016 the coordination clock (`store.now()`) |
| An unavailable deposit was shown as "none" in the bed reply | Medium | Stated as not available |
| `reassign_handoff` accepted any string as a team | Medium | Only manifest teams |
| `approved_at` parsed loosely (a date prefix passed) | Low | Full ISO parse |
| The release gate did not exercise the patient-scope and demo-mode leak paths | Medium | Two new conformance checks |
| An adapter could report results under another adapter's name | Low | Refused |
| The manifest `approval` block was self-declared; a file edit hot-reloaded into a running app | High | ADR-010 registry |
| Staff identity was a typed name; anyone could approve doctor content | High | ADR-009 |
| SLA escalation ran only on page render | Medium | `scripts/worker.py` (ADR-013) |
| `human.replied` audit stores the reply body | Note | G14; metrics never read details |
| ADR-008 "Accepted" was self-recorded | Process | Status note added |

**Built in this increment:** §7 items 1–4 and 6 (staff auth, remaining domains, roster, pilot measures, config lifecycle), plus the ADR-002 decision (ADR-014: target stack accepted, build deferred behind triggers). Still next: a production identity provider (blocks production staff use and config approval), a hospital time zone in the manifest, reviewed wording for "cached value with its age" (G11), then the ADR-014 triggers.

## 8. Dependencies only the hospital or founder can supply

Unchanged from `IMPLEMENTATION_STATUS.md` ("External dependencies"):
- the real roster, escalation matrix and SLAs, which go into an `approved` manifest;
- the approver for each manifest;
- for each domain, which interface exists, if any;
- staff IdP;
- clinical sign-off on the safety ceiling values and templates;
- Hindi review.
