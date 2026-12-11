# MIMIC_IMPORT_GUIDE.md — set up the MIMIC-IV Demo test data

Internal testing only. Read `DATASETS.md` first for the licence and our rules. Commands are for Windows PowerShell, run from the repository root.

## 1. Download the official open demo (about 16 MB)

```powershell
New-Item -ItemType Directory -Force data\external\dl, data\external\src
curl.exe -L -o data\external\dl\mimic-iv-demo-2.2.zip https://physionet.org/content/mimic-iv-demo/get-zip/2.2/
curl.exe -L -o data\external\dl\SHA256SUMS.official.txt https://physionet.org/files/mimic-iv-demo/2.2/SHA256SUMS.txt
Expand-Archive data\external\dl\mimic-iv-demo-2.2.zip -DestinationPath data\external\src
```

This creates `data\external\src\mimic-iv-clinical-database-demo-2.2\` containing `hosp\`, `icu\`, `LICENSE.txt` and `SHA256SUMS.txt`. Never modify these files.

Only this open demo is used. Do not substitute credentialed MIMIC-IV or any other dataset.

## 2. Import

```powershell
.venv\Scripts\python -I scripts\import_mimic.py --source data\external\src\mimic-iv-clinical-database-demo-2.2
```

The import:
- checks every file against `SHA256SUMS.txt`;
- loads all 32 CSV files into `data\mimic_iv_demo.sqlite` (about 200 MB, about 25 s);
- assigns test IDs and runs the relationship checks;
- writes `data\mimic_import_report.md` and `.json`, which contain counts only.

Exit code 0 means every table imported. Validation warnings are listed in the report.

**Options:**
- `--db PATH` uses another database file.
- `--force` re-imports unchanged files.
- `--only hosp_admissions,hosp_transfers` limits the run to those tables.
- `--no-verify` skips the checksum check. Avoid it.

**Re-running is safe:**
- unchanged files are skipped;
- a changed file replaces its table atomically;
- rows are never duplicated;
- test IDs never change.

Expected result on the official v2.2 files, as observed on 2026-12-12:
- 32 tables, **1,398,600 rows**;
- 100 test patients and 275 test encounters;
- 0 failed checks.

## 3. Switch the staff section on

The section is hidden unless `ASKNONE_MIMIC_DB_PATH` points to an existing imported file.

```powershell
$env:ASKNONE_DB_PATH = "$PWD\scratch.db"                       # always a scratch app DB for experiments
$env:ASKNONE_MIMIC_DB_PATH = "$PWD\data\mimic_iv_demo.sqlite"
.venv\Scripts\python -m streamlit run app.py --server.address 127.0.0.1
```

You can also set `ASKNONE_MIMIC_DB_PATH` in `.env`. Use `--server.address 127.0.0.1`: without it, Streamlit listens on every network interface, which would expose the records on your local network.

## 4. Use it

1. Open the app. On the picker, choose **Continue as a visitor**, open the chat widget and expand it to full screen.
2. In the sidebar, open **🗂️ MIMIC test data (internal)**.
3. Choose a test patient and one of their historical admissions. The view shows:
   - **Journey**: a chronological, administrative timeline;
   - **Transfers**, **Services** and **ICU stays**;
   - **Lab references**: names and times only, no values;
   - **Other event counts**;
   - **Provenance**: source tables, rows, checksums and source IDs.
4. To use the coordination workflow around the encounter:
   - choose a **journey stage**, enter your staff name, and click **Create coordination test case**;
   - then click **Open the coordination chat**, or send one of the **synthetic scenario** messages.

   The test case holds no MIMIC data. The concierge states that the record data is missing and routes the request to a person, as for any patient.

## 5. Tests

```powershell
.venv\Scripts\python -m unittest tests.test_mimic tests.test_mimic_ui tests.test_synthetic_scenarios -v   # fabricated fixture, no real data
```

Real-browser check, which only makes assertions and takes no screenshots. Start the app as in step 3 on port 8767, then run:

```powershell
python tests\browser\mimic_view_smoke.py http://127.0.0.1:8767
```

## 6. Remove

Delete `data\mimic_iv_demo.sqlite`, `data\mimic_import_report.*` and `data\external\`, then unset `ASKNONE_MIMIC_DB_PATH`. Test cases already created in an app database remain as normal AskNone test patients, with their links. Use a scratch app database for experiments.
