"""Real-browser check of MIMIC access control, history, lab records and cross-session isolation. ASSERTIONS ONLY: no
screenshots, and no record values or IDs are printed (the page shows de-identified MIMIC records that must not reach logs).

    $env:ASKNONE_DB_PATH = "<scratch app db>"
    $env:ASKNONE_MIMIC_DB_PATH = "data\\mimic_iv_demo.sqlite"
    $env:ASKNONE_MIMIC_ACCESS_FILE = "<grants json>"     # needs test-staff-a (>=2 patients, the first with >=2 admissions),
                                                         # test-staff-b (1 patient) and test-staff-c (1 encounter)
    streamlit run app.py --server.port 8768 --server.headless true --server.address 127.0.0.1
    <python with playwright> tests/browser/mimic_access_smoke.py http://localhost:8768 <grants json>

Exit code 0 means every assertion passed. Needs Playwright and Chrome (not project dependencies).
"""
import json
import sys

from playwright.sync_api import expect, sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8768"
POLICY = json.load(open(sys.argv[2], encoding="utf-8"))["staff"]
A1, A2 = POLICY["test-staff-a"]["patients"][:2]
B1 = POLICY["test-staff-b"]["patients"][0]
C_ENC = POLICY["test-staff-c"]["encounters"][0]
NO_MATCH = "No test patient or admission in your authorised scope has exactly that ID."
BANNER = "MIMIC-IV Demo — de-identified historical US hospital data. Internal testing only. Not a live patient record."


def settle(page):
    page.wait_for_timeout(1200)
    page.wait_for_function("() => !document.querySelector('[data-testid=\"stStatusWidget\"]')", timeout=60000)


def open_section(ctx):
    page = ctx.new_page()
    page.goto(URL)
    expect(page.get_by_text("Who is visiting today?").first).to_be_visible(timeout=60000)
    page.get_by_role("button", name="Continue as a visitor").click()
    settle(page)
    page.locator(".st-key-widget_open_btn button").first.click()
    settle(page)
    page.locator(".st-key-widget_expand button").first.click()
    settle(page)
    page.get_by_text("🗂️ MIMIC test data (internal)").first.click()
    settle(page)
    expect(page.get_by_text(BANNER).first).to_be_visible(timeout=30000)
    return page


def tables(page):
    return page.get_by_test_id("stTable").count()


def options_of(page, label):
    page.get_by_label(label).first.click()
    page.wait_for_timeout(300)
    texts = [o.inner_text() for o in page.get_by_role("option").all()]
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    return texts


def pick(page, label, prefix):
    page.get_by_label(label).first.click()
    page.get_by_role("option").filter(has_text=prefix).first.click()
    settle(page)


def start(page, staff_id):
    pick(page, "Test staff identity", f"({staff_id})")
    page.get_by_role("button", name="Start test session").click()
    settle(page)
    expect(page.get_by_text("self-asserted test identity, not authenticated").first).to_be_visible()


def header(page, tpid):
    return page.get_by_text(f"historical admission of {tpid}")


def find(page, text):
    box = page.get_by_label("Find by exact test ID", exact=False).first
    box.fill(text)
    box.press("Enter")
    settle(page)
    page.get_by_role("button", name="Find", exact=True).click()
    settle(page)


