"""Real-browser matrix for staff sign-in through the hospital identity provider (ADR-009), against the localhost test provider.

    .venv\\Scripts\\python tests\\browser\\oidc_server.py --app all:8765 --app staff:8767 --workdir <scratch dir>
    py -3.10 tests\\browser\\staff_oidc_smoke.py http://localhost:8765 http://localhost:8767 <scratch dir> <screenshot dir>

Checks, each in its own browser context (a separate browser profile):
  A. the staff surface has no patient entry point;
  B. every malformed provider response (expired, foreign audience/issuer, bad signature, wrong nonce, no subject, provider error,
     audience-only-in-azp) opens no session; a stale login and an unlinked identity are refused with a message;
  C. "This is not me" creates no session;
  D. a reload re-uses the provider login only to be refused (one login opens one session);
  E. role restrictions (a coordinator sees no operations metrics or configuration history);
  F. team scope, assignment and ownership: a ward coordinator does not see an insurance-desk request, the desk coordinator
     accepts and replies, a supervisor sees it but cannot reply, and the patient sees the reply live (on the other surface);
  G. a configuration change needs a second identity: the editor proposes and cannot approve, the approver approves, the editor
     activates;
  H. session expiry (the session's idle deadline is moved into the past in the scratch database) ends the session and requires a
     new provider login;
  I. after sign-out nothing is reachable, also after a reload or going back.
Exit code 0 means every assertion passed. Needs Playwright (not a project dependency). Synthetic identities only.
"""
import re
import sqlite3
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from demo_signin import oidc_sign_in, provider_login, settle, sign_in, staff_console

ALL, STAFF = sys.argv[1].rstrip("/"), sys.argv[2].rstrip("/")
WORK = Path(sys.argv[3])
OUT = Path(sys.argv[4] if len(sys.argv) > 4 else "oidc_shots")
OUT.mkdir(parents=True, exist_ok=True)
DB, OUTBOX = WORK / "app.db", WORK / "otp.jsonl"
REPLY = "Insurance desk here (synthetic): I am checking your pre-authorisation now."
RESULTS = []


def db(sql, args=()):
    con = sqlite3.connect(DB)
    try:
        rows = con.execute(sql, args).fetchall()
        con.commit()
        return rows
    finally:
        con.close()


def live_sessions(staff_id):
    return db("SELECT COUNT(*) FROM staff_sessions WHERE staff_id=? AND ended_at IS NULL AND provider LIKE 'oidc:%'", (staff_id,))[0][0]


def check(name, fn):
    fn()
    RESULTS.append(name)
    print("PASS", name, flush=True)


def shot(page, name):
    page.screenshot(path=str(OUT / f"{name}.png"), full_page=True)


def nav(page, label):
    page.get_by_text(label).first.click()
    settle(page)


def signed_out(page):
    expect(page.get_by_role("button", name="Sign in with your hospital account")).to_be_visible(timeout=30000)
    assert not page.get_by_role("button", name="Staff sign out").count(), "a staff session is still shown"


def login_cookie_cleared(page):
    """The sign-in button alone proves nothing: st.logout() clears the session's user info at once, even if its redirect to
    /auth/logout never reaches the browser. Check the browser really dropped Streamlit's login cookies."""
    page.wait_for_timeout(1500)
    left = [c["name"] for c in page.context.cookies() if c["name"].startswith("_streamlit_user")]
    assert not left, f"login cookie still set: {left}"


def handoff(page, text="human requested"):
    return page.get_by_test_id("stExpander").filter(has_text=text).first


