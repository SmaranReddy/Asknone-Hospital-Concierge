# AskNone Intelligence: operational reports

Status: built and tested on 30 Dec 2026, in the multi-tenant backend (ADR-022) with synthetic data only. Not for production (`MULTI_TENANCY.md` §8). Decision: ADR-027.

| Read | For |
|---|---|
| `REPORT_METRIC_CATALOG.md` (generated) | Every metric: meaning, formula, sources, limits, and what is not available |
| `REPORT_PERMISSION_MATRIX.md` (generated) | Which role sees what |
| `DEMO_RUNBOOK.md` A3, A4 | Accounts and a five-minute demonstration |

## 1. What it is

Management and authorised employees look at operational figures, ask for them in words, build their own reports, save them and download them. It is one page of the staff dashboard (`/staff#/intelligence`):

| Part | Does |
|---|---|
| Overview | Key figures and charts for the role, with period and department |
| Ask | A question in words becomes a checked report, or a question back, or an honest "not available" |
| Build a report | Up to 6 figures that fit together, period, grouping, filters, comparison, chart |
| Saved and history | Saved questions to run again; earlier reports exactly as they were |

Hospital administrators see the overview in the administration screens too, with a link to the rest. AskNone platform administrators have their own page, **Usage**, without any figure from inside a hospital.

## 2. How a figure is made

```
question -> ask.py    -> specification      (rules first; a language model only if the rules find nothing)
builder  ------------->  specification
                         engine.validate    known metric? fits? permission? period?      refuses, never adjusts silently
                         engine.run         facts.py (fixed SQL, one hospital) -> metrics.py -> limited to the person -> figures
                         service.py         stored with its scope -> screen, records, PDF, Excel, CSV
```

| Module (`asknone_hospital/tenancy/intelligence/`) | Holds |
|---|---|
| `periods.py` | Days, weeks, months in the hospital's time zone; the comparable earlier period |
| `facts.py` | The only SQL. Replays each request from its audit events, because its row holds the present state only |
| `metrics.py` | The registry: one definition per figure, and what is not available |
| `engine.py` | `Access` (what a person may count), `validate`, `run` |
| `ask.py` | Words to specification, and figures to sentences |
| `export.py` | PDF, Excel and CSV from the stored result, without a new dependency |
| `service.py`, `../intelligence_api.py` | What a signed-in person can do; the HTTP routes |

Frontend: `web/assets/intelligence.js`, `charts.js`, `intelligence.css`. No library, no build.

- **SQL never comes from a request, a specification or a model.**
- **A report is a stored result.** Screen, records and files read the same one, so they cannot differ. It never changes; running it again makes a new one.
- **Nothing is calculated ahead or cached**, so there is nothing to invalidate and no cache key that could mix hospitals. Every report reads all requests of the hospital. That is fast for the demo; it was not measured with years of data (§6).

## 3. The language model

Optional and off by default, as everywhere (`llm_client.py`). The demo command runs without it.

| | It may | It gets | It may not |
|---|---|---|---|
| Understanding | Choose from the person's own metrics, periods, groupings, departments, categories, when the rules found nothing | The question. Never one with a record number, a phone number, or a word that is part of a patient's or employee's name here | Write SQL, choose the hospital, or name anything outside the lists. Its answer is checked like any other specification |
| Wording | Put finished figures into sentences | Finished figures and department names. Not the question. A report by employee or by doctor is never sent, so no names of people | Use a figure that is not in the report, name a cause, judge. Such a text is dropped and the calculated sentence is shown |

The screen says which it was: "Calculated" or "Wording by AI". Without the model, after a timeout or an unusable answer, everything works with the rules. Tested with recorded and hostile answers. **It was not run against the live Claude API.**

## 4. Permissions and isolation

