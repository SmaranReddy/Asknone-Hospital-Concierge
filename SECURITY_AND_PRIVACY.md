# Security and Privacy

**Status:** the prototype is a local demo with synthetic data. It has **no production security controls**. Nothing here claims legal compliance, certification or clinical-safety validation.

## 1. Current controls (implemented in code)

- **Patient isolation in code.**
  - `handle_message` rejects a conversation used with a different patient. This is audited as `privacy.cross_patient_write_blocked`.
  - Each request reloads the patient from the DB.
  - Questions about other patients are refused.
- **Patient sign-in (ADR-007, `PATIENT_AUTHENTICATION.md`), DEMO mode only:**
  - Phone plus one-time code. Codes are 6 random digits from `secrets`, stored as an HMAC, compared in constant time, valid 5 minutes, single use, 5 attempts, 60-second resend cooldown, 5 per hour and 10 per day per number.
  - Generic answers: a number's registration is revealed only after a correct code.
  - Server-side sessions: random token stored as SHA-256, 15-minute idle and 8-hour absolute expiry, server-side logout.
  - Persistent challenge state, so a restart cannot revive a used or expired code. Audit records never hold a code, a full number or a token.
  - Patients map to numbers through a separate identity resolver. Demo: 8 fabricated accounts on reserved fictional numbers, never MIMIC IDs.
  - **Demo mode never sends an SMS.** Codes go only to the local demo operator: the server console by default. An optional staff-side panel is off unless `ASKNONE_DEMO_OPERATOR_KEY` is set, and it must be unlocked with that key per session, because the staff sections are unauthenticated. The UI shows "DEMO MODE — TEST IDENTITY, NOT HOSPITAL-VERIFIED".
- **Identity check in the chat (ADR-018, revised 22 Dec 2026):** a signed-in patient's own session opens their record. An attendant with `view_record` sees it only after the patient's member ID and date of birth match. Compared in code, limited attempts, kept per session, masked before storage, logs and Claude. Synthetic details only.
- **Service-layer patient scope:** the patient UI reaches data only through `PatientScope`. It re-authenticates on every call, checks every ID against the session's patient, has no staff operations, and audits denials as `privacy.patient_scope_denied`. Static and dynamic tests enforce it.
- **Family/attendant access only through a verified delegation:** patient, attendant phone, permissions, expiry, revocation and audit. A typed name verifies nothing. Without `view_record`, an attendant gets no record details and cannot write memory.
- **Production refuses demo configuration:** demo OTP, demo identities, the combined staff/patient surface, an OTP outbox file, a demo operator key, or a missing or weak secret. With valid settings it still fails closed, because no SMS adapter or hospital identity resolver exists.
- **Claude never receives phone numbers, codes or tokens** (tested on the real request bodies over a mock transport).
- **Memory contains administrative facts only.** It uses fixed vocabularies and validated short values. Clinical words are rejected. Every fact carries its source and status.
- **Write auditing:** handoff transitions, memory changes, safety, privacy and content-review events are all audited.
- **Prompt-injection text is logged** and cannot change behaviour, because replies are templates.
- **Optional Claude extractor:** off by default. When enabled it sends only the message text, truncated to 2,000 characters. **Free text can still contain identifiers and health data, so this is not real data minimisation.**

- **Insights analytics (ADR-017, `INSIGHTS_DASHBOARD.md`).** Supervisors and auditors only (`StaffScope`, `ops.view`; denials, reads and questions audited, question text not stored). The aggregator reads request rows without text columns and audit events without `details`. Output holds team and category names, counts, rates, durations and dates only (tested with planted patient and staff text). **LLM data gate for "Ask your data":** a question naming a patient, an identifier or a phone number is refused before anything is read; Claude receives only the screened question and the computed metrics bundle (no patient, staff or message data exists in it; tested on the request bodies); its answer is shown only if every number comes from the bundle and it states no cause or satisfaction claim.

