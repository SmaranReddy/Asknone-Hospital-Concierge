"""PostgreSQL connections and PgStore, the coordination Store of ONE hospital in the shared database (ADR-022).

Two connection pools, two database roles:
- app (asknone_app): hospital data. Every transaction names its hospital with a transaction-local setting, which PostgreSQL drops at
  COMMIT or ROLLBACK, so a pooled connection cannot carry it into the next request. Row-level security enforces it.
- control (asknone_control): sign-in, the hospital registry, platform administration. No privilege on patient data.

Writes of one hospital run one after another (an advisory lock), as in SQLite, because the core's read-then-write rules (duplicate
requests, one accept wins, code attempts) were written and tested for that. Hospitals do not wait for each other.
"""
import os
import threading
from collections import defaultdict
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .. import clock as clock_mod, config_registry, scheduling
from ..storage import Store
from .sql import TENANT, TenantConnection

APP_URL, CONTROL_URL, OWNER_URL = "ASKNONE_PG_APP_URL", "ASKNONE_PG_CONTROL_URL", "ASKNONE_PG_OWNER_URL"
LOCK_TIMEOUT = "15s"
_LOCAL = threading.local()                                # the open transaction of this thread, per store
_WRITERS = defaultdict(threading.Lock)                    # one writer per hospital per process, so a busy hospital cannot use up the pool


class BackendError(RuntimeError):
    pass


class TenantUnavailable(PermissionError):
    """No such hospital, or it is suspended or deactivated. The two are not told apart to a caller."""


def _reset(con):
    con.execute("RESET ALL")
    con.commit()


class Database:
    def __init__(self, app_url, control_url, pool_size=10):
        kw = {"min_size": 1, "max_size": pool_size, "timeout": 20, "open": True, "reset": _reset}
        self.app = ConnectionPool(app_url, kwargs={"cursor_factory": psycopg.ClientCursor}, name="app", **kw)
        self.control_pool = ConnectionPool(control_url, kwargs={"row_factory": dict_row}, name="control", **kw)
        try:
            self._check_roles()
        except Exception:
            self.close()
            raise

    @classmethod
    def from_env(cls, env=None):
        env = env if env is not None else os.environ
        missing = [k for k in (APP_URL, CONTROL_URL) if not (env.get(k) or "").strip()]
        if missing:
            raise BackendError(f"not set: {', '.join(missing)}")
        return cls(env[APP_URL], env[CONTROL_URL])

    def _check_roles(self):
        """Refuse to serve on a role that row-level security does not bind: superuser, BYPASSRLS, or an owner of the tables."""
        for name, pool in (("app", self.app), ("control", self.control_pool)):
            with pool.connection() as con:
                r = con.cursor(row_factory=dict_row).execute(
                    "SELECT rolname, rolsuper OR rolbypassrls OR rolcreaterole OR EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid="
                    "c.relnamespace WHERE n.nspname='asknone' AND pg_has_role(current_user, c.relowner, 'USAGE')) AS unsafe, "
                    "pg_has_role(current_user, 'asknone_control', 'USAGE') AS control FROM pg_roles WHERE rolname=current_user").fetchone()
            if r["unsafe"]:
                raise BackendError(f"the {name} connection uses {r['rolname']!r}, which row-level security does not bind")
            if r["control"] != (name == "control"):
                raise BackendError(f"the {name} connection uses the wrong role ({r['rolname']!r})")

    def close(self):
        self.app.close()
        self.control_pool.close()

    @contextmanager
    def control(self):
        with self.control_pool.connection() as con, con.transaction():
            yield con

    @contextmanager
    def tenant(self, tenant_id, write):
        """One transaction as asknone_app, bound to one hospital."""
        if not isinstance(tenant_id, str) or not TENANT.match(tenant_id):
            raise TenantUnavailable("no hospital")
        try:
            with self.app.connection() as con, con.transaction():
                con.execute("SELECT set_config('app.tenant_id', %s, true), set_config('lock_timeout', %s, true)", (tenant_id, LOCK_TIMEOUT))
                if write:
                    con.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 727002))", (tenant_id,))
                else:
                    con.execute("SET TRANSACTION READ ONLY")
                con.execute("SELECT asknone.current_tenant()")                    # unknown or suspended: stop before any statement
                yield TenantConnection(con, tenant_id)
        except psycopg.errors.InsufficientPrivilege as exc:
            if "tenant context" in str(exc):
                raise TenantUnavailable("this hospital is not available") from None
            raise


