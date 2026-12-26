"""Patient sign-in: mobile number -> one-time code -> server-side session.

Presentation only. Every decision (is the number valid, is a code due, is it right, which patient is this) is made by
asknone_hospital.auth.PatientAuth. This screen never shows a code, never says whether a number is registered before the code is
verified, and never takes a patient ID.
"""
import os

import streamlit as st

from asknone_hospital import public_demo
from asknone_hospital.auth import settings
from asknone_hospital.auth.phone import mask_phone

LOGIN_KEYS = ("login_step", "login_phone", "login_notice", "login_error")      # widget values use a nonce key instead (see _code_key)
SUPPORT = ("Please contact the hospital help desk with your hospital ID. Staff can confirm who you are and update the mobile "
           "number on your record.")
SENT = "If this number is registered with the hospital, we have sent a 6-digit code to it. The code expires in 5 minutes."
SENT_DEMO = ("If this number is registered, a 6-digit code has been issued to the local demo operator (demo mode: no text message "
             "is sent). Type it below. The code expires in 5 minutes and works once.")


def _sent_text() -> str:
    if public_demo.requested():
        return SENT_DEMO.replace("the local demo operator", "the presenter")
    return SENT_DEMO if settings.is_demo() else SENT
REQUEST_ERRORS = {
    "invalid_phone": "Please enter a valid mobile number with its country code, for example +91 98765 43210.",
    "cooldown": "Please wait {n} seconds before asking for another code.",
    "rate_limited": "Too many codes have been requested for this number. Please try again later, or contact the hospital help desk.",
    "unavailable": "We could not send a code just now. Please try again later, or contact the hospital help desk.",
}
VERIFY_ERRORS = {
    "invalid": "That code is not right, or it has expired.",
    "expired": "That code has expired. Ask for a new code.",
    "locked": "Too many incorrect attempts. Ask for a new code.",
    "invalid_phone": "Please enter a valid mobile number with its country code.",
    "none": "We could not find a patient account for this number. " + SUPPORT,
    "ambiguous": "This number is linked to more than one account, so we cannot tell which one to open. " + SUPPORT,
    "inactive": "The account linked to this number is not active. " + SUPPORT,
}


def _code_key() -> str:
    """The code field gets a fresh key whenever it must be emptied: a rendered widget's value may not be changed in place."""
    return f"login_code_{st.session_state.get('login_nonce', 0)}"


def _reset_code_field():
    st.session_state["login_nonce"] = st.session_state.get("login_nonce", 0) + 1


def clear_login_state():
    for k in LOGIN_KEYS:
        st.session_state.pop(k, None)
    _reset_code_field()


def _request(auth, phone_input):
    with st.spinner("Sending code…"):
        out = auth.request_code(phone_input)
    if out.status == "sent":
        st.session_state.update(login_step="code", login_phone=out.phone, login_notice=_sent_text(), login_error=None)
        _reset_code_field()
    else:
        st.session_state["login_error"] = REQUEST_ERRORS[out.status].format(n=out.retry_after)
        if out.status == "cooldown" and out.phone:          # a code was sent recently: let them type it
            st.session_state.update(login_step="code", login_phone=out.phone)


