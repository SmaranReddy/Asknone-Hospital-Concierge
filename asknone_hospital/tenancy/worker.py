"""The scheduled jobs of every hospital, one hospital at a time (ADR-022).

Each hospital gets its own PgStore, so its jobs run inside its own tenant context, configuration and clock, and cannot see another
hospital's rows. A failure in one hospital is reported and does not stop the others. Several workers may run: a hospital that another
worker is already serving is skipped. Suspended hospitals are not served.
"""
from datetime import datetime, timezone

from .. import workflow
from .db import PgStore


def active_hospitals(db):
    with db.control() as con:
        return [r["id"] for r in con.execute("SELECT id FROM asknone.tenants WHERE status='ACTIVE' ORDER BY id").fetchall()]


def tick(db, hospital_id, now=None):
    """One scheduler tick of one hospital: SLA escalation, follow-ups, bill check. None if another worker has it. Counts only."""
    with db.control() as con:                             # held until this hospital is done; released by PostgreSQL if the worker dies
        if not con.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 727004)) AS mine", (hospital_id,)).fetchone()["mine"]:
            return None
        store = PgStore(db, hospital_id)
        res = workflow.run_all(store, now or store.now())
        out = {"hospital_id": hospital_id, **{k: len(v) if isinstance(v, (list, tuple)) else v for k, v in res.items()}}
        store.audit(None, None, None, "worker", "worker.tick", out)
        return out


def run_once(db, now=None):
    out = []
    for hospital_id in active_hospitals(db):
        try:
            res = tick(db, hospital_id, now)
        except Exception as exc:                          # reported by class only: a message could quote a record
            res = {"hospital_id": hospital_id, "error": exc.__class__.__name__}
        if res:
            out.append({"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), **res})
    return out
