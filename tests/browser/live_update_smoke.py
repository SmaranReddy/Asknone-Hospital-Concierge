"""Real-browser check of live updates across TWO independent sessions (patient and staff), plus refresh/reconnection.

    .venv\\Scripts\\python tests\\browser\\oidc_server.py --app all:8765 --workdir <scratch dir outside the repo>
    py -3.10 tests/browser/live_update_smoke.py http://localhost:8765 ./live_shots <workdir>/otp.jsonl

Staff sign in through the localhost test identity provider (ADR-009).

Patient asks for a person in browser context A. Staff accept and reply in browser context B. Context A must show the staff
member joining and the reply WITHOUT any action by the patient (polling fragment in app.py). Then A reloads the page and must land
back in the same thread with the staff reply after signing in again (a reload is a new Streamlit session: ADR-007). Exit code 0 means every assertion passed. Needs Playwright (not a project dependency).
"""
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from demo_signin import oidc_sign_in, sign_in

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8766"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "live_shots")
OUTBOX = sys.argv[3] if len(sys.argv) > 3 else "scratch_otp.jsonl"
OUT.mkdir(parents=True, exist_ok=True)
REPLY = "Live update check from the demo coordinator."


def settle(page):
    page.wait_for_timeout(1500)
    page.wait_for_function("() => !document.querySelector('[data-testid=\"stStatusWidget\"]')", timeout=30000)


def enter_app(page, patient):
    sign_in(page, URL, OUTBOX, patient)
    page.locator(".st-key-widget_open_btn button").first.click()
    settle(page)
    page.locator(".st-key-widget_expand button").first.click()
    settle(page)
    expect(page.get_by_text("DEMO ONLY").first).to_be_visible(timeout=60000)


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors = []
        patient = browser.new_context(viewport={"width": 1400, "height": 1000}).new_page()
        staff = browser.new_context(viewport={"width": 1400, "height": 1000}).new_page()
        for pg in (patient, staff):
            pg.on("pageerror", lambda e: errors.append(str(e)))

        enter_app(patient, "Aditi Menon")
        assert not patient.get_by_text("secrets", exact=False).count(), "a secrets error is shown"
        box = patient.get_by_test_id("stChatInputTextArea")
        box.fill("I'd like to talk to a human")
        box.press("Enter")
        settle(patient)
        expect(patient.get_by_text("When someone accepts it").first).to_be_visible()

        oidc_sign_in(staff, URL, "st-005")          # coordinator, insurance/admission desk (synthetic)
        staff.get_by_text("🧑‍⚕️ Staff console").first.click()
        settle(staff)
        exp = staff.get_by_test_id("stExpander").filter(has_text="human requested").first
        if not exp.locator("details").first.evaluate("e => e.open"):
            exp.locator("summary").first.click()
            settle(staff)
        exp.get_by_role("button", name="Accept and take over").click()
        settle(staff)
        exp = staff.get_by_test_id("stExpander").filter(has_text="human requested").first
        if not exp.locator("details").first.evaluate("e => e.open"):
            exp.locator("summary").first.click()
            settle(staff)
        exp.get_by_label("Reply to patient in the same conversation").fill(REPLY)
        exp.get_by_role("button", name="Send human reply").click()
        settle(staff)
        staff.screenshot(path=str(OUT / "1_staff_replied.png"), full_page=True)

        # The patient does nothing: the reply must arrive by itself.
        expect(patient.get_by_text(REPLY).first).to_be_visible(timeout=20000)
        expect(patient.get_by_text("Automated replies are paused").first).to_be_visible()
        patient.screenshot(path=str(OUT / "2_patient_live_update.png"), full_page=True)

        # Refresh / reconnection: a reload starts a new session, so the patient signs in again and must land back in the
        # staff-owned thread (an open request reopens its conversation).
        patient.reload()
        expect(patient.get_by_text("Sign in to AskNone").first).to_be_visible(timeout=60000)
        assert not patient.get_by_text(REPLY).count(), "the conversation is visible before signing in again"
        enter_app(patient, "Aditi Menon")
        expect(patient.get_by_text(REPLY).first).to_be_visible(timeout=20000)
        patient.screenshot(path=str(OUT / "3_patient_after_reload.png"), full_page=True)

        assert not errors, errors
        browser.close()
    print("LIVE UPDATE SMOKE TEST PASSED; screenshots in", OUT.resolve())


if __name__ == "__main__":
    main()
