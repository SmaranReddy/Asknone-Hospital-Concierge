"""Presenter's control panel for the hosted demo (ADR-019). Renders only: asknone_hospital.demo_control decides, acts and checks."""
import html
import json

import streamlit as st

from asknone_hospital import public_demo
from asknone_hospital.auth.otp import demo_recent_codes
from asknone_hospital.auth.identity import DEMO_ACCOUNTS
from asknone_hospital.demo_control import SCENARIOS, StepFailed


# Hosted demo only. The badge stays in view while the page scrolls. The rest is for a touch screen: 44 px targets, wrapping columns and labels.
CSS = """<style>
.demo-badge { position:fixed; top:.55rem; left:50%; transform:translateX(-50%); z-index:1000000; pointer-events:none; background:#f3c969; color:#241c05;
  border-radius:999px; padding:.2rem .8rem; font-size:.78rem; font-weight:700; white-space:nowrap; box-shadow:0 1px 6px rgba(0,0,0,.35); }
[data-testid="stMainMenu"], [data-testid="stDecoration"], [data-testid="stStatusWidget"], footer { display:none !important; }
@media (pointer: coarse) {
  [data-testid="stSidebar"] [role="radiogroup"] label, [data-testid="stMain"] [role="radiogroup"] label { min-height:44px; align-items:center; }
  .stButton button, .stLinkButton a, [data-testid="stSidebarCollapseButton"] button, [data-testid="stExpandSidebarButton"] { min-height:44px; min-width:44px; }
  [data-testid="stMetricLabel"] * { white-space:normal !important; overflow:visible !important; text-overflow:clip !important; }
  [data-testid="stMetricValue"], [data-testid="stMetricValue"] * { font-size:1.35rem !important; white-space:normal !important; overflow-wrap:anywhere; }
}
@media (max-width: 900px) {
  .st-key-insights [data-testid="stHorizontalBlock"] { flex-wrap:wrap; }
  .st-key-insights [data-testid="stColumn"] { min-width:min(100%, 10.5rem); }
  .st-key-insights table.ins-t { display:block; overflow-x:auto; }
}
</style><div class="demo-badge" role="note">DEMO · SYNTHETIC DATA</div>"""


def ribbon(hospital: str, clock_text: str, under_badge: bool = False) -> None:
    """On every page, patient screens included: what this is, and which clock it runs on. `under_badge`: a page with no header space of
    its own, where the text needs room below the badge."""
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown(f"<div style='background:#f3c969;color:#241c05;border-radius:8px;padding:{'2.4rem' if under_badge else '.45rem'} .8rem .45rem;margin-bottom:.6rem;font-size:.92rem' role='note'>"
                f"{html.escape(hospital)} · {html.escape(clock_text)}</div>", unsafe_allow_html=True)


def _status(store, ai_text):
    age, left = public_demo.heartbeat_age(), public_demo.freshness(store)
    domain, minutes = left[0] if left else ("", 0)
    c1, c2, c3 = st.columns(3)
    c1.metric("Demo data stays fresh for", f"{minutes} min" if minutes > 0 else "Expired")
    c2.metric("Background worker", "Running" if age is not None and age < 210 else "Not running")
    c3.metric("AI wording", ai_text)
    if minutes <= 0:
        st.error(f"The {domain} feed is out of date, so AskNone now says it cannot see it and sends those questions to staff. Reset the hospital below.")
    elif minutes < 20:
        st.warning(f"The {domain} feed goes out of date in {minutes} minutes. Reset before you start a new demonstration.")
    if age is None or age >= 210:
        st.error("The background worker has not reported in the last few minutes. Overdue requests still escalate while a page is open. "
                 "See “If something goes wrong” in DEMO_RUNBOOK.md.")


