"""Test helpers for patient authentication (fabricated demo accounts only).

`mint_token` creates a REAL server-side session in the test database through the auth service, exactly as a successful OTP
verification does, so UI tests that are about the chat (not about signing in) can start signed in. The OTP screens themselves are
exercised end to end in tests/test_patient_auth_ui.py.
"""
from asknone_hospital.auth import runtime
from asknone_hospital.auth.identity import DEMO_ACCOUNTS
from asknone_hospital.storage import Store

PATIENTS = [a["patient_id"] for a in DEMO_ACCOUNTS]          # PT-1001 … PT-1008, in seed order
PHONES = {a["patient_id"]: a["phone"] for a in DEMO_ACCOUNTS}


def auth_service(db_path=None):
    store = Store(db_path)
    auth, err = runtime.build(store)
    assert auth is not None, err
    return auth


def mint_token(patient_id, db_path=None, kind="patient", delegation_id=None) -> str:
    return auth_service(db_path)._issue_session(patient_id, kind, delegation_id)


def sign_in(at, patient_id, kind="patient", delegation_id=None, view="app"):
    """Start (or switch) an AppTest session as this patient. A previous session is signed out through the UI first."""
    if at.session_state["auth_token"] if "auth_token" in at.session_state else None:
        out = [b for b in at.button if b.key == "sign_out"]
        if out:
            out[0].click().run()
    at.session_state["auth_token"] = mint_token(patient_id, kind=kind, delegation_id=delegation_id)
    at.session_state["view"] = view
    return at.run()


def otp_sign_in(at, patient_id):
    """Sign in through the REAL sign-in screen: type the demo number, read the code from the in-process demo outbox (the
    operator's copy; it is never on the page), type it, verify. Ends on the landing page."""
    from asknone_hospital.auth import otp
    phone = PHONES[patient_id]
    if at.session_state["view"] != "select" if "view" in at.session_state else False:
        at.session_state["view"] = "select"
        at.run()
    at.text_input(key="login_phone_input").set_value(phone)
    at.button(key="login_send").click().run()
    code = otp.dev_last_code(phone)
    assert code is not None, "no demo code was issued"
    [t for t in at.text_input if (t.key or "").startswith("login_code_")][0].set_value(code)
    at.button(key="login_verify").click().run()
    assert not at.exception, [e.value for e in at.exception]
    return at


SUPERVISOR = "ST-012"            # Rahul Verma (demo): supervisor of the demo hospital (any team, scheduler, audit)


def mint_staff_token(staff_id=SUPERVISOR, db_path=None) -> str:
    """A REAL staff session (ADR-009) in the test database, as a successful staff code verification creates."""
    from asknone_hospital.staff import runtime as staff_runtime
    staff_auth, err = staff_runtime.build(Store(db_path))
    assert staff_auth is not None, err
    return staff_auth._issue_session(staff_id)
