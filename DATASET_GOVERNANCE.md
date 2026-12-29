# Dataset provenance and governance

How AskNone decides which datasets it may use, what it records about them, and the rules that apply. Decision record: ADR-015.
Inventory: `DATASETS.md`. Environment: `SYNTHETIC_ENVIRONMENT.md`.

## 1. Principles

1. **Authorisation before access.** A dataset is used only after its terms, provenance and permitted uses are verified and recorded here. "It is open access" or "a staff member says so" is not authorisation. Self-asserted identity (ADR-006) never substitutes for dataset authorisation.
2. **Synthetic first.** Development, demos and tests use synthetic data: Synthea output generated locally, AskNone's own seeded operational data, and hand-written fixtures.
3. **Synthetic data stays labelled synthetic.** Every fact a synthetic adapter returns carries `verification='synthetic'`. Every generated person is labelled "(demo)". Generated FHIR resources are tagged `asknone_ops`. Production refuses every synthetic adapter (`hospital_config.SYNTHETIC_ADAPTERS`).
4. **Nothing goes to an LLM provider.** No dataset, record or patient text from any source is sent to Anthropic or another external provider. The dataset tooling (`synthetic_env/`) and the synthetic adapters cannot import an LLM module (test: `Boundaries`). MIMIC was already separated (ADR-006) and is now quarantined.
5. **No claims beyond the evidence.** Synthetic data exercises software behaviour. It does not validate clinical correctness or real hospital workflows. That needs hospital staff and a design partner.

### Distinctions this project keeps (reviewed 16 Dec 2026)

- **A software licence is not a data licence.** Synthea's Apache 2.0 licence covers the generator's code. It says nothing about the records the generator produces. Those terms are unverified (§2), so Synthea output is not committed, redistributed, published in screenshots or shared, and no claim is made that it may be used commercially.
- **Synthetic is not de-identified.** Synthea records were never real people, so de-identification law does not describe them. They are also not evidence of clinical realism, least of all for India (a US-modelled population). MIMIC is the opposite case: de-identified records of real people, under a data-use agreement. Its quarantine is about authorisation, not about re-identification risk alone.
- **Publicly available is not authorised.** "Open access", a public download page or a public dataset card is not permission for our use. SPARCS and NidaanKosha-100k stay untouched until their terms are confirmed in writing (§2). MIMIC was downloadable, and its use is still unauthorised for this project.
- **Our own generator is ours.** `synthetic_env/operational.py` output is invented by AskNone and contains no third-party data. Generated FHIR resources are tagged `asknone_ops`, and their facts carry `…:asknone_ops:…` provenance. They are never presented as Synthea output, nor Synthea output as ours.

## 2. Per-source record

### Synthea (MITRE), v4.0.0

| Item | Record |
|---|---|
| What | Synthetic patient generator. Its output is "synthetic, realistic (but not real), patient data" (README). |
| Version | v4.0.0, published 2026-03-05 (GitHub release API). Not the rolling `master-branch-latest`. |
| Artefact | `synthea-with-dependencies.jar`, 201,164,144 bytes, SHA-256 `ed43c20ad40ba5c3bc724503a5af032715fe3c491620b766148e7c2361e6ecc1`. The value comes from the GitHub release API asset digest; it matched the downloaded file on 16 Dec 2026. `synthetic_env/synthea.py` refuses any other file. |
| Software licence | Apache License 2.0 (`LICENSE` and README of github.com/synthetichealth/synthea, read 16 Dec 2026). |
| Generated-data terms | **Not stated** in the README or LICENSE. The MITRE website (synthea.mitre.org, including /downloads) could not be read: it failed TLS certificate verification. We therefore make **no** claim such as "free of restrictions". |
| What we do because of that | Generate locally. Do not commit or redistribute Synthea output. Unit tests use a hand-written fixture instead, which is not Synthea output. |
| Generated-data terms, 23 Dec 2026 | The Synthea project wiki (DPG page) states: "The synthetic open data is public domain." The NOTICE file lists terms for embedded SNOMED CT, LOINC and RxNorm content; their effect here is not reviewed. |
| Decision, 23 Dec 2026 | The owner decided that no Synthea-derived file goes to any server. The hosted demo generates its own data (ADR-020, `DEMO_DATA_PROVENANCE.md`). |
| Decision, 25 Dec 2026 | Replaces the row above. The owner asked for the hosted demo to use this dataset (ADR-021). It uses a reduced copy: SNOMED CT and ICD-10 text replaced by our own wording; ADA CDT records, questionnaires, notes and sensitive findings removed. The file stays out of Git, the image and the upload package. A rented server still needs the owner's confirmation. |
| Open item | Before any redistribution of Synthea output, confirm the generated-data terms with MITRE's published terms once the site can be read, or with MITRE directly, before any public redistribution of Synthea-generated records. |
| Content limits | US-modelled population (Massachusetts). Costs in **USD** from US data (Cost-Data wiki). Payers are US payers (Payer-Data wiki), and their default financial figures are "not accurate". Claims, costs and payers are **not mapped** into AskNone (see the mapping in `SYNTHETIC_ENVIRONMENT.md`). |
| Reproducibility | Pinned: seed, clinician seed, reference date, population, state, configuration and **JVM time zone**. We found that Synthea writes timestamps in the machine's zone. Re-run on 16 Dec 2026: all 40 FHIR bundles and 14 of 16 CSV files were identical by content (CSV row order varies by thread). `claims_transactions.csv` and `payers.csv` differed and are not used. Determinism is not documented by Synthea; we record checksums and report drift. |

