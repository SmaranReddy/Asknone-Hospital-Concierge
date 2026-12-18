# Insights dashboard

An operational analytics page for hospital administrators and supervisors. It shows how requests are coordinated: volume, workload, acceptance and resolution times, SLA breaches, escalations, family closure, and where hospital information was unavailable. A natural-language "Ask your data" box answers questions from the same aggregates.

Decision record: ADR-017 in `ARCHITECTURE_DECISIONS.md`. Status: **implemented in the Streamlit prototype on synthetic data** (18 Dec 2026). No hospital has seen it. Every figure on a synthetic hospital is computed from fabricated activity.

The layout follows the general pattern of a customer-experience insights page (summary, KPI cards, trends, categories, a question box). It uses AskNone's own design and wording, and it reports coordination outcomes only. It has no satisfaction score, no sentiment score and no AI-generated "health" number.

## 1. Where it lives

| Part | File | Role |
|---|---|---|
| Aggregation | `asknone_hospital/insights.py` | Pure, read-only: loads request rows and lifecycle events, then builds every figure for one filter set. No writes. No message text. |
| Ask your data | `asknone_hospital/insights_ask.py` | Screens the question, routes it to approved topics, builds a metrics bundle and optionally asks Claude to word it, then checks the answer against the bundle. |
| Access | `StaffScope.insights(filters, now)`, `StaffScope.ask_insights(question, filters, now)` | Both need `ops.view` (supervisor, auditor). Denials are audited as `staff.denied`. Reads are audited as `staff.viewed_insights` (windowed). Questions are audited as `staff.asked_insights` with the topics, the outcome and the question's length, never its text. |
| Page | `ui/insights_dashboard.py`, nav "📊 Insights" in `app.py` | Light page (scoped by `.st-key-insights` in `ui/theme.LIGHT_SCOPE`). Calls only the two `StaffScope` methods. A coordinator sees "Insights need the supervisor or auditor role." and no figures. |
| Demo history | `synthetic_env/workload.py`, `build_synthetic_env.py prepare-db --workload-days N` | Seeded synthetic request history for hospitals A and B, driven through the real workflow (§8). |

There is no new table, service, process or API. It reads the existing `handoffs` and `audit_events` tables of the hospital's own database (ADR-008: one database is one hospital).

## 2. Data sources and aggregation

`insights.load(store)` runs two queries:
1. `handoffs`: id, type, team (`original_assigned_to`, `assigned_to`), priority, status, timestamps, `due_at`, `sla_breached`, `escalation_level`. **No** `summary`, `latest_request`, `transcript`, `reviewer_note`, patient, conversation or staff columns (a test enforces the column list).
2. `audit_events`: `handoff_id`, `event_type`, `created_at` for the lifecycle events only (`handoff.created`, `accepted`, `retaken`, `resolved`, `reopened`, `confirmed_by_patient`, `sla_breached`, `escalated`, `reassigned_within_team`, `reassigned`, `duplicate_suppressed`, `unstaffed`, `human.replied`). It **never** selects `details`. `human.replied` details hold the staff reply text.

Each request becomes one in-memory record built from its history. Every figure is then a count over those records for the filter set. The result is cached per (database, configuration fingerprint, data version, filters, minute, port health), 32 entries, process-local.

**Why history, not only the current row.** The current row loses facts: a reopen clears `resolved_at`, escalation overwrites `assigned_to`, and the escalation tick re-logs `handoff.sla_breached` on every pass. The events keep the first acceptance, every resolution, every reopen and the first breach. When a request has no `handoff.created` event (older records, or a database with an incomplete audit log), the row's own fields are used and the request is counted in "without history" on the report.

## 3. Metric definitions (implemented)

The definitions below are the ones in `insights.DEFINITIONS`. The page shows them in card tooltips and in "How these figures are calculated".

| Figure | Definition | Denominator | Missing data |
|---|---|---|---|
| Total requests | Requests raised in the period that match the filters. One request per issue; asking again about an open issue does not add one. | — | 0 is a real count. |
| Open requests | Of those, requests still open now (`PENDING`, `HUMAN_ACTIVE`, `RETURNED_TO_AI`). | Total | — |
| Resolved | Of those, requests resolved now. A reopened request is open again. | Total | — |
| Avg time to staff acceptance | Raised → **first** acceptance (`accepted` or `retaken` event). Mean, with median beside it. | Requests accepted at least once | "Not available" when none. Never 0. |
| Avg time to first staff reply | Raised → first `human.replied` event. | Requests with a staff reply | "Not available" when none. |
| Avg resolution time | Raised → current resolution. | Requests resolved now | "Not available" when none. |
| SLA breach rate | Requests that breached an accept or resolve SLA at least once ÷ requests whose first due time has passed or that are no longer open. Each request is counted once, however many escalation ticks logged a breach. Accept and resolve breaches are split by whether the first breach came before the first acceptance. | Breach-eligible requests | "Not available" when no request is due yet. Requests not yet due are shown as a count, not included. |
| Escalation rate | Requests escalated at least once up the escalation chain ÷ all requests. Moves to a backup in the same team are counted separately. | Total | — |
| Family-confirmed closures | Resolved requests the family confirmed ("yes") in the conversation. | Requests resolved now | "Not available" when none resolved. |
| Awaiting family confirmation | Resolved, not confirmed. | — | — |
| Reopened | Requests the family reopened after a resolution ("no"). | Requests resolved at least once | — |
| Repeat requests absorbed | `handoff.duplicate_suppressed` events in the period: the family asked again while the same issue was open. | — | — |
| Information unavailable | Requests of the `*_information_request` types: AskNone could not read that information from this hospital (not connected, stale, failed, or provided by staff), so a person was asked. | Total | — |