def main():
    steps = []
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors = []
        ctx_a = browser.new_context(viewport={"width": 1500, "height": 1100})
        ctx_b = browser.new_context(viewport={"width": 1500, "height": 1100})
        ctx_x = browser.new_context(viewport={"width": 1500, "height": 1100})

        # --- no identity: nothing is shown
        x = open_section(ctx_x)
        x.on("pageerror", lambda e: errors.append(type(e).__name__))
        expect(x.get_by_text("NOT authenticated").first).to_be_visible()
        assert tables(x) == 0, "records shown without an identity"
        assert x.get_by_label("Test patient").count() == 0, "patient selector shown without an identity"
        steps.append("no identity: no patient selector and no records")

        # --- staff A
        a = open_section(ctx_a)
        a.on("pageerror", lambda e: errors.append(type(e).__name__))
        start(a, "test-staff-a")
        opts = options_of(a, "Test patient")
        assert len(opts) == 2 and all(o.split(" · ")[0] in (A1, A2) for o in opts), "A sees patients outside the grant"
        steps.append("staff A sees exactly the 2 granted patients")

        pick(a, "Test patient", A1)
        expect(header(a, A1).first).to_be_visible(timeout=30000)
        expect(a.get_by_text(BANNER).first).to_be_visible()
        assert a.get_by_test_id("stDataFrame").count() == 0, "a downloadable dataframe is rendered"
        assert tables(a) >= 1, "no record tables"
        a.get_by_role("tab", name="Journey (chronological)").click()
        expect(a.locator("[data-testid=stTable] th").filter(has_text="Time (shifted)").first).to_be_visible()
        steps.append("patient selected, admission opened, chronological history rendered (static tables, no CSV toolbar)")

        a.get_by_role("tab", name="Lab records").click()
        a.wait_for_timeout(500)
        expect(a.get_by_text("lab record(s)").first).to_be_visible()
        for col in ("Result (as recorded)", "Unit", "Reference range (as recorded)", "Flag (as recorded)", "Source"):
            expect(a.locator("[data-testid=stTable] th").filter(has_text=col).first).to_be_attached()
        expect(a.get_by_text("does not mean the result was normal").first).to_be_visible()
        steps.append("lab records render with result, unit, range, flag and source columns")

        encs = options_of(a, "Historical admission (encounter)")
        assert len(encs) >= 2, "expected a patient with several admissions"
        first_enc, second_enc = encs[0].split(" · ")[0], encs[1].split(" · ")[0]
        pick(a, "Historical admission (encounter)", second_enc)
        expect(a.get_by_text(f"{second_enc} · historical admission of {A1}").first).to_be_visible()
        assert a.get_by_text(f"{first_enc} · historical admission").count() == 0
        pick(a, "Historical admission (encounter)", first_enc)
        expect(a.get_by_text(f"{first_enc} · historical admission of {A1}").first).to_be_visible()
        steps.append(f"opened {len(encs[:2])} different admissions of one patient in turn")

        pick(a, "Test patient", A2)
        expect(header(a, A2).first).to_be_visible()
        assert header(a, A1).count() == 0, "previous patient's header still shown after switching"
        steps.append("switched patients: only the newly selected patient's records are shown")

        find(a, B1)                                                     # typed ID of a patient A is not granted
        expect(a.get_by_text(NO_MATCH).first).to_be_visible()
        assert header(a, B1).count() == 0, "unauthorised patient displayed"
        find(a, C_ENC)                                                  # an admission of B's patient
        expect(a.get_by_text(NO_MATCH).first).to_be_visible()
        assert header(a, B1).count() == 0
        find(a, "MIMIC-P-1")                                            # partial ID
        expect(a.get_by_text("Partial or approximate matches are never used").first).to_be_visible()
        find(a, A1.lower())                                             # exact, case-normalised, in scope
        expect(header(a, A1).first).to_be_visible()
        steps.append("unauthorised patient and admission lookups refused; partial ID refused; exact in-scope lookup works")

        # --- staff B in a separate browser session, while A is still open
        b = open_section(ctx_b)
        b.on("pageerror", lambda e: errors.append(type(e).__name__))
        assert tables(b) == 0, "B sees records before choosing an identity"
        start(b, "test-staff-b")
        bopts = options_of(b, "Test patient")
        assert [o.split(" · ")[0] for o in bopts] == [B1], "B sees patients outside the grant"
        assert header(b, A1).count() == 0, "A's selection leaked into B's session"
        pick(b, "Test patient", B1)
        expect(header(b, B1).first).to_be_visible()
        assert b.get_by_text(A1).count() == 0 and b.get_by_text(A2).count() == 0, "A's patients visible in B's session"
        find(b, A1)
        expect(b.get_by_text(NO_MATCH).first).to_be_visible()
        steps.append("staff B (second browser session) sees only B's patient; A's patients refused")

        a.wait_for_timeout(4000)                                        # let A's live-update poll run after B's activity
        settle(a)
        expect(header(a, A1).first).to_be_visible()
        assert header(a, B1).count() == 0, "B's selection leaked into A's session"
        steps.append("A's session unchanged after B's activity")

        # --- encounter-only grant
        x2 = open_section(browser.new_context(viewport={"width": 1500, "height": 1100}))
        start(x2, "test-staff-c")
        pick(x2, "Test patient", B1)
        cencs = options_of(x2, "Historical admission (encounter)")
        assert [o.split(" · ")[0] for o in cencs] == [C_ENC], "encounter-scoped staff sees other admissions"
        x2.get_by_role("tab", name="Records without an admission").click()
        expect(x2.get_by_text("records that are not tied to an admission are not shown").first).to_be_visible()
        steps.append("encounter-only grant shows one admission and no patient-level records")

        a.get_by_role("button", name="End test session").click()
        settle(a)
        assert tables(a) == 0 and a.get_by_label("Test patient").count() == 0, "records remain after ending the session"
        steps.append("ending the session removes every record and selection")

        assert not errors, f"page errors: {errors}"
        browser.close()
    for s in steps:
        print("PASS", s)
    print("MIMIC ACCESS BROWSER CHECK PASSED")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:   # never print Playwright's page snapshot or the message: it could contain record values
        import traceback
        tb = traceback.extract_tb(exc.__traceback__)
        line = next((f.lineno for f in reversed(tb) if f.filename.endswith("mimic_access_smoke.py")), "?")
        print(f"MIMIC ACCESS BROWSER CHECK FAILED at line {line}: {type(exc).__name__}")
        sys.exit(1)
