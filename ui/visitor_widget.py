"""'Contact the hospital' front-door widget: the first thing a visitor sees, before choosing a patient record."""
import streamlit as st

from asknone_hospital import visitor
from asknone_hospital.memory import llm_enabled

KEY = "visitor_chat"
QUICK = [("Directions", "How do I get to the hospital?"), ("Book an appointment", "I want to book an appointment"),
         ("Billing question", "I have a question about my bill"), ("Talk to someone", "I want to talk to a person")]
OPENING = ("Hello, I am the hospital's AI assistant. I can help with directions and with reaching the right person. "
           "Please do not share personal or medical details here.")


def render(compact: bool = False) -> None:
    """compact=True is the small floating-widget version (no card, wrapped pills, short heading)."""
    chat = st.session_state.setdefault(KEY, [{"role": "assistant", "content": OPENING}])
    box = st.container(key="visitor-compact") if compact else st.container(border=True, key="visitor_widget")
    with box:
        if compact:
            st.markdown("<div class='an-vgreet'>Hey there!<div class='sub'>How can I help you today?</div></div>", unsafe_allow_html=True)
            st.markdown("<div class='an-vnote'>In an emergency, call your local emergency number or go to the nearest emergency "
                        "department. This assistant is not for emergencies or medical advice.</div>", unsafe_allow_html=True)
        else:
            st.markdown("### Contact the hospital")
            st.markdown("**In an emergency call your local emergency number or go to the nearest emergency department.** "
                        "This assistant is not for emergencies or medical advice.")
        pending = None
        if not (compact and len(chat) > 1):      # in the small widget the quick questions disappear once the chat has started
            with st.container(key="visitor-chips" if compact else "visitor-chips-wide"):
                cols = st.columns(len(QUICK))
                for col, (label, text) in zip(cols, QUICK):
                    if col.button(label, key=f"vq_{label}", width="content" if compact else "stretch"):
                        pending = text
        for m in chat:
            with st.chat_message(m["role"], avatar=":material/auto_awesome:" if m["role"] == "assistant" else ":material/person:"):
                st.write(m["content"])
        typed = st.chat_input("Ask the hospital a question…", key="visitor_input")
        text = pending or typed
        if text:
            out = visitor.answer(text, chat)
            chat.append({"role": "user", "content": text})
            chat.append({"role": "assistant", "content": out["reply"]})
            st.rerun()            # re-draw so the new exchange sits above the composer, in order
        st.caption(("Answers are written by an AI model within fixed rules. " if llm_enabled()
                    else "AI model is switched off in this demo, so answers are fixed and rule-based. ")
                   + "Demo with synthetic data.")
