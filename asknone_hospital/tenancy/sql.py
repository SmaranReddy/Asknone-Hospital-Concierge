"""Runs the coordination core's SQLite SQL on PostgreSQL, for ONE hospital.

`translate` does two jobs on every statement:
1. Dialect: `?` placeholders, INSERT OR IGNORE / REPLACE, rowid, lastrowid.
2. Tenant scope in the application, independent of row-level security:
   - every table that is read is replaced by a CTE of the same name holding only this hospital's rows;
   - every UPDATE and DELETE gets a tenant condition;
   - an ON CONFLICT target gets the tenant column.
   (An INSERT takes its tenant from the column default, and RLS checks it.)

Anything it does not recognise raises UnsupportedSQL. It never passes a statement through unscoped.
"""
import re
from functools import lru_cache

TENANT = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
TABLES = frozenset({
    "memberships", "sites", "departments", "wards", "staff_placements", "roles", "role_permissions", "membership_roles", "access_elevations",
    "patients", "patient_facts", "patient_placements", "care_team", "conversations", "messages", "handoffs", "audit_events", "clinical_content",
    "followups", "prep_items", "prescriptions", "doctors", "slots", "otp_challenges", "patient_delegations", "auth_sessions", "deployment_meta",
    "roster_shifts", "config_versions", "config_approvals", "config_activations", "staff_accounts", "access_requests", "access_grants",
    "effective_placements", "doctor_profiles", "patient_profiles", "appointments", "visits", "queue_tokens", "clinical_entries", "reports", "invoices",
    "notification_reads", "report_runs", "saved_reports"})
SHARED = frozenset({"permissions"})                       # the same for every hospital, holds no hospital data
SERIAL = frozenset({"messages", "audit_events", "clinical_content", "followups", "prescriptions", "slots", "patient_delegations", "roster_shifts",
                    "config_approvals", "config_activations", "staff_placements", "access_grants", "queue_tokens"})
KEYS = {"patient_facts": ("patient_id", "key"), "patient_placements": ("patient_id",), "notification_reads": ("staff_id",)}                 # for INSERT OR REPLACE
_REF = re.compile(r"\b(?:FROM|JOIN)\s+([A-Za-z_][\w.]*)", re.I)
_COMMA_JOIN = re.compile(r"\bFROM\s+[\w.]+(?:\s+(?:AS\s+)?\w+)?\s*,", re.I)
_MARK = "\x02"                                            # stands for the tenant id in a cached translation


class UnsupportedSQL(RuntimeError):
    pass


class TenantLeak(RuntimeError):
    """A row of another hospital reached this hospital's connection. Never expected: both layers must have failed."""


def _where(sql):
    """Position of the statement's own WHERE (not one inside parentheses), or -1."""
    depth = 0
    for m in re.finditer(r"[()]|\bWHERE\b", sql, re.I):
        if m.group() == "(":
            depth += 1
        elif m.group() == ")":
            depth -= 1
        elif depth == 0:
            return m.start()
    return -1


