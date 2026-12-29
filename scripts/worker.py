r"""Background worker: runs the scheduled coordination jobs on a timer, so SLA escalation no longer depends on someone having
the staff console open (ADR-013).

    .venv\Scripts\python scripts\worker.py --interval 60            # loop forever
    .venv\Scripts\python scripts\worker.py --once                   # one tick (cron / Task Scheduler / tests)

Each tick calls workflow.run_all (SLA escalation, follow-up check-ins, bill-overrun check) against ASKNONE_DB_PATH. Every job
runs inside the Store's BEGIN IMMEDIATE transactions, so this worker and page renders can run at the same time without double
escalation. It uses the same hospital configuration as the app (ASKNONE_CONFIG_SOURCE) and refuses to run if that is invalid.
The model is never called (jobs are deterministic). Output: one JSON line per tick, ids and counts only.

Only one looping worker may run per database: a second one refuses to start. A failed tick is reported by error class and retried;
five in a row end the process, so its supervisor restarts it. On the hosted demo (ADR-019) each tick first loads the database's own
simulation clock, under the lock a reset takes. `--check` is the container health check: is the heartbeat recent?
"""
import argparse
import contextlib
import json
import os
import signal
import sqlite3
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


MAX_FAILURES = 5


@contextlib.contextmanager
def only_worker():
    """Held for the life of the loop. SQLite holds the lock, so a killed worker never leaves it behind."""
    from asknone_hospital.storage import default_db_path
    con = sqlite3.connect(default_db_path() + ".worker.lock", timeout=2, isolation_level=None)
    try:
        try:
            con.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            raise SystemExit("worker refused to run: another worker is already running on this database") from None
        yield
    finally:
        con.close()


def tick(now=None) -> dict:
    from asknone_hospital import public_demo
    if not public_demo.requested():
        return _tick(now)
    with public_demo.exclusive("schedule", 60):        # never escalate a baseline that a reset is writing, or on the clock it replaced
        public_demo.load_clock()
        out = _tick(now)
    public_demo.beat(out)
    return out


def _tick(now=None) -> dict:
    from asknone_hospital import config_registry
    from asknone_hospital.storage import Store, default_db_path
    from asknone_hospital.workflow import run_all
    from asknone_hospital.auth import settings
    from asknone_hospital import public_demo
    try:
        settings.coordination_clock()          # ADR-016: same rules as the app (no simulation in production or on the demo DB)
    except settings.StartupError as exc:
        raise SystemExit(f"worker refused to run: {exc}")
    if public_demo.requested():
        public_demo._marked(default_db_path())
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
    ap.add_argument("--check", action="store_true", help="exit 0 if the last good tick is recent (hosted demo)")
    args = ap.parse_args(argv)
    interval = max(10, args.interval)
    if args.check:
        from asknone_hospital import public_demo
        age = public_demo.heartbeat_age()
        return 0 if age is not None and age < 3 * interval + 30 else 1
    if args.once:
        print(json.dumps(tick()), flush=True)
        return 0
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    failures = 0
    with only_worker():
        while True:
            try:
                print(json.dumps(tick()), flush=True)
                failures = 0
            except Exception as exc:                    # one bad tick must not stop escalation for good
                failures += 1
                print(json.dumps({"error": exc.__class__.__name__, "consecutive": failures}), flush=True)
                if failures >= MAX_FAILURES:
                    return 1
            time.sleep(interval)


if __name__ == "__main__":
    sys.exit(main())
