r"""The sign-in with a user ID and a password in a real browser (ADR-025), on the staff page and the administration screens, for every account of DEMO_RUNBOOK.md.

    .venv\Scripts\python scripts\hospital_demo.py --home <scratch dir outside the repo> --fresh --at 10:05 --port 8811
    $env:ASKNONE_BACKEND_URL="http://127.0.0.1:8811"; .venv\Scripts\python -m streamlit run admin_app.py --server.port 8512 --server.address 127.0.0.1 --server.headless true
    py -3.10 tests\browser\password_login_smoke.py http://127.0.0.1:8811 http://localhost:8512 <screenshot dir> [staff admin]

It locks the invented ID "nobody-<time>" only. Use a --fresh database per run.
"""
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

URL, ADMIN, SHOTS = sys.argv[1].rstrip("/"), sys.argv[2].rstrip("/"), Path(sys.argv[3])
PARTS = sys.argv[4:] or ["staff", "admin"]
BOOK = (Path(__file__).resolve().parents[2] / "DEMO_RUNBOOK.md").read_text(encoding="utf-8").split("# Part B")[0]
PASSWORD = re.search(r"Password for all of them: `([^`]+)`", BOOK).group(1)
IDS = re.findall(r"^\| `((?:maa|sunrise|platform|relief)-[a-z-]+)`", BOOK, re.M)
REFUSED = "The user ID or the password is not correct."
CODES = re.compile(r"one-time|send .{0,8}code|6-digit|console", re.I)
SHOTS.mkdir(parents=True, exist_ok=True)
results, problems = [], []


def check(name, ok=True):
    results.append(bool(ok))
    print(("  ok    " if ok else "  FAIL  ") + name, flush=True)


def new(b, **kw):
    c = b.new_context(viewport={"width": 1366, "height": 768}, **kw)
    p = c.new_page()
    p.set_default_timeout(15000)
    p.on("pageerror", lambda e: problems.append(str(e)))
    return p


# ------------------------------------------------------------------ /staff
def enter(p, who, password=PASSWORD):
    p.get_by_label("User ID").fill(who)
    p.get_by_label("Password").fill(password)
    p.get_by_label("Password").press("Enter")


def staff(b):
    p = new(b)
    p.goto(URL + "/staff")
    expect(p.get_by_label("User ID")).to_have_attribute("placeholder", "Enter your ID")
    expect(p.get_by_label("Password")).to_have_attribute("placeholder", "Enter your password")
    check("staff: two fields and one button, nothing about codes",
          p.locator("input").count() == 2 and p.locator("form button").all_inner_texts() == ["Sign in"] and not CODES.search(p.locator("body").inner_text()))
    check("staff: a first visit does not say that a session has ended", p.locator(".error").count() == 0)
    p.screenshot(path=SHOTS / "staff-login.png")
    for key in ("asknone.staff", "asknone.staff.session"):      # a tab left open from the time of the one-time codes, and a damaged value
        p.evaluate("k => sessionStorage.setItem(k, 'x'.repeat(43))", key)
        p.reload()
        p.get_by_label("User ID").wait_for()
        p.evaluate("k => sessionStorage.removeItem(k)", key)
    check("staff: a tab from before the change shows the sign-in, not an error")
    p.reload()
    for who, password in (("maa-reception", "wrong-password"), ("nobody-here", PASSWORD), ("platform-admin", PASSWORD)):
        enter(p, who, password)
        expect(p.locator(".error")).to_have_text(REFUSED)
        expect(p.get_by_label("Password")).to_have_value("")
        p.reload()
    check("staff: wrong password, unknown ID and the platform administrator get the same answer")
    for who in (x for x in IDS if x != "platform-admin"):
        q = new(b)
        q.goto(URL + "/staff")
        enter(q, who)
        if who.startswith("relief"):
            q.get_by_role("button", name="Sunrise").click()
        q.locator("main .title").first.wait_for()
        head = q.locator(".side-head").inner_text()
        check(f"staff: {who} signs in and is in the right hospital", ("Sunrise" if who.startswith(("sunrise", "relief")) else "MAA ENT") in head)
        q.context.close()
    enter(p, "maa-reception")
    p.locator("main .title").first.wait_for()
    cookies = [c for c in p.context.cookies(URL + "/api/v1/me") if c["name"].startswith("asknone_staff")]
    seen = p.evaluate("() => JSON.stringify([document.cookie, {...sessionStorage}, {...localStorage}])")
    check("staff: the session is in an HttpOnly, same-site cookie no script can read",
          len(cookies) == 1 and cookies[0]["httpOnly"] and cookies[0]["sameSite"] == "Strict" and cookies[0]["value"] not in seen and PASSWORD not in seen)
    p.reload()
    p.locator("main .title").first.wait_for()
    check("staff: a reload keeps the session")
    t = p.context.new_page()                                # the same browser, a second person in a second tab
    t.goto(URL + "/staff")
    enter(t, "maa-doctor")
    t.locator("main .title").first.wait_for()
    p.reload()
    p.locator("main .title").first.wait_for()
    check("staff: two people in two tabs stay two people", "Ravi Kumar" in p.locator(".me").inner_text() and "Arvind" in t.locator(".me").inner_text())
    old = p.evaluate("sessionStorage.getItem('asknone.staff.session')")
    p.get_by_role("button", name="Your account").click()
    p.get_by_role("button", name="Sign out").last.click()
    p.get_by_label("User ID").wait_for()
    gone = p.evaluate("n => fetch('/api/v1/me', {headers: {'X-AskNone-Session': n}}).then(r => r.status)", old)
    t.reload()
    t.locator("main .title").first.wait_for()
    check("staff: signing out ends this session and not the other one", gone == 401)
    t.context.clear_cookies()
    t.locator(".side a").nth(1).click()
    expect(t.locator(".error")).to_contain_text("Your session has ended")
    check("staff: an ended session leads back to the sign-in")
    nobody = f"nobody-{int(time.time())}"
    p.reload()
    for _ in range(5):
        enter(p, nobody, "wrong-password")
        expect(p.locator(".error")).to_have_text(REFUSED)
        p.reload()
    enter(p, nobody, "wrong-password")
    expect(p.locator(".error")).to_contain_text("Too many attempts")
    check("staff: the sixth wrong attempt is refused for 15 minutes")


