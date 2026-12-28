"""A private PostgreSQL cluster for the multi-tenant tests: own data directory in the temp folder, own free port, localhost only, deleted
afterwards. It never touches a PostgreSQL service that is already running.

Needs the PostgreSQL 15+ programs (initdb, pg_ctl): from ASKNONE_PG_BIN, the PATH or the usual Windows folder. Without them the tests
SKIP and say so; a release needs a run with zero skips. ASKNONE_TEST_PG_CLUSTER=<file> shares one cluster between parallel test processes.
"""
import atexit
import glob
import json
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
_cluster = None


def binaries():
    exe = ".exe" if os.name == "nt" else ""
    found = [os.environ.get("ASKNONE_PG_BIN") or "", os.path.dirname(shutil.which("initdb") or ""),
             *sorted(glob.glob(r"C:\Program Files\PostgreSQL\*\bin"), reverse=True), *sorted(glob.glob("/usr/lib/postgresql/*/bin"), reverse=True)]
    return next((Path(d) for d in found if d and (Path(d) / f"initdb{exe}").is_file()), None)


class Cluster:
    def __init__(self):
        self.bin = binaries()
        self.dir = Path(tempfile.mkdtemp(prefix="asknone-pg-"))
        self.password = secrets.token_hex(12)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        pw = self.dir / "pw"
        pw.write_text(self.password)
        subprocess.run([self.bin / "initdb", "-D", self.dir / "data", "-U", "postgres", "-A", "scram-sha-256", f"--pwfile={pw}", "-E", "UTF8",
                        "--locale=C", "--no-sync"], check=True, stdout=subprocess.DEVNULL)
        options = f"-p {self.port} -h 127.0.0.1 -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c shared_buffers=64MB -c max_connections=80"
        if os.name != "nt":
            options += f" -k {self.dir}"
        subprocess.run([self.bin / "pg_ctl", "-D", self.dir / "data", "-w", "-l", self.dir / "log", "-o", options, "start"], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)

        self.access = {"admin_url": f"postgresql://postgres:{self.password}@127.0.0.1:{self.port}/postgres",
                       "roles": {r: secrets.token_hex(12) for r in ("asknone_owner", "asknone_app", "asknone_control")}}

    def stop(self):
        subprocess.run([self.bin / "pg_ctl", "-D", self.dir / "data", "-m", "immediate", "-w", "stop"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shutil.rmtree(self.dir, ignore_errors=True)



def access():
    """{admin_url, roles: {role: password}} of the test cluster (started on first use)."""
    global _cluster
    shared = os.environ.get("ASKNONE_TEST_PG_CLUSTER")
    if shared:
        return json.loads(Path(shared).read_text())
    if _cluster is None:
        _cluster = Cluster()
        atexit.register(_cluster.stop)
    return _cluster.access


_urls = {}


def database(name=None):
    """URLs {admin, owner, app, control} of a migrated database; by default one per test process."""
    from scripts import backend_db
    key = name or f"test_{os.getpid()}"
    if key not in _urls:
        a = access()
        _urls[key] = backend_db.bootstrap(a["admin_url"], key, a["roles"])
        backend_db.migrate(_urls[key]["owner"], "head")
    return _urls[key]


def superuser(urls):
    return psycopg.connect(urls["admin"], autocommit=True)
