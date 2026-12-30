r"""The hospital website, its chat and the staff dashboard in a real browser (ADR-024). Playwright is not a dependency of the project (py -3.10 has it).

    .venv\Scripts\python scripts\hospital_demo.py --home <scratch dir outside the repo> --fresh --at 10:05 --port 8811 --code-file <scratch>\codes.jsonl
    py -3.10 tests\browser\hospital_demo_smoke.py http://localhost:8811 <scratch>\codes.jsonl <screenshot dir> [journey chat desk roles tenants layout buttons buttons2 buttons3 buttons4]

Use a --fresh database per run. The buttons parts press EVERY visible button and link of every page and fail for one that does nothing.
"""
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

URL, CODES, SHOTS = sys.argv[1].rstrip("/"), Path(sys.argv[2]), Path(sys.argv[3])
PARTS = sys.argv[4:] or ["journey", "chat", "desk", "roles", "tenants", "layout", "buttons", "buttons2", "buttons3", "buttons4"]
MAA, SUN, NOTICE = "maa-ent-hospitals", "sunrise-ent-clinic", "SYNTHETIC DEMO DATA — NOT REAL PATIENT RECORDS"
KEPT = CODES.with_name(f"tokens-{'-'.join(PARTS)}.json")      # one-time codes are limited per hour, so a session is used again
SIZES = {"desktop": (1600, 900), "laptop": (1366, 768), "tablet": (820, 1180), "mobile": (390, 844)}
SHOTS.mkdir(parents=True, exist_ok=True)
results, problems = [], []


def check(name, ok=True):
    results.append((name, bool(ok)))
    print(("  ok    " if ok else "  FAIL  ") + name, flush=True)


