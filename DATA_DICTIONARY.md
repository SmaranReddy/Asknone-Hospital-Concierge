# DATA_DICTIONARY.md — MIMIC-IV Demo import (`data/mimic_iv_demo.sqlite`)

The importer creates one table per source file, named `<folder>_<file>`: `hosp_admissions`, `icu_icustays`, and `demo_subject_id` for the root file.

- **All source columns are kept, as TEXT, exactly as in the CSV.** Empty fields are `NULL`.
- Each table has one extra column, `_src_row`: the 1-based data-row number in the source file, used as the primary key.
- Times are text in the form `YYYY-MM-DD HH:MM:SS`. They are **shifted** by MIMIC for de-identification and stay shifted.

Official column documentation: <https://mimic.mit.edu/docs/iv/modules/>.

## Relationships

```
hosp_patients (subject_id) 1 ── n hosp_admissions (hadm_id)
hosp_admissions (hadm_id)  1 ── n hosp_transfers, hosp_services, icu_icustays, hosp_labevents, hosp_emar, hosp_prescriptions, ...
icu_icustays (stay_id)     1 ── n icu_chartevents, icu_inputevents, icu_outputevents, ...
hosp_d_labitems (itemid)   1 ── n hosp_labevents (itemid)
```

`hadm_id` may legitimately be NULL in some tables. This is not an orphan:
- `hosp_transfers`: emergency-department visits that did not lead to an admission;
- `hosp_labevents` and `hosp_microbiologyevents`: outpatient tests;
- some `hosp_emar` rows.

## Tables the AskNone staff view reads

| Table | Key | Important columns | Used for |
|---|---|---|---|
| `hosp_patients` | `subject_id` | `gender`, `anchor_age`, `anchor_year`, `anchor_year_group`, `dod` | Test patient profile. Age is relative to the shifted anchor year. |
| `hosp_admissions` | `hadm_id` | `subject_id`, `admittime`, `dischtime`, `deathtime`, `admission_type`, `admission_location`, `discharge_location`, `edregtime`, `edouttime`, `hospital_expire_flag` | Encounter details, admission history |
| `hosp_transfers` | `transfer_id` | `subject_id`, `hadm_id`, `eventtype` (`ED`, `admit`, `transfer`, `discharge`), `careunit`, `intime`, `outtime` | Ward and unit movements. Ordered by `intime`, then `transfer_id`. The `discharge` row has no care unit. |
| `hosp_services` | — | `subject_id`, `hadm_id`, `transfertime`, `prev_service`, `curr_service` | Department / service history (e.g. `MED`, `SURG`, `CMED`) |
| `icu_icustays` | `stay_id` | `hadm_id`, `first_careunit`, `last_careunit`, `intime`, `outtime`, `los` | ICU stays in the journey |
| `hosp_labevents` | `labevent_id` | `hadm_id`, `itemid`, `charttime`, `specimen_id` | Lab records shown **verbatim** to authorised staff (ADR-006): `value`, `valueuom`, `ref_range_lower/upper`, `flag`, `priority`, `comments`, with source row and `labevent_id`. Never calculated, compared or interpreted; an empty `flag` means no flag was recorded, not "normal". Rows without `hadm_id` (outpatient) are shown at patient level. |
| `hosp_d_labitems` | `itemid` | `label`, `fluid`, `category` | Test names for lab records (a missing entry is shown as "no label") |
| `hosp_microbiologyevents`, `hosp_emar`, `hosp_prescriptions`, `hosp_procedures_icd`, `hosp_diagnoses_icd`, `icu_chartevents` | — | `hadm_id` | **Counts only** per admission |
| `demo_subject_id` | `subject_id` | — | The 100 IDs in the demo. Checked against `hosp_patients`. |

The other imported tables are stored for completeness but **not used** by AskNone:
- dictionaries: `d_hcpcs`, `d_icd_*`, `d_items`;
- `provider`, `caregiver`, `omr`, `pharmacy`, `poe*`, `emar_detail`, `drgcodes`, `hcpcsevents`;
- other ICU event tables.

## Importer tables

| Table | Holds |
|---|---|
| `_source_files` | Per table: source path, SHA256, size, header (JSON), row count, checksum status, import time, run ID. Together with `_src_row` this traces every row to its file and line. |
| `_import_runs` | Every run: start and finish times, status (`ok` / `ok_with_warnings` / `failed`), and the full report as JSON (counts only) |
| `map_patient` | `test_patient_id` (`MIMIC-P-001` …) ↔ `subject_id` |
| `map_encounter` | `test_encounter_id` (`MIMIC-E-0001` …) ↔ `hadm_id`, `subject_id`, `test_patient_id` |

**Test IDs:**
- assigned sequentially: patients by numeric `subject_id`; encounters by patient, then `admittime`;
- **never derived from source digits**;
- **stable across re-runs**: existing assignments never change, and new source IDs get the next number.

## AskNone side (application database)

(Doctor-recorded prescriptions are MOCK data in the `prescriptions` table, described in `DATABASE_DESIGN.md`; they are not MIMIC data
and no MIMIC record is ever copied into them.)

| Table / row | Holds |
|---|---|
| `external_record_links` | `patient_id` (AskNone test case, e.g. `PT-ME0001`), `source` (`mimic-iv-demo`), `source_version`, `test_patient_id`, `test_encounter_id`, `created_by`, `created_at`. Opaque test IDs only. |
| `patients` row of a test case | Name `Test case E-0001 (MIMIC-IV demo)`, staff-chosen `stage`, the stage's accountable role, the fabricated family contact `Sam Test`. **Every record field is NULL**: age, visit, appointment, insurance, estimate, bill, next update, doctor update. |
| `audit_events` | `test_case.linked_external_encounter`, with the test IDs and stage |
