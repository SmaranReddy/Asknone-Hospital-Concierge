r"""iPad checks of the hosted demo (ADR-019) in WebKit, Safari's engine, with touch, through the real HTTPS proxy and gate.

    py -3.10 tests\browser\public_demo_smoke.py <https url> <passwords.json> <screenshot dir> scenario|guest|layout|patients|stories|gate|emergency|script [chromium]

"script" is for a site started with ASKNONE_SITE_CHAT=script (ADR-027); "guest" is for the ordinary chat.
Default engine: WebKit at iPad sizes. "chromium" as the last argument runs the part at a desktop size instead.
passwords.json: {"presenter": "...", "visitor": "..."} for an operator and a guest access account. scenario, stories, patients and layout share the one
run of the panel, so run those one after another; guest and gate can run beside them. Then emergency by itself (it resets the hospital at the end). Emulation only: it is not a physical iPad (no real Safari toolbar, keyboard, tab suspension or keychain). Prints one line per check.
"""
import json
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

URL, PASSWORDS, SHOTS, PART = sys.argv[1].rstrip("/"), json.loads(Path(sys.argv[2]).read_text()), Path(sys.argv[3]), sys.argv[4]
SHOTS.mkdir(parents=True, exist_ok=True)
SIZES = {"portrait": (820, 1180), "landscape": (1180, 820), "split": (507, 1180)}
DESKTOP = "chromium" in sys.argv[5:]
LOCAL = "localhost" in URL                    # only a local address may use a self-signed certificate
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + f"[{PART}] {name}" + (f": {detail}" if detail else ""), flush=True)


def settle(page, ms=500):
    page.wait_for_timeout(ms)
    page.wait_for_function("() => !document.querySelector('[data-testid=\"stStatusWidget\"]')", timeout=60000)


def device(browser, size="landscape"):
    if DESKTOP:
        ctx = browser.new_context(viewport={"width": 1400, "height": 900}, has_touch=True, ignore_https_errors=LOCAL)
        ctx.set_default_timeout(30000)
        return ctx
    w, h = SIZES[size]
    ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, has_touch=True, is_mobile=True, ignore_https_errors=LOCAL,
                              user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15")
    ctx.set_default_timeout(30000)
    return ctx


def enter(page, user):
    page.goto(URL)
    page.get_by_label("Username").fill(user)
    page.get_by_label("Password").fill(PASSWORDS[user])
    page.get_by_role("button", name="Sign in").tap()
    page.get_by_text("Welcome to MAA E.N.T.").first.wait_for(timeout=60000)
    settle(page)


def open_panel(page):
    """Presenter: from the front page to the control panel, by its address."""
    page.goto(URL + "/?view=app")
    page.get_by_text("Demo control panel").first.wait_for()
    settle(page)


def shot(page, name):
    page.screenshot(path=str(SHOTS / f"{name}.png"))


def overflow(page):
    return page.evaluate("""() => { const m = document.querySelector('[data-testid="stMain"]') || document.documentElement;
        return Math.max(m.scrollWidth - m.clientWidth, document.documentElement.scrollWidth - document.documentElement.clientWidth) }""")


def small_targets(page):
    return page.evaluate("""() => [...document.querySelectorAll('button, [role=radiogroup] label, a[href]')].filter(e => e.offsetParent && e.innerText.trim())
        .map(e => [e.innerText.trim().slice(0, 30), Math.round(e.getBoundingClientRect().height)]).filter(x => x[1] > 0 && x[1] < 40)""")


def step(page):
    """One tap on Next, then wait for the panel to show the following step (or the end)."""
    n, total = map(int, re.search(r"Step (\d+) of (\d+)", page.locator("body").inner_text()).groups())
    page.locator("[class*='st-key-demo_next_'] button").tap()
    done = f"Completed: all {total} steps" if n == total else f"Step {n + 1} of {total}"
    page.get_by_text(re.compile(f"{done}|This step did not work")).first.wait_for(timeout=60000)
    settle(page, 300)
    assert not page.get_by_text("This step did not work").count(), page.get_by_text("This step did not work").first.inner_text()


