r"""Create, reset, back up and restore the hosted demonstration database (ADR-019). Synthetic data only.

    python scripts/demo_env.py init                      check and install the patient dataset, build the baseline once, then the live database
    python scripts/demo_env.py reset                     live database back to the baseline, on a fresh simulation clock
    python scripts/demo_env.py backup [--dir /backups]
    python scripts/demo_env.py restore <backup file>     (backs up the current state first)
    python scripts/demo_env.py status

Every command works only on a database carrying the demo marker. The patients are Synthea records from the file named by
ASKNONE_DEMO_SOURCE_FILE (ADR-021), which is opened read-only and never changed. If it is missing or incomplete, init stops and says how to
build it: it never invents patients instead. No command deletes a database, a source file or a backup; one that no longer fits the dataset is
kept under another name.
"""
import argparse
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from asknone_hospital import clock, public_demo  # noqa: E402

WORKLOAD_DAYS = 28


def init():
    """Idempotent: a baseline and a live database built from this very dataset are left exactly as they are."""
    golden = Path(os.environ.get(public_demo.GOLDEN) or "")
    live = public_demo._live()
    if not golden.name:
        raise public_demo.DemoEnvironmentError(f"{public_demo.GOLDEN} is not set")
    golden.parent.mkdir(parents=True, exist_ok=True)
    digest = _install_source()
    for path, what in ((golden, "baseline"), (live, "live database")):
        meta = public_demo.read_meta(path)
        if path.exists() and (meta.get(public_demo.MARKER_KEY), meta.get(public_demo.DIGEST_KEY)) != (public_demo.MARKER, digest):
            if not str(meta.get(public_demo.MARKER_KEY)).startswith("public-demo-"):
                public_demo._marked(path)                         # not a demo database at all: refuse to touch it
            print(f"{what}: built from other data, kept as {public_demo.set_aside(path).name}")
    if golden.exists():
        print("baseline: already present, kept")
    else:
        _build(golden, digest)
    if live.exists():
        print("live database: already present, kept (use reset to start over)")
    else:
        print("live database: created, clock", public_demo.reset(actor="demo-init"))


def _install_source() -> str:
    """Check the supplied dataset in full and put a copy where the app reads it. Returns the digest of its content."""
    from asknone_hospital import hospital_config
    from synthetic_env import build, validate
    source = Path(os.environ.get(public_demo.SOURCE) or "")
    if not source.name:
        raise public_demo.DemoEnvironmentError(f"{public_demo.SOURCE} is not set")
    supplied = Path(os.environ.get(public_demo.PROVISION) or source)
    hospital = hospital_config.load(hospital_config.configured_path()).hospital_id
    bad = public_demo.source_problems(supplied) or [f"{c.name} ({c.detail})" for c in validate.validate_source(hospital, supplied) if not c.ok]
    if bad:
        raise public_demo.DemoEnvironmentError("the hospital source was refused: " + "; ".join(bad))

    def digest(path):
        con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            return build.content_digest(con)
        finally:
            con.close()
    want = digest(supplied)
    if not source.is_file() or digest(source) != want:
        part = source.with_suffix(".installing")
        part.unlink(missing_ok=True)                              # only ever this script's own unfinished copy
        public_demo._copy(supplied, part)
        if source.is_file():
            print("hospital source: other data, kept as", public_demo.set_aside(source).name)
        os.replace(part, source)
        print("patient dataset installed:", want[:16])
    return want


def _build(golden: Path, digest: str):
    from asknone_hospital import hospital_config
    from asknone_hospital.demo_control import SCENARIOS
    from synthetic_env import environment, operational, workload
    hospital = hospital_config.load(hospital_config.configured_path()).hospital_id
    source = Path(os.environ[public_demo.SOURCE])
    missing = {s["patient_id"] for s in SCENARIOS.values()} - set(operational.stages(hospital))
    if missing:
        raise public_demo.DemoEnvironmentError(f"scenario patients missing from the source: {sorted(missing)}")
    work = tempfile.TemporaryDirectory(prefix="asknone-demo-")    # thousands of small commits: minutes on a disk, seconds in the container's /tmp
    part = Path(work.name) / "baseline.db"
    os.environ[clock.ENV] = clock.simulation_spec(operational.AS_OF)
    env = environment.prepare(hospital, part, source)
    counts = {"patients": len(env.store.list_patients()), "days": WORKLOAD_DAYS, **workload.generate(env, WORKLOAD_DAYS)}
    public_demo.mark(part, operational.AS_OF, digest)
    placed = golden.with_suffix(".building")
    placed.unlink(missing_ok=True)                                # only ever this script's own unfinished copy
    public_demo._copy(part, placed)
    public_demo._check(placed)
    os.replace(placed, golden)
    work.cleanup()
    print("baseline built:", json.dumps({"hospital": hospital, **counts}))


def status() -> dict:
    live = public_demo._live()
    meta = public_demo._marked(live)
    con = sqlite3.connect(f"{live.resolve().as_uri()}?mode=ro", uri=True)
    try:
        count = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("patients", "conversations", "messages", "handoffs", "audit_events")}
        orphans = len(con.execute("PRAGMA foreign_key_check").fetchall())
    finally:
        con.close()
    age = public_demo.heartbeat_age()
    return {"hospital": meta["hospital_id"], "patients_from": meta.get(public_demo.PATIENTS_KEY), "reset_at": meta.get(public_demo.RESET_KEY), "clock": meta[public_demo.CLOCK_KEY], "rows": count,
            "broken_references": orphans, "worker_seconds_ago": None if age is None else round(age)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=["init", "reset", "backup", "restore", "status"])
    ap.add_argument("file", nargs="?")
    ap.add_argument("--dir", default=os.environ.get("ASKNONE_BACKUP_DIR") or "backups")
    a = ap.parse_args(argv)
    if not public_demo.requested():
        raise SystemExit(f"refused: this is not the hosted demo ({public_demo.FLAG}=1 is not set)")
    try:
        if a.command == "init":
            init()
        elif a.command == "reset":
            print("reset done, clock", public_demo.reset(actor="demo-cli"))
        elif a.command == "backup":
            print("backup written:", public_demo.backup(a.dir))
        elif a.command == "restore":
            if not a.file:
                ap.error("restore needs a backup file")
            print("restored. State before the restore:", public_demo.restore(a.file))
        else:
            print(json.dumps(status(), indent=1))
    except public_demo.DemoEnvironmentError as exc:
        raise SystemExit(f"refused: {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
