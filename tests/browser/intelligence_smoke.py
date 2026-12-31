r"""AskNone Intelligence in a real browser (ADR-027). Playwright is not a dependency of the project (py -3.10 has it).

    .venv\Scripts\python scripts\hospital_demo.py --home <scratch dir outside the repo> --fresh --at 11:05 --port 8811
    py -3.10 tests\browser\intelligence_smoke.py http://127.0.0.1:8811 <screenshot dir> [overview ask build saved exports roles layout]

The parts are independent of each other and may run at the same time.
"""
import csv
import io
import re
import sys
import zipfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

URL, SHOTS = sys.argv[1].rstrip("/"), Path(sys.argv[2])
PARTS = sys.argv[3:] or ["overview", "ask", "build", "saved", "exports", "roles", "layout"]
PASSWORD = re.search(r"Password for all of them: `([^`]+)`", (Path(__file__).resolve().parents[2] / "DEMO_RUNBOOK.md").read_text(encoding="utf-8")).group(1)
SIZES = {"desktop": (1440, 900), "tablet": (820, 1180), "mobile": (390, 844)}
SHOTS.mkdir(parents=True, exist_ok=True)
results, problems = [], []


def check(name, ok=True, info=""):
    results.append(bool(ok))
    print(("  ok    " if ok else "  FAIL  ") + name + ("" if ok else f"   {info}"), flush=True)


def staff(browser, login, size="desktop"):
    w, h = SIZES[size]
    page = browser.new_context(viewport={"width": w, "height": h}, accept_downloads=True).new_page()
    page.on("pageerror", lambda e: problems.append(f"{login}: {e}"))
    page.on("console", lambda m: problems.append(f"{login}: {m.text}") if m.type == "error" and "status of 4" not in m.text and "ERR_FAILED" not in m.text else None)
    page.goto(f"{URL}/staff")
    page.fill("input[name=username]", login)
    page.fill("input[name=password]", PASSWORD)
    page.click("button.primary")
    page.wait_for_selector("main .title")
    return page


def open_(page, tab="overview", wait=".intel"):
    page.goto(f"{URL}/staff#/intelligence/{tab}")
    page.wait_for_selector(f".intel .tablist a.on[href$='{tab.split('?')[0]}']")
    page.wait_for_selector(wait)


def ask(page, question):
    page.fill("#ask", question)
    page.keyboard.press("Enter")
    page.wait_for_selector(".reply")
    page.wait_for_function("() => !document.querySelector('.intel .spin')")


def kpi(page, name):
    return page.locator(".kpi", has=page.locator(".kpi-name", has_text=re.compile(f"^{re.escape(name)}$"))).first.locator("strong").inner_text()


