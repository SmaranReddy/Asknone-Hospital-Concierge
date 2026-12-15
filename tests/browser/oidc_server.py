"""Local harness for the browser checks: the test identity provider plus AskNone, with per-run secrets (ADR-009).

    .venv\\Scripts\\python tests\\browser\\oidc_server.py --app all:8765 --app staff:8767 --workdir <scratch dir>

Each --app is one AskNone process (surface:port); all of them share one scratch database, as a separate staff deployment shares
the patient surface's database.

Everything is synthetic and local: the provider (tests/oidc_test_idp.py) listens on 127.0.0.1:8790; the client secret and cookie
secret are generated per run and written ONLY to <workdir>/secrets-<surface>-<port>.toml (outside the repository; passed with --secrets.files, never
printed); the database, demo-code outbox and staff directory (the tests/fixtures/oidc bindings) live in <workdir>. It prints each
app URL and the outbox path, then runs until interrupted. Development settings only: production refuses a loopback/plain-HTTP
provider and AUTHLIB_INSECURE_TRANSPORT, and this harness sets neither (Authlib allows plain HTTP to loopback by itself).
"""
import argparse
import json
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
from tests import oidc_test_idp  # noqa: E402

IDP_PORT = 8790


def _start(surface, port, work, provider, cookie_secret, client_secret, log):
    app = f"http://localhost:{port}"
    secrets_file = work / f"secrets-{surface}-{port}.toml"
    secrets_file.write_text(
        "[auth]\n"
        f'redirect_uri = "{app}/oauth2callback"\ncookie_secret = "{cookie_secret}"\nclient_id = "asknone-test"\n'
        f'client_secret = "{client_secret}"\nserver_metadata_url = "{provider.issuer}/.well-known/openid-configuration"\n',
        encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ASKNONE_", "AUTHLIB_"))}
    env.update(ASKNONE_DB_PATH=str(work / "app.db"), ASKNONE_APP_SURFACE=surface, ASKNONE_STAFF_AUTH="oidc",
               ASKNONE_STAFF_OIDC_ISSUER=provider.issuer, ASKNONE_STAFF_DIRECTORY=str(work / "staff.json"),
               ASKNONE_DEV_OTP_OUTBOX=str(work / "otp.jsonl"), ASKNONE_USE_LLM="0", ASKNONE_NO_DOTENV="1")
    proc = subprocess.Popen([sys.executable, "-m", "streamlit", "run", str(ROOT / "app.py"), "--server.port", str(port),
                             "--server.headless", "true", "--secrets.files", str(secrets_file),
                             "--browser.gatherUsageStats", "false"], cwd=str(ROOT), env=env, stdout=log, stderr=log)
    return app, proc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", action="append", default=[], help="surface:port, e.g. all:8765 or staff:8767 (repeatable)")
    ap.add_argument("--workdir", required=True)
    a = ap.parse_args()
    apps = [(x.split(":")[0], int(x.split(":")[1])) for x in (a.app or ["all:8765"])]
    if any(surface not in ("all", "staff") for surface, _ in apps):
        sys.exit("surfaces: all or staff")
    work = Path(a.workdir).resolve()
    if ROOT in work.parents or work == ROOT:
        sys.exit("--workdir must be outside the repository (it holds generated secrets and a scratch database)")
    work.mkdir(parents=True, exist_ok=True)
    client_secret, cookie_secret = secrets.token_urlsafe(24), secrets.token_urlsafe(32)
    provider, idp = oidc_test_idp.serve(IDP_PORT, "asknone-test", client_secret,
                                        [f"http://localhost:{port}/oauth2callback" for _, port in apps])
    threading.Thread(target=idp.serve_forever, daemon=True).start()
    raw = json.loads((ROOT / "tests/fixtures/oidc/staff_directory.json").read_text(encoding="utf-8"))
    (work / "staff.json").write_text(json.dumps(raw), encoding="utf-8")
    log = open(work / "app.log", "w", encoding="utf-8")
    procs = []
    try:
        for surface, port in apps:                        # one at a time: the first creates and migrates the shared database
            url, proc = _start(surface, port, work, provider, cookie_secret, client_secret, log)
            procs.append(proc)
            for _ in range(120):
                try:
                    if requests.get(f"{url}/_stcore/health", timeout=1).text == "ok":
                        break
                except requests.RequestException:
                    time.sleep(1)
            else:
                sys.exit("an app did not start; see app.log")
            requests.get(url, timeout=30)
            print(f"READY {surface} {url}", flush=True)
        print(f"READY outbox={work / 'otp.jsonl'} db={work / 'app.db'}", flush=True)
        procs[0].wait()
    except KeyboardInterrupt:
        pass
    finally:
        for proc in procs:
            proc.terminate()
        idp.shutdown()
        log.close()


if __name__ == "__main__":
    main()
