# AskNone Hospital Concierge — Prototype

> **New to the project?** Start with [`HANDOVER.md`](HANDOVER.md): setup, rebuilding the synthetic hospital data, running the demo and making changes.

A local, Streamlit-based prototype of AskNone as a patient/family coordination assistant for a multi-super-specialty hospital. It is based on the supplied **Patient conversation pain points in multi-super-specialty hospitals** and **AskNone: patient journey in a multi-super-specialty hospital** documents (copies in `references/`).

> **Not a clinical system.** All patients, staff names, records, estimates, bills and timestamps are synthetic. Every hospital integration (HIS/EHR, insurer/TPA, schedules, billing, lab feed, WhatsApp/telephony, staff paging) is **simulated or absent**. Never enter real patient data.

## Hospital demo: patient website, chat and staff dashboard

The multi-tenant application for hospitals: a hospital's own website with a working chat, and the staff's patient desk. Synthetic data only (ADR-024).

```powershell
git checkout feat/maa-ent-patient-management
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements-backend.txt
.venv\Scripts\python scripts\hospital_demo.py --at 10:05
```

Needs Python 3.11+ and PostgreSQL 15+ installed (it starts a private server of its own). It creates the database, loads the synthetic data and prints the addresses and the user IDs. Staff sign in with a user ID and the public demo password; a patient's one-time code for the chat appears in the same window. **Set-up, accounts and script: [`DEMO_RUNBOOK.md`](DEMO_RUNBOOK.md) Part A.**

The rest of this file describes the older Streamlit prototype.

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

### Patient sign-in (demo mode)

Patients sign in with a mobile number and a one-time code (`PATIENT_AUTHENTICATION.md`, ADR-007). There is no patient picker.
Outside production the app runs in **DEMO mode**: no SMS is sent, the 8 synthetic patients have reserved fictional numbers
**+1 202 555 0101 … 0108** (PT-1001 … PT-1008), and each code goes only to the local operator, through the server console
(optionally also a staff-side panel locked by `ASKNONE_DEMO_OPERATOR_KEY`). The patient still types it into the sign-in form. The UI shows
"DEMO MODE — TEST IDENTITY, NOT HOSPITAL-VERIFIED". Production (`ASKNONE_ENV=production`) refuses demo settings, and it fails
closed until an approved SMS provider and the hospital identity source exist.

### Database

Created automatically at `data/asknone_demo.db`. Use another file with `ASKNONE_DB_PATH` (recommended for experiments, so the shipped demo database stays untouched):

```powershell
$env:ASKNONE_DB_PATH = "$PWD\scratch.db"; streamlit run app.py
```

### Settings, Claude and deployment

Copy `.env.example` to `.env` (git-ignored) and edit it; real environment variables and Streamlit secrets also work (`asknone_hospital/config.py`). Key settings: `ASKNONE_DB_PATH`, `ASKNONE_DEMO` (invented hospital facts, demo only), `ASKNONE_USE_LLM` (Claude on/off), `ANTHROPIC_API_KEY` (server-side only; or sign in once with `ant auth login`), `ASKNONE_LLM_MODEL` / `ASKNONE_LLM_FAST_MODEL`.

Check Claude for real (synthetic text, a few cents): `.venv\Scripts\python scripts\llm_smoke.py`. Inside the app, *Audit & boundaries → Claude* shows whether calls are succeeding.

Docker (not yet built and tested on the dev machine):

```bash
docker build -t asknone .
docker run -p 8501:8501 -v asknone-data:/data --env-file .env asknone
```

Streamlit listens on all network interfaces by default, so a local run is reachable from your LAN. Add `--server.address 127.0.0.1` when you don't want that.

Older databases are migrated in place on start-up (new columns/tables are added, conversations silenced by the old behaviour are released, old "return to AI" closures are labelled `CLOSED_LEGACY`). Edited demo records are not overwritten on restart; `Store.reset_demo_data()` restores the seed data.

## AskNone landing page

The first page after signing in (or continuing as a visitor). It is AskNone's own product page (Poppins, the Ax logo, a looping video hero, mock customer brands, sample insights, mock quotes) with the AskNone chat window over the video. The hero video is `static/asknone-hero.webm` / `.mp4` (re-encoded from the supplied `.mov`, 23.976 fps, muted, looping); `enableStaticServing` in `.streamlit/config.toml` serves it. To re-encode a new clip: `ffmpeg -i in.mov -an -c:v libx264 -crf 22 -pix_fmt yuv420p -movflags +faststart static/asknone-hero.mp4` (and a `libvpx-vp9` `.webm`). All brands, quotes and figures on the page are fictional.

## Appointment booking (mock timetable)

`asknone_hospital/scheduling.py` generates a deterministic rolling 7-day timetable for fictional doctors in every specialty the assistant understands (Sundays off, Saturday mornings only, roughly a third of slots already taken). The patient asks for an appointment, the assistant offers the best free slot for their requested day/time ("Dr X has Mon 07 Dec, 9:00 AM free. Shall I book it?"), and "yes" books exactly that slot atomically. Cancelling and rescheduling free the old slot. Staff can see the timetable under *Staff console → Doctor schedule*. All data is synthetic; no real scheduling system is connected.

## Optional Claude routing fallback