### AskNone synthetic operational data

- **Origin:** `synthetic_env/operational.py`. Seeded, versioned (`asknone-synthetic-env-1`), and invented by us. It contains no third-party data.
- **Labelling:** people "(demo)". Facts `verification='synthetic'`, with sources such as `synthetic_tpa_desk_export`. FHIR resources are tagged `asknone_ops`.
- **It must never be presented as real hospital records.** The manifests' approval status is `demo` and their names say "fictional".

### MIMIC-IV Clinical Database Demo v2.2: QUARANTINED

- **Decision (16 Dec 2026):** the project owner stated that they are **not authorised** to use MIMIC for AskNone. The open-access licence of the demo does not change that: the owner's authorisation is missing.
- **Actions taken:**
  - Code-level lock in `asknone_hospital/mimic/__init__.py` (`QUARANTINED = True`). `enabled()` is always False.
  - Setting `ASKNONE_MIMIC_DB_PATH` is refused, logged, and shown to the operator as a refusal.
  - `importer.run`, `MimicReader`, `scripts/import_mimic.py` and `scripts/validate_mimic.py` refuse to run.
  - No environment variable, file or identity lifts the lock.
  - The local files were moved unchanged to `data/quarantine/mimic/`, which is git- and docker-ignored. A `QUARANTINE.md` there lists the original paths.
  - The application database `data/asknone_demo.db` was checked read-only: it holds **no** `external_record_links` rows, so no MIMIC test case exists in it.
- **What still runs:** the 66 unit tests of the quarantined code. They use the fabricated fixture (`tests/mimic_fixture.py`) and lift the lock only inside the test process. They never touch MIMIC data. They keep the code correct in case the review allows it back.
- **To lift the quarantine:**
  1. A governance review records written authorisation, with its scope.
  2. A reviewed code change sets `QUARANTINED = False`.
  3. This file and ADR-015 are updated.
  4. Otherwise, delete the local files as the PhysioNet terms require.

### SPARCS (New York State Statewide Planning and Research Cooperative System) and NidaanKosha-100k

- **Status:** not downloaded, imported or processed. Listed as **potential future validation sources** only.
- **Unconfirmed:**
  - commercial-use permission;
  - exact data-use conditions and any data-use agreement;
  - provenance;
  - redistribution;
  - whether linking with other data is allowed;
  - attribution requirements.
- **Before any use:**
  1. Obtain the exact current terms from the publisher, in writing where a DUA applies.
  2. Record them here with the date, version and URL.
  3. Record the intended use and confirm that it is permitted.
  4. Decide storage and access rules.
  5. Add an ADR.
- **No code references them** (test: `test_no_restricted_dataset_is_fetched_or_read`).

## 3. Rules for every dataset

- Raw files and imported databases never go into git, Docker images, screenshots, logs, test output or cloud storage. `.gitignore` covers `data/synthetic/`, `data/quarantine/` and `tools/synthea/*.jar`.
- Imports are separate from the application database. A source is read **read-only** by an adapter (`mode=ro`).
- Every record keeps its provenance: source, version, origin, and observation time.
- No re-identification attempts, and no linking of datasets. The Synthea↔AskNone pairing is an explicit age-matched **synthetic** link recorded as such. It is not record linkage.
- Missing or malformed data is stated as missing and routed to a person. It is never repaired with invented values.

## 4. Review

The project owner reviews this file whenever a dataset is added, its terms change, or a quarantine is lifted.

Verification on 16 Dec 2026 (demo-readiness review). Only file metadata was checked; no MIMIC content was opened:
- MIMIC lock: `QUARANTINED = True`. `enabled()` was False under development, demo and production settings with `ASKNONE_MIMIC_DB_PATH` pointing at the quarantined file. Both scripts refused.
- The 72 tests that lift the lock in-process use the fabricated fixture. The lock was `True` again in the same process after they ran.
- Quarantined files: sizes and modification times unchanged since 12 Dec 2026. `git check-ignore` matches `data/quarantine/`. `.dockerignore` lists it. `git log --all` shows no commit of any quarantine, MIMIC or `*.sqlite` path.

Open items as of 16 Dec 2026:
1. Synthea generated data: public domain per the project wiki (read 23 Dec 2026). Open before publishing the data: the LOINC licence page (could not be opened) and terms for CVX vaccine names (not found). SNOMED CT, ICD-10 and ADA content is removed from the hosted demo's copy (ADR-021, `DEMO_DATA_PROVENANCE.md` §3).
2. MIMIC governance review.
3. SPARCS terms.
4. NidaanKosha-100k terms and provenance.