# ------------------------------------------------------------------ administration screens
def door(p, name):
    p.locator("[data-testid=stMain]").get_by_text(name, exact=True).click()
    p.wait_for_timeout(900)


def admin_enter(p, who, password=PASSWORD):
    m = p.locator("[data-testid=stMain]")
    m.get_by_label("User ID", exact=True).fill(who)
    m.get_by_label("Password", exact=True).fill(password)
    m.get_by_role("button", name="Sign in", exact=True).click()


def admin(b):
    p = new(b)
    p.goto(ADMIN)
    m = p.locator("[data-testid=stMain]")
    m.get_by_label("User ID", exact=True).wait_for()
    for name in ("AskNone platform", "Hospital administration"):
        door(p, name)
        check(f"admin: {name}: user ID, password, sign in, and nothing about codes",
              m.locator("input[type=text], input[type=password]").count() == 2 and m.get_by_role("button", name="Sign in", exact=True).count() == 1 and not CODES.search(m.inner_text()))
    p.screenshot(path=SHOTS / "admin-login.png")
    for where, who, password in (("Hospital administration", "maa-admin", "wrong-password"), ("Hospital administration", "platform-admin", PASSWORD), ("AskNone platform", "maa-admin", PASSWORD)):
        door(p, where)
        admin_enter(p, who, password)
        expect(m.get_by_text(REFUSED)).to_be_visible()
        check(f"admin: {who} at '{where}' with {'a wrong' if password != PASSWORD else 'the right'} password is refused")
        p.reload()
        m.get_by_label("User ID", exact=True).wait_for()
    for where, who, sees, not_ in (("Hospital administration", "maa-admin", "Employees", "Hospitals"), ("Hospital administration", "sunrise-admin", "Employees", "Hospitals"), ("AskNone platform", "platform-admin", "Hospitals", "Employees")):
        q = new(b)
        q.goto(ADMIN)
        q.locator("[data-testid=stMain]").get_by_label("User ID", exact=True).wait_for()
        door(q, where)
        admin_enter(q, who)
        side = q.locator("[data-testid=stSidebar]")
        side.locator("label[data-baseweb=radio]").first.wait_for()
        pages = side.locator("label[data-baseweb=radio]").all_inner_texts()
        body = q.locator("body").inner_text()
        check(f"admin: {who} signs in and gets the pages of that role only ({', '.join(pages)})", sees in pages and not_ not in pages)
        if who == "sunrise-admin":
            check("admin: the second hospital's administrator is in the second hospital", "Sunrise" in body and "MAA ENT" not in body)
        q.screenshot(path=SHOTS / f"admin-{who}.png")
        side.get_by_text(sees, exact=True).click()
        q.locator("[data-testid=stMain]").get_by_role("heading", name=sees).first.wait_for()
        check(f"admin: {who}: no error on the page {sees}", q.locator("[data-testid=stException]").count() == 0)
        q.get_by_text("Sign out", exact=True).click()
        q.locator("[data-testid=stMain]").get_by_label("User ID", exact=True).wait_for()
        expect(q.locator("[data-testid=stMain]").get_by_label("Password", exact=True)).to_have_value("")      # Streamlit shows the old form for a moment while it draws the new one
        q.wait_for_timeout(1500)
        check(f"admin: {who} signs out, and what was typed is gone and stays gone", [q.locator("[data-testid=stMain]").get_by_label(x, exact=True).input_value() for x in ("User ID", "Password")] == ["", ""])
        q.context.close()


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for part in PARTS:
        {"staff": staff, "admin": admin}[part](browser)
    browser.close()
check("no script error on any page", not problems)
print("\n".join(problems))
print(f"{sum(results)}/{len(results)} checks passed")
sys.exit(not all(results))
