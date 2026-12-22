"""Real-browser regression for the FLOATING family chat (demo rehearsal, 16 Dec 2026): live updates must reach the landing-page
chat widget WITHOUT the family expanding it to full screen and without any family action. Chrome via Playwright.

    .venv\\Scripts\\python tests\\browser\\oidc_server.py --app all:8765 --app staff:8767 --workdir <W> --hospital <hospital-b-advanced | hospital-a-low-maturity>
    py -3.10 tests\\browser\\floating_chat_live_smoke.py http://localhost:8765 http://localhost:8767 <W> <screenshot dir>

For each width (1400 px desktop, 430 px phone) a different demo patient opens the floating chat and asks for a person; a supervisor
signs in through the localhost test identity provider and, in the staff window only, accepts, replies and resolves. The family window
must show "has joined", the reply and "Is this resolved?" by itself. Then a second request is left unaccepted and the supervisor runs
the REAL "Scheduler tick" panel twice (times typed in hospital time, IST): the family window must show the escalation notice by itself.
Nothing here edits the database (it is only read, to learn deadlines). Synthetic people only; screenshots go OUTSIDE the repository.
Exit code 0 = every check passed.
"""
import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_signin import oidc_sign_in, settle, sign_in  # noqa: E402

ALL, STAFF, WORK, OUT = sys.argv[1].rstrip("/"), sys.argv[2].rstrip("/"), Path(sys.argv[3]), Path(sys.argv[4])
OUT.mkdir(parents=True, exist_ok=True)
DB, OUTBOX = WORK / "app.db", WORK / "otp.jsonl"
IST = timezone(timedelta(hours=5, minutes=30))
LIVE = 20000                     # the poller runs every 3 s; allow for a slow page
RESULTS = []


def db(sql, args=()):
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=20)
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def check(name, fn):
    fn()
    RESULTS.append(name)
    print("PASS", name, flush=True)


def chat(page, text):
    mine = page.get_by_text(text, exact=True)
    before = mine.count()
    for _ in range(3):
        box = page.get_by_test_id("stChatInputTextArea")
        box.fill(text)
        box.press("Enter")
        settle(page)
        try:
            expect(mine).to_have_count(before + 1, timeout=15000)
            return
        except AssertionError:
            continue
    raise AssertionError(f"message not sent: {text!r}")


def latest_human(pid):
    rows = db("SELECT id, due_at, status FROM handoffs WHERE handoff_type='human_requested' AND patient_id=? "
              "ORDER BY created_at DESC, id DESC LIMIT 1", (pid,))
    return rows[0] if rows else None


def staff_console(page):
    page.get_by_text("Roster").first.click()
    settle(page)
    page.get_by_text("Staff console").first.click()
    settle(page)


def request_exp(page, hid):
    exp = page.get_by_test_id("stExpander").filter(has_text=hid).first
    if not exp.locator("details").first.evaluate("e => e.open"):
        exp.locator("summary").first.click()
        settle(page)
    return page.get_by_test_id("stExpander").filter(has_text=hid).first


