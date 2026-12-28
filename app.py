import hmac
import os
import html

import streamlit as st

from asknone_hospital import config as _config
_config.load(secrets=st.secrets)   # .env / Streamlit secrets -> os.environ (server-side only), before anything reads settings
from datetime import datetime, timezone

from asknone_hospital import demo, demo_access, llm_client, mimic, public_demo
from asknone_hospital.agent import handle_message
from asknone_hospital.auth import runtime as auth_runtime, settings as auth_settings
from asknone_hospital.auth.scope import AuthRequired, PatientScope
from asknone_hospital.constants import JOURNEY_STAGES, STAGE_METRICS, DEMO_NOTICE, OPEN_STATUSES
from asknone_hospital.seed import STAGE_TASKS
from asknone_hospital.storage import Store
from asknone_hospital.staff import runtime as staff_runtime
from asknone_hospital.staff.scope import StaffAuthRequired, StaffForbidden, StaffScope
from asknone_hospital.mimic import link as mimic_link
from ui import components, concierge, config_admin, demo_control as demo_panel, insights_dashboard, ops_dashboard, patients as patients_view, prescriptions_admin, roster_admin, landing, mimic_view, patient_login, site, staff_login, visitor_widget
from ui.theme import inject_css

PUBLIC_DEMO = public_demo.requested()                      # the hosted synthetic demonstration (ADR-019)
SITE_NAME = "AskNone demo hospital" if PUBLIC_DEMO else "Full screen Model website"
st.set_page_config(page_title=SITE_NAME, page_icon="🏥", layout="wide")

# Hosted demo: nothing renders without an access account. The gate in front (scripts/demo_gate.py) already refuses such a request; this is
# the app's own check of the same signed cookie, on every run, so it also ends an expired session.
access = None
if PUBLIC_DEMO:
    access = demo_access.current(st.context.cookies)
    if access is None:
        st.error("Please sign in to the demonstration again.")
        st.link_button("Sign in", "/__gate/login")
        st.stop()
    public_demo.load_clock()                                # this database's own simulation clock, before anything reads the time

# Startup guard: a configuration that must not serve patients (e.g. production with the development OTP provider) serves nothing.
_startup_problems = auth_settings.validate_startup()
if _startup_problems and PUBLIC_DEMO and not access.operator:
    st.error("The demonstration is not available right now. Please ask the presenter.")
    st.stop()
if _startup_problems:
    st.error("AskNone refused to start: " + "; ".join(_startup_problems))
    st.stop()
SURFACE = auth_settings.app_surface()      # "all" (local demo: both), "patient" (patient surface only) or "staff" (staff surface only)
STAFF_ONLY = SURFACE == "staff"            # a separate staff deployment (ADR-009): no patient sign-in, landing page or patient chat
# Hosted demo: past the gate, a new load opens the AskNone front page. ?view=app (a presenter's refresh or bookmark) reopens the control
# panel. It only picks the first screen: the panel, patient data and staff sections check the account or session themselves.
DEMO_START = "app" if access is not None and access.operator and st.query_params.get("view") == "app" else "landing"

st.markdown("""
<style>
:root { color-scheme: dark; }
.block-container { max-width: 1420px; padding-top: 1.1rem; padding-bottom: 2.5rem; }
.greeting { font-size: 1.7rem; font-weight: 700; color: #f4f7fb; margin: .2rem 0 .6rem 0; }
.hero { padding: 1.25rem 1.55rem; border-radius: 18px; background: linear-gradient(115deg,#132d43 0%,#1c5260 100%); border: 1px solid #315f69; margin-bottom: .35rem; }
.hero h1 { margin: 0; color: #f4f7fb; font-size: 1.85rem; }
.hero p { margin: .4rem 0 0 0; color: #d7e5eb; }
.eyebrow { text-transform: uppercase; letter-spacing: .12em; font-size: .72rem; color: #79c7b4; font-weight: 700; }
.demo-notice { font-size: .78rem; color: #d4b66d; background: #352d1d; border: 1px solid #69572c; padding: .6rem .8rem; border-radius: 10px; }
.panel { background: #171f28; border: 1px solid #2a3946; border-radius: 14px; padding: 1rem 1.1rem; }
.stage-card { background: #172a2e; border: 1px solid #32534f; border-radius: 12px; padding: .85rem; min-height: 155px; }
.stage-card.active { border: 2px solid #72c8b2; background: #193b3b; }
.small-muted { color: #9fb0bd; font-size: .82rem; }
.status-pill { padding: .18rem .55rem; border-radius: 999px; font-size: .72rem; font-weight: 700; border: 1px solid #64748b; display: inline-block; }
div[data-testid="stChatMessage"] { border-radius: 12px; }
section[data-testid="stSidebar"] { border-right: 1px solid #2b3741; }
div[data-testid="stMetric"] { background: #151f28; border: 1px solid #263845; padding: .75rem; border-radius: 12px; }
div[data-testid="stMetricLabel"] *, div[data-testid="stMetricValue"] * { color: #e6edf3 !important; }
div[data-testid="stMetric"] [data-testid="stMetricDelta"], div[data-testid="stMetric"] canvas { display: none !important; }
hr { border-color: #2a3946; }
</style>
""", unsafe_allow_html=True)
inject_css()   # scoped design system for the patient concierge, brand bar and sidebar (ui/theme.py)

# Which hospital configuration this process serves (ADR-010): the manifest file (development), or the version approved and
# activated in the registry (required in production). The registry is re-read on every request, so an activation or a
# rollback takes effect on the next click; a file edit never reaches a registry-mode process.
from asknone_hospital import config_registry
from asknone_hospital.storage import default_db_path
_hospital = None
if config_registry.source() == "registry":
    _hospital, _registry_problems = config_registry.runtime_hospital(default_db_path())
    if _registry_problems:
        st.error("AskNone refused to start: " + "; ".join(_registry_problems))
        st.stop()
try:
    store = Store(hospital=_hospital)
except Exception as exc:  # database cannot be opened/migrated: show a clear message instead of a traceback
    st.error("The demonstration database could not be opened." if PUBLIC_DEMO else f"The local demo database could not be opened: {exc}")
    st.stop()

# A synthetic demonstration may run on SIMULATION TIME (ADR-016). Say so on every page of both surfaces, with the simulated and the
# real time side by side, so nobody mistakes the simulated timeline (or its data's freshness) for the real one.
if store.clock.simulated:
    from asknone_hospital.scheduling import to_local as _to_local
    _sim = store.now()
    _sim_text = f"simulated time {_to_local(_sim):%d %b %Y %H:%M} IST, real time {_to_local(datetime.now(timezone.utc)):%d %b %Y %H:%M} IST"
