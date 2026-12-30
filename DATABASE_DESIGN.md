# Database Design

## 1. Current: prototype SQLite (implemented)

- **File:** `data/asknone_demo.db` by default (git-ignored, synthetic data). Override it with `ASKNONE_DB_PATH`.
- **Schema source:** `asknone_hospital/storage.py`, `Store.init_db`. The schema is created in code.
- **Migrations:** ad-hoc and idempotent, run on every open:
  - `_ensure_columns` adds missing columns;
  - `_normalise_legacy` releases conversations that wrongly stayed in `HUMAN` mode and labels old "return to AI" closures `CLOSED_LEGACY`;
  - `_migrate_reported` converts the old `reported` blob into provenance-tagged memory.
- **Warning:** opening the default DB migrates it in place. Use `ASKNONE_DB_PATH` for experiments.

| Table | Key columns (base schema + migrated columns) | Notes |
|---|---|---|
| `patients` | `id` TEXT PK (`PT-1001`…), name, age, language, hospital, specialty, `stage` 1–8, owner, family_contact, visit_date, appointment_status, insurance_status, insurance_detail, `estimate_inr`, `running_bill_inr`, bill_note, next_update, last_doctor_update, journey_note, updated_at | A synthetic **copy** of record data. In production this belongs in the HIS. |
| `patient_facts` | (`patient_id`, `key`) PK, `value` JSON text | Key `memory` holds one map per patient: `{key: {value, source, status, updated_at, conversation_id}}`. Other keys hold synthetic extras. |
| `conversations` | `id` (`CONV-…`), patient_id, `owner_mode` (`AI`/`HUMAN`), created_at, updated_at, + `context_json`, `role`, `speaker_name` | `context_json` holds per-conversation context only. |
| `messages` | autoincrement id, conversation_id, `sender` (`patient`/`assistant`/`human`/`system`), body, created_at, + `sender_role` | Index on (conversation_id, id). |
| `handoffs` | `id` (`HN-…`), patient_id, conversation_id, handoff_type, priority, `status`, assigned_to, requested_by, summary, `transcript_json`, latest_request, reviewer_note, accepted_by, created_at, updated_at, resolved_at, + stage, reason, next_step, due_at, due_kind, escalation_level, assigned_person, resolved_by, confirmed_at, reopened_count, context_json, records_json, original_assigned_to, accepted_at, first_response_at, sla_breached | Statuses: `PENDING`, `HUMAN_ACTIVE`, `RETURNED_TO_AI`, `RESOLVED`, `CLOSED_LEGACY`. Owners are stored as **strings**. |
| `audit_events` | autoincrement id, patient_id, conversation_id, handoff_id, actor (text), event_type, details JSON, created_at | Writes only. No foreign keys. |
| `clinical_content` | autoincrement id, seed_key, patient_id, kind, body, `status` (`DRAFT`/`APPROVED`/`REJECTED`), source, author, reviewed_by, reviewed_at, created_at | Only `APPROVED` content is ever patient-visible. |
| `prescriptions` | autoincrement id, `seed_key` UNIQUE (seed rows only, `rx:<n>`), patient_id, medicine, `instructions` (free text exactly as the doctor typed it), `prescribed_by` (staff id), prescribed_by_name, prescribed_at, `status` (`ACTIVE`/`STOPPED`, CHECK), stopped_at, stopped_by, `source` (`seed_demo`/`staff_console`), source_ref (visit reference) | Added 21 Dec 2026, additive (`CREATE TABLE IF NOT EXISTS` in `init_db`), so an existing pilot database upgrades in place on start and the MOCK seed is inserted with `INSERT OR IGNORE` on `seed_key`. Written only by a doctor through `StaffScope.prescribe` / `stop_prescription` (`prescriptions.write`); rows are never deleted, a stop is an atomic `ACTIVE`→`STOPPED`. Patients read their own via `PatientScope.list_prescriptions`. Audit: `prescription.recorded` / `prescription.stopped` with ids only (no medicine text), plus `staff.action` and `staff.viewed_prescriptions`. Index on (patient_id, status). In production this is HIS/EMR data, read through an approved interface, never written by AskNone. |
| `followups` | autoincrement id, patient_id, day, due_date, status, reported_text, updated_at; UNIQUE(patient_id, day) | Day 1/3/7/30. |
| `prep_items` | (patient_id, item) PK, status, updated_by, updated_at | Pre-admission checklist. |
| `otp_challenges` | `id` TEXT PK, `phone_hmac`, `code_hmac` (NULL for numbers with no account), has_account, `status` (`ACTIVE`/`SUPERSEDED`/`VERIFIED`/`LOCKED`/`EXPIRED`/`UNDELIVERED`), attempts, created_at, expires_at, closed_at, delivery_ref | Patient sign-in codes (ADR-007). **No raw code or phone number is stored**: both are HMAC-SHA256 with `ASKNONE_AUTH_SECRET`. Index on (phone_hmac, created_at) for cooldown and rate limits. |
| `auth_sessions` | `token_hash` PK (SHA-256 of the token), `session_ref` UNIQUE (for audit), kind (`patient`/`attendant`), patient_id, delegation_id, created_at, last_seen_at, idle_expires_at, absolute_expires_at, ended_at, end_reason; since 22 Dec 2026 (ADR-018) identity_confirmed_at, identity_failures, identity_failed_at, identity_part (which half matched, never the value), after_message (last message id before the session) | Server-side patient sessions. The token itself is never stored. The ADR-018 columns are additive (`_ensure_columns`); older code ignores them, so rolling back needs no schema change. |
| `patient_delegations` | autoincrement id, patient_id, attendant_phone (E.164), attendant_name, relationship, `permissions` JSON (`chat`, `view_record`), verified_by, verification_note, created_at, expires_at, revoked_at, revoked_by, revoke_reason | Verified family/attendant access. Created only through `auth/delegations.py`; revoking ends the attendant's sessions. The attendant phone is stored in clear because staff must see whom they verified; in production it belongs with the hospital's contact data. |
| `deployment_meta` | `key` TEXT PK, value, updated_at | Added 14 Dec 2026 (ADR-008), additive (`CREATE TABLE IF NOT EXISTS`). Keys: `hospital_id` (set on first open; a different hospital's manifest is then refused with `TenantMismatch`), `config_fingerprint`, `config_version`, and `timeline` (16 Dec 2026, ADR-016): `system` or `simulated`, set on first open; the other coordination clock is then refused with `TimelineMismatch` (a pre-ADR-016 database holding records counts as `system`). Each change of fingerprint is audited as `config.activated`. A per-database tenant guard, not row-level isolation. |

Added 14 Dec 2026 on `feat/platform-hardening`, all additive (`CREATE TABLE IF NOT EXISTS` / `_ensure_columns`):

| Table / column | Key columns | Notes |
|---|---|---|
| `staff_accounts` | `staff_id` PK, hospital_id, display_name, roles_json, teams_json, active, source, updated_at | Synced from the staff directory file (ADR-009). |
| `staff_challenges` | id, staff_key, `code_hmac`, attempts, status, created_at, expires_at, closed_at | One-time codes stored only as HMACs. |
| `staff_sessions` | `token_hash` PK, `session_ref` UNIQUE, staff_id, provider, created_at, last_seen_at, idle_expires_at, absolute_expires_at, ended_at, end_reason, login_key (UNIQUE where set), idp_ref | 30 min idle, 12 h absolute (OIDC: capped at the provider login's `iat` + 12 h). `login_key` = sha256 of the OIDC login (issuer, subject, iat, nonce): one provider login opens at most one session. `idp_ref` = 16-character hash of issuer and subject (never the raw subject). |
| `staff_identities` | (`issuer`, `subject`) PK, staff_id, hospital_id, active, updated_at | OIDC bindings (ADR-009), synced from the directory's `identities`; one pair maps to exactly one account; rows of a removed binding are set inactive. |
| `handoffs.accepted_by_id` | staff id of the owner | Owner checks compare this, not the display name. |
| `handoffs.assigned_staff_id`, `assignment_basis`, `tried_staff_json` | roster assignment (ADR-012) | basis: `roster` / `configured_contact` / `nobody_on_duty`. |
| `roster_shifts` | id, hospital_id, staff_id, team, starts_at, ends_at (UTC), role `primary`/`backup`, source, created_by, cancelled_at/by/reason | Cancel, never delete. |
| `config_versions` | `fingerprint` PK (SHA-256 of canonical content), hospital_id, config_version, content_json, status, proposed_by(_label), proposed_at, proposal_note, gate_passed, gate_report_json, changed_sections_json, base_fingerprint, decided_at | Content immutable (ADR-010). |
| `config_approvals` | id, fingerprint, staff_id, staff_label, provider, decision, note, decided_at | Approver ≠ proposer. |
| `config_activations` | id, fingerprint, hospital_id, staff_id, staff_label, provider, reason, previous_fingerprint, activated_at | Latest row = active version; rollback appends a row. |

Memory source ranks (`memory.py`): `patient_reported_llm < patient_reported < staff_entered < hospital_record`. A lower rank never overwrites a higher one.

Patient phone numbers are **not** stored in `patients`: the identity resolver (built-in demo accounts, later the hospital source) maps numbers to patients.

Limitations of this schema:
- No tenant column.
- Timestamps are ISO strings.
- JSON is stored as TEXT.
- Actors are free text.
- Transcripts are copied into every handoff row.

## 2. Multi-tenant PostgreSQL schema (ADR-022, built 28 Dec 2026, not in production)

The schema is `backend_migrations/versions/0001_multi_tenant.py`; `MULTI_TENANCY.md` §2 and §3 explain it. In short:
- The coordination tables keep the columns of §1. `tenant_id` is part of every primary, unique and foreign key.
- Added: `tenants`, `users`, `memberships`, `sites`, `departments`, `wards`, `staff_placements`, `patient_placements`, `care_team`, `roles`, `permissions`, `role_permissions`, `membership_roles`, `staff_sessions`, `login_codes`, `access_elevations`, `platform_settings`, `platform_audit`.
- Migration `0002_access_approval.py` (ADR-023) adds `user_identities`, `used_logins`, `access_requests`, `access_grants`, `platform_admin_requests`, the view `effective_placements`, `permissions.sensitive`, `staff_sessions.person_key` and `login_key`, `users.approval_id`, and the two people on `access_elevations`. Triggers refuse unapproved grants and any change to audit rows.
- Migration `0003_patient_desk.py` (ADR-024) adds `patient_profiles` (UHID, contact), `doctor_profiles` (hours), `appointments`, `visits`, `queue_tokens`, `clinical_entries`, `reports`, `invoices`, `notification_reads` and three permissions. All have forced row-level security. A trigger on `slots` writes the appointment ledger, so a booking by the assistant has a reference too. The service cannot write clinical entries, bills or report texts, and deletes nothing. Downgrade removes these tables with their data.
- Migration `0004_passwords.py` (ADR-025) adds `user_passwords` (Argon2id hash, the hospital the account was made for) and `login_attempts`, and drops `login_codes`. Only `asknone_control` can reach them; a trigger lets it set a first password but not replace one.
- Migration `0005_intelligence.py` (ADR-027) adds `report_runs` (stored results with the scope they were made under) and `saved_reports` (questions, no figures), both with forced row-level security, nine permissions and six role templates. The audit events `handoff.accepted`, `resolved`, `reopened`, `reassigned` and `escalated` carry `staff_id` or `due_at` from now on; reports read older ones without them.
- `staff_accounts` is a view over memberships, roles and placements.
- Timestamps are still ISO text and compare byte by byte, because the core compares them as text.

Commands: `scripts/backend_db.py bootstrap | upgrade | downgrade | create-platform-admin | bind-identity | import-sqlite | load-demo`.

## 2b. Production: earlier proposal, not implemented

The proposal is in `BACKEND_ARCHITECTURE_AND_IMPLEMENTATION_PLAN.md` §E: PostgreSQL, the ER overview, entity-by-entity decisions, DDL sketches for memory facts, issues and SLAs, RLS, and audit. It must be evaluated, and the decision recorded in `ARCHITECTURE_DECISIONS.md`, before it is adopted.

Conventions the proposal sets out (still to be confirmed):
- UUID primary keys, plus human-readable refs.
- `hospital_id` on every tenant table.
- `timestamptz` (UTC).
- A `version` column for optimistic concurrency.
- `CHECK` constraints instead of enums.
- Actors stored as (`actor_type`, `actor_id`).
- Hospital data kept as minimal projections with `source_system`, `source_ref` and `fetched_at`.
- Versioned, reversible Alembic migrations.

What §2 took from it: the tenant on every table, row-level security, reversible Alembic migrations. Not taken yet: UUID keys, `timestamptz`, `version` columns.

## Synthetic hospital source (ADR-015): not the application database

`data/synthetic/sources/<hospital-id>.sqlite` is built by `synthetic_env/build.py` and opened **read-only** by the synthetic adapters (`ASKNONE_SYNTHETIC_SOURCE_DB`). It stands in for hospital systems and never receives application data. The schema, documented in `asknone_hospital/ports/synthetic_source.py`, has these tables:

| Table | Holds | Keys |
|---|---|---|
| `source_meta` | `schema_version`, `hospital_id`, `synthetic`, `generator`, `generated_as_of` | — |
| `patient_links` | `asknone_patient_id` → `source_patient_ref`, with the link basis | one link per patient, in both directions |
| `feeds` | `status`, `last_sync_at` | PK (`domain`, `adapter`) |
| `ops_facts` | field, JSON value, unit, `source_system`, `observed_at` | one row per (patient, domain, field) |
| `fhir_resources` | origin (`synthea` or `asknone_ops`), JSON | PK (`resource_type`, `resource_id`) |

- The application database schema is **unchanged** by this work.
- The scratch databases that `environment.prepare` creates hold roster rows with `source = 'synthetic_roster'`.

Added 23 Dec 2026 (ADR-019), hosted demo databases only:

- `demo_runs`: one row per scenario run (scenario, patient, conversation, step, status, request ids, step log). Created on first use by `demo_control.py`. It holds no code or token.
- `deployment_meta` keys `demo_environment` (marker that reset and restore require), `simulated_time` (the clock) and `demo_reset_at`.

Added 25 Dec 2026 (ADR-021), no table changed: `deployment_meta` keys `patient_source` (the Synthea dataset the patients come from; a database that has it never receives the sample patients) and the digest of the source file it was built from (a restore from other data is refused). In the hosted demo's source, `fhir_resources` holds the curated histories of all 20 patients, and `source_meta` holds the kept and left-out counts.
