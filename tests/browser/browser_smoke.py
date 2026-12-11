"""Real-browser smoke test (Chrome via Playwright). NOT part of `unittest discover` because it needs a running app and Playwright.

    pip install playwright            # uses the Chrome already installed on the machine (channel="chrome"); no browser download
    streamlit run app.py --server.port 8765 --server.headless true   (use a COPY of the demo DB via ASKNONE_DB_PATH)
    python tests/browser/browser_smoke.py http://localhost:8765 ./browser_shots

It drives the real rendered UI: patient chat in English and Hindi, a danger-sign message, a human takeover with a staff reply, resolve,
and the patient-confirmation loop, saving a screenshot at each step. Exit code 0 means every assertion passed.
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8765"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "browser_shots")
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
        page.goto(URL)
        # Redesigned entry: customer picker -> AskNone landing page -> chat widget -> full-screen app.
        expect(page.get_by_text("Who is visiting today?").first).to_be_visible(timeout=60000)
        shot(page, "00_picker")
        page.get_by_role("combobox").first.click()
        page.get_by_role("option", name="Aditi Menon").click()
        settle(page)
        expect(page.get_by_text("signed in as").first).to_be_visible()
        shot(page, "01_landing")
        page.locator(".st-key-widget_open_btn button").first.click()
        settle(page)
        page.locator(".st-key-widget_expand button").first.click()
        settle(page)
        expect(page.get_by_text("DEMO ONLY").first).to_be_visible(timeout=60000)
        expect(page.get_by_text("Hey! Aditi").first).to_be_visible()              # simple view is the default
        shot(page, "01b_app")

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

        page.get_by_text("🧑‍⚕️ Staff console").first.click()
        settle(page)
        # Two requests are open: the URGENT danger-sign one (stays PENDING) and the human request. Act only on the human request.
        def human_request_expander():
            return page.get_by_test_id("stExpander").filter(has_text="human requested").first

        ensure_open(page, human_request_expander())
        shot(page, "04_staff_console_pending")
        human_request_expander().get_by_role("button", name="Accept and take over").click()
        settle(page)
        ensure_open(page, human_request_expander())
        expect(human_request_expander().get_by_text("AI is paused")).to_be_visible()
        human_request_expander().get_by_label("Reply to patient in the same conversation").fill("Hello, this is the demo coordinator.")
        human_request_expander().get_by_role("button", name="Send human reply").click()
        settle(page)
        shot(page, "05_staff_replied")

        page.get_by_text("💬 Patient & family").first.click()
        settle(page)
        expect(page.get_by_text("Hello, this is the demo coordinator.").first).to_be_visible()
        expect(page.get_by_text("Automated replies are paused").first).to_be_visible()   # simple view: system message in the thread
        shot(page, "06_patient_sees_human_reply")

        page.get_by_text("🧑‍⚕️ Staff console").first.click()
        settle(page)
        ensure_open(page, human_request_expander())
        human_request_expander().get_by_role("button", name="Resolve (patient is asked to confirm)").click()
        settle(page)
        page.get_by_text("💬 Patient & family").first.click()
        settle(page)
        expect(page.get_by_text("marked your request as resolved").first).to_be_visible()
        chat(page, "yes")
        expect(page.get_by_text("I've closed your request").first).to_be_visible()
        shot(page, "07_loop_closed")

        page.get_by_text("📋 Audit & boundaries").first.click()
        settle(page)
        shot(page, "08_audit")
        assert not errors, errors
        browser.close()
    print("BROWSER SMOKE TEST PASSED; screenshots in", OUT.resolve())


if __name__ == "__main__":
    main()