# Every hosted page carries the demo label except the hospital page, which has its own demonstration note (ui/site.py).
if PUBLIC_DEMO and (st.session_state.get("view", DEMO_START) != "landing" or st.query_params.get("widget")):
    demo_panel.ribbon(store.hospital.hospital_name, _sim_text, st.session_state.get("view", DEMO_START) != "app")
elif store.clock.simulated and not PUBLIC_DEMO:
    st.warning(f"**SIMULATION TIME: {_to_local(_sim):%d %b %Y %H:%M} IST ({_sim:%H:%M} UTC)** · real time "
               f"{datetime.now(timezone.utc):%d %b %Y %H:%M} UTC. Synthetic demonstration: data freshness, SLAs and the roster are judged "
               "on the simulated clock. Never hospital data.", icon="⏱")


def failure_text(what, exc):
    """An unexpected failure. The hosted demo shows no internal detail on a public address."""
    return f"{what}. Please try again." if PUBLIC_DEMO else f"{what}: {exc}"


def safe_send(patient, conv_id, text, role, speaker):
    """STAFF-side sends (MIMIC test-case scenarios): run the agent; a failure is shown and never reported as success."""
    try:
        return handle_message(store, patient, conv_id, text, role=role, speaker_name=speaker)
    except PermissionError as exc:
        st.error(f"Blocked: {exc}")
    except Exception as exc:
        st.error(failure_text("The message could not be processed", exc))
    return None


def fmt_ts(value):
    """A stored UTC timestamp shown in hospital local time (components.DISPLAY_TZ), the same conversion the patient screens use."""
    return components.fmt_local(value)


# Staff-side SLA check on every render: overdue open handoffs escalate to the next person in the chain.
try:
    if PUBLIC_DEMO:
        public_demo.escalate_overdue(store)
    else:
        store.escalate_overdue()
except Exception as exc:
    st.warning(failure_text("The overdue-request check failed", exc) if PUBLIC_DEMO else f"SLA check failed: {exc}")


def set_view(view):
    st.session_state["view"] = view
    st.query_params["view"] = view      # only the view name: never a patient ID or a token


# ?embed=true&widget=1 (the company landing page's floating agent; Streamlit hides "embed" from query_params, so "widget" is ours): just
# the chat window, as a visitor. Signing in uses the normal one-time-code screen: a patient id is never read from the URL.
CHAT_FIRST = os.environ.get("ASKNONE_CHAT_FIRST") == "1"      # the pilot: after sign-in go straight to the chat window, no landing page
EMBED = st.query_params.get("widget") in ("1", "glass") or CHAT_FIRST       # "glass": the website's floating panel draws the frame, the chat is transparent inside it
EMBED_STYLE = st.query_params.get("widget") or ("1" if CHAT_FIRST else None)

# ---------- Patient authentication (asknone_hospital/auth, PATIENT_AUTHENTICATION.md) ----------
# The session token lives only in this browser session's server-side state (Streamlit keeps session_state on the server, one per
# websocket connection). It is never put in the URL, a cookie or browser storage, so a page reload starts a new session and the
# patient signs in again. Every patient read and write below goes through PatientScope, which re-validates the token each time.
auth, auth_error = (None, "patients do not sign in on the staff surface") if STAFF_ONLY else auth_runtime.build(store)
# Session keys that identify the patient or their conversation: cleared on sign-in, sign-out and expiry. (Widget display preferences
# such as the detailed-view toggle hold no patient data and stay.)
PATIENT_STATE_KEYS = ("auth_token", "conversation_id", "conversation_patient_id", "widget_open", "widget_journey", "_live_fp",
                      "demo_operator_ok")   # the operator unlock never carries into or out of a patient session


def clear_patient_state():
    for k in PATIENT_STATE_KEYS:
        st.session_state.pop(k, None)
    patient_login.clear_login_state()


# Hosted demo: the front page is the hospital's website with its chat already signed in as one fabricated patient (ADR-023).
SITE = PUBLIC_DEMO and not EMBED and st.session_state.get("view", DEMO_START) == "landing"
SIGNED_IN_VIEW = "app" if PUBLIC_DEMO else "landing"          # where any other patient goes after signing in with a code
if SITE and auth:
    st.session_state["auth_token"] = auth.site_sign_in(st.session_state.get("auth_token"))

_token = st.session_state.get("auth_token")
_touch = not st.session_state.pop("_poll_rerun", False)      # a live-update poll is not user activity: it must not extend the session
principal = auth.authenticate(_token, touch=_touch) if (auth and _token) else None
if _token and principal is None:                             # logged out elsewhere, expired, or the delegation was revoked
    clear_patient_state()
    st.session_state["login_notice"] = "Your session has ended. Please sign in again."
    st.session_state["view"] = "select"
scope = PatientScope(auth, store, _token) if principal else None
patient = scope.get_patient() if scope else None
role = principal.role if principal else "patient"
speaker = principal.display_name if principal else None
staff_allowed = principal is None and SURFACE in ("all", "staff")   # staff/internal sections never render inside a patient session

# ---------- Staff authentication (asknone_hospital/staff, ADR-009) ----------
# Staff sections need a verified staff session. Every staff read and action goes through StaffScope, which re-validates the
# session, checks role and assignment, acts with the authenticated identity and audits. Never a typed name.
staff_auth, staff_auth_error = staff_runtime.build(store) if staff_allowed else (None, "not on this surface")
if STAFF_ONLY and staff_auth is None and auth_settings.is_production():
    st.error("AskNone refused to start: the staff surface has no working staff sign-in (" + staff_auth_error + ")")
    st.stop()
OIDC = bool(staff_auth and staff_auth.oidc)
# With the hospital identity provider, st.user holds the claims Streamlit + Authlib verified at the last provider login (signed
# cookie). AskNone uses them only to open ONE session per fresh login (StaffAuth.sign_in_oidc), never as a session by themselves.
idp_user = (st.user.to_dict() if st.user.is_logged_in else {"is_logged_in": False}) if OIDC else None
staff = None
if staff_allowed and st.session_state.get("staff_token"):
    _staff_token = st.session_state["staff_token"]
    if OIDC and not staff_auth.oidc_session_matches(_staff_token, idp_user):
        # the provider login behind this session is gone (signed out elsewhere) or was replaced by another login: end it
        staff_auth.end_session(_staff_token, "identity_changed")
        st.session_state.pop("staff_token", None)
        st.session_state["staff_login_notice"] = "Your hospital sign-in changed. Please sign in again."
    else:
        try:
            staff = StaffScope(staff_auth, store, _staff_token)
        except StaffAuthRequired:
            st.session_state.pop("staff_token", None)
            if OIDC and idp_user.get("is_logged_in"):
                st.logout()             # idle or absolute expiry: also drop the provider cookie, so only a fresh sign-in works
            st.session_state["staff_login_notice"] = "Your staff session has ended. Please sign in again."


