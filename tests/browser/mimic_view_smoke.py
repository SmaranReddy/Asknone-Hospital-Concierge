"""Real-browser check of the internal MIMIC staff section. ASSERTIONS ONLY: no screenshots, and no record values are printed,
because the page shows (de-identified) MIMIC records that must not end up in files or logs.

    set ASKNONE_DB_PATH=<scratch db>  &  set ASKNONE_MIMIC_DB_PATH=data\\mimic_iv_demo.sqlite
    set ASKNONE_MIMIC_ACCESS_FILE=<grants json in which test-staff-a is granted MIMIC-P-001>
    streamlit run app.py --server.port 8767 --server.headless true --server.address 127.0.0.1
    python tests/browser/mimic_view_smoke.py http://localhost:8767

Opens the section, checks the banner, starts a (self-asserted) test-staff-a session, picks MIMIC-P-001, checks the journey and tabs, creates a coordination test
case (stage chosen by staff), opens it in the chat, sends a fabricated message asking for a person, and checks the request
appears in the Staff console with the link note. Exit code 0 means every assertion passed. Needs Playwright (not a dependency).
"""
import sys

from playwright.sync_api import expect, sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8767"
BANNER = "MIMIC-IV Demo — de-identified historical US hospital data. Internal testing only. Not a live patient record."


def settle(page):
    page.wait_for_timeout(1500)
    page.wait_for_function("() => !document.querySelector('[data-testid=\"stStatusWidget\"]')", timeout=30000)


def pick(page, label_text, option_prefix):
    page.get_by_label(label_text).first.click()
    page.get_by_role("option").filter(has_text=option_prefix).first.click()
    settle(page)


def main():
    steps = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_context(viewport={"width": 1500, "height": 1100}).new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(type(e).__name__))
        page.goto(URL)
        expect(page.get_by_text("Sign in to AskNone").first).to_be_visible(timeout=60000)
        page.get_by_role("button", name="Continue as a visitor").click()
        settle(page)
        page.locator(".st-key-widget_open_btn button").first.click()
        settle(page)
        page.locator(".st-key-widget_expand button").first.click()
        settle(page)

        page.get_by_text("🗂️ MIMIC test data (internal)").first.click()
        settle(page)
        expect(page.get_by_text(BANNER).first).to_be_visible(timeout=30000)
        steps.append("section opens with the banner")

        pick(page, "Test staff identity", "(test-staff-a)")
        page.get_by_role("button", name="Start test session").click()
        settle(page)
        steps.append("test staff session started (self-asserted identity)")

        pick(page, "Test patient", "MIMIC-P-001")
        expect(page.get_by_text(BANNER).first).to_be_visible()
        expect(page.get_by_text("historical admission of MIMIC-P-001").first).to_be_visible()
        expect(page.get_by_text("Dates are shifted by MIMIC").first).to_be_visible()
        for tab in ("Journey (chronological)", "Ward / unit transfers", "Services", "ICU stays", "Lab records",
                    "Other event counts", "Records without an admission", "Provenance"):
            page.get_by_role("tab", name=tab).click()
            page.wait_for_timeout(400)
            if tab == "Lab records":
                expect(page.get_by_text("does not mean the result was normal").first).to_be_visible()
        assert page.get_by_test_id("stTable").count() >= 1, "no record tables rendered"
        assert page.get_by_test_id("stDataFrame").count() == 0, "a downloadable dataframe is rendered"
        steps.append("patient, encounter, journey and all eight tabs render")

        stage = page.get_by_label("Journey stage for this test scenario", exact=False)
        stage.first.click()
        page.get_by_role("option").filter(has_text="6 ·").first.click()
        settle(page)
        page.get_by_role("button", name="Create coordination test case").click()
        settle(page)
        expect(page.get_by_text("Test case PT-ME").first).to_be_visible(timeout=20000)
        steps.append("coordination test case created")

        # ADR-007: a test case has no patient sign-in, so it is not opened as a patient chat; the scenario sender drives it.
        assert page.get_by_role("button", name="Open the coordination chat for this test case").count() == 0
        pick(page, "Scenario", "I want to speak to a person please")
        page.get_by_role("button", name="Send as the patient").click()
        settle(page)
        expect(page.get_by_text("opened for staff").first).to_be_visible(timeout=20000)
        steps.append("a fabricated scenario message on the test case routes a request to staff")

        page.get_by_text("🧑‍⚕️ Staff console").first.click()
        settle(page)
        exp = page.get_by_test_id("stExpander").filter(has_text="Test case").filter(has_text="human requested").first
        exp.locator("summary").first.click()
        settle(page)
        expect(exp.get_by_text("Internal test case linked to MIMIC-IV demo test encounter").first).to_be_visible()
        steps.append("staff console shows the request with the link note")

        assert not errors, f"page errors: {errors}"
        browser.close()
    for s in steps:
        print("PASS", s)
    print("MIMIC VIEW BROWSER CHECK PASSED")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:   # never print Playwright's page snapshot: it would contain record values
        import traceback
        tb = traceback.extract_tb(exc.__traceback__)
        line = next((f.lineno for f in reversed(tb) if f.filename.endswith("mimic_view_smoke.py")), "?")
        print(f"MIMIC VIEW BROWSER CHECK FAILED at line {line}: {type(exc).__name__}")
        sys.exit(1)