- **Two clocks (ADR-016).** Session expiry, one-time codes, OIDC login freshness and configuration approvals always use the real clock. Only the coordination clock (freshness, SLAs, roster) can run on a simulation time. Production refuses `ASKNONE_SIMULATED_TIME`, and so does the default demo database. Data is never re-stamped to look fresh.

## 2. Known gaps (prototype)

- **Patient sign-in exists only in demo mode.** There is no approved SMS provider and no hospital identity source. Both fail closed, and the demo accounts are test identities.
- **The chat's identity check uses details others may know** (family, anyone holding the card). It adds to the one-time code and does not replace it. The demo patient list skips the code, so there it is the only check. No hospital source for these details exists.
- **Streamlit session ≠ HTTP-only cookie.** The token sits in server-side `st.session_state`. It is never in a URL or browser storage, but a refresh means signing in again, and there is no CSRF or cookie hardening layer because there is no HTTP API.
- Rate limits are per number only; there are no per-IP or per-device limits.
- A future SMS provider call happens only for registered numbers. The timing difference would reveal registration unless sends are queued or padded (to fix before production).
- No staff screen yet to record or revoke attendant delegations.
- **Staff authentication** (ADR-009): a demo provider for local demos, and **OIDC sign-in through the hospital identity provider, built and tested but not configured for any hospital**:
  - OIDC: Streamlit `st.login` runs the flow and Authlib 1.9.11 validates the ID token (signature, issuer, expiry, nonce, audience). AskNone adds its own policy: exact issuer, its `client_id` in `aud` (Authlib alone accepts an `azp`-only match), a subject claim, and a login no more than 5 minutes old. AskNone implements no token cryptography.
  - Staff are identified by (issuer, stable subject) bound in AskNone's directory to exactly one account. Email, name, group and role claims grant nothing; roles, teams and permissions stay in AskNone.
  - One provider login opens at most one session, with the same hashed server-side session and the same limits (30 min idle, 12 h absolute, the latter capped at the login time). Sign-out and expiry also clear the login cookie. Streamlit's 30-day claims cookie is never treated as a session.
  - Login CSRF (Streamlit does not bind the OAuth state to the browser) is mitigated by an "Is this you?" confirmation before any session exists. This is a residual risk.
  - Every staff read and action is still checked in `StaffScope` (unchanged); denials, actions, sign-ins, OIDC rejections (status plus a hash of the subject) and sensitive staff reads are audited. Secrets, tokens and raw subjects are never logged.
  - Fail closed: the production staff surface needs a complete, HTTPS `[auth]` configuration and vetted library versions or it refuses to serve; there is never a fallback to demo. The production patient surface must run with staff auth off, so the client secret never reaches it. Production refuses the combined `all` surface.
  - **Gaps:** no hospital identity provider is configured (issuer, client, subject claim and bindings are hospital decisions); signing out of AskNone does not sign out of the provider; disabling an account at the provider takes effect at the next sign-in or when the binding is removed (sessions still end within 12 h). Needs a single replica or sticky sessions, and TLS plus HSTS at the proxy.
- **Configuration approval** (ADR-010): production runs only a registry version approved by a second authenticated person and bound to its SHA-256; the file's `approval` block is informational. Production accepts only approvals made through the configured hospital identity provider (`oidc:<issuer>`).
- **Analytics and logs** (ADR-013): metrics read only handoff timings and audit event types, never message text, summaries, audit details or names, and are labelled with one hospital id (one database = one hospital). The JSON event log keeps only allow-listed scalar fields. Gap: the `human.replied` audit event stores the staff reply text (G14).
- No tenant (hospital) isolation, RBAC, encryption at rest, secret management, general read auditing (only patient-scope denials and MIMIC reads are audited), retention or deletion policy, consent records or TLS.
- The safety vocabulary and the Hindi templates have not been clinically or natively reviewed.
- **MIMIC-IV Demo test data** (`DATASETS.md`):
  - It is de-identified, open-access and historical. It is kept in a separate read-only SQLite file, excluded from git and Docker, and never sent to an LLM (enforced by tests).
  - Authorization (ADR-006): every read goes through `mimic/access.py` (`ScopedMimicReader`).
    - Grants come from a strict server-side file (`ASKNONE_MIMIC_ACCESS_FILE`). Access is denied when the file is missing or invalid.
    - Scopes are per patient or per admission. Out-of-scope reads are denied before existence is checked.
    - Allowed and denied reads are audited in `audit_events` with opaque test IDs only.
    - Tables use `st.table`, so there is no CSV download.
  - **Gap: there is no staff authentication.** The staff identity in the section is self-asserted from the policy roster, and the UI says so. Anyone who can open the page can claim any listed identity.
    - Missing dependency: hospital staff SSO (OIDC with MFA) supplying the staff ID server-side, and a real source of patient/admission assignments.
    - Until both exist, bind locally (`--server.address 127.0.0.1`) and never deploy the section to a shared host.

