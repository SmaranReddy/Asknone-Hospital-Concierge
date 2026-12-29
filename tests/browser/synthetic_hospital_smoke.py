"""Real-browser journeys for a SYNTHETIC hospital (ADR-015) on simulation time (ADR-016): Chrome via Playwright, real rendered UI.

    .venv\\Scripts\\python tests\\browser\\oidc_server.py --app all:8765 --app staff:8767 --workdir <W> --hospital <H> [--sim-start <T>]
    py -3.10 tests\\browser\\synthetic_hospital_smoke.py <H> http://localhost:8765 http://localhost:8767 <W> <screenshot dir> <part>

<H> is hospital-a-low-maturity or hospital-b-advanced. Use a fresh <W> per part (each part starts its own simulation):
  main   (default start, 15 Dec 2026 10:00 IST): patient sign-in on simulation time; information from the hospital's own ports
         (billing, insurance); admission/insurance and discharge requests routed to the rostered on-duty person; OIDC staff
         sign-in; team scope (another team does not see it); accept, live reply, resolve, "no" reopens, "yes" closes; a missed
         accept moves within the team, then up the escalation chain (SLA breach shown); unavailable data; stale data; a hospital
         feed failure and recovery; unauthorised access (unlinked identity, signed-out staff surface, non-owner reply);
         cross-patient isolation.
  shift  (--sim-start 2026-12-15T14:57:00+05:30 for B, 2026-12-15T19:57:00+05:30 for A): a missed accept that crosses the ward
         shift change goes to the INCOMING shift's nurse, who signs in and accepts.
  night  (--sim-start 2026-12-15T23:25:00+05:30): an uncovered team (nobody rostered at night): no person is invented, the
         request waits in the team queue and is audited as unstaffed; danger signs still get the emergency instruction and an
         URGENT request to a team that is rostered at night.

Time moves only by the simulation clock; a missed accept is produced the way staff_oidc_smoke.py H moves a session deadline: the
request's due time is set into the past in the scratch database, and the next page render runs the SLA check. Feed failures are
made in the run's PRIVATE source copy (<W>/source.sqlite). Expected facts are read from that source (the test oracle), never
printed. Synthetic people and fabricated identities only. Screenshots go to <screenshot dir>: keep it OUTSIDE the repository
(screens show Synthea-derived synthetic data, which is not redistributed; DATASET_GOVERNANCE.md). Exit code 0 = every check passed.
"""
import json
import re
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo_signin import confirm_identity, oidc_sign_in, settle, sign_in, staff_console  # noqa: E402

HOSP = sys.argv[1]
ALL, STAFF = sys.argv[2].rstrip("/"), sys.argv[3].rstrip("/")
WORK = Path(sys.argv[4])
OUT = Path(sys.argv[5])
PART = sys.argv[6] if len(sys.argv) > 6 else "main"
OUT.mkdir(parents=True, exist_ok=True)
DB, SRC, OUTBOX = WORK / "app.db", WORK / "source.sqlite", WORK / "otp.jsonl"
SPEC = (WORK / "clock.txt").read_text(encoding="utf-8").strip()
ROOT = Path(__file__).resolve().parents[2]
MANIFEST = json.loads((ROOT / "config" / "hospitals" / HOSP / "manifest.json").read_text(encoding="utf-8"))
HOSPITAL_NAME = MANIFEST["hospital"]["name"] if isinstance(MANIFEST.get("hospital"), dict) else MANIFEST.get("hospital_name", "")
IS_B = HOSP == "hospital-b-advanced"
RESULTS = []

# Hospital-specific expectations come from the hospital's manifest and source, not from AskNone's replies.
TEAMS = {
    "hospital-b-advanced": {"discharge": "Discharge coordination", "human_1001": "TPA & pre-authorisation desk", "other": "ST-B11",
                            "chain_1": "Duty manager", "diag": "OPD nursing", "billing": "Billing", "ward": "Ward nursing",
                            "night_uncovered": "Patient relations", "urgent": "Rapid response team", "supervisor": "ST-B32"},
    "hospital-a-low-maturity": {"discharge": "Ward nursing station", "human_1001": "Insurance & billing desk", "other": "ST-A04",
                                "chain_1": "Medical superintendent", "diag": "OPD nursing", "billing": "Insurance & billing desk",
                                "ward": "Ward nursing station", "night_uncovered": "Front office", "urgent": "Casualty (emergency)",
                                "supervisor": "ST-A14"},
}[HOSP]


