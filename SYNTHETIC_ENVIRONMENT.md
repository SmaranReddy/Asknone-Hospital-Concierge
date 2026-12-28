# Synthetic hospital environment

A reproducible, **synthetic** stand-in for hospital systems. It exercises AskNone's six data ports, patient and staff
interfaces, rostered assignment, SLAs and escalation across two fictional hospitals with different digital maturity, on the
**same coordination core**. Decision record: ADR-015. Governance: `DATASET_GOVERNANCE.md`. Inventory: `DATASETS.md`.

> This environment tests software behaviour against invented data. It does **not** validate real hospital workflows,
> clinical content or any hospital's policy. That still requires hospital staff and a design partner.

> The two hospitals of the patient-management demo (MAA ENT, Sunrise ENT) are separate, small, hand-written fixtures: `config/hospitals/README.md`.

## 1. Architecture

```
 Synthea v4.0.0 (Java, pinned jar + seed + TZ)          synthetic_env/operational.py (seeded)
        |  FHIR R4 bundles (+ CSV)                       |  staff, roster, TPA / billing (INR) / ADT facts,
        v                                                |  generated FHIR Appointments + pending reports
 synthetic_env/fhir_import.py  -- age-matched link --+   |
        |                                            v   v
        +-------------------------> synthetic_env/build.py -----> data/synthetic/sources/<hospital>.sqlite  (read-only source)
                                                                      |
          DATASET TOOLING (never imported by the app)                 |  ASKNONE_SYNTHETIC_SOURCE_DB
 ---------------------------------------------------------------------|-----------------------------------------------
          APPLICATION                                                 v
   config/hospitals/<id>/manifest.json --> ports.governed_view --> adapter per domain:
                                                                    synthetic_ops    (ports/synthetic_source.py)
                                                                    synthea_fhir_r4  (ports/fhir_r4_mapping.py)
                                                                    staff_entered / unavailable (unchanged)
                                         --> agent / PatientScope / StaffScope / roster / SLA (unchanged core)
```

- **Separation:** `synthetic_env/` generates data. `asknone_hospital/` never imports it (test). The contract between them is the source schema documented in `asknone_hospital/ports/synthetic_source.py`.
- **No rewrite:** the coordination engine, the handoff state machine and the existing three adapters are unchanged. The smallest core changes were:
  1. `read_domain` passes the hospital id to adapters that declare `tenant_aware`, so a source built for another hospital is refused. Other adapters keep the original `read(domain, record)` call.
  2. `hospital_config` has `SYNTHETIC_ADAPTERS`, which production refuses, and `ADAPTER_DOMAINS` (the FHIR adapter cannot be named for billing, for example).
  3. Conformance judges each domain by what its port reports, on the conformance clock, not by adapter name.
  4. **A defect found by this environment and fixed:** a value observed in the *future* of the current time counted as fresh, so a clock-skewed feed would never go stale. With a freshness limit, an observation more than 5 minutes ahead is now `stale` (`ports.FUTURE_SKEW`).
- **Domain model:** no port field was added. `DOMAIN_FIELDS` is unchanged. Proposals that would need one are in §7.

## 2. The two hospitals (same core, different manifests)

| Domain | Hospital A, low maturity | Hospital B, advanced |
|---|---|---|
| insurance | `staff_entered` (manual TPA desk) | `synthetic_ops`: TPA desk export, 4 h freshness |
| billing | `synthetic_ops`: **nightly** billing export, 24 h freshness | `synthetic_ops`: billing system, 4 h freshness |
| visit | `staff_entered` | `synthea_fhir_r4` (Appointment, else Encounter) |
| diagnostics | `unavailable` | `synthea_fhir_r4` (LAB/RAD DiagnosticReport status) |
| inpatient | `staff_entered` | `synthetic_ops`: ADT export, 2 h freshness |
| discharge | `staff_entered` (manual) | `staff_entered` (still manual) |
| Teams | 8 combined desks; nights covered only by casualty, ward and duty doctor | 14 teams; ward, consultants, rapid response and duty manager 24×7 (three shifts) |
| SLAs | Non-urgent × 1.5; safety-critical unchanged (≤ 15 min floor) | As the demo |
| Escalation | Medical superintendent → Hospital administrator (90 min) | Duty manager → COO (45 min) |