def staff_signed_in(token):
    st.session_state["staff_token"] = token
    st.rerun()


def staff_sign_out():
    if staff:
        staff.logout()
    st.session_state.pop("staff_token", None)
    if OIDC:
        # st.logout() only QUEUES a redirect to /auth/logout, which clears Streamlit's provider-login cookie (it does not sign out
        # of the provider itself). st.rerun() would drop that queued redirect, leaving the cookie behind, so stop instead.
        st.logout()
        st.stop()
    st.rerun()


def patient_send(_patient, conv_id, text, _role, _speaker):
    """Patient-side sends: identity, role and verification come from the signed-in session (the arguments are ignored)."""
    try:
        return scope.send_message(conv_id, text)
    except AuthRequired as exc:
        st.error(str(exc))
    except PermissionError as exc:
        st.error(f"Blocked: {exc}")
    except Exception as exc:
        st.error(failure_text("The message could not be processed", exc))
    return None


def ensure_conversation(*_ignored):
    """The signed-in patient's conversation for this browser session (never another patient's: the scope checks ownership).

    Shared by the landing-page widget and the full-screen view, so expanding the widget keeps the same thread."""
    conv_id = st.session_state.get("conversation_id")
    conv = None
    if conv_id:
        try:
            conv = scope.get_conversation(conv_id)
        except AuthRequired:
            raise
        except PermissionError:          # a stale or planted ID: refused (and audited) by the scope, then replaced
            conv = None
    if not conv:
        conv_id = scope.conversation_to_open()     # fresh chat for idle threads; a thread with a live request is reopened
        st.session_state["conversation_id"] = conv_id
        st.session_state["conversation_patient_id"] = scope.patient_id
        conv = scope.get_conversation(conv_id)
    if st.session_state.get("greeted_conversation") != conv_id:      # a new session opens with the assistant's greeting
        st.session_state["greeted_conversation"] = conv_id
        if scope.greet(conv_id):
            conv = scope.get_conversation(conv_id)
    return conv_id, conv


def signed_in(token):
    clear_patient_state()
    st.session_state["auth_token"] = token
    set_view(SIGNED_IN_VIEW)
    st.rerun()


def sign_out():
    if auth and st.session_state.get("auth_token"):
        auth.logout(st.session_state["auth_token"])
    clear_patient_state()
    st.session_state["login_notice"] = "You have signed out."
    set_view("select")
    st.rerun()


def continue_as_visitor():
    clear_patient_state()
    st.session_state["widget_open"] = False
    set_view("landing")
    st.rerun()


# ---------- Live updates (polling) ----------
# A staff reply, an ownership change or a new request written by ANOTHER browser session appears here without the user acting.
# A fragment checks a cheap fingerprint every few seconds and reruns the page only when it changed. Polling SQLite is fine for a
# single-process demo; the production design uses SSE (API_REFERENCE.md).
# It must run on EVERY view that shows a conversation: the landing page's floating chat as well as the full-screen site and the staff
# console. (It used to be started only at the end of the script, which the landing view never reaches because it stops early, so the
# floating chat showed staff replies, "Is this resolved?" and escalation notices only after the family did something.)
LIVE_SECONDS = 3


def _live_fingerprint(live_conv_id):
    with store.connect(False) as con:
        hs = con.execute("SELECT COUNT(*), COALESCE(MAX(updated_at), '') FROM handoffs").fetchone()
        if live_conv_id:
            ms = con.execute("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM messages WHERE conversation_id=?", (live_conv_id,)).fetchone()
            own = con.execute("SELECT owner_mode FROM conversations WHERE id=?", (live_conv_id,)).fetchone()
            return ("patient", live_conv_id, tuple(ms), own[0] if own else None, tuple(hs))
        return ("staff", tuple(hs))


def start_live_updates(live_conv_id):
    """Record what this run rendered and start the poller. Call it once per run, after the page has been drawn."""
    st.session_state["_live_fp"] = _live_fingerprint(live_conv_id)      # what this run rendered

    @st.fragment(run_every=LIVE_SECONDS)
    def _live_watch():
        ended = principal is not None and auth.authenticate(_token, touch=False) is None    # expired or signed out elsewhere
        if ended or _live_fingerprint(live_conv_id) != st.session_state.get("_live_fp"):
            st.session_state["_poll_rerun"] = True            # not user activity: the next run must not extend the session
            st.rerun()                                        # whole page: new messages, status line and queue are redrawn

    _live_watch()


DEMO_CONTROL_NAV = "🎬 Demo control"


def open_demo_control():
    st.session_state["_nav_next"] = DEMO_CONTROL_NAV
    set_view("app")
    st.rerun()


def show_as_patient(token, patient_id, conversation_id):
    """Presenter: this tab becomes the patient's, in the scenario's conversation. The session is a normal one-time-code session."""
    clear_patient_state()
    st.session_state.pop("staff_token", None)
    st.session_state.update(auth_token=token, conversation_id=conversation_id, conversation_patient_id=patient_id,
                            greeted_conversation=conversation_id, _nav_next=NAV[0])
    set_view("app")
    st.rerun()


def show_as_staff(token):
    """Presenter: this tab becomes a staff member's console."""
    st.session_state.update(staff_token=token, _nav_next=NAV[1])
    set_view("app")
    st.rerun()


def demo_was_reset():
    clear_patient_state()
    st.session_state.pop("staff_token", None)
    open_demo_control()


# Three views of one app: sign-in (first screen of every new load), the AskNone landing page, and the full-screen model website.
# Switching is done in-session (not by a link) so the signed-in session and the conversation carry over.
if STAFF_ONLY:
    st.session_state["view"] = "app"         # the staff surface has no patient sign-in or landing page
elif "view" not in st.session_state and EMBED and not CHAT_FIRST:      # chat first still starts at sign-in
    st.session_state.update(view="landing", widget_open=True)      # the widget opens straight into the chat, as a visitor
elif "view" not in st.session_state and PUBLIC_DEMO and not CHAT_FIRST:
    st.session_state["view"] = DEMO_START
    if DEMO_START == "app":
        st.session_state["nav"] = DEMO_CONTROL_NAV
    else:
        st.query_params.clear()              # a reload is a new session: the old screen's name no longer applies
elif "view" not in st.session_state:
    st.session_state["view"] = "select"      # a reload is a new session: always start at sign-in
    st.query_params.clear()
if st.session_state["view"] == "select" and principal is not None:
    st.session_state["view"] = SIGNED_IN_VIEW