## 3. Production requirements (planned; detail in `BACKEND_ARCHITECTURE_AND_IMPLEMENTATION_PLAN.md` §K)

**Mandatory engineering requirements for a pilot:**
- Patient OTP to the HIS-registered phone.
- Staff-verified attendant delegation with scopes.
- Staff OIDC SSO with MFA: the AskNone side is built (ADR-009). The hospital must supply the provider, client registration, subject claim, account bindings and its MFA policy.
- Role- and attribute-based access, scoped per hospital and per patient.
- Hospital isolation, enforced in the application with database RLS as a second layer.
- TLS everywhere. Encryption at rest, plus field encryption for identifiers.
- Secrets held in a secret manager.
- Append-only audit of sensitive reads and writes.
- Retention, correction, deletion and export procedures.
- Backups with tested restore.
- Vulnerability management and a penetration test.
- An incident-response runbook.

**What the prototype actually sends to Anthropic when `ASKNONE_USE_LLM=1`** (synthetic data only; verified from the request bodies in `tests/test_llm_wire.py`):
- `llm_router.*` and `memory.llm_extract` (Haiku): the patient's message text; for the follow-up rewrite also the last 8 patient/assistant messages.
- `llm_writer.rewrite` (Sonnet): the deterministic draft reply, which can contain **record data** (bill amounts, insurance status, appointment details, staff team names), plus the patient/assistant transcript. Staff messages are not sent.
- `visitor.answer` (Sonnet): the visitor's own messages and the fixed hospital facts.
- Never sent: patient IDs, the patient record object, audit data, staff messages, danger-sign messages (rules only, not even for extraction), anything while a human owns the conversation except fact extraction of the patient's own message.
- Logged: call site, exception class and HTTP status only. The API key is read server-side from the environment, `.env` or Streamlit secrets and never rendered into the page.

This is acceptable only because every record is synthetic. With real patients it would breach the gate below, so it is a **pilot blocker**.

**LLM data gate.** No identifiable patient data may go to Anthropic or any other provider until all of these are recorded:
- the hospital's approval of the provider as a sub-processor;
- a DPA and agreed retention terms;
- a data-residency decision (Anthropic documents no India-only inference region; verify this against current Anthropic docs);
- data-minimisation and redaction rules.

The full gate is in the plan §G.12.

**Indian law and standards** (DPDP Act 2023 and DPDP Rules 2025, CERT-In directions, ABDM where used, and others): see the plan §K.10. That research is a snapshot from 7 Dec 2026. It **must be re-verified against official sources, and reviewed by the hospital's legal team**, before anyone relies on it. Mandatory legal obligations and engineering recommendations must be kept clearly separate.

## 4. Rules for contributors

- Use only synthetic data. Never commit secrets (`.streamlit/secrets.toml` and `data/*.db` are git-ignored).
- Treat patient text as untrusted input.
- Never connect to hospital production systems or real patient data without explicit written authorisation.

## Datasets and the synthetic environment (16 Dec 2026, ADR-015)

