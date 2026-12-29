r"""Database administration of the multi-tenant backend (ADR-022, MULTI_TENANCY.md). Synthetic data only.

    python scripts\backend_db.py bootstrap --admin-url URL --database asknone [--env-file FILE]   roles, database and passwords (once)
    python scripts\backend_db.py upgrade | downgrade --revision R --yes                             migrations (needs ASKNONE_PG_OWNER_URL)
    python scripts\backend_db.py create-platform-admin --login L --name N [--subject S]               the first two platform administrators, or recovery
    python scripts\backend_db.py bind-identity --login L --subject S                                  link an existing login to its single sign-on account
    python scripts\backend_db.py set-password --login L                                             a first or a new password (asks for it); ends that person's sessions
    python scripts\backend_db.py import-sqlite --db FILE --backups DIR [--clock SPEC]                one existing hospital database -> one tenant
    python scripts\backend_db.py load-demo --workdir DIR                                             Hospital A, Hospital B and the cloud demo as three tenants

`import-sqlite` never opens the original for writing: it takes a checked backup, upgrades a COPY, and imports that in one transaction, so
a failure leaves no hospital, patient or user behind (sequence numbers may have moved forward, which is harmless). Sign-in codes and sessions are not imported: everybody signs in again.
"""
import argparse
import getpass
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402
from psycopg import sql as pgsql  # noqa: E402
from psycopg.conninfo import conninfo_to_dict  # noqa: E402

ROLES = ("asknone_owner", "asknone_app", "asknone_control")
# In dependency order. Everything else in a SQLite file is left out on purpose: codes, sessions, staff accounts (they become
# memberships), the quarantined dataset links and the demo control tables.
TABLES = ("patients", "patient_facts", "conversations", "messages", "handoffs", "audit_events", "clinical_content", "followups", "prep_items",
          "prescriptions", "doctors", "slots", "patient_delegations", "roster_shifts")


def bootstrap(admin_url, database, passwords=None):
    """Create the three roles (new passwords each time, unless given) and the database. Returns the URLs. Never drops anything."""
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", database):
        raise SystemExit("the database name must be lower-case letters, digits and underscores")
    at = conninfo_to_dict(admin_url)
    where = f"{at['host']}:{at.get('port', 5432)}"
    urls = {"admin": f"postgresql://{at['user']}:{at.get('password', '')}@{where}/{database}"}
    with psycopg.connect(admin_url, autocommit=True) as con:
        con.execute("SELECT pg_advisory_lock(727000)")
        known = {r[0] for r in con.execute("SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)", (list(ROLES),)).fetchall()}
        for role in ROLES:
            password = (passwords or {}).get(role) or secrets.token_urlsafe(24)
            con.execute(pgsql.SQL("{} ROLE {} LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD {}").format(
                pgsql.SQL("ALTER" if role in known else "CREATE"), pgsql.Identifier(role), pgsql.Literal(password)))
            urls[role.removeprefix("asknone_")] = f"postgresql://{role}:{password}@{where}/{database}"
        if not con.execute("SELECT 1 FROM pg_database WHERE datname=%s", (database,)).fetchone():
            con.execute(pgsql.SQL("CREATE DATABASE {} OWNER asknone_owner ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C' TEMPLATE template0").format(
                pgsql.Identifier(database)))
        con.execute(pgsql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(pgsql.Identifier(database)))
        con.execute(pgsql.SQL("GRANT CONNECT ON DATABASE {} TO asknone_app, asknone_control").format(pgsql.Identifier(database)))
    return urls


def need_owner(owner_url):
    if not owner_url:                                     # an empty URL would reach whatever PostgreSQL listens on the default port
        raise SystemExit("ASKNONE_PG_OWNER_URL is not set")


def migrate(owner_url, revision, down=False):
    need_owner(owner_url)
    r = subprocess.run([sys.executable, "-m", "alembic", "downgrade" if down else "upgrade", revision], cwd=ROOT, capture_output=True, text=True,
                       env={**os.environ, "ASKNONE_PG_OWNER_URL": owner_url})
    if r.returncode:
        raise SystemExit(f"migration failed:\n{r.stderr[-2000:]}")