The rules are in `REPORT_PERMISSION_MATRIX.md` §1. In short: the hospital comes from the session; limits apply before counting; row-level security repeats the hospital limit in the database; the records behind a figure need the permission for those records; a stored report opens only for the person who made it and only while they may still see all of it; opening, asking, exporting and refusals are in the audit log, without the wording of the question.

**Known limits of "aggregated":** somebody with hospital-wide figures and narrow filters can see that there is exactly one request of a kind. That tells nothing about whose it is. Billing is the exception with real suppression, because an amount is itself the private fact.

## 5. HTTP

Base `/api/v1/intelligence`. Staff session needed, answers are never cached.

| Method and path | Body or query | Answer |
|---|---|---|
| `GET /catalogue` | | Metrics, groupings, filters and values this person may use; what is not available; suggested questions |
| `GET /overview` | `range`, `department` | A stored report with several sections |
| `POST /ask` | `{question}` | `status`: `report`, `clarify` (with `choices`), `unavailable`, `no_access`, `refused`; `read_as`, `unused`, `answer`, `wording`, `report` |
| `POST /reports` | `{spec, title}` | 201 and the report |
| `GET /reports`, `GET` or `DELETE /reports/{id}` | `limit` | The own history |
| `GET /reports/{id}/file` | `format=pdf`, `xlsx` or `csv` | The file, made for this answer. No address stays behind |
| `GET /reports/{id}/records` | `metric`, `section`, `group`, `page` | The records behind a figure that the person may open; how many are withheld |
| `GET`, `POST /saved`, `PUT`, `DELETE /saved/{id}`, `POST /saved/{id}/run` | `{name, description, spec}` | Saved questions |

Platform administrators: `GET /api/v1/platform/usage`.

```json
{"metrics": ["new_requests"], "date_range": {"key": "last_30_days"}, "group_by": "department",
 "filters": {"category": ["Insurance"]}, "comparison": "previous", "visualization": "auto", "sort": "auto"}
```

422: the specification does not fit, with the reason in words. 403: not part of the person's permissions. 404: no such report, also for somebody else's.

**Tables** (migration 0005): `report_runs` (kind, owner, specification, scope, result, references of the records), `saved_reports`. The latest 200 reports and 5 overviews per person are kept.

## 6. Not built, and known limits

| | |
|---|---|
| Scheduled reports, sending by e-mail | Deferred. There is no e-mail service and no durable job queue; a report that leaves the system also needs a decision by the hospital |
| Sharing a saved report with somebody else | Deferred. Each person has their own |
| Time zone per hospital, working hours | India time for all; calendar time only |
| Employee filter in the builder | Only with hospital-wide workload permission. A department head can group by employee |
| Length of stay, occupancy, satisfaction, profit, claims and others | Not available: no reliable source (catalogue §4) |
| Integration health for the platform | Not collected centrally; the page says so |
| Large hospitals | Not measured. If it becomes slow: a table of finished daily figures per hospital, filled by the scheduled job |
| Older requests | Audit details from before this version lack two fields (who accepted, a changed deadline). They count as "Not recorded" or are left out and counted |

## 7. Changing something

- **A metric:** change `metrics.py`, raise `VERSION`, add the expected number to the fixture in `tests/test_intelligence_metrics.py` by hand, run `scripts/metric_catalog.py`.
- **A question that is misread:** add a rule in `ask.py` and the question to `tests/test_intelligence_ask.py`. Nothing learns from questions.

| Test | Covers |
|---|---|
| `test_intelligence_metrics.py` | Every definition against results calculated by hand |
| `test_intelligence_ask.py` | Reading questions, asking back, refusals, hostile and missing model answers |
| `test_intelligence_api.py` | Roles, limits, two hospitals, the database without the application's filter, exports, saved reports |
| `test_intelligence_migration.py`, `test_intelligence_docs.py` | Migration 0005 down and up; catalogue and matrix are up to date |
| `tests/browser/intelligence_smoke.py` | The page in Chromium, by role, at 1440, 820 and 390 px |