def db(sql, args=(), path=DB):
    con = sqlite3.connect(path, timeout=20)
    try:
        rows = con.execute(sql, args).fetchall()
        con.commit()
        return rows
    finally:
        con.close()


def sim_now() -> datetime:
    start, real = SPEC.split("@")
    return datetime.fromisoformat(start) + (datetime.now(timezone.utc) - datetime.fromisoformat(real))


def fact(pid, field):
    rows = db("SELECT value_json FROM ops_facts WHERE asknone_patient_id=? AND field=?", (pid, field), SRC)
    return json.loads(rows[0][0]) if rows else None


def inr(v):
    return f"₹{v:,}"


def check(name, fn):
    fn()
    RESULTS.append(name)
    print("PASS", name, flush=True)


def shot(page, name):
    page.screenshot(path=str(OUT / f"{HOSP}_{PART}_{name}.png"), full_page=True)


def chat(page, text):
    """Send a message and make sure it reached the thread (a live-update rerun can swallow a keystroke)."""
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


def wait_count(page, text, n, timeout=30000):
    expect(page.get_by_text(text)).to_have_count(n, timeout=timeout)


def open_chat(page):
    page.locator(".st-key-widget_open_btn button").first.click()
    settle(page)
    page.locator(".st-key-widget_expand button").first.click()
    settle(page)


def handoff_exp(page, text):
    return page.get_by_test_id("stExpander").filter(has_text=text).first


def open_exp(page, exp):
    if not exp.locator("details").first.evaluate("e => e.open"):
        exp.locator("summary").first.click()
        settle(page)


def latest(htype, pid):
    rows = db("""SELECT id, status, assigned_to, assigned_staff_id, assignment_basis, escalation_level, sla_breached, accepted_by_id
                 FROM handoffs WHERE handoff_type=? AND patient_id=? ORDER BY created_at DESC, id DESC LIMIT 1""", (htype, pid))
    keys = ("id", "status", "team", "staff", "basis", "level", "breached", "accepted_by")
    return dict(zip(keys, rows[0])) if rows else None


def events(hid):
    return [r[0] for r in db("SELECT event_type FROM audit_events WHERE handoff_id=? ORDER BY id", (hid,))]


def force_overdue(hid):
    """The missed-accept trigger: the due time is moved into the past (simulation time); the next render escalates."""
    past = (sim_now() - timedelta(minutes=1)).astimezone(timezone.utc).isoformat(timespec="seconds")
    db("UPDATE handoffs SET due_at=? WHERE id=?", (past, hid))


def reload_staff(page):
    """Re-render the staff console in the SAME session (a browser reload would end an OIDC staff session: one login, one
    session). Every render runs the SLA check."""
    page.get_by_text("Roster").first.click()
    settle(page)
    page.get_by_text("Staff console").first.click()
    settle(page)


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors = []

        def ctx():
            page = browser.new_context(viewport={"width": 1400, "height": 1000}).new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            return page

        def staff_as(staff_id):
            page = ctx()
            oidc_sign_in(page, STAFF, staff_id.lower(), "staff")
            return page

        def patient_as(name):
            page = ctx()
            sign_in(page, ALL, OUTBOX, name)
            open_chat(page)
            return page

        if PART == "main":
            run_main(ctx, staff_as, patient_as)
        elif PART == "shift":
            run_shift(staff_as, patient_as)
        elif PART == "night":
            run_night(staff_as, patient_as)
        else:
            sys.exit(f"unknown part {PART}")
        assert not errors, errors
        browser.close()
    print(f"SYNTHETIC HOSPITAL BROWSER CHECKS PASSED: {HOSP} {PART}, {len(RESULTS)} checks; screenshots in {OUT.resolve()}")