def tick(page, when_utc):
    exp = page.get_by_test_id("stExpander").filter(has_text="Scheduler tick (demo clock)").first
    if not exp.locator("details").first.evaluate("e => e.open"):
        exp.locator("summary").first.click()
        settle(page)
    local = when_utc.astimezone(IST)
    exp = page.get_by_test_id("stExpander").filter(has_text="Scheduler tick (demo clock)").first
    exp.get_by_test_id("stDateInput").locator("input").first.fill(local.strftime("%Y/%m/%d"))
    exp.get_by_test_id("stDateInput").locator("input").first.press("Enter")
    settle(page)
    inp = exp.get_by_test_id("stTimeInput").locator("input").first
    inp.click()
    inp.fill(local.strftime("%H:%M"))
    page.wait_for_timeout(500)
    inp.press("Enter")
    settle(page)
    held = exp.get_by_test_id("stTimeInputTimeDisplay").first.inner_text()
    assert held == local.strftime("%H:%M"), f"time field holds {held}, wanted {local:%H:%M}"
    exp.get_by_role("button", name="Run scheduler tick").click()
    settle(page)
    exp = page.get_by_test_id("stExpander").filter(has_text="Scheduler tick (demo clock)").first
    expect(exp.get_by_text(re.compile("Scheduler tick run for")).first).to_be_visible(timeout=30000)
    return exp.inner_text()


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors = []

        def ctx(w, h):
            page = browser.new_context(viewport={"width": w, "height": h}).new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            return page

        directory = json.loads((WORK / "staff.json").read_text(encoding="utf-8"))["staff"]
        supervisor = next(s["staff_id"] for s in directory if "supervisor" in s["roles"])   # may act for any team (B: duty manager)
        sup = ctx(1400, 1000)
        oidc_sign_in(sup, STAFF, supervisor.lower(), "staff")

        for name, pid, (w, h) in (("Aditi Menon", "PT-1001", (1400, 1000)), ("Kabir Sethi", "PT-1002", (430, 950))):
            tag = f"{w}px"
            fam = ctx(w, h)
            sign_in(fam, ALL, OUTBOX, name)
            fam.locator(".st-key-widget_open_btn button").first.click()        # the FLOATING chat: never expanded
            settle(fam)

            def f1_staff_join_and_reply_arrive_by_themselves():
                chat(fam, "Can I talk to a human?")
                hid = latest_human(pid)[0]
                staff_console(sup)
                exp = request_exp(sup, hid)
                exp.get_by_role("button", name="Accept and take over").click()
                settle(sup)
                expect(fam.get_by_text(re.compile("has joined this chat")).last).to_be_visible(timeout=LIVE)
                reply = f"Duty manager here (synthetic): I am looking into this for you now ({tag})."
                exp = request_exp(sup, hid)
                exp.get_by_label("Reply to patient in the same conversation").fill(reply)
                exp.get_by_role("button", name="Send human reply").click()
                settle(sup)
                expect(fam.get_by_text(reply).first).to_be_visible(timeout=LIVE)
                fam.screenshot(path=str(OUT / f"floating_{tag}_1_reply.png"), full_page=True)
                exp = request_exp(sup, hid)
                exp.get_by_role("button", name="Resolve (patient is asked to confirm)").click()
                settle(sup)
                expect(fam.get_by_text(re.compile("marked your request as resolved")).last).to_be_visible(timeout=LIVE)
                fam.screenshot(path=str(OUT / f"floating_{tag}_2_resolve_question.png"), full_page=True)
                chat(fam, "yes")

            def f2_escalation_notice_arrives_by_itself():
                chat(fam, "I want to talk to a person about my request")
                hid, due, status = latest_human(pid)
                assert status == "PENDING", status
                due = datetime.fromisoformat(due)
                tick(sup, due + timedelta(minutes=15))                         # missed accept: to a colleague in the same team
                due2 = datetime.fromisoformat(db("SELECT due_at FROM handoffs WHERE id=?", (hid,))[0][0])
                report = tick(sup, due2 + timedelta(minutes=15))               # again: up the escalation chain
                assert hid in report and "No SMS, pager or phone alert is sent" in report and "['" not in report, report
                level = db("SELECT escalation_level FROM handoffs WHERE id=?", (hid,))[0][0]
                assert level >= 1, level
                expect(fam.get_by_text(re.compile("taking longer than it should")).last).to_be_visible(timeout=LIVE)
                fam.screenshot(path=str(OUT / f"floating_{tag}_3_escalation.png"), full_page=True)
                sup.screenshot(path=str(OUT / f"floating_{tag}_3_staff_after_ticks.png"), full_page=True)

            check(f"{tag}: staff join, reply and 'Is this resolved?' reach the floating chat by themselves",
                  f1_staff_join_and_reply_arrive_by_themselves)
            check(f"{tag}: the escalation notice from two scheduler-panel ticks reaches the floating chat by itself",
                  f2_escalation_notice_arrives_by_itself)
            assert fam.get_by_role("button", name="← Hospital website").count() == 0, "the family window went full screen"
            fam.context.close()
        assert not errors, errors
        browser.close()
    print(f"FLOATING CHAT LIVE-UPDATE CHECKS PASSED: {len(RESULTS)} checks; screenshots in {OUT.resolve()}")


if __name__ == "__main__":
    main()
