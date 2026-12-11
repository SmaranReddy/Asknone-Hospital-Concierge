import html

import streamlit as st

from asknone_hospital import config as _config
_config.load(secrets=st.secrets)   # .env / Streamlit secrets -> os.environ (server-side only), before anything reads settings
from datetime import datetime, timezone

from asknone_hospital import demo, llm_client, mimic
from asknone_hospital.agent import handle_message
from asknone_hospital.constants import JOURNEY_STAGES, STAGE_OWNERS, STAGE_METRICS, DEMO_NOTICE, DEMO_STAFF, OPEN_STATUSES
from asknone_hospital.seed import STAGE_TASKS
from asknone_hospital.storage import Store
from asknone_hospital.workflow import run_all, raise_system_event
from asknone_hospital.mimic import link as mimic_link
from ui import components, concierge, landing, mimic_view, visitor_widget
from ui.theme import inject_css

st.set_page_config(page_title="Full screen Model website", page_icon="🏥", layout="wide")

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

try:
    store = Store()
except Exception as exc:  # database cannot be opened/migrated: show a clear message instead of a traceback
    st.error(f"The local demo database could not be opened: {exc}")
    st.stop()


def safe_send(patient, conv_id, text, role, speaker):
    """Run the agent; a failure is shown to the user and never reported as success."""
    try:
        return handle_message(store, patient, conv_id, text, role=role, speaker_name=speaker)
    except PermissionError as exc:
        st.error(f"Blocked: {exc}")
    except Exception as exc:
        st.error(f"The message could not be processed: {exc}")
    return None


def fmt_ts(value):
    return (value or "")[:16].replace("T", " ")


# Staff-side SLA check on every render: overdue open handoffs escalate to the next person in the chain.
try:
    store.escalate_overdue()
except Exception as exc:
    st.warning(f"SLA check failed: {exc}")

# ---------- Header (slim brand bar; the demo notice stays visible on every tab) ----------
patients = store.list_patients()
patient_map = {f"{p['name']} · {p['id']} · {p['specialty']}": p["id"] for p in patients}


def ensure_conversation(patient_id, role, speaker):
    """Conversation to show for this patient in this browser session (a conversation never crosses patients).

    Shared by the landing-page widget and the full-screen view, so expanding the widget keeps the same thread."""
    conv_id = st.session_state.get("conversation_id")
    conv = store.get_conversation(conv_id) if conv_id else None
    if not conv or conv["patient_id"] != patient_id or st.session_state.get("conversation_patient_id") != patient_id:
        conv_id = store.conversation_to_open(patient_id, role, speaker)   # fresh chat: earlier messages are not shown on reopen
        st.session_state["conversation_id"] = conv_id
        st.session_state["conversation_patient_id"] = patient_id
        conv = store.get_conversation(conv_id)
    return conv_id, conv


def set_view(view):
    st.session_state["view"] = view
    st.query_params["view"] = view


# Three views of one app: the customer picker (first screen of every new load), the AskNone landing page, and the full-screen model
# website. Switching is done in-session (not by a link) so the selected patient and the conversation carry over.
if "view" not in st.session_state:
    st.session_state["view"] = "select"      # a reload is a new session: always start at the picker
    st.query_params.clear()


def pick_patient(pid):
    st.session_state["sel_patient_id"] = pid
    st.session_state["widget_open"] = False
    set_view("landing")
    st.rerun()


def switch_customer():
    st.session_state["sel_patient_id"] = None
    st.session_state["widget_open"] = False
    set_view("select")
    st.rerun()


if st.session_state["view"] == "select":
    landing.render_select(patient_map, pick_patient, lambda: pick_patient(None))
    st.stop()
if st.session_state["view"] == "landing":
    landing.render(store, patients, patient_map, ensure_conversation, safe_send, lambda: (set_view("app"), st.rerun()), switch_customer)
    st.stop()

st.markdown(components.brand_bar(DEMO_NOTICE + (" Demo mode is on: hospital information such as visiting hours, parking, fees and "
                                                "doctor timetables is invented." if demo.enabled() else "")), unsafe_allow_html=True)

NAV = ["💬 Patient & family", "🧑‍⚕️ Staff console", "🧭 Patient journey", "📋 Audit & boundaries"]
MIMIC_NAV = "🗂️ MIMIC test data (internal)"
if mimic.enabled():   # only when ASKNONE_MIMIC_DB_PATH points at an imported database; the default app is unchanged
    NAV.append(MIMIC_NAV)