# ------------------------------------------------------------------------------------------------------------------ main
def run_main(ctx, staff_as, patient_as):
    st = {}

    def p1_patient_signs_in_on_simulation_time():
        page = patient_as("Aditi Menon")
        expect(page.get_by_text("SIMULATION TIME").first).to_be_visible(timeout=30000)
        expect(page.get_by_text(re.compile(r"15 Dec 2026")).first).to_be_visible()
        assert db("SELECT value FROM deployment_meta WHERE key='timeline'")[0][0] == "simulated"
        st["aditi"] = page
        shot(page, "P1_signed_in_simulation_banner")

    def p2_information_from_the_hospitals_own_ports():
        page = st["aditi"]
        confirm_identity(page, "Aditi Menon")
        chat(page, "what is the running bill so far?")
        expect(page.get_by_text(inr(fact("PT-1001", "estimate_inr"))).first).to_be_visible()     # from the synthetic billing feed
        shot(page, "P2_billing_from_feed")

    def p3_admission_and_insurance():
        page = st["aditi"]
        chat(page, "What is my insurance status?")
        if IS_B:                                         # B: the TPA desk export answers (synthetic_ops)
            expect(page.get_by_text(fact("PT-1001", "insurance_status")).first).to_be_visible()
            expect(page.get_by_text("can't confirm coverage").first).to_be_visible()
            assert latest("insurance_information_request", "PT-1001") is None
        else:                                            # A: a person at the desk answers (staff_entered): routed, never guessed
            expect(page.get_by_text("gives you your insurance status directly").first).to_be_visible()
            h = latest("insurance_information_request", "PT-1001")
            assert h and h["team"] == "Insurance & billing desk" and h["basis"] == "roster" and h["staff"], h
        shot(page, "P3_insurance")

    def p4_discharge_coordination_to_the_rostered_person():
        page = st["aditi"]
        chat(page, "When will I be discharged? Please arrange my discharge.")
        expect(page.get_by_text("I've passed your question to the team").first).to_be_visible()
        h = latest("discharge_coordination", "PT-1001")
        assert h and h["team"] == TEAMS["discharge"] and h["basis"] == "roster" and h["staff"], h
        assert h["status"] == "PENDING"
        assert db("SELECT owner_mode FROM conversations c JOIN handoffs h ON h.conversation_id=c.id WHERE h.id=?", (h["id"],))[0][0] == "AI"
        st["discharge"] = h
        shot(page, "P4_discharge_requested")

    def s1_another_team_does_not_see_it():
        page = staff_as(TEAMS["other"])
        expect(page.get_by_text("Hospital staff console").first).to_be_visible()
        assert not handoff_exp(page, "discharge coordination").count(), "another team sees the discharge request"
        shot(page, "S1_other_team_cannot_see")
        page.context.close()

    def s2_assigned_person_accepts_and_the_family_gets_live_updates():
        h = st["discharge"]
        page = staff_as(h["staff"])
        exp = handoff_exp(page, "discharge coordination")
        open_exp(page, exp)
        exp.get_by_role("button", name="Accept and take over").click()
        settle(page)
        exp = handoff_exp(page, "discharge coordination")
        open_exp(page, exp)
        expect(exp.get_by_text("AI is paused")).to_be_visible()
        # Ownership: a supervisor sees the accepted request and who owns it, but cannot reply, resolve or take it over.
        owner_name = next(x["display_name"] for x in json.loads((WORK / "staff.json").read_text(encoding="utf-8"))["staff"]
                          if x["staff_id"] == h["staff"])
        sup = staff_as(TEAMS["supervisor"])
        sexp = handoff_exp(sup, "discharge coordination")
        open_exp(sup, sexp)
        expect(sexp.get_by_text(owner_name).first).to_be_visible()
        for button in ("Send human reply", "Resolve (patient is asked to confirm)", "Accept and take over"):
            assert not sexp.get_by_role("button", name=button).count(), f"a non-owner sees {button!r}"
        shot(sup, "S2_supervisor_sees_owner_cannot_act")
        sup.context.close()
        reply = "Discharge desk here (synthetic): I have asked the ward to start your discharge checklist."
        exp.get_by_label("Reply to patient in the same conversation").fill(reply)
        exp.get_by_role("button", name="Send human reply").click()
        settle(page)
        expect(st["aditi"].get_by_text(reply).first).to_be_visible(timeout=30000)    # no patient action: live update
        assert latest("discharge_coordination", "PT-1001")["accepted_by"] == h["staff"]
        st["owner"] = page
        st["reply"] = reply
        shot(st["aditi"], "S2_patient_live_update")

    def s3_resolve_no_reopens_yes_closes():
        page, patient = st["owner"], st["aditi"]
        exp = handoff_exp(page, "discharge coordination")
        open_exp(page, exp)
        exp.get_by_role("button", name="Resolve (patient is asked to confirm)").click()
        settle(page)
        wait_count(patient, "marked your request as resolved", 1)
        chat(patient, "no")
        hid = st["discharge"]["id"]
        assert latest("discharge_coordination", "PT-1001")["status"] == "PENDING" and "handoff.reopened" in events(hid), events(hid)
        reload_staff(page)
        exp = handoff_exp(page, "discharge coordination")
        open_exp(page, exp)
        exp.get_by_role("button", name="Accept and take over").click()
        settle(page)
        exp = handoff_exp(page, "discharge coordination")
        open_exp(page, exp)
        exp.get_by_role("button", name="Resolve (patient is asked to confirm)").click()
        settle(page)
        wait_count(patient, "marked your request as resolved", 2)
        chat(patient, "yes")
        expect(patient.get_by_text("I've closed your request").first).to_be_visible()
        row = db("SELECT status, confirmed_at, reopened_count FROM handoffs WHERE id=?", (hid,))[0]
        assert row[0] == "RESOLVED" and row[1] and row[2] == 1, row
        shot(patient, "S3_loop_closed_after_reopen")
        page.context.close()

    def s4_missed_accept_moves_within_the_team_then_up_the_chain():
        patient = st["aditi"]
        chat(patient, "Can I talk to a human?")
        expect(patient.get_by_text("When someone accepts it").first).to_be_visible()
        h = latest("human_requested", "PT-1001")
        assert h["team"] == TEAMS["human_1001"] and h["basis"] == "roster", h
        first = h["staff"]
        force_overdue(h["id"])
        sup = staff_as(TEAMS["other"])                   # any staff render runs the SLA check
        h2 = latest("human_requested", "PT-1001")
        assert "handoff.reassigned_within_team" in events(h["id"]) and h2["staff"] != first and h2["breached"], (events(h["id"]), h2)
        force_overdue(h["id"])
        reload_staff(sup)
        h3 = latest("human_requested", "PT-1001")
        assert h3["level"] >= 1 and h3["team"] == TEAMS["chain_1"], h3
        sup.context.close()
        chain = staff_as(h3["staff"]) if h3["staff"] else None
        if chain:
            exp = handoff_exp(chain, "human requested")
            open_exp(chain, exp)
            expect(exp.get_by_text("SLA BREACHED").first).to_be_visible()
            shot(chain, "S4_escalated_to_chain")
            st["chain"] = chain
        st["escalated"] = h3

    def u1_unauthorised_access():
        page = ctx()                                     # signed-out staff surface: sign-in only, no patient data
        staff_console(page, STAFF, "staff")
        assert not page.get_by_text("Aditi Menon").count() and not page.get_by_text("Hospital staff console").count()
        page.get_by_role("button", name="Sign in with your hospital account").click()
        page.wait_for_url(re.compile(r".*/authorize.*"), timeout=60000)
        page.locator("#user-unmapped").click()
        page.wait_for_url(lambda u: "/authorize" not in u, timeout=60000)
        staff_console(page, STAFF, "staff")
        assert not page.get_by_role("button", name="Staff sign out").count(), "an unlinked identity got a session"
        shot(page, "U1_unlinked_identity_refused")
        page.context.close()
        if "chain" in st:                                # the escalated request is still PENDING: nobody can reply before accepting
                                                         # (ownership after an accept is checked in S2)
            chain = st["chain"]
            reload_staff(chain)
            exp = handoff_exp(chain, "human requested")
            open_exp(chain, exp)
            assert not exp.get_by_role("button", name="Send human reply").count(), "a non-owner can reply"
            chain.context.close()

    def f1_unavailable_data_is_stated_and_routed():
        patient = st["aditi"]
        if IS_B:                                         # B has no unavailable domain: discharge is staff-entered
            chat(patient, "When will the discharge medicines be ready?")
            h = latest("discharge_coordination", "PT-1001") or {}
            assert h.get("status") in ("PENDING", "RESOLVED"), h
        else:
            chat(patient, "Is my scan report ready?")
            expect(patient.get_by_text(re.compile("not available to me")).last).to_be_visible()     # diagnostics: `unavailable`
            h = latest("report_delay", "PT-1001")
            assert h and h["team"] == TEAMS["diag"] and h["status"] == "PENDING", h
        shot(patient, "F1_unavailable")

    def f2_stale_information_is_not_shown():
        if IS_B:                                         # make one billing row old in the private source copy
            db("UPDATE ops_facts SET observed_at=? WHERE asknone_patient_id='PT-1003' AND domain='billing' AND field='bill_note'",
               ((sim_now() - timedelta(hours=6)).astimezone(timezone.utc).isoformat(timespec="seconds"),), SRC)
        page = patient_as("Sara Iyer")                   # A: PT-1003's nightly row was not refreshed (generator)
        chat(page, "what is the running bill so far?")
        expect(page.get_by_text(re.compile("can't see your estimate and bill")).first).to_be_visible()
        assert not page.get_by_text(inr(fact("PT-1003", "running_bill_inr"))).count(), "a stale amount is shown"
        h = latest("billing_information_request", "PT-1003")
        assert h and h["team"] == TEAMS["billing"], h
        shot(page, "F2_stale_not_shown")
        page.context.close()

    def f3_feed_failure_and_recovery():
        patient = st["aditi"]
        db("UPDATE feeds SET status='down' WHERE domain='billing'", (), SRC)
        chat(patient, "what is the running bill so far?")
        expect(patient.get_by_text(re.compile("can't see your estimate and bill")).last).to_be_visible()
        shot(patient, "F3_feed_down")
        db("UPDATE feeds SET status='up' WHERE domain='billing'", (), SRC)
        chat(patient, "what is the bill so far now?")
        expect(patient.get_by_text(inr(fact("PT-1001", "estimate_inr"))).last).to_be_visible()
        shot(patient, "F3_feed_recovered")

    def i1_cross_patient_isolation():
        page = patient_as("Kabir Sethi")
        expect(page.get_by_text("SIMULATION TIME").first).to_be_visible()
        assert not page.get_by_text(st["reply"]).count(), "another patient's staff reply is visible"
        assert not page.get_by_text("Aditi").count(), "another patient's name is visible"
        chat(page, "what is the running bill so far?")
        own, other = fact("PT-1002", "estimate_inr"), fact("PT-1001", "estimate_inr")
        if own:
            expect(page.get_by_text(inr(own)).first).to_be_visible()
        if other and other != own:
            assert not page.get_by_text(inr(other)).count(), "another patient's estimate is visible"
        shot(page, "I1_other_patient")
        page.context.close()

    for name, fn in [("P1 patient sign-in, simulation banner", p1_patient_signs_in_on_simulation_time),
                     ("P2 viewing information from the hospital's ports", p2_information_from_the_hospitals_own_ports),
                     ("P3 admission and insurance", p3_admission_and_insurance),
                     ("P4 discharge coordination to the rostered person", p4_discharge_coordination_to_the_rostered_person),
                     ("S1 team scope: another team does not see it", s1_another_team_does_not_see_it),
                     ("S2 OIDC sign-in, accept, ownership enforced, reply, live update", s2_assigned_person_accepts_and_the_family_gets_live_updates),
                     ("S3 resolve, 'no' reopens, 'yes' closes", s3_resolve_no_reopens_yes_closes),
                     ("S4 missed accept: within team, then escalation chain", s4_missed_accept_moves_within_the_team_then_up_the_chain),
                     ("U1 unauthorised access refused", u1_unauthorised_access),
                     ("F1 unavailable data stated and routed", f1_unavailable_data_is_stated_and_routed),
                     ("F2 stale information not shown", f2_stale_information_is_not_shown),
                     ("F3 feed failure and recovery", f3_feed_failure_and_recovery),
                     ("I1 cross-patient isolation", i1_cross_patient_isolation)]:
        check(name, fn)