- **MIMIC is quarantined.** The project owner is not authorised to use it. The code-level lock refuses every access path, and no setting or self-asserted identity lifts it. Local files are in `data/quarantine/` (git- and docker-ignored).
- **Synthetic adapters cannot reach production.** `synthetic_ops` and `synthea_fhir_r4` are in `hospital_config.SYNTHETIC_ADAPTERS`. The startup guard, the configuration registry and the release gate all refuse them.
- **The synthetic source is read-only and tenant-bound.** Adapters open it with `mode=ro`. A source built for another hospital is refused. A cross-patient FHIR record fails the whole domain closed.
- **No LLM path.** The dataset tooling and the synthetic adapters cannot import an LLM module or `asknone_hospital.mimic` (static test). No dataset is sent to any external provider.
- **Unconfirmed sources** (SPARCS, NidaanKosha-100k): nothing is downloaded or processed until their terms are verified (`DATASET_GOVERNANCE.md`).

## Hosted synthetic demo (23 Dec 2026, ADR-019)

- **Access gate:** no page, stream or file is served without an access account. Passwords are stored as scrypt hashes in server settings. The cookie is signed, `HttpOnly`, `Secure`, `SameSite=Lax` and lasts 12 hours. 8 failures from one address in 10 minutes block it. The app verifies the cookie again before drawing anything.
- **Roles:** only `operator` accounts reach the control panel and the one-time codes. The service checks the role, not only the screen.
- **Fail closed:** the app refuses to start on any setting outside the demo configuration, and on any database without the demo marker.
- **Clinical histories (ADR-021):** synthetic, staff-only. `StaffScope.clinical_record` applies the same permission and team rule as the patient record and audits the read. The family chat and every module that can call Claude cannot reach it (static test).
- **Limits:** cookies cannot be revoked one by one; failure counts are in memory; visitors can type anything, so tell them not to enter real details. Synthetic data only.

## Multi-tenant backend (28 Dec 2026, ADR-022)

Local only, synthetic data only. Details: `MULTI_TENANCY.md`.
- **Isolation:** the session decides the hospital; the application and PostgreSQL row-level security each enforce it independently. Tests bypass one layer at a time.
- **Least privilege:** the connection used for sign-in and platform administration has no database privilege on patient data. The application refuses to start on a superuser, an owner or a role that bypasses row-level security.
- **Audit:** hospital events stay in the hospital's own log, which the application can add to but not change or delete. Platform actions have their own log. An elevation is written to both.
- **Logs and errors:** a request for another hospital's object gets the same answer as one that does not exist. The worker reports errors by class name only.
- **Two-person rule (29 Dec 2026, ADR-023):** patient permissions work only after a request by one verified person was approved by another, for a third. A password verifies nobody, so it cannot approve. Same rule for platform administrators. `MULTI_TENANCY.md` §4a, §4b.
- **Administration screens** hold no database credentials. The API token stays in the server-side session of the screen; the provider's ID token is in Streamlit's signed cookie.
- **Patient desk and website (29 Dec 2026, ADR-024):** finding a patient and reading the record are two permissions. Mobile numbers are always masked. Patient answers leave out the desk's own notes. Opening lists, records, bills and reports is audited. Pages run under a strict content policy, put data on the page as text only, and keep the session in the browser tab. `MULTI_TENANCY.md` §4d.
- **Password sign-in (29 Dec 2026, ADR-025):** demo only, refused in production. Argon2id hashes, one answer for every refusal, five attempts per ID in 15 minutes, HttpOnly same-site cookie on the staff page, `Origin` check on every change. The demo password is public on purpose and opens synthetic data only. `MULTI_TENANCY.md` §4e.
- **Chat without a code (29 Dec 2026, ADR-026):** only the local hospital demo, only synthetic patients, only with `ASKNONE_DEMO_PICKER=1`, refused in production.
- **Reports (30 Dec 2026, ADR-027):** figures and the records behind them are separate rights. Limits apply before counting, also to what was left out. A question that may hold a patient's or employee's name is never sent to the model, and the person is not told that the name is known. Files are made on request and not kept; text that looks like a formula stays text. Questions are stored for the person who asked, never in the audit log.
- **Not covered:** a stolen database password, a real identity provider, enforced MFA, encryption at rest, retention and deletion per hospital, request rate limits. See `MULTI_TENANCY.md` §8.