def open_exp(page, exp):
    if not exp.locator("details").first.evaluate("e => e.open"):
        exp.locator("summary").first.click()
        settle(page)


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors = []

        def ctx():
            page = browser.new_context(viewport={"width": 1400, "height": 1000}).new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            return page

        def a_staff_surface_has_no_patient_entry():
            page = ctx()
            staff_console(page, STAFF, "staff")
            assert not page.get_by_text("Sign in to AskNone").count(), "patient sign-in shown on the staff surface"
            assert not page.get_by_text("💬 Patient & family").count(), "patient chat offered on the staff surface"
            assert not page.get_by_text("Demo sign-in codes").count(), "demo operator panel on the staff surface"
            signed_out(page)
            shot(page, "A_staff_surface_sign_in")
            page.context.close()

        def b_invalid_provider_responses_open_nothing():
            before = db("SELECT COUNT(*) FROM staff_sessions")[0][0]
            for user in ("expired", "wrong-aud", "wrong-iss", "bad-signature", "wrong-nonce", "no-sub", "error", "azp-only"):
                page = ctx()
                provider_login(page, STAFF, user, "staff")
                assert not page.get_by_role("button", name="Staff sign out").count(), user
                assert not page.locator(".st-key-staff_oidc_continue").count(), f"{user}: an account was offered"
                if user == "azp-only" and page.get_by_text("could not be accepted").count():
                    shot(page, "B_azp_only_refused_by_asknone")
                else:
                    signed_out(page)
                page.context.close()
            for user, text in (("stale", "too old"), ("unmapped", "not linked to an AskNone staff account")):
                page = ctx()
                provider_login(page, STAFF, user, "staff")
                expect(page.get_by_text(text).first).to_be_visible(timeout=30000)
                assert not page.locator(".st-key-staff_oidc_continue").count(), user
                shot(page, f"B_{user}_refused")
                page.locator(".st-key-staff_oidc_retry button").click()        # "sign out ... and try again"
                settle(page)
                login_cookie_cleared(page)
                signed_out(page)
                page.context.close()
            assert db("SELECT COUNT(*) FROM staff_sessions")[0][0] == before, "a refused login created a session"

        def c_not_me_creates_no_session():
            page = ctx()
            before = db("SELECT COUNT(*) FROM staff_sessions WHERE staff_id='ST-012'")[0][0]
            provider_login(page, STAFF, "st-012", "staff")
            expect(page.get_by_text("Harish Bhatt (synthetic)").first).to_be_visible(timeout=30000)
            shot(page, "C_confirm_account")
            page.locator(".st-key-staff_oidc_not_me button").click()
            settle(page)
            login_cookie_cleared(page)                         # the login-CSRF control must really drop the forged login
            page.reload()
            settle(page)
            signed_out(page)
            assert not page.locator(".st-key-staff_oidc_continue").count(), "the rejected login is offered again"
            assert not page.get_by_text("already been used").count(), "the rejected login is still in the browser"
            assert db("SELECT COUNT(*) FROM staff_sessions WHERE staff_id='ST-012'")[0][0] == before
            page.context.close()

        def d_reload_needs_a_new_provider_login():
            page = ctx()
            oidc_sign_in(page, STAFF, "st-015", "staff")
            page.reload()                                       # a new Streamlit session; the provider cookie is still there
            settle(page)
            assert not page.get_by_role("button", name="Staff sign out").count(), "a reload restored the session"
            expect(page.get_by_text("already been used").first).to_be_visible(timeout=30000)   # refused before any account is offered
            assert not page.locator(".st-key-staff_oidc_continue").count(), "a used login was offered again"
            shot(page, "D_reload_refused")
            page.context.close()

        def e_role_restrictions():
            page = ctx()
            oidc_sign_in(page, STAFF, "st-005", "staff")
            nav(page, "📈 Operations")
            expect(page.get_by_text("Operations metrics need the supervisor or auditor role.").first).to_be_visible()
            nav(page, "⚙️ Hospital configuration")
            expect(page.get_by_text("Viewing configuration history needs a configuration or auditor role.").first).to_be_visible()
            assert not page.get_by_text("Propose a configuration change").count()
            shot(page, "E_coordinator_restricted")
            page.context.close()

        def f_team_assignment_ownership_and_live_update():
            patient = ctx()
            sign_in(patient, ALL, OUTBOX, "Aditi Menon")
            patient.locator(".st-key-widget_open_btn button").first.click()
            settle(patient)
            patient.locator(".st-key-widget_expand button").first.click()
            settle(patient)
            box = patient.get_by_test_id("stChatInputTextArea")
            box.fill("I'd like to talk to a human")
            box.press("Enter")
            settle(patient)
            expect(patient.get_by_text("When someone accepts it").first).to_be_visible()

            ward = ctx()
            oidc_sign_in(ward, STAFF, "st-006", "staff")
            assert not handoff(ward).count(), "a ward coordinator sees an insurance-desk request"
            shot(ward, "F_ward_does_not_see_it")

            desk = ctx()
            oidc_sign_in(desk, STAFF, "st-005", "staff")
            open_exp(desk, handoff(desk))
            handoff(desk).get_by_role("button", name="Accept and take over").click()
            settle(desk)
            open_exp(desk, handoff(desk))
            expect(handoff(desk).get_by_text("AI is paused")).to_be_visible()

            sup = ctx()
            oidc_sign_in(sup, STAFF, "st-012", "staff")
            open_exp(sup, handoff(sup))
            expect(handoff(sup).get_by_text("Sunil Pillai (synthetic)").first).to_be_visible()
            assert not handoff(sup).get_by_role("button", name="Send human reply").count(), "a non-owner can reply"
            shot(sup, "F_supervisor_cannot_reply")

            handoff(desk).get_by_label("Reply to patient in the same conversation").fill(REPLY)
            handoff(desk).get_by_role("button", name="Send human reply").click()
            settle(desk)
            shot(desk, "F_desk_replied")
            expect(patient.get_by_text(REPLY).first).to_be_visible(timeout=30000)       # no patient action: live update
            shot(patient, "F_patient_live_update")
            assert db("SELECT accepted_by_id FROM handoffs WHERE status='HUMAN_ACTIVE'")[0][0] == "ST-005"
            for pg in (patient, ward, desk, sup):
                pg.context.close()

        def g_configuration_needs_a_second_identity():
            editor = ctx()
            oidc_sign_in(editor, STAFF, "st-014", "staff")
            nav(editor, "⚙️ Hospital configuration")
            editor.get_by_text("Propose a configuration change").first.click()
            settle(editor)
            area = editor.get_by_label("Manifest JSON")
            area.fill(re.sub(r'"config_version": "[^"]*"', '"config_version": "browser-oidc-1"', area.input_value(), count=1))
            editor.get_by_label("What changes and why").fill("browser check: version label only")
            editor.get_by_role("button", name="Validate, gate and propose").click()
            expect(editor.get_by_text(re.compile("gate PASSED")).first).to_be_visible(timeout=180000)
            exp = handoff(editor, "browser-oidc-1")
            open_exp(editor, exp)
            assert not exp.get_by_role("button", name="Approve").count(), "the editor can approve"
            shot(editor, "G_proposed")

            approver = ctx()
            oidc_sign_in(approver, STAFF, "st-013", "staff")
            nav(approver, "⚙️ Hospital configuration")
            exp = handoff(approver, "browser-oidc-1")
            open_exp(approver, exp)
            exp.get_by_label("Review note (required to approve)").fill("reviewed: label only")
            exp.get_by_role("button", name="Approve").click()
            settle(approver)
            expect(handoff(approver, "browser-oidc-1").first).to_contain_text("APPROVED", timeout=30000)
            shot(approver, "G_approved_by_second_identity")

            editor.reload()                                    # the editor's next visit: a fresh provider sign-in
            settle(editor)
            editor.context.clear_cookies()
            oidc_sign_in(editor, STAFF, "st-014", "staff")
            nav(editor, "⚙️ Hospital configuration")
            exp = handoff(editor, "browser-oidc-1")
            open_exp(editor, exp)
            exp.get_by_role("button", name="Activate this version").click()
            settle(editor)
            expect(handoff(editor, "browser-oidc-1").first).to_contain_text("ACTIVE", timeout=30000)
            rows = db("SELECT a.staff_id, a.provider FROM config_approvals a JOIN config_versions v ON v.fingerprint=a.fingerprint "
                      "WHERE v.config_version='browser-oidc-1'")
            assert rows == [("ST-013", "oidc:http://localhost:8790")], rows
            shot(editor, "G_activated")
            editor.context.close()
            approver.context.close()

        def h_expiry_ends_the_session():
            page = ctx()
            oidc_sign_in(page, STAFF, "st-012", "staff")
            db("UPDATE staff_sessions SET idle_expires_at='2000-01-01T00:00:00+00:00' WHERE staff_id='ST-012' AND ended_at IS NULL")
            nav(page, "📋 Audit & boundaries")
            # st.logout() reloads the page (a new Streamlit session), so the "session ended" notice does not survive; what matters
            # is the outcome: signed out, and the provider cookie is gone too (no account preview, a new provider login is needed)
            signed_out(page)
            login_cookie_cleared(page)
            assert not page.locator(".st-key-staff_oidc_continue").count()
            shot(page, "H_expired")
            page.context.close()

        def i_sign_out_denies_everything_after():
            page = ctx()
            oidc_sign_in(page, STAFF, "st-013", "staff")
            assert live_sessions("ST-013") >= 1
            before = live_sessions("ST-013")
            page.get_by_role("button", name="Staff sign out").click()
            settle(page)
            signed_out(page)
            assert live_sessions("ST-013") == before - 1
            login_cookie_cleared(page)
            page.reload()
            settle(page)
            signed_out(page)
            assert not page.locator(".st-key-staff_oidc_continue").count(), "the provider login survived sign-out"
            page.go_back()
            settle(page)
            assert not page.get_by_role("button", name="Staff sign out").count()
            shot(page, "I_signed_out")
            page.context.close()

        for name, fn in (("A staff surface has no patient entry", a_staff_surface_has_no_patient_entry),
                         ("B invalid provider responses open nothing", b_invalid_provider_responses_open_nothing),
                         ("C 'not me' creates no session", c_not_me_creates_no_session),
                         ("D reload needs a new provider login", d_reload_needs_a_new_provider_login),
                         ("E role restrictions", e_role_restrictions),
                         ("F team, assignment, ownership and live update", f_team_assignment_ownership_and_live_update),
                         ("G configuration needs a second identity", g_configuration_needs_a_second_identity),
                         ("H session expiry", h_expiry_ends_the_session),
                         ("I sign-out denies everything after", i_sign_out_denies_everything_after)):
            check(name, fn)
        assert not errors, errors
        browser.close()
    print(f"STAFF OIDC SMOKE TEST PASSED ({len(RESULTS)} checks); screenshots in", OUT.resolve())


if __name__ == "__main__":
    main()
