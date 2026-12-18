# DATASETS.md — external datasets used by AskNone

## Source inventory (16 Dec 2026)

| Source | Status | Used for | Terms checked | Where |
|---|---|---|---|---|
| **Synthea v4.0.0** (MITRE), generated locally | **In use** (synthetic) | Synthetic FHIR R4 clinical records behind Hospital B's `visit` and `diagnostics` ports; data-quality validation | Software: Apache-2.0 (LICENSE and README, read 16 Dec 2026). **No separate licence or terms for generated data were found** in the README or LICENSE; the MITRE site (synthea.mitre.org) could not be read (TLS error). See `DATASET_GOVERNANCE.md`. | Jar: `tools/synthea/` (git-ignored). Output: `data/synthetic/synthea/<dataset_id>/` (git-ignored). Pin: `synthetic_env/synthea_pin.json` |
| **AskNone synthetic operational data** (`synthetic_env/operational.py`) | **In use** (fabricated, seeded) | Staff directories, rosters, TPA/pre-authorisation, billing (INR), ADT/bed, OPD appointments; scenario fixtures | Our own; no third-party terms | Generated into `data/synthetic/sources/` (git-ignored); directories and manifests committed under `config/hospitals/hospital-a-low-maturity/`, `hospital-b-advanced/` |
| Hand-written Synthea-shaped test fixture (`tests/synthea_fixture.py`) | In use (tests) | Unit tests without Java or Synthea output | Our own; **not** Synthea output | In the repository |
| **MIMIC-IV Clinical Database Demo v2.2** | **QUARANTINED** (ADR-015) | Nothing. The project owner is not authorised to use MIMIC for AskNone | — | Local files moved to `data/quarantine/mimic/` (git- and docker-ignored); code refuses to read them |
| **SPARCS** (New York State inpatient de-identified data) | **Not used.** Potential future validation source | — | Commercial-use permission and data-use conditions **unconfirmed**. Do not download, import or process until exact terms, provenance and permitted uses are verified in writing | — |
| **NidaanKosha-100k** | **Not used.** Potential future validation source | — | Commercial-use permission, provenance and data-use conditions **unconfirmed**. Same rule as SPARCS | — |

No dataset, record or patient text from any source is sent to Anthropic or any other external provider. The synthetic adapters
and the dataset tooling cannot import an LLM module (test). Details, rules and the review procedure: `DATASET_GOVERNANCE.md`.
Environment architecture and how to run it: `SYNTHETIC_ENVIRONMENT.md`.

## MIMIC-IV Clinical Database Demo v2.2 — QUARANTINED

> **Quarantined on 16 Dec 2026 (ADR-015).** The project owner has stated that they are not authorised to use MIMIC for AskNone.
> `asknone_hospital/mimic` has a code-level lock (`QUARANTINED = True`): the integration cannot be switched on by any setting,
> and the importer, reader and both scripts refuse to run. The local files were moved unchanged to `data/quarantine/mimic/`.
> Self-asserted identity (ADR-006) is not dataset authorisation. The record below is kept as history for the governance review;
> it no longer describes permitted use.

| Item | Value |
|---|---|
| Source | PhysioNet, <https://physionet.org/content/mimic-iv-demo/2.2/> |
| DOI | <https://doi.org/10.13026/dp1f-ex47> |
| Version | 2.2 (files dated 2023-01; folder `mimic-iv-clinical-database-demo-2.2`) |
| Access | **Open access.** No credentialing or data use agreement is required for the demo. The full MIMIC-IV is credentialed; it is **not** used. |
| Licence | Open Data Commons Open Database License v1.0 (ODbL). Text: `LICENSE.txt` in the download and <https://physionet.org/content/mimic-iv-demo/view-license/2.2/> (checked 2026-12-12) |
| Content | 100 de-identified patients of Beth Israel Deaconess Medical Center (Boston, US). `hosp/` (22 tables) and `icu/` (9 tables). No free-text notes. Dates shifted into roughly 2100–2200. |
| Downloaded | 2026-12-12 from `https://physionet.org/content/mimic-iv-demo/get-zip/2.2/` (zip SHA256 `97301a03820e8f41af211cf3462ddc19aefe75bbed05f11753859affaafeb8ec`) |
| Integrity | All 34 files match `SHA256SUMS.txt`. The bundled file is byte-identical to the one published at `https://physionet.org/files/mimic-iv-demo/2.2/SHA256SUMS.txt`. The importer re-checks every file on each run. |
| Local location | **Quarantined:** moved to `data/quarantine/mimic/external/` and `data/quarantine/mimic/mimic_iv_demo.sqlite` on 16 Dec 2026 (previously `data/external/src/…` and `data/mimic_iv_demo.sqlite`). Git-ignored and docker-ignored. |

