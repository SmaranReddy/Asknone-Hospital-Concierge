"""Hospital configuration section (ADR-010): view the served version, propose, approve, activate, roll back.

Every action goes through config_registry.Registry with the signed-in StaffScope; this screen only renders.
"""
import json

import streamlit as st

from asknone_hospital import config_registry, hospital_config


def render(staff, store):
    reg = config_registry.Registry(store)
    st.subheader("Hospital configuration")
    mode = config_registry.source()
    h = store.hospital
    st.markdown(f"**Serving:** `{h.hospital_id}` version `{h.config_version}` · fingerprint `{h.fingerprint[:16]}` · source **{mode}**")
    if mode == "file":
        st.warning("This process serves the manifest FILE (development). Its approval block is self-declared and is not "
                   "authorisation. Versions activated below are served when ASKNONE_CONFIG_SOURCE=registry (required in production).")
    active = reg.active()
    if active:
        st.caption(f"Registry active version `{active['fingerprint'][:16]}` · activated by {active['staff_label']} "
                   f"({active['provider']}) at {active['activated_at']}" + (f" · reason: {active['reason']}" if active["reason"] else ""))

    if staff.can("config.propose"):
        with st.expander("Propose a configuration change"):
            st.caption("Paste the complete manifest JSON. It is validated and the release-gate conformance suite runs on a throwaway "
                       "database; nothing changes for patients until an approver signs it and it is activated.")
            default = json.dumps(h.raw, indent=2, ensure_ascii=False)
            text = st.text_area("Manifest JSON", value=default, height=260, key="cfg_propose_text")
            note = st.text_input("What changes and why", key="cfg_propose_note")
            if st.button("Validate, gate and propose", key="cfg_propose"):
                try:
                    out = reg.propose(staff, json.loads(text), note)
                    (st.success if out["gate_passed"] else st.error)(
                        f"Proposed {out['fingerprint'][:16]} · gate {'PASSED' if out['gate_passed'] else 'FAILED'} · "
                        f"changed: {', '.join(out['changed_sections']) or 'nothing'}")
                    if not out["gate_passed"]:
                        st.dataframe(out["report"], hide_index=True, width="stretch")
                except ValueError as exc:            # invalid JSON, ConfigError (every problem listed) or RegistryError
                    st.error(str(exc))

    if not staff.can("config.view"):
        st.info("Viewing configuration history needs a configuration or auditor role.")
        return
    versions = reg.versions(staff)
    if not versions:
        st.info("No configuration has been proposed in this hospital's registry yet.")
    for v in versions:
        sensitive = sorted(set(v["changed_sections"]) & set(config_registry.SENSITIVE_SECTIONS))
        label = (f"{v['config_version']} · {v['fingerprint'][:12]} · {v['status']}{' · ACTIVE' if v['active'] else ''}"
                 f"{' · gate failed' if not v['gate_passed'] else ''}")
        with st.expander(label):
            st.markdown(f"Proposed by {v['proposed_by_label']} at {v['proposed_at']} · note: {v['proposal_note'] or '—'}")
            st.markdown(f"Changed sections: {', '.join(v['changed_sections']) or '—'}"
                        + (f"  \n**Affects safety, routing or data access:** {', '.join(sensitive)}" if sensitive else ""))
            for a in v["approvals"]:
                st.caption(f"{a['decision']} by {a['staff_label']} ({a['provider']}) at {a['decided_at']}: {a['note'] or ''}")
            fp = v["fingerprint"]
            if v["status"] == "PROPOSED" and staff.can("config.approve"):
                note = st.text_input("Review note (required to approve)", key=f"cfg_note_{fp}")
                a, b = st.columns(2)
                for col, label_, fn in ((a, "Approve", reg.approve), (b, "Reject", reg.reject)):
                    if col.button(label_, key=f"cfg_{label_.lower()}_{fp}"):
                        try:
                            fn(staff, fp, note)
                            st.rerun()
                        except ValueError as exc:
                            st.error(str(exc))
            if v["status"] == "APPROVED" and not v["active"] and staff.can("config.activate"):
                reason = st.text_input("Reason (e.g. rollback)", key=f"cfg_reason_{fp}")
                if st.button("Activate this version", key=f"cfg_activate_{fp}"):
                    try:
                        reg.activate(staff, fp, reason)
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