# ------------------------------------------------------------------------------------------------------------------ shift
def run_shift(staff_as, patient_as):
    st = {}

    def h1_request_before_the_change():
        page = patient_as("Sara Iyer")
        chat(page, "Can I talk to a human?")
        expect(page.get_by_text("When someone accepts it").first).to_be_visible()
        h = latest("human_requested", "PT-1003")
        assert h["team"] == TEAMS["ward"] and h["basis"] == "roster" and h["staff"], h
        st["h"], st["page"] = h, page
        shot(page, "H1_requested_before_shift_change")

    def h2_missed_accept_after_the_change_goes_to_the_incoming_shift():
        h = st["h"]
        ist = timezone(timedelta(hours=5, minutes=30))  # shift times are local (IST); a UTC hour would be the half hour in IST
        change = sim_now().astimezone(ist).replace(minute=0, second=30, microsecond=0) + timedelta(hours=1)   # 15:00 (B) / 20:00 (A)
        while sim_now() < change:
            time.sleep(5)
        force_overdue(h["id"])
        page = staff_as(TEAMS["other"])
        h2 = latest("human_requested", "PT-1003")
        assert h2["staff"] and h2["staff"] != h["staff"], (h, h2)
        assert "handoff.reassigned_within_team" in events(h["id"]), events(h["id"])
        on_duty = {r[0] for r in db("""SELECT staff_id FROM roster_shifts WHERE team=? AND starts_at<=? AND ends_at>? AND cancelled_at IS NULL""",
                                   (TEAMS["ward"], *(2 * [sim_now().astimezone(timezone.utc).isoformat(timespec="seconds")])))}
        assert h2["staff"] in on_duty and h["staff"] not in on_duty, (h["staff"], h2["staff"], on_duty)
        page.context.close()
        st["h2"] = h2

    def h3_incoming_nurse_accepts():
        page = staff_as(st["h2"]["staff"])
        exp = handoff_exp(page, "human requested")
        open_exp(page, exp)
        exp.get_by_role("button", name="Accept and take over").click()
        settle(page)
        assert latest("human_requested", "PT-1003")["accepted_by"] == st["h2"]["staff"]
        expect(st["page"].get_by_text(re.compile("joined|has taken over|is now handling", re.I)).first).to_be_visible(timeout=30000)
        shot(page, "H3_incoming_shift_accepted")
        page.context.close()

    for name, fn in [("H1 request routed to the outgoing shift's nurse", h1_request_before_the_change),
                     ("H2 missed accept after the shift change goes to the incoming shift", h2_missed_accept_after_the_change_goes_to_the_incoming_shift),
                     ("H3 the incoming nurse accepts; the family sees it", h3_incoming_nurse_accepts)]:
        check(name, fn)


