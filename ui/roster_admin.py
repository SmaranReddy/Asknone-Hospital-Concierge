"""Roster section (ADR-012): who is on duty per team now, upcoming shifts, and supervisor changes. Renders only; every
read and change goes through StaffScope."""
from datetime import datetime, time, timedelta, timezone

import streamlit as st

from asknone_hospital.roster import RosterError


def render(staff, staff_auth):
    st.subheader("Roster and on-duty coverage")
    st.caption("Times are UTC. A team with no roster entries falls back to its configured contact; a team with entries but nobody "
               "on duty is shown as uncovered: requests stay in the team queue and escalate along the chain.")
    now = staff.now()                     # the coordination clock (ADR-016): simulation time in a synthetic demo
    cov = staff.roster_coverage(now)
    st.dataframe([{"Team": c["team"], "On duty now": ", ".join(c["on_duty"]) or "—",
                   "Basis": {"roster": "roster", "configured_contact": "configured contact (no roster)",
                             "nobody_on_duty": "UNCOVERED"}[c["basis"]]} for c in cov], hide_index=True, width="stretch")
    shifts = staff.roster_shifts(now)
    if shifts:
        st.markdown("**Shifts in the next 24 hours**")
        st.dataframe([{"Shift": s["id"], "Team": s["team"], "Staff": s["staff_id"], "Role": s["role"], "Starts": s["starts_at"],
                       "Ends": s["ends_at"], "Source": s["source"]} for s in shifts], hide_index=True, width="stretch")
    if not staff.can("roster.manage"):
        return
    with st.expander("Add a shift"):
        accounts = {f"{a.display_name} · {a.staff_id}": a for a in staff_auth.list_accounts() if a.teams}
        who = st.selectbox("Staff member", list(accounts), key="roster_who")
        acct = accounts.get(who)
        team = st.selectbox("Team", list(acct.teams) if acct else [], key="roster_team")
        day = st.date_input("Date (UTC)", value=now.date(), key="roster_day")
        start = st.time_input("Start (UTC)", value=time(8, 0), key="roster_start")
        hours = st.number_input("Hours", min_value=1, max_value=24, value=12, key="roster_hours")
        role = st.selectbox("Role", ["primary", "backup"], key="roster_role")
        if st.button("Add shift", key="roster_add") and acct:
            starts = datetime.combine(day, start, tzinfo=timezone.utc)
            try:
                staff.add_shift(acct.staff_id, team, starts, starts + timedelta(hours=int(hours)), role)
                st.rerun()
            except RosterError as exc:
                st.error(str(exc))
    with st.expander("Mark someone unavailable (cancel a shift)"):
        sid = st.number_input("Shift number", min_value=0, value=0, key="roster_cancel_id")
        reason = st.text_input("Reason", key="roster_cancel_reason")
        if st.button("Cancel shift", key="roster_cancel"):
            try:
                st.rerun() if staff.cancel_shift(int(sid), reason) else st.error("No such active shift.")
            except RosterError as exc:
                st.error(str(exc))
    if staff_auth.demo and st.button("Seed today's demo roster (08:00-20:00 UTC)", key="roster_seed"):
        staff.seed_demo_roster(now)
        st.rerun()
