"""Real-browser check of patient sign-in in DEMO mode (Chrome via Playwright). Not part of `unittest discover`.

    # scratch DB + a scratch outbox file + an operator key for the locked code panel; demo mode is the development default
    $env:ASKNONE_DB_PATH = "$PWD\\scratch.db"; $env:ASKNONE_DEV_OTP_OUTBOX = "$PWD\\scratch_otp.jsonl"
    $env:ASKNONE_DEMO_OPERATOR_KEY = "<12+ characters>"     # the same value must be set for this script
    .venv\\Scripts\\python -m streamlit run app.py --server.port 8766 --server.headless true
    python tests/browser/patient_auth_smoke.py http://localhost:8766 scratch_otp.jsonl ./auth_shots

The script plays the demo operator: it reads each code from the outbox file (the browser test's copy of what the server console
and the operator panel show) and types it into the normal sign-in form. Codes are never printed. Exit code 0 = every check passed.
"""
import json
import os
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8766"
OUTBOX = Path(sys.argv[2] if len(sys.argv) > 2 else "scratch_otp.jsonl")
OUT = Path(sys.argv[3] if len(sys.argv) > 3 else "auth_shots")
OUT.mkdir(parents=True, exist_ok=True)
NOTICE = "DEMO MODE — TEST IDENTITY, NOT HOSPITAL-VERIFIED"
A_PHONE, B_PHONE = "+1 202 555 0101", "+1 202 555 0102"      # preconfigured demo accounts: Aditi Menon, Kabir Sethi
SECRET = "SMOKE-SECRET-7731"
STEPS = []


def step(name):
    STEPS.append(name)
    print(f"step {len(STEPS):2d} ok: {name}")


def shot(page, name):
    page.screenshot(path=str(OUT / f"{len(STEPS):02d}_{name}.png"), full_page=True)


def settle(page):
    page.wait_for_timeout(1200)
    page.wait_for_function("() => !document.querySelector('[data-testid=\"stStatusWidget\"]')", timeout=30000)


def latest_code(phone_digits):
    for line in reversed(OUTBOX.read_text(encoding="utf-8").splitlines()):
        rec = json.loads(line)
        if rec["phone"].endswith(phone_digits):
            return rec["code"]
    raise AssertionError("no demo code in the outbox for this number")


def request_code(page, phone):
    expect(page.get_by_text("Sign in to AskNone").first).to_be_visible(timeout=60000)
    page.get_by_label("Mobile number").fill(phone)
    page.get_by_role("button", name="Send code").click()
    settle(page)
    expect(page.get_by_label("6-digit code")).to_be_visible()


def enter_code(page, code):
    page.get_by_label("6-digit code").fill(code)
    page.get_by_role("button", name="Verify and sign in").click()
    settle(page)


def open_full_chat(page):
    page.locator(".st-key-widget_open_btn button").first.click()
    settle(page)
    page.locator(".st-key-widget_expand button").first.click()
    settle(page)
    expect(page.get_by_test_id("stChatInputTextArea")).to_be_visible(timeout=60000)


