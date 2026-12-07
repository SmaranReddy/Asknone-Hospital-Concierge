# Security and Privacy

**Status:** the prototype is a local demo with synthetic data. It has **no production security controls**. Nothing here claims legal compliance, certification or clinical-safety validation.

## 1. Current controls (implemented in code)

- **Patient isolation in code.**
  - `handle_message` rejects a conversation used with a different patient. This is audited as `privacy.cross_patient_write_blocked`.
  - Each request reloads the patient from the DB.
  - Questions about other patients are refused.
- **Unverified "family members"** get no record details and cannot write memory.
- **Memory contains administrative facts only.** It uses fixed vocabularies and validated short values. Clinical words are rejected. Every fact carries its source and status.
- **Write auditing:** handoff transitions, memory changes, safety, privacy and content-review events are all audited.
- **Prompt-injection text is logged** and cannot change behaviour, because replies are templates.
- **Optional Claude extractor:** off by default. When enabled it sends only the message text, truncated to 2,000 characters. **Free text can still contain identifiers and health data, so this is not real data minimisation.**

## 2. Known gaps (prototype)

- No authentication:
  - patients are chosen from a dropdown;
  - a family member is "verified" by typing a matching name;
  - staff identity is free text, and owner checks are string comparisons.
- No tenant (hospital) isolation, RBAC, encryption at rest, secret management, read auditing, retention or deletion policy, consent records, rate limiting or TLS.
- The safety vocabulary and the Hindi templates have not been clinically or natively reviewed.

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
