# Implementation Status

The single source of truth for what exists. **Update it in the same change that alters status.**

**Legend:**
- **Implemented**: in code and covered by tests.
- **Simulated**: present, but fakes a real system.
- **Partial**: present with known gaps.
- **Planned**: designed, not built.
- **Missing**: neither designed in detail nor built.

Last verified: **7 Dec 2026**, commit `e5da889`, by reading the code and running the suite: `python -m unittest discover -s tests` → **Ran 263 tests in 112 s, OK**. The shipped DB's hash was unchanged by the run.

## Prototype (Streamlit, single process)

| Capability | Status | Where / notes |
|---|---|---|
| Patient/family chat, staff console, journey map, audit view | Implemented | `app.py`, `ui/` (Streamlit; calls Python directly) |
| Per-message pipeline: safety ordering, ~40 intent handlers | Implemented | `asknone_hospital/agent.py` (`handle_message`) |
| Language understanding | Partial | `nlu.py`: keyword/regex only. Unfamiliar phrasings are often missed. |
| English + Hindi (Devanagari and romanised) replies | Partial | `replies.py`. Hindi has had no native-speaker or clinical review. Other languages get an interpreter handoff. |
| Emergency / danger-sign routing, including while a human owns the conversation | Partial | `nlu.py`, `safety.py`, `constants.py`. The keyword vocabulary is not clinically validated. |
| Clinical, consent, medication, financial and insurance boundaries | Implemented (rules) | See `SAFETY_AND_SCOPE.md` |
| Prompt-injection logging | Implemented | Logged only. Replies are templates, so behaviour cannot be hijacked. |
| Handoff state machine (accept → reply → return/resolve → confirm/reopen, reassign, de-duplicate) | Implemented | `storage.py`. Atomic within one SQLite file (`BEGIN IMMEDIATE` + conditional `UPDATE`). |
| SLA due times and escalation chain | Partial | `storage.escalate_overdue` runs on every UI render, not in the background |
| Follow-ups (day 1/3/7/30), bill-overrun warning, system events | Simulated | `workflow.py`. Runs only on the "Run scheduler tick" button. Events are raised by hand. |
| Transcript + deterministic handoff summary | Implemented | `nlu.make_summary`, `handoffs.transcript_json` |
| Conversation context vs. persistent patient memory, with provenance | Implemented | `memory.py`, `Store.remember` / `correct_memory` / `forget_memory` |
| Doctor-approved content and review queue | Implemented (demo) | `clinical_content`. The approvers are synthetic. |
| Audit log of writes | Implemented | `audit_events`. Reads are not audited. |
| Patient isolation (cross-patient write blocked, other-patient queries refused) | Implemented (in code) | No tenant concept |
| Family/attendant verification | Simulated | Typed name compared with `family_contact` |
| Staff identity | Simulated | Free-text name. Owner checks are string comparisons. |
| Claude integration | Partial, off | Only `memory.llm_extract`. Needs `ASKNONE_USE_LLM=1` and `ANTHROPIC_API_KEY`. `anthropic` is not installed. Never run against the live API. |
| SQLite persistence + in-place migration | Implemented | `Store.init_db`, `_ensure_columns`, `_normalise_legacy`, `_migrate_reported` |
| Tests | Implemented | 263 `unittest` tests, plus a manual Playwright smoke script |

## Production backend (see `BACKEND_ARCHITECTURE_AND_IMPLEMENTATION_PLAN.md`)

| Capability | Status |
|---|---|
| HTTP API contract (`/api/v1`) | **Drafted, not implemented** (9 Dec 2026): `API_REFERENCE.md` + `openapi/asknone-api-v1.yaml` (71 operations), ADR-003 Proposed. Passes `openapi-spec-validator` and `openapi/check_contract.py`. **Not yet reviewed by the frontend teammate**; no mock server. 15 open decisions (`API_REFERENCE.md` §15). |
| HTTP API implementation (FastAPI) | Planned |
| PostgreSQL schema + migrations | Planned |
| Patient OTP / attendant delegation / staff OIDC SSO + MFA / RBAC | Planned |
| Multi-hospital tenancy, departments, teams, staff directory | Planned |
| Claude Sonnet understanding and reply composition with validation and fallback | Planned |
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
| G4 | Reassignment targets free-text team names. |
| G5 | One fixed synthetic person per team (`DEMO_STAFF`). |
| G6 | `STAGE_METRICS[8]` omits "30-day readmissions". |
| G7 | Sensitive reads are not audited. |
| G8 | The transcript is copied into every handoff on every turn. |

## Documentation drift

Fixed on 7 Dec 2026:
- The "no LLM" wording in `ARCHITECTURE.md`, `LIMITATIONS.md`, `MODEL_SELECTION.md`, `REQUIREMENTS_TRACEABILITY.md` and `TEST_REPORT.md` now describes the optional extractor.
- Test counts updated to 263.
- `TEST_REPORT.md` now opens with the current baseline and keeps the 3 Dec report as history.

None known now. Record new drift here as it is found.

## External dependencies (hospital-provided; blocking real use)

- HIS/EMR vendor, interface type, sandbox credentials
- Patient identifier and authoritative phone number
- Attendant authorisation procedure
- Department and staff directory, on-duty roster, escalation matrix, SLA policies
- Emergency protocol text
- DPA and sub-processor approval (including Anthropic) and the data-residency decision
- Clinical-governance sign-off on safety rules and templates; Hindi review
- Hosting location

The full checklist is in the plan §P.
