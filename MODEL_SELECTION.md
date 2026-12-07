# Model and Technology Selection

## Current prototype: deterministic replies, no LLM required

The current prototype uses deterministic Python intent rules and response templates rather than an LLM. This is deliberate because the source brief focuses on operational coordination, accountable handoffs and safety boundaries. Predictable routing is more useful for this prototype than introducing a model that could generate unapproved clinical or financial statements.

Handoff summaries are generated deterministically from recorded patient fields, journey stage, accountable team and person, reason, recommended next step, due time, facts the patient reported in the conversation, and verbatim patient/family messages (original language preserved). The complete conversation transcript is also attached to the handoff. Replies are fixed English and Hindi templates (`replies.py`).

**Consequences of keeping the model out of replies and decisions:** in the default configuration there are no LLM timeouts, API-key problems, malformed model output or hallucinated replies. The optional extractor below handles those failures by returning nothing; `tests/test_memory.py` tests this with fakes only. Prompt-injection text cannot change the assistant's behaviour; the realistic failure is *misrouting* a message, which is what `tests/test_safety.py` (`PromptInjection`) checks.

## Optional Claude use (patient memory only)

If `ASKNONE_USE_LLM=1` and `ANTHROPIC_API_KEY` are set (and the `anthropic` package is installed — it is *not* in `requirements.txt`), `memory.llm_extract` asks Claude Sonnet (`claude-sonnet-5-5`, override with `ASKNONE_LLM_MODEL`) to propose administrative facts as JSON from the patient's message text only (no name, id or record data; 10 s timeout, no retries). The reply is untrusted: only whitelisted keys with valid values survive, results are labelled `unconfirmed` / `patient_reported_llm`, they can only fill an empty slot, and any error returns nothing. Without the key everything behaves identically. Replies to the patient are still fixed templates; the model never writes to the patient.

## Technology choices

| Layer | Choice | Reason |
|---|---|---|
| UI | Streamlit | Fast local patient chat and staff console without a separate frontend build |
| Application logic | Python | Straightforward deterministic routing, safety boundaries and workflow code |
| Local persistence | SQLite | Conversations, handoffs and audit events persist across refreshes/restarts without a database server |
| UI/data rendering | Streamlit components and standard Python | Keep prototype dependency count low |
| Tests | `unittest` + Streamlit `AppTest` | 263 tests (last run 7 Dec 2026): routing, safety, handoff state machine and concurrency, persistence/migration, English/Hindi, headless UI. A real-Chrome smoke script (`tests/browser/browser_smoke.py`) uses Playwright, which is **not** a project dependency |

## Future LLM use (not implemented)

A production version could use an LLM for natural-language understanding, multilingual response phrasing and draft summaries, but only within strict boundaries:

- The backend must own patient identity, permissions, assignment and workflow state.
- The LLM must not diagnose, prescribe, interpret clinical results, recommend treatment or make financial/insurance decisions.
- Clinical information may only be summarised from approved source material and must retain provenance/approval status.
- Sensitive actions must be validated by deterministic backend rules.
- A model-generated handoff summary should be clearly labelled as a draft and preserve the original transcript.
- LLM output must never be treated as proof that a hospital action succeeded.

## Production alternatives

For a real deployment, use an authenticated backend (for example FastAPI), a relational database with role-scoped access, secure hospital integration adapters, an approved identity provider, encrypted secrets, background jobs for SLA reminders and event delivery, and observability. The choice of cloud, model provider and data residency must be made with the hospital's security, privacy and legal teams. None of these production components is represented as implemented in this prototype.
