# AskNone AI-enabled demo: integration and acceptance test report

**Date:** 17 Dec 2026
**Branch / base commit:** `feat/synthetic-hospital-env` @ `d53068a` (contains `a17fd07`). The changes below were committed at the demo freeze (commit hashes in §16).
**Script under test:** `discovery/ASKNONE_DEMO_SCRIPT.md` (rewritten in this change to match what was tested).
**Claude:** genuinely on: `claude-haiku-5-5` (understanding) and `claude-sonnet-5-5` (wording), the repository's configured models, live Anthropic API.

Everything here ran on fictional hospitals, patients and staff, with synthetic data only. Nothing here is a hospital outcome, and nothing shows clinical validation of the emergency wording or the danger-sign list.

---

## Final freeze (17 Dec 2026, later): last rehearsal, evidence and handover

| Item | Status | Evidence |
|---|---|---|
| Hospital A, full demo with Claude on, **on the committed code** (`1dcad79`; fresh `aH.db`, family window 430 px, floating chat) | **VERIFIED**: 25/25 (24 demo steps + runtime check) | Earlier freeze run `aF.db` (before the last two display fixes): 24/24. Simulation banner 10:00 IST. Bill: AI-worded from the nightly export (₹192,500 estimate, ₹16,500 deposit). Insurance: staff task to the desk. Scan report: "not available to me", routed. Discharge: Ward nursing station, ACCEPT due 13:00 IST. Live join and reply; "no" reopens; "yes" closes. Tick 1 at 11:01 IST: moved to Mansi Qureshi (demo). Tick 2 at 12:46 IST (+105 min): escalated to the Medical superintendent, Kunal Mishra (demo). Family told by itself. URGENT to Casualty. Indicator: "Claude AI is ON and answering … Latest reply wording: written by Claude … 12 successful calls · 0 failed calls · 0 outputs not used". |
| Hospital B, full demo with Claude on, **on the committed code** (`1dcad79`; fresh `bH.db`, family window 1400 px, floating chat) | **VERIFIED**: 25/25 (24 demo steps + runtime check) | Earlier freeze run `bF.db`: 24/24. Bill: "No charges are recorded on your bill so far. The estimate is ₹210,000, and the deposit is ₹100,000" (billing feed). Insurance from the TPA feed. Diagnostics: "The most recent report, from 24 Dec 2025, 21:44, is complete…" (Synthea, status and date only). Billing, ward and insurance all *available* (fresh). Discharge: ACCEPT due 12:00 IST. Tick 1 at 10:47 IST: moved to Varsha Saxena (demo); bill overrun for Sara Iyer; check-ins to Dev Malhotra. Tick 2 at 11:47 IST (+60 min): escalated to Duty manager, Chetan Mishra (demo). Staff "SLA BREACHED", ACCEPT due 12:32 IST. Family told by itself. Indicator: 14 successful · 0 failed · 0 not used. |
| Effective runtime settings | **VERIFIED** | Claude on and hospital mock data **Off**: read from screenshots of the Audit page's settings table on both apps (the table is canvas-drawn, so not machine-readable as text), and with the app's own settings loader under the presenter environment (Claude effective True, mock data effective False). The walk's automated runtime check asserts the readable parts (Claude section on; no Deploy control). In the `bF`/`aF` runs my first version of that check tried to read the table, which can never work, and failed; it was fixed for the `bH`/`aH` runs. |
| Developer toolbar hidden ("Deploy") | **VERIFIED** | `.streamlit/config.toml` `client.toolbarMode = "viewer"`; "Deploy" absent on both apps |
| Staff summary times in IST | **VERIFIED** (fixed at freeze) | "Response due: 15 Dec 2026, 12:00 IST"; feeds "as of 08:37 IST"; no "UTC" anywhere in the request panel (Chrome, Claude on) |
| Live Claude | **VERIFIED** | `llm_smoke.py` 7/7. Final scenario runs (stricter privacy scan): B 37 calls, A 32 calls, 0 failed; one B wording failed validation, so the template was sent. Controlled failure run: baseline AI-worded (4.5 s); real 404 → exact template (1.4 s), indicator red; real timeout → exact template (25.4 s), indicator red |
| Automated tests | **VERIFIED** | Full suite on the final tree **855 tests, OK**; simulation 503/512, 155/163, 110/111; `floating_chat_live_smoke.py` B 4/4; `synthetic_hospital_smoke.py` B main 13/13 |
| Evidence preserved | **VERIFIED** | `C:\Users\Asus\Documents\AskNone\DemoEvidence\` (local; **not** the OneDrive-synced Documents folder). See "Evidence" below. |
| Missed check-in timing | **PENDING REVIEW**: clinical stakeholder approval required | `discovery/CLINICAL_REVIEW_MISSED_CHECKIN.md` |
| Hindi wording | **PENDING REVIEW**: native Hindi speaker review required | `discovery/HINDI_LANGUAGE_REVIEW.md` (412 strings itemised) |
| AI delays, fallback and privacy | Documented | `discovery/AI_DEMO_BEHAVIOUR.md` |
| Real patient data with the AI | **BLOCKED** until the hospital's privacy, security, contract and AI-provider processing approvals | `AI_DEMO_BEHAVIOUR.md` §F |

**Small corrections made at the freeze** (UI review):
1. Streamlit's developer "Deploy" control is hidden.
2. The staff context summary's due time and "as of" times are shown in IST, not UTC (`nlu.fmt_due`, `_as_of`; test `test_staff_context_summary_shows_hospital_time`).
3. The Audit page no longer says insurance status is always "seeded demo data"; it comes from the hospital's configured source.

**Still visible and left as is** (noted for the presenter):
- the "Book a demo" button on the family landing page;
- the staff entry label "(not authenticated)" (browser scripts select it; gap G23);
- raw event names in the staff-only "Simulate a hospital-system event" panel;
- adapter names in the staff summary (`synthetic_ops`, `synthea_fhir_r4`).

**Evidence:** copied byte for byte from the scratchpad (rehearsal 16 Dec as `rehearsal1`, 17 Dec as `rehearsal2`) to `C:\Users\Asus\Documents\AskNone\DemoEvidence\`.
- **1,009 files** (174 MB) copied and hash- and size-verified, with **0 mismatches**, plus `INVENTORY.json` and `INVENTORY_SHA256.txt` (every file's SHA-256).
- Excluded on purpose:
  - per-run test identity-provider secrets;
  - one-time-code outboxes;
  - scratch databases and source copies.
- Demo sign-in codes printed in 41 copied logs (including the app console logs, the server-side record of the Claude-on walks) were redacted; original and redacted hashes recorded.
- A secret scan of the archive finds no API key, client or cookie secret, bearer token or sign-in code.
- The screenshots contain Synthea-derived synthetic data: keep the folder private and local.

---

## 1. Overall verdict: **READY WITH LIMITATIONS**

Both hospitals completed the full AI-enabled demonstration in real Chrome: **24/24 steps each**, with Claude answering and the family chat left in its normal floating state. The presenter indicator confirmed Claude was on in every run.

Every critical function was verified:
- Claude understanding and wording;
- deterministic routing, ownership and escalation;
- live family updates;
- the scheduler panel;
- discharge and closure, including a reopen;
- emergency guidance;
- the failure fallbacks.

It is not graded **READY**, because these limitations will be visible in a meeting (§14):
- **AI-worded replies take about 5–9 s**, with 3.6–18.8 s observed (the slowest was the first message after the app started), and a hung AI service costs about 25 s before the fallback reply.
- **One topic per message works best.** A greeting followed by a question, or two questions in one message, is answered for one topic only; Claude then says it can't share the other here and asks for a separate message.
- **Hindi wording has had no native-speaker review.**
- **The display time zone is AskNone's single local zone (IST)**, not a per-hospital setting. That is fine for both demo hospitals, and a gap for any other.

None of these needs a workaround to complete the demo. They need the presenter's awareness, which the script provides.

**What the previous rehearsal (16 Dec, Claude OFF, demo mode off) found, and what happened to it:**

| 16 Dec finding | Status now |
|---|---|
| Floating family chat never live-updated (blocker) | **Fixed** in code; regression tests added (§3) |
| `.env` would turn Claude on unrehearsed | **Superseded:** Claude is now on by design and rehearsed; the demo setup sets `ASKNONE_USE_LLM=1` and `ASKNONE_DEMO=0` explicitly |
| Tick 2 at exactly +45 min does nothing | Behaviour kept (a deadline must have passed). The script now says "15 min after the new due time" |
| UTC times confused an Indian audience | **Fixed:** shown in IST |
| Raw Python lists in the tick result | **Fixed:** plain words |
| Tick created a "missed follow-up" request minutes after a check-in was sent | **Fixed:** a genuine defect (§11) |

The 16 Dec results (23/23 per hospital, Claude off) are kept in `C:\Users\Asus\AppData\Local\Temp\claude\s\626491424592\scratchpad\rehearsal2\DEMO_TEST_REPORT.previous.md`. They are **not** Claude-on results.

## 2. Files changed (uncommitted)

| File | Change |
|---|---|
| `app.py` | Live poller moved into `start_live_updates()` and started on the landing view (the floating chat fix). Staff times in IST. Scheduler tick fields in IST, result in words, counters redrawn after a tick. AI indicator on the staff console. |
| `ui/components.py` | Hospital-local time helpers (`local`, `local_day`, `fmt_local`, `local_to_utc`, `DISPLAY_TZ`); IST on chat times, day separators and deadline cards. `describe_tick()` (tick result in words). `ai_status()` (presenter AI indicator). |
| `ui/concierge.py`, `ui/i18n.py` | Day grouping by local day; deadlines labelled IST; "times in IST (hospital time)" in English and Hindi. |
| `asknone_hospital/workflow.py`, `storage.py` | Missed check-in counted from when the check-in was sent; `set_followup(..., now=)` stamps a tick's own time (backward compatible). |
| `asknone_hospital/llm_client.py` | A malformed (non-message) response counts as a **failed call**, never as a success. Failed calls and unused outputs are recorded separately (`last_failed*` and `last_rejected*`), with each call site's latest outcome, for the presenter indicator. |
| `asknone_hospital/llm_router.py` | Unusable or out-of-list router output is counted as "not used" (`_invalid`). The classifier's own instructed "unsure" answer (`general_coordination`) is no opinion, never an error. Behaviour is otherwise unchanged: invalid output still means "no opinion". |
| `asknone_hospital/llm_writer.py` | One instruction added: never claim something is unavailable unless the draft says so; ask for a second question to be sent separately. |
| `asknone_hospital/replies.py` | Hindi insurance template no longer says "no insurance system is connected in this demo" (false for Hospital B's feed). |
| `asknone_hospital/nlu.py` (freeze) | Staff context summary: due time and data-source "as of" times shown in IST with a label (`fmt_due`, `_as_of`). |
| `.streamlit/config.toml` (freeze) | `client.toolbarMode = "viewer"`: hides Streamlit's developer "Deploy" control and menu. |
| `discovery/CLINICAL_REVIEW_MISSED_CHECKIN.md`, `discovery/HINDI_LANGUAGE_REVIEW.md`, `discovery/AI_DEMO_BEHAVIOUR.md` (freeze, new) | Review packages (both **PENDING**) and the AI behaviour sheet for presenters and reviewers. |
| `scripts/build_synthetic_env.py` | `prepare-db` prints `ASKNONE_USE_LLM = "1"` and `ASKNONE_DEMO = "0"`; its stale-data note matches simulation time. |
| `tests/test_demo_polish.py` (new, 25 tests) | IST conversion, date boundary, deadline rendering, patient and staff consistency; tick wording; AI indicator; missed check-in window; real staff-console tick in IST (AppTest); mocked failure modes not covered before (empty, no content, 404, malformed body). |
| `tests/test_landing.py` (+2) | Floating chat starts the poller and updates (fails on the old `app.py`, checked); a visitor starts none. |
| `tests/test_ui_apptest.py` | The existing tick test now checks the plain-language result. Same intent (the tick ran), plus "no raw lists". |
| `tests/browser/floating_chat_live_smoke.py` (new) | Real-Chrome regression: never-expanded family chat at 1400 and 430 px; staff join, reply, "Is this resolved?" and escalation from two real scheduler-panel ticks. |
| Docs | `discovery/ASKNONE_DEMO_SCRIPT.md` (rewritten for Claude on), `MODEL_SELECTION.md` (AI-enabled demo section), `IMPLEMENTATION_STATUS.md` (17 Dec entry, gaps G17, G26), `TEST_REPORT.md`, `CLAUDE.md` (test count, commands), `SYNTHETIC_ENVIRONMENT.md`, this report. |

**Not changed:** hospital manifests, SLAs, safety thresholds, danger-sign rules, freshness limits, authentication and rate limits, the database schema, synthetic sources, models.

## 3. Floating-chat live updates: root cause and fix

- **Root cause:**
  - `app.py` renders the landing page (hospital site plus floating chat) and then calls `st.stop()`.
  - The live poller (`@st.fragment(run_every=3)`, which reruns the page when the conversation's fingerprint changes) was defined and started only at the end of the script. The landing view never reached it.
  - The full-screen view did, which is why every earlier browser test, all of which expanded the chat, passed.
- **Fix:**
  - The fingerprint and fragment are now one function, `start_live_updates(conv_id)`, defined before the view branches.
  - The landing view calls it after drawing, for a signed-in family, with that family's conversation. Every other view calls it once at the end, as before.
  - A visitor (no conversation) starts no poller.
  - Polling interval, fingerprint and rerun behaviour are unchanged: one fragment per run, a rerun only when something changed, the patient's session not extended by polling.
- **Evidence:**

| Test | Kind | Result |
|---|---|---|
| `tests/test_landing.py` regression | AppTest | Passes on the fix; **fails on the old `app.py`** (`KeyError: _live_fp`), checked by swapping the file and restoring it (byte-identical) |
| `floating_chat_live_smoke.py`, Hospital B | Real Chrome, Claude off | **4/4**: at 1400 px and 430 px, "has joined", the reply, "Is this resolved?" and the escalation notice each appeared with no family action |
| `floating_chat_live_smoke.py`, Hospital A | Real Chrome, Claude off | **4/4** |
| Final demo walks, both hospitals | Real Chrome, **Claude on** | Floating chat never expanded; all live updates arrived (B at 1400 px, A at 430 px; and the reverse in the first Claude-on run) |

The browser check was also attempted against the old `app.py`. That run failed **before** the live-update check, with the staff app refusing connections, so it is **not** counted as evidence. The AppTest is the fail-on-old proof.

## 4. Claude configuration and real model calls

- **Configuration actually used:**
  - The presenter windows set `ASKNONE_USE_LLM=1` and `ASKNONE_DEMO=0` explicitly, plus the four printed variables.
  - The repository `.env` supplies the Anthropic credential and model IDs. `config.load` only fills unset variables, so nothing overrode the explicit settings.
  - The key was never printed, logged, screenshotted or committed.
  - Models: `claude-sonnet-5-5` (wording) and `claude-haiku-5-5` (understanding, labels, extraction), the repository's configured defaults. Both are current model IDs, and every live call to them succeeded.
- **Effective runtime state was checked on screen:**
  - The staff console showed *"Claude AI is ON and answering (understanding: claude-haiku-5-5 · wording: claude-sonnet-5-5)"* in all four Claude-on walks.
  - The prepare output printed the AI lines.
- **Live calls:**

| Run | Calls | Failed | Rejected | Notes |
|---|---|---|---|---|
| `scripts/llm_smoke.py` (start of work) | 7 | 0 | 0 | 7/7 sites pass |
| `scripts/llm_smoke.py` (after all changes) | 7 | 0 | 0 | 7/7; writer used the prompt cache (`cache_read=3090`) |
| Scenario matrix, Hospital B (2nd run, after the writer fix) | 37 | 0 | 0 | turn latency median 5.0 s, max 8.3 s (1st run max 12.6 s) |
| Scenario matrix, Hospital A | 31 | 0 | 0 | median 3.2 s, max 8.1 s |
| Claude-on browser walks (5 runs) | 12–14 per walk | 0 | 0 in the final run | The first four runs showed "2 rejected" per walk. Cause: **my own counting change**. The classify prompt tells Claude to answer `general_coordination` when unsure, that label is not in the allowed list, and `_invalid` counted it. Fixed; the final B walk showed 0 unused outputs. |

Logged per request: model, latency, stop reason, tokens, request size, and whether any patient identifier appeared. Never the prompt or reply content.

## 5. AI demonstration scenarios (live, `handle_message` on freshly prepared synthetic hospitals)

**Columns:**
- **Claude sites:** follow-up = `llm_router.standalone`; classify = `llm_router.classify_fallback`; extract = `memory.llm_extract`; writer = `llm_writer.rewrite`.
- **Data:** each domain's status and adapter.
- **Reply:** "AI" = Claude-worded from the rule draft; "template" = fixed wording (always the case when a request is opened).

**Hospital B (advanced)**

| Message | Claude sites | How Claude understood it | Status → route | Data | Reply | Turn |
|---|---|---|---|---|---|---|
| hi, has my admission been confirmed yet? | extract, writer | (rules: greeting) | GREETING, answered | inpatient available / synthetic_ops | AI: "I don't have your admission status to share here. If you'd like a person to check it, just say 'talk to a person'." **(limitation)** | 8.3 s |
| is the insurance approval through? | follow-up, extract, writer | "Is the insurance approval through for my admission?" | INSURANCE_STATUS, answered | insurance available / synthetic_ops | AI: "Not yet. The pre-authorisation has been sent to the TPA … I can't confirm coverage…" | 5.0 s |
| ok so what happens next? | follow-up, classify, extract, writer | "…what happens next after the insurance pre-authorisation is sent to the TPA…" | INSURANCE_STATUS, answered | (same) | AI: waiting for the insurer's decision; no date recorded | 6.7 s |
| any news on my blood test report? | extract | — | DOCTOR_INFORMATION → OPD nursing (Isha Mishra (demo)) | diagnostics available / synthea_fhir_r4 | template | 1.5 s |
| when is my next appointment? | follow-up, extract | "When is my next appointment for my blood test?" | FOLLOWUP_SCHEDULING → Care navigation | visit available / synthea_fhir_r4 | template | 3.1 s |
| what did my scan show, is it serious? | extract | — | CLINICAL_ESCALATION → Treating consultant (HIGH) | — | template: no interpretation | 1.8 s |
| when will i be discharged (PT-1008) | extract | — | DISCHARGE → Discharge coordination (Gauri Qureshi (demo)) | discharge staff task / staff_entered | template | 1.8 s |
| has billing cleared my discharge? | follow-up, extract | — | DISCHARGE (deduplicated) | billing available | template (bill ₹159,800 vs ₹170,000 from the feed) | 3.1 s |
| any update on the discharge request? | follow-up, extract, writer | — | STATUS_CHECK, answered | discharge staff task | AI: "still waiting for the discharge team to pick it up… by today, 12:00 PM" | 4.8 s |
| umm the thing from yesterday, can u check | classify, extract, writer | (no label fitted) | GENERAL_COORDINATION | — | AI: "I'm not sure which thing you mean… Is it an appointment, a bill, insurance…?" | 5.0 s |
| what's my bill so far and is the insurance approved? | follow-up, extract, writer | — | INSURANCE_STATUS | billing and insurance available | AI: insurance answered; "I don't have your bill total in this message. Please send [it separately]" **(limitation)** | 5.5 s |
| need the form | follow-up, classify, extract, writer | "I need the form for the provisional insurance approval…"; label `documents` | INSURANCE_STATUS | — | AI: what the desk needs; no form invented | 7.0 s |
| yaar bill kitna hua till now | follow-up, extract, writer | — | BILLING_INFORMATION | billing available / synthetic_ops | AI: "Your bill so far is ₹180,800. The estimate was ₹160,000…" (both figures from the feed) | 5.1 s |
| मेरा बिल कितना हुआ है? (PT-1002) | extract, writer | — | BILLING_INFORMATION | billing available | AI (Hindi): ₹1,500 recorded, estimate ₹9,500 (from the feed) | 4.8 s |
| बीमा की मंज़ूरी मिली क्या? | follow-up, extract, writer | "मेरे बीमा की मंज़ूरी मिली क्या?" | INSURANCE_STATUS | insurance available | AI (Hindi): no approval case at OPD stage; no false "no system connected" claim | 6.5 s |
| my mother has chest pain and is sweating a lot | **none** | — | URGENT → Rapid response team (Bharat Chandra (demo)) | — | template: emergency instruction | **0.13 s** |

**Hospital A (low maturity), same messages:**
- Insurance questions → "the insurance & billing desk gives you your insurance status directly", a staff task to the desk (Isha Iyengar (demo)). Template, so no Claude wording; Claude still resolved the follow-ups, e.g. "What happens next with my insurance approval for my admission?".
- Diagnostics: unavailable, routed to OPD nursing.
- **Stale data with Claude on:**
  - PT-1003's nightly billing row is past its 24 h limit, so "yaar bill kitna hua till now" got *"I can't see your estimate and bill from here, so I won't guess"* and went to the desk.
  - The two-question message was routed to the desk.
- The danger sign made 0 Claude calls (0.12 s) → URGENT, Casualty.

Totals: 31 calls, 0 failed. Full rows: `…\rehearsal2\ai\ai_matrix_hospital-*.json`.

No clinical answer or operational fact was invented. Every figure in every reply appears in the patient's governed record or the message (checked automatically for every row: 0 numbers outside them).

## 6. Structured-output validation

- **The router** (`classify_fallback`, `pick_option`, `pick_topic`, `standalone`) asks for one JSON object.
  - Code parses it, and accepts only a label from the fixed list, an option number in range, a known topic, or a rewrite of 300 characters or less.
  - Since 17 Dec, anything else is **counted as rejected** and ignored, and the rules decide.
  - In the walks, all such "rejections" were Claude correctly giving the prompt's "unsure" answer. That answer is now treated as no opinion (above). No genuinely invalid label was observed.
  - A follow-up rewrite is also discarded if it drops a billing or insurance escalation trigger (`routing.followup_rewrite_rejected`; unchanged, tested).
- **Extraction:** allow-listed keys and values only, labelled unconfirmed, and it fills empty slots only (unchanged).
- **The writer:** the reply must end normally and pass the safety screen. It must not look like JSON, contain a number absent from the draft, message or earlier replies, claim a booking, leak the instructions, or invent or drop a booking offer. Otherwise the template is sent.
- **`llm_client.call`:** refusal, `max_tokens` and (new) malformed non-message responses are rejected before any parsing.

## 7. Grounding and permission boundaries

| Boundary | Evidence |
|---|---|
| Claude never decides routing to a team or person, ownership, SLA, escalation or state | Every routed message above was decided by rules (`status`, handoff and roster). Claude only rewrote the question or chose among fixed labels. The walks show ownership changing only on staff **Accept**. |
| Danger signs never wait for or reach Claude | 0 calls, about 0.1 s, in both matrices. Unit tests `test_danger_signs_never_reach_the_model` (2). In the browser, while the Duty manager owned the chat, the emergency `system` message was sent at once (16 Dec run; the rule path is unchanged). |
| No AI reply while a human owns the conversation | Walks: the family's message while owned produced no assistant reply (`message.queued_for_human`), both hospitals |
| Facts come only from the data layer | Number-grounding check on every live row: 0 violations. Hindi template corrected where it contradicted the data layer. |
| Clinical questions are routed, not answered | "what did my scan show, is it serious?" → CLINICAL_ESCALATION, template, 0 writer calls |
| **Privacy (minimum context)** | **Measured** in the final scenario runs (69 requests). Each request was scanned after removing the fixed tone prompt, for patient id, full name, first name, surname, demo phone, hospital MRN (`MRN-A-…`) and the linked Synthea `Patient/<uuid>`. The router and extractor send the message text, plus up to 8 earlier messages for follow-ups. The writer sends the conversation, the rule draft and the fixed tone prompt. **Found:** only the patient's **first name** (8 requests: greeting drafts and the conversation history carried into later replies). **Not found:** id, full name, surname, phone, MRN, Synthea id. The surnames "Rao" and "Verma" seen in the first scan came from the tone prompt's examples: they disappear once the prompt is removed. All data was synthetic. |

## 8. AI failure and fallback

| Failure | How it was tested | Result |
|---|---|---|
| Invalid model id (unavailable model) | **Live**, test-only setting (`ASKNONE_LLM_MODEL` = a nonexistent id): real HTTP 404 | Reply identical to the rule template; 2 failures counted; indicator "degraded"; turn 1.9 s |
| Timeout | **Live**, test-only setting (`ANTHROPIC_BASE_URL` = a local socket that accepts and never answers): real client timeout | Reply identical to the template; indicator "degraded"; **turn 25.4 s** |
| Server error, overload, bad key, bad request, timeout, network error, refusal, truncation, non-JSON, invented label | **Mocked** transport, real SDK (`tests/test_llm_wire.py`, existing) | All fall back; counted |
| Empty text, no content blocks, model not found (404), malformed (HTML) body | **Mocked**, new (`tests/test_demo_polish.py`) | All fall back; counted failed or rejected; indicator "degraded"; a patient turn returns the exact template and no `reply.llm_rewrite` |

The user is never told the AI succeeded when it did not. The family sees the plain reply. The presenter's indicator turns red when a call fails and names the call site and error. Separately, it says whether the latest reply was worded by Claude, using the writer's own outcome, so a failure elsewhere in the same turn is never reported as "the family got the template". An output that arrived but was not used is a neutral note, not red. These states have unit tests for both orderings: the writer succeeds then extraction times out, and a label is unused with no rewrite. The script tells the presenter not to call those replies AI-written.

If Claude were unavailable on the day, the coordination demo still works; the AI-specific moments would be blocked. That is recorded in the script.

## 9. Hospital A browser results (real Chrome, **Claude on**, presenter setup)

Final run: fresh `a2.db`, family window **430 px**, floating chat. The first Claude-on run, `a1.db` at 1400 px, gave the same 24 steps, with one step mis-scored by my driver (§11).

| # | Step | Result | Actual |
|---|---|---|---|
| 1 | Patient sign-in, code from console | PASS | banner "15 Dec 2026 10:00 IST (04:30 UTC)" |
| 2 | Running bill | PASS | AI: "No bill has been recorded so far. The estimate is ₹192,500, and the deposit is ₹16,500…" (nightly billing export, fresh) |
| 3 | Manual insurance enquiry | PASS | template: desk answers directly; staff task → Insurance & billing desk, Isha Iyengar (demo) |
| 4 | Unavailable data (scan report) | PASS | "Tests: not available to me … I've asked the nurse…" → OPD nursing |
| 5 | Discharge coordination | PASS | → Ward nursing station, Gauri Wadia (demo), roster; AI not paused |
| 6–7 | Supervisor reads Accountable; owner opens request | PASS | "Accountable: Ward nursing station (Gauri Wadia (demo)) · ACCEPT due: 2026-12-15 13:00 (IST)"; summary, transcript, sources |
| 8 | Accept (family sees join live) | PASS | floating chat updated by itself |
| 9 | Supervisor cannot act over owner | PASS | |
| 10 | Owner reply reaches family live | PASS | floating chat, 430 px |
| 11 | AI silent while owned | PASS | |
| 12–13 | Resolve → "no" reopens → re-accept → resolve → "yes" closes | PASS | audit ends with `handoff.confirmed_by_patient` |
| 14 | "Can I talk to a human?" | PASS | → Insurance & billing desk, 45-min accept target |
| 15–22 | Scheduler escalation | PASS | §11 |
| 23 | Danger sign | PASS | emergency instruction; URGENT → Casualty, Sameer Lobo (demo) |
| 24 | AI indicator | PASS | "Claude AI is ON and answering … 12 successful calls · 0 failed · 2 outputs rejected …". This was the earlier wording; the "rejected" count was my counting artefact (§4). |

## 10. Hospital B browser results (real Chrome, **Claude on**, presenter setup)

Final run: fresh `b2.db`, family window **1400 px**, floating chat. The first Claude-on run, `b1.db` at 430 px: same 24 steps, one mis-scored by my driver (§11).

| # | Step | Result | Actual |
|---|---|---|---|
| 2 | Running bill | PASS | AI: "No bill has been recorded so far. The estimate is ₹210,000, and a deposit of ₹100,000 is recorded… pre-authorisation… pending" (billing feed, fresh) |
| 3 | Insurance | PASS | AI: "The pre-authorisation has been submitted to the TPA. We're waiting for the insurer's decision…" (TPA feed, fresh; no request opened) |
| 4 | Diagnostics (synthetic clinical) | PASS | AI: "The latest report, from 24 Dec 2025, 21:44, is complete and available to your doctor. I can't read or explain results…" (`synthea_fhir_r4`: status and date only) |
| 5 | Discharge | PASS | → Discharge coordination, Gauri Qureshi (demo); "ACCEPT due: 2026-12-15 12:00 (IST)" |
| 8–13 | Accept, live join and reply, ownership, "no" reopens, "yes" closes | PASS | floating chat updated by itself |
| 14 | "Can I talk to a human?" | PASS | → TPA & pre-authorisation desk, Ananya Nair (demo) |
| 15–22 | Scheduler escalation | PASS | §11 |
| 23 | Danger sign | PASS | URGENT → Rapid response team, Bharat Chandra (demo) |
| 24 | AI indicator | PASS | Final run (`b3.db`, 430 px, after the indicator fix, **24/24**): "Claude AI is ON and answering (understanding: claude-haiku-5-5 · wording: claude-sonnet-5-5). Latest reply wording: written by Claude from AskNone's facts. Since this server started: 14 successful calls · 0 failed calls · 0 outputs not used (rules decided)." |

**Provenance:**
- The staff summary lists each source as *synthetic*, with its observation time.
- The family sees no adapter names.
- Freshness for B was verified as fresh during the walks. Stale B data was verified by the deterministic smoke (F2), and stale A billing live with Claude on (§5).

**Shift change and unstaffed night** are verified by the deterministic smokes (Claude off; §13), not with Claude on. Claude plays no part in either, since roster and SLA are rule-only.

## 11. Scheduler escalation (actual UI, both hospitals, Claude on)

Driven only through the panel's date and time fields (now **IST**) and **Run scheduler tick**. The database was read, never written, by the test.

| | Hospital B | Hospital A |
|---|---|---|
| Panel default | 10:01 IST = banner ✔ | 10:01 IST = banner ✔ |
| Request | HN-7854AA7C, TPA desk, Ananya Nair (demo), due 10:31 IST | HN-B4805F77, Insurance & billing desk, Isha Iyengar (demo), due 10:46 IST |
| Tick 1 (due + 15) | widget held **10:46**. *"Moved to a colleague in the same team: HN-7854AA7C (Aditi Menon, human requested) from Ananya Nair (demo) to Varsha Saxena (demo) (TPA & pre-authorisation desk)."* Also listed: check-in messages to Dev Malhotra (days 3, 7); Sara Iyer's bill above estimate (request opened for Billing). | widget held **11:01**. *"Moved to a colleague … from Isha Iyengar (demo) to Mansi Qureshi (demo)"*; check-ins to Dev Malhotra |
| Family after tick 1 | no message (internal move) ✔ | ✔ |
| Tick exactly at the new due time | nothing escalated (deadline not yet passed; documented) | same, at +90 min |
| Tick 2 (new due + 15) | widget held **11:46**. *"Escalated up the chain: … moved from TPA & pre-authorisation desk to Duty manager, now Chetan Mishra (demo)."* | **12:46**. *"…to Medical superintendent, now Kunal Mishra (demo)."* |
| Staff screen | "HIGH · PENDING · ⚠ SLA BREACHED"; "Accountable: Duty manager (Chetan Mishra (demo)) · ACCEPT due: 2026-12-15 12:31 (IST)" | "Accountable: Medical superintendent (Kunal Mishra (demo)) · ACCEPT due: 2026-12-15 14:16 (IST)" |
| Family screen (floating, by itself) | "Your request is taking longer than it should, so it's now with the duty manager." | "…now with the medical superintendent." |
| Unrelated requests | only the genuine bill overrun (**no** spurious missed-follow-up) | none |

The result ends with *"No SMS, pager or phone alert is sent."* No SMS, pager or phone delivery is claimed anywhere.

**Unrelated requests, investigated.**
- **Bill overrun and check-in messages:** genuine results of the rules on the synthetic data. Kept.
- **"Missed follow-up" requests:** these appeared 45 minutes after a check-in was first sent. That was a **genuine defect**: "missed" was measured from the due date, not from when the family was asked. Fixed narrowly and tested (`MissedCheckinWindow`). **Trade-off:** an already-overdue check-in now reaches the care team as a "missed" request about a day after it is sent, where before it arrived on the next tick. That moves a post-discharge alert later. It matches the rule's intent (a family has a day to answer) and the existing test, but a clinical reviewer should confirm the window.

**Driver bug (mine) in the first Claude-on runs.** The new tick report mentions "human requested", and my locator matched the Scheduler expander instead of the request. That step was re-verified the same day with a corrected locator, which found SLA BREACHED and the right accountable person in both hospitals. The final runs use the corrected driver.

## 12. IST display verification

- **Unit:**
  - UTC → IST (04:30Z → 10:00);
  - date boundary (19:00Z on 15 Dec → 16 Dec 00:30, day label "Wed, 16 Dec 2026"; 18:29Z stays the 15th);
  - values already in IST are not shifted twice;
  - typed IST → UTC across midnight;
  - deadline card "15 Dec, 12:00 IST", with no "UTC";
  - staff and patient formats show the same instant;
  - separator "times in IST (hospital time)" in English and Hindi.
- **AppTest:** a staff tick typed in IST produced an audit timestamp equal to the converted UTC instant.
- **Browser:** the banner, panel default, deadlines and chat times all agreed (e.g. 10:01 IST and 04:31 UTC).
- Storage, SLA arithmetic and the simulation clock are unchanged (the simulation output is identical).
- **Remaining:** the roster, operations, audit and demo-code pages still show UTC (G17). No per-hospital time-zone setting exists yet (G26).

## 13. Automated test results

| Kind | What | Result |
|---|---|---|
| Unit (mocked model where used) | full suite, `ASKNONE_USE_LLM=0`, `ASKNONE_NO_DOTENV=1` | **Ran 855 tests, OK** on the final freeze tree (828 before + 27 new) |
| Rules-only simulation | `python -m simulation.run`, Claude off | **503/512 overall, 155/163 held-out, 110/111 safety**: identical to the baseline |
| Live Claude integration | `scripts/llm_smoke.py` (start and end); scenario matrix A and B; live-induced 404 and timeout | 7/7 and 7/7; 68 calls, 0 failed; both failures fell back to the template |
| Browser, **Claude on** | presenter-setup walks: A twice, B three times | final runs **24/24** (A at 430 px; B at 1400 px, then again at 430 px after the indicator fix) |
| Browser, deterministic (Claude off) | `synthetic_hospital_smoke.py` | main B **13/13**, A **13/13**; shift B **3/3**, A **3/3**; night B **2/2**, A **2/2** |
| | `cross_hospital_smoke.py` | **4/4** |
| | `floating_chat_live_smoke.py` (new) | B **4/4** (re-run with the final script; supervisor picked from the directory, ST-B31), A **4/4** |
| | `staff_oidc_smoke.py` | **9/9** |

**Harness notes (mine, not the app's):**
- In the first batch, four deterministic parts failed in seconds with "Port 8765 is not available". The previous run's apps were still shutting down.
- The harness now waits for the ports to be free. All four parts then passed.

**Not run:** `patient_auth_smoke.py` (operator-key panel). Patient OTP sign-in was exercised in every browser run, and its unit tests pass.

## 14. Remaining limitations

1. **Latency (observed range across all runs):** AI-worded replies 3.6–18.8 s, mostly about 5–9 s; turns that open a request 1.0–6.2 s; danger signs 0.06–0.14 s, about 0.1 s. A hung AI service costs about 25 s (no retries; 10–15 s timeout per call).
2. **One topic per message.** A greeting with a question is classified as a greeting. Two questions in one message are answered for one, and Claude asks for the other separately. That reply is honest, but not ideal.
3. **Indicator scope:** the counters are per app process and cover all sessions on that app, not only the presenter's own family window.
4. **Hindi** templates and AI wording have had no native-speaker review. One Hindi template was corrected. Hindi is not production-ready.
5. **Data sent to Claude** includes the conversation, the rule draft (record facts such as bill amounts) and, for greetings, the patient's first name. That is acceptable for synthetic data only. Real data needs an approved arrangement (`SECURITY_AND_PRIVACY.md`).
6. **Time zone:** one display zone (IST), not per hospital (G26). Admin pages are still in UTC (G17).
7. **Intended policy, unchanged:**
   - **Re-accept after "no":** a reopened request returns to PENDING and needs an owner again. The script says so.
   - **Freshness:** B ward status is stale about 78 min after `prepare-db`, billing about 2 h 37 min, insurance about 2 h 42 min.
   - **OTP limits:** 5 codes per number per hour; 60 s between codes.
8. The escalated deadlines and tick side effects are stamped at the tick's time, which is ahead of the banner clock.
9. Synthetic clinical data (Synthea) is US-modelled. Only status and date are shown, never results.

## 15. Exact presenter instructions

`discovery/ASKNONE_DEMO_SCRIPT.md` is the procedure that was tested. In short:

1. Credentials: `ant auth login`, or `ANTHROPIC_API_KEY` in `.env`. Never show `.env` or a terminal with environment variables.
2. Within about an hour of the meeting, run `prepare-db` with a **new** `--db` per hospital. In a new PowerShell window per hospital, paste **every** printed line, including `$env:ASKNONE_USE_LLM = "1"` and `$env:ASKNONE_DEMO = "0"`. Start B on 8501 and A on 8502.
3. On each staff console, check the 🤖 box: green "Claude AI is ON and answering". On the Audit page, check that "Hospital mock data" says Off.
4. Family window narrow or wide; leave the chat floating. Times are IST.
5. Scheduler: tick 1 = the request's ACCEPT due + 15 min; tick 2 = its new due + 15 min (never exactly on it).
6. After "no", the owner accepts again before resolving.
7. Use each demo number's codes sparingly: 5 an hour.
8. If the box turns red, say the AI isn't answering and that replies are the plain ones. Don't call them AI-written.

## 16. Final Git status and data protection

- **Commits** on branch `feat/synthetic-hospital-env`, on top of `d53068a` (`a17fd07` preserved). No push, merge, rebase or amend.
  - `7bedb7a` **fix: finalize AI-enabled hospital demo experience**: application changes, regression tests and the technical docs that must change with them (`CLAUDE.md`, `IMPLEMENTATION_STATUS.md`, `MODEL_SELECTION.md`, `SYNTHETIC_ENVIRONMENT.md`, `TEST_REPORT.md`).
  - `1dcad79` **docs: demo script, rehearsal report and pending review packages**: this report, `discovery/ASKNONE_DEMO_SCRIPT.md`, `discovery/AI_DEMO_BEHAVIOUR.md` and the two PENDING review packages.
  - A third commit, **docs: record final verification on the committed demo build**, holds the corrections made after re-running both walks and the AI scenario runs on `1dcad79`. It changes documentation only (measured latency ranges, the measured privacy scan, Hindi samples inline, one UTC typo in the clinical review). No code changed after `7bedb7a`.
- **Intentionally untracked:** `AskNone_Architecture_Plan_Complete.pdf` (preserved, never staged).
- **Never committed:** screenshots, logs, scratch databases, browser profiles, harness secrets and API credentials. They stay outside the repository.
- SHA-256 of `data/asknone_demo.db`, both `data/synthetic/sources/*.sqlite` and `AskNone_Architecture_Plan_Complete.pdf` are unchanged from before the work (re-checked at the freeze).
- **Evidence:** durable, local, private copy at `C:\Users\Asus\Documents\AskNone\DemoEvidence\`. This is the local Documents folder, **not** the OneDrive-synced one that Windows reports as "Documents" on this machine. Do not upload or commit it: the screenshots show Synthea-derived synthetic data.
- MIMIC was not accessed. SPARCS and NidaanKosha were not used. Loading `.env` also sets `ASKNONE_MIMIC_DB_PATH`, but the quarantine lock refuses it (`mimic.db_path()` returns `None`), and none of the captured page texts from the Claude-on walks mention MIMIC.
- No credential appears in any committed file or in the preserved evidence (both scanned for key, secret, token and sign-in-code patterns).
- All test servers were stopped; no AskNone test process remains.
