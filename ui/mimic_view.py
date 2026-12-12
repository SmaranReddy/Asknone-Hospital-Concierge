"""Internal staff view of the MIMIC-IV Demo (de-identified, historical) records - read-only, behind ASKNONE_MIMIC_DB_PATH.

Every read goes through `access.ScopedMimicReader`, bound to the session's staff identity and the server-side grants file
(ASKNONE_MIMIC_ACCESS_FILE). No policy, no identity or an out-of-scope ID means no records. The identity is self-asserted
(there is no staff authentication in the prototype) and the page says so.

Shows a test patient's historical admissions, transfers, services, ICU stays and lab records (values, units, reference ranges
and flags exactly as recorded, never interpreted), with provenance. Tables are rendered with st.table, which has no CSV download.
Nothing here is presented as current, and nothing is passed to an LLM.
"""
import pandas as pd
import streamlit as st

from asknone_hospital import mimic
from asknone_hospital import synthetic_scenarios as scen
from asknone_hospital.constants import JOURNEY_STAGES
from asknone_hospital.mimic import access, link
from asknone_hospital.mimic.access import AccessDenied, AccessPolicy, PolicyError, ScopedMimicReader
from asknone_hospital.mimic.reader import MimicReader, MimicUnavailable

LAB_PAGE = 100
# Session keys owned by this section. All are cleared when the staff identity starts or ends, so nothing selected under one
# identity survives into another.
KEY_PREFIXES = ("mimic_", "case_stage_", "case_create_", "scen_")
IDENTITY_KEY = "mimic_staff_id"
MISSING = "not recorded"


def clear_section_state(keep_identity=False):
    for k in list(st.session_state.keys()):
        if isinstance(k, str) and k.startswith(KEY_PREFIXES) and not (keep_identity and k == IDENTITY_KEY):
            del st.session_state[k]


def _table(rows, empty="No records of this kind for this admission.", start=1):
    """Static table (no download toolbar). Row numbers start at `start` so paginated pages keep their position."""
    if rows:
        df = pd.DataFrame(rows)
        df.index = range(start, start + len(df))
        st.table(df)
    else:
        st.caption(empty)


def _time(t):
    return t if t else MISSING


def _range(lo, hi):
    if lo is None and hi is None:
        return MISSING
    return f"{lo if lo is not None else MISSING} – {hi if hi is not None else MISSING}"


def _lab_rows(rows):
    return [{"Time (shifted)": _time(l["charttime"]),
             "Test": l["label"] or f"item {l['itemid']} (no label in d_labitems)",
             "Specimen": l["fluid"] or "",
             "Result (as recorded)": l["value"] if l["value"] is not None else "no value recorded",
             "Unit": l["valueuom"] if l["valueuom"] is not None else "",
             "Reference range (as recorded)": _range(l["ref_range_lower"], l["ref_range_upper"]),
             "Flag (as recorded)": l["flag"] if l["flag"] else "no flag recorded",
             "Priority": l["priority"] or "",
             "Comment (as recorded)": l["comments"] or "",
             "Source": f"hosp_labevents row {l['source_row']} · labevent_id {l['source_labevent_id']}"} for l in rows]


