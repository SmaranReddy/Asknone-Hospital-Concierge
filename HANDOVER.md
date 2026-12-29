# Handover: get the AskNone demo running and start making changes

For a teammate picking up the demo build. Branch: **`feat/synthetic-hospital-env`** (the demo was frozen at commits `7bedb7a`,
`1dcad79` and `54d44fb`; see `DEMO_TEST_REPORT.md`).

> **The newer hospital demo** (patient website, chat and staff dashboard, branch `feat/maa-ent-patient-management`) has its own set-up: [`DEMO_RUNBOOK.md`](DEMO_RUNBOOK.md) Part A.

## 1. Get the code

```powershell
git clone https://github.com/SmaranReddy/Asknone-Hospital-Concierge.git
cd Asknone-Hospital-Concierge
git checkout feat/synthetic-hospital-env
```

## 2. Install (Windows PowerShell; Python 3.10+, developed on 3.13)

```powershell
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

macOS/Linux: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`, then use `.venv/bin/python` below.

## 3. Your own settings and Claude credential (never commit these)

```powershell
Copy-Item .env.example .env
```

Then either put **your own** Anthropic API key in `.env` (`ANTHROPIC_API_KEY=...`) or sign in once with `ant auth login`. `.env` is
git-ignored. Do not paste keys into chats, docs, screenshots or commits. Check that Claude works (synthetic text only):

```powershell
.venv\Scripts\python scripts\llm_smoke.py      # expect 7 PASS lines
```

## 4. Build the synthetic hospital data (not in git, by design)

The two fictional hospitals read generated data from `data/synthetic/`, which is git-ignored (`DATASET_GOVERNANCE.md`: generated
Synthea data is not redistributed). Rebuild it locally. You need **Java 17+** and internet access once (the pinned Synthea v4.0.0 jar,
about 200 MB, is downloaded and checksum-verified):

```powershell
.venv\Scripts\python scripts\build_synthetic_env.py all
```

This generates, builds both hospital sources, validates and runs the scenarios (`SYNTHETIC_ENVIRONMENT.md` §6). The build is pinned
and seeded, so you get the same data as the demo.

**Never** use MIMIC: it is quarantined (`DATASET_GOVERNANCE.md`, ADR-015), and its data is not in the repository.

## 5. Run the demo

Follow **`discovery/ASKNONE_DEMO_SCRIPT.md`** step by step (fresh database per hospital, every printed variable, Claude on,
hospital mock data off). In short, for Hospital B:

```powershell
.venv\Scripts\python scripts\build_synthetic_env.py prepare-db --hospital hospital-b-advanced --db "$env:TEMP\asknone_demo_b.db"
# paste every line it prints into a NEW PowerShell window, then:
.venv\Scripts\python -m streamlit run app.py --server.port 8501
```

Repeat for `hospital-a-low-maturity` on port 8502. Sign-in codes are printed in the server window.

Before changing behaviour, read `discovery/AI_DEMO_BEHAVIOUR.md` (what the AI does and does not decide).

## 6. Making changes

- Read **`CLAUDE.md`** first: the project rules, especially the non-negotiable safety and handoff rules (§4, §5).
- **`IMPLEMENTATION_STATUS.md`** is the record of what exists; update it when status changes.
- Run the full suite after every change, with Claude off so tests are deterministic:

  ```powershell
  $env:ASKNONE_NO_DOTENV = "1"; $env:ASKNONE_USE_LLM = "0"
  .venv\Scripts\python -m unittest discover -s tests      # 855 tests, about 8-15 minutes
  .venv\Scripts\python -m simulation.run                   # expect 503/512, held-out 155/163, safety 110/111
  ```

- Browser checks (real Chrome via Playwright) are described in `CLAUDE.md` §7 and `TEST_REPORT.md`.
- Always set `ASKNONE_DB_PATH` to a scratch file for manual runs. Opening the default database migrates `data/asknone_demo.db` in place.

## 7. Open items (not decided by engineering)

| Item | Status | Document |
|---|---|---|
| Timing of "missed check-in" alerts after discharge | **PENDING — clinical stakeholder approval required** | `discovery/CLINICAL_REVIEW_MISSED_CHECKIN.md` |
| Hindi wording (412 strings) | **PENDING — native Hindi speaker review required** | `discovery/HINDI_LANGUAGE_REVIEW.md` |
| Real patient data with the AI | **BLOCKED** until the hospital's privacy, security, contract and AI-provider approvals | `discovery/AI_DEMO_BEHAVIOUR.md` §F |

Known demo limitations and the full test evidence are in `DEMO_TEST_REPORT.md`. The architecture plan is
`AskNone_Architecture_Plan_Complete.pdf`; how it is being brought into the code is in `PLATFORM_EVOLUTION_PLAN.md`.