if st.session_state["view"] == "select":
    patient_login.render(auth, auth_error, signed_in, continue_as_visitor,
                         on_staff=(lambda: (set_view("app"), st.rerun())) if SURFACE == "all" else None,
                         on_control=open_demo_control if access is not None and access.operator else None)
    st.stop()
if st.session_state["view"] == "landing" and SITE and scope:
    st.session_state["conversation_id"] = site.render(scope, patient, patient_send, store.now())
    start_live_updates(st.session_state["conversation_id"])
    st.stop()
if st.session_state["view"] == "landing":
    landing.render(scope, patient, ensure_conversation, patient_send, lambda: (set_view("app"), st.rerun()), sign_out,
                   lambda: (set_view("select"), st.rerun()),
                   embed=EMBED_STYLE if EMBED else False, chat_first=CHAT_FIRST,
                   on_control=open_demo_control if access is not None and access.operator else None)
    if principal is not None:            # a signed-in family: keep the floating chat live (a visitor has no conversation to watch)
        start_live_updates(st.session_state.get("conversation_id"))
    st.stop()

st.markdown(components.brand_bar(DEMO_NOTICE + (" Demo mode is on: hospital information such as visiting hours, parking, fees and "
                                                "doctor timetables is invented." if demo.enabled() else "")), unsafe_allow_html=True)

NAV = ["💬 Patient & family", "🧑‍⚕️ Staff console", "🧭 Patient journey", "📋 Audit & boundaries"]
CONFIG_NAV = "⚙️ Hospital configuration"
ROSTER_NAV = "🗓️ Roster"
OPS_NAV = "📈 Operations"
INSIGHTS_NAV = "📊 Insights"
PATIENTS_NAV = "👥 Patients"
NAV += [PATIENTS_NAV, ROSTER_NAV, INSIGHTS_NAV, OPS_NAV, CONFIG_NAV]
DEMO_CODES_NAV = "🔑 Demo sign-in codes (operator)"
if access is not None and access.operator:            # hosted demo: codes are in the presenter's panel, not behind a second key
    NAV.append(DEMO_CONTROL_NAV)
elif SURFACE == "all" and not PUBLIC_DEMO and auth_settings.otp_mode_or_none() == "demo":   # local demo only; never on a patient-only or staff surface
    NAV.append(DEMO_CODES_NAV)
MIMIC_NAV = "🗂️ MIMIC test data (internal)"
if mimic.enabled():   # only when ASKNONE_MIMIC_DB_PATH points at an imported database; the default app is unchanged
    NAV.append(MIMIC_NAV)
NAV_SHOWN = (NAV[1:] if STAFF_ONLY else NAV) if staff_allowed else NAV[:1]
if st.session_state.get("_nav_next"):
    st.session_state["nav"] = st.session_state.pop("_nav_next")
if st.session_state.get("nav") not in NAV_SHOWN:             # a planted or stale section never renders: back to the patient chat
    st.session_state["nav"] = NAV_SHOWN[0]
st.session_state["nav"] = st.session_state["nav"]            # send the section to the browser on EVERY run: one that missed it shows, and returns, the first

# Staff and internal sections read patient data, so they need a staff session (StaffScope filters what this person may see).
patients = staff.list_patients() if staff else []
patient_map = {f"{p['name']} · {p['id']} · {p['specialty']}": p["id"] for p in patients}

with st.sidebar:
    st.markdown(f"<div class='an-side-title'>{SITE_NAME}</div>", unsafe_allow_html=True)
    if not STAFF_ONLY and st.button("← Hospital website", key="back_to_landing", width="stretch"):
        set_view("landing")
        st.rerun()
    nav = st.radio("Navigate", NAV_SHOWN, key="nav", label_visibility="collapsed")   # the four former tabs, in the collapsible sidebar
    if staff_allowed and mimic.requested() and not mimic.enabled():   # ADR-015: a refusal the operator can see, never silence
        st.error(mimic.QUARANTINE_REASON, icon="⛔")
    st.markdown("---")
    if not STAFF_ONLY:
        st.markdown("<div class='an-side-title'>Concierge</div>", unsafe_allow_html=True)
    if STAFF_ONLY:
        pass
    elif patient is None:
        st.caption("Not signed in. Patients sign in with their registered mobile number to open their own conversation.")
        if st.button("Sign in", key="sidebar_sign_in", type="primary", width="stretch"):
            set_view("select")
            st.rerun()
    else:
        who = (f"Signed in as {html.escape(principal.display_name or 'attendant')} (verified attendant)"
               if principal.kind == "attendant" else "Signed in")
        st.markdown(f"<div class='an-side-card'><div class='n'>{html.escape(patient['name'])}</div>"
                    f"<div class='s'>{html.escape(who)}</div>"
                    + (f"<div class='s'><b>{html.escape(auth_settings.DEMO_NOTICE)}</b></div>" if auth_settings.is_demo() else "")
                    + (f"<div class='s'>{html.escape(patient['specialty'])}</div>"
                     f"<div class='s'>Stage {patient['stage']} of 8 · {html.escape(patient['stage_name'])}</div>"
                     f"<div class='s'>Accountable: {html.escape(patient['stage_owner'])}</div>" if patient["stage"] else "")       # blank until the identity check
                    + "</div>", unsafe_allow_html=True)
        st.toggle("Detailed view (journey, memory, requests)", key="detailed_view")
        st.markdown("---")
        if st.button("＋ New conversation", width="stretch"):
            st.session_state["conversation_id"] = scope.new_conversation_with_context()   # fresh view, same thread of context
            st.session_state["conversation_patient_id"] = scope.patient_id
            st.rerun()
        st.caption("Conversation records persist locally so a handoff can retain its transcript. A new conversation resets the topic "
                   "but keeps what the patient already reported (insurance type, travel, documents) so they need not repeat it.")
        if st.button("Sign out", key="sign_out", width="stretch"):
            sign_out()
        st.markdown("---")
    if staff:
        st.markdown(staff_login.badge(staff.principal), unsafe_allow_html=True)
        if st.button("Staff sign out", key="staff_sign_out", width="stretch"):
            staff_sign_out()
    st.caption("Demo records are fictional. No hospital HIS, EHR, insurer, call centre or messaging system is connected.")

# Conversation for the signed-in patient (a conversation never crosses patients).
conv_id = None
if patient is not None:
    conv_id, conv = ensure_conversation()

# The sections are chosen in the sidebar (nav); only the selected one is rendered.

# ---------- Patient chat (patient/family concierge; presentation lives in ui/) ----------
if nav == NAV[0]:
    if patient is None:
        visitor_widget.render()   # front door: contacting the hospital is the first thing a visitor sees
        st.markdown('<div class="an-empty an-welcome"><div class="h">Welcome to AskNone Hospital Concierge</div>'
                    '<div class="p">Sign in with your registered mobile number to open your personal concierge conversation.'
                    + (' The Staff console works without a patient session.' if staff_allowed else '') + '</div></div>',
                    unsafe_allow_html=True)
    else:
        with st.container(key="concierge"):
            concierge.render(scope, patient, conv_id, role, speaker, patient_send,
                             simple=not st.session_state.get("detailed_view", False))