Both manifests are generated from the demo manifest's routing table by `synthetic_env/manifests.py`. A test proves the committed files equal the generator. Both are `approval: demo`. Production refuses them: not approved, and synthetic adapters.

**Hosted demo (ADR-021):** `hospital-cloud-demo` uses the same Synthea dataset and tools, but its 20 patients **are** the Synthea people (`cohort.json`), with a reduced copy of their histories (`curate.py`, `clinical_labels.json`). It is separate from A and B. See `DEMO_DATA_PROVENANCE.md` and `DEPLOYMENT.md`.

## 3. Data mapping (explicit and tested)

**Synthea FHIR R4 → port fields** (`fhir_r4_mapping.MAPPING_TABLE`):

| Port field | FHIR source | Rule |
|---|---|---|
| visit.visit_date | `Appointment.start` or `Encounter.period.start` | An active Appointment (booked, arrived, checked-in) wins. Otherwise the most recent Encounter. |
| visit.appointment_status | `Appointment.status`, or `Encounter.class` + `status` | Plain text. A finished Encounter is "No upcoming appointment on record. Last recorded …", never today's visit. An in-progress one is "Recorded as a current … since …". |
| diagnostics.diagnostics_note | `DiagnosticReport` with category LAB or RAD: `status` + date | **Status and date only.** Never the name, code, conclusion or any Observation value. Note-type reports (LOINC 34117-2/51847-2) are ignored. |

**Deliberately not mapped** (`fhir_r4_mapping.NOT_MAPPED`):

| Resource | Reason |
|---|---|
| Observation values | Interpretation is clinical. Used only to validate units and values. |
| Condition | A diagnosis never implies a workflow. |
| MedicationRequest | Clinical content. |
| Procedure | History, not schedules. |
| Claim, ExplanationOfBenefit | USD, US adjudication. Never INR. |
| Coverage / payer | A payer category is not an approval status. |
| Practitioner | Not a port field. |

**Operational facts** (`synthetic_ops`) are type- and unit-checked on every read (`synthetic_source.FIELD_RULES`):
- money is an integer in **INR** only;
- `delay_minutes` is in minutes, 0–1440;
- text is non-empty and at most 600 characters;
- lists hold text.

Insurance is an Indian cashless **workflow status** from the TPA desk, never a payer category. It never carries an amount.

**Identity link:** each of the eight AskNone demo patients is paired with one Synthea patient whose age at 15 Dec 2026 is within ±3 years. The pairing is deterministic and recorded with its basis in `patient_links`, and validated. It is not record linkage: all of it is synthetic. Hospital A uses synthetic MRNs.

**Provenance of FHIR facts** (16 Dec 2026): a fact's source is `synthea_fhir_r4:<origin>:<Resource>/<id>`, where origin is `synthea` (Synthea output) or `asknone_ops` (AskNone's generator). Before, both read as `synthea_fhir_r4:…`, so a generated appointment could be taken for Synthea output. Test: `test_fhir_fact_provenance_names_the_resource_origin`.

**What is actually Synthea-backed** (measured on the built sources, 16 Dec 2026, through `governed_view` and the adapters):

| | Hospital A | Hospital B |
|---|---|---|
| Patient identity (name, age, language, stage, family contact, demo phone) | AskNone seed (`seed.py`); only the hospital label changes | AskNone seed; only the hospital label changes |
| Synthea resources in the source | **none** (0 FHIR resources) | 839 Encounters and 1,408 DiagnosticReports (Synthea), plus 4 Appointments, 2 Encounters and 1 DiagnosticReport generated by AskNone |
| Link | synthetic MRN (`MRN-A-0000n`) | age-matched Synthea `Patient/<uuid>` |
| visit | `staff_entered` | Synthea Encounter for PT-1001 and PT-1005; AskNone-generated Appointment/Encounter for the other six |
| diagnostics | `unavailable` | Synthea DiagnosticReport for 7 of 8 (PT-1002: an AskNone-generated pending report) |
| insurance, billing, inpatient | billing only, AskNone generator | AskNone generator (TPA, billing in INR, ADT) |

