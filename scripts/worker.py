r"""Background worker: runs the scheduled coordination jobs on a timer, so SLA escalation no longer depends on someone having
the staff console open (ADR-013).

    .venv\Scripts\python scripts\worker.py --interval 60            # loop forever
    .venv\Scripts\python scripts\worker.py --once                   # one tick (cron / Task Scheduler / tests)

Each tick calls workflow.run_all (SLA escalation, follow-up check-ins, bill-overrun check) against ASKNONE_DB_PATH. Every job
runs inside the Store's BEGIN IMMEDIATE transactions, so this worker and page renders can run at the same time without double
escalation. It uses the same hospital configuration as the app (ASKNONE_CONFIG_SOURCE) and refuses to run if that is invalid.
The model is never called (jobs are deterministic). Output: one JSON line per tick, ids and counts only.
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def tick(now=None) -> dict:
    from asknone_hospital import config_registry
    from asknone_hospital.storage import Store, default_db_path
    from asknone_hospital.workflow import run_all
    from asknone_hospital.auth import settings
    try:
        settings.coordination_clock()          # ADR-016: same rules as the app (no simulation in production or on the demo DB)
    except settings.StartupError as exc:
        raise SystemExit(f"worker refused to run: {exc}")
    hospital = None
    if config_registry.source() == "registry":
        hospital, problems = config_registry.runtime_hospital(default_db_path())
        if problems:
            raise SystemExit("worker refused to run: " + "; ".join(problems))
    store = Store(hospital=hospital)
    res = run_all(store, now or store.now())    # coordination clock (ADR-016); "ts" stays real
    out = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "hospital_id": store.hospital.hospital_id,
           **{k: (len(v) if isinstance(v, (list, tuple)) else v) for k, v in res.items()}}
    store.audit(None, None, None, "worker", "worker.tick", {k: v for k, v in out.items() if k != "ts"})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--interval", type=int, default=60, help="seconds between ticks (minimum 10)")
    args = ap.parse_args(argv)
    while True:
        print(json.dumps(tick()), flush=True)
        if args.once:
            return 0
        time.sleep(max(10, args.interval))


if __name__ == "__main__":
    sys.exit(main())
