r"""Every workflow of the administration screens in a real browser, beside the 15 checks of admin_smoke.py (ADR-023).

    .venv\Scripts\python tests\browser\admin_server.py --workdir <scratch dir outside the repo>
    py -3.10 tests\browser\admin_workflows.py http://localhost:8510 <screenshot dir> [platform] [hospital]

The two parts use different accounts and may run at the same time. Each needs a server nobody used it on before. ASKNONE_ADMIN_SIZE=tablet|mobile runs
the same steps at 820x1180 or 390x844. A part stops at its first failure. Do not put a time limit around it that is shorter than the run: killing the
browser looks like "Target crashed".
"""
import os
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

expect.set_options(timeout=15000)
URL, SHOTS = sys.argv[1], Path(sys.argv[2])
SHOTS.mkdir(parents=True, exist_ok=True)
SIZE = os.environ.get("ASKNONE_ADMIN_SIZE", "desktop")
WIDTH, HEIGHT = {"desktop": (1400, 1000), "tablet": (820, 1180), "mobile": (390, 844)}[SIZE]
NAME_A, NAME_B = "Hospital A, low digital maturity", "Hospital B, advanced digital maturity"
passed, problems, started = [], [], time.time()


def check(name, ok=True):
    if not ok:
        raise AssertionError(name)
    passed.append(name)
    print(f"{time.time() - started:6.1f} ok   {name}", flush=True)


class Person:
    """One signed-in person in a browser of their own."""

    def __init__(self, browser, who, platform=False, start=True):
        self.who, self.platform = who, platform
        self.p = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, has_touch=SIZE != "desktop", accept_downloads=True).new_page()
        self.p.set_default_timeout(15000)
        self.p.on("pageerror", lambda e: problems.append(f"{who}: {e}"))
        self.p.on("console", lambda m: problems.append(f"{who}: {m.text}") if m.type == "error" else None)
        self.p.on("crash", lambda _: problems.append(f"{who}: the page crashed"))
        self.main, self.side = self.p.locator("[data-testid=stMain]"), self.p.locator("[data-testid=stSidebar]")
        if start:
            self.p.goto(URL)
            self.p.get_by_role("button", name="Sign in with your organisation account").click()
            self.enter()

    def enter(self):
        self.p.locator(f"#user-{self.who}").click()
        door = self.p.get_by_text("AskNone platform", exact=True)
        door.wait_for()
        if self.platform:
            door.click()
        self.p.get_by_role("button", name="Yes, continue").click()
        expect(self.p.get_by_text("Sign out", exact=True)).to_be_attached()
        self.settle()

    def again(self):
        self.p.get_by_role("button", name="Sign in again").click()
        self.enter()

    def menu(self, open_):
        if (self.side.get_attribute("aria-expanded") == "true") != open_:
            (self.p.locator("[data-testid=stExpandSidebarButton]") if open_ else self.p.locator("[data-testid=stSidebarCollapseButton] button")).click(force=not open_)
            expect(self.side).to_have_attribute("aria-expanded", str(open_).lower())

    def go(self, name):
        if SIZE == "mobile":
            self.menu(True)
        self.side.get_by_text(name, exact=True).click()
        if SIZE == "mobile":
            self.menu(False)
        self.settle()
        expect(self.main.get_by_role("heading", name=name).first).to_be_visible()
        expect(self.p.locator("[data-testid=stException]")).to_have_count(0)

    def settle(self):
        """Wait until Streamlit has finished the page: before that, parts of the previous page are still there. A click needs a moment to be noticed."""
        self.p.wait_for_timeout(120)
        expect(self.p.locator("[data-testid=stApp]")).to_have_attribute("data-test-script-state", "notRunning", timeout=30000)
        expect(self.p.locator("[data-stale=true]")).to_have_count(0)

    def pages(self, n=1):
        """The pages in the menu, once there are at least n."""
        if n:
            self.side.locator("label[data-baseweb=radio]").nth(n - 1).wait_for(state="attached")
        return self.side.locator("label[data-baseweb=radio]").all_inner_texts()

    def fill(self, label, value, nth=0):
        box = self.main.get_by_label(label, exact=True).nth(nth)
        box.fill(value)
        box.press("Tab")
        self.settle()

    def value(self, label):
        return self.main.get_by_label(label, exact=True).first.input_value()

    def press(self, name):
        self.main.get_by_role("button", name=name, exact=True).click()
        self.settle()

    def options(self, label, text):
        """The choices of a list that contain the text."""
        self.main.get_by_role("combobox", name=label).first.click()
        self.p.keyboard.press("Control+a")
        self.p.keyboard.type(text)
        self.p.wait_for_timeout(300)
        found = self.p.get_by_role("option").filter(has_text=text).all_inner_texts()
        self.p.keyboard.press("Escape")
        return found

    def pick(self, label, text, scope=None):
        """Choose from a list, in the page or in a form of it. One list of choices looks like the other to the browser: single and multiple."""
        (scope or self.main).get_by_role("combobox", name=label).first.click()
        self.p.keyboard.type(text)
        self.p.get_by_role("option").filter(has_text=text).first.click()
        self.settle()
        if self.p.get_by_role("option").count():          # a list of several choices stays open, over the page, until one taps beside it
            self.p.mouse.click(3, HEIGHT - 3)
        expect(self.p.get_by_role("option")).to_have_count(0)

    def tick(self, text):
        self.main.get_by_text(text).first.click()
        self.settle()

    def says(self, text):
        expect(self.p.locator("[data-testid=stAlert]").filter(has_text=text).first).to_be_visible()

    def form(self, button):
        return self.main.locator("[data-testid=stForm]").filter(has=self.p.get_by_role("button", name=button, exact=True)).first

    def over(self):
        """The page fits its window."""
        return self.p.evaluate("() => { const m = document.querySelector('[data-testid=stMain]'); return m.scrollWidth > m.clientWidth + 1; }")