@lru_cache(maxsize=1024)
def _translate(sql):
    """(statement with _MARK for the tenant, returns the new id?), or (None, False) for a schema statement the migration has made needless."""
    text = sql.strip().rstrip(";").strip()
    literals = []

    def hide(m):
        literals.append(m.group())
        return f"\x01{len(literals) - 1}\x01"
    s = re.sub(r"'(?:[^']|'')*'", hide, text)
    if any(c in s for c in "\"\x02;") or "--" in s or "/*" in s:
        raise UnsupportedSQL(f"not a plain single statement: {text[:80]}")
    ddl = re.match(r"CREATE (?:TABLE|(?:UNIQUE )?INDEX) IF NOT EXISTS (\w+)(?: ON (\w+))?", s, re.I)
    if ddl:
        if (ddl.group(2) or ddl.group(1)) not in TABLES:
            raise UnsupportedSQL(f"a schema change belongs in a migration: {text[:80]}")
        return None, False
    if _COMMA_JOIN.search(s):
        raise UnsupportedSQL(f"use JOIN, not a comma join: {text[:80]}")
    s = re.sub(r"\browid\b", "row_seq", s, flags=re.I).replace("%", "%%").replace("?", "%s")

    verb = s.split(None, 1)[0].upper()
    returns_id = False
    if verb == "SELECT":
        target = None
    elif verb == "INSERT":
        m = re.match(r"INSERT (OR IGNORE |OR REPLACE )?INTO (\w+)\s*\(([^)]*)\)", s, re.I)
        if not m:
            raise UnsupportedSQL(f"INSERT must name its columns: {text[:80]}")
        mode, target = (m.group(1) or "").strip().upper(), m.group(2)
        columns = [c.strip() for c in m.group(3).split(",")]
        if "tenant_id" in columns:
            raise UnsupportedSQL("the hospital comes from the connection, never from a statement")
        s = f"INSERT INTO asknone.{target}({m.group(3)})" + s[m.end():]
        s = re.sub(r"\bON CONFLICT\s*\(", "ON CONFLICT(tenant_id,", s, flags=re.I)
        if mode == "OR IGNORE":
            s += " ON CONFLICT DO NOTHING"
        elif mode == "OR REPLACE":
            if target not in KEYS:
                raise UnsupportedSQL(f"INSERT OR REPLACE into {target}")
            rest = [c for c in columns if c not in KEYS[target]]
            s += f" ON CONFLICT(tenant_id,{','.join(KEYS[target])}) DO UPDATE SET " + ",".join(f"{c}=excluded.{c}" for c in rest)
        if target in SERIAL:
            s, returns_id = s + " RETURNING id", True
    elif verb in ("UPDATE", "DELETE"):
        m = re.match(r"(UPDATE|DELETE FROM) (\w+)\b", s, re.I)
        if not m:
            raise UnsupportedSQL(text[:80])
        target = m.group(2)
        if re.search(r"\btenant_id\b", s, re.I):
            raise UnsupportedSQL("the hospital comes from the connection, never from a statement")
        s = f"{m.group(1)} asknone.{target}" + s[m.end():]
        at = _where(s)
        mine = f" WHERE {target}.tenant_id='{_MARK}'"
        s = s + mine if at < 0 else s[:at].rstrip() + mine + " AND (" + s[at + 5:] + ")"
    else:
        raise UnsupportedSQL(f"{verb} is not allowed on a hospital connection")
    if target is not None and target not in TABLES:
        raise UnsupportedSQL(f"unknown table {target}")

    reads = []
    for name in _REF.findall(s):
        if name == f"asknone.{target}" and verb == "DELETE":
            continue
        if name not in TABLES | SHARED:
            raise UnsupportedSQL(f"unknown table {name}")
        if name not in reads:
            reads.append(name)
    ctes = ", ".join(f"{t} AS NOT MATERIALIZED (SELECT * FROM asknone.{t}" + ("" if t in SHARED else f" WHERE tenant_id='{_MARK}'") + ")"
                     for t in reads)
    s = (f"WITH {ctes} " if ctes else "") + s
    for i, lit in enumerate(literals):
        s = s.replace(f"\x01{i}\x01", lit.replace("%", "%%"))
    return s, returns_id


def translate(sql, tenant_id):
    if not TENANT.match(tenant_id or ""):
        raise UnsupportedSQL("no hospital for this statement")
    s, returns_id = _translate(sql)
    return (s and s.replace(_MARK, tenant_id)), returns_id


class Row(dict):
    """A row the core can read like sqlite3.Row: by column name or by position."""

    def __getitem__(self, key):
        return list(self.values())[key] if isinstance(key, int) else super().__getitem__(key)


def row_factory(tenant_id):
    def factory(cursor):
        names = [c.name for c in cursor.description or ()]

        def make(values):
            row = Row(zip(names, values))
            if row.pop("tenant_id", tenant_id) != tenant_id:
                raise TenantLeak("a row of another hospital was returned")
            row.pop("row_seq", None)
            return row
        return make
    return factory


class _Empty:
    rowcount, lastrowid = 0, None

    def fetchone(self):
        return None

    def fetchall(self):
        return []


class _Known(_Empty):
    def fetchone(self):
        return Row(found=1)


class Result:
    def __init__(self, cursor, returns_id):
        self._cursor, self.rowcount, self.lastrowid = cursor, cursor.rowcount, None
        if returns_id:
            row = cursor.fetchone()
            self.lastrowid = row["id"] if row else None

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    def __iter__(self):
        return iter(self._cursor.fetchall())


class TenantConnection:
    """What the core gets from PgStore.connect(): `execute` with SQLite SQL, inside a transaction bound to one hospital."""

    def __init__(self, con, tenant_id):
        self._con, self.tenant_id = con, tenant_id
        self._rows = row_factory(tenant_id)

    def execute(self, sql, params=()):
        if "sqlite_master" in sql:                         # roster.py asks whether its table exists; the migration made it
            return _Known() if params and params[0] in TABLES else _Empty()
        text, returns_id = translate(sql, self.tenant_id)
        if text is None:
            return _Empty()
        # PostgreSQL text cannot hold NUL (SQLite can): shown as the replacement character, never a failed message
        params = tuple(v.replace("\x00", "\ufffd") if isinstance(v, str) else v for v in params)
        return Result(self._con.cursor(row_factory=self._rows).execute(text, params), returns_id)
