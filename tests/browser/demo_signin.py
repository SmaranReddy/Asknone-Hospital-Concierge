"""Shared by the browser checks: sign a demo patient in through the real form, playing the local demo operator, and sign staff in
through the hospital identity provider flow (ADR-009) against the localhost test provider (tests/oidc_test_idp.py).

The server must run in demo mode with ASKNONE_DEV_OTP_OUTBOX pointing at the file passed here; codes are read from it, typed
into the sign-in form and never printed. Staff sign-in needs ASKNONE_STAFF_AUTH=oidc with the test provider (see staff_oidc_smoke.py
for the exact server setup); no real credentials exist anywhere in these checks.
"""
import json
import re
import time
from pathlib import Path

from playwright.sync_api import expect

DEMO_PHONES = {"Aditi Menon": "+12025550101", "Kabir Sethi": "+12025550102", "Sara Iyer": "+12025550103",
               "Dev Malhotra": "+12025550104", "Meera Kulkarni": "+12025550105", "Arjun Rao": "+12025550106",
               "Farida Khan": "+12025550107", "Rahul Verma": "+12025550108"}
ID_ANSWERS = {"Aditi Menon": "AN-4827-1936, 14/03/1980", "Kabir Sethi": "AN-7391-5082, 02/07/1968"}      # synthetic, for the chat's identity check (ADR-018)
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


def confirm_identity(page, name):
    """Answer the chat's identity check before asking anything about the record."""
    box = page.get_by_test_id("stChatInputTextArea")
    box.fill(ID_ANSWERS[name])
    box.press("Enter")
    expect(page.get_by_text("all confirmed").first).to_be_visible(timeout=60000)
    settle(page)


def open_staff(page, url):
    """The internal staff surface: a session with no patient signed in (ASKNONE_APP_SURFACE=all, local demo only)."""
    page.goto(url)
    expect(page.get_by_text("Sign in to AskNone").first).to_be_visible(timeout=60000)
    page.get_by_role("button", name="Hospital staff: internal console (staff sign-in required)").click()
    settle(page)
    page.get_by_text("🧑‍⚕️ Staff console").first.click()
    settle(page)


def staff_console(page, url, surface="all"):
    """Open the staff console: on the local 'all' surface through the patient sign-in screen, on the 'staff' surface directly."""
    if surface == "staff":
        page.goto(url)
        expect(page.get_by_text("Staff sign-in").first).to_be_visible(timeout=60000)
        settle(page)
        return
    open_staff(page, url)


def provider_login(page, url, user, surface="all"):
    """AskNone's sign-in button -> the test provider's page -> pick `user` -> back on AskNone (a new Streamlit session)."""
    staff_console(page, url, surface)
    page.get_by_role("button", name="Sign in with your hospital account").click()
    page.wait_for_url(re.compile(r".*/authorize.*"), timeout=60000)
    page.locator(f"#user-{user}").click()
    page.wait_for_url(lambda u: "/authorize" not in u, timeout=60000)   # the callback: back to AskNone, or a refusal page
    page.wait_for_load_state()
    staff_console(page, url, surface)                  # a provider round trip ends in a new Streamlit session


def oidc_sign_in(page, url, user, surface="all"):
    """Hospital sign-in as test-provider `user` (e.g. "st-012"), confirming the AskNone account it maps to."""
    provider_login(page, url, user, surface)
    page.locator(".st-key-staff_oidc_continue button").click()
    settle(page)
    expect(page.get_by_role("button", name="Staff sign out")).to_be_visible(timeout=60000)