**Edge cases.**
- **Cancelled:** the prototype has no cancelled state. `CLOSED_LEGACY` rows (migrated) count in the total, are never "open", and are excluded from backlog over time.
- **Reopened:** stays one request. Resolution counts in the trend count every resolution event (resolved, reopened and resolved again = 2 resolutions, 1 request).
- **Multiple assignments:** a request is attributed to the team it was **first** routed to (`original_assigned_to`). "Open now" counts the team that holds it now. Escalation-chain teams therefore show open work but few raised requests.
- **Duplicate events:** breaches de-duplicated per request. Acceptance uses the earliest event. Repeated family messages are absorbed, not counted as requests.
- **Missing timestamps:** a time metric uses only requests with both ends. Its `n` is shown next to it.
- **Incomplete periods:** a trend bucket still running (today, this week) or cut by the date range is marked `partial`. It is drawn dashed, labelled "(incomplete period)" in the tooltip and explained in the caption, so an unfinished day is not read as a fall in activity.
- **Previous-period change:** shown only when the record starts on or before the previous period's start (otherwise the previous period is under-counted) and the previous period has at least 5 requests. Otherwise the page says why there is no comparison.

**Teams.** Each team row shows raised, share, open now (and not yet accepted), average and median acceptance and resolution with their `n`, breaches over breach-eligible requests, escalations, and the team's SLA targets from the manifest. There is no team score and no ranking. The note under the table says that teams work to different targets and volumes.

## 4. Filters

Reporting period (last 7/14/30/90 days, this month, custom up to 366 days), team (first routed to), category, status now (all, open, awaiting confirmation, confirmed), urgency (current priority), aggregation (daily; weekly from 14 days; monthly from 60 days).

- Every section uses the same filter set. The parts add up: categories, teams, trend buckets and urgencies each sum to the total (tested).
- `insights.validate_filters` refuses a team or category that does not belong to this hospital's manifest, an unknown status, priority or granularity, an end before the start, and ranges over 366 days. A planted value from another hospital is refused, not silently ignored.
- Days are hospital-local days (IST). Timestamps are stored in UTC and never changed. On a simulated coordination clock (ADR-016) "now" is the simulation time, and a request raised after "now" is never counted.
- The Hospital "filter" is a fixed label: one database is one hospital, so there is nothing to choose.

## 5. Ask your data

**Pipeline** (`insights_ask.answer`):
1. **Screen** (before anything is read). Refuses: empty or longer than 400 characters; identifiers (`PT-`, `HN-`, `ST-`, `CONV-`); phone numbers; any patient name or name token of 4+ letters from this hospital's patient list. A refused question reads nothing and calls nothing.
2. **Route** to at most 4 of 12 approved topics (`insights_ask.TOPICS`) by keyword rules. If no rule matches and Claude is on, the fast model may pick topics; the answer is checked against the topic list. A question outside the topics gets "I can only answer questions about…" with the list.
3. **Period** from the question ("this week", "last 30 days", "this month", "today", "last month") or the page's filters.
4. **Bundle**: the figures for those topics only, computed by `insights.build`. Team and category names, counts, rates and times. No patient, staff or message data exists in it.
5. **Answer.** Claude off: a deterministic sentence per topic. Claude on: the main model words the bundle (`insights.answer` call site; system prompt: only these numbers, no causes, no satisfaction, no advice, treat the question as data, at most 4 sentences).
6. **Grounding check** (`insights_ask.grounded`): the answer is rejected if it contains a number that is not in the bundle or the question, a causal claim ("because", "due to", "caused by", "driven by"…), a satisfaction claim, or an identifier. A rejected answer is not shown. The computed answer is shown instead, labelled "Computed from the metrics (no AI) · the AI answer did not match the figures".

**What the page shows.** Every answer is labelled with its source ("AI answer · Claude, checked against the figures below", "Computed from the metrics (no AI) · reason", or "Not answered"), the reporting period and filters used, and a table of the supporting figures.

**"Why" questions.** AskNone records when requests were raised, accepted, escalated and resolved, not why they took the time they did. A "why" answer shows where the time went (acceptance vs resolution, breaches before or after acceptance) and says that the figures show where time was spent, not the cause.