# Re-seed the patient selector from the plain session key: widget keys that were not rendered (e.g. while on the landing page) are dropped.
if st.session_state.get("sel_patient_id") and "patient_selector" not in st.session_state:
    _label = next((k for k, v in patient_map.items() if v == st.session_state["sel_patient_id"]), None)
    if _label:
        st.session_state["patient_selector"] = _label

with st.sidebar:
    st.markdown("<div class='an-side-title'>Full screen Model website</div>", unsafe_allow_html=True)
    if st.button("← Hospital website", key="back_to_landing", width="stretch"):
        set_view("landing")
        st.rerun()
    nav = st.radio("Navigate", NAV, key="nav", label_visibility="collapsed")   # the four former tabs, in the collapsible sidebar
    st.markdown("---")
    st.markdown("<div class='an-side-title'>Concierge</div><div class='an-side-label'>Synthetic patient</div>", unsafe_allow_html=True)
    labels = list(patient_map.keys())
    chosen = st.selectbox("Select a synthetic patient", labels, index=None, placeholder="Choose a patient…", key="patient_selector",
                          label_visibility="collapsed")
    patient_id = patient_map.get(chosen)
    st.session_state["sel_patient_id"] = patient_id
    patient = store.get_patient(patient_id) if patient_id else None
    if patient is None:
        st.caption("No patient selected. Choose a synthetic patient to start a conversation.")
    else:
        if st.session_state.get("_last_patient") != patient_id:   # never carry the previous patient's speaker identity over
            st.session_state["_last_patient"] = patient_id
            st.session_state["speaker_role"] = "Patient"
            st.session_state["speaker_name"] = ""
        st.markdown(f"<div class='an-side-card'><div class='n'>{html.escape(patient['name'])}</div>"
                    f"<div class='s'>{html.escape(patient['id'])} · {html.escape(patient['specialty'])}</div>"
                    f"<div class='s'>Stage {patient['stage']} of 8 · {html.escape(patient['stage_name'])}</div>"
                    f"<div class='s'>Accountable: {html.escape(patient['stage_owner'])}</div></div>", unsafe_allow_html=True)
        st.markdown("<div class='an-side-label'>Who is writing?</div>", unsafe_allow_html=True)
        role_label = st.radio("Speaking as", ["Patient", "Family member / attendant"], key="speaker_role", label_visibility="collapsed")
        role = "family" if role_label.startswith("Family") else "patient"
        speaker = None
        if role == "family":
            speaker = st.text_input("Your name (checked against the family contact on record)", key="speaker_name",
                                    placeholder=f"e.g. {patient['family_contact']}").strip() or None
            st.caption("Demo-only identity check. A name that does not match the contact on record gets no record details.")
        st.toggle("Detailed view (journey, memory, requests)", key="detailed_view")
        st.markdown("---")
        if st.button("＋ New conversation", width="stretch"):
            new_id = store.new_conversation_with_context(patient_id, role, speaker)   # fresh view, same thread of context
            st.session_state["conversation_id"] = new_id
            st.session_state["conversation_patient_id"] = patient_id
            st.rerun()
        st.caption("Conversation records persist locally so a handoff can retain its transcript. A new conversation resets the topic "
                   "but keeps what the patient already reported (insurance type, travel, documents) so they need not repeat it.")
        st.markdown("---")
    st.caption("Demo records are fictional. No hospital HIS, EHR, insurer, call centre or messaging system is connected.")

# Get/create conversation for selected patient (a conversation never crosses patients).
conv_id = None
if patient is not None:
    conv_id, conv = ensure_conversation(patient_id, role, speaker)

all_handoffs = store.list_handoffs()
open_handoffs = [h for h in all_handoffs if h["status"] in OPEN_STATUSES]
urgent_count = sum(1 for h in open_handoffs if h["priority"] == "URGENT")
breached = sum(1 for h in open_handoffs if h.get("sla_breached"))

# The four sections are chosen in the sidebar (nav); only the selected one is rendered.

# ---------- Patient chat (patient/family concierge; presentation lives in ui/) ----------
if nav == NAV[0]:
    if patient is None:
        visitor_widget.render()   # front door: contacting the hospital is the first thing a visitor sees
        st.markdown('<div class="an-empty an-welcome"><div class="h">Welcome to AskNone Hospital Concierge</div>'
                    '<div class="p">Choose a synthetic patient in the sidebar to open their personal concierge conversation. '
                    'The Staff console works without a patient.</div></div>', unsafe_allow_html=True)
    else:
        with st.container(key="concierge"):
            concierge.render(store, patient, conv_id, role, speaker, safe_send,
                             simple=not st.session_state.get("detailed_view", False))