STAFF_SECTIONS = [n for n in NAV[1:] if n not in (DEMO_CODES_NAV, DEMO_CONTROL_NAV)]
if staff_allowed and staff is None and nav in STAFF_SECTIONS:
    staff_login.render(staff_auth, staff_auth_error, staff_signed_in, idp_user)

# ---------- Staff console ----------
if staff and nav == NAV[1]:
    all_handoffs = staff.list_handoffs()
    open_handoffs = [h for h in all_handoffs if h["status"] in OPEN_STATUSES]
    urgent_count = sum(1 for h in open_handoffs if h["priority"] == "URGENT")
    breached = sum(1 for h in open_handoffs if h.get("sla_breached"))
    # Operational metrics (moved unchanged from above the tabs: hospital-wide counts are not shown to patients).
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Patients you can see", len(patients))
    m2.metric("Journey stages", 8)
    m3.metric("Open requests", len(open_handoffs))
    m4.metric("Urgent escalations", urgent_count)
    m5.metric("SLA breaches (open)", breached)

    st.subheader("Hospital staff console")
    _ai_level, _ai_text = components.ai_status(llm_client.status())     # what the presenter needs to know: is Claude really answering?
    {"ok": st.success, "degraded": st.error, "idle": st.info, "off": st.warning}[_ai_level](_ai_text, icon="🤖")
    st.caption("Review escalations, accept conversation ownership, reply in the same thread, return control to the AI or resolve. "
               "Accepting is what pauses the AI; approving a draft never does.")
    if staff.can("scheduler.run") or staff.can("events.simulate"):
        with st.expander("Scheduler tick (demo clock) · simulated hospital-system events"):
            tick_col, event_col = st.columns(2)
            with tick_col:
                st.markdown("**Run SLA escalation and follow-up check-ins**")
                _local_now = components.local(store.now().isoformat())       # hospital local time, like the banner
                tick_date = st.date_input(f"Demo date ({components.DISPLAY_TZ})", value=_local_now.date(), key="tick_date")
                tick_time = st.time_input(f"Demo time ({components.DISPLAY_TZ})", value=_local_now.time().replace(microsecond=0, tzinfo=None),
                                          key="tick_time")
                if st.button("Run scheduler tick", key="run_tick"):
                    try:
                        _at = components.local_to_utc(tick_date, tick_time)   # typed in hospital time, run in UTC
                        _before = {h["id"]: h for h in staff.list_handoffs(list(OPEN_STATUSES))}
                        res = staff.run_scheduler(_at)
                        _after = {h["id"]: h for h in staff.list_handoffs(list(OPEN_STATUSES))}
                        _names = {p["id"]: p["name"] for p in patients}
                        _names.update({h["patient_id"]: h["patient"]["name"] for h in _after.values()})
                        st.session_state["tick_report"] = components.describe_tick(res, _before, _after, _names, _at)
                        st.rerun()                                            # so the counters above show the state after the tick
                    except Exception as exc:
                        st.error(f"Scheduler tick failed: {exc}")
                if st.session_state.get("tick_report"):
                    st.success("\n\n".join(st.session_state["tick_report"]))
            with event_col:
                st.markdown("**Simulate a hospital-system event** (no real lab/HIS is connected)")
                ev_patient = st.selectbox("Patient", list(patient_map.keys()), key="ev_patient")
                ev_kind = st.selectbox("Event", ["critical_result", "abnormal_preop_result", "icu_transfer", "delay_exceeded", "missed_followup", "bill_overrun"], key="ev_kind")
                ev_detail = st.text_input("Detail (not interpreted by the assistant)", key="ev_detail")
                ev_min = st.number_input("Delay minutes (delay events only)", min_value=0, value=60, key="ev_min")
                if st.button("Raise event", key="raise_event"):
                    try:
                        out = staff.raise_system_event(patient_map[ev_patient], ev_kind, ev_detail, minutes=int(ev_min))
                        st.success("No escalation needed (delay is under the threshold)." if out is None else f"Handoff {out[0]['id']} {'created' if out[1] else 'already open'}.")
                    except Exception as exc:
                        st.error(f"Event failed: {exc}")

    active_handoffs = staff.list_handoffs(list(OPEN_STATUSES))
    case_links = {l["patient_id"]: l for l in mimic_link.list_links(store)}
    if not active_handoffs:
        st.success("No open requests. Trigger one from the patient conversation to demonstrate the workflow.")
    for h in active_handoffs:
        p = h["patient"]
        flag = " · ⚠ SLA BREACHED" if h.get("sla_breached") else ""
        label = f"{h['id']} · {p['name']} · {h['handoff_type'].replace('_',' ')} · {h['priority']} · {h['status']}{flag}"
        with st.expander(label, expanded=(h["priority"] == "URGENT")):
            col_a, col_b, col_c, col_d = st.columns(4)
            col_a.metric("Priority", h["priority"])
            col_b.metric("Status", h["status"])
            col_c.metric("Journey stage", f"{h['stage'] or p['stage']}/8")
            col_d.metric("Escalation level", h.get("escalation_level") or 0)
            owner = h["accepted_by"] or f"{h['assigned_to']} ({h['assigned_person'] or 'unassigned'})"
            st.markdown(f"**Accountable:** {owner} · **{h['due_kind'] or 'DUE'} due:** {fmt_ts(h['due_at']) or 'n/a'} ({components.DISPLAY_TZ})")
            st.markdown("**Context summary (auto-generated, deterministic)**")
            st.info(h["summary"].replace("\n", "  \n"))   # keep the summary's line breaks (markdown needs two trailing spaces)
            st.markdown(f"**Why escalated:** {h.get('reason') or '—'}  \n**Recommended next step:** {h.get('next_step') or '—'}")
            with st.expander("Complete conversation transcript"):
                for item in h["transcript"]:
                    who = {"patient": "Patient/family", "assistant": "AskNone AI", "human": "Hospital staff", "system": "System"}.get(item["sender"], item["sender"])
                    st.markdown(f"**{who}** · {fmt_ts(item['created_at'])}: {item['body']}")
            with st.expander("Ownership and audit history"):
                st.dataframe([{"Time": e["created_at"], "Actor": e["actor"], "Event": e["event_type"], "Details": e["details"]}
                              for e in reversed(staff.handoff_audit(h["id"]))], hide_index=True, width="stretch")
            st.caption(f"Created {h['created_at']} · Reference {h['id']} · patient {p['id']}")
            st.button("Open the patient's record", key=f"record_{h['id']}", on_click=lambda pid=p["id"]: st.session_state.update({patients_view.KEY: pid, "_nav_next": PATIENTS_NAV}))
            if p["id"] in case_links:
                st.caption(f"Internal test case linked to MIMIC-IV demo test encounter {case_links[p['id']]['test_encounter_id']} "
                           "(historical record: see the MIMIC test data section; no MIMIC data is held in this request).")

            mine = staff.is_owner(h)
            if h["status"] in ("PENDING", "RETURNED_TO_AI") and staff.can_accept(h):
                if st.button("Accept and take over" if h["status"] == "PENDING" else "Take over again", key=f"accept_{h['id']}", type="primary"):
                    if staff.accept(h["id"]):
                        st.rerun()
                    else:
                        st.error(staff.last_error or "Could not accept.")
            if h["status"] == "HUMAN_ACTIVE":
                st.success(f"Conversation owned by {h['accepted_by']}{' (you)' if mine else ''}. AI is paused.")
            if h["status"] == "HUMAN_ACTIVE" and mine:
                with st.form(key=f"reply_form_{h['id']}", clear_on_submit=True):
                    reply = st.text_area("Reply to patient in the same conversation", height=90)
                    sent = st.form_submit_button("Send human reply")
                if sent:
                    if staff.reply(h["id"], reply):
                        st.rerun()
                    else:
                        st.warning(staff.last_error or "Reply not sent.")
            if h["status"] in ("HUMAN_ACTIVE", "RETURNED_TO_AI") and mine:
                note = st.text_input("Resolution / handoff note", key=f"note_{h['id']}")
                ca, cb = st.columns(2)
                if ca.button("Resolve (patient is asked to confirm)", key=f"resolve_{h['id']}"):
                    if staff.resolve(h["id"], note):
                        st.rerun()
                    else:
                        st.error(staff.last_error or "Could not resolve.")
                if h["status"] == "HUMAN_ACTIVE" and cb.button("Return control to AI (issue stays open)", key=f"return_{h['id']}"):
                    if staff.return_to_ai(h["id"], note):
                        st.rerun()
                    else:
                        st.error(staff.last_error or "Could not return control.")
            ra, rb, rc = st.columns([2, 1, 1])
            new_team = ra.selectbox("Reassign to", sorted(store.hospital.teams.keys()), key=f"reassign_to_{h['id']}")
            if rb.button("Reassign", key=f"reassign_{h['id']}"):
                try:
                    ok = staff.reassign(h["id"], new_team)
                except StaffForbidden as exc:
                    ok = False
                    staff.last_error = str(exc)
                if ok:
                    st.rerun()
                else:
                    st.error(staff.last_error or "Could not reassign.")

    st.markdown("### Doctor review queue (AI drafts)")
    st.caption("Only APPROVED content is ever shown to patients or families. Reviewing a draft does not change who owns a conversation.")
    drafts = staff.list_drafts() if staff.can("content.review") else None
    if drafts is None:
        st.info("Only a signed-in doctor can review clinical drafts.")
        drafts = []
    elif not drafts:
        st.info("No drafts awaiting doctor review.")
    for d in drafts:
        with st.expander(f"Draft #{d['id']} · {d['kind'].replace('_',' ')} · {d['patient_id']}"):
            st.text(d["body"])
            st.caption(f"Reviewing as {staff.principal.label}")
            edited = st.text_area("Edit before approving (optional)", key=f"edit_{d['id']}", height=80)
            c1, c2, c3 = st.columns(3)
            if c1.button("Approve", key=f"approve_{d['id']}"):
                st.rerun() if staff.review_content(d["id"], "approve") else st.error(staff.last_error)
            if c2.button("Approve with edit", key=f"approve_edit_{d['id']}"):
                st.rerun() if staff.review_content(d["id"], "edit", edited) else st.error(staff.last_error)
            if c3.button("Reject", key=f"reject_{d['id']}"):
                st.rerun() if staff.review_content(d["id"], "reject") else st.error(staff.last_error)

    prescriptions_admin.render(staff)          # doctors record medicines; the chat only reads them back

    closed = [h for h in staff.list_handoffs(["RESOLVED"])][:10]
    if closed:
        st.markdown("### Recently resolved")
        st.dataframe([{"Ref": h["id"], "Patient": h["patient"]["name"], "Type": h["handoff_type"].replace("_", " "),
                       "Resolved by": h["resolved_by"], "Resolved": fmt_ts(h["resolved_at"]),
                       "Patient confirmed": fmt_ts(h["confirmed_at"]) or "awaiting"} for h in closed], hide_index=True, width="stretch")

    with st.expander("Doctor schedule, next 7 days (mock timetable)"):
        rows = staff.list_schedule()
        free = sum(1 for r in rows if r["status"] == "free")
        st.caption(f"{len(rows)} slots, {free} free. Times are hospital local time (IST). Demo doctors only.")
        spec = st.selectbox("Department", sorted({r["specialty"] for r in rows}), key="sched_dept")
        st.dataframe([{"Time": fmt_ts(r["start_at"]), "Doctor": r["doctor"], "Status": r["status"],
                       "Patient": r["patient"] or ("(other patient)" if r["status"] == "booked" else "")}
                      for r in rows if r["specialty"] == spec], hide_index=True, width="stretch")

