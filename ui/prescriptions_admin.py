"""Prescriptions section of the Staff console (doctors only): pick a patient, record a medicine with the instructions exactly as the
patient should read them, see and stop existing entries. MOCK data in this prototype. Renders only; every read and change goes
through StaffScope (prescriptions.write, doctor role). The patient chat reads these back verbatim and never changes or explains them."""
import streamlit as st


def render(staff):
    st.markdown("### Prescriptions (doctor-recorded, demo)")
    st.caption("Only a doctor records medicines. The assistant shows the patient exactly what is recorded here and never prescribes, "
               "changes or explains a medicine. Every entry and stop is audited.")
    if not staff.can("prescriptions.write"):
        st.info("Only a signed-in doctor can record prescriptions.")
        return
    patients = {f"{p['name']} · {p['id']}": p["id"] for p in staff.prescribable_patients()}
    pid = patients.get(st.selectbox("Patient", list(patients), key="rx_patient"))
    if not pid:
        return
    medicine = st.text_input("Medicine and strength (e.g. Atorvastatin 20 mg)", key="rx_medicine", max_chars=120)
    instructions = st.text_area("Instructions, exactly as the patient should read them (dose, times, with food, duration)",
                                key="rx_instructions", max_chars=500, height=80)
    st.caption(f"Recording as {staff.principal.label}")
    if st.button("Record prescription", key="rx_add", type="primary"):
        try:
            staff.prescribe(pid, medicine, instructions)
            st.success(f"Recorded {medicine.strip()} for {pid}.")
        except ValueError as exc:
            st.error(str(exc))
    rows = staff.list_prescriptions(pid)
    if rows:
        st.dataframe([{"No.": r["id"], "Medicine": r["medicine"], "Instructions": r["instructions"], "Prescribed by": r["prescribed_by_name"],
                       "Date": str(r["prescribed_at"])[:10], "Status": r["status"]} for r in rows], hide_index=True, width="stretch")
        for r in rows:
            if r["status"] == "ACTIVE" and st.button(f"Stop {r['medicine']} (No. {r['id']})", key=f"rx_stop_{r['id']}"):
                st.rerun() if staff.stop_prescription(r["id"]) else st.error(staff.last_error)
    else:
        st.info("No medicines recorded for this patient yet.")