def overview(b):
    page = staff(b, "maa-supervisor")
    page.click(".side a[data-page=intelligence]")
    page.wait_for_selector(".board")
    check("the page opens from the menu of the staff dashboard, with key figures and charts", page.locator(".kpi").count() >= 12 and page.locator(".chart").count() >= 2 and page.locator(".bars").count() >= 3)
    check("it says for whom, for which days and when it was calculated", re.search(r"01 Dec 2026|\d\d \w{3} \d{4} to .*whole hospital.*Updated", page.locator(".meta").first.inner_text()))
    whole = int(kpi(page, "New requests"))
    page.get_by_label("Department", exact=True).select_option("Billing")
    page.wait_for_url("**department=Billing**")
    expect(page.locator(".meta").first).to_be_visible()
    page.wait_for_function("n => +[...document.querySelectorAll('.kpi')].find(k => k.innerText.startsWith('New requests')).querySelector('strong').innerText < n", arg=whole)
    check("the department filter limits the figures", 0 < int(kpi(page, "New requests")) < whole)
    page.get_by_label("Period", exact=True).select_option("last_7_days")
    page.wait_for_url("**range=last_7_days**")
    page.reload()
    page.wait_for_selector(".board")
    check("period and department stay after a reload", page.get_by_label("Period", exact=True).input_value() == "last_7_days" and page.get_by_label("Department", exact=True).input_value() == "Billing")
    open_(page, "overview", ".board")
    page.wait_for_function("n => document.querySelector('.kpi strong')?.innerText === String(n)", arg=whole)
    page.locator("button.kpi", has_text="New requests").first.click()
    page.wait_for_selector("dialog table tbody tr")
    text = page.locator("dialog").inner_text()
    check("a figure opens the records behind it, all of them for a supervisor", re.search(rf"{whole} of {whole} requests", text), text[:120])
    check("the list has pages", whole <= 50 or page.locator("dialog .pages").count() == 1)
    page.locator("dialog tbody a").first.click()
    page.wait_for_url("**#/requests/**")
    expect(page.locator("dialog")).to_have_count(0)
    check("a record opens the request itself")
    page.go_back()
    page.wait_for_selector(".board")
    page.locator("button.bar-row").first.click()
    page.wait_for_selector("dialog table tbody tr")
    check("a bar opens its own records")
    page.keyboard.press("Escape")
    page.locator(".section", has_text="SLA compliance by department").get_by_role("button", name=re.compile("is calculated")).click()
    check("every figure explains itself", all(x in page.locator("dialog").inner_text() for x in ("Calculation", "Counted by", "Source", "Left out", "IST")), page.locator("dialog").inner_text())
    page.keyboard.press("Escape")
    panel = page.locator(".section", has_text="New and resolved requests")
    panel.get_by_role("button", name=re.compile("as a table")).click()
    check("every chart is also a table", panel.locator("tbody tr").count() == 25 and panel.locator("tfoot").inner_text().startswith("All together"))
    panel.get_by_role("button", name=re.compile("as a table")).click()
    panel.locator("svg.chart").hover()
    check("the chart names the point under the pointer", page.locator(".tip strong").count() == 2)
    panel.locator("svg.chart").click()
    page.wait_for_selector("dialog[open]")
    picks = page.locator("dialog .btn.quiet").all_inner_texts()
    if picks:                                             # both lines have records on this day: the page asks which
        page.locator("dialog .btn.quiet", has_text="Resolved requests").click()
    page.wait_for_selector("dialog table tbody tr")
    check("a point of a chart opens the records of the line that is meant", not picks or "Resolved requests" in page.locator("dialog h2").inner_text(), picks)
    page.keyboard.press("Escape")
    check("a day that is still running is marked", "so far" in panel.inner_text())
    panel.locator("svg.chart").focus()
    page.keyboard.press("End")
    check("and reads it out with the arrow keys", "New requests" in panel.locator(".sr[aria-live]").inner_text())
    page.route("**/intelligence/overview*", lambda r: r.abort())
    page.get_by_role("button", name="Refresh").click()
    page.wait_for_selector(".state.bad")
    page.unroute("**/intelligence/overview*")
    page.get_by_role("button", name="Try again").click()
    page.wait_for_selector(".board")
    check("a failure is shown and can be tried again")


def asking(b):
    page = staff(b, "maa-gm")
    open_(page, "ask", "#ask")
    check("the question field and suggested questions are there", page.get_by_placeholder("Ask anything about your hospital's operations.").is_visible() and page.locator(".chip").count() >= 5)
    for q in page.locator(".chip").all_inner_texts():
        ask(page, q)
        check(f"answered: {q}", page.locator("#report").count() == 1 and page.locator(".reply .hint").count() == 0, page.locator(".reply").inner_text()[:300])
    ask(page, "Compare SLA performance across departments this month")
    shown = page.locator(".reply").inner_text()
    check("the answer says how the question was read and that rules calculated it", "How the question was read" in shown and "SLA compliance, by department" in shown and "not from AI" in shown, shown)
    ask(page, "Which request categories are increasing this month?")
    check("a question about change names what changed", re.search(r"Up: \w.* from \d+ to \d+", page.locator(".reply").inner_text()) and "before:" in page.locator("#report .bars").inner_text(), page.locator(".reply").inner_text())
    ask(page, "Show new requests per week last 30 days compared with the period before")
    check("a report by time shows the change of the total", page.locator("#report .totals .delta").count() == 1 and "before:" in page.locator("#report .totals").inner_text(), page.locator("#report").inner_text()[:300])
    ask(page, "What is the average response time this month?")
    check("an ambiguous question is asked back", "One question first" in page.locator(".reply").inner_text() and page.locator(".reply .chip").count() == 3)
    page.locator(".reply .chip").first.click()
    page.wait_for_selector("#report")
    check("and one click answers it")
    for q, word in (("What was our profit last month?", "not available"), ("How satisfied are patients?", "not available"), ("Show the requests of PT-1001", "cannot be answered")):
        ask(page, q)
        check(f"refused with a reason: {q}", word in page.locator(".reply").inner_text() and page.locator("#report").count() == 0, page.locator(".reply").inner_text()[:200])
    page.fill("#ask", "<img src=x onerror=alert(1)> pending requests by department")
    page.keyboard.press("Enter")
    page.wait_for_selector(".reply")
    check("a question is never markup", page.locator("main img").count() == 0)


