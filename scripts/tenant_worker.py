r"""Background worker of the multi-tenant backend (ADR-022): every active hospital, each in its own tenant context.

    .venv\Scripts\python scripts\tenant_worker.py --once
    .venv\Scripts\python scripts\tenant_worker.py --interval 60

Needs ASKNONE_PG_APP_URL and ASKNONE_PG_CONTROL_URL. Prints one JSON line per hospital: ids and counts only.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--interval", type=int, default=60, help="seconds between ticks (minimum 10)")
    a = ap.parse_args(argv)
    from asknone_hospital import config
    from asknone_hospital.tenancy import worker
    from asknone_hospital.tenancy.db import Database
    config.load()
    db = Database.from_env()
    try:
        while True:
            out = worker.run_once(db)
            for line in out:
                print(json.dumps(line), flush=True)
            if a.once:
                return int(any("error" in line for line in out))
            time.sleep(max(10, a.interval))
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