### Required attribution (cite when presenting work that uses it)

1. Johnson, A., Bulgarelli, L., Pollard, T., Horng, S., Celi, L. A., & Mark, R. (2023). *MIMIC-IV Clinical Database Demo* (version 2.2). PhysioNet. RRID:SCR_007345. <https://doi.org/10.13026/dp1f-ex47>
2. The parent project, MIMIC-IV v1.0: Johnson, A., Bulgarelli, L., Pollard, T., Horng, S., Celi, L. A., & Mark, R. (2021). PhysioNet. <https://doi.org/10.13026/s6n6-xd98>
3. The PhysioNet standard citation. Take its current wording from the project page.

The UI footer also carries the notice "de-identified historical records from the MIMIC-IV Clinical Database Demo v2.2 (PhysioNet, ODbL v1.0)" whenever the section is switched on.

### What the licence means for us (historical; the licence does not override the quarantine)

- Historically: **internal use** was allowed by the licence. That is moot while the owner lacks authorisation (ADR-015). Keep copyright and licence notices intact.
- **Derived database.** `data/mimic_iv_demo.sqlite` is an ODbL *Derivative Database*. It is never published. If it, or a database or work produced from it, is ever **publicly** used or conveyed:
  - share-alike applies (ODbL or a compatible licence);
  - the attribution notice is required;
  - a machine-readable copy or change file must be offered.
- No further restrictions may be imposed on licensed rights. A breach terminates the licence automatically.

### Our own rules (historical, before the quarantine)

- **Internal testing only.** Never shown to patients or attendants. Never presented as current clinical status, as a live record, or as doctor-approved content.
- **Never sent to Anthropic or any other external model provider.** Enforced by code structure and by tests: see "Separation" below.
- **No re-identification attempts** of any kind, and no linking with other datasets. This is our internal rule; ODbL itself does not contain such a clause.
- **Authorised staff only (ADR-006).** Every read goes through `mimic/access.py`, which enforces grants from a server-side policy file (`ASKNONE_MIMIC_ACCESS_FILE`, deny by default) and audits each decision with opaque test IDs.
  - The staff identity is self-asserted, because the prototype has no staff authentication. Keep the section on a local machine.
- **Lab records are shown verbatim, never interpreted.** Result, unit, reference range, flag and comment appear exactly as recorded, labelled historical. Nothing is calculated or compared, and a missing flag is not "normal".
  - Diagnoses, medications and charted observations remain counts-only.
  - Tables use `st.table`, so there is no CSV download.
- Do not upload the files or the imported database to cloud storage, share them over a public network, put them in screenshots, logs, test failure output or monitoring, or commit them to git.
- Source identifiers (`subject_id`, `hadm_id`) are shown only in the staff view's Provenance tab, for traceability. They are never accepted from a chat, used as credentials, or trusted from an LLM.

### Separation from AskNone data

- MIMIC lives in its own read-only SQLite file. The AskNone application database (`ASKNONE_DB_PATH`) never receives a MIMIC row, value or source identifier.
- A staff member may create a **coordination test case** for a MIMIC test encounter.
  - It is an ordinary AskNone patient row with **every record field empty**, and a journey stage chosen by staff.
  - It is linked only through `external_record_links`, which holds the opaque test IDs.
- Modules that can reach Claude (`agent`, `llm_*`, `memory`, `visitor`, `replies`, `nlu`, `workflow`, `storage`, …) never import `asknone_hospital.mimic`. `tests/test_mimic.py` enforces this.
  - The same test proves, over a mock HTTP transport, that no fixture source value appears in any model request.
  - A companion control test proves that the check would detect a leak.

## Synthetic coordination scenarios (not a dataset)

`asknone_hospital/synthetic_scenarios.py` holds fabricated messages covering what MIMIC lacks:
- appointments, OPD waits, insurance/TPA, billing and documents;
- family communication, staff handoffs, complaints and SLA escalation.

They are labelled SYNTHETIC and contain no real or MIMIC-derived text. They run against the fictional demo patients or a linked test case. Live Claude checks use only fabricated text (`scripts/llm_smoke.py`).