# ---------- Journey map ----------
if staff and nav == NAV[2]:
    st.subheader("Eight-stage patient journey")
    st.caption("The assistant coordinates routine work. Each stage has explicit human triggers and a named accountable role.")
    stage_cols = st.columns(4)
    for idx, stage_name in enumerate(JOURNEY_STAGES, start=1):
        p = stage_cols[(idx - 1) % 4]
        active = patient is not None and idx == patient["stage"]
        p.markdown(f"<div class='stage-card {'active' if active else ''}'><div class='eyebrow'>Stage {idx}{' · CURRENT' if active else ''}</div><b>{stage_name}</b><p class='small-muted'>{store.hospital.stage_owners[idx]}</p></div>", unsafe_allow_html=True)
    st.markdown("### Stage detail")
    selected_stage = st.selectbox("Explore a journey stage", list(range(1, 9)), index=(patient["stage"] - 1) if patient is not None else 0,
                                  format_func=lambda x: f"Stage {x} · {JOURNEY_STAGES[x-1]}")
    stage_info = {
        1: {"ai":"Answers calls and WhatsApp in the patient's language; routes to the right specialty; coordinates OPD, second-opinion or video-consult slots; collects reports and prescriptions.","human":"Chest pain, stroke signs, heavy bleeding → emergency team; unclear specialty or complex referral; caller asks for a person.","pain":"Phones ring out, IVR loops, unanswered WhatsApp and families bounced between department numbers."},
        2: {"ai":"Sends department-approved test preparation; collects insurance / employer-cover details and ID; coordinates travel, stay and attendant help; captures a short history questionnaire.","human":"Questions about stopping/changing medicines; unclear cover or likely exclusion; patient reports worsening symptoms.","pain":"Out-of-state families struggle with language, forms, where to stay and what to bring."},
        3: {"ai":"Shares live queue updates and directions; prepares history summaries for the doctor; drafts consultation notes for doctor sign-off; coordinates tests and report-ready alerts.","human":"Danger-sign symptoms in the waiting area; critical lab or scan result → doctor; doctor edits or rejects a draft.","pain":"Long waits without updates, jargon and disconnected specialist explanations."},
        4: {"ai":"Shares a plain-language plan summary only after doctor approval; prepares package vs itemised estimate; checks scheme/insurance details; coordinates multidisciplinary reviews.","human":"Family disputes the estimate; patient is unsure about surgery or risks; informed consent is always handled by the doctor.","pain":"Unclear estimates, unexplained exclusions and decisions made under pressure."},
        5: {"ai":"Coordinates bed booking and pre-admission checklist; files pre-authorisation; tracks insurer queries and missing documents; shares deposit links and reminders.","human":"Insurer rejects or cuts an approved amount; policy dispute such as room-rent cap; abnormal pre-op test result.","pain":"Insurance limbo, repeated document requests and surprise deposit demands."},
        6: {"ai":"Shares daily family updates from doctor-approved notes; tracks running bill against estimate; requests higher insurance approval as limits approach; answers attendant logistics questions.","human":"Patient worsens or moves to ICU; bill crosses a configured estimate threshold; complaint or distress.","pain":"Missed doctor rounds, inconsistent specialist updates, ICU uncertainty and bill shock."},
        7: {"ai":"Coordinates the doctor-approved discharge summary, final bill and final claim; shares approved medicine/diet/wound-care instructions in the patient's language; coordinates pharmacy, transport and follow-up.","human":"Doctor must approve discharge summary; insurer queries final claim; family needs a nurse to teach home care.","pain":"Long waits after discharge order and a stack of papers nobody explains."},
        8: {"ai":"Runs day 1, 3, 7 and 30 check-ins; tracks reported readings and wound-photo submission; reminds about cycles and reviews; coordinates video consults and refills.","human":"Fever, wound trouble or breathlessness → nurse; repeated missed medicines/cycles; patient stops responding.","pain":"No clear contact after discharge and complaints that receive no response."},
    }
    d = stage_info[selected_stage]
    a, b = st.columns(2)
    with a:
        st.markdown("**What the AI coordinates**")
        st.write(d["ai"])
        st.markdown("**Routine stage tasks**")
        for task in STAGE_TASKS[selected_stage]:
            st.write("• " + task)
    with b:
        st.markdown("**When AskNone brings in a person**")
        st.warning(d["human"])
        st.markdown("**Accountable person**")
        st.write(store.hospital.stage_owners[selected_stage])
        st.markdown("**Patient pain removed**")
        st.write(d["pain"])
        st.markdown("**Measure**")
        st.caption(STAGE_METRICS[selected_stage])
    st.markdown("---")
    st.markdown("### How AskNone closes the loop")
    loop = st.columns(5)
    loop_steps = [
        ("1 · Trigger detected", "Red flag, dispute, low confidence, delay past target or patient asks for a person."),
        ("2 · Right person", "Find the accountable person for this patient and specialty."),
        ("3 · Full context", "Transfer summary, transcript, records available to the workflow and suggested next step."),
        ("4 · Follow through", "The person resolves the issue; the agent tracks agreed coordination actions."),
        ("5 · Close and log", "Confirm outcome, record resolution time and escalate if no response by the set target."),
    ]
    for col, (title, body) in zip(loop, loop_steps):
        with col:
            st.markdown(f"<div class='stage-card'><b>{title}</b><p class='small-muted'>{body}</p></div>", unsafe_allow_html=True)
    st.caption("Once a loop is closed, the patient continues through the journey and AskNone watches for the next coordination trigger.")

