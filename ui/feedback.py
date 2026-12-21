"""Pilot feedback box: a thumbs rating and an optional comment, written to the pilot review log (asknone_hospital.pilot_log).
Shown only when ASKNONE_PILOT_LOG is set, so the demo and production screens are unchanged."""
import streamlit as st

from asknone_hospital import pilot_log


def render(where: str, key: str, compact: bool = False) -> None:
    if not pilot_log.path():
        return
    with (st.popover(" ", icon=":material/rate_review:", help="Give feedback") if compact else st.popover("Give feedback", width="content")):
        rating = st.feedback("thumbs", key=f"fb_rating_{key}")
        comment = st.text_area("What worked or did not?", key=f"fb_text_{key}", max_chars=600,
                               placeholder="Optional. Please do not type real personal or medical details: this is a test with made-up data.")
        if st.button("Send feedback", key=f"fb_send_{key}", width="stretch"):
            pilot_log.record("feedback", where=where, rating=None if rating is None else ("up" if rating == 1 else "down"),
                             comment=(comment or "").strip())
            st.success("Thank you. Your feedback was saved.")