def build(b):
    page = staff(b, "maa-operations")
    open_(page, "build", ".build-form")
    check("without a figure there is nothing to run, and the page says so", "Choose at least one figure" in page.locator(".build-out").inner_text())
    page.check('[data-id="new_requests"]')
    page.check('[data-id="resolved_requests"]')
    groups = page.locator("#b-group option").all_inner_texts()
    check("only groupings that fit all figures are offered", "Department" in groups and "Doctor" not in groups, groups)
    page.select_option("#b-group", "department")
    page.select_option("#b-chart", "donut")
    page.get_by_role("button", name="Show report").click()
    page.wait_for_selector("#report .donut")
    check("a donut for parts of a whole", page.locator(".donut").count() == 2)
    page.locator(".picks summary", has_text="Response and SLA").click()
    page.check('[data-id="sla_compliance"]')
    check("a chart that no longer fits is taken back", page.locator("#b-chart").input_value() == "auto" and "Donut" not in page.locator("#b-chart option").all_inner_texts())
    page.locator(".filter", has_text="Department").locator("summary").click()
    page.locator(".filter", has_text="Department").get_by_text("Billing", exact=True).click()
    page.locator(".pick-row", has_text="Compare with the period before").locator("input").check()
    page.select_option("#b-chart", "table")
    page.get_by_role("button", name="Show report").click()
    page.wait_for_selector("#report table")
    check("filter, comparison and table", "Filters: Department: Billing" in page.locator("#report").inner_text() and "Compared with" in page.locator("#report").inner_text() and page.locator("#report tbody tr").count() == 1)
    page.uncheck('[data-id="sla_compliance"]')
    page.uncheck('[data-id="resolved_requests"]')
    page.locator(".filter", has_text="Department").locator("summary").click()
    page.locator(".filter", has_text="Department").locator("label", has_text="Billing").locator("input").uncheck()
    page.select_option("#b-group", "day")
    page.select_option("#b-chart", "table")
    page.get_by_role("button", name="Show report").click()
    page.wait_for_function("() => document.querySelectorAll('#report tbody tr').length === 25")
    page.get_by_role("button", name="Next").click()
    check("a long table has pages", page.locator("#report tbody tr").count() == 5)
    page.locator("#report .sort").nth(1).click()
    column = [int(x) for x in page.locator("#report tbody td.num").all_inner_texts()]
    check("and sorts by a figure", column == sorted(column, reverse=True) and page.locator("#report th[aria-sort=descending]").count() == 1, column)
    page.get_by_text("Not available", exact=True).click()
    check("what is not available is listed with the reason and cannot be chosen", page.locator(".missing p").count() == 13 and page.locator(".missing input").count() == 0)
    page.select_option("#b-range", "custom")
    page.get_by_role("button", name="Show report").click()
    page.wait_for_function("() => document.querySelector('.build-form .error').innerText")
    check("a missing date is explained in plain words", page.locator(".build-form .error").inner_text() == "Choose the first and the last day.")
    page.select_option("#b-range", "today")
    page.fill("input[aria-label='Find a figure']", "wait")
    check("figures can be searched", 0 < page.locator(".picks details:not(.missing) .pick-row").count() < 8)


def saved(b):
    page = staff(b, "maa-billing-head")
    open_(page, "build?x=1".split("?")[0], ".build-form")
    page.check('[data-id="new_requests"]')
    page.select_option("#b-group", "category")
    page.get_by_role("button", name="Save", exact=True).click()
    page.locator("dialog").get_by_label("Name").fill("Billing questions by category")
    page.get_by_label("Description (optional)").fill("For the Monday meeting")
    page.locator("dialog .btn.primary").click()
    page.wait_for_selector(".toast")
    open_(page, "saved", ".saved")
    card = page.locator(".saved", has_text="Billing questions by category")
    check("a saved report is listed with its description", card.count() == 1 and "Monday" in card.inner_text())
    card.get_by_role("button", name="Run", exact=True).click()
    page.wait_for_url("**/report/RPT-*")
    page.wait_for_selector("#report")
    check("it runs again, for the own department only", "your departments (Billing)" in page.locator("#report").inner_text(), page.locator("#report").inner_text()[:200])
    page.go_back()
    page.locator(".saved a", has_text="Change").click()
    page.wait_for_selector(".build-form")
    check("changing it starts from what was saved", page.is_checked('[data-id="new_requests"]') and page.locator("#b-group").input_value() == "category")
    page.select_option("#b-group", "priority")
    page.get_by_role("button", name="Save changes").click()
    page.locator("dialog .btn.primary").click()
    page.wait_for_selector(".toast")
    open_(page, "saved", ".saved")
    check("the change is kept", "by priority" in page.locator(".saved").first.inner_text())
    page.locator("tbody a").first.click()
    page.wait_for_selector("#report")
    check("an earlier report opens from the history", True)
    page.go_back()
    page.wait_for_selector(".saved")
    page.locator(".saved").first.get_by_role("button", name=re.compile("Delete")).click()
    page.locator("dialog .btn.primary").click()
    page.wait_for_selector("text=Nothing saved yet")
    check("and deleting asks first")
    other = staff(b, "maa-gm")
    open_(other, "saved", ".side-title")
    check("nobody else sees them", "Billing questions" not in other.locator("main").inner_text())


