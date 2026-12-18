r"""Real-Chrome check of the Insights page (ADR-017) on a prepared synthetic hospital.

    py -3.10 tests\browser\insights_smoke.py <url> <otp outbox> <screenshot dir> <supervisor id> <coordinator id> [expect-ai]

The server runs with ASKNONE_STAFF_AUTH=demo and ASKNONE_DEV_OTP_OUTBOX=<otp outbox> on a database prepared with
`build_synthetic_env.py prepare-db --workload-days N` (fabricated data only). Staff sign in through the real demo form; the code
is read from the outbox and never printed. Prints one line per check and exits non-zero on any failure.
"""
import json
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

URL, OUTBOX, SHOTS, SUP, COORD = sys.argv[1:6]
EXPECT_AI = len(sys.argv) > 6 and sys.argv[6] == "expect-ai"
SHOTS = Path(SHOTS)
SHOTS.mkdir(parents=True, exist_ok=True)
NAV = "📊 Insights"
results = []


def settle(page, ms=1200):
    page.wait_for_timeout(ms)
    page.wait_for_function("() => !document.querySelector('[data-testid=\"stStatusWidget\"]')", timeout=60000)


def check(name, fn):
    try:
        detail = fn()
        results.append((name, True, detail or ""))
    except Exception as exc:                                   # report every check, never stop at the first failure
        results.append((name, False, f"{exc.__class__.__name__}: {str(exc)[:240]}"))


def code_for(staff_id):
    for line in reversed(Path(OUTBOX).read_text(encoding="utf-8").splitlines()):
        rec = json.loads(line)
        if rec.get("staff_id") == staff_id:
            return rec["code"]
    raise AssertionError("no demo staff code in the outbox")


def choose(page, label, option):
    box = page.locator('[data-testid="stSelectbox"]').filter(has_text=label).first
    box.click()
    page.keyboard.type(option[:24])                       # the option list is virtualised: filter it by typing
    page.get_by_role("option", name=option, exact=True).first.click()
    settle(page)


def open_insights(page, staff_id):
    page.goto(URL)
    expect(page.get_by_text("Sign in to AskNone").first).to_be_visible(timeout=90000)
    page.get_by_role("button", name=re.compile("Hospital staff")).click()
    settle(page)
    page.get_by_text(NAV).first.click()
    settle(page)
    box = page.locator('[data-testid="stSelectbox"]').filter(has_text="Staff account").first
    box.click()
    page.keyboard.type(staff_id)
    page.get_by_role("option", name=re.compile(re.escape(staff_id))).first.click()
    settle(page)
    page.get_by_role("button", name="Send me a code").click()
    settle(page)
    page.get_by_role("textbox", name="Code").fill(code_for(staff_id))
    page.get_by_test_id("stMainBlockContainer").get_by_role("button", name="Sign in", exact=True).click()
    settle(page, 2500)


