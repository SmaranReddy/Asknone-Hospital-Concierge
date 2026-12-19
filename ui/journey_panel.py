"""Service Journey panel: the right-hand side of the split AskNone widget (journeys and the system steps behind them)."""
import html

from asknone_hospital.journey_trace import build_trace, KNOWLEDGE

WRENCH = ('<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
          '<path d="M14.7 6.3a4 4 0 0 0-5.4 5l-6 6a1.6 1.6 0 0 0 2.3 2.3l6-6a4 4 0 0 0 5-5.4l-2.4 2.4-2-.6-.6-2z"/></svg>')
BOOK = ('<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M3 5.5C5.5 4.3 8.5 4.3 12 6c3.5-1.7 6.5-1.7 9-.5v13c-2.5-1.2-5.5-1.2-9 .5-3.5-1.7-6.5-1.7-9-.5z"/><path d="M12 6v13"/></svg>')

def journey_html(journeys: list) -> str:
    out = []
    for j in journeys:
        cur = " current" if j.get("current") else ""
        target = f"{j['msg_id']}" if j.get("msg_id") is not None else "top"
        out.append(f"<div class='an-jp-item go{cur}' data-mid='{target}' role='button' tabindex='0' title='Jump to this part of the chat'>"
                   f"<div class='an-jp-kind'>Journey</div><div class='an-jp-name'>{html.escape(j['title'])}</div></div>")
        for s in j["steps"]:
            out.append(f"<div class='an-jp-item step'><div class='an-jp-kind'>{html.escape(s['kind'])}</div>"
                       f"<div class='an-jp-name'>{BOOK if s['kind'] == KNOWLEDGE else WRENCH}{html.escape(s['label'])}</div></div>")
    return "<div class='an-jp'>" + "".join(out) + "</div>"


def render(store, conv_id, journeys=None) -> None:
    """journeys: an already built trace (the front-door visitor has no conversation in the store)."""
    import streamlit as st
    with st.container(key="journey-panel"):
        st.markdown("<div class='an-jp-h'>Service Journey</div>" + journey_html(journeys if journeys is not None else build_trace(store, conv_id)),
                    unsafe_allow_html=True)