def exports(b):
    page = staff(b, "maa-ceo")
    open_(page, "ask", "#ask")
    ask(page, "Compare new requests by department last 30 days")
    page.locator("#report").get_by_role("button", name=re.compile("as a table")).click()
    screen = {r.locator("td").first.inner_text(): r.locator("td").nth(1).inner_text().split()[0] for r in page.locator("#report tbody tr").all()}
    files = {}
    for name in ("PDF", "Excel", "CSV"):
        with page.expect_download() as d:
            page.locator("#report").get_by_role("button", name=name, exact=True).click()
        path = SHOTS / d.value.suggested_filename
        d.value.save_as(path)
        files[name] = path.read_bytes()
    check("three files arrive", files["PDF"].startswith(b"%PDF") and zipfile.ZipFile(io.BytesIO(files["Excel"])).testzip() is None)
    rows = list(csv.reader(io.StringIO(files["CSV"].decode("utf-8-sig"))))
    table = {r[2]: r[3] for r in rows if len(r) > 5 and r[2] in screen}
    check("the numbers of the file are the numbers of the screen", table == screen and len(screen) > 3, (table, screen))
    text = files["CSV"].decode("utf-8-sig")
    check("the file says hospital, period, filters, definition and that the data is synthetic", all(x in text for x in ("MAA ENT", "Period", "Filters", "Requests raised in the period")) and "synthetic" in text.lower())


def roles(b):
    wanted = {"maa-reception": (["Appointments and patient flow"], ["Billing", "Requests now and in this period"]), "maa-doctor": (["Appointments and patient flow"], ["Billing", "Administration"]),
              "maa-billing-head": (["Requests now and in this period"], ["Billing", "Administration"]), "maa-finance": (["Billing"], ["Requests now and in this period", "Appointments and patient flow"]),
              "maa-hr": (["Administration", "Employees by role"], ["Billing", "Requests now and in this period"]), "maa-ceo": (["Billing", "Requests now and in this period"], ["Open requests by employee"]),
              "maa-admin": (["Administration"], ["Billing", "Open requests by employee"])}
    for login, (has, hasnt) in wanted.items():
        page = staff(b, login)
        open_(page, "overview", ".board")
        titles = page.locator(".section h2").all_inner_texts()
        check(f"{login}: the panels of the role and no others", all(t in titles for t in has) and not any(t in titles for t in hasnt), titles)
        if login == "maa-ceo":
            page.locator("button.kpi", has_text="New requests").click()
            page.wait_for_selector("dialog p")
            page.wait_for_function("() => document.querySelector('dialog').innerText.includes('behind this figure')")
            check("the executive sees the figure and is told that the records are not theirs", "cannot be listed" in page.locator("dialog").inner_text() and page.locator("dialog table").count() == 0)
            maa = page.locator(".kpi strong").first.inner_text()
        page.context.close()
    page = staff(b, "maa-approver")
    check("a role without reports has no such page", page.locator(".side a[data-page=intelligence]").count() == 0)
    page.goto(f"{URL}/staff#/intelligence")
    page.wait_for_selector("text=not part of your role")
    page = staff(b, "sunrise-ceo")
    open_(page, "overview", ".board")
    check("the other hospital has its own figures", page.locator(".kpi strong").first.inner_text() != maa and "MAA" not in page.locator("#app").inner_text())


def layout(b):
    for size in SIZES:
        page = staff(b, "maa-gm", size)
        for tab, wait in (("overview", ".board"), ("ask", "#ask"), ("build", ".build-form"), ("saved", ".side-title")):
            open_(page, tab, wait)
            if tab == "ask":
                ask(page, "Compare resolution times by department last 30 days")
            if tab == "build":
                page.check('[data-id="new_requests"]')
                page.select_option("#b-group", "week")
                page.get_by_role("button", name="Show report").click()
                page.wait_for_selector("#report")
            page.wait_for_timeout(300)
            wide = page.evaluate("document.documentElement.scrollWidth - innerWidth")
            tiny = page.evaluate("[...document.querySelectorAll('main button, main select')].filter(e => e.offsetParent && !e.matches('.link, .sort, .bar-row') && e.getBoundingClientRect().height < 32).length")
            page.screenshot(path=str(SHOTS / f"intel_{size}_{tab}.png"), full_page=True)
            check(f"{size}: {tab} fits, with buttons large enough", wide <= 0 and tiny == 0, (wide, tiny))
        page.context.close()


with sync_playwright() as p:
    browser = p.chromium.launch()
    for part in PARTS:
        print(part, flush=True)
        {"overview": overview, "ask": asking, "build": build, "saved": saved, "exports": exports, "roles": roles, "layout": layout}[part](browser)
    browser.close()
check("no script error on any page", not problems, problems[:5])
print(f"{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
