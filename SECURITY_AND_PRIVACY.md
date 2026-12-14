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
- **Service-layer patient scope:** the patient UI reaches data only through `PatientScope`. It re-authenticates on every call, checks every ID against the session's patient, has no staff operations, and audits denials as `privacy.patient_scope_denied`. Static and dynamic tests enforce it.
- **Family/attendant access only through a verified delegation:** patient, attendant phone, permissions, expiry, revocation and audit. A typed name verifies nothing. Without `view_record`, an attendant gets no record details and cannot write memory.
- **Production refuses demo configuration:** demo OTP, demo identities, the combined staff/patient surface, an OTP outbox file, a demo operator key, or a missing or weak secret. With valid settings it still fails closed, because no SMS adapter or hospital identity resolver exists.
- **Claude never receives phone numbers, codes or tokens** (tested on the real request bodies over a mock transport).
- **Memory contains administrative facts only.** It uses fixed vocabularies and validated short values. Clinical words are rejected. Every fact carries its source and status.
- **Write auditing:** handoff transitions, memory changes, safety, privacy and content-review events are all audited.
- **Prompt-injection text is logged** and cannot change behaviour, because replies are templates.
- **Optional Claude extractor:** off by default. When enabled it sends only the message text, truncated to 2,000 characters. **Free text can still contain identifiers and health data, so this is not real data minimisation.**

## 2. Known gaps (prototype)

- **Patient sign-in exists only in demo mode.** There is no approved SMS provider and no hospital identity source. Both fail closed, and the demo accounts are test identities.
- **Streamlit session ≠ HTTP-only cookie.** The token sits in server-side `st.session_state`. It is never in a URL or browser storage, but a refresh means signing in again, and there is no CSRF or cookie hardening layer because there is no HTTP API.
- Rate limits are per number only; there are no per-IP or per-device limits.
- A future SMS provider call happens only for registered numbers. The timing difference would reveal registration unless sends are queued or padded (to fix before production).
- No staff screen yet to record or revoke attendant delegations.
- **Staff authentication exists only as a demo provider** (ADR-009):
  - fabricated "(demo)" directory, one-time codes printed to the server console, hashed server-side sessions (30 min idle, 12 h absolute);
  - every staff read and action is checked in `StaffScope` (role permissions defined in code, team scope, owner = authenticated `staff_id`); denials, actions and sensitive staff reads are audited;
  - no production identity provider (`oidc` refuses to start), so production disables the staff surfaces; staff sections still appear only on the `ASKNONE_APP_SURFACE=all` surface.
- **Configuration approval** (ADR-010): production runs only a registry version approved by a second authenticated person and bound to its SHA-256; the file's `approval` block is informational. Needs a real identity provider to be usable in production.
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
- Staff OIDC SSO with MFA.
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