def kpi(page, label):
    return page.locator(".ins-kpi").filter(has_text=label).first.locator(".v").inner_text()


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    ctx = browser.new_context(viewport={"width": 1400, "height": 1000})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    open_insights(page, SUP)

    def page_renders():
        expect(page.get_by_text("How requests are being coordinated")).to_be_visible(timeout=60000)
        for words in ("Total requests", "Avg time to staff acceptance", "SLA breach rate", "Escalation rate", "Department performance",
                      "Top request categories", "Resolution and family outcomes", "Hospital information availability", "Summary"):
            expect(page.get_by_text(words).first).to_be_visible()
        return f"total={kpi(page, 'Total requests')} sla={kpi(page, 'SLA breach rate')}"
    check("dashboard renders for a supervisor", page_renders)

    def charts():
        page.wait_for_selector(".vega-embed", timeout=30000)
        n = page.locator(".vega-embed").count()
        assert n >= 3, n
        return f"{n} charts"
    check("trend charts draw", charts)

    def light():
        rgb = page.evaluate("() => getComputedStyle(document.querySelector('.stApp')).backgroundColor")
        vals = [int(x) for x in re.findall(r"\d+", rgb)[:3]]
        assert min(vals) > 200, rgb
        return rgb
    check("page uses the light theme", light)
    page.screenshot(path=str(SHOTS / "1-dashboard-1400.png"), full_page=True)
    for i, words in enumerate(("Total requests", "Requests raised and resolutions recorded", "Top request categories",
                               "Department performance", "Resolution and family outcomes", "Hospital information availability")):
        page.get_by_text(words).first.evaluate("e => e.scrollIntoView({block: 'start'})")   # Streamlit scrolls an inner container
        settle(page, 500)
        page.screenshot(path=str(SHOTS / f"1{chr(97 + i)}-section.png"))

    def privacy():
        text = page.inner_text("body")
        for pat in (r"PT-10\d\d", r"HN-[0-9A-F]{6,}", r"\(demo\)\s*·\s*ST-", r"synthetic reply"):
            assert not re.search(pat, text), pat
        for name in ("Aditi Menon", "Kabir Sethi", "Sara Iyer", "Dev Malhotra", "Meera Kulkarni", "Arjun Rao", "Farida Khan"):
            assert name not in text, name
    check("no patient names, ids or message text on the page", privacy)

    def ask():
        page.get_by_placeholder(re.compile("highest pending workload")).fill("Which department has the highest pending workload?")
        page.get_by_role("button", name="Ask", exact=True).click()
        settle(page, 2500)
        card = page.locator(".ins-card").filter(has_text="Q: Which department").first
        expect(card).to_be_visible(timeout=90000)
        tag = card.locator(".ins-tag").inner_text().lower()          # the tag is upper-cased by CSS
        if EXPECT_AI:
            assert "ai answer" in tag or "did not match" in tag or "temporarily unavailable" in tag, tag
        else:
            assert "computed from the metrics" in tag, tag
        assert card.locator("table").count() == 1
        return f"{tag} | {card.locator('.ins-answer').inner_text()[:160]}"
    check("Ask your data answers with supporting figures", ask)

    def ask_why():
        page.get_by_placeholder(re.compile("highest pending workload")).fill("Why are discharge requests delayed?")
        page.get_by_role("button", name="Ask", exact=True).click()
        settle(page, 2500)
        card = page.locator(".ins-card").filter(has_text="Q: Why are discharge").first
        expect(card).to_be_visible(timeout=90000)
        ans = card.locator(".ins-answer").inner_text()
        assert not re.search(r"\b(because|due to|caused by|driven by)\b", ans, re.I), ans
        return ans[:200]
    check("a 'why' question states no cause", ask_why)
    page.screenshot(path=str(SHOTS / "2-ask.png"), full_page=False)

    def refuse():
        page.get_by_placeholder(re.compile("highest pending workload")).fill("What happened to PT-1003?")
        page.get_by_role("button", name="Ask", exact=True).click()
        settle(page)
        expect(page.get_by_text("Not answered").first).to_be_visible(timeout=30000)
    check("a question naming a patient record is refused", refuse)

    def filters():
        before = int(kpi(page, "Total requests"))
        choose(page, "Reporting period", "Last 7 days")
        week = int(kpi(page, "Total requests"))
        choose(page, "Reporting period", "Last 30 days")
        month = int(kpi(page, "Total requests"))
        assert week <= before <= month, (week, before, month)
        choose(page, "Aggregation", "Weekly")
        expect(page.get_by_text("Requests raised and resolutions recorded").first).to_be_visible()
        return f"7d={week} 14d={before} 30d={month}"
    check("period filter changes totals consistently", filters)

    def team_filter():
        team = page.locator("table.ins-t").filter(has_text="Workload").first.locator("tbody tr td").first.inner_text().split("\n")[0]
        team = team.replace("(escalation chain)", "").strip()
        choose(page, "Team (first routed to)", team)
        total = int(kpi(page, "Total requests"))
        row = page.locator("table.ins-t").filter(has_text="Workload").first.locator("tbody tr").filter(has_text=team).first
        raised = int(row.locator("td").nth(1).inner_text().split()[0])
        assert total == raised, (total, raised)
        choose(page, "Team (first routed to)", "All teams")
        return f"{team}: {total}"
    check("team filter agrees with the department table", team_filter)

    def explore():
        page.get_by_role("button", name="Escalations", exact=True).click()
        settle(page)
        expect(page.get_by_text("Counts by team and category only").first).to_be_visible()
    check("drill-down shows aggregated breakdowns", explore)
    page.screenshot(path=str(SHOTS / "3-filtered-30d-weekly.png"), full_page=True)

    def mobile():
        page.set_viewport_size({"width": 430, "height": 900})
        settle(page)
        over = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
        page.screenshot(path=str(SHOTS / "4-mobile-430.png"), full_page=True)
        assert over <= 4, f"horizontal overflow {over}px"
        return f"overflow {over}px"
    check("430 px layout has no page overflow", mobile)
    check("no browser errors", lambda: (_ for _ in ()).throw(AssertionError(errors)) if errors else "none")

    ctx2 = browser.new_context(viewport={"width": 1400, "height": 900})
    page2 = ctx2.new_page()
    open_insights(page2, COORD)

    def denied():
        expect(page2.get_by_text("Insights need the supervisor or auditor role.")).to_be_visible(timeout=60000)
        assert page2.locator(".ins-kpi").count() == 0
    check("a coordinator sees no figures", denied)
    browser.close()

failed = 0
for name, ok, detail in results:
    failed += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
print(f"{len(results) - failed}/{len(results)} passed")
sys.exit(1 if failed else 0)
