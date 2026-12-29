"""Operations section (ADR-013): is every loop being closed? Renders StaffScope.ops_report (ops.view); counts only."""
import streamlit as st


def _fmt(summary):
    return "—" if not summary["n"] else f"median {summary['median_min']} min · p90 {summary['p90_min']} min (n={summary['n']})"


def render(staff):
    r = staff.ops_report()
    names = staff.staff_names()
    st.subheader("Operations: loop closure, SLAs and workload")
    st.caption(f"Hospital {r['hospital_id']} · configuration {r['config_fingerprint']} · computed {r['computed_at']} UTC. "
               "Counts, durations, teams and staff ids only; no patient text. All time: the Insights page uses the period you choose, "
               "with the same definitions (first acceptance, due-time-passed SLA population, reopened of resolved-at-least-once).")
    q, lc, esc = r["requests"], r["loop_closure"], r["escalation"]
    c = st.columns(4)
    c[0].metric("Open requests", q["open"])
    c[1].metric("Overdue (open)", q["overdue_open"])
    c[2].metric("Family-confirmed closures", f"{lc['family_confirmed']}/{lc['resolved']}")
    c[3].metric("Reopened", lc["reopened"])
    st.markdown(f"- **Time to accept:** {_fmt(r['time_to_accept'])}\n"
                f"- **Time to first staff reply:** {_fmt(r['time_to_first_staff_reply'])}\n"
                f"- **Time to resolve:** {_fmt(r['time_to_resolve'])}\n"
                f"- **SLA breached:** {esc['sla_breached']} · escalated up the chain: {esc['escalated_up_chain']} · "
                f"moved to a backup: {esc['reassigned_within_team']} · created with nobody on duty: {esc['unstaffed_on_creation']}\n"
                f"- **Repeat requests absorbed** (family asked again about an open issue): {r['repeat_requests_suppressed']}")
    st.markdown("**Open by team**")
    st.dataframe([{"Team": k, "Open": v} for k, v in r["workload"]["open_by_team"].items()] or [{"Team": "—", "Open": 0}],
                 hide_index=True, width="stretch")
    st.markdown("**Workload by person** (requests accepted, all time)")
    st.dataframe([{"Person": names.get(k, k), "Accepted": v} for k, v in r["workload"]["accepted_by_staff"].items()] or [{"Person": "—", "Accepted": 0}],
                 hide_index=True, width="stretch")
    st.caption(f"Handed from one team to another: {r['workload']['team_handoffs']} times")
    if r["data_unavailable_requests"]:
        st.markdown("**Questions routed because the data is not available to AskNone**")
        st.dataframe([{"Domain": k, "Requests": v} for k, v in r["data_unavailable_requests"].items()], hide_index=True, width="stretch")
    if r["adapter_health"]:
        st.markdown("**Data adapter reads in this process**")
        st.dataframe([{"Adapter/domain": k, **v} for k, v in r["adapter_health"].items()], hide_index=True, width="stretch")
