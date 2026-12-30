r"""Starts the hospital demo on this computer: a private PostgreSQL, the migrations, the synthetic data, the website and the staff dashboard (ADR-024).

    python scripts\hospital_demo.py                    http://127.0.0.1:8800/h/maa-ent-hospitals  and  http://127.0.0.1:8800/staff
    python scripts\hospital_demo.py --fresh            a new, clean demo database (the old one stays on disk)
    python scripts\hospital_demo.py --at 10:05         a new database whose clock starts at 10:05 today: a morning clinic at any time of day

Needs PostgreSQL 15 or newer to be INSTALLED (its programs; the service need not run and is never touched), or --admin-url of a server used for
nothing else of AskNone. Data and generated passwords live outside the repository, in --home (default: %LOCALAPPDATA%\AskNone\hospital-demo).
Staff sign in with a user ID and the public demo password of DEMO_RUNBOOK.md. The chat opens the example patient without a code (--patient-codes switches the codes on). Ctrl+C stops everything; the data is kept for the next start. Synthetic data only; refuses production.
"""
import argparse
import glob
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
ROLES = ("asknone_owner", "asknone_app", "asknone_control")
IST = timezone(timedelta(hours=5, minutes=30))


def default_home():
    base = os.environ.get("LOCALAPPDATA") if os.name == "nt" else os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base or Path.home()) / "AskNone" / "hospital-demo"


def programs():
    exe = ".exe" if os.name == "nt" else ""
    found = [os.environ.get("ASKNONE_PG_BIN") or "", os.path.dirname(shutil.which("initdb") or "")]
    for pattern in (r"C:\Program Files\PostgreSQL\*\bin", "/usr/lib/postgresql/*/bin", "/opt/homebrew/opt/postgresql@*/bin", "/usr/local/opt/postgresql@*/bin"):
        found += sorted(glob.glob(pattern), key=lambda p: [int(n) for n in re.findall(r"\d+", p)], reverse=True)
    for d in found:
        if d and (Path(d) / f"initdb{exe}").is_file():
            version = int(re.search(r"(\d+)", subprocess.run([Path(d) / f"initdb{exe}", "--version"], capture_output=True, text=True).stdout.split(")")[-1]).group(1))
            if version >= 15:
                return Path(d)
    sys.exit("PostgreSQL 15 or newer was not found. Install it (https://www.postgresql.org/download/), or set ASKNONE_PG_BIN to its bin folder, or use --admin-url.")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def lock(home):
    """Held by the running demo; the operating system releases it even after a crash."""
    f = open(home / "lock", "a+")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("This demo is already running in another window.")
    return f


