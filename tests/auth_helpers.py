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


def mint_token(patient_id, db_path=None, kind="patient", delegation_id=None, confirmed=True) -> str:
    """confirmed: the member ID and date of birth were already checked in the chat (ADR-018), as most UI tests are not about that check."""
    auth = auth_service(db_path)
    return confirm(auth, auth._issue_session(patient_id, kind, delegation_id)) if confirmed else auth._issue_session(patient_id, kind, delegation_id)


def confirm(auth, token) -> str:
    """Pass the identity check of this session with the details on record, through the real comparison."""
    member, birth = auth.resolver.identifiers(auth.authenticate(token).patient_id)
    assert auth.confirm_identity(token, "".join(c for c in member if c.isdigit()), birth) == "ok"
    return token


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


SUPERVISOR = "ST-012"            # Harish Bhatt (demo): supervisor of the demo hospital (any team, scheduler, audit)


def mint_staff_token(staff_id=SUPERVISOR, db_path=None) -> str:
    """A REAL staff session (ADR-009) in the test database, as a successful staff code verification creates."""
    from asknone_hospital.staff import runtime as staff_runtime
    staff_auth, err = staff_runtime.build(Store(db_path))
    assert staff_auth is not None, err
    return staff_auth._issue_session(staff_id)


TEST_ISSUER = "https://idp.hospital.test.invalid"     # a syntactically real HTTPS issuer for production-path tests


def seed_registry(db_path, manifest_path, provider=f"oidc:{TEST_ISSUER}"):
    """Write an APPROVED, ACTIVE registry version straight into a test database (ADR-010).

    Test-only stand-in for a future hospital identity provider: approval rows name `provider`, which no running AskNone can
    produce today (only 'demo' exists). Used to show what production accepts once a verified approver exists."""
    import json as _json
    import sqlite3
    from asknone_hospital import config_registry, hospital_config as hc
    cfg = hc.load(manifest_path)
    con = sqlite3.connect(db_path)
    try:
        config_registry.ensure_schema(con)
        now = "2026-12-14T09:00:00+00:00"
        con.execute("""INSERT INTO config_versions(fingerprint,hospital_id,config_version,content_json,status,proposed_by,proposed_by_label,
            proposed_at,proposal_note,gate_passed,gate_report_json,changed_sections_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (cfg.fingerprint, cfg.hospital_id, cfg.config_version, _json.dumps(cfg.raw, sort_keys=True), "APPROVED",
                     "ST-T01", "Test proposer (synthetic)", now, "test", 1, "[]", "[]"))
        con.execute("""INSERT INTO config_approvals(fingerprint,staff_id,staff_label,provider,decision,note,decided_at)
            VALUES(?,?,?,?,?,?,?)""", (cfg.fingerprint, "ST-T02", "Test approver (synthetic)", provider, "APPROVE", "test", now))
        con.execute("""INSERT INTO config_activations(fingerprint,hospital_id,staff_id,staff_label,provider,reason,activated_at)
            VALUES(?,?,?,?,?,?,?)""", (cfg.fingerprint, cfg.hospital_id, "ST-T01", "Test proposer (synthetic)", provider, "test", now))
        con.commit()
    finally:
        con.close()
    return cfg