# ------------------------------------------------------------------------------------------------------------------ night
def run_night(staff_as, patient_as):
    st = {}

    def n1_uncovered_team_invents_nobody():
        page = patient_as("Meera Kulkarni")              # stage 1: first contact goes to the front office / patient relations
        chat(page, "Can I talk to a human?")
        h = latest("human_requested", "PT-1005")
        assert h["team"] == TEAMS["night_uncovered"] and not h["staff"], h
        assert "handoff.unstaffed" in events(h["id"]), events(h["id"])
        expect(page.get_by_text(re.compile("passed this chat|When someone accepts it")).first).to_be_visible()
        st["page"] = page
        shot(page, "N1_unstaffed_request")

    def n2_danger_signs_still_get_the_emergency_instruction():
        page = st["page"]
        chat(page, "My mother has collapsed and is unconscious")
        expect(page.get_by_text(re.compile("emergency", re.I)).last).to_be_visible()
        rows = db("SELECT assigned_to, assigned_staff_id, priority FROM handoffs WHERE patient_id='PT-1005' AND priority='URGENT'")
        assert rows and rows[0][0] == TEAMS["urgent"] and rows[0][1], rows
        shot(page, "N2_emergency_at_night")

    for name, fn in [("N1 uncovered team: no person invented, audited as unstaffed", n1_uncovered_team_invents_nobody),
                     ("N2 danger signs: emergency instruction, URGENT to a rostered night team", n2_danger_signs_still_get_the_emergency_instruction)]:
        check(name, fn)


if __name__ == "__main__":
    main()