def ended(person, why):
    """The next click of somebody whose access ended leads out, and neither a reload nor the old sign-in leads back."""
    if SIZE == "mobile":
        person.menu(True)
    person.side.locator("label[data-baseweb=radio]").last.click()
    person.says("Your session has ended")
    person.p.reload()
    expect(person.p.get_by_text("Where do you want to work?")).to_be_visible()
    person.settle()
    check(why, person.p.get_by_text("Sign out", exact=True).count() == 0 and person.p.get_by_role("button", name="Yes, continue").count() == 0)


def platform(browser):
    one, two, new = Person(browser, "root-one", True), Person(browser, "root-two", True), "Sunset Hospital (synthetic)"
    check("a platform administrator sees hospitals, usage, administrators and the audit, and no page with patients", one.pages(4) == ["Hospitals", "Usage", "Platform administrators", "Audit history"])
    one.tick("Create a hospital")
    one.fill("Short ID (small letters, digits, hyphens)", "Not Valid!")
    one.fill("Name", new)
    one.press("Create")
    one.p.locator("[data-testid=stAlert]").first.wait_for()
    check("a refused form says why and keeps what was typed", one.value("Name") == new and one.main.get_by_label("Name", exact=True).is_visible())
    one.fill("Short ID (small letters, digits, hyphens)", "sunset-hospital")
    one.press("Create")
    one.says("Hospital created")
    expect(one.main.get_by_label("Name", exact=True)).to_be_hidden()
    one.pick("Open a hospital", "sunset-hospital")
    expect(one.main.get_by_text("Administrator signed in")).to_be_visible()
    check("creates a hospital and opens its details; the form is folded and empty again", one.value("Name") == "")
    one.fill("Reason", "ready to start")
    one.press("Change status")
    one.says("needs an administrator who has signed in")
    check("a hospital without an administrator cannot be activated")

    for kind, who in (("first Hospital Super Admin", "spare-1"), ("first access approver", "spare-2")):
        f = one.main.locator("[data-testid=stForm]").filter(has_text=f"Invite the {kind}")
        for label, value in (("Login (work e-mail)", f"{who}@sunset.example"), ("Name", f"Person {who} (demo)"), ("Subject at the identity provider", f"sub-{who}")):
            box = f.get_by_label(label, exact=True)
            box.fill(value)
            box.press("Tab")
        f.get_by_role("button", name="Invite", exact=True).click()
        one.says("Invited. The invitation counts")
        person = Person(browser, who)
        expect(person.main.get_by_role("heading", name=new)).to_be_visible()
        if who == "spare-1":
            admin = person
        else:
            check("the access approver of the new hospital only approves", person.pages(2) == ["Overview", "Access requests"])
        one.go("Audit history")
        one.go("Hospitals")
        one.pick("Open a hospital", "sunset-hospital")
        expect(f).to_have_count(0)
    admin.go("Employees")
    check("the first administrator and approver sign in; the new hospital shows none of the others' employees",
          len(admin.options("Manage an employee", "ST-")) == 2 and not admin.options("Manage an employee", "ST-ADMIN"))

    one.fill("Reason", "ready to start")
    one.press("Change status")
    one.says("Status changed")
    expect(one.main.get_by_text("Suspend (everybody is signed out)")).to_be_visible()
    check("activates the hospital")
    one.tick("Suspend (everybody is signed out)")
    one.fill("Reason", "contract question")
    one.press("Change status")
    expect(one.main.get_by_text("Last status reason: contract question")).to_be_visible()
    ended(admin, "suspending signs the hospital's people out at once, and a reload brings nobody back")
    admin.again()
    check("while it is suspended nobody works there", admin.main.get_by_text("no active membership").is_visible())
    one.fill("Reason", "question answered")
    one.press("Change status")
    expect(one.main.get_by_text("Last status reason: question answered")).to_be_visible()
    admin.p.reload()
    admin.again()
    expect(admin.main.get_by_role("heading", name=new)).to_be_visible()
    check("activated again, its administrator is back")

    one.tick("Deactivate for good")
    one.fill("Reason", "for the wrong hospital")
    one.press("Change status")
    one.says("Confirm that this is for good")
    one.pick("Open a hospital", "hospital-a-low")
    expect(one.main.get_by_text("Last status reason: question answered")).to_have_count(0)
    check("a reason and a choice for one hospital are not offered for the next", one.value("Reason") == "" and not one.main.get_by_role("checkbox", name="I know that a deactivated").is_checked()
          and one.main.get_by_role("radio", name="Suspend (everybody is signed out)").is_checked())
    one.pick("Open a hospital", "sunset-hospital")
    expect(one.main.get_by_text("Last status reason: question answered")).to_be_visible()     # its form is there, not the one of the hospital before
    one.tick("Deactivate for good")
    one.fill("Reason", "end of the test")
    one.tick("I know that a deactivated hospital")
    one.press("Change status")
    expect(one.main.get_by_text("Last status reason: end of the test")).to_be_visible()
    check("deactivates for good after the confirmation; no way back is offered", one.main.get_by_role("button", name="Change status").count() == 0)

    one.go("Platform administrators")
    one.tick("Ask for a new platform administrator")
    for label, value in (("Login (work e-mail)", "spare-3@asknone.example"), ("Name", "Spare Three (demo)"), ("Subject at the identity provider", "sub-spare-3"), ("Reason (at least 10 characters)", "short")):
        one.fill(label, value)
    one.press("Send request")
    one.says("at least 10 characters")
    check("too short a reason is refused and nothing typed is lost", one.value("Name") == "Spare Three (demo)")
    one.fill("Reason (at least 10 characters)", "Joins the onboarding team")
    one.press("Send request")
    one.says("Another administrator decides")
    two.go("Platform administrators")
    two.press("Approve")
    two.says("write a note first")
    two.fill("Note (required)", "met them today")
    two.press("Approve")
    two.says("Decision recorded")
    three = Person(browser, "spare-3", True)
    check("one asks, another approves with a note, the new administrator signs in")
    one.go("Hospitals")
    one.go("Platform administrators")
    one.pick("Open an administrator", "spare-3@asknone.example")
    one.main.get_by_role("radio", name="Deactivate", exact=True).locator("xpath=ancestor::label").click()
    one.fill("Reason", "left the company")
    one.press("Do it")
    one.says("tick the box to confirm")
    one.tick("To deactivate: yes")
    one.press("Do it")
    one.says("Done: deactivate")
    ended(three, "a deactivated administrator is out at once, also after a reload")
    one.fill("Reason", "returns after leave")
    one.press("Do it")
    one.says("Done: ask for reactivation")
    two.go("Hospitals")
    two.go("Platform administrators")
    two.fill("Note (required)", "not yet")
    two.press("Reject")
    two.says("Decision recorded")
    check("coming back needs the second administrator, who may reject")

    one.go("Audit history")
    whole = one.main.get_by_text(" entries.").inner_text()
    one.pick("Only these events", "hospital.suspended")
    expect(one.main.get_by_text(" entries.")).to_contain_text("1 of ")
    one.fill("Search", "no such text anywhere")
    expect(one.main.get_by_text("Nothing to show.")).to_be_visible()
    check("the audit history filters by event and by text, and says when nothing matches", not whole.startswith("1 of "))
    one.p.reload()
    one.p.get_by_role("button", name="Sign in again").wait_for()
    check("after a reload the page says what happened, at the same door", one.p.get_by_role("radio", name="AskNone platform").is_checked())
    one.again()
    check("one click and the provider lead back")