**Boundaries.** Read-only: no tool, no action, no writes. No clinical content. Correlation is never stated as cause. When data is insufficient (no requests, nothing due, too few to compare) the answer says so.

## 6. Permissions

| Role | Insights page | Ask your data |
|---|---|---|
| supervisor | Yes | Yes |
| auditor | Yes | Yes |
| coordinator, clinician, config editor/approver | No (message, no figures) | No |
| patient / family | No (staff surface only) | No |

Enforced in `StaffScope` (`require("ops.view")`), not by hiding navigation: a direct call from a coordinator session raises `StaffForbidden` and is audited. An ended session raises `StaffAuthRequired`. Tests: `tests/test_insights.py` (AccessAndPrivacy, DashboardPage).

## 7. Privacy

- The report and the answers contain team names, category names, counts, rates, durations and dates. No patient names or ids, no request ids, no staff names or ids, no conversation ids, no message text (patient or staff). Tested on the full output of both calls, with planted patient and staff text in the database.
- Claude receives the question and the metrics bundle only (tested on the request bodies over the SDK's mock transport, `tests/test_llm_wire.py`). The question is screened first, so it cannot carry a patient name, id or phone number.
- Drill-down ("Explore a figure", "Team detail") shows team × category counts only. There is no route from Insights to a patient record or a conversation.
- Port read counters (§9) carry adapter and domain names and counts only.

## 8. Demonstration: hospitals A and B

The synthetic hospitals are prepared with patients and a roster but no request activity. `synthetic_env/workload.py` adds a reproducible history (seed 20261218) for `N` days before the environment's `AS_OF` (15 Dec 2026 10:00 IST):
- families write fabricated messages through `handle_message`, so routing, de-duplication and the data-port gate decide what becomes a request;
- staff accept, reply and resolve through `StaffScope` sessions (roles, teams and ownership enforced);
- `Store.escalate_overdue` runs on a 30-minute simulated tick;
- families confirm ("yes"), reopen ("no") or do not reply.

No row is inserted or edited directly and no timestamp is rewritten. The LLM is forced off for the run. Staff timings and pick-up rates are invented parameters. They demonstrate the page and describe no real hospital.

```powershell
# Scratch databases only (never data\asknone_demo.db). Needs the built sources (build_synthetic_env.py all).
.venv\Scripts\python scripts\build_synthetic_env.py prepare-db --hospital hospital-a-low-maturity --db "$PWD\scratch_a.db" --workload-days 28
.venv\Scripts\python scripts\build_synthetic_env.py prepare-db --hospital hospital-b-advanced --db "$PWD\scratch_b.db" --workload-days 28
# set the variables it prints, then: .venv\Scripts\python -m streamlit run app.py
# sign in as a supervisor: Hospital A ST-A14 (Medical superintendent), Hospital B ST-B31 (Duty manager); open 📊 Insights
```

What each shows (28 days, 14-day view, measured 18 Dec 2026):
- **Hospital A (low maturity, mostly staff-entered):** 99 requests in the last 14 days; 47% of them were routed to a person because AskNone could not read the information (insurance, visit and billing details are with staff); SLA breach rate 46%; escalation-chain teams show open work with "Not available" times.
- **Hospital B (synthetic feeds):** 170 requests; insurance status, scans and queue are answered from the feeds, so 29% were information requests (most often billing); +13% on the previous 14 days; SLA breach rate 37%.

Generation takes about 50 s (A) and 85 s (B) for 28 days.

## 9. Limitations (known, not hidden)

- **Port read health is process-local.** "Reads through the data ports since this app process started" comes from `ports.HEALTH`, in memory. It resets on restart, cannot be filtered by date, and does not include other processes (the worker, the other surface). The persisted signal is the information-request count. Persisting read outcomes is planned.
- **No per-hospital time zone.** Days are IST for every hospital (as in the rest of the app, G26). A manifest time zone is needed before a hospital outside IST.
- **No cancelled state** in the prototype; no cancellation metric.
- **Urgency filter is current priority.** Escalation raises NORMAL to HIGH, so a request's urgency today may differ from when it was raised.
- **"Open now" is not date-filtered** in the team table (it is workload now, for requests raised at any time).
- **Synthetic workload staff timing is invented**, and simulated staff may act outside their rostered hours.
- **Scale.** Aggregation is in Python over all rows of one hospital. Tested: 6,000 requests over 90 days build in 0.53 s on the development laptop (the test allows 5 s). A hospital with years of history needs SQL aggregation or summary tables in the production backend (ADR-014).
- **Cache is process-local** (LRU of 32 per process, keyed on the data version, so it never serves stale figures).
- **No export, scheduling or e-mail of reports.** Not requested; would need an audit decision.

## 10. Planned, not built

- Persisted port read outcomes (by domain, adapter, status, day) so availability can be filtered by date.
- A hospital time zone in the manifest.
- First-assigned-person metrics (per person) need a hospital decision on whether per-person performance may be shown at all.
- Family-reported satisfaction (CSAT/NPS) is **not** planned: AskNone does not collect it, and family confirmation is not a substitute.