def api(method, path, token=None, body=None):
    r = urllib.request.Request(URL.replace("localhost", "127.0.0.1") + "/api/v1" + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                               headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(r, timeout=20) as f:
            return f.status, json.loads(f.read() or "null")
    except urllib.error.HTTPError as e:
        return e.code, None


def code(who):
    for _ in range(40):
        rows = [json.loads(x) for x in CODES.read_text(encoding="utf-8").splitlines() if x.strip()] if CODES.exists() else []
        found = [x["code"] for x in rows if who in json.dumps(x)]
        if found:
            return found[-1]
        time.sleep(0.1)
    raise SystemExit(f"no code for {who}")


PASSWORD = re.search(r"Password for all of them: `([^`]+)`", (Path(__file__).resolve().parents[2] / "DEMO_RUNBOOK.md").read_text(encoding="utf-8")).group(1)


def token(who, hospital=MAA):
    """A session made through the API: staff with their password, patients with a real one-time code. Kept for the next part."""
    kept, key, staff = json.loads(KEPT.read_text()) if KEPT.exists() else {}, f"{who} {hospital}", not who.startswith("+")
    me = "/me" if staff else f"/h/{hospital}/patient/me"
    if key in kept and api("GET", me, kept[key])[0] == 200:
        return kept[key]
    base = f"/h/{hospital}/patient/auth"
    for _ in range(14):                                   # another part may have signed the same patient in a moment ago: one code a minute
        if staff:
            got = api("POST", "/auth/login", None, {"login": who, "password": PASSWORD})[1]
        else:
            got = api("POST", f"{base}/demo", None, {"who": who})[1]
        if got:
            break
        time.sleep(5)
    kept[key] = got["token"]
    if staff and not got["hospital_id"]:
        kept[key] = api("POST", "/me/hospital", got["token"], {"hospital_id": hospital})[1]["token"]
    KEPT.write_text(json.dumps(kept))
    return kept[key]


def keep(p, who, key, hospital=MAA):
    """The session of a sign-in done on the screen, for the next part."""
    kept = json.loads(KEPT.read_text()) if KEPT.exists() else {}
    kept[f"{who} {hospital}"] = p.evaluate("k => sessionStorage.getItem(k)", key)
    KEPT.write_text(json.dumps(kept))


pw_kind = os.environ.get("ASKNONE_BROWSER", "chromium")


class Browser:
    def __init__(self, pw, kind=pw_kind):
        self.pw, self.b = pw, getattr(pw, kind).launch()

    def page(self, path, size="desktop", key=None, value=None, cookie=None):
        if size == "desktop":                             # the same steps on another device
            size = os.environ.get("ASKNONE_STAFF_SIZE" if path.startswith("/staff") else "ASKNONE_PATIENT_SIZE", size)
        w, h = SIZES[size]
        c = self.b.new_context(viewport={"width": w, "height": h}, accept_downloads=True, has_touch=size in ("mobile", "tablet"))
        if cookie:
            c.add_cookies([{"name": f"asknone_staff_{value}", "value": cookie, "domain": URL.split("//")[1].split(":")[0], "path": "/api/v1", "httpOnly": True, "sameSite": "Strict"}])
        p = c.new_page()
        p.set_default_timeout(8000)
        p.on("pageerror", lambda e: problems.append(f"{path}: {e}"))
        p.on("console", lambda m: problems.append(f"{path}: {m.text}") if m.type == "error" and "status of 4" not in m.text and not (pw_kind == "webkit" and "Refused to apply a stylesheet" in m.text) else None)   # WebKit: the style Playwright itself adds for a screenshot
        if key:
            p.add_init_script(f"if (location.protocol !== 'about:' && !sessionStorage.getItem('{key}.set')) {{ sessionStorage.setItem('{key}', '{value}'); sessionStorage.setItem('{key}.set', '1'); }}")
        p.goto(URL + path)
        return p

    def staff(self, who, at="", size="desktop", hospital=MAA):
        p = self.page(f"/staff{at and '#/' + at}", size, "asknone.staff.session", "0123456789abcdef", token(who, hospital))      # as after a sign-in: the page knows the number, the cookie has the token
        p.locator("main .title").first.wait_for()
        return p

    def family(self, phone=None, size="desktop", hospital=MAA):
        p = self.page(f"/h/{hospital}", size, *((f"asknone.patient.{hospital}", token(phone, hospital)) if phone else ()))
        p.locator(".site-head").wait_for()
        if p.locator(".chat").is_hidden():
            p.locator(".launcher").click()
        return p


def say(p, text):
    p.get_by_label("Your message").fill(text)
    p.get_by_role("button", name="Send", exact=True).click()


def toast(p, text):
    expect(p.locator(".toast", has_text=text).last).to_be_visible()


# ---------------------------------------------------------------------------------------------------------------- the 13 steps
def journey(b):
    phone, login = "+13125550101", "maa-reception"
    p = b.page(f"/h/{MAA}")                                # nothing prepared: both sign-ins are done on the screen
    expect(p.get_by_role("heading", name="Expert ENT Care for a Healthier You")).to_be_visible()
    check("1 patient opens the hospital website", p.locator(".notice").inner_text() == NOTICE)
    expect(p.locator(".status")).to_have_text("Online")
    if p.locator(".chat").is_hidden():                    # on a phone it would cover the page: one tap opens it
        p.locator(".launcher").click()
    expect(p.locator(".chat h2")).to_have_text("MAA ENT Hospitals")
    check("2 the chat is open, with the hospital's name and its live status")
    p.screenshot(path=SHOTS / "chat-start.png")
    say(p, "I want to book a follow-up for my sinus problem.")
    check("3 the patient asks to book")
    expect(p.locator(".step .person")).to_contain_text("UHID: ENT0345678")
    expect(p.locator(".step .person")).to_contain_text("Mrs. Kavitha R")
    expect(p.locator(".step .form")).to_contain_text("Sure! I can help you book a follow-up.")
    check("4 the patient card appears at once: no number, no code, one bubble", p.locator(".step input").count() == 0 and p.locator(".chat").get_by_text("confirm the patient details").count() == 1 and p.locator(".who").is_hidden())
    p.screenshot(path=SHOTS / "chat-patient.png")
    stored = [m["body"] for m in api("GET", f"/h/{MAA}/patient/conversations/" + p.evaluate("k => sessionStorage.getItem(k)", f"asknone.patient.{MAA}.chat") + "/messages",
                                     p.evaluate("k => sessionStorage.getItem(k)", f"asknone.patient.{MAA}"))[1]]
    asked = "I want to book a follow-up for my sinus problem."
    check("what was typed before the sign-in is on the record, and shown once", stored.count(asked) == 1 and p.locator(".line.mine", has_text=asked).count() == 1)
    p.get_by_role("button", name="Confirm & Proceed").click()
    p.get_by_role("button", name="Book an earlier visit").click()
    p.locator(".step .time").first.wait_for()
    p.get_by_role("button", name="Choose another doctor").click()
    p.get_by_role("button", name="show all doctors").click()
    expect(p.locator(".step .choice")).to_have_count(3)
    p.get_by_role("button", name="Back").click()
    p.locator(".step .choice", has_text="Nose & Sinus Care").click()
    p.locator(".step .choice", has_text="Dr. Arvind S").click()
    p.locator(".step .time").first.wait_for()
    chosen = p.locator(".step .time").nth(2).inner_text()
    p.locator(".step .time").nth(2).click()
    check("5 speciality, doctor, day and time chosen from real free slots")
    p.get_by_label("Reason for the visit").fill("Sinus follow-up")
    p.get_by_role("button", name="Confirm booking").click()
    p.locator(".step .visit").wait_for()
    ref = re.search(r"APT-[0-9A-F]{8}", p.locator(".step .visit").inner_text()).group()
    expect(p.locator(".said .line.assistant").last).to_contain_text(ref)
    check(f"6 confirmed, with a reference ({ref})")
    p.screenshot(path=SHOTS / "chat-booked.png")

    s = b.page("/staff")
    s.get_by_label("User ID").fill(login)
    s.get_by_label("Password").fill(PASSWORD)
    s.get_by_role("button", name="Sign in").click()
    s.locator("main .title").wait_for()
    check("7 staff member signs in", s.locator(".me").inner_text().startswith("Ravi Kumar"))
    s.get_by_role("combobox", name="Search patients").fill("ENT0345678")
    s.locator(".found a").first.click()
    check("8 finds the patient by UHID")
    expect(s.get_by_role("heading", name="Mrs. Kavitha R")).to_be_visible()
    expect(s.locator(".box.next")).to_contain_text(chosen)
    check("9 the overview shows the appointment booked in the chat")
    s.get_by_role("tab", name="Visit History").click()
    expect(s.locator(".tab")).to_contain_text(ref)
    check("10 the history shows it with the same reference and 14 earlier visits", s.locator(".tab table").nth(1).locator("tbody tr").count() == 14)
    s.get_by_role("button", name="Register Visit", exact=True).click()
    s.get_by_role("button", name="Register and give token").click()
    number = s.locator(".token b").inner_text()
    check(f"11 the visit is registered and gives a token ({number})", re.fullmatch(r"N-\d{3}", number))
    s.screenshot(path=SHOTS / "desk-token.png")
    s.emulate_media(media="print")
    check("printing the token prints the token and not the record behind it", s.locator(".token").is_visible() and NOTICE in s.locator(".token").inner_text() and s.locator("#app").is_hidden())
    s.emulate_media(media="screen")
    s.get_by_role("link", name="Open the queue").click()
    expect(s.locator("tr", has_text=number)).to_contain_text("Kavitha")
    s.goto(URL + "/staff#/appointments")
    expect(s.locator("tr", has_text=ref)).to_contain_text("Arrived")
    check("12 the queue and the appointment list are updated")
    p.get_by_role("button", name="Reschedule / Cancel").click()
    expect(p.locator(".step .visit").first).to_contain_text(ref)
    expect(p.locator(".step .visit").first).to_contain_text(f"Token {number}: waiting")
    check("13 the chat shows the stored status and token")
    p.screenshot(path=SHOTS / "chat-status.png")
    p.reload()
    expect(p.locator(".said")).to_contain_text(ref)
    check("the conversation is still there after a reload")
    s.reload()
    s.goto(URL + "/staff#/queue")
    row = s.locator("tr", has_text=number)
    row.get_by_role("button", name="Call").click()
    expect(row).to_contain_text("Called")
    p.get_by_role("button", name="Reschedule / Cancel").click()
    expect(p.locator(".step .visit").first).to_contain_text("please go in now")
    check("calling the token at the desk changes what the patient sees")
    row.get_by_role("button", name="Start").click()
    expect(row).to_contain_text("In consultation")
    row.get_by_role("button", name="Finish").click()
    expect(row).to_contain_text("Done")
    check("the visit is finished from the queue")
    keep(p, phone, f"asknone.patient.{MAA}")


def codes(b):
    """Not among the default parts: needs the demo started with --patient-codes."""
    p = b.page(f"/h/{MAA}")
    p.get_by_role("button", name="Book an Appointment").click()
    p.get_by_label("Registered mobile number or UHID").fill("ENT0345678")
    p.get_by_role("button", name="Send code").click()
    p.get_by_label("6-digit code").fill("000000")
    p.get_by_role("button", name="Verify").click()
    expect(p.locator(".step .error")).to_be_visible()
    p.get_by_label("6-digit code").fill(code("+13125550101"))
    p.get_by_role("button", name="Verify").click()
    expect(p.locator(".step .person")).to_contain_text("UHID: ENT0345678")
    check("with --patient-codes: identified by one-time code, and the way without one is refused", api("POST", f"/h/{MAA}/patient/auth/demo", None, {"who": ""})[0] == 401)


# ---------------------------------------------------------------------------------------------------------------- the chat
def chat(b):
    p = b.family()
    for name, want in (("Doctor Availability", "Dr. Nandhini Raj"), ("Ask a Question (FAQs)", "Choose a question")):
        p.get_by_role("button", name=name).click()
        expect(p.locator(".step")).to_contain_text(want)
    check("without signing in: availability and questions")
    p.locator(".step .choice", has_text="outpatient (OPD) timings").click()
    expect(p.locator(".said .line").last).to_contain_text("9:00 AM to 1:00 PM")
    say(p, "Do you offer laser surgery for cats?")
    expect(p.locator(".said .line").last).to_contain_text("don't have an approved answer")
    check("an approved answer is given; an unknown question is not answered with a guess")
    say(p, "I can't breathe")
    expect(p.locator(".said .line").last).to_contain_text(re.compile("emergency", re.I))
    check("a danger sign gets the emergency instruction at once", p.locator(".step .form").count() == 0)
    say(p, "Can I stop the nasal spray?")
    expect(p.locator(".said .line").last).to_contain_text("can't advise")
    check("no medical advice")

    p = b.page(f"/h/{MAA}")                                # the big button of the page, signed out
    p.get_by_role("button", name="Book Appointment").click()
    p.get_by_role("button", name="Change").click()
    p.get_by_label("Registered mobile number or UHID").fill("ENT9999999")
    p.get_by_role("button", name="Continue").click()
    expect(p.locator(".step .error")).to_contain_text("No patient is registered")
    p.get_by_label("Registered mobile number or UHID").fill("+1 312 555 0105")
    p.get_by_role("button", name="Continue").click()
    expect(p.locator(".step .person")).not_to_contain_text("Kavitha")
    check("Change takes another patient; an unknown UHID is refused", p.locator(".step .person").count() == 1)
    p.get_by_role("button", name="Confirm & Proceed").click()
    check("booking from the page: the request is shown once after the sign-in", p.locator(".line.mine", has_text="I want to book an appointment").count() == 1)
    p.locator(".step .choice", has_text="Ear Care").click()
    p.locator(".step .choice", has_text="Dr. Nandhini Raj").click()
    p.locator(".step .time").first.click()
    p.get_by_label("Reason for the visit").fill("I can't breathe")
    p.get_by_role("button", name="Confirm booking").click()
    expect(p.locator(".said .line").last).to_contain_text(re.compile("emergency", re.I))
    check("a danger sign typed as the reason gets the emergency instruction and no slot", p.locator(".step .visit").count() == 0)

    p = b.family("+13125550120")
    expect(p.locator(".who")).to_contain_text("Aravind Krishnan")
    p.get_by_role("button", name="Book an Appointment").click()
    p.get_by_role("button", name="Confirm & Proceed").click()
    p.locator(".step .choice", has_text="Ear Care").click()
    p.locator(".step .choice", has_text="Dr. Nandhini Raj").click()
    p.locator(".step .day").nth(2).click()
    p.locator(".step .time").first.click()
    p.get_by_role("button", name="Confirm booking").click()
    first = re.search(r"APT-\w{8}", p.locator(".step .visit").inner_text()).group()
    p.get_by_role("button", name="Reschedule / Cancel").click()
    expect(p.locator(".step .visit").first).to_be_visible()
    card = p.locator(".step .visit", has_text=first)
    card.get_by_role("button", name="Reschedule").click()
    p.locator(".step .day").nth(3).click()
    p.locator(".step .time").nth(1).click()
    p.get_by_role("button", name="Confirm new time").click()
    expect(p.locator(".said .line.assistant").last).to_contain_text("has moved to")
    second = re.search(r"reference is (APT-\w{8})", p.locator(".said .line.assistant").last.inner_text()).group(1)
    check("book, then move: a new reference", first != second)
    p.get_by_role("button", name="Reschedule / Cancel").click()
    p.locator(".step .visit", has_text=second).get_by_role("button", name="Cancel").click()
    p.get_by_role("button", name="Keep it").click()
    p.locator(".step .visit", has_text=second).get_by_role("button", name="Cancel").click()
    p.get_by_role("button", name="Yes, cancel it").click()
    expect(p.locator(".said .line.assistant").last).to_contain_text("is cancelled")
    p.get_by_role("button", name="Reschedule / Cancel").click()
    expect(p.locator(".step .visit", has_text=second)).to_contain_text("Cancelled")
    check("cancel after a confirmation, and the list shows it")

    p = b.family("+13125550102")
    p.get_by_role("button", name="Check Reports").click()
    with p.expect_download() as d:
        p.locator(".step .visit", has_text="Pure Tone Audiometry").get_by_role("button", name="Open").click()
    check("a released report opens as a PDF", Path(d.value.path()).read_bytes().startswith(b"%PDF-"))
    p.get_by_role("button", name="Follow-up Care").click()
    p.get_by_role("button", name="Confirm & Proceed").click()
    p.get_by_role("button", name="Request this follow-up").click()
    expect(p.locator(".said .line.assistant").last).to_contain_text("a request, not a booking")
    check("a follow-up beyond the calendar is a request to a team")
    p.get_by_role("button", name="Minimise chat").click()
    expect(p.locator(".chat")).to_be_hidden()
    p.locator(".launcher").click()
    expect(p.locator(".said")).to_contain_text("a request, not a booking")
    check("minimise and open again")

    # a person takes over, live in both windows
    p = b.family("+13125550111")
    say(p, "I'd like to talk to a person")
    expect(p.locator(".said .line.assistant").last).to_be_visible()
    s = b.staff("maa-coordinator", "requests")
    s.locator("tr", has_text="Karthik").get_by_role("link", name="Open").click()
    s.get_by_role("button", name="Accept").click()
    s.get_by_label("Your reply").fill("Hello, this is Anitha. How can I help?")
    s.get_by_role("button", name="Send reply").click()
    toast(s, "Sent to the family")
    s.get_by_label("Your reply").fill("a reply that is not finished")
    s.locator(".rule").click()                            # the focus leaves the box
    expect(p.locator(".line.human").last).to_contain_text("this is Anitha", timeout=12000)
    check("a staff reply arrives in the family's chat by itself")
    say(p, "Thank you, please move my visit")
    expect(s.locator(".talk-log")).to_contain_text("please move my visit", timeout=20000)
    check("the family's answer arrives at the desk, and the assistant stays silent", "please move" in p.locator(".said .line").last.inner_text())
    check("a half-written reply survives the live update", s.get_by_label("Your reply").input_value() == "a reply that is not finished")
    s.get_by_role("button", name="Return to assistant").click()
    s.get_by_role("button", name="Return", exact=True).click()
    toast(s, "still open")
    s.get_by_role("button", name="Accept").click()
    toast(s, "You own this request")
    s.get_by_role("button", name="Resolve").click()
    s.locator("dialog").get_by_role("button", name="Resolve").click()
    toast(s, "asked to confirm")
    check("the request is resolved and the family is asked to confirm")
    p.get_by_role("button", name="Close chat and sign out").click()
    toast(p, "You are signed out")
    p.locator(".launcher").click()
    check("closing the chat signs the patient out", p.locator(".who").is_hidden() and "Anitha" not in p.locator(".said").inner_text())


# ---------------------------------------------------------------------------------------------------------------- the desk
def desk(b):
    s = b.staff("maa-reception", "registration")
    s.get_by_label("Full name").fill("Vimala Kannan")
    s.get_by_label("Date of birth").fill("1990-01-02")
    s.get_by_label("Mobile number").fill("+447700900123")
    s.get_by_role("button", name="Register patient").click()
    expect(s.locator("form .error")).to_contain_text("fictional number")
    check("a real-looking number is refused")
    s.get_by_label("Mobile number").fill("+1 312 555 0170")
    s.get_by_role("button", name="Register patient").click()
    expect(s.get_by_role("heading", name="Vimala Kannan")).to_be_visible()
    check("a patient is registered and the overview opens", re.search(r"UHID: ENT\d{7}", s.locator(".facts").inner_text()))
    s.get_by_role("button", name="Book Appointment").click()
    d = s.locator("dialog")
    d.get_by_role("button", name="Confirm booking").click()
    expect(d.locator(".error")).to_contain_text("choose a time")
    d.get_by_label("Doctor").select_option(label="Dr. Farooq Basha (demo), Consultant, Throat and Voice")
    d.locator(".day:not([disabled])").nth(1).click()
    d.locator(".time").nth(3).click()
    s.screenshot(path=SHOTS / "desk-book.png")
    d.get_by_role("button", name="Confirm booking").click()
    toast(s, "Booked:")
    s.get_by_role("tab", name="Visit History").click()
    s.get_by_role("button", name="Reschedule").click()
    s.locator("dialog .day:not([disabled])").nth(2).click()
    s.locator("dialog .time").nth(1).click()
    s.get_by_role("button", name="Confirm new time").click()
    toast(s, "Moved to")
    expect(s.locator(".tab table").first).to_contain_text("Moved")
    s.get_by_role("button", name="Cancel", exact=True).click()
    s.get_by_label("Reason").fill("Asked by phone")
    s.get_by_role("button", name="Cancel appointment").click()
    toast(s, "is cancelled")
    expect(s.locator(".tab table").first).to_contain_text("Asked by phone")
    check("book, move and cancel at the desk, with the history kept")
    s.get_by_role("button", name="Register Visit", exact=True).click()
    with s.expect_response(lambda r: r.request.method == "GET" and "/desk/patients/" in r.url):      # the page behind the token is drawn again and would close a menu opened before that
        s.get_by_role("button", name="Register and give token").click()
    expect(s.locator(".token b")).to_have_text(re.compile(r"[NET]-\d{3}"))
    s.wait_for_timeout(400)
    s.keyboard.press("Escape")
    s.get_by_role("button", name="More actions").click()
    s.get_by_role("button", name="Raise a request").click()
    s.get_by_label("What is needed?").fill("Please explain the consultation fee")
    s.get_by_role("button", name="Send request").click()
    toast(s, "is with Billing")
    check("a request goes to the billing team")
    s.goto(URL + "/staff#/requests")
    s.locator("tr", has_text="Patient complaint").get_by_role("link", name="Open").click()
    s.get_by_role("button", name="Give to another team").click()
    s.get_by_label("Team", exact=True).select_option("Duty manager")
    s.get_by_role("button", name="Give", exact=True).click()
    toast(s, "Given to Duty manager")
    check("a request is given to another team")
    s.goto(URL + "/staff#/patients/PT-1001")
    s.locator("h2", has_text="Kavitha").wait_for()
    s.get_by_role("tab", name="Prescriptions").click()
    expect(s.locator(".tab")).to_contain_text("care team only")
    check("reception sees that clinical details are restricted")

    s = b.staff("maa-doctor", "patients/PT-1001")
    expect(s.locator(".alerts")).to_contain_text("Chronic Rhinosinusitis (with Nasal Polyps)")
    for tab, want in (("Visit History", "Nasal Endoscopy"), ("Prescriptions", "Montelukast 10 mg"), ("Investigations", "Allergy panel"), ("Procedures", "Diagnostic Nasal Endoscopy"), ("Documents", "CT PNS Report")):
        s.get_by_role("tab", name=tab).click()
        expect(s.locator(".tab")).to_contain_text(want)
    check("the doctor opens every tab of the record")
    with s.expect_download() as d:
        s.locator("tr", has_text="CT PNS Report").get_by_role("button", name="Open").click()
    check("the report PDF opens", Path(d.value.path()).read_bytes().startswith(b"%PDF-"))
    s.locator("tr", has_text="Allergy Review Report").get_by_role("button", name="Release").click()
    s.get_by_role("button", name="Release to patient").click()
    toast(s, "can see the report now")
    p = b.family("+13125550101")
    p.get_by_role("button", name="Check Reports").click()
    expect(p.locator(".step")).to_contain_text("Allergy Review Report")
    check("a report released by the doctor is in the patient's chat")
    s.get_by_role("tab", name="Prescriptions").click()
    s.get_by_role("button", name="Record a prescription").click()
    s.get_by_label("Medicine and strength").fill("Saline nasal rinse")
    s.get_by_label("Instructions").fill("Once a day")
    s.get_by_role("button", name="Record", exact=True).click()
    row = s.locator("tr", has_text="Saline nasal rinse")
    expect(row).to_contain_text("Current")
    row.get_by_role("button", name="Stop").click()
    s.get_by_role("button", name="Stop prescription").click()
    expect(row).to_contain_text("Stopped")
    check("the doctor records and stops a prescription")

    s = b.staff("maa-billing", "billing")
    s.locator("tr", has_text="INV-1001-2").get_by_role("button", name="View").click()
    expect(s.locator("dialog")).to_contain_text("₹3,300")
    with s.expect_download():
        s.get_by_role("button", name="Download PDF").click()
    check("billing sees the bill and its PDF, and cannot ask its own team", s.get_by_role("button", name="Raise a question").count() == 0)


# ---------------------------------------------------------------------------------------------------------------- who sees what
def roles(b):
    want = {"reception": ["Patient Lookup", "Appointments", "Registration", "Queue & Token", "Requests", "Reports", "Intelligence", "Settings"], "doctor": ["Patient Lookup", "Appointments", "Queue & Token", "Requests", "Reports", "Intelligence", "Settings"],
            "nurse": ["Patient Lookup", "Appointments", "Queue & Token", "Requests", "Reports", "Intelligence", "Settings"], "billing": ["Patient Lookup", "Requests", "Billing", "Intelligence", "Settings"],
            "supervisor": ["Patient Lookup", "Appointments", "Queue & Token", "Requests", "Reports", "Intelligence", "Settings"], "admin": ["Reports", "Intelligence", "Settings"], "approver": ["Settings"]}
    for who, pages in want.items():
        s = b.staff(f"maa-{who}")
        check(f"{who}: {', '.join(pages)}", s.locator(".side nav a").all_inner_texts() == pages)
        if who in ("admin", "approver"):
            s.goto(URL + "/staff#/patients/PT-1001")
            expect(s.locator("main")).to_contain_text("not part of your role")
            check(f"{who}: the API refuses the patient too", api("GET", "/desk/patients/PT-1001", token(f"maa-{who}"))[0] == 403)
    s = b.staff("maa-ear-doctor", "patients/PT-1001")
    check("another doctor cannot open the patient", "Mrs. Kavitha" not in s.locator("main").inner_text() and s.locator(".state.bad").count() == 1)
    s = b.staff("maa-admin", "settings/employees")
    expect(s.locator("main")).to_contain_text("Ravi Kumar (demo)")
    s.get_by_role("tab", name="Audit log").click()
    expect(s.locator("main table")).to_be_visible()
    check("the administrator sees employees and the audit log")


    s.get_by_role("button", name="Your account").click()
    s.get_by_role("button", name="Sign out").click()
    s.get_by_label("User ID").wait_for()
    s.reload()
    s.get_by_label("User ID").wait_for()
    check("signing out ends the session, also after a reload")


def tenants(b):
    s = b.staff("sunrise-reception", "patients", hospital=SUN)
    expect(s.locator(".side-head")).to_contain_text("Sunrise ENT")
    check("the second hospital has its own look and three patients", s.locator("tbody tr").count() == 3)
    s.get_by_role("combobox", name="Search patients").fill("ENT0345678")
    expect(s.locator(".found")).to_contain_text("No patient found")
    check("a UHID of the first hospital is not found")
    s.screenshot(path=SHOTS / "sunrise.png")
    s.goto(URL + "/staff#/patients/PT-1001")
    expect(s.get_by_role("heading", name="Mr. Ganesan Pillai")).to_be_visible()
    check("the same internal id is another person there")
    p = b.family("+13125550101", hospital=SUN)
    expect(p.locator(".who")).to_contain_text("Ganesan Pillai")
    check("the same phone number is another patient there, on that hospital's website", "Kavitha" not in p.content())
    s = b.staff("relief-reception", "patients")
    expect(s.locator(".side-head")).to_contain_text("MAA ENT")
    s.get_by_role("button", name="Your account").click()
    s.get_by_role("button", name=re.compile("Switch to Sunrise")).click()
    expect(s.locator(".side-head")).to_contain_text("Sunrise ENT")
    expect(s.locator("tbody tr")).to_have_count(3)
    check("somebody with two memberships switches hospital", "Kavitha" not in s.content())


# ---------------------------------------------------------------------------------------------------------------- every button does something
WATCH = "() => { window.__n = 0; new MutationObserver((l) => { window.__n += l.length; }).observe(document, { subtree: true, childList: true, attributes: true, characterData: true }); }"
SKIP = re.compile(r"^(Sign out|Close chat and sign out|Print)")   # the parts journey, chat and roles press these


def press_all(p, where, home):
    """Presses each differently named visible control once, starting from a fresh page each time."""
    def fresh():
        p.evaluate("Object.keys(sessionStorage).filter(k => k.endsWith('.open')).forEach(k => sessionStorage.removeItem(k))")
        p.goto("about:blank")
        p.goto(URL + home)
        p.locator("main .title, .quicks").first.wait_for()
        p.wait_for_timeout(250)
    fresh()
    find = "button:visible, a[href]:visible, summary:visible"
    names = p.eval_on_selector_all("button, a[href], summary", "els => els.filter(e => e.checkVisibility()).map(e => [e.getAttribute('aria-label') || e.innerText.trim(), e.disabled || false])")
    done, dead = set(), []
    for i, (name, off) in enumerate(names):
        name = re.sub(r"\s+", " ", name)
        short = re.sub(r"[\d:]+|(Mr|Mrs|Ms|Baby|Master)\. .*", "#", name)
        if short in done or SKIP.match(name) or off:
            if not name:
                dead.append(f"unnamed control {i}")
            continue
        done.add(short)
        el, before = p.locator(find).nth(i), p.url
        if el.count() == 0:
            continue
        calls = []
        def seen(r, to=calls):
            to.append(r)
        p.on("request", seen)
        p.evaluate(WATCH)
        el.scroll_into_view_if_needed()
        scroll = p.evaluate("scrollY")
        try:
            el.click()
            p.wait_for_timeout(260)
        except Exception as e:
            raise RuntimeError(f"{where}: pressing {name!r}: {e}") from None
        if name != "Send reply" and p.locator(".toast.bad, .state.bad, .step .error").count():      # an empty reply is refused, as it should be
            dead.append(f"{name} (error: {p.locator('.toast.bad, .state.bad, .step .error').first.inner_text()[:80]})")
        same_place = home.endswith(p.url.split("/staff")[-1]) or "aria-current" in (el.evaluate("e => e.outerHTML") if el.count() else "")
        if not (calls or p.url != before or p.evaluate("window.__n") or p.evaluate("scrollY") != scroll or p.evaluate("document.activeElement.matches('input')") and name == "Send" or name in ("Home", "Search") or same_place):
            dead.append(name)
        p.remove_listener("request", seen)
        fresh()
    check(f"{where}: {len(done)} different controls pressed" + (f"; DEAD: {dead}" if dead else ""), not dead and done)


def buttons(b, pages={"supervisor": ["patients", "patients/PT-1008", "appointments", "queue"]}):
    for who, pages in pages.items():
        for page in pages:
            own = Browser(b.pw)                           # a browser per page: headless Chromium itself gave up after some hundred page loads
            press_all(own.staff(f"maa-{who}"), f"{who} {page}", f"/staff#/{page}")
            own.b.close()


def buttons2(b):
    buttons(b, {"doctor": ["patients/PT-1010/prescriptions", "reports"], "coordinator": ["registration", "billing"], "admin": ["settings/employees", "settings/hospital"]})


def buttons4(b):
    mine = next(r for r in api("GET", "/requests", token("maa-supervisor"))[1] if r["status"] == "PENDING")
    api("POST", f"/requests/{mine['id']}/accept", token("maa-supervisor"))
    buttons(b, {"supervisor": ["requests", f"requests/{mine['id']}", "reports", "settings"], "doctor": ["appointments", "queue"]})


def buttons3(b):
    p = b.family()
    press_all(p, "website and chat, signed out", f"/h/{MAA}")
    press_all(b.family("+13125550106"), "website and chat, signed in", f"/h/{MAA}")


# ---------------------------------------------------------------------------------------------------------------- sizes
def layout(b):
    for size in SIZES:
        for name, page in (("website", lambda: b.family("+13125550106", size)), ("overview-doctor", lambda: b.staff("maa-doctor", "patients/PT-1001", size)),
                           ("overview-reception", lambda: b.staff("maa-reception", "patients/PT-1001", size)), ("appointments", lambda: b.staff("maa-reception", "appointments", size)),
                           ("queue", lambda: b.staff("maa-reception", "queue", size)), ("billing", lambda: b.staff("maa-billing", "billing", size))):
            p = page()
            p.wait_for_timeout(300)
            wide, view = p.evaluate("[document.documentElement.scrollWidth, innerWidth]")
            at = p.locator(".notice").bounding_box()       # really on the screen, not behind the chat
            labelled = p.locator(".notice").inner_text() == NOTICE and p.evaluate("([x, y]) => document.elementFromPoint(x, y).className", [at["x"] + at["width"] / 2, at["y"] + at["height"] / 2]) == "notice"
            p.screenshot(path=SHOTS / f"{size}-{name}.png")
            if name == "website":
                p.locator(".round-button").first.click()
                p.screenshot(path=SHOTS / f"{size}-website-page.png")
                wide = max(wide, p.evaluate("document.documentElement.scrollWidth"))
            check(f"{size} {SIZES[size][0]}x{SIZES[size][1]} {name}: no sideways scrolling, demo label shown", wide <= view and labelled)
            p.context.close()
    s = b.staff("maa-reception", "patients", "mobile")
    s.get_by_role("button", name="Menu").click()
    s.locator(".side a", has_text="Queue & Token").click()
    expect(s.get_by_role("heading", name="Queue & Token")).to_be_visible()
    s.wait_for_timeout(300)
    check("mobile: the menu opens, navigates and closes", s.locator(".side").is_hidden())


with sync_playwright() as pw:
    browser = Browser(pw)
    for part in PARTS:
        print(part, flush=True)
        start = time.time()
        try:
            globals()[part](browser)
        except Exception as e:                            # the other parts still run
            check(f"{part} stopped: {str(e)[:700]}", False)
            for i, c in enumerate(browser.b.contexts[-2:]):
                try:
                    c.pages[-1].screenshot(path=SHOTS / f"stopped-{part}-{i}.png")
                except Exception:
                    pass
        for c in browser.b.contexts:
            c.close()
        print(f"  ({time.time() - start:.0f} s)")
check(f"no script error in the browser{': ' + str(problems[:5]) if problems else ''}", not problems)
bad = [n for n, ok in results if not ok]
print(f"\n{len(results) - len(bad)} of {len(results)} checks passed")
sys.exit(bool(bad))