def _lab_panel(fetch_tests, fetch_page, key, empty):
    """Test filter + pagination over a lab-record source. Shows the total so nothing is silently truncated."""
    tests = fetch_tests()
    if not tests:
        st.caption(empty)
        return
    by_item = {t["itemid"]: t for t in tests}
    item = st.selectbox("Filter by test", [None] + list(by_item), key=f"{key}_test",
                        format_func=lambda i: "All tests" if i is None else
                        f"{by_item[i]['label'] or 'item ' + str(i)} · {by_item[i]['fluid'] or ''} · {by_item[i]['records']} record(s)")
    total = by_item[item]["records"] if item is not None else sum(t["records"] for t in tests)
    pages = max(1, -(-total // LAB_PAGE))
    page = st.number_input(f"Page (1–{pages}, {LAB_PAGE} records per page)", min_value=1, max_value=pages, value=1, step=1,
                           key=f"{key}_page_{item}")
    res = fetch_page(item, LAB_PAGE, (int(page) - 1) * LAB_PAGE)
    st.caption(f"{res['total']} lab record(s){' for this test' if item is not None else ''}; showing "
               f"{res['offset'] + 1 if res['rows'] else 0}–{res['offset'] + len(res['rows'])}, oldest first. "
               "Missing times are listed last.")
    _table(_lab_rows(res["rows"]), empty=empty, start=res["offset"] + 1)


def _audit_sink(store):
    """Write MIMIC access decisions to the AskNone audit log (opaque test IDs only, never record values). Repeated
    identical 'allowed' reads in one session are logged once; denials are always logged."""
    seen = st.session_state.setdefault("mimic__audit_seen", set())

    def sink(action, outcome, staff_id, actor, test_patient_id, test_encounter_id):
        key = (staff_id, action, outcome, test_patient_id, test_encounter_id)
        if outcome == "allowed" and key in seen:
            return
        seen.add(key)
        try:
            store.audit(None, None, None, actor, f"mimic.{outcome}",
                        {"action": action, "test_patient_id": test_patient_id, "test_encounter_id": test_encounter_id})
        except Exception:
            pass   # an audit-write failure must not expose or block anything else; the read decision was already made
    return sink


def _identity(policy):
    """The session's self-asserted staff ID, or None (and the chooser is shown)."""
    st.caption("⚠️ " + access.IDENTITY_NOTICE)
    staff = dict(policy.staff())
    current = st.session_state.get(IDENTITY_KEY)
    if current and current not in staff:            # removed from the policy since the session started
        clear_section_state()
        current = None
    if current:
        c1, c2 = st.columns([4, 1])
        c1.markdown(f"Acting as **{staff[current]}** (`{current}`) · self-asserted test identity, not authenticated")
        c2.button("End test session", key="mimic_end_session", on_click=clear_section_state)
        return current
    choice = st.selectbox("Test staff identity (self-asserted, not authenticated)", list(staff), index=None,
                          format_func=lambda s: f"{staff[s]} ({s})", key="mimic_identity_choice",
                          placeholder="Choose a test staff identity…")

    def _start():
        chosen = st.session_state.get("mimic_identity_choice")
        clear_section_state()
        if chosen in staff:
            st.session_state[IDENTITY_KEY] = chosen

    st.button("Start test session", key="mimic_start_session", disabled=choice is None, on_click=_start)
    st.info("No MIMIC record is shown until a test staff identity is chosen. Each identity sees only the test patients or "
            "admissions it is granted in the access policy.")
    return None


def render(store, safe_send):
    st.warning("**" + mimic.BANNER + "**", icon="⚠️")
    try:
        reader = MimicReader()
    except MimicUnavailable as exc:
        st.error(str(exc))
        return
    st.subheader("MIMIC-IV Demo test data (internal staff view)")
    st.caption(mimic.DATES_NOTE + " Records are addressed by opaque test IDs and shown exactly as recorded. Nothing here is "
               "current status or clinical guidance, AskNone does not interpret any value, and none of it is ever sent to an "
               "AI model. Tables cannot be downloaded.")
    try:
        policy = AccessPolicy.from_env()
    except PolicyError as exc:
        st.error(f"The MIMIC access policy is invalid, so access is denied to everyone: {exc}")
        return
    if policy is None:
        st.error("No MIMIC access policy is configured (set ASKNONE_MIMIC_ACCESS_FILE; see MIMIC_IMPORT_GUIDE.md), so access "
                 "is denied to everyone.")
        return
    staff_id = _identity(policy)
    if not staff_id:
        return
    try:
        scoped = ScopedMimicReader(reader, policy, staff_id, audit=_audit_sink(store))
    except AccessDenied as exc:
        clear_section_state()
        st.error(str(exc))
        return
    _records(store, scoped, safe_send)


def _records(store, scoped, safe_send):
    patients = scoped.list_patients()
    by_id = {p["test_patient_id"]: p for p in patients}
    s = scoped.scope_summary()
    st.caption(f"Authorised scope: {s['patients']} whole test patient(s) and {s['encounters']} individual admission(s); "
               f"{len(by_id)} test patient(s) visible.")
    if not by_id:
        st.info("This identity has no authorised test patients.")
        return

    # Exact-ID lookup (patient or encounter). Runs as a callback so it can set the selectors before they are drawn.
    def _lookup():
        res = scoped.find(st.session_state.get("mimic_lookup", ""))
        st.session_state["mimic_lookup_status"] = res["status"]
        if res["status"] == "found":
            st.session_state["mimic_patient"] = res["test_patient_id"]
            if res["test_encounter_id"]:
                st.session_state[f"mimic_enc_{res['test_patient_id']}"] = res["test_encounter_id"]

    l1, l2 = st.columns([4, 1])
    l1.text_input("Find by exact test ID (MIMIC-P-… or MIMIC-E-…)", key="mimic_lookup", placeholder="e.g. MIMIC-P-001")
    l2.button("Find", key="mimic_find", on_click=_lookup)
    status = st.session_state.pop("mimic_lookup_status", None)
    if status == "empty":
        st.warning("Enter a test patient ID (MIMIC-P-…) or test admission ID (MIMIC-E-…).")
    elif status == "invalid":
        st.warning("That is not a test ID. Use the full ID, for example MIMIC-P-001 or MIMIC-E-0001. Partial or "
                   "approximate matches are never used.")
    elif status == "no_match":
        st.error(access.NO_MATCH)

    # A selection that is not in this identity's scope (stale, or planted into the session) is dropped and audited.
    planted = st.session_state.get("mimic_patient")
    if planted is not None and planted not in by_id:
        st.session_state.pop("mimic_patient", None)
        try:
            scoped.patient(planted)             # records the denial in the audit log
        except (AccessDenied, KeyError):
            pass
        st.error("That test patient is not in your authorised scope.")

    def p_label(pid):
        p = by_id.get(pid)
        if p is None:                       # never label (or reveal anything about) an ID outside the scope
            return str(pid)
        n = p["admissions"]
        return (f"{pid} · {p['gender'] or 'sex not recorded'} · anchor age {p['anchor_age'] or MISSING} · "
                f"{n} admission{'s' if n != 1 else ''}{' (granted individually)' if p['scope'] == 'encounter' else ''}")

    tpid = st.selectbox("Test patient", list(by_id), index=None, format_func=p_label, placeholder="Choose a test patient…",
                        key="mimic_patient")
    if not tpid:
        st.info(f"{len(by_id)} authorised de-identified test patient(s). Choose one, or find one by its exact test ID.")
        return
    try:
        prof = scoped.patient(tpid)
        encs = scoped.encounters(tpid)
    except (AccessDenied, KeyError):
        st.error("That test patient is not in your authorised scope.")
        return
    has_patient_scope = scoped.has_patient_scope(tpid)
    if not encs:
        st.info("No hospital admissions are recorded for this test patient in the demo data.")
        if has_patient_scope:
            _unlinked(scoped, tpid)
        return
    enc_by = {e["test_encounter_id"]: e for e in encs}
    ekey = f"mimic_enc_{tpid}"
    if st.session_state.get(ekey) is not None and st.session_state[ekey] not in enc_by:
        st.session_state.pop(ekey, None)
        st.error("That admission is not in your authorised scope for this test patient.")
    teid = st.selectbox("Historical admission (encounter)", list(enc_by), key=ekey,
                        format_func=lambda e: str(e) if e not in enc_by else
                        f"{e} · admitted {enc_by[e]['admittime'] or MISSING} · {enc_by[e]['admission_type'] or 'type ' + MISSING}")
    try:
        enc = scoped.encounter(tpid, teid)
    except (AccessDenied, PermissionError, KeyError):
        st.error("That admission is not in your authorised scope for this test patient.")
        return

    st.markdown(f"#### {teid} · historical admission of {tpid}")
    a, b, c = st.columns(3)
    a.markdown(f"**Admitted:** {_time(enc['admittime'])}  \n**Admission type:** {enc['admission_type'] or MISSING}"
               f"  \n**Admitted from:** {enc['admission_location'] or MISSING}")
    b.markdown(f"**Discharged:** {_time(enc['dischtime'])}  \n**Discharged to:** {enc['discharge_location'] or MISSING}"
               f"  \n**ED registration / departure:** {enc['edregtime'] or 'none recorded'} / {enc['edouttime'] or 'none recorded'}")
    c.markdown(f"**Sex:** {prof['gender'] or MISSING} · **anchor age:** {prof['anchor_age'] or MISSING}"
               f"  \n**Anchor year group:** {prof['anchor_year_group'] or MISSING}"
               f"  \n**Admissions visible to you:** {len(encs)}")

    names = ["Journey (chronological)", "Ward / unit transfers", "Services", "ICU stays", "Lab records",
             "Other event counts", "Records without an admission", "Provenance"]
    tabs = st.tabs(names)
    with tabs[0]:
        st.caption("Administrative timeline from admissions, transfers, services and ICU stays, ordered by the source "
                   "timestamps. Historical, not current. Events with a missing time are listed last and marked.")
        _table([{"Time (shifted)": e["time"] if e["time_status"] == "recorded" else
                 (f"{e['time']} (unreadable time)" if e["time_status"] == "unparseable" else "time not recorded"),
                 "Event": e["event"], "Detail": e["detail"] or "",
                 "Source": f"{e['source_table']} row {e['source_row']}" + (f" · {e['source_key']}" if e["source_key"] else "")}
                for e in scoped.journey(tpid, teid)])
    with tabs[1]:
        _table([{"In (shifted)": _time(t["intime"]), "Out (shifted)": _time(t["outtime"]),
                 "Event": t["eventtype"] or MISSING, "Care unit": t["careunit"] or MISSING,
                 "Source": f"hosp_transfers row {t['source_row']} · transfer_id {t['source_transfer_id']}"}
                for t in scoped.transfers(tpid, teid)])
    with tabs[2]:
        _table([{"Time (shifted)": _time(s_["transfertime"]), "Previous service": s_["prev_service"] or "",
                 "Service": s_["curr_service"] or MISSING, "Source": f"hosp_services row {s_['source_row']}"}
                for s_ in scoped.services(tpid, teid)])
    with tabs[3]:
        _table([{"In (shifted)": _time(i["intime"]), "Out (shifted)": _time(i["outtime"]),
                 "First unit": i["first_careunit"] or MISSING, "Last unit": i["last_careunit"] or MISSING,
                 "Source": f"icu_icustays row {i['source_row']} · stay_id {i['source_stay_id']}"}
                for i in scoped.icu_stays(tpid, teid)],
               empty="No ICU stay recorded for this admission.")
    with tabs[4]:
        st.caption("Historical MIMIC-IV lab records for this admission, exactly as recorded: result text, unit, reference "
                   "range and flag are copied from hosp_labevents without calculation or interpretation. 'No flag recorded' "
                   "does not mean the result was normal. De-identified, historical, not current. Never sent to an AI model.")
        _lab_panel(lambda: scoped.lab_tests(tpid, teid),
                   lambda item, lim, off: scoped.lab_records(tpid, teid, itemid=item, limit=lim, offset=off),
                   key=f"mimic_lab_{teid}", empty="No lab records linked to this admission.")
    with tabs[5]:
        st.caption("Counts only. Diagnoses, medications and charted observations are not displayed by AskNone.")
        _table([{"Record type": e["label"], "Rows for this admission": e["count"], "Source table": e["source_table"]}
                for e in scoped.event_counts(tpid, teid)])
    with tabs[6]:
        if has_patient_scope:
            _unlinked(scoped, tpid)
        else:
            st.caption("You are authorised for individual admissions of this test patient only, so records that are not "
                       "tied to an admission are not shown.")
    with tabs[7]:
        info = scoped.dataset_info()
        run = info["last_run"] or {}
        st.markdown(f"**Dataset:** {mimic.DATASET} v{mimic.VERSION} · [{mimic.SOURCE_URL}]({mimic.SOURCE_URL}) · licence: "
                    f"{mimic.LICENCE}  \n**Last import:** run `{run.get('run_id', '?')}` · {run.get('finished_at', '?')} · "
                    f"status {run.get('status', '?')}")
        st.markdown(f"**Source identifiers of this record (internal traceability only):** subject_id "
                    f"`{prof['source_subject_id']}` (hosp_patients row {prof['source_row']}) · hadm_id `{enc['source_hadm_id']}` "
                    f"(hosp_admissions row {enc['source_row']}). Never use these as login credentials or accept them from a chat.")
        _table([{"Table": f["table_name"], "File": f["rel_path"], "Rows": f["row_count"], "Checksum": f["checksum_status"],
                 "SHA256": f["sha256"][:16] + "…"} for f in info["files"]])

    _coordination_case(store, scoped, tpid, teid, safe_send)


def _unlinked(scoped, tpid):
    st.caption("Source rows of this test patient that carry no hadm_id: for example emergency-department visits that did "
               "not lead to an admission, and outpatient lab tests. They are valid records, not errors.")
    st.markdown("**Transfers without an admission**")
    _table([{"In (shifted)": _time(t["intime"]), "Out (shifted)": _time(t["outtime"]), "Event": t["eventtype"] or MISSING,
             "Care unit": t["careunit"] or MISSING,
             "Source": f"hosp_transfers row {t['source_row']} · transfer_id {t['source_transfer_id']}"}
            for t in scoped.transfers_without_admission(tpid)], empty="None recorded.")
    st.markdown("**Lab records without an admission**")
    _lab_panel(lambda: scoped.lab_tests_without_admission(tpid),
               lambda item, lim, off: scoped.labs_without_admission(tpid, itemid=item, limit=lim, offset=off),
               key=f"mimic_unlinked_lab_{tpid}", empty="None recorded.")


def _coordination_case(store, scoped, tpid, teid, safe_send):
    st.markdown("---")
    st.markdown("#### Coordination test case for this encounter")
    st.caption("Connects this historical encounter to AskNone's normal conversation and request workflow. The test case holds no "
               "MIMIC data: appointment, insurance, bill and doctor-update fields stay empty, so the concierge says they are "
               "missing and routes to a person. Use only fabricated messages in it.")
    existing = link.link_for_encounter(store, teid)
    if existing:
        pid = existing["patient_id"]
        p = store.get_patient(pid)
        st.success(f"Test case **{pid}** ({p['name']}) · stage {p['stage']} of 8 · created by {existing['created_by']} "
                   f"{existing['created_at'][:16].replace('T', ' ')} UTC")
        st.caption("Test cases have no patient sign-in (they have no registered mobile number), so they are driven from here: "
                   "send a synthetic scenario message as the test patient, then continue in the Staff console. "
                   "The patient-facing chat is only reachable by a signed-in patient.")
        with st.expander("Send a synthetic scenario message to this test case", expanded=True):
            st.caption(scen.LABEL)
            opts = {f"{s['category']} · {s['steps'][0]['text']}": s for s in scen.SCENARIOS if not s.get("role")}
            choice = st.selectbox("Scenario", list(opts), index=None, key=f"scen_{pid}", placeholder="Choose a synthetic scenario…")
            if choice and st.button("Send as the patient", key=f"scen_send_{pid}"):
                conv_id = store.conversation_to_open(pid, "patient", None)
                res = safe_send(p, conv_id, opts[choice]["steps"][0]["text"], "patient", None)
                if res:
                    st.success("Sent. " + (f"Request {res['handoff_id']} opened for staff. " if res.get("handoff_id") else "")
                               + "Continue in the Staff console.")
    else:
        stage = st.selectbox("Journey stage for this test scenario (chosen by you, not taken from the historical record)",
                             list(range(1, 9)), index=None, format_func=lambda n: f"{n} · {JOURNEY_STAGES[n - 1]}",
                             key=f"case_stage_{teid}", placeholder="Choose a stage…")
        st.caption(f"The test case is recorded as created by {scoped.actor}.")
        if st.button("Create coordination test case", key=f"case_create_{teid}", disabled=stage is None):
            try:
                pid, _ = link.link_encounter(store, scoped, tpid, teid, int(stage), scoped.actor)
                st.success(f"Test case {pid} created.")
                st.rerun()
            except (ValueError, PermissionError, KeyError) as exc:
                st.error(str(exc))
