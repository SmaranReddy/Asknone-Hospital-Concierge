# Model and Technology Selection

## Default: rules decide, no foundation model required

The current prototype uses deterministic Python intent rules and response templates rather than an LLM. This is deliberate because the source brief focuses on operational coordination, accountable handoffs and safety boundaries. Predictable routing is more useful for this prototype than introducing a model that could generate unapproved clinical or financial statements.

Handoff summaries are generated deterministically from recorded patient fields, journey stage, accountable team and person, reason, recommended next step, due time, facts the patient reported in the conversation, and verbatim patient/family messages (original language preserved). The complete conversation transcript is also attached to the handoff. Replies are fixed English and Hindi templates (`replies.py`).

**Consequences of having no model (the default, `ASKNONE_USE_LLM` unset):** there are no LLM timeouts, API-key problems, malformed model output or hallucinated replies. With the model switched on, every call fails closed: an error, timeout, refusal or invalid output returns nothing and the deterministic template is used (tested with fakes in `tests/test_memory.py`, `tests/test_llm_router.py`, `tests/test_writer.py`, `tests/test_visitor.py`). Prompt-injection text cannot change the assistant's behaviour; the realistic failure is *misrouting* a message, which is what `tests/test_safety.py` (`PromptInjection`) checks.

## Optional Claude use (`ASKNONE_USE_LLM=1`): routing, memory and wording

If `ASKNONE_USE_LLM=1` is set (credentials come from the SDK: `ANTHROPIC_API_KEY` or an `ant auth login` profile; the `anthropic` package is pinned in `requirements.txt`), `memory.llm_extract` asks Claude Haiku (`claude-haiku-5-5`, thinking off, override with `ASKNONE_LLM_FAST_MODEL`; skipped when the rules already found facts or the message is under 12 characters) to propose administrative facts as JSON from the patient's message text only (no name, id or record data; 10 s timeout, no retries). The reply is untrusted: only whitelisted keys with valid values survive, results are labelled `unconfirmed` / `patient_reported_llm`, they can only fill an empty slot, and any error returns nothing. Without the key everything behaves identically. For informational replies (`agent.HUMANIZE`: bills, insurance status, waiting/appointment status, follow-ups, greetings, unrecognised follow-ups) `llm_writer.rewrite` lets Claude Sonnet reword the rule-decided draft so it answers the actual question; it may use only the draft, the patient's message and earlier replies, and its text is rejected (template sent instead) if it stops early, looks like JSON, fails the safety screen, or contains a number not in those sources. Danger signs, clinical/consent/treatment, escalations that open a handoff (billing escalations keep their commitment line verbatim), identity/privacy, doctor-approved text and repeats always keep the fixed template. Each rewrite is audited as `reply.llm_rewrite`.

All calls go through `asknone_hospital/llm_client.py`: retries off, fail closed on errors, `refusal`, `max_tokens` and malformed (non-message) responses, failures counted and logged without content, status in *Audit & boundaries*.

### AI-enabled demonstration (17 Dec 2026)

The administrator demonstration runs with Claude **on** (`discovery/ASKNONE_DEMO_SCRIPT.md`). What that means precisely:

- **Where Claude is used in a family turn** (rules always run first):
  - `standalone` rewrites a short follow-up ("ok so what happens next?") into a self-contained question before routing;
  - `classify_fallback` picks a label only when the rules could not place a message (demo mode off; `ASKNONE_DEMO=0` in the demo setup);
  - `llm_extract` proposes administrative facts;
  - `llm_writer.rewrite` words informational replies when the turn opened no request.
- **Where Claude is never used:** danger signs (decided before any model call; measured: 0 calls, 0.1 s), replies that open a request, clinical questions, identity and privacy, ownership, routing to a team or person, SLAs, escalation and every state change.
- **Opening lines on fixed replies (23 Dec 2026, owner request):** a fixed reply (a request opened, a booking confirmed, a clinical refusal, also in the visitor chat) may get one short Haiku-written line on top that acknowledges the person's own situation. The fixed text below it is unchanged, and the model only writes the line: it never answers a clinical question or decides anything. The line is rejected if it has a digit, a promise, a team, desk or person, or a clinical label. Outside escalations a rejected or missing line means no line. There is never a line on emergencies, prompt-injection and privacy refusals, the doctor's own text (prescriptions, plans, discharge instructions), identity steps, repeats or Hindi replies (`agent.NO_OPENER`).
- **Measured on the synthetic hospitals** (live API, `DEMO_TEST_REPORT.md` §4–5):
  - 37 calls per 16-message matrix on B, 31 on A, 0 failed;
  - AI-worded replies 3.6–18.8 s observed, mostly about 5–9 s (the slowest was the first message after start-up); turns that open a request 1.0–6.2 s; danger signs 0.06–0.14 s.
