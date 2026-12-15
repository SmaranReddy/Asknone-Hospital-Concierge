"""Import the MIMIC-IV Clinical Database Demo v2.2 into a separate local SQLite database (internal testing only).

    .venv\\Scripts\\python -I scripts\\import_mimic.py --source data\\external\\src\\mimic-iv-clinical-database-demo-2.2
    options: --db data\\mimic_iv_demo.sqlite   --force (re-import unchanged files)   --only hosp_admissions,hosp_transfers

Writes data/mimic_import_report.md and .json (counts only, no record values). Exit code 1 if any table or check fails.
See MIMIC_IMPORT_GUIDE.md.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))   # explicit, so the script also works under `python -I`

from asknone_hospital.mimic import DEFAULT_DB, importer  # noqa: E402


def main(argv=None):
    from asknone_hospital import mimic as _mimic
    if _mimic.QUARANTINED:                                       # ADR-015: refuse before reading any file
        print("REFUSED: " + _mimic.QUARANTINE_REASON)
        return 3
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", required=True, help="folder that contains hosp/, icu/ and SHA256SUMS.txt")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--only", default="", help="comma-separated table names")
    ap.add_argument("--no-verify", action="store_true", help="skip SHA256SUMS.txt verification (not recommended)")
    ap.add_argument("--report-dir", default=str(ROOT / "data"))
    a = ap.parse_args(argv)
    only = {t.strip() for t in a.only.split(",") if t.strip()} or None
    report = importer.run(a.source, a.db, force=a.force, only=only, verify=not a.no_verify)
    out = Path(a.report_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "mimic_import_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    md = importer.report_markdown(report)
    (out / "mimic_import_report.md").write_text(md, encoding="utf-8")
    print(md)
    return 0 if report["status"] in ("ok", "ok_with_warnings") and not report["summary"]["failed"] else 1


if __name__ == "__main__":
    sys.exit(main())
