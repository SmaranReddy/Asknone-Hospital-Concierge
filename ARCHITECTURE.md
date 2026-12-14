# Architecture

## Design principle

AskNone is a **coordination layer**, not a clinical decision system. It reads *recorded* data, shares only *doctor-approved* clinical content, and routes every decision, exception or unknown to the accountable human with full context. Every routing decision is deterministic: intent rules, the hospital manifest and fixed templates. Claude is **optional and off by default** (`ASKNONE_USE_LLM=1`). When on, every call goes through `llm_client.py`, and it may:
- reword a reply;
- answer the front-door visitor chat;
- place a message the rules did not understand;
- extract candidate memory facts.

It never decides routing, ownership or safety, and it may add an escalation but never remove one (ADR-004, `MODEL_SELECTION.md`, `IMPLEMENTATION_STATUS.md`).

**One core, many hospitals (ADR-008).** Everything hospital-specific lives in a validated **hospital manifest** (`config/hospitals/<id>/manifest.json`, `asknone_hospital/hospital_config`): teams and contacts, routing and SLAs per handoff type, stage owners, escalation chain, thresholds, follow-up days, hospital information, and the adapter for each data domain. Hospital facts in the port-backed domains (insurance, billing) are read through **ports** (`asknone_hospital/ports`), whose adapters report facts with provenance and never decide anything. The safety floor (danger signs, clinical/consent boundaries, URGENT routing for safety-critical types) is core code that a manifest cannot weaken.

## Components

| Component | Implementation | Responsibility |
|---|---|---|
| Patient/family channel | Streamlit chat (`app.py`) | Messages, speaker role (patient / family + name), display of AI, human and system messages |
| Staff console | Streamlit tab | Queue, accept, reply, return, resolve, reassign, doctor review of drafts, scheduler tick, simulated events |
| Language / intent | `nlu.py` | Safety phrases, ordered intent patterns, slot extraction, language detection, deterministic summary |
| Agent | `agent.py` | Per-message pipeline and one handler per intent |
| Templates | `replies.py` | Every reply in English and Hindi, rendered lazily (a missing field can never crash another language path) |
| Persistence + state machine | `storage.py` | SQLite, migration, atomic transitions, approvals, follow-ups, audit. A `Store` serves one hospital (`store.hospital`) and its database is bound to that hospital id (`deployment_meta`) |
| Hospital manifest | `hospital_config/`, `config/hospitals/` | Load, strict validation, safety floor, fingerprint; `production_blockers` |
| Data ports | `ports/` | `prototype_record` / `unavailable` / `staff_entered` adapters, fail-closed `read_domain`, freshness, `governed_view`, contract suite |
| Release gate | `conformance.py`, `scripts/release_gate.py` | Manifest validation + adapter contracts + configuration-agnostic conformance scenarios (+ production readiness) |
| Proactive workflow | `workflow.py` | SLA escalation, follow-up prompts / missed detection, bill-overrun warning, simulated system events — all with an injectable clock |
| Data | `seed.py`, `patients`, `patient_facts`, `clinical_content`, `followups`, `prep_items` | Synthetic records; a missing fact means "not recorded" and the assistant says so |

## Per-message pipeline (`agent.handle_message`)

