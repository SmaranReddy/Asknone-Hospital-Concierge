"""Real-browser check of cross-hospital isolation and the simulation-clock guards (ADR-015, ADR-016). Chrome via Playwright.

    py -3.10 tests\\browser\\cross_hospital_smoke.py <workdir outside the repo>

It prepares scratch databases for both fictional hospitals with the repository's own tool (scripts/build_synthetic_env.py
prepare-db, run with the .venv interpreter), then starts four AskNone processes with deliberately wrong combinations and checks
what the browser shows:
  X. Hospital B's manifest on Hospital A's database          -> refused (a database belongs to one hospital)
  Y. Hospital B's manifest and database, Hospital A's source -> the patient signs in; billing and insurance are stated as not
                                                                 available (a source built for another hospital is refused)
  Z. a simulated-time database opened on the real clock      -> refused (a database keeps one timeline)
  W. production settings with a simulation clock             -> refused to start
Synthetic data and demo identities only; the processes run on 127.0.0.1 and are stopped at the end. Exit code 0 = all passed.
"""
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_signin import confirm_identity, settle, sign_in  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
VENV = ROOT / ".venv" / "bin" / "python"
WORK = Path(sys.argv[1]).resolve()
A, B = "hospital-a-low-maturity", "hospital-b-advanced"
if ROOT in WORK.parents or WORK == ROOT:
    sys.exit("the workdir must be outside the repository")
shutil.rmtree(WORK, ignore_errors=True)
WORK.mkdir(parents=True)
SOURCES = ROOT / "data" / "synthetic" / "sources"


def prepare(hospital, db, source):
    out = subprocess.run([str(VENV), "scripts/build_synthetic_env.py", "prepare-db", "--hospital", hospital, "--db", str(db),
                          "--source", str(source)], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return re.search(r'ASKNONE_SIMULATED_TIME = "([^"]+)"', out).group(1)


def start(port, **env):
    base = {k: v for k, v in os.environ.items() if not k.startswith(("ASKNONE_", "AUTHLIB_"))}
    base.update(ASKNONE_USE_LLM="0", ASKNONE_NO_DOTENV="1", ASKNONE_DEV_OTP_OUTBOX=str(WORK / "otp.jsonl"),
                ASKNONE_STAFF_AUTH="off", ASKNONE_APP_SURFACE="patient")
    base.update({k: str(v) for k, v in env.items() if v is not None})
    log = open(WORK / f"app-{port}.log", "w", encoding="utf-8")
    proc = subprocess.Popen([str(VENV), "-m", "streamlit", "run", "app.py", "--server.port", str(port), "--server.headless", "true",
                             "--server.address", "127.0.0.1", "--browser.gatherUsageStats", "false"], cwd=ROOT, env=base,
                            stdout=log, stderr=log)
    for _ in range(90):
        try:
            if urllib.request.urlopen(f"http://localhost:{port}/_stcore/health", timeout=1).read() == b"ok":
                return proc
        except OSError:
            time.sleep(1)
    raise RuntimeError(f"app on {port} did not start")


def main():
    src_a, src_b = WORK / "src_a.sqlite", WORK / "src_b.sqlite"
    shutil.copyfile(SOURCES / f"{A}.sqlite", src_a)
    shutil.copyfile(SOURCES / f"{B}.sqlite", src_b)
    spec_a = prepare(A, WORK / "a.db", src_a)
    spec_b = prepare(B, WORK / "b.db", src_b)
    prepare(B, WORK / "b2.db", src_b)
    cfg = lambda h: ROOT / "config" / "hospitals" / h / "manifest.json"    # noqa: E731
    procs = []
    passed = []
    try:
        procs.append(start(8771, ASKNONE_DB_PATH=WORK / "a.db", ASKNONE_HOSPITAL_CONFIG=cfg(B), ASKNONE_SYNTHETIC_SOURCE_DB=src_b,
                           ASKNONE_SIMULATED_TIME=spec_a))
        procs.append(start(8772, ASKNONE_DB_PATH=WORK / "b.db", ASKNONE_HOSPITAL_CONFIG=cfg(B), ASKNONE_SYNTHETIC_SOURCE_DB=src_a,
                           ASKNONE_SIMULATED_TIME=spec_b))
        procs.append(start(8773, ASKNONE_DB_PATH=WORK / "b2.db", ASKNONE_HOSPITAL_CONFIG=cfg(B), ASKNONE_SYNTHETIC_SOURCE_DB=src_b))
        procs.append(start(8774, ASKNONE_DB_PATH=WORK / "w.db", ASKNONE_HOSPITAL_CONFIG=cfg(B), ASKNONE_SYNTHETIC_SOURCE_DB=src_b,
                           ASKNONE_SIMULATED_TIME=spec_b, ASKNONE_ENV="production"))
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)

            def page_at(port):
                page = browser.new_context(viewport={"width": 1300, "height": 900}).new_page()
                page.goto(f"http://localhost:{port}")
                settle(page)
                return page

            page = page_at(8771)
            expect(page.get_by_text(re.compile("belongs to hospital 'hospital-a-low-maturity'")).first).to_be_visible(timeout=60000)
            assert not page.get_by_text("Sign in to AskNone").count()
            page.screenshot(path=str(WORK / "X_tenant_mismatch.png"), full_page=True)
            passed.append("X another hospital's database is refused")

            page = page_at(8772)
            sign_in(page, "http://localhost:8772", WORK / "otp.jsonl", "Aditi Menon")
            page.locator(".st-key-widget_open_btn button").first.click()
            settle(page)
            page.locator(".st-key-widget_expand button").first.click()
            settle(page)
            confirm_identity(page, "Aditi Menon")
            for question, refusal in (("what is the running bill so far?", "can't see your estimate and bill"),
                                      ("What is my insurance status?", "can't see")):
                box = page.get_by_test_id("stChatInputTextArea")
                box.fill(question)
                box.press("Enter")
                settle(page)
                expect(page.get_by_text(re.compile(refusal)).last).to_be_visible(timeout=30000)
            assert not page.get_by_text("₹").count(), "an amount from another hospital's source is shown"
            page.screenshot(path=str(WORK / "Y_foreign_source.png"), full_page=True)
            passed.append("Y another hospital's source gives nothing; stated as not available")

            page = page_at(8773)
            expect(page.get_by_text(re.compile("written on simulated time")).first).to_be_visible(timeout=60000)
            page.screenshot(path=str(WORK / "Z_timeline_mismatch.png"), full_page=True)
            passed.append("Z a simulated-time database refuses the real clock")

            page = page_at(8774)
            expect(page.get_by_text(re.compile("AskNone refused to start")).first).to_be_visible(timeout=60000)
            expect(page.get_by_text(re.compile("production refuses ASKNONE_SIMULATED_TIME")).first).to_be_visible()
            page.screenshot(path=str(WORK / "W_production_refuses_simulation.png"), full_page=True)
            passed.append("W production refuses a simulation clock")
            browser.close()
    finally:
        for proc in procs:
            proc.terminate()    # portable (the original used Windows taskkill)
    for name in passed:
        print("PASS", name)
    print(f"CROSS-HOSPITAL BROWSER CHECK PASSED ({len(passed)} checks); screenshots in {WORK}")


if __name__ == "__main__":
    main()