def hospital(browser):
    admin, approver = Person(browser, "admin-a"), Person(browser, "approver-a")
    if SIZE != "desktop":
        check("every page fits the window", not any((admin.go(n), admin.over())[1] for n in ("Overview", "Employees", "Access requests", "Departments", "Roles", "Audit history", "Intelligence")))
    admin.go("Departments")
    admin.fill("New department", "Audiology (demo)")
    admin.press("Add department")
    admin.says("Department added")
    admin.pick("Department", "Audiology (demo)", admin.form("Add ward"))
    admin.fill("New ward", "Hearing lab")
    admin.press("Add ward")
    admin.says("Ward added")
    admin.pick("Change a department, ward or site", "Audiology (demo)")
    admin.fill("Name", "Front office")
    admin.press("Save")
    admin.says("already used")
    check("adds a department and a ward; a name in use is refused in words")
    admin.fill("Name", "Audiology and balance (demo)")
    admin.press("Save")
    admin.says("Saved.")
    admin.pick("Change a department, ward or site", "Hearing lab")
    expect(admin.form("Save").get_by_label("Name", exact=True)).to_have_value("Hearing lab")
    admin.form("Save").locator("[data-testid=stCheckbox] label").click()
    admin.press("Save")
    expect(admin.main.get_by_role("combobox", name="Change a department, ward or site")).to_have_attribute("aria-label", re.compile("Hearing lab .* closed"))
    admin.p.reload()
    admin.again()
    admin.go("Departments")
    check("a renamed department and a closed ward are still so after a new sign-in", bool(admin.options("Change a department, ward or site", "Audiology and balance (demo) / Hearing lab (ward) · closed")))

    admin.go("Roles")
    admin.tick("Create a role")
    admin.fill("Name", "Night desk (demo)")
    admin.fill("Description", "Looks after the roster")
    admin.form("Create role").get_by_text("rostered shift").first.click()
    admin.form("Create role").locator("[data-testid=stCheckbox]").nth(1).locator("label").click()
    admin.press("Create role")
    admin.says("Role created")
    admin.tick("Compare all roles")
    expect(admin.main.locator("[data-testid=stExpander]").filter(has_text="Compare all roles").locator("canvas").first).to_be_visible()
    admin.pick("Change a role", "Night desk (demo)")
    f = admin.form("Save role")
    expect(f.get_by_label("Name", exact=True)).to_have_value("Night desk (demo)")
    was = [i for i in range(36) if f.get_by_role("checkbox").nth(i).is_checked()]
    f.locator("[data-testid=stCheckbox]").nth(4).locator("label").click()
    f.get_by_label("Description", exact=True).fill("Roster and more")
    f.get_by_role("button", name="Save role").click()
    admin.says("Role saved")
    admin.p.reload()
    admin.again()
    admin.go("Roles")
    admin.pick("Change a role", "Night desk (demo)")
    expect(admin.form("Save role").get_by_label("Description", exact=True)).to_have_value("Roster and more")
    now = [i for i in range(36) if admin.form("Save role").get_by_role("checkbox").nth(i).is_checked()]
    check("creates a role, compares all, changes one permission; it is still so after a new sign-in" + ("" if set(now) ^ set(was) == {4} else f" {was} {now}"), set(now) ^ set(was) == {4})
    remove = admin.main.get_by_role("button", name="Delete this role")
    expect(remove).to_be_disabled()
    admin.tick("Yes, delete the role")
    expect(remove).to_be_enabled()
    remove.click()
    admin.says("Role deleted")
    check("a role is deleted only after a confirmation", not admin.options("Change a role", "Night desk (demo)"))
    admin.pick("Change a role", "Hospital Super Admin")
    admin.says("somebody else has to change it")
    check("nobody edits their own role")

    admin.go("Employees")
    admin.tick("Invite an employee")
    admin.fill("Name", "Dr Asha Test (demo)")
    admin.press("Send invitation")
    admin.p.locator("[data-testid=stAlert]").first.wait_for()
    check("an invitation without a login is refused and keeps the name", admin.value("Name") == "Dr Asha Test (demo)")
    for label, value in (("Login (work e-mail)", "asha@x.example"), ("Subject at the identity provider", "sub-spare-4")):
        admin.fill(label, value)
    admin.pick("Roles", "Doctor", admin.form("Send invitation"))
    admin.press("Send invitation")
    admin.says("which stays off")
    expect(admin.main.get_by_label("Login (work e-mail)", exact=True)).to_be_hidden()
    check("invites a doctor; the form is folded and empty again", admin.value("Login (work e-mail)") == "")
    doctor = Person(browser, "spare-4")
    check("the doctor signs in and may do nothing yet", doctor.main.get_by_text("no administration").is_visible())

    def open_(name="asha", heading="Dr Asha Test"):
        admin.pick("Manage an employee", name)
        expect(admin.main.get_by_text("What works now:")).to_be_visible()
        expect(admin.main.locator("strong").filter(has_text=heading)).to_be_visible()
    admin.go("Roles")
    admin.go("Employees")
    open_("Dr Asha")
    admin.pick("Departments and wards", "Audiology and balance (demo)", admin.form("Save departments and wards"))
    admin.press("Save departments and wards")
    admin.says("request approval with a reason")
    ask = "Why does this person need patient access? (at least 10 characters)"
    admin.fill(ask, "soon")
    admin.press("Request approval")
    admin.says("at least 10 characters")
    check("gives a department; a request without a real reason is refused and keeps the text", admin.value(ask) == "soon")

    def decide(word, note):
        approver.go("Overview")
        approver.go("Access requests")
        expect(approver.main.get_by_text("Dr Asha Test (demo)").first).to_be_visible()
        approver.fill("Note (required)", note)
        approver.press(word)
        approver.says("Decision recorded")

    def request():
        admin.go("Overview")
        admin.go("Employees")
        open_("Dr Asha")
        admin.fill(ask, "New ear doctor, starts Monday")
        admin.press("Request approval")
        admin.says("An access approver decides")
    request()
    decide("Reject", "ask the head of department first")
    request()
    admin.go("Access requests")
    check("who asked is offered no approval", admin.main.get_by_role("button", name="Approve").count() == 0)
    admin.fill("Note (required)", "asked too early")
    admin.press("Withdraw")
    admin.says("Decision recorded")
    request()
    decide("Approve", "checked with the head of department")
    admin.go("Overview")
    admin.go("Employees")
    open_("Dr Asha")
    check("rejected, withdrawn, then approved: the doctor's patient permissions work", admin.main.get_by_text("clinical.view").count() > 0)
    admin.fill("Reason", "for the wrong person")
    admin.main.get_by_role("radio", name="Deactivate the employee").locator("xpath=ancestor::label").click()
    open_("ST-A01", "Tanvi Yadav")
    check("a reason and a choice for one employee are not offered for the next", admin.value("Reason") == "" and admin.main.get_by_role("radio", name="End all patient access").is_checked())
    open_("Dr Asha")
    admin.fill("Reason", "changes the ward")
    admin.press("Do it now")
    admin.says("Done: end all patient access")
    check("revoked: nothing about patients works any more", admin.main.get_by_text("clinical.view").count() == 0)
    admin.main.get_by_role("radio", name="Deactivate the employee").locator("xpath=ancestor::label").click()
    admin.fill("Reason", "left the hospital")
    admin.press("Do it now")
    admin.says("tick the box to confirm")
    admin.tick("To deactivate: yes")
    admin.press("Do it now")
    admin.says("Done: deactivate the employee")
    doctor.p.reload()
    doctor.again()
    check("deactivated after a confirmation: the doctor has no hospital left", doctor.main.get_by_text("no active membership").is_visible())
    admin.pick("Status", "Deactivated")
    expect(admin.main.get_by_role("button", name="Reactivate")).to_be_visible()
    only = admin.options("Manage an employee", "ST-")
    open_("Dr Asha")
    admin.press("Reactivate")
    admin.says("Reactivated")
    admin.pick("Status", "Invited")
    check("the status filter works, and a reactivated employee is invited again", len(only) == 1 and len(admin.options("Manage an employee", "Dr Asha")) == 1)
    admin.pick("Status", "All")
    admin.fill("Search by name, ID, login or role", "nobody has this name")
    expect(admin.main.get_by_text("Nothing to show.")).to_be_visible()
    check("a search without a result says so")
    admin.go("Audit history")
    admin.pick("Only these events", "staff.deactivated")
    expect(admin.main.get_by_text(" entries.")).to_contain_text("1 of ")
    admin.press("Prepare the export (CSV)")
    with admin.p.expect_download() as d:
        admin.main.get_by_text("Download audit.csv").click()
    text = Path(d.value.path()).read_text(encoding="utf-8")
    check("the audit history filters by event and exports a CSV of this hospital only", "staff.deactivated" in text and "access.approved" in text and "hospital-b" not in text)

    # one person, two hospitals
    other = Person(browser, "admin-b")
    other.go("Employees")
    other.tick("Invite an employee")
    for label, value in (("Login (work e-mail)", "approver@hospital-a-low-maturity.example"), ("Name", "Second Job (demo)"), ("Subject at the identity provider", "sub-approver-a")):
        other.fill(label, value)
    other.pick("Roles", "Hospital Super Admin", other.form("Send invitation"))
    other.press("Send invitation")
    other.says("Saved.")
    approver.p.reload()
    approver.again()
    expect(approver.main.get_by_text("Choose the hospital")).to_be_visible()
    check("with two memberships the person chooses, and sees nothing before", not approver.pages(0))

    def switch(name):
        if SIZE == "mobile":
            approver.menu(True)
        approver.pick("Hospital", name, approver.side)
        if SIZE == "mobile":
            approver.menu(False)
        expect(approver.main.get_by_role("heading", name=name)).to_be_visible()
    switch(NAME_B)
    expect(approver.side.locator("label[data-baseweb=radio]")).to_have_count(7)
    approver.go("Employees")
    check("at hospital B: its administrator, with its people and none of hospital A", bool(approver.options("Manage an employee", "ST-B01")) and not approver.options("Manage an employee", "ST-A01"))
    approver.fill("Search by name, ID, login or role", "typed at hospital B")
    switch(NAME_A)
    expect(approver.side.locator("label[data-baseweb=radio]")).to_have_count(2)
    check("at hospital A: the approver again, two pages, nothing of hospital B", approver.pages(2) == ["Overview", "Access requests"] and NAME_B not in approver.main.inner_text())
    switch(NAME_B)
    approver.go("Employees")
    check("nothing typed before the switch is left", approver.value("Search by name, ID, login or role") == "")
    other.go("Overview")
    other.go("Employees")
    other.pick("Manage an employee", "Second Job")
    other.main.get_by_role("radio", name="Deactivate the employee").locator("xpath=ancestor::label").click()
    other.fill("Reason", "second job ended")
    other.tick("To deactivate: yes")
    other.press("Do it now")
    other.says("Done: deactivate the employee")
    ended(approver, "ending one membership ends the session there at once, and a reload does not restore it")
    approver.again()
    expect(approver.main.get_by_role("heading", name=NAME_A)).to_be_visible()
    check("the other hospital still works, and the ended one is not offered", approver.side.get_by_role("combobox").count() == 0)


def main():
    parts = {"platform": platform, "hospital": hospital}
    wanted, failed = [x for x in sys.argv[3:] if x in parts] or list(parts), 0
    with sync_playwright() as pw:
        for name in wanted:
            browser = pw.chromium.launch()
            try:
                parts[name](browser)
            except Exception as exc:
                failed += 1
                print(f"{time.time() - started:6.1f} FAIL {name} stopped after '{passed[-1] if passed else 'nothing'}': {str(exc)[:900]}", flush=True)
                for i, c in enumerate(browser.contexts):
                    c.pages[0].screenshot(path=SHOTS / f"stopped-{name}-{SIZE}-{i}.png", full_page=True)
            browser.close()
    if problems:
        failed += 1
        print("FAIL script errors or crashes in the browser:", *sorted(set(problems))[:8], sep="\n  ")
    print(f"{len(passed)} checks passed, {failed} problem(s), {SIZE}")
    sys.exit(1 if failed else 0)


main()