def render(control, store, ai_text, open_patient, open_staff, reset_done) -> None:
    st.subheader("Demo control panel")
    _status(store, ai_text)
    run = control.current()
    live = run and run["status"] != "STOPPED"
    try:
        _picker(control, live)
        if live:
            _run(control, run, open_patient, open_staff)
    except StepFailed as exc:
        st.error(str(exc))
    _codes(control)
    with st.expander("Reset the hospital"):
        st.markdown("Puts every patient, request and chat back to the starting point and restarts the demo clock. Everyone who is signed in as a "
                    "patient or staff member has to sign in again.")
        sure = st.checkbox("Yes, discard everything done since the last reset", key="demo_reset_sure")
        if st.button("Reset the hospital", key="demo_reset", disabled=not sure, width="stretch"):
            with st.spinner("Resetting…"):
                control.reset()
            reset_done()
    st.link_button("Sign out of the demonstration", "/__gate/logout")


def _picker(control, live):
    keys = list(SCENARIOS)
    choice = st.radio("Scenario", keys, format_func=lambda k: SCENARIOS[k]["title"], key="demo_scenario")
    st.caption(SCENARIOS[choice]["summary"])
    if st.button("Start again" if live else "Start this scenario", key="demo_start", type="secondary" if live else "primary", width="stretch"):
        control.start(choice)
        st.rerun()


def _run(control, run, open_patient, open_staff):
    sc = SCENARIOS[run["scenario"]]
    log = {x["step"]: x for x in json.loads(run["log_json"])}
    total, step = len(sc["steps"]), run["step"]
    st.markdown(f"### {sc['title']}")
    if run["status"] == "DONE":
        st.success(f"Completed: all {total} steps were carried out and checked in the database.")
    else:
        who, title, _act = sc["steps"][step]
        st.progress(step / total, text=f"Step {step + 1} of {total}")
        if run["status"] == "FAILED":
            st.error(f"This step did not work: {log[step]['detail']}")
        if st.button(f"{'Try again' if run['status'] == 'FAILED' else 'Next'}: {who}. {title}", key=f"demo_next_{run['id']}_{step}", type="primary", width="stretch"):
            with st.spinner("Working…"):
                control.advance(run["id"], step)
            st.rerun()
    st.caption("Simulated events: the panel acts for the person named, through that person's own signed-in session. Everything after that is AskNone.")
    for i, (who, title, _act) in enumerate(sc["steps"]):
        if i in log and log[i]["ok"]:
            st.markdown(f"✅ **{who}** · {title}  \n{log[i]['detail']}")
    st.markdown("**Show it on a screen** (open a second Safari tab first, then choose who that tab is)")
    c1, c2, c3 = st.columns(3)
    name = store_name(control, run["patient_id"])
    if c1.button(f"{'Family of' if sc.get('phone') else 'Patient:'} {name}", key="demo_as_patient", width="stretch"):
        open_patient(control.family_token(run["scenario"]), run["patient_id"], run["conversation_id"])
    sid = control.next_staff_id(run)
    if c2.button("Staff member on this request", key="demo_as_staff", disabled=sid is None, width="stretch"):
        open_staff(control.staff_token(sid))
    if c3.button("Supervisor", key="demo_as_supervisor", width="stretch"):
        open_staff(control.staff_token(control.supervisor_id()))


def store_name(control, patient_id) -> str:
    return control.store.get_patient(patient_id)["name"]


def _codes(control):
    with st.expander("One-time codes for a visitor who signs in on their own device"):
        st.caption("When someone asks for a code on the patient or staff sign-in screen, read it to them from here. Codes last 5 minutes and work once.")
        names = {a["phone"]: store_name(control, a["patient_id"]) for a in DEMO_ACCOUNTS}
        rows = ([{"For": f"{names.get(c['phone'], 'Unknown number')} ({c['phone']})", "Code": c["code"], "Expires (UTC)": c["expires_at"].strftime("%H:%M:%S")} for c in demo_recent_codes()]
                + [{"For": c["staff_id"], "Code": c["code"], "Expires (UTC)": c["expires_at"].strftime("%H:%M:%S")} for c in control.staff_codes()])
        if rows:
            st.table(rows)
        else:
            st.info("No codes are waiting.")
        st.button("Refresh codes", key="demo_codes_reload")
        st.table([{"Patient": name, "Demo mobile number": phone} for phone, name in names.items()])
