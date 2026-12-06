# AskNone Hospital Concierge — Prototype

A local, Streamlit-based prototype of AskNone as a patient/family coordination assistant for a multi-super-specialty hospital. It is based on the supplied **Patient conversation pain points in multi-super-specialty hospitals** and **AskNone: patient journey in a multi-super-specialty hospital** documents (copies in `references/`).

> **Not a clinical system.** All patients, staff names, records, estimates, bills and timestamps are synthetic. Every hospital integration (HIS/EHR, insurer/TPA, schedules, billing, lab feed, WhatsApp/telephony, staff paging) is **simulated or absent**. Never enter real patient data.

## What it demonstrates

AskNone's core promise: **one point of contact, information in the family's language, no repeated storytelling, the right accountable person brought in with full context, and follow-through until the loop is closed.**

- **Eight-stage journey** with a synthetic patient at every stage (PT-1005 stage 1 … PT-1004 stage 8).
- **Memory** (three separate things): the *transcript* (every message, used for handoffs), the *conversation context* (current topic, requested speciality, preferred time; reset per conversation) and *persistent patient memory* — validated administrative facts (preferred language and contact method, insurer and type, employer, travel origin, accommodation, attendant, documents provided/pending…) each stored with its source and status (`patient_reported` / `unconfirmed` / `staff_entered` / `hospital_record`). Memory survives new conversations and restarts, is never shared across patients, is shown in the *What AskNone remembers* panel, is copied into handoff summaries, and can be corrected by staff. No clinical information is ever stored.
- **Human-in-the-loop** (central feature): trigger → request with ID, accountable team *and named person*, due time → full transcript + deterministic summary → staff **accept** (only then the AI pauses) → same-thread human replies → **return to AI** (issue stays open) or **resolve** → the patient is asked to confirm → confirmed (closed and logged) or reopened. Overdue requests escalate up a chain; requests can be reassigned; everything is audited.
- **Doctor-approved content only**: plan summaries, family updates and discharge instructions are shown to families only when a doctor has approved them. AI drafts (e.g. the patient-reported history) go to a doctor review queue (approve / edit / reject). Approving a draft never changes who owns a conversation.
- **Proactive workflow (demo clock)**: day 1/3/7/30 check-in prompts, missed-follow-up detection, bill-overrun early warning, simulated critical-result / ICU-transfer events, SLA escalation — run from the staff console's *Run scheduler tick* button (no background timer).
- **English and Hindi** (Devanagari and romanised) replies for every flow; other languages are handled honestly (an interpreter request, never a pretend translation).
- **Safety boundaries**: danger signs, clinical questions, consent and treatment-necessity questions, medication changes, insurance eligibility and bill negotiation are always routed to people; prompt-injection attempts are logged and never change behaviour. Danger-sign messages get an emergency instruction **immediately**, even while a human owns the conversation.
- **Privacy**: a conversation can never be used for another patient; asking about another patient is refused; a "family member" whose name does not match the contact on record gets no record details (demo-grade check).
- SQLite persistence, with an automatic, idempotent migration of databases from earlier versions.

See [REQUIREMENTS_TRACEABILITY.md](REQUIREMENTS_TRACEABILITY.md) for the requirement-by-requirement status and [TEST_REPORT.md](TEST_REPORT.md) for what was tested and how. [LIMITATIONS.md](LIMITATIONS.md) lists what is implemented, simulated, or missing.

## Requirements

- Python 3.10+ (3.11+ recommended; developed on 3.13) and an internet connection for the first install (Streamlit 1.40–1.x).

## Launch

Windows (PowerShell), from this folder:

```powershell
.\run_demo.bat                      # creates .venv, installs requirements, starts the app
# or manually:
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
streamlit run app.py
```

macOS / Linux:

```bash
chmod +x run_demo.sh && ./run_demo.sh
# or: python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt && streamlit run app.py
```

Open the printed URL (default `http://localhost:8501`). Health check: `http://localhost:8501/_stcore/health` returns `ok`.
The Streamlit theme is pinned to dark in `.streamlit/config.toml` because the app's styling assumes it.

### Database

Created automatically at `data/asknone_demo.db`. Use another file with `ASKNONE_DB_PATH` (recommended for experiments, so the shipped demo database stays untouched):

```powershell
$env:ASKNONE_DB_PATH = "$PWD\scratch.db"; streamlit run app.py
```

Older databases are migrated in place on start-up (new columns/tables are added, conversations silenced by the old behaviour are released, old "return to AI" closures are labelled `CLOSED_LEGACY`). Edited demo records are not overwritten on restart; `Store.reset_demo_data()` restores the seed data.

## Optional Claude routing fallback

Off by default. With `pip install -r requirements-llm.txt` and `ASKNONE_USE_LLM=1` plus `ANTHROPIC_API_KEY`, messages the rules classify as `general_coordination` are sent (text only) to Claude, which may only pick a label from the existing intent list. Replies stay deterministic templates, danger signs are decided by rules before this runs, and all identity/privacy gates still apply. Each use is audited as `routing.llm_fallback`. See `asknone_hospital/llm_router.py`.

## Run the tests

```bash
python -m unittest discover -s tests -v        # 263 tests, ~100 s, no network
python -m compileall -q asknone_hospital app.py tests
```

Real-browser smoke test (optional; needs `pip install playwright` and the Chrome already installed; not a project dependency):

```bash
ASKNONE_DB_PATH=./scratch.db streamlit run app.py --server.port 8765 --server.headless true &
python tests/browser/browser_smoke.py http://localhost:8765 ./browser_shots
```

## Suggested demonstration

See [DEMO_SCRIPT.md](DEMO_SCRIPT.md) (about 10 minutes, covering context, human takeover, accountability, doctor approval, Hindi and safety).

## Project structure

```text
app.py                      Streamlit UI: patient chat, staff console, journey map, audit
asknone_hospital/
  agent.py                  Coordination agent: routing, handlers, context, privacy/safety ordering
  nlu.py                    Intent, slot, language and safety-phrase detection; deterministic handoff summary
  memory.py                 Patient-memory schema, validation, deterministic extraction, optional Claude extractor
  replies.py                English/Hindi templates (rendered lazily)
  safety.py                 Safety predicates and boundary messages
  storage.py                SQLite, migrations, handoff state machine, approvals, follow-ups
  workflow.py               Scheduler tick, SLA/follow-up/bill-overrun checks, simulated system events
  constants.py              Stages, owners, safety vocabulary, handoff profiles/SLAs, synthetic staff roster
  seed.py                   Synthetic patients, facts, approved/draft content, follow-ups, checklist
tests/                      231 unittest tests (+ tests/browser/browser_smoke.py)
references/                 The two source PDFs
data/                       SQLite database (generated)
```
