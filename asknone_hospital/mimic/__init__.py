"""MIMIC-IV Clinical Database Demo v2.2 (de-identified, historical, open-access) for INTERNAL TESTING ONLY.

QUARANTINED (16 Dec 2026, ADR-015): the project owner has stated that they are NOT authorised to use MIMIC for AskNone. Until a
governance review records written authorisation, nothing in AskNone may access, import, process or display MIMIC data:
* `enabled()` is always False and `db_path()` always None, whatever ASKNONE_MIMIC_DB_PATH says (setting it is refused and
  logged, never silently honoured);
* `importer.run`, `MimicReader` and `scripts/import_mimic.py` / `scripts/validate_mimic.py` refuse to run;
* there is NO environment variable, file or self-asserted identity that lifts the quarantine. Lifting it is a reviewed code
  change to QUARANTINED below, made only after the governance review (DATASET_GOVERNANCE.md).
The code stays in the repository, unchanged otherwise, so the decision is reversible. Its unit tests exercise it only against
the FABRICATED fixture (tests/mimic_fixture.py), never MIMIC data, by patching QUARANTINED inside the test process.

Boundaries (see DATASETS.md):
* The source CSVs are never modified and never committed. They are imported into a SEPARATE SQLite file
  (default data/mimic_iv_demo.sqlite), never into the AskNone application database.
* The app reads that file strictly read-only (`reader.MimicReader`), and only through the authorization boundary
  `access.ScopedMimicReader` (server-side grants file ASKNONE_MIMIC_ACCESS_FILE, deny by default). The staff identity is
  self-asserted: there is no staff authentication yet (ADR-006).
* No MIMIC row, value or source identifier is ever passed to an LLM. The modules that talk to Claude
  (agent, llm_*, memory, visitor, replies, nlu) must never import this package; a test enforces it.
* A MIMIC record is historical and is never shown or treated as current clinical status or doctor-approved content.
"""
import logging
import os
from pathlib import Path

log = logging.getLogger("asknone.mimic")

# Governance lock. Code-level only, by design (see the module docstring). Do not add an environment override.
QUARANTINED = True
QUARANTINE_REASON = ("MIMIC is quarantined pending governance review: the project owner is not authorised to use MIMIC for "
                     "AskNone (ADR-015, DATASET_GOVERNANCE.md). No setting lifts this.")


class Quarantined(RuntimeError):
    """MIMIC access was attempted while the dataset is quarantined."""


def require_not_quarantined():
    if QUARANTINED:
        raise Quarantined(QUARANTINE_REASON)


def requested() -> bool:
    """Whether someone tried to switch the integration on (ASKNONE_MIMIC_DB_PATH set). Used to show a refusal, not silence."""
    return bool(os.environ.get("ASKNONE_MIMIC_DB_PATH", "").strip())

DATASET = "mimic-iv-demo"
VERSION = "2.2"
SOURCE_URL = "https://physionet.org/content/mimic-iv-demo/2.2/"
DOI = "https://doi.org/10.13026/dp1f-ex47"
LICENCE = "Open Data Commons Open Database License v1.0 (ODbL)"
BANNER = ("MIMIC-IV Demo — de-identified historical US hospital data. Internal testing only. "
          "Not a live patient record.")
DATES_NOTE = ("Dates are shifted by MIMIC for de-identification (they fall between about 2100 and 2200) and are shown "
              "exactly as recorded. They are historical, not current.")

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = ROOT / "data" / "mimic_iv_demo.sqlite"


def db_path():
    """Path of the imported MIMIC database, or None when the integration is not switched on.

    The integration is off unless ASKNONE_MIMIC_DB_PATH is set AND the file exists, so the default app (and its tests)
    behave exactly as before.
    """
    p = os.environ.get("ASKNONE_MIMIC_DB_PATH", "").strip()
    if not p:
        return None
    if QUARANTINED:
        log.warning("ASKNONE_MIMIC_DB_PATH is set but MIMIC is quarantined; the setting is refused")
        return None
    path = Path(p)
    if not path.is_absolute():
        path = ROOT / path
    return path if path.is_file() else None


def enabled() -> bool:
    return db_path() is not None
