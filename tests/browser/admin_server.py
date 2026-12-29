r"""Local harness for the administration screens (ADR-023): a private PostgreSQL, the API, the admin app and the test identity provider.

    .venv\Scripts\python tests\browser\admin_server.py --workdir <scratch dir outside the repo> [--minutes 30]
    py -3.10 tests\browser\admin_smoke.py http://localhost:8510 <workdir> <screenshot dir>
    py -3.10 tests\browser\admin_workflows.py http://localhost:8510 <screenshot dir> platform|hospital

Everything is synthetic, local and thrown away at the end: Hospital A and Hospital B are loaded into a fresh temporary cluster, and people sign in
at the TEST identity provider (tests/oidc_test_idp.py), which also says which human an account belongs to. This is the only way to see an
approval succeed today, because demo codes prove no person. Stops when <workdir>/stop appears or after --minutes.
"""
import argparse
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tests import oidc_test_idp, pg_cluster  # noqa: E402

IDP, API, APP = 8790, 8800, 8510
A, B = "hospital-a-low-maturity", "hospital-b-advanced"
PEOPLE = {   # account at the test provider: (label, login at AskNone or None, employee number)
    "root-one": ("Platform administrator one", "root-one@asknone.example", "AN-1"), "root-two": ("Platform administrator two", "root-two@asknone.example", "AN-2"),
    "root-three": ("Platform administrator three (not invited yet)", None, "AN-3"),
    "admin-a": ("Hospital A administrator", f"admin@{A}.example", "HA-1"), "approver-a": ("Hospital A access approver", f"approver@{A}.example", "HA-2"),
    "admin-a-second": ("SECOND account of Hospital A's administrator", None, "HA-1"), "doctor-a": ("New doctor of Hospital A (not invited yet)", None, "HA-3"),
    "admin-b": ("Hospital B administrator", f"admin@{B}.example", "HB-1"),
    **{f"spare-{i}": (f"Spare account {i} (not invited yet)", None, f"SP-{i}") for i in range(1, 6)}}      # for admin_workflows.py


def wait(url):
    for _ in range(90):
        try:
            if requests.get(url, timeout=1).ok:
                return
        except requests.RequestException:
            time.sleep(0.5)
    raise SystemExit(f"{url} did not start; see the logs in the workdir")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--minutes", type=int, default=30)
    a = ap.parse_args()
    work = Path(a.workdir).resolve()
    if ROOT in work.parents or work == ROOT:
        sys.exit("--workdir must be outside the repository (it holds generated secrets)")
    work.mkdir(parents=True, exist_ok=True)
    os.environ["ASKNONE_DB_PATH"] = str(work / "unused.db")               # nothing here may reach data/asknone_demo.db
    from asknone_hospital.tenancy.db import Database
    from scripts import backend_db
    oidc_test_idp.USERS.clear()
    for key, (label, _login, number) in PEOPLE.items():
        oidc_test_idp.USERS[key] = (f"{label} (synthetic)", f"sub-{key}", None)
        oidc_test_idp.PERSONS[key] = number
    client_secret = secrets.token_urlsafe(24)
    provider, idp = oidc_test_idp.serve(IDP, "asknone-test", client_secret, [f"http://localhost:{APP}/oauth2callback"])
    threading.Thread(target=idp.serve_forever, daemon=True).start()
    cluster, procs, logs = pg_cluster.Cluster(), [], []
    try:
        access = cluster.access
        urls = backend_db.bootstrap(access["admin_url"], "asknone_admin", access["roles"])
        backend_db.migrate(urls["owner"], "head")
        os.environ["ASKNONE_STAFF_OIDC_ISSUER"] = provider.issuer
        for key in ("root-one", "root-two"):
            backend_db.create_platform_admin(urls["owner"], PEOPLE[key][1], f"{PEOPLE[key][0]} (demo)", f"sub-{key}")
        db = Database(urls["app"], urls["control"], pool_size=4)
        backend_db.load_demo(db, urls["owner"], work / f"load-{secrets.token_hex(3)}", hospitals=(A, B))
        for key in ("admin-a", "approver-a", "admin-b"):
            backend_db.bind_identity(db, PEOPLE[key][1], f"sub-{key}")
        db.close()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("ASKNONE_", "AUTHLIB_"))} | {"ASKNONE_NO_DOTENV": "1", "ASKNONE_DB_PATH": str(work / "unused.db")}
        api_env = env | {"ASKNONE_PG_APP_URL": urls["app"], "ASKNONE_PG_CONTROL_URL": urls["control"], "ASKNONE_BACKEND_AUTH": "oidc", "ASKNONE_STAFF_OIDC_ISSUER": provider.issuer,
                         "ASKNONE_STAFF_OIDC_CLIENT_ID": "asknone-test", "ASKNONE_STAFF_OIDC_PERSON_CLAIM": "employee_number", "ASKNONE_AUTH_SECRET": secrets.token_urlsafe(32),
                         "ASKNONE_SYNTHETIC_SOURCE_DIR": str(ROOT / "data" / "synthetic" / "sources"), "ASKNONE_USE_LLM": "0"}
        secrets_file = work / "secrets-admin.toml"
        secrets_file.write_text(f'[auth]\nredirect_uri = "http://localhost:{APP}/oauth2callback"\ncookie_secret = "{secrets.token_urlsafe(32)}"\nclient_id = "asknone-test"\n'
                                f'client_secret = "{client_secret}"\nserver_metadata_url = "{provider.issuer}/.well-known/openid-configuration"\nexpose_tokens = "id"\n', encoding="utf-8")
        for name, cmd, e in (("api", ["-m", "uvicorn", "asknone_hospital.tenancy.api:from_env", "--factory", "--port", str(API), "--log-level", "warning"], api_env),
                             ("app", ["-m", "streamlit", "run", "admin_app.py", "--server.port", str(APP), "--server.headless", "true", "--theme.base", "light", "--theme.primaryColor", "#0b4db5", "--secrets.files", str(secrets_file)],
                              env | {"ASKNONE_BACKEND_URL": f"http://127.0.0.1:{API}"})):
            logs.append(open(work / f"{name}.log", "w", encoding="utf-8"))
            procs.append(subprocess.Popen([sys.executable, *cmd], cwd=ROOT, env=e, stdout=logs[-1], stderr=logs[-1]))
        wait(f"http://127.0.0.1:{API}/healthz")
        wait(f"http://localhost:{APP}/_stcore/health")
        (work / "ready").write_text("ready")
        print(f"READY http://localhost:{APP}  accounts: {', '.join(PEOPLE)}", flush=True)
        end = time.time() + a.minutes * 60
        while time.time() < end and not (work / "stop").exists() and all(p.poll() is None for p in procs):
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            p.wait(timeout=20)
        idp.shutdown()
        cluster.stop()
        for f in logs:
            f.close()


if __name__ == "__main__":
    main()