# ---------- Staff console ----------
if nav == NAV[1]:
    # Operational metrics (moved unchanged from above the tabs: hospital-wide counts are not shown to patients).
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Synthetic patients", len(patients))
    m2.metric("Journey stages", 8)
    m3.metric("Open requests", len(open_handoffs))
    m4.metric("Urgent escalations", urgent_count)
    m5.metric("SLA breaches (open)", breached)

    st.subheader("Hospital staff console")
    st.caption("Review escalations, accept conversation ownership, reply in the same thread, return control to the AI or resolve. "
               "Accepting is what pauses the AI; approving a draft never does.")
    with st.expander("Scheduler tick (demo clock) · simulated hospital-system events"):
        tick_col, event_col = st.columns(2)
        with tick_col:
            st.markdown("**Run SLA escalation and follow-up check-ins**")
            tick_date = st.date_input("Demo date", value=datetime.now(timezone.utc).date(), key="tick_date")
            tick_time = st.time_input("Demo time (UTC)", value=datetime.now(timezone.utc).time().replace(microsecond=0), key="tick_time")
            if st.button("Run scheduler tick", key="run_tick"):
                try:
                    res = run_all(store, datetime.combine(tick_date, tick_time, tzinfo=timezone.utc))
                    st.success(f"Escalated: {res['escalated'] or 'none'} · check-ins prompted: {res['prompted'] or 'none'} · missed: {res['missed'] or 'none'} · bill overruns: {res['bill_overruns'] or 'none'}")
                except Exception as exc:
                    st.error(f"Scheduler tick failed: {exc}")
        with event_col:
            st.markdown("**Simulate a hospital-system event** (no real lab/HIS is connected)")
            ev_patient = st.selectbox("Patient", list(patient_map.keys()), key="ev_patient")
            ev_kind = st.selectbox("Event", ["critical_result", "abnormal_preop_result", "icu_transfer", "delay_exceeded", "missed_followup", "bill_overrun"], key="ev_kind")
            ev_detail = st.text_input("Detail (not interpreted by the assistant)", key="ev_detail")
            ev_min = st.number_input("Delay minutes (delay events only)", min_value=0, value=60, key="ev_min")
            if st.button("Raise event", key="raise_event"):
                try:
                    out = raise_system_event(store, patient_map[ev_patient], ev_kind, ev_detail, minutes=int(ev_min))
                    st.success("No escalation needed (delay is under the threshold)." if out is None else f"Handoff {out[0]['id']} {'created' if out[1] else 'already open'}.")
                except Exception as exc:
                    st.error(f"Event failed: {exc}")

    active_handoffs = store.list_handoffs(list(OPEN_STATUSES))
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
            st.markdown(f"**Accountable:** {owner} · **{h['due_kind'] or 'DUE'} due:** {fmt_ts(h['due_at']) or 'n/a'} (UTC)")
            st.markdown("**Context summary (auto-generated, deterministic)**")
            st.info(h["summary"].replace("\n", "  \n"))   # keep the summary's line breaks (markdown needs two trailing spaces)
            st.markdown(f"**Why escalated:** {h.get('reason') or '—'}  \n**Recommended next step:** {h.get('next_step') or '—'}")
            with st.expander("Complete conversation transcript"):
                for item in h["transcript"]:
                    who = {"patient": "Patient/family", "assistant": "AskNone AI", "human": "Hospital staff", "system": "System"}.get(item["sender"], item["sender"])
                    st.markdown(f"**{who}** · {fmt_ts(item['created_at'])}: {item['body']}")
            with st.expander("Ownership and audit history"):
                st.dataframe([{"Time": e["created_at"], "Actor": e["actor"], "Event": e["event_type"], "Details": e["details"]}
                              for e in reversed(store.list_audit(200, handoff_id=h["id"]))], hide_index=True, width="stretch")
            st.caption(f"Created {h['created_at']} · Reference {h['id']} · patient {p['id']}")
            if p["id"] in case_links:
                st.caption(f"Internal test case linked to MIMIC-IV demo test encounter {case_links[p['id']]['test_encounter_id']} "
                           "(historical record: see the MIMIC test data section; no MIMIC data is held in this request).")

            if h["status"] in ("PENDING", "RETURNED_TO_AI"):
                reviewer = st.text_input("Your name", value="Demo coordinator", key=f"reviewer_{h['id']}")
                if st.button("Accept and take over" if h["status"] == "PENDING" else "Take over again", key=f"accept_{h['id']}", type="primary"):
                    if store.accept_handoff(h["id"], reviewer.strip()):
                        st.rerun()
                    else:
                        st.error(store.last_error or "Could not accept.")
            if h["status"] == "HUMAN_ACTIVE":
                reviewer = h["accepted_by"]
                st.success(f"Conversation owned by {reviewer}. AI is paused.")
                with st.form(key=f"reply_form_{h['id']}", clear_on_submit=True):
                    reply = st.text_area("Reply to patient in the same conversation", height=90)
                    sent = st.form_submit_button("Send human reply")
                if sent:
                    if store.human_reply(h["id"], reviewer, reply):
                        st.rerun()
                    else:
                        st.warning(store.last_error or "Reply not sent.")
            if h["status"] in ("HUMAN_ACTIVE", "RETURNED_TO_AI"):
                note = st.text_input("Resolution / handoff note", key=f"note_{h['id']}")
                ca, cb = st.columns(2)
                if ca.button("Resolve (patient is asked to confirm)", key=f"resolve_{h['id']}"):
                    if store.resolve_handoff(h["id"], h["accepted_by"], note):
                        st.rerun()
                    else:
                        st.error(store.last_error or "Could not resolve.")
                if h["status"] == "HUMAN_ACTIVE" and cb.button("Return control to AI (issue stays open)", key=f"return_{h['id']}"):
                    if store.return_to_ai(h["id"], h["accepted_by"], note):
                        st.rerun()
                    else:
                        st.error(store.last_error or "Could not return control.")
            ra, rb, rc = st.columns([2, 1, 1])
            new_team = ra.selectbox("Reassign to", sorted(DEMO_STAFF.keys()), key=f"reassign_to_{h['id']}")
            if rb.button("Reassign", key=f"reassign_{h['id']}"):
                if store.reassign_handoff(h["id"], new_team, "staff console"):
                    st.rerun()
                else:
                    st.error(store.last_error or "Could not reassign.")

    st.markdown("### Doctor review queue (AI drafts)")
    st.caption("Only APPROVED content is ever shown to patients or families. Reviewing a draft does not change who owns a conversation.")
    drafts = store.list_content(status="DRAFT")
    if not drafts:
        st.info("No drafts awaiting doctor review.")
    for d in drafts:
        with st.expander(f"Draft #{d['id']} · {d['kind'].replace('_',' ')} · {d['patient_id']}"):
            st.text(d["body"])
            doctor = st.text_input("Reviewing doctor", value="Dr. Demo (synthetic)", key=f"doc_{d['id']}")
            edited = st.text_area("Edit before approving (optional)", key=f"edit_{d['id']}", height=80)
            c1, c2, c3 = st.columns(3)
            if c1.button("Approve", key=f"approve_{d['id']}"):
                st.rerun() if store.review_content(d["id"], doctor, "approve") else st.error(store.last_error)
            if c2.button("Approve with edit", key=f"approve_edit_{d['id']}"):
                st.rerun() if store.review_content(d["id"], doctor, "edit", edited) else st.error(store.last_error)
            if c3.button("Reject", key=f"reject_{d['id']}"):
                st.rerun() if store.review_content(d["id"], doctor, "reject") else st.error(store.last_error)

    closed = [h for h in store.list_handoffs(["RESOLVED"])][:10]
    if closed:
        st.markdown("### Recently resolved")
        st.dataframe([{"Ref": h["id"], "Patient": h["patient"]["name"], "Type": h["handoff_type"].replace("_", " "),
                       "Resolved by": h["resolved_by"], "Resolved": fmt_ts(h["resolved_at"]),
                       "Patient confirmed": fmt_ts(h["confirmed_at"]) or "awaiting"} for h in closed], hide_index=True, width="stretch")

    with st.expander("Doctor schedule, next 7 days (mock timetable)"):
        rows = store.list_schedule()
        free = sum(1 for r in rows if r["status"] == "free")
        st.caption(f"{len(rows)} slots, {free} free. Times are hospital local time (IST). Demo doctors only.")
        spec = st.selectbox("Department", sorted({r["specialty"] for r in rows}), key="sched_dept")
        st.dataframe([{"Time": r["start_at"].replace("T", " ")[:16], "Doctor": r["doctor"], "Status": r["status"],
                       "Patient": r["patient"] or ("(other patient)" if r["status"] == "booked" else "")}
                      for r in rows if r["specialty"] == spec], hide_index=True, width="stretch")