Off by default. With `pip install -r requirements-llm.txt` and `ASKNONE_USE_LLM=1` (plus `ANTHROPIC_API_KEY`, unless you are signed in with `ant auth login`), messages the rules classify as `general_coordination` are sent (text only) to Claude, which may only pick a label from the existing intent list. Replies stay deterministic templates, danger signs are decided by rules before this runs, and all identity/privacy gates still apply. Each use is audited as `routing.llm_fallback`. The same flag also lets Claude reword informational replies in natural language (see `MODEL_SELECTION.md`); `ASKNONE_USE_LLM=1` is enough when you are signed in with `ant auth login`, no key variable needed. Token cost: the router and the fact extractor use `claude-haiku-5-5` with thinking off (override with `ASKNONE_LLM_FAST_MODEL`, Haiku-class only), the extractor is skipped when the rules already found facts or the message is under 12 characters, and the visitor chat runs at `effort: low` with its system prompt cached. See `asknone_hospital/llm_router.py`.

## Demo mode and the simulation

Start the client demo with both flags:

```bash
ASKNONE_DEMO=1 ASKNONE_USE_LLM=1 .venv/bin/streamlit run app.py
```

`ASKNONE_DEMO=1` answers everyday questions from **invented** data (`asknone_hospital/demo_data.py`: visiting hours, parking, food, directions, payment, insurance, reports, queue, admission, discharge, follow-up, family updates, doctor timetables) instead of forwarding them to staff. A chat is still forwarded for an emergency or worsening condition, a clinical question or symptom, consent, an explicit request for a person, a complaint or distress, a discount or ambulance request, an unverified family member, an unsupported language, or two messages in a row that nobody understood (these last go to the front desk). Without the flag the assistant behaves as before.

`ASKNONE_USE_LLM=1` adds Claude: natural wording, and picking the topic for phrasings the rules do not recognise.

Test it against scripted patient messages (free unless `--llm` is given):

```bash
.venv/bin/python -m simulation.run                  # all tuned scenarios
.venv/bin/python -m simulation.run --fresh          # messages never used for tuning
.venv/bin/python -m simulation.run --matrix         # every category x every demo patient
.venv/bin/python -m simulation.run --show all       # print what failed
```

To improve it: run, read the failures with `--show all --tune-only`, add the missing data or phrasing in `demo_data.py` / `demo.py`, run again, and run the tests. The loop is deliberately offline and reviewed: the assistant never rewrites its own rules while talking to people.

## Mock doctor schedule

Every doctor in `scheduling.DOCTORS` gets a bookable 30-minute timetable for the next 7 days (09:00 to 12:30 and 14:00 to 16:30; Saturday mornings; Sunday closed; about a third of slots already taken). The older departments have one fictional doctor each (two in cardiology) with one random weekday off. The four newer departments have fixed OPD days (`scheduling.OPD_DAYS`):

| Department | Doctor (fictional) | OPD days |
|---|---|---|
| ENT | Dr. Sameer Joshi | Mon, Wed, Fri full day; Sat morning |
| Dermatology | Dr. Ananya Reddy | Mon to Fri afternoons; Sat morning |
| Paediatrics | Dr. Rajesh Pillai | Mon to Fri full day; Sat morning |
| Gynaecology | Dr. Lakshmi Narayan | Tue, Thu full day; Sat morning |

## Demo price list

`asknone_hospital/tariff.py` holds OPD consultation fees for every department with doctors (14 departments incl. General Medicine, ENT, Dermatology, Paediatrics and Gynaecology), 29 common tests and 4 health-check packages, so general price questions ("cost of an OPD checkup", "MRI brain price") are answered with `PRICE_INFORMATION` instead of the patient's own admission figures. The rates are indicative December 2026 figures for a metro private hospital in India, chosen inside published ranges (specialist visit about ₹800 to ₹2,500, plain MRI brain ₹5,000 to ₹12,500, hospital master health checks ₹3,500 to ₹7,500). They are demo data, not a real hospital's tariff and not a quote. Departments without doctors in the demo (for example dental or psychiatry) are not priced.

## MIMIC-IV Demo test data (optional, internal)

This adds an internal staff section showing de-identified historical admissions, transfers and services from the open MIMIC-IV Clinical Database Demo v2.2 (PhysioNet, ODbL v1.0).
- It is off by default and never sent to Claude.
- It needs an access policy (`ASKNONE_MIMIC_ACCESS_FILE`; see `mimic_access.example.json`). Without one, access is denied. The staff identity in it is self-asserted, **not authenticated**, so keep it on a local machine.
- To set it up, follow `MIMIC_IMPORT_GUIDE.md`. For the licence and rules, read `DATASETS.md`. The tables are described in `DATA_DICTIONARY.md`.

## Run the tests

```bash
python -m unittest discover -s tests -v        # 600 tests, ~180-265 s, no network
python -m compileall -q asknone_hospital app.py tests
```

Real-browser smoke tests (optional; need `pip install playwright` and the Chrome already installed; not a project dependency).
The scripts read the demo codes from a local outbox file:

```bash
export ASKNONE_DEMO_OPERATOR_KEY=<any 12+ characters>   # same value for the server and patient_auth_smoke.py (step 12)
ASKNONE_DB_PATH=./scratch.db ASKNONE_DEMO=0 ASKNONE_DEV_OTP_OUTBOX=./scratch_otp.jsonl streamlit run app.py --server.port 8765 --server.headless true &
python tests/browser/patient_auth_smoke.py http://localhost:8765 ./scratch_otp.jsonl ./auth_shots   # 12-step sign-in check
python tests/browser/browser_smoke.py http://localhost:8765 ./browser_shots ./scratch_otp.jsonl
python tests/browser/live_update_smoke.py http://localhost:8765 ./live_shots ./scratch_otp.jsonl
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
tests/                      530 unittest tests (+ tests/browser/*.py smoke scripts)
references/                 The two source PDFs
data/                       SQLite database (generated)
```