def scenario(browser):
    ctx = device(browser)
    page = ctx.new_page()
    page.goto(URL)
    shot(page, "01-gate")
    page.get_by_label("Username").fill("presenter")
    page.get_by_label("Password").fill("wrong password")
    page.get_by_role("button", name="Sign in").tap()
    check("a wrong password is refused", page.get_by_role("alert").inner_text() == "That username or password is not right.")
    enter(page, "presenter")
    check("the presenter lands on the hospital page", page.get_by_text("not the official MAA E.N.T. website").count() == 1)
    open_panel(page)
    check("its address opens the control panel", page.get_by_text("Demo control panel").first.is_visible())
    check("the worker is reported as running", page.get_by_test_id("stMetric").filter(has_text="Background worker").inner_text().endswith("Running"))
    shot(page, "02-panel")
    page.locator(".st-key-demo_start button").tap()
    page.get_by_text("Step 1 of 11").wait_for()                    # not an earlier run's button
    settle(page)
    step(page)
    step(page)
    patient = ctx.new_page()                                       # a second Safari tab: the gate cookie covers it
    patient.goto(URL + "/?view=app")
    patient.locator(".st-key-demo_as_patient button").tap()
    patient.get_by_text("Insurance company rejected the claim").first.wait_for()
    settle(patient)
    check("the patient tab opens the scenario's chat", True)
    staff = ctx.new_page()
    staff.goto(URL + "/?view=app")
    staff.locator(".st-key-demo_as_staff button").tap()
    accept = staff.get_by_role("button", name="Accept and take over").first
    staff.get_by_text("Hospital staff console").first.wait_for()
    settle(staff)
    row = staff.locator("[data-testid=stExpander]").filter(has_text="Kenisha Zieme").filter(has_text="insurance escalation").first
    row.locator("summary").first.tap()
    settle(staff)
    shot(staff, "03-staff-request")
    row.get_by_role("button", name="Accept and take over").tap()   # by hand, not through the panel
    staff.locator("[data-testid=stExpander] summary").filter(has_text="Kenisha Zieme").filter(has_text="HUMAN_ACTIVE").first.wait_for(timeout=30000)
    page.bring_to_front()
    step(page)
    check("the panel notices a request accepted by hand", page.get_by_text("Already accepted by hand").count() == 1)
    step(page)
    patient.bring_to_front()
    patient.get_by_text("I am checking the rejection reason with the TPA now").first.wait_for(timeout=15000)
    check("the staff reply reaches the open patient tab by itself", True)
    shot(patient, "04-patient-chat")
    page.bring_to_front()
    while page.locator("[class*='st-key-demo_next_']").count():
        step(page)
    check("the scenario completes, 11 steps verified", page.get_by_text("Completed: all 11 steps").count() == 1)
    shot(page, "05-panel-done")
    page.reload()
    page.get_by_text("Completed: all 11 steps").wait_for(timeout=60000)
    check("a reload keeps the gate session and the scenario state", True)
    patient.bring_to_front()
    patient.locator(".st-key-sign_out button").tap() if patient.locator(".st-key-sign_out button").is_visible() else None
    ctx.close()


def guest(browser):
    ctx = device(browser, "portrait")
    page = ctx.new_page()
    enter(page, "visitor")
    check("the page names no other patient and has no sign-in", not re.search(r"synthetic|PT-\d|Demo control|Sign in", page.locator("body").inner_text()))
    page.goto(URL + "/?view=app")
    page.get_by_text("Welcome to MAA E.N.T.").first.wait_for(timeout=60000)
    check("a link to the panel gives a guest the hospital page", not page.get_by_text("Demo control panel").count())
    settle(page)
    shot(page, "10-guest-page")
    check("the page has no sideways scroll", overflow(page) <= 1, f"{overflow(page)} px")
    page.locator(".st-key-dpw-launch button").tap()
    log = page.locator(".dpw-log")
    log.get_by_text("you last visited Dr. Sameer Joshi on 14 March 2022").wait_for()
    check("the chat starts from the old visit", True)
    shot(page, "11-guest-chat")
    page.locator(".st-key-dpw-chip button").tap()
    log.get_by_text("Is it for the same problem").wait_for()
    box = page.locator(".st-key-dpw-form input")
    check("typing does not zoom the page on an iPad", float(box.evaluate("e => parseFloat(getComputedStyle(e).fontSize)")) >= 16)
    for text, reply in (("something new", "What's been troubling you"), ("I have ear pain", "shall I book it"), ("yes", "You're booked, Imroze")):
        box.fill(text)
        page.get_by_role("button", name="Send").tap()
        log.get_by_text(reply).wait_for()
        settle(page)
    check("a typed message books an appointment", True)
    page.reload()
    page.locator(".st-key-dpw-launch button").tap()
    log.get_by_text("Welcome back, Imroze").wait_for()
    page.get_by_role("button", name="Transcript").tap()
    settle(page)
    check("a reload is a new visit: nothing of the last chat is shown", log.locator(".dpw-m").count() == 1)
    shot(page, "12-guest-transcript")
    page.goto(URL + "/__gate/logout")
    check("signing out closes the demo", page.get_by_label("Password").is_visible())
    page.goto(URL)
    check("and the address is closed again", page.get_by_label("Password").is_visible())