- **Presenter indicator** (`ui.components.ai_status`, staff console): off / no call yet / on and answering / most recent call failed.
  - **Red** means a call failed: transport, timeout, HTTP error, or a malformed (non-message) response. It names the call site.
  - Whether the latest reply was AI-worded is taken from the writer's own last outcome (`by_site[...]["last"]`).
  - An output that arrived but was not used (failed validation; the rules decided) is a neutral note.
  - The classifier's instructed "unsure" answer (`general_coordination`) is no opinion, not an error. Counting it as invalid, in an intermediate version, produced spurious "rejected" counts.
- **Writer instruction (17 Dec 2026):** Claude may not say something is unavailable, not recorded or unknown unless the draft says so. For a second question the draft does not cover, it asks the family to send it separately. Found live: a two-question message was answered "I don't have your bill total" while the bill was available.
- **What Claude receives:**
  - the router and extractor get the message text (and the last 8 messages for `standalone`);
  - the writer gets the conversation, the rule-decided draft and the fixed tone prompt. The draft can include the patient's first name (greeting) and record facts such as bill amounts.
  - Measured (final runs, 17 Dec 2026): every live request was scanned after removing the fixed tone prompt. The only patient identifier found was the first name. No patient id, full name, surname, demo phone, hospital MRN or linked Synthea patient id was sent.
  - Real patient data needs an approved arrangement first (`SECURITY_AND_PRIVACY.md`).
- **Failure behaviour, measured live** (test-only settings):
  - an invalid model id gives HTTP 404, and an endpoint that never answers gives a client timeout;
  - in both cases the family got the rule template word for word and the indicator showed "degraded";
  - a hang costs about 25 s on that turn (no retries; 10–15 s per call).

## Token-cost settings

| Call | Model | Cost levers |
|---|---|---|
| `memory.llm_extract` | Haiku 5.5 (`ASKNONE_LLM_FAST_MODEL`) | thinking off; skipped when rules found facts or text < 12 chars |
| `llm_router.classify_fallback` | Haiku 5.5 (`ASKNONE_LLM_FAST_MODEL`) | thinking off, `max_tokens=60` |
| `llm_writer.rewrite` (patient chat wording) | Sonnet 5.5 (`ASKNONE_LLM_MODEL`) | `effort: low`, whole conversation (up to 40 messages) with the system prompt and history cached, `max_tokens=600` |
| `llm_router.pick_option` (which pending slot a reply accepts) | Haiku 5.5 (`ASKNONE_LLM_FAST_MODEL`) | thinking off, `max_tokens=40`; may only choose among the slots just shown, and the booking itself still needs the identity check and `book_slot` |
| `llm_router.pick_topic` (demo mode only: which mock-data topic an unrecognised message is about) | Haiku 5.5 (`ASKNONE_LLM_FAST_MODEL`) | thinking off, `max_tokens=40`; picks from a fixed list. In demo mode it replaces `classify_fallback` |
| `llm_router.standalone` (rewrites a follow-up as a self-contained message before routing) | Haiku 5.5 (`ASKNONE_LLM_FAST_MODEL`) | thinking off, `max_tokens=150`, last 8 messages; never for safety messages, a first message, or a "yes" to an offered slot; the patient's own words are what is stored |
| `visitor._ask_claude` (writes visitor-facing text) | Sonnet 5.5 (`ASKNONE_LLM_MODEL`) | `effort: low`, whole conversation (up to 40 messages) with the system prompt and history cached |

## Technology choices

| Layer | Choice | Reason |
|---|---|---|
| UI | Streamlit | Fast local patient chat and staff console without a separate frontend build |
| Application logic | Python | Straightforward deterministic routing, safety boundaries and workflow code |
| Local persistence | SQLite | Conversations, handoffs and audit events persist across refreshes/restarts without a database server |
| UI/data rendering | Streamlit components and standard Python | Keep prototype dependency count low |
| Tests | `unittest` + Streamlit `AppTest` | 462 tests (last run 11 Dec 2026), including the real SDK over a mock HTTP transport (`test_llm_wire.py`): routing, safety, handoff state machine and concurrency, persistence/migration, English/Hindi, headless UI. A real-Chrome smoke script (`tests/browser/browser_smoke.py`) uses Playwright, which is **not** a project dependency |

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