The pairing uses age only. The seed has no sex field, so sex consistency between a demo patient and the paired Synthea patient is **not** checked. Synthea demographics (name, sex, address) are never read or shown. Only status and dates reach a patient screen.

## 4. Fail-closed behaviour (each one a test)

| Situation | Result |
|---|---|
| No source configured, file missing, unreadable, wrong schema, not marked synthetic, or built for another hospital | `unavailable` |
| Patient not linked | `unavailable` ("cannot see") |
| Patient linked but nothing recorded | `available` with no facts ("not recorded") |
| Feed down | `unavailable` |
| Malformed value: bad JSON, wrong type, wrong or absent unit, out of range, a field outside its domain, no source or observation time | the whole domain `unavailable` |
| Two different values for one field | the whole domain `unavailable` |
| Identical duplicate rows | collapsed to one fact |
| A FHIR record of another patient in this patient's feed | the domain `unavailable` |
| Older than the domain's freshness limit, or more than 5 minutes in the future | `stale`: stated as not available and routed |

The result's `observed_at` is that of the oldest fact. A real feed therefore resends a whole domain (`SourceWriter.sync_domain`); a partial update reads as stale.

## 5. Scenarios (`synthetic_env/scenarios.py`)

All of them use the real interfaces: `handle_message`, `StaffScope`, `Store.escalate_overdue`, the ports and `PatientScope`. They run on a fixed clock from 15 Dec 2026 10:00 IST, each on a fresh scratch database and a private copy of the source.

| Scenario | What it proves |
|---|---|
| B: admission → discharge (PT-1001) | Insurance comes from the TPA feed, and a feed update shows on the next turn. A simulated ADT admission gives the bed from ADT and the running bill in INR, all with synthetic provenance. The discharge request goes to the rostered on-duty discharge coordinator. Creating it does not pause the AI. Another team cannot accept it. Accepting hands the conversation over. Danger signs still get the emergency message while a human owns the chat. Then reply, resolve, the family's "yes", RESOLVED, and the full audit trail. |
| B: shift transition | A missed accept that crosses the 15:00 ward shift change goes to the incoming shift's nurse, not the one who left. |
| B: feed down and recovery | An outage is stated, not guessed, and routed to Billing. After recovery the bill is answered again. |
| B: isolation and bad records | Patients see different facts. An unlinked patient gets nothing. A foreign-hospital source is refused. A planted cross-patient FHIR record fails closed. Conflicting duplicates are refused, and so is a USD amount in an INR field. |
| A: manual insurance, missed accept, reopen (PT-1006) | A staff task goes to the desk's on-duty primary. A missed accept goes to the backup, then to the medical superintendent. The SLA breach is recorded. Accept, resolve, the family says "no" (reopened), resolved again, "yes" closes it. |
| A: unavailable and stale | Diagnostics is unavailable: stated and routed to OPD nursing. A 2-day-old billing row is stale under the 24 h limit, so it is not shown and is routed. A fresh row is answered. |
| A: night, unstaffed | At 23:30 the front office is uncovered: no person is invented, and `handoff.unstaffed` is audited. Danger signs open an URGENT casualty request, and casualty is rostered at night. |

## 6. How to run it

Prerequisites: the repository `.venv` (Python 3.13). **Java 17+** is needed for `fetch` and `generate` only. Network access is needed once, to download the pinned jar (about 200 MB, checksum-verified).