# ---------- Journey map ----------
if nav == NAV[2]:
    st.subheader("Eight-stage patient journey")
    st.caption("The assistant coordinates routine work. Each stage has explicit human triggers and a named accountable role.")
    stage_cols = st.columns(4)
    for idx, stage_name in enumerate(JOURNEY_STAGES, start=1):
        p = stage_cols[(idx - 1) % 4]
        active = patient is not None and idx == patient["stage"]
        p.markdown(f"<div class='stage-card {'active' if active else ''}'><div class='eyebrow'>Stage {idx}{' · CURRENT' if active else ''}</div><b>{stage_name}</b><p class='small-muted'>{STAGE_OWNERS[idx]}</p></div>", unsafe_allow_html=True)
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
        st.write(STAGE_OWNERS[selected_stage])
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
if nav == NAV[3]:
    st.subheader("Audit trail and demo boundaries")
    st.caption("Local SQLite audit events. This is a demo record, not a hospital production audit system.")
    events = store.list_audit(100)
    if events:
        st.dataframe([{"Time":e["created_at"],"Patient":e["patient_id"],"Actor":e["actor"],"Event":e["event_type"],"Details":e["details"]} for e in events], width="stretch", hide_index=True)
    else:
        st.info("No audit events yet. Start a conversation or create a handoff.")
    st.markdown("### Explicit safety boundaries")
    st.error("AskNone never diagnoses, prescribes, recommends treatment, interprets test results, obtains informed consent, decides what a patient owes, or determines insurance coverage.")
    st.markdown("### Integrations in this prototype")
    st.dataframe([
        {"System": "Hospital HIS / EHR", "Status": "Not connected · synthetic patient records"},
        {"System": "Insurance / TPA portal", "Status": "Not connected · status is seeded demo data"},
        {"System": "Doctor / nurse schedules", "Status": "Not connected · coordination is simulated"},
        {"System": "WhatsApp / telephony", "Status": "Not connected · UI demonstration only"},
        {"System": "Billing / payments", "Status": "Not connected · synthetic estimates and running bills"},
        {"System": "Lab / radiology critical-result feed", "Status": "Simulated · raised manually from the staff console"},
        {"System": "Staff directory / on-call roster", "Status": "Synthetic roster (names marked demo) · no real paging or notification"},
        {"System": "SLA escalation", "Status": "Runs when the console renders or on 'Run scheduler tick' · no background scheduler"},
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

# ---------- MIMIC-IV demo test data (internal staff view; only when switched on) ----------
if mimic.enabled() and nav == MIMIC_NAV:
    def _open_case(pid):   # button on_click callback: runs before the next script run, so widget keys may be set here
        st.session_state["nav"] = NAV[0]
        st.session_state["sel_patient_id"] = pid
        st.session_state.pop("patient_selector", None)

    mimic_view.render(store, safe_send, _open_case)

# ---------- Live updates (polling) ----------
# A staff reply, an ownership change or a new request written by ANOTHER browser session appears here without the user acting.
# A fragment checks a cheap fingerprint every few seconds and reruns the page only when it changed. Polling SQLite is fine for a
# single-process demo; the production design uses SSE (API_REFERENCE.md).
def _live_fingerprint():
    with store.connect(False) as con:
        hs = con.execute("SELECT COUNT(*), COALESCE(MAX(updated_at), '') FROM handoffs").fetchone()
        if nav == NAV[0] and conv_id:
            ms = con.execute("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM messages WHERE conversation_id=?", (conv_id,)).fetchone()
            own = con.execute("SELECT owner_mode FROM conversations WHERE id=?", (conv_id,)).fetchone()
            return ("patient", conv_id, tuple(ms), own[0] if own else None, tuple(hs))
        return ("staff", tuple(hs))


LIVE_SECONDS = 3
st.session_state["_live_fp"] = _live_fingerprint()      # what this run rendered


@st.fragment(run_every=LIVE_SECONDS)
def _live_watch():
    if _live_fingerprint() != st.session_state.get("_live_fp"):
        st.rerun()                                        # whole page: new messages, status line and queue are redrawn


_live_watch()

st.markdown("---")
st.caption("AskNone Hospital Concierge · Prototype based on the supplied Patient Conversation Pain Points and Patient Journey materials · All patient and hospital records are synthetic."
           + (" The internal MIMIC test data section shows de-identified historical records from the MIMIC-IV Clinical Database Demo v2.2 "
              "(PhysioNet, ODbL v1.0), for internal testing only." if mimic.enabled() else ""))