def backup(path, folder):
    """A consistent, checked copy (SQLite's backup API; the source is opened read-only)."""
    path, folder = Path(path), Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"{path.stem}-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{secrets.token_hex(2)}.db"
    src, dst = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True), sqlite3.connect(out)
    try:
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise SystemExit("the backup failed its integrity check")
    finally:
        src.close()
        dst.close()
    return out


def _digest(rows):
    return hashlib.sha256("\n".join(sorted(json.dumps(r, ensure_ascii=False, default=str) for r in rows)).encode()).hexdigest()


def import_sqlite(db, owner_url, path, backups, actor="import", clock_spec=None, manifest=None, admin=None, approver=None):
    """One SQLite hospital database -> one new tenant. Returns {hospital_id, backup, counts, staff}. On any error the hospital and
    the users it created are removed again."""
    from asknone_hospital import hospital_config as hc
    from asknone_hospital.staff.directory import ROLE_PERMISSIONS
    from asknone_hospital.storage import Store
    from asknone_hospital.tenancy import identity, permissions, platform_admin
    from asknone_hospital import clock as clock_mod
    need_owner(owner_url)
    with psycopg.connect(owner_url) as own:          # first of all: without it neither the sequences nor a clean-up would work
        if own.execute("SELECT current_user").fetchone()[0] != "asknone_owner":
            raise SystemExit("the import needs ASKNONE_PG_OWNER_URL (asknone_owner)")
    saved = backup(path, backups)
    work = saved.with_suffix(".upgraded.db")
    shutil.copyfile(saved, work)
    con = sqlite3.connect(work)
    con.row_factory = sqlite3.Row
    try:
        bound = con.execute("SELECT value FROM deployment_meta WHERE key='hospital_id'").fetchone()
        hospital_id = bound["value"] if bound else "demo-hospital"        # a file older than ADR-008 is the demo hospital's
    except sqlite3.OperationalError:
        hospital_id = "demo-hospital"
    finally:
        con.close()
    cfg = hc.load(manifest or ROOT / "config" / "hospitals" / hospital_id / "manifest.json")
    Store(str(work), hospital=cfg, clock=clock_mod.from_env({clock_mod.ENV: clock_spec or ""}))     # the app's own upgrade, on the copy

    src = sqlite3.connect(work)
    src.row_factory = sqlite3.Row
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    counts, new_users = {}, []
    try:
        have = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        meta = {r["key"]: r["value"] for r in src.execute("SELECT key, value FROM deployment_meta")}
        staff = [dict(r) for r in src.execute("SELECT * FROM staff_accounts WHERE hospital_id=?", (hospital_id,))] if "staff_accounts" in have else []
        if not staff:                                                      # staff sign-in was never used: take the demo directory file
            f = ROOT / "config" / "hospitals" / hospital_id / "staff_directory.json"
            staff = [{"staff_id": s["staff_id"], "display_name": s["display_name"], "roles_json": json.dumps(s["roles"]), "teams_json": json.dumps(s["teams"]),
                      "active": int(s.get("active", True))} for s in json.loads(f.read_text(encoding="utf-8"))["staff"]]
        # New rows continue after the imported numbers. Sequences are shared by all hospitals and only ever move forward, so this comes first.
        with psycopg.connect(owner_url) as own:
            for table in TABLES:
                if table in have and any(r["name"] == "id" and r["type"].upper() == "INTEGER" for r in src.execute(f"PRAGMA table_info({table})")):
                    top = src.execute(f"SELECT max(id) FROM {table}").fetchone()[0]
                    if top:
                        seq = own.execute("SELECT pg_get_serial_sequence(%s,'id')", (f"asknone.{table}",)).fetchone()[0]
                        own.execute(f"SELECT setval('{seq}', greatest((SELECT last_value FROM {seq}), {int(top)}))")
        # The hospital and its staff first, then its data; until the last step the hospital is ONBOARDING and nobody can work in it.
        with db.control() as c:
            platform_admin.create_tenant(c, actor, hospital_id, cfg.hospital_name, now, raw=cfg.raw, clock_spec=clock_spec)
        try:
            with db.tenant(hospital_id, write=True) as t:
                pg = t._con
                dept = {r["team"]: (r["site_id"], r["id"]) for r in t.execute("SELECT site_id, id, team FROM departments").fetchall()}
                roles = {}
                for name in sorted({r for s in staff for r in json.loads(s["roles_json"])}):
                    # The demo's roles as custom roles of this hospital, with what they could do until now (clinical history was part of
                    # opening a patient; bills and admission details were on every record).
                    perms = set(ROLE_PERMISSIONS[name])
                    if perms & {"patient.view_all", "patient.view_assigned"}:
                        perms |= {"clinical.view", "patient.view_admissions", "patient.view_financial"}
                    roles[name] = identity.new_id("ROLE")
                    t.execute("INSERT INTO roles(id,name,description,updated_at) VALUES(?,?,?,?)", (roles[name], f"{name} (imported)", "This hospital's role before the import", now))
                    for p in sorted(perms):
                        t.execute("INSERT INTO role_permissions(role_id,permission) VALUES(?,?)", (roles[name], p))
                for s in staff:
                    login = f"{s['staff_id'].lower()}@{hospital_id}.example"
                    uid = _user(db, login, s["display_name"], now, new_users)
                    t.execute("INSERT INTO memberships(staff_id,user_id,display_name,status,created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                              (s["staff_id"], uid, s["display_name"], "ACTIVE" if s["active"] else "DEACTIVATED", actor, now, now))
                    for r in json.loads(s["roles_json"]):
                        t.execute("INSERT INTO membership_roles(staff_id,role_id,granted_by,granted_at) VALUES(?,?,?,?)", (s["staff_id"], roles[r], actor, now))
                    for team in json.loads(s["teams_json"]):
                        t.execute("INSERT INTO staff_placements(staff_id,site_id,department_id) VALUES(?,?,?)", (s["staff_id"], *dept[team]))
                for table in TABLES:
                    if table not in have:
                        continue
                    target = {r["attname"] for r in pg.cursor(row_factory=psycopg.rows.dict_row).execute(
                        "SELECT attname FROM pg_attribute WHERE attrelid=%s::regclass AND attnum>0 AND NOT attisdropped", (f"asknone.{table}",)).fetchall()}
                    cols = [r["name"] for r in src.execute(f"PRAGMA table_info({table})")]
                    if set(cols) - target:
                        raise SystemExit(f"{table} has columns the backend does not know: {sorted(set(cols) - target)}")
                    rows = [tuple(r) for r in src.execute(f"SELECT {','.join(cols)} FROM {table} ORDER BY rowid")]
                    pg.cursor().executemany(f"INSERT INTO asknone.{table} ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))})", rows)
                    back = [tuple(r.values()) for r in t.execute(f"SELECT {','.join(cols)} FROM {table}").fetchall()]
                    if len(back) != len(rows) or _digest(back) != _digest(rows):
                        raise SystemExit(f"{table}: the imported rows differ from the source")
                    counts[table] = len(rows)
                # Until now any doctor could review any draft; the backend asks for a relationship. Written down for the drafts that wait.
                for s in staff:
                    if any("content.review" in ROLE_PERMISSIONS[r] for r in json.loads(s["roles_json"])):
                        for d in t.execute("SELECT DISTINCT patient_id FROM clinical_content WHERE status='DRAFT'").fetchall():
                            t.execute("INSERT INTO care_team(patient_id,staff_id,relationship,added_by,added_at) VALUES(?,?,?,?,?)",
                                      (d["patient_id"], s["staff_id"], "reviews this patient's draft (import)", actor, now))
                for key in ("timeline", "patient_source"):
                    if meta.get(key):
                        t.execute("INSERT INTO deployment_meta(key,value,updated_at) VALUES(?,?,?)", (key, meta[key], now))
                if admin:
                    _seat(db, t, "ST-ADMIN", permissions.ADMIN_TEMPLATE, *admin, actor, now, new_users)
                if approver:
                    _seat(db, t, "ST-APPROVER", permissions.APPROVER_TEMPLATE, *approver, actor, now, new_users)
        except BaseException:
            _forget(owner_url, hospital_id, new_users)
            raise
        record_access(owner_url, hospital_id, actor, now)          # until here nobody could open a patient: a failure leaves access closed
        if admin:
            with db.control() as c:
                c.execute("UPDATE asknone.tenants SET status='ACTIVE', status_reason='imported', updated_at=%s WHERE id=%s", (now, hospital_id))
                identity.platform_audit(c, actor, "hospital.imported", hospital_id, counts=counts)
    finally:
        src.close()
        work.unlink(missing_ok=True)
    return {"hospital_id": hospital_id, "backup": str(saved), "counts": counts, "staff": len(staff)}


def _user(db, login, name, now, created):
    """The staff user with this login; a new one is added to `created`."""
    from asknone_hospital.tenancy import identity
    with db.control() as c:
        new = c.execute("INSERT INTO asknone.users(id,login,display_name,kind,created_at) VALUES(%s,%s,%s,'staff',%s) ON CONFLICT DO NOTHING RETURNING id",
                        (identity.new_id("USR"), login, name, now)).fetchone()
        if new:
            created.append(new["id"])
            return new["id"]
        return c.execute("SELECT id FROM asknone.users WHERE login=%s AND kind='staff'", (login,)).fetchone()["id"]


def _seat(db, t, staff_id, template, login, name, actor, now, created):
    uid = _user(db, login, name, now, created)
    t.execute("INSERT INTO memberships(staff_id,user_id,display_name,status,created_by,created_at,updated_at) VALUES(?,?,?,'ACTIVE',?,?,?)",
              (staff_id, uid, name, actor, now, now))
    role = t.execute("SELECT id FROM roles WHERE template=?", (template,)).fetchone()["id"]
    t.execute("INSERT INTO membership_roles(staff_id,role_id,granted_by,granted_at) VALUES(?,?,?,?)", (staff_id, role, actor, now))


def _forget(owner_url, hospital_id, users=()):
    """Undo create_tenant, and the users made for it, after a failed import. Only for a hospital that is still ONBOARDING and holds no patient."""
    with psycopg.connect(owner_url) as own:
        order = ("config_activations", "config_approvals", "config_versions", "role_permissions", "roles", "departments", "sites")
        own.execute("SELECT 1 FROM asknone.tenants WHERE id=%s AND status='ONBOARDING' FOR UPDATE", (hospital_id,))
        for t in (*order, "patients"):
            own.execute(f"ALTER TABLE asknone.{t} NO FORCE ROW LEVEL SECURITY")
        if own.execute("SELECT 1 FROM asknone.patients WHERE tenant_id=%s LIMIT 1", (hospital_id,)).fetchone():
            raise SystemExit(f"{hospital_id} already holds patients; nothing was removed")
        for t in order:
            own.execute(f"DELETE FROM asknone.{t} WHERE tenant_id=%s", (hospital_id,))
        own.execute("DELETE FROM asknone.tenants WHERE id=%s AND status='ONBOARDING'", (hospital_id,))
        own.execute("ALTER TABLE asknone.memberships NO FORCE ROW LEVEL SECURITY")
        own.execute("DELETE FROM asknone.users u WHERE id=ANY(%s) AND NOT EXISTS (SELECT 1 FROM asknone.memberships m WHERE m.user_id=u.id) "
                    "AND NOT EXISTS (SELECT 1 FROM asknone.staff_sessions s WHERE s.user_id=u.id)", (list(users),))
        own.execute("ALTER TABLE asknone.memberships FORCE ROW LEVEL SECURITY")
        for t in (*order, "patients"):
            own.execute(f"ALTER TABLE asknone.{t} FORCE ROW LEVEL SECURITY")


def record_access(owner_url, hospital_id, by, now, staff_ids=None):
    """The patient access that imported employees already had, as approvals of origin 'import'. Needs the owner role: the running service cannot
    write such a row (migration 0002). Everything given later goes through a request."""
    from asknone_hospital.tenancy.access import needed
    from asknone_hospital.tenancy.sql import TenantConnection
    with psycopg.connect(owner_url, cursor_factory=psycopg.ClientCursor) as own:
        forced = ("memberships", "membership_roles", "roles", "role_permissions", "staff_placements", "departments", "access_grants")
        for t in forced:                                  # the owner has no policy; the lock this takes keeps everybody out until the commit
            own.execute(f"ALTER TABLE asknone.{t} NO FORCE ROW LEVEL SECURITY")
        con = TenantConnection(own, hospital_id)
        for s in staff_ids or [r["staff_id"] for r in con.execute("SELECT staff_id FROM memberships WHERE status<>'DEACTIVATED'").fetchall()]:
            for item in sorted(needed(con, s)):
                own.execute("INSERT INTO asknone.access_grants(tenant_id,staff_id,item,origin,granted_by,granted_at) VALUES(%s,%s,%s,'import',%s,%s) ON CONFLICT DO NOTHING",
                            (hospital_id, s, item, by, now))
        for t in forced:
            own.execute(f"ALTER TABLE asknone.{t} FORCE ROW LEVEL SECURITY")


def bind_identity(db, login, subject, issuer=None):
    """Link an existing login to one account at the identity provider. Operator only: it decides who can be this person."""
    from asknone_hospital.tenancy import identity
    issuer, login = issuer or (os.environ.get("ASKNONE_STAFF_OIDC_ISSUER") or "").strip(), login.strip().lower()
    if not issuer:
        raise SystemExit("ASKNONE_STAFF_OIDC_ISSUER is not set")
    with db.control() as c:
        user = c.execute("SELECT id FROM asknone.users WHERE login=%s", (login,)).fetchone()
        if not user:
            raise SystemExit("no such login")
        if c.execute("SELECT 1 FROM asknone.user_identities WHERE user_id=%s OR (issuer=%s AND subject=%s)", (user["id"], issuer, subject)).fetchone():
            raise SystemExit("this login or this subject is already linked")
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        c.execute("INSERT INTO asknone.user_identities(user_id,issuer,subject,bound_by,bound_at) VALUES(%s,%s,%s,'operator',%s)", (user["id"], issuer, subject, now))
        c.execute("UPDATE asknone.staff_sessions SET ended_at=%s, end_reason='identity_linked' WHERE user_id=%s AND ended_at IS NULL", (now, user["id"]))
        identity.platform_audit(c, "operator", "identity.linked", user_id=user["id"])


def create_platform_admin(owner_url, login, name, subject=None):
    """For the start and for recovery. Once two administrators are active, a new one needs their request and approval."""
    from asknone_hospital.tenancy import identity
    need_owner(owner_url)
    login, now = login.strip().lower(), datetime.now(timezone.utc).isoformat(timespec="seconds")
    issuer = (os.environ.get("ASKNONE_STAFF_OIDC_ISSUER") or "").strip()
    if subject and not issuer:
        raise SystemExit("ASKNONE_STAFF_OIDC_ISSUER is not set")
    with psycopg.connect(owner_url) as c:
        c.execute("SELECT pg_advisory_xact_lock(727006)")
        if c.execute("SELECT count(*) FROM asknone.users WHERE kind='platform' AND status='ACTIVE'").fetchone()[0] >= 2:
            raise SystemExit("two platform administrators are active: one of them requests the new one, the other approves")
        if c.execute("SELECT 1 FROM asknone.users WHERE login=%s", (login,)).fetchone():
            raise SystemExit("this login exists")
        uid = identity.new_id("USR")
        c.execute("INSERT INTO asknone.users(id,login,display_name,kind,created_at) VALUES(%s,%s,%s,'platform',%s)", (uid, login, name, now))
        if subject:
            c.execute("INSERT INTO asknone.user_identities(user_id,issuer,subject,bound_by,bound_at) VALUES(%s,%s,%s,'operator',%s)", (uid, issuer, subject, now))
        identity.platform_audit(c, "operator", "platform_admin.created", user_id=uid)
    return uid


def set_password(owner_url, login, password=None):
    """Give a login a password, or replace a lost one. Operator only. Returns the password if it was made up here. Ends the person's sessions."""
    from asknone_hospital.auth import settings
    from asknone_hospital.tenancy import identity, passwords
    if settings.is_production():
        raise SystemExit("password sign-in is for synthetic demos only; production needs single sign-on")
    need_owner(owner_url)
    made, now = None if password else passwords.new_password(), datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        hashed = passwords.hash_password(password or made)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    with psycopg.connect(owner_url) as c:
        user = c.execute("SELECT id FROM asknone.users WHERE login=%s", (login.strip().lower(),)).fetchone()
        if not user:
            raise SystemExit("no such login")
        if c.execute("SELECT 1 FROM asknone.user_identities WHERE user_id=%s", user).fetchone():
            raise SystemExit("this login uses single sign-on")
        c.execute("INSERT INTO asknone.user_passwords(user_id,password_hash,set_by,set_at) VALUES(%s,%s,'operator',%s) ON CONFLICT (user_id) DO UPDATE SET "
                  "password_hash=excluded.password_hash, claimed_by=NULL, set_by=excluded.set_by, set_at=excluded.set_at", (user[0], hashed, now))
        c.execute("UPDATE asknone.staff_sessions SET ended_at=%s, end_reason='password_changed' WHERE user_id=%s AND ended_at IS NULL", (now, user[0]))
        identity.platform_audit(c, "operator", "password.set", user_id=user[0])
    return made


def load_demo(db, owner_url, workdir, hospitals=("hospital-a-low-maturity", "hospital-b-advanced", "hospital-cloud-demo"), sources=None):
    """Build each synthetic hospital's SQLite database exactly as its demo does, then import it. All on the same simulation clock rule."""
    from unittest import mock
    from asknone_hospital import clock as clock_mod
    from synthetic_env import build, environment, operational
    out, sources = [], Path(sources or build.OUT_DIR)
    spec = clock_mod.simulation_spec(operational.AS_OF)
    for h in hospitals:
        path = Path(workdir) / f"{h}.db"
        if path.exists():
            raise SystemExit(f"{path} exists; use a new folder")
        path.parent.mkdir(parents=True, exist_ok=True)
        with mock.patch.dict(os.environ, {clock_mod.ENV: spec}):
            environment.prepare(h, path, sources / f"{h}.sqlite")
        out.append(import_sqlite(db, owner_url, path, Path(workdir) / "backups", clock_spec=spec, admin=(f"admin@{h}.example", "Hospital Admin (demo)"),
                                 approver=(f"approver@{h}.example", "Access Approver (demo)")))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["bootstrap", "upgrade", "downgrade", "create-platform-admin", "bind-identity", "set-password", "import-sqlite", "load-demo"])
    for flag in ("--admin-url", "--database", "--env-file", "--revision", "--login", "--name", "--db", "--backups", "--clock", "--workdir", "--subject"):
        ap.add_argument(flag)
    ap.add_argument("--yes", action="store_true", help="downgrade: yes, remove what the revision added, with its data")
    a = ap.parse_args(argv)

    def need(*names):
        missing = [n for n in names if not getattr(a, n.replace("-", "_"))]
        if missing:
            ap.error(f"{a.command} needs {', '.join('--' + m for m in missing)}")
    if a.command == "bootstrap":
        need("admin-url", "database")
        urls = bootstrap(a.admin_url, a.database)
        lines = [f"ASKNONE_PG_{k.upper()}_URL={urls[k]}" for k in ("owner", "app", "control")]
        if a.env_file:
            with open(a.env_file, "x", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
            print(f"Connection settings (secrets) written to {a.env_file}. Keep it out of Git; the owner URL is for migrations only.")
        else:
            print("\n".join(lines))
        return 0
    owner = os.environ.get("ASKNONE_PG_OWNER_URL") or ""
    if a.command in ("upgrade", "downgrade"):
        if a.command == "downgrade":
            need("revision")
            if not a.yes:
                ap.error("a downgrade deletes data; back up with pg_dump, then add --yes")
        migrate(owner, a.revision or "head", down=a.command == "downgrade")
        print("done")
        return 0
    from asknone_hospital.tenancy.db import Database
    db = Database.from_env()
    try:
        if a.command == "create-platform-admin":
            need("login", "name")
            print(create_platform_admin(owner, a.login, a.name, a.subject))
        elif a.command == "bind-identity":
            need("login", "subject")
            bind_identity(db, a.login, a.subject)
            print("linked")
        elif a.command == "set-password":
            need("login")
            made = set_password(owner, a.login, getpass.getpass("New password (empty: make one up): ") or None)
            print(f"Password: {made}" if made else "done")
        elif a.command == "import-sqlite":
            need("db", "backups")
            print(json.dumps(import_sqlite(db, owner, a.db, a.backups, clock_spec=a.clock, admin=None), indent=1))
            print("The hospital is ONBOARDING: assign its first administrator, then activate it.")
        else:
            need("workdir")
            print(json.dumps(load_demo(db, owner, a.workdir), indent=1))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