def script(browser):
    """Every line of the presenter's script on the real page, then the controls around it."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from tests.site_script_lines import SCRIPTS
    page = device(browser, "portrait").new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    enter(page, "visitor")
    log, box = page.locator(".log"), page.locator(".field input")

    def say(line, want):
        before = log.locator(".m").count()
        box.fill(line)
        page.get_by_role("button", name="Send").tap()
        try:
            page.wait_for_function("([n, w]) => { const r = [...document.querySelectorAll('*')].find(e => e.shadowRoot?.querySelector('.log')).shadowRoot;"
                                   " return !r.querySelector('.wait') && [...r.querySelectorAll('.log .m')].slice(n).map(e => e.innerText).join(' ').includes(w) }", arg=[before, want.replace("**", "")], timeout=12000)
            return True
        except Exception:
            print("   no answer to", line, "|", log.locator(".m").last.inner_text()[:120])
            return False

    for n, (title, lines) in enumerate(SCRIPTS):
        page.get_by_role("button", name="Chat with AskNone").tap()
        log.get_by_text("I'm your MAA ENT assistant").wait_for()
        check(f"script: {title}", all([say(line, want) for line, want in lines]))
        shot(page, f"script-{n}")
        page.get_by_role("button", name="End the chat").tap()
    page.get_by_role("button", name="Chat with AskNone").tap()
    page.wait_for_timeout(1200)
    check("ending the chat starts a fresh one", log.locator(".m").count() == 1)
    page.get_by_role("button", name="Speak your message").tap()
    page.wait_for_timeout(1900)
    check("the simulated microphone fills in the next line", box.input_value() == "I want to book a follow-up for my sinus problem")
    page.get_by_role("button", name="Send").tap()
    page.get_by_role("button", name="Confirm & Proceed").tap()
    page.get_by_role("button", name="It's the same problem").tap()
    page.get_by_role("button", name="4:30 PM").tap()
    log.get_by_text("You're booked, Imroze").wait_for()
    page.wait_for_timeout(500)
    count = log.locator(".m").count()
    page.get_by_role("button", name="Minimise the chat").tap()
    page.get_by_role("button", name="Chat with AskNone").tap()
    check("minimising keeps the chat, and nothing is shown twice", log.locator(".m").count() == count == 9, log.locator(".m").count())
    page.get_by_role("button", name="Attach a document").tap()
    page.get_by_role("button", name="Old report").tap()
    log.get_by_text("I've got your old report").wait_for()
    check("typing does not zoom the page on an iPad", float(box.evaluate("e => parseFloat(getComputedStyle(e).fontSize)")) >= 16)
    page.get_by_role("button", name="Check Reports").tap()
    for name in ("Sinus CT scan", "Nasal endoscopy", "Sinus CT scan"):              # the list stays usable after one was opened
        before = log.get_by_text("can take you through what it says").count()
        page.get_by_role("button", name=name).tap()
        expect(log.get_by_text("can take you through what it says")).to_have_count(before + 1)
    check("every report can be opened from the same list", True)
    page.set_viewport_size({"width": 390, "height": 740})
    page.wait_for_timeout(400)
    check("on a phone the chat fills the screen, with no sideways scroll", page.locator(".panel").bounding_box()["width"] == 390 and overflow(page) <= 1 and log.evaluate("e => e.scrollWidth - e.clientWidth") <= 1)
    shot(page, "script-phone")
    check("no script errors", not errors, errors[:2])


def layout(browser):
    pages = ["🧑‍⚕️ Staff console", "🧭 Patient journey", "📋 Audit & boundaries", "👥 Patients", "🗓️ Roster", "📊 Insights", "📈 Operations", "🎬 Demo control"]
    ctx = device(browser)
    page = ctx.new_page()
    enter(page, "presenter")
    open_panel(page)
    if not page.locator(".st-key-demo_as_supervisor button").count():
        page.locator(".st-key-demo_start button").tap()
        page.locator(".st-key-demo_as_supervisor button").wait_for()
    page.locator(".st-key-demo_as_supervisor button").tap()
    page.get_by_text("Hospital staff console").first.wait_for()
    small = {}
    for i, name in enumerate(pages):
        for size, (w, h) in SIZES.items():
            page.set_viewport_size({"width": w, "height": h})
            page.wait_for_timeout(250)
            target = page.locator("[data-testid=stSidebar]").get_by_text(name, exact=True).first
            if size == "portrait":
                opened = page.locator("[data-testid=stExpandSidebarButton]")
                if not target.is_visible() and opened.count() and opened.first.is_visible():
                    opened.first.tap()
                    page.wait_for_timeout(400)
            if size == "portrait":
                target.tap()
                settle(page, 700)
            if size != "portrait":
                settle(page, 500)
            errors = page.locator("[data-testid=stException]").count()
            o = overflow(page)
            check(f"{name[2:].strip()} at {size}", o <= 1 and not errors, f"sideways scroll {o} px, errors {errors}")
            shot(page, f"2{i}-{size}")
            for t, px in small_targets(page):
                small[t] = px
    print(f"INFO [layout] controls under 40 px high: {small}")
    ctx.close()


def stories(browser):
    """The three other coordination stories, tapped through step by step."""
    ctx = device(browser)
    page = ctx.new_page()
    enter(page, "presenter")
    open_panel(page)
    for title, total in (("A worried family", 11), ("Going home", 11), ("Nobody picked it up", 7)):
        page.locator(".st-key-demo_scenario").get_by_text(re.compile(title)).tap()
        settle(page, 900)
        page.locator(".st-key-demo_start button").tap()
        page.get_by_text(f"Step 1 of {total}").wait_for()
        settle(page)
        for _ in range(total):
            step(page)
        check(f"“{title}” completes", page.get_by_text(f"Completed: all {total} steps").count() == 1)
        shot(page, f"7-{title.split()[0].lower()}")
    ctx.close()


def patients(browser):
    """A supervisor finds a Synthea-backed patient, reads the history and follows a request; at every iPad size and as a phone."""
    ctx = device(browser)
    page = ctx.new_page()
    enter(page, "presenter")
    open_panel(page)
    if not page.locator(".st-key-demo_as_supervisor button").count():
        page.locator(".st-key-demo_start button").tap()
        page.locator(".st-key-demo_as_supervisor button").wait_for()
        settle(page, 1000)
    page.locator(".st-key-demo_as_supervisor button").tap()
    page.get_by_text("Hospital staff console").first.wait_for()
    page.locator("[data-testid=stSidebar]").get_by_text("👥 Patients", exact=True).tap()
    page.get_by_text("21 of 21 patients").wait_for()
    settle(page)
    box = page.locator(".st-key-patients_query input")
    box.wait_for()                                                 # Streamlit loads this input on first use
    box.fill("waelchi")
    box.press("Enter")
    page.get_by_text("1 of 21 patients").wait_for()
    check("a patient is found by name", page.get_by_text("Minh Waelchi").count() > 0)
    box.fill("")
    box.press("Enter")
    page.get_by_text("21 of 21 patients").wait_for()
    shot(page, "60-patients")
    for view, text in (("Admissions", "Bed reserved in Ward"), ("Discharges", "Discharge summary: (approved|waiting|not started)")):
        page.locator(".st-key-patients_view").get_by_text(view, exact=True).tap()
        settle(page, 900)
        check(f"the {view.lower()} board opens", page.get_by_text(re.compile(text)).count() > 0)
        shot(page, f"61-{view.lower()}")
    page.locator(".st-key-patients_view").get_by_text("All patients", exact=True).tap()
    settle(page)
    page.get_by_label("Search by name, patient ID or department").fill("waelchi")
    page.get_by_label("Search by name, patient ID or department").press("Enter")
    page.get_by_text("1 of 21 patients").wait_for()
    page.locator(".st-key-patient_open_PT-1001 button").tap()
    page.get_by_role("heading", name="Minh Waelchi").wait_for()
    settle(page)
    shot(page, "62-coordination")
    tabs = page.get_by_role("tab")
    names = [t.strip() for t in tabs.all_inner_texts()]
    check("the profile has its nine parts", len(names) == 9, names)
    for i, name in enumerate(names):
        tabs.nth(i).tap()
        content = page.locator("[role=tabpanel]:visible").first.locator("[data-testid=stDataFrame], li").first
        content.wait_for()                                         # Streamlit loads its table component on first use
        settle(page, 700)
        check(f"{name} shows recorded content", content.is_visible() and not page.locator("[data-testid=stException]").count())
        shot(page, f"63-{i}")
    for size, (w, h) in {**SIZES, "phone": (390, 844), "desktop": (1400, 900)}.items():
        page.set_viewport_size({"width": w, "height": h})
        settle(page, 700)
        tabs.nth(1).tap()
        settle(page, 700)
        check(f"the profile fits at {size}", overflow(page) <= 1, f"{overflow(page)} px")
        shot(page, f"64-{size}")
    ctx.close()


def gate(browser):
    ctx = device(browser, "portrait")
    page = ctx.new_page()
    enter(page, "presenter")
    chat = ctx.new_page()
    chat.goto(URL)
    chat.get_by_text("Welcome to MAA E.N.T.").first.wait_for(timeout=60000)
    settle(chat)
    check("the hospital page is behind the gate too", chat.locator(".st-key-dpw-launch button").count() == 1)
    ctx2 = browser.new_context(ignore_https_errors=LOCAL)
    statuses = [ctx2.request.get(URL + p).status for p in ("/_stcore/host-config", "/static/index.html", "/app/static/hero.mp4", "/?view=app")]
    check("no page, asset or endpoint opens without an account", all(s in (200, 401) for s in statuses) and "Password" in ctx2.request.get(URL + "/", headers={"Accept": "text/html"}).text()
          and statuses[:3] == [401] * 3, statuses)


def emergency(browser):
    ctx = device(browser)
    page = ctx.new_page()
    enter(page, "presenter")
    open_panel(page)
    settle(page, 1500)
    page.locator(".st-key-demo_scenario").get_by_text("Danger signs").tap()
    settle(page)
    page.locator(".st-key-demo_start button").tap()
    page.get_by_text("Step 1 of 6").wait_for()
    while page.locator("[class*='st-key-demo_next_']").count():
        step(page)
    check("the emergency scenario completes, 6 steps verified", page.get_by_text("Completed: all 6 steps").count() == 1)
    shot(page, "30-emergency-done")
    box = page.locator("[data-testid=stExpander]").filter(has_text="Reset the hospital")
    box.locator("summary").tap()
    settle(page)
    button = page.locator(".st-key-demo_reset button")
    check("reset asks for confirmation first", button.is_disabled())
    page.locator(".st-key-demo_reset_sure label").tap()
    page.wait_for_function("() => !document.querySelector('.st-key-demo_reset button').disabled")
    button.tap()
    page.get_by_role("button", name="Start this scenario").wait_for(timeout=60000)
    settle(page)
    check("reset clears the run and renews the clock", page.get_by_text(re.compile("^8[45] min$")).count() == 1)
    ctx.close()


with sync_playwright() as p:
    b = (p.chromium if DESKTOP else p.webkit).launch()
    try:
        {"scenario": scenario, "guest": guest, "layout": layout, "patients": patients, "stories": stories, "gate": gate, "emergency": emergency, "script": script}[PART](b)
    except Exception as exc:
        check("ran to the end", False, f"{exc.__class__.__name__}: {str(exc)[:500]}")
        for i, c in enumerate(b.contexts):
            for j, pg in enumerate(c.pages):
                shot(pg, f"fail-{PART}-{i}{j}")
    b.close()
sys.exit(0 if results and all(results) else 1)
