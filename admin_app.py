"""AskNone administration: hospitals, employees, roles and access approval (ADR-023). Needs the running multi-tenant API.

    $env:ASKNONE_BACKEND_URL = "http://127.0.0.1:8800"
    .venv\\Scripts\\python -m streamlit run admin_app.py --server.port 8510

A separate entry point, not a section of app.py: app.py opens the demo's own SQLite database when it starts, and the hosted demo has no entry point to
administration. This process has no database access; see ui/admin_client.py.
"""
import streamlit as st

from ui import admin_console
from ui.admin_client import ApiError, Client
from ui.theme import inject_css

st.set_page_config(page_title="AskNone administration", page_icon="🏥", layout="wide")
inject_css()
st.markdown("<style>.block-container{max-width:1300px;padding-top:1.4rem}</style>", unsafe_allow_html=True)

HOSPITAL, PLATFORM = "Hospital administration", "AskNone platform"
STATE = ("admin_token", "admin_door", "admin_login", "admin_export", "admin_page", "admin_sent_to")


def forget():
    for k in STATE:
        st.session_state.pop(k, None)


def provider_login():
    """(id token, what identifies this provider login) of Streamlit's own sign-in, or (None, None). The API checks the token itself."""
    if not st.user.is_logged_in:
        return None, None
    return dict(st.user.tokens).get("id"), f"{st.user.get('iat')}|{st.user.get('sub')}"


def signed_in(token, door, login=None):
    forget()
    st.session_state.update(admin_token=token, admin_door=door, admin_login=login)
    st.rerun()


def sign_in(method):
    st.title("AskNone administration")
    door = st.radio("Where do you want to work?", [HOSPITAL, PLATFORM], horizontal=True, key="door")
    api, prefix = Client(), "/platform" if door == PLATFORM else ""
    try:
        if method == "sso":
            token, login = provider_login()
            if not st.user.is_logged_in:
                st.button("Sign in with your organisation account", type="primary", on_click=st.login, key="sso_start")
                return
            if not token:
                st.error('The identity token is not available to this app: set expose_tokens = "id" in its [auth] settings.')
                return
            who = api.post(f"{prefix}/auth/sso/preview", id_token=token)
            st.markdown(f"This opens the account of **{admin_console.plain(who['display_name'])}** ({admin_console.plain(who['login'])}). Is this you?")
            a, b = st.columns(2)
            if a.button("Yes, continue", type="primary", key="sso_go"):
                signed_in(api.post(f"{prefix}/auth/sso", id_token=token)["token"], door, login)
            b.button("No, sign out", on_click=st.logout, key="sso_no")
            return
        st.warning("**Demo sign-in.** One-time codes appear in the console of the backend. They do not prove who somebody is.")
        with st.form("demo_code"):
            name = st.text_input("Login", key="login")
            if st.form_submit_button("Send me a code", key="code_send"):
                api.post(f"{prefix}/auth/code", login=name)
                st.session_state["admin_sent_to"] = name
        if st.session_state.get("admin_sent_to"):
            st.info("If this login exists, a code was issued.")
            with st.form("demo_verify"):
                code = st.text_input("Code", key="code", max_chars=6)
                if st.form_submit_button("Sign in", type="primary", key="code_check"):
                    signed_in(api.post(f"{prefix}/auth/verify", login=st.session_state["admin_sent_to"], code=code)["token"], door)
    except ApiError as exc:
        st.error(str(exc))
        if method == "sso" and st.user.is_logged_in:
            st.button("Sign out and try again", on_click=st.logout, key="sso_retry")


def sign_out(method, notice=None):
    try:
        admin_console.client().post("/platform/auth/logout" if st.session_state.get("admin_door") == PLATFORM else "/auth/logout")
    except ApiError:
        pass                                              # already over
    forget()
    if notice:
        st.session_state["admin_flash"] = notice
    if method == "sso" and st.user.is_logged_in:
        st.logout()                                       # queues a redirect: a rerun would drop it
        st.stop()
    st.rerun()


def hospital_screens(c, me, method):
    if len(me["hospitals"]) > 1 or not me["hospital_id"]:
        names = {h["hospital_id"]: h["name"] for h in me["hospitals"]}
        if not names:
            st.info("You have no active membership at any hospital.")
            return
        ids = list(names)
        to = st.sidebar.selectbox("Hospital", ids, index=ids.index(me["hospital_id"]) if me["hospital_id"] in ids else None, format_func=names.get, placeholder="Choose…", key=f"at_{me['hospital_id']}")
        if to and to != me["hospital_id"]:                # the API moves the session; the browser's choice alone gives nothing
            st.session_state["admin_token"] = c.post("/me/hospital", hospital_id=to)["token"]
            for k in ("admin_export", "admin_page"):
                st.session_state.pop(k, None)
            st.rerun()
        if not me["hospital_id"]:
            st.info("Choose the hospital you want to work at.")
            return
    st.caption("Hospital")
    st.title(next(h["name"] for h in me["hospitals"] if h["hospital_id"] == me["hospital_id"]))
    pages = {k: v for k, (v, needs) in admin_console.HOSPITAL_PAGES.items() if set(needs) & set(me["permissions"])}
    if not pages:
        st.info("Your roles at this hospital include no administration.")
        return
    pages[st.sidebar.radio("Pages", list(pages), key="admin_page")](c, me)


def main():
    try:
        methods = Client().get("/auth/methods")
    except ApiError as exc:
        st.title("AskNone administration")
        st.error(str(exc))
        return
    method, flash = methods["method"], st.session_state.pop("admin_flash", None)
    if flash:
        st.success(flash)
    if not st.session_state.get("admin_token"):
        sign_in(method)
        return
    if method == "sso" and provider_login()[1] != st.session_state.get("admin_login"):       # the provider login behind this session is gone or another one
        sign_out(method, "Your organisation sign-in changed. Please sign in again.")
    c, platform = admin_console.client(), st.session_state.get("admin_door") == PLATFORM
    try:
        me = c.get("/platform/me" if platform else "/me") | {"sso": method == "sso"}
        me["proves_person"] = me["verified_person"]
        with st.sidebar:
            st.markdown(f"**{admin_console.plain(me.get('display_name') or me['login'])}**")
            st.caption("AskNone platform administrator" if platform else ", ".join(me.get("roles", [])) or "no role")
            if st.button("Sign out", key="sign_out"):
                sign_out(method)
        if platform:
            st.title("AskNone platform")
            admin_console.PLATFORM_PAGES[st.sidebar.radio("Pages", list(admin_console.PLATFORM_PAGES), key="admin_page")](c, me)
        else:
            hospital_screens(c, me, method)
    except ApiError as exc:
        if exc.status == 401:
            sign_out(method, "Your session has ended. Please sign in again.")
        st.error(str(exc))


main()
