"""'Contact the hospital' front-door widget: the first thing a visitor sees, before choosing a patient record."""
import re

import streamlit as st
import streamlit.components.v1 as components

from asknone_hospital import self_service, visitor
from asknone_hospital.memory import llm_enabled
from . import components as c, feedback

KEY = "visitor_chat"
QUICK = [("Directions", "How do I get to the hospital?"), ("Book an appointment", "I want to book an appointment"),
         ("Billing question", "I have a question about my bill"), ("Talk to someone", "I want to talk to a person")]
OPENING = ("Hello, I'm the hospital's AI assistant. How can I help you today? I can help with directions and with reaching the right person. "
           "Please don't share personal or medical details here.")
OPENING_SELF_SERVICE = ("Hello, I'm the hospital's AI assistant. Tell me what's troubling you and I'll tell you which doctor to see. I can also help with prices, visiting hours "
                        "and directions. Please don't share names, numbers or records here.")


def render(compact: bool = False, split: bool = False, on_sign_in=None) -> None:
    """compact=True is the small floating-widget version (no card, wrapped pills, short heading).
    split=True (the website's glass panel) draws into the signed-in chat's containers: greeting + messages scroll in "an-msgs",
    the composer is pinned in "an-composer", so a new visitor gets the same window (and the Service Journey beside it)."""
    chat = st.session_state.setdefault(KEY, [{"role": "assistant", "content": OPENING_SELF_SERVICE if self_service.on_request() else OPENING}])
    box = (st.container(key="an-msgs") if split else st.container(key="visitor-compact") if compact
           else st.container(border=True, key="visitor_widget"))
    with box:
        if split:
            sub = "<div class='sub'>Welcome to AskNone Hospital. How can I help you today?</div>" if len(chat) == 1 else ""
            st.markdown(f"<div class='an-glass'></div><div class='an-glass-greeting'>Hey there!{sub}</div>", unsafe_allow_html=True)
        elif compact:
            st.markdown("<div class='an-vgreet'>Hey there!<div class='sub'>How can I help you today?</div></div>", unsafe_allow_html=True)
        if split:
            pass      # the website's glass panel shows no emergency note
        elif compact:
            st.markdown("<div class='an-vnote'>In an emergency, call your local emergency number or go to the nearest emergency "
                        "department. This assistant is not for emergencies or medical advice.</div>", unsafe_allow_html=True)
        else:
            st.markdown("### Contact the hospital")
            st.markdown("**In an emergency call your local emergency number or go to the nearest emergency department.** "
                        "This assistant is not for emergencies or medical advice.")
        pending = None
        small = compact or split
        if not split and not (small and len(chat) > 1):      # no suggested questions in the website's glass panel; in the small widget they disappear once the chat has started
            with st.container(key="visitor-chips" if small else "visitor-chips-wide"):
                cols = st.columns(len(QUICK))
                for col, (label, text) in zip(cols, QUICK):
                    if col.button(label, key=f"vq_{label}", width="content" if small else "stretch"):
                        pending = text
        for i, m in enumerate(chat):
            with st.chat_message(m["role"], avatar=":material/auto_awesome:" if m["role"] == "assistant" else ":material/person:"):
                if split:      # same meta line as the signed-in chat (its class styles the bubble); the anchor is a journey jump target
                    anchor = f'<span class="an-anchor" data-mid="{i}"></span>' if m["role"] == "user" else ""
                    st.markdown(anchor + c.msg_meta("patient" if m["role"] == "user" else "ai", "You" if m["role"] == "user" else "AskNone", None),
                                unsafe_allow_html=True)
                st.write(m["content"])
        # the open chat covers the page's own Sign in button on an iPad, so the reply that asks for it brings one
        if on_sign_in and len(chat) > 1 and re.search(r"\bsign in\b|साइन इन", chat[-1]["content"], re.I) and st.button("Sign in", key="visitor_sign_in"):
            on_sign_in()
    with st.container(key="an-composer") if split else box:
        typed = st.chat_input("Ask the hospital a question…", key="visitor_input")
        text = pending or typed
        if text:
            out = visitor.answer(text, chat)
            chat.append({"role": "user", "content": text})
            chat.append({"role": "assistant", "content": out["reply"], "status": out["status"]})
            st.rerun()            # re-draw so the new exchange sits above the composer, in order
        if compact and len(chat) > 1:       # keep the newest message in view: the widget window scrolls, so scroll it to the end
            components.html("<script>try{var w=window.parent.document.querySelector('.st-key-model-widget');if(w)setTimeout(function(){w.scrollTop=w.scrollHeight;},150);}catch(e){}</script>", height=0)
    with box:
        st.caption(("Answers are written by an AI model within fixed rules. " if llm_enabled()
                    else "AI model is switched off in this demo, so answers are fixed and rule-based. ")
                   + "Demo with synthetic data.")
        feedback.render("visitor_widget", "visitor")
