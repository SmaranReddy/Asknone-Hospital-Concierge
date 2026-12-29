r"""Real-browser check of the administration screens (ADR-023) against tests/browser/admin_server.py. Prints one line per check.

    py -3.10 tests\browser\admin_smoke.py http://localhost:8510 <workdir> <screenshot dir>
"""
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

expect.set_options(timeout=10000)

URL, SHOTS = sys.argv[1], Path(sys.argv[3])
SHOTS.mkdir(parents=True, exist_ok=True)
A = "hospital-a-low-maturity"
WHY = "New ward doctor, starts Monday"
results = []


def check(name, fn):
    try:
        fn()
        results.append(True)
        print("ok  ", name, flush=True)
    except Exception as exc:
        results.append(False)
        print("FAIL", name, "|", str(exc)[:300].replace("\n", " "), flush=True)


def sign_in(browser, who, platform=False, expect_text=None):
    page = browser.new_context(viewport={"width": 1400, "height": 1000}).new_page()
    page.set_default_timeout(10000)
    page.goto(URL)
    page.get_by_role("button", name="Sign in with your organisation account").click()
    page.locator(f"#user-{who}").click()
    if platform:
        page.get_by_text("AskNone platform", exact=True).click()
    if expect_text:
        expect(page.get_by_text(expect_text).first).to_be_visible()
        return page
    page.get_by_role("button", name="Yes, continue").click()
    expect(page.get_by_role("button", name="Sign out")).to_be_visible()
    return page


def go(page, name):
    page.locator("[data-testid=stSidebar]").get_by_text(name, exact=True).click()
    expect(page.get_by_role("heading", name=name).first).to_be_visible()


def fill(page, label, value, nth=0):
    box = page.get_by_label(label, exact=True).nth(nth)
    box.fill(value)
    box.press("Tab")


def choose(page, label, option):
    page.locator("[data-testid=stMultiSelect]").filter(has_text=label).first.locator("input").click()
    page.keyboard.type(option)
    page.get_by_role("option", name=option).first.click()


def invite(page, login, name, subject):
    go(page, "Employees")
    page.get_by_text("Invite an employee").click()
    fill(page, "Login (work e-mail)", login)
    fill(page, "Name", name)
    fill(page, "Subject at the identity provider", subject)
    choose(page, "Roles", "Doctor")
    page.keyboard.press("Escape")
    fill(page, "Why does this person need patient access?", WHY)
    page.get_by_role("button", name="Send invitation").click()
    expect(page.get_by_text("Patient access was requested")).to_be_visible()


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        s = {}

        def signs_in(key, *args, **kw):
            s[key] = sign_in(browser, *args, **kw)
        check("Hospital A's administrator signs in through the provider", lambda: signs_in("admin", "admin-a"))
        check("the overview names the hospital", lambda: (expect(s["admin"].get_by_text("Active employees")).to_be_visible(), s["admin"].screenshot(path=SHOTS / "overview.png")))
        check("invites a doctor", lambda: invite(s["admin"], "doctor@x.example", "Dr New (demo)", "sub-doctor-a"))
        check("invites a SECOND account of their own", lambda: invite(s["admin"], "me-again@x.example", "Dr Fake (demo)", "sub-admin-a-second"))
        s["admin"].screenshot(path=SHOTS / "employees.png", full_page=True)

        def new_person(who):
            page = sign_in(browser, who)
            expect(page.get_by_text("no administration")).to_be_visible()
            page.context.close()
        check("the doctor signs in and has nothing yet", lambda: new_person("doctor-a"))
        check("so does the second account", lambda: new_person("admin-a-second"))
        check("the access approver signs in", lambda: signs_in("approver", "approver-a"))

        def approve(who):
            page = s["approver"]
            go(page, "Access requests")
            card = page.locator("[data-testid=stVerticalBlock]").filter(has=page.get_by_text(who)).filter(has=page.get_by_label("Note (required)")).last
            box = card.get_by_label("Note (required)")
            box.fill("checked with the ward")
            box.press("Tab")
            page.wait_for_timeout(1200)
            card.get_by_role("button", name="Approve").click()
        check("approving the second account is refused: same person", lambda: (approve("Dr Fake"), expect(s["approver"].get_by_text("belong to the same person")).to_be_visible(),
                                                                                    s["approver"].screenshot(path=SHOTS / "refused.png", full_page=True)))
        check("approving the real doctor works", lambda: (approve("Dr New"), expect(s["approver"].get_by_text("Decision recorded")).to_be_visible()))

        def pages():
            for name in ("Departments", "Roles", "Audit history", "Access requests"):
                go(s["admin"], name)
                expect(s["admin"].locator("[data-testid=stException]")).to_have_count(0)
                s["admin"].wait_for_timeout(700)
                s["admin"].screenshot(path=SHOTS / f"{name.lower().replace(' ', '-')}.png", full_page=True)
        check("departments, roles and audit open", pages)
        check("a hospital administrator is nobody at the platform door", lambda: sign_in(browser, "admin-b", True, "not linked to AskNone"))
        check("platform administrators sign in", lambda: (signs_in("one", "root-one", True), signs_in("two", "root-two", True)))
        check("the registry lists both hospitals", lambda: (expect(s["one"].get_by_role("heading", name="Hospitals")).to_be_visible(), s["one"].wait_for_timeout(700), s["one"].screenshot(path=SHOTS / "hospitals.png")))

        def third():
            page = s["one"]
            go(page, "Platform administrators")
            page.get_by_text("Ask for a new platform administrator").click()
            for label, value in (("Login (work e-mail)", "root-three@asknone.example"), ("Name", "Three (demo)"), ("Subject at the identity provider", "sub-root-three"),
                                 ("Reason (at least 10 characters)", "Joins the onboarding team")):
                fill(page, label, value)
            page.get_by_role("button", name="Send request").click()
            expect(page.get_by_text("Another administrator decides")).to_be_visible()
            expect(page.get_by_role("button", name="Approve")).to_have_count(0)
            other = s["two"]
            go(other, "Platform administrators")
            fill(other, "Note (required)", "spoke to them")
            other.wait_for_timeout(1200)
            other.get_by_role("button", name="Approve").click()
            expect(other.get_by_text("Decision recorded")).to_be_visible()
            other.wait_for_timeout(700)
            other.screenshot(path=SHOTS / "administrators.png", full_page=True)
            sign_in(browser, "root-three", True).context.close()
        check("a third administrator needs the second one's approval, then signs in", third)

        def out():
            s["admin"].get_by_role("button", name="Sign out").click()
            expect(s["admin"].get_by_role("button", name="Sign in with your organisation account")).to_be_visible()
        check("signing out returns to the start", out)
        browser.close()
    print(f"{sum(results)}/{len(results)} checks passed")
    sys.exit(0 if all(results) else 1)


main()
