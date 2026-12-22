"""Real-browser smoke test (Chrome via Playwright). NOT part of `unittest discover` because it needs a running app and Playwright.

    pip install playwright            # uses the Chrome already installed on the machine (channel="chrome"); no browser download
    .venv\\Scripts\\python tests\\browser\\oidc_server.py --app all:8765 --workdir <fresh scratch dir outside the repo>
    py -3.10 tests/browser/browser_smoke.py http://localhost:8765 ./browser_shots <workdir>/otp.jsonl

It drives the real rendered UI: patient chat in English and Hindi, a danger-sign message, a human takeover with a staff reply, resolve,
and the patient-confirmation loop, saving a screenshot at each step. The patient signs in with a demo code; staff work happens in a
second, separate browser session, signed in through the localhost test identity provider (ADR-009). Exit code 0 means every assertion passed.
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

from demo_signin import confirm_identity, oidc_sign_in, sign_in

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8765"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "browser_shots")
OUTBOX = sys.argv[3] if len(sys.argv) > 3 else "scratch_otp.jsonl"
OUT.mkdir(parents=True, exist_ok=True)


def shot(page, name):
    page.screenshot(path=str(OUT / f"{name}.png"), full_page=True)


def settle(page):
    page.wait_for_timeout(1500)
    page.wait_for_function("() => !document.querySelector('[data-testid=\"stStatusWidget\"]')", timeout=30000)


def ensure_open(page, exp):
    """Streamlit may collapse an expander after a rerun: open it only if it is closed."""
    if not exp.locator("details").first.evaluate("e => e.open"):
        exp.locator("summary").first.click()
        settle(page)


def chat(page, text):
    box = page.get_by_test_id("stChatInputTextArea")
    box.fill(text)
    box.press("Enter")
    settle(page)


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1500, "height": 1100})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        # Entry: sign-in (demo code) -> AskNone landing page -> chat widget -> full-screen app.
        page.goto(URL)
        expect(page.get_by_text("Sign in to AskNone").first).to_be_visible(timeout=60000)
        shot(page, "00_sign_in")
        sign_in(page, URL, OUTBOX, "Aditi Menon")
        shot(page, "01_landing")
        page.locator(".st-key-widget_open_btn button").first.click()
        settle(page)
        page.locator(".st-key-widget_expand button").first.click()
        settle(page)
        expect(page.get_by_text("DEMO ONLY").first).to_be_visible(timeout=60000)
        expect(page.get_by_text("Hey! Aditi").first).to_be_visible()              # simple view is the default
        shot(page, "01b_app")

        confirm_identity(page, "Aditi Menon")
        chat(page, "What is my insurance status?")
        expect(page.get_by_text("can't confirm coverage").first).to_be_visible()
        chat(page, "मेरा बीमा स्टेटस क्या है")
        expect(page.get_by_text("दर्ज बीमा स्थिति").first).to_be_visible()
        shot(page, "02_english_and_hindi")

        chat(page, "my father has chest pain")
        expect(page.get_by_text("please don't wait for a reply here").first).to_be_visible()
        shot(page, "03_danger_sign")

        chat(page, "I'd like to talk to a human")
        expect(page.get_by_text("When someone accepts it").first).to_be_visible()

        staff = browser.new_page(viewport={"width": 1500, "height": 1100})
        staff.on("pageerror", lambda e: errors.append(str(e)))
        oidc_sign_in(staff, URL, "st-005")          # coordinator, insurance/admission desk (synthetic)
        staff.get_by_text("🧑‍⚕️ Staff console").first.click()
        settle(staff)
        # Two requests are open: the URGENT danger-sign one (stays PENDING) and the human request. Act only on the human request.
        def human_request_expander():
            return staff.get_by_test_id("stExpander").filter(has_text="human requested").first

        ensure_open(staff, human_request_expander())
        shot(staff, "04_staff_console_pending")
        human_request_expander().get_by_role("button", name="Accept and take over").click()
        settle(staff)
        ensure_open(staff, human_request_expander())
        expect(human_request_expander().get_by_text("AI is paused")).to_be_visible()
        human_request_expander().get_by_label("Reply to patient in the same conversation").fill("Hello, this is the demo coordinator.")
        human_request_expander().get_by_role("button", name="Send human reply").click()
        settle(staff)
        shot(staff, "05_staff_replied")

        expect(page.get_by_text("Hello, this is the demo coordinator.").first).to_be_visible(timeout=30000)   # live update
        expect(page.get_by_text("Automated replies are paused").first).to_be_visible()   # simple view: system message in the thread
        shot(page, "06_patient_sees_human_reply")

        ensure_open(staff, human_request_expander())
        human_request_expander().get_by_role("button", name="Resolve (patient is asked to confirm)").click()
        settle(staff)
        expect(page.get_by_text("marked your request as resolved").first).to_be_visible(timeout=30000)
        chat(page, "yes")
        expect(page.get_by_text("I've closed your request").first).to_be_visible()
        shot(page, "07_loop_closed")

        staff.get_by_text("📋 Audit & boundaries").first.click()
        settle(staff)
        shot(staff, "08_audit")
        assert not errors, errors
        browser.close()
    print("BROWSER SMOKE TEST PASSED; screenshots in", OUT.resolve())


if __name__ == "__main__":
    main()
