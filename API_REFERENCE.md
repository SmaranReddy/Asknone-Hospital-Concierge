# API Reference

## 1. Current: there is no HTTP API

The Streamlit UI (`app.py`, `ui/`) calls Python functions in the same process. There is no network contract yet that the separately developed frontend could use.

### In-process interface (implemented)

| Call | Purpose |
|---|---|
| `agent.handle_message(store, patient, conversation_id, text, role=None, speaker_name=None, now=None)` | Process one patient or family message. Returns a dict `{reply, intent, handoff_id, status, notice, …}`. Raises `PermissionError` if the conversation belongs to another patient. |
| `Store.create_conversation(patient_id, role, speaker_name)` / `get_conversation` / `list_messages` | Conversations and transcript |
| `Store.get_memory` / `remember` / `correct_memory(…, by)` / `forget_memory(…, by)` | Patient memory with provenance |
| `Store.list_handoffs(statuses, patient_id)` / `get_handoff` | Staff queue |
| `Store.accept_handoff(id, reviewer)` / `human_reply` / `return_to_ai` / `resolve_handoff` / `reassign_handoff` / `confirm_resolution` / `reopen_handoff` | Handoff state machine. Each returns `False` when the transition is not allowed. |
| `Store.escalate_overdue(now)` | SLA escalation |
| `Store.list_content` / `review_content(id, reviewer, action, edited_body)` | Doctor review of drafts |
| `workflow.run_all(store, now)` / `raise_system_event(store, patient_id, kind, …)` | Scheduler tick; simulated hospital events |

`status` values seen in `handle_message` results include:
- `EMPTY`;
- `URGENT_ESCALATION`;
- `HUMAN_ACTIVE` (the AI stays silent);
- `HANDOFF_PENDING`;
- handler-specific values such as `INSURANCE_STATUS`, `INSURANCE_FOLLOWUP` and `INSURANCE_ESCALATION`.

Read `agent.py` for the full set.

## 2. Frontend HTTP contract: planned, not implemented

The proposal is in `BACKEND_ARCHITECTURE_AND_IMPLEMENTATION_PLAN.md` §F:
- patient OTP auth;
- RFC 9457 errors;
- pagination and `Idempotency-Key`;
- patient, attendant and staff endpoints;
- an authorisation matrix;
- SSE events.

It is not yet agreed with the frontend developer and not built.

Rules once the API exists:
- This file documents only endpoints that exist in code. It must match the generated OpenAPI spec.
- Change this file in the same commit as the endpoint.
- Breaking changes need a new version or a deprecation period.
- Every endpoint states its auth requirement, its patient-scope check and its error cases.
