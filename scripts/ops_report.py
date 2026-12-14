r"""Operational outcome report (ADR-013): loop-closure, SLA, escalation, workload and data-availability metrics as JSON.

    .venv\Scripts\python scripts\ops_report.py [--since 2026-12-01]

Reads ASKNONE_DB_PATH (set it: never point this at a database you do not own). Counts, durations, team names and staff ids
only: no message text, transcripts, patient names or audit details.
"""
import argparse
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main(argv=None):
    from asknone_hospital import config_registry, metrics
    from asknone_hospital.storage import Store, default_db_path
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--since", help="ISO date or date-time (UTC)")
    args = ap.parse_args(argv)
    since = datetime.fromisoformat(args.since).replace(tzinfo=timezone.utc) if args.since else None
    hospital = None
    if config_registry.source() == "registry":
        hospital, problems = config_registry.runtime_hospital(default_db_path())
        if problems:
            raise SystemExit("; ".join(problems))
    print(metrics.to_json(metrics.operational(Store(hospital=hospital), since=since)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