# ---------- Audit ----------
if staff and nav == NAV[3]:
    st.subheader("Audit trail and demo boundaries")
    st.caption("Local SQLite audit events. This is a demo record, not a hospital production audit system.")
    events = staff.list_audit(100) if staff.can("audit.view") else []
    if not staff.can("audit.view"):
        st.info("The audit trail needs the supervisor or auditor role.")
    if events:
        st.dataframe([{"Time":e["created_at"],"Patient":e["patient_id"],"Actor":e["actor"],"Event":e["event_type"],"Details":e["details"]} for e in events], width="stretch", hide_index=True)
    else:
        st.info("No audit events yet. Start a conversation or create a handoff.")
    st.markdown("### Explicit safety boundaries")
    st.error("AskNone never diagnoses, prescribes, recommends treatment, interprets test results, obtains informed consent, decides what a patient owes, or determines insurance coverage.")
    st.markdown("### Integrations in this prototype")
    st.dataframe([
        {"System": "Hospital HIS / EHR", "Status": "Not connected · synthetic patient records"},
        {"System": "Insurance / TPA portal", "Status": "Not connected · status comes from this hospital's configured source "
                   "(seeded demo data, a synthetic feed or staff entry)"},
        {"System": "Doctor / nurse schedules", "Status": "Not connected · coordination is simulated"},
        {"System": "WhatsApp / telephony", "Status": "Not connected · UI demonstration only"},
        {"System": "Billing / payments", "Status": "Not connected · synthetic estimates and running bills"},
        {"System": "Lab / radiology critical-result feed", "Status": "Simulated · raised manually from the staff console"},
        {"System": "Staff directory / on-call roster", "Status": "Synthetic roster (names marked demo) · no real paging or notification"},
        {"System": "SLA escalation", "Status": "Runs when the console renders, on 'Run scheduler tick', or from the optional worker (scripts/worker.py, ADR-013); nothing starts the worker automatically"},
        {"System": "Languages", "Status": "English and Hindi only · other languages are routed to a person"},
        {"System": "Human handoff", "Status": "Functional inside this demo · local SQLite queue and same-thread replies"},
        {"System": "Hospital mock data (ASKNONE_DEMO)", "Status": "ON · everyday answers come from INVENTED demo data" if demo.enabled()
                   else "Off · questions without recorded data go to a person"},
    ], width="stretch", hide_index=True)
    st.markdown("### Claude (AI wording and understanding)")
    llm = llm_client.status()
    if not llm["enabled"]:
        st.info("Off (ASKNONE_USE_LLM is not set). Every reply is a fixed, rule-decided template.")
    else:
        st.caption(f"On · reply wording: {llm['model']} · labels and extraction: {llm['fast_model']} · counts since this server started. "
                   "The model only rewords or labels; rules decide safety, routing, ownership and every fact. "
                   "Synthetic data only: no real patient data may be sent without hospital approval and a data-processing agreement.")
        c1, c2, c3 = st.columns(3)
        c1.metric("Successful calls", llm["ok"])
        c2.metric("Failed calls (template used)", llm["failed"])
        c3.metric("Rejected outputs (template used)", llm["rejected"])
        if llm["failed"] and not llm["ok"]:
            st.error(f"Claude is switched on but no call has succeeded. Last error: {llm['last_error']}. "
                     "Check ANTHROPIC_API_KEY (or `ant auth login`) and network access. Patients still get template replies.")
        elif llm["last_error"]:
            st.caption(f"Last problem ({llm['last_error_at']} UTC): {llm['last_error']}")
    st.markdown("### Patient records")
    st.dataframe([{"ID":p["id"],"Patient":p["name"],"Specialty":p["specialty"],"Stage":f"{p['stage']}/8 · {p['stage_name']}","Accountable role":p["stage_owner"]} for p in patients], width="stretch", hide_index=True)

