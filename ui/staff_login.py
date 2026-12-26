"""Staff sign-in (ADR-009). Renders only: every decision is made by StaffAuth.

- demo: a fabricated staff account plus a one-time code from the server console (never shown on this screen).
- oidc: "Sign in with your hospital account" runs st.login against the hospital identity provider (Streamlit + Authlib verify the
  token). AskNone then shows WHICH staff account that login maps to and asks the person to confirm it is them before any session
  exists: Streamlit does not bind the OAuth state to the browser that started the login, so a forged login (login CSRF) would
  otherwise open someone else's account silently. "Not me" signs out of the provider login without creating a session.

Identity for every staff action comes from the resulting session, never from a typed name or a provider claim alone.
"""
import html

import streamlit as st

from asknone_hospital import public_demo
from asknone_hospital.staff.service import DEMO_NOTICE

OIDC_MESSAGES = {
    "invalid": "The identity provider's sign-in could not be accepted.",
    "stale": "That sign-in is too old to use. Please sign in again.",
    "replayed": "That sign-in has already been used (each hospital sign-in opens one AskNone session). Please sign in again.",
    "unmapped": "Your hospital account is not linked to an AskNone staff account. Ask your AskNone administrator to link it.",
    "inactive": "Your AskNone staff account is not active.",
}


def _code_place() -> str:
    return ("The presenter reads it to you from the demo control panel" if public_demo.requested()
            else "The code is printed in the server console where the app was started")


def render(staff_auth, reason: str, on_signed_in, idp_user=None):
    st.subheader("Staff sign-in")
    if staff_auth is None:
        st.error(f"Staff sign-in is not available: {reason}")
        st.caption("Staff sections stay closed until a staff identity can be verified.")
        return
    if staff_auth.oidc is not None:
        _render_oidc(staff_auth, on_signed_in, idp_user)
        return
    st.warning(f"**{DEMO_NOTICE}.** Choose your demo staff account and ask for a code. {_code_place()} "
               "(the stand-in for a hospital sign-in). It expires in 5 minutes and works once.")
    accounts = staff_auth.list_accounts()
    labels = {f"{a.display_name} · {a.staff_id} · {', '.join(a.roles)}": a.staff_id for a in accounts}
    choice = st.selectbox("Staff account", list(labels), key="staff_login_account")
    staff_id = labels.get(choice, "")
    if st.button("Send me a code", key="staff_login_request"):
        out = staff_auth.request_code(staff_id)
        st.session_state["staff_login_notice"] = ("A code was issued. The presenter can read it to you." if public_demo.requested() else "A code was issued. Read it from the server console." if out == "sent"
                                                  else "Please wait a minute before asking for another code.")
    if st.session_state.get("staff_login_notice"):
        st.info(st.session_state["staff_login_notice"])
    code = st.text_input("Code", key="staff_login_code", max_chars=6)
    if st.button("Sign in", key="staff_login_verify", type="primary"):
        status, token = staff_auth.verify_code(staff_id, code)
        if status == "ok":
            st.session_state.pop("staff_login_notice", None)
            on_signed_in(token)
        else:
            st.error({"invalid": "That code is not right.", "expired": "That code has expired. Ask for a new one.",
                      "locked": "Too many wrong codes. Ask for a new one.", "none": "Ask for a code first."}.get(status, "Sign-in failed."))


def _render_oidc(staff_auth, on_signed_in, idp_user):
    if st.session_state.get("staff_login_notice"):
        st.info(st.session_state["staff_login_notice"])
    if not (isinstance(idp_user, dict) and idp_user.get("is_logged_in") is True):
        st.markdown("Sign in with your hospital account. Your roles and teams in AskNone are set by your AskNone administrator, "
                    "not by the sign-in.")
        st.button("Sign in with your hospital account", key="staff_oidc_login", type="primary", on_click=st.login)
        return
    status, acct, reason = staff_auth.preview_oidc(idp_user)
    if status == "ok":
        st.markdown(f"Your hospital sign-in is linked to this AskNone staff account:\n\n"
                    f"**{html.escape(acct.display_name)}** · {html.escape(acct.staff_id)} · {html.escape(', '.join(acct.roles))}"
                    f"<br>{html.escape(', '.join(acct.teams) or 'no team')}", unsafe_allow_html=True)
        st.markdown("**Is this you?** Continue only if it is.")
        c1, c2 = st.columns(2)
        if c1.button(f"Continue as {acct.display_name}", key="staff_oidc_continue", type="primary"):
            status, token, reason = staff_auth.sign_in_oidc(idp_user)
            if status == "ok":
                st.session_state.pop("staff_login_notice", None)
                on_signed_in(token)
            else:
                st.error(OIDC_MESSAGES.get(status, "Sign-in failed."))
        c2.button("This is not me: sign out", key="staff_oidc_not_me", on_click=st.logout)
        return
    seen = f"_oidc_rejection_logged:{idp_user.get('iat')}:{status}"
    if not st.session_state.get(seen):                   # record the rejection once, not on every rerun (no session is created)
        staff_auth.sign_in_oidc(idp_user)
        st.session_state[seen] = True
    st.error(OIDC_MESSAGES.get(status, "Sign-in failed."))
    st.button("Sign out of the hospital sign-in and try again", key="staff_oidc_retry", on_click=st.logout)


def badge(principal) -> str:
    via = DEMO_NOTICE if principal.provider == "demo" else "Signed in through the hospital identity provider"
    return (f"<div class='an-side-card'><div class='n'>{html.escape(principal.display_name)}</div>"
            f"<div class='s'>Staff · {html.escape(principal.staff_id)} · {html.escape(', '.join(principal.roles))}</div>"
            f"<div class='s'>{html.escape(', '.join(principal.teams) or 'no team')}</div>"
            f"<div class='s'><b>{html.escape(via)}</b></div></div>")
