"""Shared fixtures of the multi-tenant tests: hospitals, people and stores in one real PostgreSQL database. Synthetic data only."""
import os
import secrets
import unittest
from dataclasses import replace

import psycopg
from psycopg.rows import dict_row

from asknone_hospital import hospital_config, scheduling
from asknone_hospital.auth import settings

from tests import pg_cluster

READY = os.environ.get("ASKNONE_TEST_PG_CLUSTER") or pg_cluster.binaries() is not None
needs_postgres = unittest.skipUnless(READY, "PostgreSQL programs (initdb, pg_ctl) not found: the tenant isolation tests did NOT run")
NOW = "2026-12-28T09:00:00+00:00"
_db = None


def db():
    global _db
    if _db is None:
        import atexit
        from asknone_hospital.tenancy.db import Database
        urls = pg_cluster.database()
        _db = Database(urls["app"], urls["control"], pool_size=8)
        atexit.register(_db.close)
    return _db


def new_hospital(prefix="h", active=True, patients=True, raw=None):
    """A synthetic hospital; with the eight sample patients and the mock timetable if `patients`."""
    from asknone_hospital.tenancy import platform_admin
    from asknone_hospital.tenancy.db import PgStore
    hid = f"{prefix}-{secrets.token_hex(4)}"
    if raw:
        raw = {**raw, "hospital": {**raw["hospital"], "id": hid}}
    with db().control() as con:
        platform_admin.create_tenant(con, "test", hid, f"{prefix} (synthetic)", NOW, raw=raw)
        if active:
            con.execute("UPDATE asknone.tenants SET status='ACTIVE' WHERE id=%s", (hid,))
    if patients:
        store = PgStore(db(), hid)
        store.seed_patients()
        with store.connect() as con:
            for d in scheduling.DOCTORS:
                con.execute("INSERT INTO doctors(id,name,specialty) VALUES(?,?,?)", d)
    return hid


def service():
    from asknone_hospital.tenancy.identity import Identity
    return Identity(db(), settings.auth_secret())


def operator():
    """The operator's connection (import, first administrators): not one the running service has."""
    return psycopg.connect(pg_cluster.database()["admin"], row_factory=dict_row, cursor_factory=psycopg.ClientCursor)


def approve(hid, *staff_ids):
    """Give employees the access their roles and places call for, as an import does. Tests of the approval itself never use this."""
    from asknone_hospital.tenancy.access import needed
    from asknone_hospital.tenancy.sql import TenantConnection
    with operator() as con:
        for s in staff_ids:
            for item in sorted(needed(TenantConnection(con, hid), s)):
                con.execute("INSERT INTO asknone.access_grants(tenant_id,staff_id,item,origin,granted_by,granted_at) VALUES(%s,%s,%s,'import','test',%s) "
                            "ON CONFLICT DO NOTHING", (hid, s, item, NOW))


