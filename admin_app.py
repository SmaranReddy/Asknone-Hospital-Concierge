"""AskNone administration: hospitals, employees, roles and access approval (ADR-023). Needs the running multi-tenant API.

    $env:ASKNONE_BACKEND_URL = "http://127.0.0.1:8800"
    .venv\\Scripts\\python -m streamlit run admin_app.py --server.port 8510 --theme.base light --theme.primaryColor "#0b4db5"

A separate entry point, not a section of app.py: app.py opens the demo's own SQLite database when it starts, and the hosted demo has no entry point to
administration. This process has no database access; see ui/admin_client.py.
"""
import streamlit as st

from ui import admin_console
from ui.admin_client import ApiError, Client

st.set_page_config(page_title="AskNone administration", page_icon="🏥", layout="wide")
st.markdown("<style>.block-container{max-width:1300px;padding-top:3rem} h1{font-size:1.75rem !important} h1,h2,h3{overflow-wrap:anywhere}</style>", unsafe_allow_html=True)

HOSPITAL, PLATFORM = "Hospital administration", "AskNone platform"


def forget():
    number = st.session_state.get("form_no", 0) + 1
    for k in [k for k in st.session_state if k != "door"]:                             # also what was typed: the next person at this window starts empty
        st.session_state.pop(k, None)
    st.session_state["form_no"] = number                                               # new fields: the browser keeps the text of a field with the same key


def provider_login():
    """(id token, what identifies this provider login) of Streamlit's own sign-in, or (None, None). The API checks the token itself."""
    if not st.user.is_logged_in:
        return None, None
    return dict(st.user.tokens).get("id"), f"{st.user.get('iat')}|{st.user.get('sub')}"


def signed_in(token, door, login=None):
    forget()
    st.session_state.update(admin_token=token, admin_door=door, admin_login=login)
    st.query_params.from_dict({"door": "platform"} if door == PLATFORM else {})        # only which door to show after a reload; it opens nothing
    st.rerun()


def sign_in(method):
    st.title("AskNone administration")
    door = st.radio("Where do you want to work?", [HOSPITAL, PLATFORM], horizontal=True, key="door", index=int(st.query_params.get("door") == "platform"))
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
            if who["used"]:                               # the page was reloaded, or the session ended: one login at the provider opens one session
                st.info("You are signed out of this page. Reloading it, or an ended session, signs you out. Please sign in again.")
                st.button("Sign in again", type="primary", on_click=st.login, key="sso_again")
                st.button("Use another account", on_click=st.logout, key="sso_other")
                return
            st.markdown(f"This opens the account of **{admin_console.plain(who['display_name'])}** ({admin_console.plain(who['login'])}). Is this you?")
            a, b = st.columns(2)
            if a.button("Yes, continue", type="primary", key="sso_go"):
                signed_in(api.post(f"{prefix}/auth/sso", id_token=token)["token"], door, login)
            b.button("No, sign out", on_click=st.logout, key="sso_no")
            return
        if st.get_option("server.address") not in ("127.0.0.1", "localhost"):          # Streamlit's default is every network this computer is in
            st.error("Password sign-in is for a demo on this computer only. Start this app with `--server.address 127.0.0.1` (DEMO_RUNBOOK.md, A3).")
            return
        no, (typed, refused) = st.session_state.setdefault("form_no", 0), st.session_state.pop("refused", ("", ""))
        with st.form("sign_in"):
            login = st.text_input("User ID", typed, key=f"login~{no}", placeholder="Enter your ID", autocomplete="username", max_chars=120)
            password = st.text_input("Password", type="password", key=f"password~{no}", placeholder="Enter your password", autocomplete="current-password", max_chars=200)
            if st.form_submit_button("Sign in", type="primary", key="sign_in_go"):
                try:
                    if not (login.strip() and password):
                        raise ApiError(422, "Please enter your user ID and your password.")
                    token = api.post(f"{prefix}/auth/login", login=login, password=password)["token"]
                except ApiError as exc:
                    forget()                                   # the ID stays, the password does not
                    st.session_state["refused"] = (login, str(exc))
                    st.rerun()
                signed_in(token, door)
        if refused:
            st.error(refused)
    except ApiError as exc:
        st.error(str(exc))
        if method == "sso" and st.user.is_logged_in:
            if door == HOSPITAL and "not linked" in str(exc):
                st.caption("Do you work for AskNone and not for a hospital? Then choose the second option above.")
            elif exc.status == 401:                       # for example a reload some minutes after the sign-in: the login is too old to be used
                st.button("Sign in again", type="primary", on_click=st.login, key="sso_again")
            st.button("Use another account", on_click=st.logout, key="sso_other")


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
            token = c.post("/me/hospital", hospital_id=to)["token"]
            for k in [k for k in st.session_state if k not in ("admin_door", "admin_login")]:     # nothing chosen or typed at one hospital is offered at the other
                st.session_state.pop(k, None)
            st.session_state.update(admin_token=token, admin_home=True)
            st.rerun()
        if not me["hospital_id"]:
            st.info("Choose the hospital you want to work at.")
            return
    st.caption("Hospital")
    st.title(admin_console.plain(next(h["name"] for h in me["hospitals"] if h["hospital_id"] == me["hospital_id"])))
    pages = {k: v for k, (v, needs) in admin_console.HOSPITAL_PAGES.items() if set(needs) & set(me["permissions"])}
    if set(pages) <= {"Intelligence"}:                    # who only has reports finds them in the staff dashboard
        st.info("Your roles at this hospital include no administration." + (" Reports are in the staff dashboard, under Intelligence." if pages else ""))
        return
    if st.session_state.pop("admin_home", None):
        st.session_state["admin_page"] = next(iter(pages))
    pages[st.sidebar.radio("Pages", list(pages), key="admin_page")](c, me)


def main():
    """The message about the last change has a fixed place and appears when the page is complete. Put above a finished page it pushed everything down:
    the browser then rebuilt the page and closed or emptied what the person had just opened."""
    slot = st.empty()
    screen()
    flash = st.session_state.pop("admin_flash", None)
    if flash:
        slot.success(flash)


def screen():
    try:
        methods = Client().get("/auth/methods")
    except ApiError as exc:
        st.title("AskNone administration")
        st.error(str(exc))
        return
    method = methods["method"]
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
            st.caption("AskNone platform administrator" if platform else admin_console.plain(", ".join(me.get("roles", [])) or "no role"))
            if st.button("Sign out", key="sign_out"):
                sign_out(method)
        if platform:
            st.title("AskNone platform")
            admin_console.PLATFORM_PAGES[st.sidebar.radio("Pages", list(admin_console.PLATFORM_PAGES), key="admin_page")](c, me)
        else:
            hospital_screens(c, me, method)
    except ApiError as exc:
        if exc.status == 401:                             # over at the API already; the provider login stays, and it cannot open a second session
            forget()
            st.session_state["admin_flash"] = "Your session has ended. Please sign in again."
            st.rerun()
        st.error(str(exc))


main()