```powershell
# everything: fetch jar, run Synthea (twice, to report drift), build both sources, validate, run scenarios
.venv\Scripts\python scripts\build_synthetic_env.py all

# individual steps
.venv\Scripts\python scripts\build_synthetic_env.py fetch
.venv\Scripts\python scripts\build_synthetic_env.py generate --compare
.venv\Scripts\python scripts\build_synthetic_env.py build
.venv\Scripts\python scripts\build_synthetic_env.py validate        # writes data\synthetic\validation_report.json (counts only)
.venv\Scripts\python scripts\build_synthetic_env.py scenarios
.venv\Scripts\python scripts\build_synthetic_env.py manifests       # regenerate the committed manifests + staff directories

# open the app on a synthetic hospital (scratch DB; never data\asknone_demo.db)
.venv\Scripts\python scripts\build_synthetic_env.py prepare-db --hospital hospital-b-advanced --db "$PWD\scratch_b.db"
#   then set every variable it prints (ASKNONE_DB_PATH, ASKNONE_HOSPITAL_CONFIG, ASKNONE_SYNTHETIC_SOURCE_DB, ASKNONE_SIMULATED_TIME,
#   ASKNONE_USE_LLM=1 for Claude on, ASKNONE_DEMO=0 for no invented answers; the demo setup is discovery/ASKNONE_DEMO_SCRIPT.md)
.venv\Scripts\python -m streamlit run app.py

# tests (no Java, no network): hand-written Synthea-shaped fixture
.venv\Scripts\python -m unittest tests.test_synthetic_env tests.test_synthetic_env_ui -v
```

- Demo sign-in works as usual (+1 202 555 0101 … 0108 → PT-1001 … PT-1008). Staff sign in with the hospital's "(demo)" directory accounts (`config/hospitals/<id>/staff_directory.json`); the code goes to the server console.
- **Clock (ADR-016):** the source's facts are stamped around 15 Dec 2026 10:00 IST, and its roster covers 14–17 Dec 2026. `prepare-db` therefore puts the scratch database on **simulation time** by default. The simulation starts at `AS_OF` (or `--sim-start`) and advances at the real rate. It prints `ASKNONE_SIMULATED_TIME`: set the same value for every process on that database. Every page then shows a "SIMULATION TIME" banner.
  - Freshness, SLAs, the roster and escalation are judged on that clock. Nothing is re-stamped, so a fact still goes stale when simulation time passes its limit.
  - With `--clock real`, the snapshot goes stale (and the roster lapses) as real time passes. That is the correct real-time behaviour.
  - Production refuses a simulation clock. A database keeps the timeline it was written on.
- **Browser checks (real Chrome):** `tests/browser/oidc_server.py --hospital <id>` prepares the hospital, serves a private source copy and binds its "(demo)" directory to the localhost test provider. `tests/browser/synthetic_hospital_smoke.py <id> … main|shift|night` drives the journeys. `tests/browser/cross_hospital_smoke.py` checks tenant, source and clock isolation. Keep screenshots outside the repository: they show Synthea-derived data.

### Request history for the Insights dashboard (ADR-017)

The prepared hospitals have patients and a roster but no request activity. `--workload-days N` (1–120, default 0) adds a seeded synthetic history (`synthetic_env/workload.py`, seed 20261218) for the N days before `AS_OF`, through the real workflow: families write through `handle_message`, staff act through `StaffScope`, escalation runs through `Store.escalate_overdue` on a 30-minute tick, families confirm or reopen. Nothing is inserted or re-stamped, the LLM is forced off, and staff timings are invented. It also adds roster shifts for those days (source `synthetic_workload_roster`). It is opt-in, so the scenarios, validators and existing databases are unchanged.

```powershell
.venv\Scripts\python scripts\build_synthetic_env.py prepare-db --hospital hospital-b-advanced --db "$PWD\scratch_b.db" --workload-days 28
```

28 days on 18 Dec 2026: Hospital A 237 messages, 223 requests (48 s); Hospital B 401 messages, 330 requests (84 s). See `INSIGHTS_DASHBOARD.md` §8.

## 7. Limitations and proposals

- **Port fields are narrow.** `inpatient` has no admission date, and `discharge` has no expected time or summary status. Hospital B states the admission through the visit domain ("Recorded as a current inpatient stay since …"). Smallest backward-compatible proposal (not implemented):
  - optional facts `inpatient.admitted_at` and `discharge.expected_at`, both ISO time, `FIELD_RULES` kind `time`;
  - new keys only, so existing adapters and manifests are unaffected;
  - each needs reply templates and a Hindi review first.
