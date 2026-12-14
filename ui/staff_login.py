"""Staff sign-in (ADR-009). Demo mode only: a fabricated staff account plus a one-time code from the server console.

The code is never shown on this screen. Identity for every staff action comes from the resulting session, never from a typed name.
"""
import html

import streamlit as st

from asknone_hospital.staff.service import DEMO_NOTICE


def render(staff_auth, reason: str, on_signed_in):
    st.subheader("Staff sign-in")
    if staff_auth is None:
        st.error(f"Staff sign-in is not available: {reason}")
        st.caption("Staff sections stay closed until a staff identity can be verified.")
        return
    st.warning(f"**{DEMO_NOTICE}.** Choose your demo staff account and ask for a code. The code is printed in the server console "
               "where the app was started (the stand-in for a hospital sign-in). It expires in 5 minutes and works once.")
    accounts = staff_auth.list_accounts()
    labels = {f"{a.display_name} · {a.staff_id} · {', '.join(a.roles)}": a.staff_id for a in accounts}
    choice = st.selectbox("Staff account", list(labels), key="staff_login_account")
    staff_id = labels.get(choice, "")
    if st.button("Send me a code", key="staff_login_request"):
        out = staff_auth.request_code(staff_id)
        st.session_state["staff_login_notice"] = ("A code was issued. Read it from the server console." if out == "sent"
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


def badge(principal) -> str:
    return (f"<div class='an-side-card'><div class='n'>{html.escape(principal.display_name)}</div>"
            f"<div class='s'>Staff · {html.escape(principal.staff_id)} · {html.escape(', '.join(principal.roles))}</div>"
            f"<div class='s'>{html.escape(', '.join(principal.teams) or 'no team')}</div>"
            f"<div class='s'><b>{html.escape(DEMO_NOTICE)}</b></div></div>")