def user(login, kind="staff"):
    from asknone_hospital.tenancy.identity import new_id
    # As the operator: the running service cannot make a platform administrator without an approved request (migration 0002).
    with operator() if kind == "platform" else db().control() as con:
        con.execute("INSERT INTO asknone.users(id,login,display_name,kind,created_at) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                    (new_id("USR"), login, login.split("@")[0], kind, NOW))
        return con.execute("SELECT id FROM asknone.users WHERE login=%s", (login,)).fetchone()["id"]


def employ(hid, login, template=None, teams=(), role_id=None, status="ACTIVE", approved=True):
    """Make `login` an employee of a hospital, straight in the database, like an import. Returns the staff id."""
    uid, staff_id = user(login), "ST-" + secrets.token_hex(4).upper()
    with db().tenant(hid, write=True) as con:
        con.execute("INSERT INTO memberships(staff_id,user_id,display_name,status,created_by,created_at,updated_at) VALUES(?,?,?,?,'test',?,?)",
                    (staff_id, uid, login.split("@")[0] + " (demo)", status, NOW, NOW))
        rid = role_id or (template and con.execute("SELECT id FROM roles WHERE template=?", (template,)).fetchone()["id"])
        if rid:
            con.execute("INSERT INTO membership_roles(staff_id,role_id,granted_by,granted_at) VALUES(?,?,'test',?)", (staff_id, rid, NOW))
        for team in teams:
            d = con.execute("SELECT id, site_id FROM departments WHERE team=?", (team,)).fetchone()
            con.execute("INSERT INTO staff_placements(staff_id,site_id,department_id) VALUES(?,?,?)", (staff_id, d["site_id"], d["id"]))
    if approved:
        approve(hid, staff_id)
    return staff_id


PASSWORD = "correct-horse-battery"      # of every test account
_hash = None


def password(login, value=PASSWORD):
    """Give an account a password, as the operator does. One hash for all test accounts: making one takes time."""
    from asknone_hospital.tenancy import passwords
    global _hash
    _hash = _hash or passwords.hash_password(PASSWORD)
    with operator() as con:
        con.execute("INSERT INTO asknone.user_passwords(user_id,password_hash,set_by,set_at) SELECT id,%s,'test',%s FROM asknone.users WHERE login=%s "
                    "ON CONFLICT (user_id) DO UPDATE SET password_hash=excluded.password_hash, claimed_by=NULL",
                    (_hash if value == PASSWORD else passwords.hash_password(value), NOW, login))


def sign_in(ident, login, hid=None, kind="staff"):
    """Through the real password check. Returns the token, inside hospital `hid` if given."""
    password(login)
    token, why = ident.sign_in_password(login, PASSWORD, kind)
    assert token, why
    return ident.enter(token, hid) if hid else token


# ---------------------------------------------------------------------------------------------- the existing tests on PostgreSQL
_paths = {}


def store_factory(db_path=None, hospital=None, clock=None):
    """Stands in for `Store(path, ...)` in an existing test: each path is its own new hospital in the shared database."""
    from asknone_hospital.tenancy.db import PgStore
    original = hospital or hospital_config.active()
    key = str(db_path or os.environ.get("ASKNONE_DB_PATH"))
    if key.startswith("postgresql:"):                     # a test reopening `store.db_path`
        _paths[key] = key.partition(":")[2]
    new = key not in _paths
    if new:
        _paths[key] = new_hospital("p", patients=False)
        with db().tenant(_paths[key], write=True) as con:
            for d in scheduling.DOCTORS:
                con.execute("INSERT INTO doctors(id,name,specialty) VALUES(?,?,?)", d)
    raw = {**original.raw, "hospital": {**original.raw["hospital"], "id": _paths[key]}}
    store = PgStore(db(), _paths[key], clock=clock, hospital=hospital_config.from_dict(raw, original.source))
    store.original = original
    if not key.endswith("conformance.db"):                # the release gate's throwaway hospital is not the test's own
        _paths["last"] = _paths[key]
    if new:
        store.seed_patients()
        store.ensure_schedule()
    return store


def staff_auth_factory(store, env=None, clock=None, auth_section=None):
    """Stands in for staff.runtime.build: the same demo directory, as memberships, roles and placements of the tenant."""
    from asknone_hospital.staff import directory
    from asknone_hospital.tenancy.identity import TenantStaffAuth, new_id
    ident = service()
    if clock:
        ident.now = clock

    class Auth(TenantStaffAuth):
        def _issue_session(self, staff_id):
            with ident.db.control() as con:
                uid = con.execute("SELECT user_id FROM asknone.memberships WHERE tenant_id=%s AND staff_id=%s", (store.tenant_id, staff_id)).fetchone()["user_id"]
                return ident._issue(con, uid, "staff", store.tenant_id, staff_id)

        def list_accounts(self, active_only=True):        # the tests look people up by the prototype's role names
            return [replace(a, roles=tuple(r.removeprefix("demo ") for r in a.roles)) for a in super().list_accounts(active_only)]

        def sync_accounts(self, accounts):
            keep = {a.staff_id for a in accounts}
            with store.connect() as con:
                for r in con.execute("SELECT staff_id FROM memberships").fetchall():
                    if r["staff_id"] not in keep:
                        con.execute("UPDATE memberships SET status='DEACTIVATED' WHERE staff_id=?", (r["staff_id"],))

    accounts, _demo = directory.load(store.original, env or {})
    with store.connect(False) as con:
        done = con.execute("SELECT 1 FROM memberships LIMIT 1").fetchone()
    if not done:
        users = {a.staff_id: user(f"{a.staff_id}@{store.tenant_id}.example".lower()) for a in accounts}
        with store.connect() as con:
            roles = {}
            for name in sorted({r for a in accounts for r in a.roles}):
                roles[name] = new_id("ROLE")
                con.execute("INSERT INTO roles(id,name,updated_at) VALUES(?,?,?)", (roles[name], f"demo {name}", NOW))
                for perm in directory.ROLE_PERMISSIONS[name]:
                    con.execute("INSERT INTO role_permissions(role_id,permission) VALUES(?,?)", (roles[name], perm))
            site = con.execute("SELECT id FROM sites").fetchone()["id"]
            depts = {}
            for a in accounts:
                con.execute("INSERT INTO memberships(staff_id,user_id,display_name,status,created_by,created_at,updated_at) VALUES(?,?,?,?,'test',?,?)",
                            (a.staff_id, users[a.staff_id], a.display_name, "ACTIVE" if a.active else "DEACTIVATED", NOW, NOW))
                for r in a.roles:
                    con.execute("INSERT INTO membership_roles(staff_id,role_id,granted_by,granted_at) VALUES(?,?,'test',?)", (a.staff_id, roles[r], NOW))
                for team in a.teams:
                    if team not in depts:
                        depts[team] = new_id("DEPT")
                        con.execute("INSERT INTO departments(id,site_id,name,team) VALUES(?,?,?,?)", (depts[team], site, "demo " + team, team))
                    con.execute("INSERT INTO staff_placements(staff_id,site_id,department_id) VALUES(?,?,?)", (a.staff_id, site, depts[team]))
        approve(store.tenant_id, *users)
    return Auth(ident, store), None


def own_id(demo_raw):
    """`demo_raw` of test_config_registry, for the hospital the running test works in."""
    def made(**changes):
        raw = demo_raw(**changes)
        raw["hospital"]["id"] = _paths["last"]
        return raw
    return made


def runtime_hospital(path, _env):
    """Stands in for config_registry.runtime_hospital: what PgStore would serve, or why it refuses."""
    from asknone_hospital.tenancy.db import PgStore
    try:
        return PgStore(db(), _paths[str(path)]).hospital, []
    except Exception as exc:
        return None, [str(exc)]


def dump(store):
    """Every value this hospital's database rows hold, as text (stands in for reading the SQLite file)."""
    from asknone_hospital.tenancy.sql import TABLES
    with store.connect(False) as con:
        # sorted: PostgreSQL returns unordered rows differently after a background vacuum, although nothing changed
        rows = [r for t in sorted(TABLES) for r in sorted(f"{t} {dict(r)}" for r in con.execute(f"SELECT * FROM {t}").fetchall())]
    assert any("PT-1001" in r for r in rows), "the dump is empty: it would prove nothing"
    return "\n".join(rows)


# ---------------------------------------------------------------------------------------------- people proved by single sign-on
ISSUER = "https://idp.test.example"
_key = None


def _keys():
    global _key
    if _key is None:
        from joserfc.jwk import RSAKey
        _key = RSAKey.generate_key(2048, parameters={"kid": "k1", "use": "sig", "alg": "RS256"})
    return _key


def sso_service(person_claim="employee_number"):
    """An Identity with single sign-on. The tokens are really signed and really checked; only the provider's two web pages are replaced."""
    from asknone_hospital.staff.oidc import OidcSettings
    from asknone_hospital.tenancy.identity import Identity
    from asknone_hospital.tenancy.sso import IdTokens

    def fetch(url):
        return {"issuer": ISSUER, "jwks_uri": f"{ISSUER}/jwks"} if url.endswith("openid-configuration") else {"keys": [_keys().as_dict(private=False)]}
    return Identity(db(), None, settings.auth_secret(), sso=IdTokens(OidcSettings(ISSUER, "asknone-test"), person_claim, fetch))


def id_token(subject, person=None, key=None, **claims):
    """What the provider issues for one account (`subject`) of one human being (`person`)."""
    import time
    from joserfc import jwt
    now = int(time.time())
    body = {"iss": ISSUER, "aud": "asknone-test", "sub": subject, "iat": now, "exp": now + 600, "nonce": secrets.token_hex(8), "name": f"{subject} (synthetic)"}
    return jwt.encode({"alg": "RS256", "kid": "k1"}, {**body, **({"employee_number": person} if person else {}), **claims}, key or _keys())


def verified(ident, login, person, hid=None, kind="staff", subject=None):
    """Link an existing login to a provider account, as the operator does, and sign in with it. Returns the token."""
    from scripts import backend_db
    subject = subject or f"sub-{login}"
    backend_db.bind_identity(db(), login, subject, ISSUER)
    token = ident.sign_in_sso(id_token(subject, person), kind)
    return ident.enter(token, hid) if hid else token