class PgStore(Store):
    """`Store` on the shared database, fixed to one hospital for its whole life. Everything but the storage engine is inherited."""

    def __init__(self, db: Database, tenant_id: str, clock=None, hospital=None):
        self.db, self.tenant_id, self.last_error = db, tenant_id, ""
        self.db_path = f"postgresql:{tenant_id}"          # cache keys (insights.cached_build) must differ per hospital
        self.hospital = hospital or self._active_config()
        with db.control() as con:
            row = con.execute("SELECT synthetic, clock_spec FROM asknone.tenants WHERE id=%s", (tenant_id,)).fetchone()
        self.synthetic = row["synthetic"]
        self.clock = clock or clock_mod.from_env({clock_mod.ENV: row["clock_spec"] or ""})
        meta = self.deployment_meta()
        if meta.get("timeline") != self.clock.mode:
            self.bind_timeline()
        if meta.get("config_fingerprint") != self.hospital.fingerprint:
            self.bind_hospital()

    def _active_config(self):
        with self.connect(False) as con:
            act = config_registry.active_row(con, self.tenant_id)
            row = act and con.execute("SELECT * FROM config_versions WHERE fingerprint=?", (act["fingerprint"],)).fetchone()
            approved = row and any(a["decision"] == "APPROVE" for a in config_registry.approvals(con, row["fingerprint"]))
        if not row or row["status"] != "APPROVED" or not approved:
            raise BackendError(f"{self.tenant_id} has no approved, active configuration")
        cfg = config_registry._row_config(row)            # re-hashes the content: a changed row is refused
        if cfg.hospital_id != self.tenant_id:
            raise BackendError("the active configuration belongs to another hospital")
        return cfg

    @contextmanager
    def connect(self, write: bool = True):
        open_ = getattr(_LOCAL, "open", None)
        if open_ is not None:                             # a helper called inside a transaction reads through the same one
            tenant_id, con, writable = open_
            if tenant_id != self.tenant_id or (write and not writable):
                raise BackendError("a write, or another hospital, inside an open transaction")
            yield con
            return
        lock = _WRITERS[self.tenant_id] if write else None
        if lock and not lock.acquire(timeout=20):
            raise BackendError("this hospital is busy; try again")
        try:
            with self.db.tenant(self.tenant_id, write) as con:
                _LOCAL.open = (self.tenant_id, con, write)
                try:
                    yield con
                finally:
                    _LOCAL.open = None
        finally:
            if lock:
                lock.release()

    # ------------------------------------------------------------------ what a shared database must not inherit
    def init_db(self):
        raise BackendError("the schema comes from the migrations")

    def reset_demo_data(self):
        raise BackendError("the shared database is never reset")

    def ensure_schedule(self, now=None) -> int:
        """The MOCK timetable, only for synthetic hospitals that were given the mock doctors. Other hospitals have no invented slots."""
        if not self.synthetic:
            return 0
        from . import bookings
        added = bookings.fill(self, now)                  # doctors with recorded hours (ADR-024): their own timetable, nothing invented
        with self.connect(False) as con:
            mock = {d["id"] for d in con.execute("SELECT id FROM doctors").fetchall()} & {x[0] for x in scheduling.DOCTORS}
        if not mock:
            return added
        with self.connect() as con:
            rows = [(d["id"], sl["start_at"], "booked" if sl["pre_booked"] else "free")
                    for d in con.execute("SELECT id FROM doctors").fetchall() if d["id"] in {x[0] for x in scheduling.DOCTORS}
                    for day in scheduling.window(now or self.now()) for sl in scheduling.day_slots(d["id"], day)]
            if not rows:
                return 0
            return con.execute(f"INSERT OR IGNORE INTO slots(doctor_id,start_at,status) VALUES {','.join(['(?,?,?)'] * len(rows))}",
                               [v for r in rows for v in r]).rowcount