- **One adapter per domain.** Hospital B's OPD queue (`queue_note`, `delay_minutes`) cannot come from the queue system while visit comes from FHIR. Proposal: per-field adapter overrides in the manifest. Deferred until a real hospital needs it.
- **Freshness of historical FHIR.** Visit and diagnostics in B have no freshness limit, because they are dated historical records and the text states the date. Appointments carry `meta.lastUpdated`. Synthea resources have none.
- **Past appointments (found 16 Dec 2026, not fixed).** `fhir_r4_mapping.map_visit` has no clock. An Appointment whose status is still `booked` or `arrived` is described as such even after its start has passed, with its date. On simulation time this cannot happen within the roster window. On the real clock it can. A real `fhir_r4` adapter needs a hospital rule for this case (for example a freshness limit on visit, or "a booked appointment in the past is not current"). That rule is the hospital's to decide, not ours to invent.
- **Seed patients.** The core always seeds PT-1001…1008. `environment.prepare` relabels them and clears their port-backed demo values in scratch databases only. The conformance gate's own scratch databases still hold demo values; they are never shown for a non-available domain (checked).
- **Static source.** The source is a snapshot. Scenarios simulate feed updates with `SourceWriter`. There is no live feed or event stream.
- **US-modelled clinical data.** Synthea models a US population. Only status and dates are used, so this is acceptable for coordination tests, not for clinical realism in India.
- **Synthea determinism** is not documented. We pin and measure (§8). Two CSVs vary between runs and are unused.
- **Not validated with a hospital.** Teams, SLAs, shift patterns, wording and edge cases are invented.

## 8. Implementation report (16 Dec 2026)

**Completed and exercised:**

| Deliverable | Where | Evidence |
|---|---|---|
| Dataset architecture and source inventory | §1, `DATASETS.md` | — |
| Synthea generation and import pipeline | `synthetic_env/synthea.py`, `fhir_import.py`, `synthea_pin.json` | Real run of Synthea v4.0.0: 40 patients in about 20 s. Jar SHA-256 verified. Re-run: 56 files identical, 2 unused CSVs differ. |
| Synthetic operational-data generator | `synthetic_env/operational.py` | Deterministic (test) |
| Synthetic adapters for the six ports | `ports/synthetic_source.py`, `ports/fhir_r4_mapping.py` | Port contract passes, with and without a source |
| Two hospital configurations | `config/hospitals/hospital-a-low-maturity/`, `hospital-b-advanced/` | Release gate: development **PASSED** for both, with and without a source. Production **BLOCKED** (by design). |
| End-to-end journey scenarios | `synthetic_env/scenarios.py` | 7 scenarios, 47 steps, all pass on real Synthea output and on the fixture |
| Data-quality and integration tests | `synthetic_env/validate.py`, `tests/test_synthetic_env.py` (48), `tests/test_synthetic_env_ui.py` (3) | Real data: Synthea 11/11, A source 14/14, B source 19/19, staffing 10/10 ×2 |
| Reproducible setup | §6 | A fresh Synthea run rebuilt Hospital B's source with the same content digest (`1496cfc5df522a8b…`) |
| Provenance and governance | `DATASET_GOVERNANCE.md`, ADR-015 | — |
| MIMIC quarantine | `asknone_hospital/mimic` lock, `data/quarantine/` | 4 quarantine tests + 1 UI refusal test |

**Partially completed:**
- ~~No real-browser run was made for the synthetic hospitals.~~ Done 16 Dec 2026 (ADR-016 increment): real Chrome runs of both hospitals (main, shift and night parts) and a cross-hospital run. Results: `TEST_REPORT.md`.
- Synthea licence: the software licence is verified; the generated-data terms are not (§2 of `DATASET_GOVERNANCE.md`).

**Deferred:**
- Domain-model additions (§7).
- Per-field adapters.
- A live feed simulator.
- A real `fhir_r4` adapter against a hospital sandbox: the mapping module is written to be reused.
- SPARCS and NidaanKosha-100k: terms first.
- Hospital validation of everything invented here.
