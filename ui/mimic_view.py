"""Internal staff view of the MIMIC-IV Demo (de-identified, historical) records - read-only, behind ASKNONE_MIMIC_DB_PATH.

Shows a test patient's historical admissions, transfers, services, ICU stays and lab/event REFERENCES with provenance. It never
shows lab values, flags, diagnoses or medications, never presents the data as current, and never passes it to an LLM.
A test encounter can be connected to the coordination workflow through a test case that holds no MIMIC data (mimic/link.py).
"""
import streamlit as st

from asknone_hospital import mimic
from asknone_hospital import synthetic_scenarios as scen
from asknone_hospital.constants import JOURNEY_STAGES
from asknone_hospital.mimic import link
from asknone_hospital.mimic.reader import MimicReader, MimicUnavailable


def _table(rows, empty="No records of this kind for this encounter.", drop=()):
    rows = [{k: v for k, v in r.items() if k not in drop} for r in rows]
    if rows:
        st.dataframe(rows, hide_index=True, width="stretch")
    else:
        st.caption(empty)


def render(store, safe_send, open_case):
    st.warning("**" + mimic.BANNER + "**", icon="⚠️")
    try:
        reader = MimicReader()
    except MimicUnavailable as exc:
        st.error(str(exc))
        return
    st.subheader("MIMIC-IV Demo test data (internal staff view)")
    st.caption(mimic.DATES_NOTE + " Records are addressed by opaque test IDs. Only references and counts are shown: no lab values, "
               "flags, diagnoses or medications, and nothing here is clinical guidance. None of it is ever sent to an AI model.")

    patients = reader.list_patients()
    by_id = {p["test_patient_id"]: p for p in patients}

    def p_label(pid):
        p = by_id[pid]
        return (f"{pid} · {p['gender'] or 'sex not recorded'} · anchor age {p['anchor_age'] or 'not recorded'} · "
                f"{p['admissions']} admission{'s' if p['admissions'] != 1 else ''}")

    tpid = st.selectbox("Test patient", list(by_id), index=None, format_func=p_label, placeholder="Choose a test patient…",
                        key="mimic_patient")
    if not tpid:
        st.info(f"{len(patients)} de-identified test patients are available. Choose one to see their historical hospital journey.")
        return
    prof = reader.patient(tpid)
    encs = reader.encounters(tpid)
    if not encs:
        st.info("This test patient has no hospital admissions in the demo data.")
        return
    enc_ids = [e["test_encounter_id"] for e in encs]
    enc_by = {e["test_encounter_id"]: e for e in encs}
    teid = st.selectbox("Historical admission (encounter)", enc_ids, key=f"mimic_enc_{tpid}",
                        format_func=lambda e: f"{e} · admitted {enc_by[e]['admittime'] or 'time not recorded'} · "
                                              f"{enc_by[e]['admission_type'] or 'type not recorded'}")
    enc = reader.encounter(tpid, teid)

    st.markdown(f"#### {teid} · historical admission of {tpid}")
    a, b, c = st.columns(3)
    a.markdown(f"**Admitted:** {enc['admittime'] or 'not recorded'}  \n**Admission type:** {enc['admission_type'] or 'not recorded'}"
               f"  \n**Admitted from:** {enc['admission_location'] or 'not recorded'}")
    b.markdown(f"**Discharged:** {enc['dischtime'] or 'not recorded'}  \n**Discharged to:** {enc['discharge_location'] or 'not recorded'}"
               f"  \n**ED registration:** {enc['edregtime'] or 'none recorded'}")
    c.markdown(f"**Sex:** {prof['gender'] or 'not recorded'} · **anchor age:** {prof['anchor_age'] or 'not recorded'}"
               f"  \n**Anchor year group:** {prof['anchor_year_group'] or 'not recorded'}"
               f"  \n**Admissions in demo data:** {len(encs)}")

    tabs = st.tabs(["Journey (chronological)", "Ward / unit transfers", "Services", "ICU stays", "Lab references",
                    "Other event counts", "Provenance"])
    with tabs[0]:
        st.caption("Administrative timeline assembled from admissions, transfers, services and ICU stays. Historical, not current.")
        _table([{"Time (shifted)": e["time"] or "not recorded", "Event": e["event"], "Detail": e["detail"] or "",
                 "Source": f"{e['source_table']} row {e['source_row']}"} for e in reader.journey(tpid, teid)])
    with tabs[1]:
        _table([{"In (shifted)": t["intime"] or "not recorded", "Out (shifted)": t["outtime"] or "not recorded",
                 "Event": t["eventtype"], "Care unit": t["careunit"] or "not recorded",
                 "Source": f"hosp_transfers row {t['source_row']}"} for t in reader.transfers(tpid, teid)])
    with tabs[2]:
        _table([{"Time (shifted)": s["transfertime"] or "not recorded", "Previous service": s["prev_service"] or "",
                 "Service": s["curr_service"] or "not recorded", "Source": f"hosp_services row {s['source_row']}"}
                for s in reader.services(tpid, teid)])
    with tabs[3]:
        _table([{"In (shifted)": i["intime"] or "not recorded", "Out (shifted)": i["outtime"] or "not recorded",
                 "First unit": i["first_careunit"], "Last unit": i["last_careunit"],
                 "Source": f"icu_icustays row {i['source_row']}"} for i in reader.icu_stays(tpid, teid)],
               empty="No ICU stay recorded for this admission.")
    with tabs[4]:
        st.caption("References only (first 200, in time order). Values, units, reference ranges and abnormal flags are deliberately "
                   "not shown: AskNone does not interpret results.")
        _table([{"Time (shifted)": l["charttime"] or "not recorded", "Test": l["label"] or f"item {l['itemid']}",
                 "Specimen": l["fluid"] or "", "Category": l["category"] or "",
                 "Source": f"hosp_labevents row {l['source_row']}"} for l in reader.lab_references(tpid, teid)],
               empty="No lab events linked to this admission.")
    with tabs[5]:
        st.caption("Counts only. The detailed clinical rows exist in the import database but are not displayed by AskNone.")
        _table([{"Record type": e["label"], "Rows for this admission": e["count"], "Source table": e["source_table"]}
                for e in reader.event_counts(tpid, teid)])
    with tabs[6]:
        info = reader.dataset_info()
        run = info["last_run"] or {}
        st.markdown(f"**Dataset:** {mimic.DATASET} v{mimic.VERSION} · [{mimic.SOURCE_URL}]({mimic.SOURCE_URL}) · licence: "
                    f"{mimic.LICENCE}  \n**Last import:** run `{run.get('run_id', '?')}` · {run.get('finished_at', '?')} · "
                    f"status {run.get('status', '?')}")
        st.markdown(f"**Source identifiers of this record (internal traceability only):** subject_id "
                    f"`{prof['source_subject_id']}` (hosp_patients row {prof['source_row']}) · hadm_id `{enc['source_hadm_id']}` "
                    f"(hosp_admissions row {enc['source_row']}). Never use these as login credentials or accept them from a chat.")
        _table([{"Table": f["table_name"], "File": f["rel_path"], "Rows": f["row_count"], "Checksum": f["checksum_status"],
                 "SHA256": f["sha256"][:16] + "…"} for f in info["files"]])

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
        st.button("Open the coordination chat for this test case", key=f"open_case_{pid}", type="primary",
                  on_click=open_case, args=(pid,))
        with st.expander("Send a synthetic scenario message to this test case"):
            st.caption(scen.LABEL)
            opts = {f"{s['category']} · {s['steps'][0]['text']}": s for s in scen.SCENARIOS if not s.get("role")}
            choice = st.selectbox("Scenario", list(opts), index=None, key=f"scen_{pid}", placeholder="Choose a synthetic scenario…")
            if choice and st.button("Send as the patient", key=f"scen_send_{pid}"):
                conv_id = store.conversation_to_open(pid, "patient", None)
                res = safe_send(p, conv_id, opts[choice]["steps"][0]["text"], "patient", None)
                if res:
                    st.success("Sent. " + (f"Request {res['handoff_id']} opened for staff. " if res.get("handoff_id") else "")
                               + "Open the coordination chat or the Staff console to continue.")
    else:
        stage = st.selectbox("Journey stage for this test scenario (chosen by you, not taken from the historical record)",
                             list(range(1, 9)), index=None, format_func=lambda n: f"{n} · {JOURNEY_STAGES[n - 1]}",
                             key=f"case_stage_{teid}", placeholder="Choose a stage…")
        staff = st.text_input("Your staff name", key=f"case_staff_{teid}")
        if st.button("Create coordination test case", key=f"case_create_{teid}", disabled=stage is None or not staff.strip()):
            try:
                pid, _ = link.link_encounter(store, reader, tpid, teid, int(stage), staff)
                st.success(f"Test case {pid} created.")
                st.rerun()
            except (ValueError, PermissionError, KeyError) as exc:
                st.error(str(exc))
