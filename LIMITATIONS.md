# Limitations and Feature Status

**Legend:** ✅ implemented and tested · 🟡 implemented but not fully verified · 🔶 simulated (no real system behind it) · ❌ not implemented.
"Tested" means covered by the automated suite (263 tests, last run 7 Dec 2026); see `TEST_REPORT.md`.

## Conversation and coordination

| Capability | Status |
|---|---|
| Eight-stage journey explorer and a synthetic patient for every stage | ✅ |
| Demo mode (`ASKNONE_DEMO=1`) | All hospital facts and patient details it gives are **invented** (`demo_data.py`). Phrase matching is by rules; unusual wording can be missed, especially in Hindi/Hinglish with the model off. Patient-specific mock answers are written in English (the model translates them when on). It must be off for any real use |
| Deterministic intent routing (about 40 intents), slot memory, corrections, topic follow-ups | ✅ rule-based: phrasings outside the rules fall to "I did not understand" (with `ASKNONE_USE_LLM=1` the model can place or answer them from the conversation), and a second miss escalates to a person |
| Contextual multi-turn conversation, context persistence, new-conversation reset | ✅ |
| Persistent patient memory: structured administrative facts with source/status, staff correction, restart persistence, patient isolation, handoff transfer | ✅ deterministic extraction covers explicit English statements (and Hindi/Devanagari for language request, insurance type, documents); travel origin only for ~60 known places, insurers only from a known list — anything else is not stored rather than guessed |
| Optional Claude Sonnet fact extraction | 🟡 implemented with validation and fill-empty-only rule and tested with fakes; **never exercised against the live API** in this build, and not a project dependency |
| Remembering clinical information | ❌ deliberately — memory is administrative only |
| Patient vs family speaker role; self-described family noted but not trusted | ✅ |
| Appointment booking against a **mock 7-day timetable** (fictional doctors, `asknone_hospital/scheduling.py`) | ✅ — the assistant offers a free slot with a doctor of the right specialty and books it only after the patient confirms; a reply says "booked" only when a slot row really is booked. 🔶 The timetable is synthetic and **no real hospital scheduling system is connected**; only a verified requester can book |
| Recorded insurance status, missing documents, rejection / reduction / enhancement / unresolved-claim escalation | ✅ on seeded data (🔶 no insurer/TPA; the assistant states that nothing is submitted) |
| Estimate, running bill, package inclusions/exclusions, deposit | ✅ on seeded data (🔶 no billing system); never negotiates, waives or decides |
| Queue, report, surgery-schedule updates and delay escalation (45 min) | ✅ from recorded notes only (🔶 no live queue / OT schedule); patient-reported waits flagged as patient-reported |
| Bill-overrun early warning (10 % over estimate) | ✅ on tick/console action (🔶 no live billing) |
| Doctor-approved plan summaries, family updates, discharge instructions; AI drafts with doctor approve / edit / reject | ✅ (🔶 approvers and content are synthetic; there is no real clinician identity) |
| Check-in prompts for day 1/3/7/30, verbatim patient reports, missed-follow-up detection | ✅ driven by the manual scheduler tick |
| Pre-visit checklist (pending → patient-reported → verified) | ✅ |
| Travel directions / accommodation | 🔶 one line of demo directions; **no accommodation list is loaded** and the assistant says so |
| File upload of reports/prescriptions/ID | ❌ (patients can only say they have them; staff verify on arrival) |
| BP / sugar readings, wound photos, chemo/dialysis cycle reminders, refills, video-consult booking | ❌ |
| Weekly review of staff corrections to improve the agent (journey PDF) | ❌ |
| Local-language **voice notes** for discharge instructions | ❌ (text only; approved text is shown in its original English with a note) |

## Human-in-the-loop and accountability

| Capability | Status |
|---|---|
| Request with ID, accountable team and named person, due time, full transcript, deterministic summary | ✅ (named people are a **synthetic** roster) |
| Accept → AI paused → same-thread replies → return to AI (issue stays open) / resolve → patient confirms or reopens | ✅ |
| Repeated accept, simultaneous staff, wrong staff member, duplicate replies, invalid transitions, duplicate requests | ✅ (thread-level concurrency on one machine) |
| Reassignment, SLA escalation chain, audit history | ✅ |
| Automatic, background SLA timer | ❌ — escalation runs when the console renders or on *Run scheduler tick* |
| Real on-duty lookup, call / WhatsApp / app paging, live notifications | ❌ (🔶 the console is the only "alert") |
| Authentication / role-based access control / real staff identity | ❌ — the staff "name" is a text box; any user of the console can act as any reviewer |

## Safety and privacy

| Capability | Status |
|---|---|
| Danger-sign, deterioration, clinical-decision, interpretation, consent, treatment-necessity, medication-change, eligibility and bill-negotiation routing; prompt-injection logging | 🟡 **keyword/pattern based**. It is tested on the listed phrases and many variants, but it is not a validated triage or safety system and will miss phrasings it does not know. It must not be used for real care |
| Emergency instruction is immediate and also shown during a human takeover | ✅ |
| Other-patient request blocking; conversation/patient binding; unverified-family gate | ✅ / 🟡 the identity check compares a typed name with the contact on record: demo-grade only, no OTP/ID verification |
| Unsupported languages | ✅ honest message + interpreter request (the assistant cannot read them, so the emergency line is always included) |
| Hindi quality | 🟡 written and structurally tested (every flow answers in Hindi; safety lines preserved) but **not reviewed by a native speaker or clinician**; hospital records are shown as stored (English) and the reply says so |
| Romanised-Hindi detection | 🟡 token heuristic; short or mixed-language messages may be treated as English |

## Integrations (all absent)

HIS/EHR, insurer / TPA, billing & payments, doctor / nurse schedules, bed management, lab/radiology feed (🔶 simulated from the console), pharmacy, transport, WhatsApp / telephony / SMS, identity provider — **not connected**. No LLM writes replies or makes decisions. An optional Claude memory extractor exists, but it is off by default, `anthropic` is not installed, and it has never been run against the live API (see `MODEL_SELECTION.md`).

## Other

- Local, single-machine SQLite demo; no encryption, backups, high availability or compliance controls.
- Testing: 263 automated tests (including 20 Streamlit AppTest UI tests) plus one real-Chrome smoke run (`tests/browser/browser_smoke.py`, run manually, Playwright is not a project dependency). The browser run covers one end-to-end flow; it is not exhaustive visual QA.
- This is a demonstration, not a deployable hospital product.