# ---------- Patients: search, clinical history and coordination (ADR-021) ----------
if staff and nav == PATIENTS_NAV:
    patients_view.render(staff, lambda: st.session_state.update(_nav_next=NAV[1]))

# ---------- Roster (ADR-012) ----------
if staff and nav == ROSTER_NAV:
    if staff.can("roster.manage") or staff.can("ops.view"):
        roster_admin.render(staff, staff_auth)
    else:
        st.info("The roster needs the supervisor or auditor role.")

# ---------- Insights: aggregated coordination analytics for administrators (ADR-017) ----------
if staff and nav == INSIGHTS_NAV:
    if staff.can("ops.view"):
        insights_dashboard.render(staff)
    else:
        st.info("Insights need the supervisor or auditor role.")

# ---------- Operations metrics (ADR-013) ----------
if staff and nav == OPS_NAV:
    if staff.can("ops.view"):
        ops_dashboard.render(staff)
    else:
        st.info("Operations metrics need the supervisor or auditor role.")

# ---------- Hospital configuration governance (ADR-010) ----------
if staff and nav == CONFIG_NAV:
    config_admin.render(staff, store)

# ---------- MIMIC-IV demo test data (internal staff view; only when switched on) ----------
if staff and mimic.enabled() and nav == MIMIC_NAV and staff.can("patient.view_all"):
    mimic_view.render(store, safe_send)   # test cases are driven from here (staff simulation); they have no patient sign-in

# ---------- Demo operator panel (internal surface only; demo OTP mode only) ----------
def _demo_operator_unlocked() -> bool:
    """The code panel is a stand-in for the patient's phone, so it is locked: it needs ASKNONE_DEMO_OPERATOR_KEY (off by default;
    the server console is the default channel) and the operator must type that key in this session. Constant-time compare."""
    key = auth_settings.demo_operator_key()
    if not key:
        st.info("The demo-operator panel is off. Demo codes are printed in the server console where the app was started. To use "
                "this panel on a local demo machine, set ASKNONE_DEMO_OPERATOR_KEY (12+ characters) and restart.")
        return False
    if st.session_state.get("demo_operator_ok"):
        return True
    entered = st.text_input("Demo operator key", type="password", key="demo_operator_key_input")
    if st.button("Unlock", key="demo_operator_unlock"):
        if hmac.compare_digest(entered.encode("utf-8"), key.encode("utf-8")):
            st.session_state["demo_operator_ok"] = True
            st.rerun()
        store.audit(None, None, None, "demo-operator", "auth.demo_panel_denied", {})
        st.error("That key is not right.")
    return False


if staff_allowed and DEMO_CODES_NAV in NAV and nav == DEMO_CODES_NAV:
    from asknone_hospital.auth.identity import DEMO_ACCOUNTS
    from asknone_hospital.auth.otp import demo_recent_codes
    st.subheader("Demo sign-in codes (local demo operator)")
    st.warning(f"**{auth_settings.DEMO_NOTICE}**. No SMS is sent in demo mode. The patient types the code into the normal sign-in "
               "form; this panel only replaces the text message. It needs the demo operator key, and it is never shown inside a "
               "patient session or on the patient-only surface (ASKNONE_APP_SURFACE=patient). Codes are random, expire after 5 "
               "minutes and work once.")
    st.markdown("**Preconfigured demo accounts** (fictional 555-01XX numbers, synthetic patients only)")
    names = {p["id"]: p["name"] for p in store.list_patients()}
    st.table([{"Demo number": a["phone"], "Patient": names.get(a["patient_id"], a["patient_id"])} for a in DEMO_ACCOUNTS])
    codes = demo_recent_codes() if _demo_operator_unlocked() else None
    if codes is not None:                                   # unlocked by the operator key in this session
        if codes:
            st.markdown("**Latest code per number** (not yet expired; only a code marked *waiting* can still sign in)")
            st.table([{"Demo number": c["phone"], "Code": c["code"],
                       "Status": auth.code_status(c["phone"], c["code"]) if auth else "unknown",
                       "Expires (UTC)": c["expires_at"].strftime("%H:%M:%S")} for c in codes])
        else:
            st.info("No unexpired codes. Ask for a code on the sign-in screen, then refresh this panel.")
        if st.button("Refresh", key="demo_codes_refresh"):
            st.rerun()

# ---------- Presenter's control panel (hosted demo, operator access accounts only; the service checks the role again) ----------
if staff_allowed and access is not None and access.operator and nav == DEMO_CONTROL_NAV:
    from asknone_hospital.demo_control import DemoControl
    if auth is None or staff_auth is None:
        st.error("Demo sign-in is not available: " + (auth_error or staff_auth_error))
    else:
        _ai = components.ai_status(llm_client.status())[0]
        demo_panel.render(DemoControl(store, auth, staff_auth, access), store, {"ok": "On", "idle": "On, not used yet", "off": "Off", "degraded": "Failing"}[_ai],
                          show_as_patient, show_as_staff, demo_was_reset)

# ---------- Live updates (polling): the full-screen site and the staff console (the landing page starts it above) ----------
start_live_updates(conv_id if nav == NAV[0] else None)

st.markdown("---")
st.caption("AskNone Hospital Concierge · Prototype based on the supplied Patient Conversation Pain Points and Patient Journey materials · All patient and hospital records are synthetic."
           + (" The internal MIMIC test data section shows de-identified historical records from the MIMIC-IV Clinical Database Demo v2.2 "
              "(PhysioNet, ODbL v1.0), for internal testing only." if mimic.enabled() else ""))