def chat(page, text):
    box = page.get_by_test_id("stChatInputTextArea")
    box.fill(text)
    box.press("Enter")
    settle(page)


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors = []
        ctx_a = browser.new_context(viewport={"width": 1400, "height": 1000})
        page = ctx_a.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))

        # 1. The first screen is sign-in, with the demo notice, and there is no patient picker.
        page.goto(URL)
        expect(page.get_by_text("Sign in to AskNone").first).to_be_visible(timeout=60000)
        expect(page.get_by_text(NOTICE).first).to_be_visible()
        assert page.get_by_role("combobox").count() == 0, "a patient picker is on the sign-in screen"
        shot(page, "sign_in"); step("sign-in screen with the demo notice, no patient picker")

        # 2. Ask for a code for demo account A. The page does not show the code.
        request_code(page, A_PHONE)
        code_a = latest_code("2025550101")
        assert code_a not in page.content(), "the code is visible in the page"
        expect(page.get_by_text("issued to the local demo operator").first).to_be_visible()
        shot(page, "code_requested"); step("code requested; the code is not in the page")

        # 3. A wrong code is refused with an error and an attempts counter.
        enter_code(page, "000000" if code_a != "000000" else "111111")
        expect(page.get_by_text("attempts left").first).to_be_visible()
        shot(page, "wrong_code"); step("wrong code refused")

        # 4. The right code (as the demo operator would read it out) signs A in.
        enter_code(page, code_a)
        expect(page.get_by_text("signed in as").first).to_be_visible(timeout=60000)
        expect(page.get_by_text("Aditi Menon").first).to_be_visible()
        expect(page.get_by_text(NOTICE).first).to_be_visible()
        shot(page, "signed_in_A"); step("patient A signed in; demo notice shown")

        # 5. Chat: send a message and get the concierge's reply.
        open_full_chat(page)
        expect(page.get_by_text(NOTICE).first).to_be_visible()
        chat(page, "AN-4827-1936, 14/03/1980")            # the identity check (ADR-018), synthetic details
        chat(page, f"{SECRET} What is my insurance status?")
        expect(page.get_by_text("Cashless pre-approval pending").first).to_be_visible(timeout=60000)
        shot(page, "chat_A"); step("message sent and answered")

        # 6. Refresh: Streamlit starts a new server session, so the patient must sign in again (documented limitation).
        page.reload()
        settle(page)
        expect(page.get_by_text("Sign in to AskNone").first).to_be_visible(timeout=60000)
        assert SECRET not in page.content()
        shot(page, "after_refresh"); step("refresh returns to sign-in; no conversation on screen")

        # 7. Signing in again: the earlier conversation is kept on the server and reopened from "Pick up where you left off".
        #    (With no open request a new sign-in starts a fresh thread; an open request reopens the same thread: unit-tested.)
        page.wait_for_timeout(60500)                        # resend cooldown for this number
        request_code(page, A_PHONE)
        enter_code(page, latest_code("2025550101"))
        open_full_chat(page)
        page.locator(".st-key-continue_previous button, .st-key-continue_previous_open button").first.click()
        settle(page)
        expect(page.get_by_text(SECRET).first).to_be_visible(timeout=60000)
        shot(page, "continuity_A"); step("after signing in again, A's earlier conversation is reopened")

        # 8. Sign out.
        page.locator(".st-key-sign_out button").first.click()
        settle(page)
        expect(page.get_by_text("You have signed out").first).to_be_visible(timeout=60000)
        shot(page, "signed_out"); step("signed out")

        # 9. The old conversation cannot be reached: back button and reload both land on sign-in.
        page.go_back()
        settle(page)
        page.goto(URL)
        settle(page)
        expect(page.get_by_text("Sign in to AskNone").first).to_be_visible(timeout=60000)
        assert SECRET not in page.content()
        shot(page, "old_conversation_gone"); step("after sign-out the old conversation is not reachable")

        # 10. Patient B signs in, in a separate browser context.
        ctx_b = browser.new_context(viewport={"width": 1400, "height": 1000})
        pb = ctx_b.new_page()
        pb.on("pageerror", lambda e: errors.append(str(e)))
        pb.goto(URL)
        request_code(pb, B_PHONE)
        enter_code(pb, latest_code("2025550102"))
        expect(pb.get_by_text("Kabir Sethi").first).to_be_visible(timeout=60000)
        shot(pb, "signed_in_B"); step("patient B signed in")

        # 11. B cannot see A's records or conversation anywhere on B's screens.
        open_full_chat(pb)
        content = pb.content()
        assert SECRET not in content, "B can see A's message"
        assert "Aditi" not in content, "B can see A's name"
        assert pb.get_by_text("🧑‍⚕️ Staff console").count() == 0, "a patient session shows the staff console"
        chat(pb, "hello, what is my insurance status?")
        assert SECRET not in pb.content()
        shot(pb, "B_isolated"); step("B sees only B's own conversation; no staff console")

        # 12. The demo-operator panel is on the internal staff side only, locked by the operator key: a fresh session sees no
        #     code until the key is typed; a patient page never shows it.
        key = os.environ.get("ASKNONE_DEMO_OPERATOR_KEY", "")
        assert len(key) >= 12, "set ASKNONE_DEMO_OPERATOR_KEY (the server's value) for step 12"
        code_b = latest_code("2025550102")
        ops = browser.new_context(viewport={"width": 1400, "height": 1000}).new_page()
        ops.goto(URL)
        expect(ops.get_by_text("Sign in to AskNone").first).to_be_visible(timeout=60000)
        ops.get_by_role("button", name="Hospital staff: internal console (staff sign-in required)").click()
        settle(ops)
        ops.get_by_text("🔑 Demo sign-in codes (operator)").first.click()
        settle(ops)
        expect(ops.get_by_text("Preconfigured demo accounts").first).to_be_visible(timeout=60000)
        assert code_b not in ops.content(), "a code is visible before the operator key was entered"
        shot(ops, "operator_panel_locked")
        ops.get_by_label("Demo operator key").fill(key)
        ops.get_by_role("button", name="Unlock").click()
        settle(ops)
        expect(ops.get_by_text("Latest code per number").first).to_be_visible(timeout=60000)
        assert pb.get_by_text("Demo sign-in codes").count() == 0
        shot(ops, "operator_panel_unlocked"); step("demo-operator panel: staff side only, locked until the operator key is entered")

        assert not errors, errors
        browser.close()
    print(f"PATIENT AUTH BROWSER CHECK PASSED ({len(STEPS)} steps); screenshots in", OUT.resolve())


if __name__ == "__main__":
    main()