class Server:
    """A PostgreSQL of its own: own folder, own port, this computer only."""
    def __init__(self, home, conf):
        self.bin, self.data, self.log = programs(), home / "pg", home / "postgres.log"
        if not (self.data / "PG_VERSION").is_file():
            conf["pg_password"] = secrets.token_hex(16)
            pw = home / "pw"
            pw.write_text(conf["pg_password"])
            try:
                self._run("initdb", "-D", self.data, "-U", "postgres", "-A", "scram-sha-256", f"--pwfile={pw}", "-E", "UTF8", "--locale=C")
            finally:
                pw.unlink()
        if subprocess.run([self.bin / "pg_ctl", "-D", self.data, "status"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            self.stop()                                   # left behind by a window that was closed without Ctrl+C: only one launcher holds the lock
        port = free_port()
        options = f"-p {port} -h 127.0.0.1" + ("" if os.name == "nt" else f" -k {home}")
        # After a window closed without Ctrl+C the server repairs itself first: 75 s were seen with many old demo databases, and pg_ctl gives up after 60.
        self._run("pg_ctl", "-D", self.data, "-w", "-t", "600", "-l", self.log, "-o", options, "start")
        self.url = f"postgresql://postgres:{conf['pg_password']}@127.0.0.1:{port}/postgres"

    def _run(self, name, *args):
        r = subprocess.run([self.bin / name, *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode:
            sys.exit(f"PostgreSQL: {name} failed. See {self.log}")

    def stop(self):
        subprocess.run([self.bin / "pg_ctl", "-D", self.data, "-m", "fast", "-w", "stop"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def urls_for(admin_url, conf, database):
    from scripts import backend_db
    import psycopg
    if "roles" not in conf:
        with psycopg.connect(admin_url) as c:
            if c.execute("SELECT 1 FROM pg_roles WHERE rolname = ANY(%s)", (list(ROLES),)).fetchone():
                sys.exit("This server already has AskNone roles from somewhere else. Their passwords would be replaced, so nothing was changed. Use the private server (no --admin-url).")
        conf["roles"] = {r: secrets.token_hex(16) for r in ROLES}
    return backend_db.bootstrap(admin_url, database, conf["roles"])


def jobs(db, stop, every=30):
    """The scheduled work of a real installation (scripts/tenant_worker.py): requests nobody answers in time go to the next person."""
    from asknone_hospital.tenancy import worker
    while not stop.wait(every):
        try:
            for r in worker.run_once(db):
                if "error" in r:
                    print(f"Scheduled work failed: {r['hospital_id']}, {r['error']}", flush=True)
        except Exception as exc:                          # by class only; the next tick tries again
            print(f"Scheduled work failed: {exc.__class__.__name__}", flush=True)


def banner(base, seeded):
    from scripts.seed_hospital_demo import PLATFORM_ADMIN, fixture
    line = "=" * 100
    print(f"\n{line}\n  SYNTHETIC DEMO DATA — NOT REAL PATIENT RECORDS\n{line}")
    print(f"  Staff dashboard      {base}/staff")
    print(f"  Intelligence         {base}/staff#/intelligence")
    for h, now in seeded.items():
        print(f"  Website and chat     {base}/h/{h}    (hospital time {now:%a %d %b %Y %H:%M})")
    print("\n  Staff sign in with a user ID and the public demo password: see DEMO_RUNBOOK.md, \"Accounts\".\n\n  User IDs")
    for h in seeded:
        for s in fixture(h)["staff"]:
            print(f"    {s['login']:<34} {s['template'].replace('_', ' '):<24} {s['name']}")
    print(f"    {PLATFORM_ADMIN[0]:<34} {'platform administrator':<24} (admin_app.py only: no access to patients)")
    print("\n  The chat on the MAA ENT website opens as Mrs. Kavitha R (ENT0345678), without a code. \"Change\" takes another patient: +1 312 555 0102 … 0124.")
    print(f"\n  Ctrl+C stops the demo. The data is kept.\n{line}\n", flush=True)


def main():
    ap = argparse.ArgumentParser(description="AskNone hospital demo (synthetic data)")
    ap.add_argument("--home", type=Path, default=default_home())
    ap.add_argument("--port", type=int, default=8800)
    ap.add_argument("--fresh", action="store_true", help="start a new demo database; the old one is kept")
    ap.add_argument("--at", metavar="HH:MM", help="a new demo database on a simulated clock that starts at this time today")
    ap.add_argument("--admin-url", help="use this PostgreSQL server instead of a private one")
    ap.add_argument("--patient-codes", action="store_true", help="patients of the website chat sign in with a one-time code from this window, instead of being shown at once")
    ap.add_argument("--no-history", action="store_true", help="a new demo database without the generated weeks of requests, appointments and bills that Intelligence reports on")
    ap.add_argument("--code-file", help="for automated browser checks only: also write one-time codes to this file")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    home = a.home.resolve()
    if home == ROOT or ROOT in home.parents:
        sys.exit("--home must be outside the repository: it holds the database and generated passwords")
    if a.at and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", a.at):
        sys.exit("--at needs a time such as 10:05")
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", a.port)) == 0:
            sys.exit(f"Port {a.port} is in use. Close the other program or choose another one with --port.")
    home.mkdir(parents=True, exist_ok=True)
    held = lock(home)                                     # noqa: F841 - kept open until the end
    file = home / "settings.json"
    conf = json.loads(file.read_text()) if file.is_file() else {"auth_secret": secrets.token_urlsafe(32)}

    # The demo decides its own settings: no .env file, no Claude, and never the older demo's database file.
    for k in [k for k in os.environ if k.startswith("ASKNONE_") and k != "ASKNONE_PG_BIN"]:
        del os.environ[k]
    os.environ.update({"ASKNONE_NO_DOTENV": "1", "ASKNONE_USE_LLM": "0", "ASKNONE_DB_PATH": str(home / "unused.db"), "ASKNONE_AUTH_SECRET": conf["auth_secret"], "ASKNONE_BACKEND_AUTH": "demo"})
    if not a.patient_codes:                               # the chat shows the example patient at once (ADR-026)
        os.environ["ASKNONE_DEMO_PICKER"] = "1"
    if a.code_file:
        os.environ["ASKNONE_DEV_OTP_OUTBOX"] = a.code_file

    private = None
    try:
        if a.admin_url:
            admin = a.admin_url
        else:
            print("Starting the private database …", flush=True)
            private = Server(home, conf)
            admin = private.url
        file.write_text(json.dumps(conf))                 # before anything uses the passwords
        now = datetime.now(IST)
        # "+intel": since AskNone Intelligence (ADR-027). An older demo database has other accounts and no history; it stays on disk, unused.
        kind, names = "at+intel" if a.at else "live+intel", conf.setdefault("databases", {})
        if a.fresh or a.at or kind not in names:          # a simulated clock starts once, with its database: --at always means a new one
            names[kind] = f"demo_{kind.partition('+')[0]}_{now:%Y%m%d%H%M%S}"
        urls = urls_for(admin, conf, names[kind])
        file.write_text(json.dumps(conf))
        from asknone_hospital import clock
        from asknone_hospital.scheduling import to_local
        from asknone_hospital.tenancy.db import Database, PgStore
        from scripts import backend_db, seed_hospital_demo
        print("Preparing the database and the synthetic data …", flush=True)
        backend_db.migrate(urls["owner"], "head")
        os.environ.update({"ASKNONE_PG_APP_URL": urls["app"], "ASKNONE_PG_CONTROL_URL": urls["control"]})
        spec = clock.simulation_spec(now.replace(hour=int(a.at[:2]), minute=int(a.at[3:]), second=0, microsecond=0)) if a.at else None
        db = Database(urls["app"], urls["control"], pool_size=4)
        seeded = seed_hospital_demo.seed(db, urls["owner"], clock_spec=spec, history=not a.no_history)
        clocks = {h: to_local(PgStore(db, h).now()) for h in seeded}
        db.close()
        import uvicorn
        from asknone_hospital.tenancy.api import from_env
        app = from_env()
        banner(f"http://127.0.0.1:{a.port}", clocks)
        stop = threading.Event()
        work = threading.Thread(target=jobs, args=(app.state.db, stop), daemon=True)
        work.start()
        try:
            uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")
        finally:
            stop.set()
            work.join(20)
    finally:
        if private:
            print("Stopping the private database …", flush=True)
            private.stop()


if __name__ == "__main__":
    main()
