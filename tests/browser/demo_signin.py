"""Shared by the browser checks: sign a demo patient in through the real form, playing the local demo operator.

The server must run in demo mode with ASKNONE_DEV_OTP_OUTBOX pointing at the file passed here; codes are read from it, typed
into the sign-in form and never printed.
"""
import json
import re
import time
from pathlib import Path

from playwright.sync_api import expect

DEMO_PHONES = {"Aditi Menon": "+12025550101", "Kabir Sethi": "+12025550102", "Sara Iyer": "+12025550103",
               "Dev Malhotra": "+12025550104", "Meera Kulkarni": "+12025550105", "Arjun Rao": "+12025550106",
               "Farida Khan": "+12025550107", "Rahul Verma": "+12025550108"}
_LAST_REQUEST = {}


def settle(page):
    page.wait_for_timeout(1200)
    page.wait_for_function("() => !document.querySelector('[data-testid=\"stStatusWidget\"]')", timeout=30000)


def latest_code(outbox, phone):
    for line in reversed(Path(outbox).read_text(encoding="utf-8").splitlines()):
        rec = json.loads(line)
        if rec["phone"] == phone:
            return rec["code"]
    raise AssertionError("no demo code in the outbox for this number")


def sign_in(page, url, outbox, name):
    """Open the app, sign in as the named demo patient (waiting out the 60 s resend cooldown if needed), end on the landing page."""
    phone = DEMO_PHONES[name]
    wait = 61 - (time.monotonic() - _LAST_REQUEST.get(phone, -1e9))
    if wait > 0:
        page.wait_for_timeout(int(wait * 1000))
    page.goto(url)
    expect(page.get_by_text("Sign in to AskNone").first).to_be_visible(timeout=60000)
    for _ in range(3):
        page.get_by_label("Mobile number").fill(phone)
        page.get_by_role("button", name="Send code").click()
        settle(page)
        busy = page.get_by_text(re.compile(r"Please wait (\d+) seconds"))
        if not busy.count():                       # a fresh code was issued
            break
        seconds = int(re.search(r"(\d+) seconds", busy.first.inner_text()).group(1))
        page.wait_for_timeout((seconds + 1) * 1000)  # the server's resend cooldown (another script used this number)
        page.get_by_role("button", name="Use a different number").click()
        settle(page)
    _LAST_REQUEST[phone] = time.monotonic()
    page.get_by_label("6-digit code").fill(latest_code(outbox, phone))
    page.get_by_role("button", name="Verify and sign in").click()
    settle(page)
    expect(page.get_by_text("signed in as").first).to_be_visible(timeout=60000)


def open_staff(page, url):
    """The internal staff surface: a session with no patient signed in (ASKNONE_APP_SURFACE=all, local demo only)."""
    page.goto(url)
    expect(page.get_by_text("Sign in to AskNone").first).to_be_visible(timeout=60000)
    page.get_by_role("button", name="Hospital staff: internal console (not authenticated)").click()
    settle(page)
    page.get_by_text("🧑‍⚕️ Staff console").first.click()
    settle(page)