def render(auth, auth_error, on_signed_in, on_visitor, on_staff=None, on_control=None) -> None:
    from .landing import CSS
    st.markdown(f"<style>{CSS}</style><div class='an-landing an-select'></div>", unsafe_allow_html=True)
    with st.container(key="pick-card"):
        st.markdown("<div class='an-pick-brand'><div class='an-lp-mark'>Ax</div>AskNone</div>"
                    "<div class='an-pick-h'>Sign in to AskNone</div>"
                    "<div class='an-pick-p'>Use the mobile number registered with the hospital. "
                    + ("In demo mode no text message is sent: the " + ("presenter" if public_demo.requested() else "local demo operator") + " gives you the one-time code."
                       if settings.is_demo() else "We will text you a one-time code.") + "</div>",
                    unsafe_allow_html=True)
        if auth is None:
            st.error("Patient sign-in is not available right now. Please contact the hospital help desk.")
            st.caption(f"Operator detail: {auth_error}")
        else:
            if settings.is_demo():
                st.warning(f"**{settings.DEMO_NOTICE}**  \nNo text message is sent. Use one of the preconfigured demo numbers; the "
                           "one-time code is shown only to "
                           + ("the presenter" if public_demo.requested() else "the local demo operator (server console or the demo-operator panel)") + ", "
                           "never on this page. You still have to type it here.")
            if st.session_state.get("login_error"):
                st.error(st.session_state["login_error"])
            elif st.session_state.get("login_notice"):
                st.info(st.session_state["login_notice"])
            if st.session_state.get("login_step") == "code" and st.session_state.get("login_phone"):
                _code_step(auth, on_signed_in)
            else:
                _phone_step(auth)
        if auth is not None and settings.is_demo() and os.environ.get("ASKNONE_DEMO_PICKER") == "1":
            _demo_picker(auth, on_signed_in)
        st.markdown("---")
        if st.button("Continue as a visitor (no patient records)", key="pick_visitor", width="stretch"):
            on_visitor()
        if on_staff is not None and st.button("Hospital staff: internal console (staff sign-in required)", key="open_staff_console",
                                              width="stretch"):
            on_staff()
        if on_control is not None and st.button("Demo control panel (presenter)", key="open_demo_control", width="stretch"):
            on_control()


def _phone_step(auth):
    phone = st.text_input("Mobile number", key="login_phone_input", placeholder="+91 98765 43210", autocomplete="tel")
    if st.button("Send code", key="login_send", type="primary", width="stretch"):
        if not (phone or "").strip():
            st.session_state["login_error"] = REQUEST_ERRORS["invalid_phone"]
        else:
            _request(auth, phone)
        st.rerun()


def _code_step(auth, on_signed_in):
    phone = st.session_state["login_phone"]
    st.markdown(f"<div class='an-pick-p'>Code sent to <b>{mask_phone(phone)}</b> if it is registered.</div>", unsafe_allow_html=True)
    code = st.text_input("6-digit code", key=_code_key(), max_chars=6, placeholder="••••••", autocomplete="one-time-code")
    if st.button("Verify and sign in", key="login_verify", type="primary", width="stretch"):
        with st.spinner("Checking code…"):
            out = auth.verify_code(phone, code)
        if out.status == "ok":
            clear_login_state()
            on_signed_in(out.token)
            return
        msg = VERIFY_ERRORS[out.status]
        if out.status == "invalid" and out.attempts_left:
            msg += f" {out.attempts_left} attempt{'s' if out.attempts_left != 1 else ''} left."
        st.session_state.update(login_error=msg, login_notice=None)
        _reset_code_field()
        st.rerun()
    wait = auth.cooldown_left(phone)
    c1, c2 = st.columns(2)
    if c1.button(f"Resend code ({wait}s)" if wait else "Resend code", key="login_resend", disabled=wait > 0, width="stretch"):
        _request(auth, phone)
        st.rerun()
    if c2.button("Use a different number", key="login_change", width="stretch"):
        clear_login_state()
        st.rerun()


def _demo_picker(auth, on_signed_in):
    """DEMO ONLY (ASKNONE_DEMO_PICKER=1; production refuses it): pick one of the eight synthetic patients from a list. The session is a normal one (auth.demo_sign_in): same audit
    record and PatientScope, but no code, so testers can switch patients as often as they like."""
    from asknone_hospital.auth.identity import DEMO_ACCOUNTS
    people = {p["id"]: p for p in auth.store.list_patients()}
    from asknone_hospital.constants import JOURNEY_STAGES
    options = {f"{a['patient_id']} · {people[a['patient_id']]['name']} · stage {people[a['patient_id']]['stage']}: "
               f"{JOURNEY_STAGES[people[a['patient_id']]['stage'] - 1]}": a for a in DEMO_ACCOUNTS if a["patient_id"] in people}
    st.markdown("---")
    st.caption("Demo shortcut (not in production): view the app as one of the synthetic patients.")
    pick = st.selectbox("View as demo patient", list(options), key="demo_picker_choice")
    if st.button("Open as this patient", key="demo_picker_go", width="stretch"):
        token = auth.demo_sign_in(options[pick]["patient_id"])
        if token:
            clear_login_state()
            on_signed_in(token)
            return
        st.error("Could not open that demo patient: the demo list is not enabled on this server.")