1. Verify the conversation belongs to the patient (else `PermissionError`, audited); reload the patient from the database (never trust a caller's copy) and project it through the hospital's data ports (`ports.governed_view`): fields of an unavailable, stale or staff-entered domain are blanked and carry their provenance.
2. Persist the message with its sender role.
3. **If a human owns the conversation** (`owner_mode='HUMAN'`): the AI stays silent and the message is added to every open handoff's transcript — **except** a danger sign / deterioration report, which always gets the emergency instruction (stored as a `system` message, never attributed to the AI or the human) and an URGENT handoff.
4. Otherwise: urgent → deterioration → prompt-injection logging → confirmation of a resolved request (short yes/no only) → unsupported-language handling → other-patient privacy block → slot memory / correction / topic follow-up → identity gate for record-bearing intents → handler.
5. Handlers look up recorded data, open or de-duplicate a handoff, and render the reply in the right language. For a port-backed domain that is not available, the handler says it cannot see the information and opens a `<domain>_information_request` to the domain's owner team instead of answering.
6. Context is saved, every open handoff's summary and transcript are refreshed, the reply is appended (refused by the store if a human took over in the meantime), and the response is audited.

## Handoff state machine

```mermaid
stateDiagram-v2
  [*] --> PENDING: trigger (patient, safety rule, system event)
  PENDING --> HUMAN_ACTIVE: staff ACCEPT (conversation becomes HUMAN, AI pauses)
  PENDING --> PENDING: SLA breach -> escalate to next person / reassign
  HUMAN_ACTIVE --> HUMAN_ACTIVE: staff reply (same thread)
  HUMAN_ACTIVE --> RETURNED_TO_AI: staff returns control (issue stays OPEN, owner kept)
  RETURNED_TO_AI --> HUMAN_ACTIVE: staff takes over again
  HUMAN_ACTIVE --> RESOLVED: staff resolves (patient is asked to confirm)
  RETURNED_TO_AI --> RESOLVED: staff resolves
  HUMAN_ACTIVE --> PENDING: reassigned (needs a new accept)
  RESOLVED --> PENDING: patient says "no" (reopened, HIGH priority)
  RESOLVED --> RESOLVED: patient says "yes" (confirmed_at set = loop closed)
```

Rules enforced in `storage.py`:

- `conversations.owner_mode` becomes `HUMAN` **only** on accept, and returns to `AI` only when the last `HUMAN_ACTIVE` handoff of that conversation ends. Creating, routing or approving never changes ownership.
- Each transition is one conditional `UPDATE … WHERE status IN (…)` inside `BEGIN IMMEDIATE`, checking `rowcount`; two staff members acting at once cannot both succeed. Reply / return / resolve are owner-only. An identical consecutive reply is ignored.
- `append_message('assistant')` is refused while a human owns the conversation.
- An open handoff of the same type for the same conversation is reused (duplicate suppressed and audited).
- `OPEN` = `PENDING`, `HUMAN_ACTIVE`, `RETURNED_TO_AI`. `CLOSED_LEGACY` exists only for rows migrated from the first version.

## Accountability model

- The hospital manifest routes 41 handoff types to team (or the stage owner, or a team per stage), priority, accept-SLA, resolve-SLA, reason and recommended next step, and gives each team an on-duty contact. The bundled demo manifest's contacts are **synthetic** ("(demo)"); `constants.HANDOFF_PROFILES` / `DEMO_STAFF` remain as a read-only view of it.
- `due_at` is the accept deadline while `PENDING`, the resolve deadline once accepted. `escalate_overdue(now)` moves an overdue open handoff along the manifest's escalation chain (demo: `Duty manager (patient experience)`, then `Hospital operations head`), tells the patient, and keeps flagging at the top of the chain. Nothing runs in the background: the console runs it on every render and on *Run scheduler tick*.
- Audit events record created, duplicate suppressed, accepted, retaken, replied, returned, reassigned, SLA breached, escalated, resolved, reopened, confirmed, plus safety, privacy, correction and content-review events.

## Context passed to staff

Handoff row: transcript snapshot (both sides, refreshed as the chat continues), deterministic summary (patient, language, writer role, family contact, stage, reason, verbatim latest + earlier messages, facts reported in chat, records on file, accountable person, due time, recommended next step), structured `context_json` and `records_json`, stage at creation. The summary only repeats recorded fields and verbatim text; clinical interpretation is never added.

## Memory: history vs context vs patient memory

| | What | Where | Lifetime |
|---|---|---|---|
| Conversation **history** | every message, both sides | `messages` | forever; the full transcript goes to humans |
| Conversation **context** | topic, requested speciality, visit type, preferred time, unknown-message streak, awaiting-confirmation | `conversations.context_json` | one conversation (a new conversation starts empty) |
| Patient **memory** | validated administrative facts: `preferred_language`, `preferred_contact_method`, `insurance_type`, `insurance_provider`, `employer_name`, `travel_origin`, `out_of_state`, `accommodation_needed`, `attendant_required`, `attendant_name`, `documents{name: pending/provided/verified}`, `appointment_type_preference` | `patient_facts['memory']`, one JSON map per patient: `{value, source, status, updated_at, conversation_id}` | persistent; per patient only |

Flow: message → `memory.extract_facts` (explicit statements only) → `Store.remember` validates (`memory.validate_fact`: fixed vocabularies, known place/insurer lists, short names, no clinical words) → stored with provenance and audited (`memory.recorded/updated/conflict_blocked/removed`). A lower-trust source never overwrites a higher one (patient < staff < hospital record); staff corrections (`correct_memory`) outrank patient statements. `get_context` = memory (defaults) + conversation context (wins), so handlers and handoff summaries see both. Unverified "family members" cannot write memory. An optional Claude Sonnet extractor (`memory.llm_extract`, only when `ASKNONE_USE_LLM=1` and `ANTHROPIC_API_KEY` are set, message text only) produces *candidates* that are validated, labelled `unconfirmed`, and may only fill empty slots.

## Data model (SQLite)

`patients` + `patient_facts` (key/value synthetic extras, plus the patient-reported `reported` profile) · `conversations` (owner mode, role, speaker, `context_json`) · `messages` · `handoffs` · `audit_events` · `clinical_content` (DRAFT/APPROVED/REJECTED; only APPROVED is ever patient-visible) · `followups` · `prep_items` · `deployment_meta` (which hospital the database belongs to, ADR-008). `init_db` creates missing tables, adds missing columns, and runs an idempotent legacy normalisation.

## Production architecture not implemented

Staff authentication, hospital integration adapters (FHIR, HL7 v2, vendor, file import), a real on-call directory and paging, secure messaging channels, role-based access control, encryption and compliance, background workers, monitoring, and hospital-approved clinical governance are outside this local prototype.
