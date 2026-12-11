"""The patient/family concierge view (the first tab of app.py).

Presentation only: every action goes through the existing agent (``handle_message`` via the ``send`` callback) or the existing
Store methods. Nothing here changes the handoff state machine, memory rules, safety rules or the database schema.
"""
import json
from collections import defaultdict
from contextlib import nullcontext

import streamlit as st

from asknone_hospital.agent import _is_verified
from asknone_hospital.constants import DEMO_STAFF, JOURNEY_STAGES, OPEN_STATUSES
from asknone_hospital.memory import LABELS as MEM_LABELS
from asknone_hospital.seed import STAGE_TASKS

from . import components as c
from .i18n import STAGES_HI, UI_LANGS, status_label, t
from .suggestions import BOOKISH, MY_APPOINTMENT_CHIP, OFFER_CHIPS, resume_suggestions

AVATAR = {"assistant": ":material/auto_awesome:", "human": ":material/support_agent:", "system": ":material/info:", "patient": ":material/person:"}

# Suggested questions per journey stage: (English, Hindi or None, needs). Every text was checked against the existing agent
# (it is answered or routed, never "not understood"). Hindi is None where the current Hindi NLU does not recognise the request,
# so in Hindi mode that chip is simply not offered. "needs" hides a chip when the patient's record has no data for it.
STAGE_SUGGESTIONS = {
    1: [("I'd like to book a cardiology appointment", "मुझे कार्डियोलॉजी अपॉइंटमेंट बुक करना है", None),
        ("What should I bring for my visit?", "मुझे अपनी विज़िट के लिए क्या लाना है?", None),
        ("Can I get a second opinion?", None, None)],
    2: [("What should I bring for my visit?", "मुझे अपनी विज़िट के लिए क्या लाना है?", None),
        ("What is my insurance status?", "मेरा बीमा स्टेटस क्या है", "insurance_status"),
        ("We are travelling from another city and need a place to stay", None, None)],
    3: [("When will the doctor see us?", "कितना इंतज़ार करना होगा?", None),
        ("When will my test report be ready?", None, "diagnostics_note"),
        ("What is the current bill?", "अभी का बिल कितना है?", "running_bill_inr")],
    4: [("Can you share the doctor-approved plan summary?", None, None),
        ("What does the package estimate include?", None, "estimate_inr"),
        ("What is my insurance status?", "मेरा बीमा स्टेटस क्या है", "insurance_status")],
    5: [("What is the status of my cashless insurance approval?", "मेरा बीमा स्टेटस क्या है", "insurance_status"),
        ("Why is the running bill higher than the estimate?", "बिल अनुमान से ज़्यादा क्यों है?", "running_bill_inr"),
        ("How much deposit is needed?", "जमा राशि कितनी है", "deposit_inr")],
    6: [("Is there an update from the doctor today?", "क्या आज डॉक्टर की कोई अपडेट है?", None),
        ("Why is the running bill higher than the estimate?", "बिल अनुमान से ज़्यादा क्यों है?", "running_bill_inr"),
        ("What is my insurance status?", "मेरा बीमा स्टेटस क्या है", "insurance_status")],
    7: [("When will the discharge be ready?", "डिस्चार्ज कब तक होगा?", None),
        ("Is the final bill ready?", "फाइनल बिल तैयार है क्या?", "running_bill_inr"),
        ("Please arrange the medicines from the pharmacy", "फार्मेसी से दवाइयाँ कैसे मिलेंगी", None)],
    8: [("When is my next check-in?", None, None),
        ("Please show my discharge instructions", "मेरे डिस्चार्ज निर्देश दिखाइए", None),
        ("Can I book a follow-up video consultation?", None, None)],
}
TALK_TO_PERSON = ("I'd like to talk to a person", "मुझे किसी व्यक्ति से बात करनी है")
TOPIC_FOLLOWUPS = {
    "booking": [("A video consultation would be better", "वीडियो परामर्श बेहतर रहेगा"),
                ("Next week in the morning, please", None)],
}


def ui_lang() -> str:
    return UI_LANGS.get(st.session_state.get("ui_lang") or "English", "en")


def _stage_names(lang):
    return STAGES_HI if lang == "hi" else JOURNEY_STAGES


def _fmt_value(v, lang):
    if isinstance(v, bool):
        return t("yes", lang) if v else t("no", lang)
    if isinstance(v, dict):
        return "; ".join(f"{k}: {s}" for k, s in v.items())
    if isinstance(v, (list, tuple)):
        return ", ".join(str(x) for x in v)
    return str(v)


def _human_authors(store, patient_id, conv_id):
    """Who wrote each staff message, taken from the audit log written by Store.human_reply (actor = the replying staff member)."""
    by_body = defaultdict(list)
    for e in reversed(store.list_audit(2000, patient_id=patient_id)):          # oldest first, to match message order
        if e["event_type"] != "human.replied" or e["conversation_id"] != conv_id:
            continue
        try:
            body = json.loads(e["details"] or "{}").get("message")
        except (TypeError, ValueError):
            body = None
        if body:
            by_body[body].append(e["actor"])
    return by_body


# ------------------------------------------------------------------------------------------------ main entry point
def render(store, patient, conv_id, role, speaker, send, simple=False, plain=False):
    """plain=True (landing widget): plain chat, no suggestion chips, composer always pinned under the messages."""
    lang = ui_lang()
    pid = patient["id"]
    conv = store.get_conversation(conv_id)
    owner_mode = conv["owner_mode"]
    ctx = store.get_context(conv_id)
    memory = store.get_memory(pid)
    open_here = store.open_handoffs_for_conversation(conv_id)
    active_human = next((h for h in open_here if h["status"] == "HUMAN_ACTIVE"), None)
    pending = [h for h in open_here if h["status"] == "PENDING"]
    awaiting = None
    if ctx.get("awaiting_confirmation"):
        h = store.get_handoff(ctx["awaiting_confirmation"])
        if h and h["status"] == "RESOLVED" and not h.get("confirmed_at") and h["conversation_id"] == conv_id:
            awaiting = h

    if simple:   # minimal chat board: greeting + conversation + composer only (glass styling in ui/theme.py)
        first = patient["name"].split()[0]
        fresh = not plain and not store.list_messages(conv_id)     # empty conversation -> centred "new chat" layout, like Claude web
        with st.container(key="an-newchat" if fresh else "an-chat"):
            st.markdown("<div class='an-glass'></div>", unsafe_allow_html=True)
            # plain (landing widget): greeting + transcript live in one scrolling area ("an-msgs") and the composer in a sibling
            # container under it ("an-composer"), so the widget can pin the composer to the bottom of the chat column.
            msgs = st.container(key="an-msgs") if plain else None
            sub = "<div class='sub'>How can I help you today?</div>" if fresh or (plain and not store.list_messages(conv_id)) else ""
            with (msgs if msgs is not None else nullcontext()):
                st.markdown(f'<div class="an-glass-greeting{" fresh" if fresh else ""}">Hey! {c.esc(first)}{sub}</div>', unsafe_allow_html=True)
            _conversation(store, patient, conv_id, conv, role, speaker, send, lang, owner_mode, active_human, pending, open_here,
                          awaiting, ctx, simple=True, fresh=fresh, plain=plain, msgs=msgs)
        return

    # ---- header: eyebrow + language switch, greeting, identity strip
    head_l, head_r = st.columns([3, 1.1], vertical_alignment="bottom")
    with head_l:
        st.markdown(f"<div class='an-eyebrow'>AskNone concierge · {c.esc(patient['specialty'])}</div>", unsafe_allow_html=True)
    with head_r:
        st.segmented_control("Interface language", list(UI_LANGS.keys()), default="English", key="ui_lang",
                             label_visibility="collapsed", width="content")
    first = patient["name"].split()[0]
    hi_line = t("greeting_hi_line", lang, first=c.esc(first))
    st.markdown(f'<div class="greeting">Hi, {c.esc(first)}! How can I help you today?'
                + (f"<div style='font-size:.62em;margin-top:.35rem;color:var(--an-text-2)'>{hi_line}</div>" if hi_line else "")
                + "</div>", unsafe_allow_html=True)
    st.markdown(f"<p class='an-greet-sub'>{c.esc(t('greeting_sub', lang))}</p>", unsafe_allow_html=True)

    verified = _is_verified(patient, role, speaker)
    pref = memory.get("preferred_language") if verified else None
    lang_val = (f"{c.esc(pref['value'])} <small>· {c.esc(t('you_told_us', lang))}</small>" if pref
                else f"{c.esc(patient['language'])} <small>· {c.esc(t('on_record', lang))}</small>")
    stage_name = _stage_names(lang)[patient["stage"] - 1]
    st.markdown(c.identity_strip([
        (t("k_patient", lang), c.esc(patient["name"])),
        (t("k_id", lang), c.esc(pid)),
        (t("k_dept", lang), c.esc(patient["specialty"])),
        (t("k_stage", lang), f"{c.esc(t('stage_of', lang, n=patient['stage']))} <small>· {c.esc(stage_name)}</small>"),
        (t("k_lang", lang), lang_val),
    ]), unsafe_allow_html=True)

    chat_col, rail_col = st.columns([1.75, 1], gap="large")
    with chat_col:
        _conversation(store, patient, conv_id, conv, role, speaker, send, lang, owner_mode, active_human, pending, open_here, awaiting, ctx)
    with rail_col:
        with st.container(key="rail"):
            _rail(store, patient, conv_id, role, speaker, lang, ctx, memory)


# ------------------------------------------------------------------------------------------------ conversation column
def _conversation(store, patient, conv_id, conv, role, speaker, send, lang, owner_mode, active_human, pending, open_here, awaiting, ctx,
                  simple=False, fresh=False, plain=False, msgs=None):
    pid = patient["id"]
    if simple:
        pass
    elif owner_mode == "HUMAN":
        who = active_human["accepted_by"] if active_human and active_human.get("accepted_by") else None
        st.markdown(c.status_line("human", t("st_human", lang, who=who) if who else t("st_human_generic", lang), t("conv_ref", lang, id=conv_id)),
                    unsafe_allow_html=True)
    elif pending:
        st.markdown(c.status_line("pending", t("st_pending", lang), t("conv_ref", lang, id=conv_id)), unsafe_allow_html=True)
    else:
        st.markdown(c.status_line("ai", t("st_ai", lang), t("conv_ref", lang, id=conv_id)), unsafe_allow_html=True)

    with (msgs if msgs is not None else nullcontext()):     # plain widget: everything above the composer scrolls together
        # handoff status cards (only for requests raised in THIS conversation)
        for h in ([] if simple else open_here):
            st.markdown(c.handoff_card(h, lang), unsafe_allow_html=True)
        queued = None
        if awaiting:
            if not simple:
                st.markdown(c.handoff_card(awaiting, lang, awaiting=True), unsafe_allow_html=True)
            yes_txt, no_txt = t("confirm_yes", lang), t("confirm_no", lang)
            b1, b2, _ = st.columns([1, 1.4, 1.2])
            if b1.button(yes_txt, key="confirm_yes", icon=":material/check:"):
                queued = yes_txt
            if b2.button(no_txt, key="confirm_no", icon=":material/undo:"):
                queued = no_txt

        # transcript
        messages = store.list_messages(conv_id)
        if not messages and not simple:
            st.markdown(c.empty_state(lang), unsafe_allow_html=True)
        authors = _human_authors(store, pid, conv_id)
        teams = {h["accepted_by"]: h["assigned_to"] for h in store.list_handoffs(patient_id=pid)
                 if h["conversation_id"] == conv_id and h.get("accepted_by")}
        family_label = conv.get("speaker_name") or t("family", lang)
        last_day = None
        for msg in messages:
            day = (msg["created_at"] or "")[:10]
            if day != last_day and not simple:
                st.markdown(c.day_separator(msg["created_at"], lang), unsafe_allow_html=True)
                last_day = day
            sender = msg["sender"]
            if sender == "patient":
                label = family_label if msg.get("sender_role") == "family" else t("you", lang)
                name, kind, extra = "user", "patient", ""
            elif sender == "human":
                queue = authors.get(msg["body"])
                author = queue.pop(0) if queue else None
                label, name, kind, extra = author or t("staff", lang), "assistant", "human", (teams.get(author) if author else "") or t("staff", lang)
                if not author:
                    extra = ""
            elif sender == "system":
                label, name, kind, extra = t("update", lang), "assistant", "system", ""
            else:
                label, name, kind, extra = t("asknone", lang), "assistant", "ai", ""
            with st.chat_message(name, avatar=AVATAR["patient" if kind == "patient" else ("assistant" if kind == "ai" else sender)]):
                anchor = f'<span class="an-anchor" data-mid="{int(msg["id"])}"></span>' if plain and kind == "patient" else ""
                st.markdown(anchor + c.msg_meta(kind, label, msg["created_at"], extra), unsafe_allow_html=True)
                st.markdown(msg["body"])     # patient-typed text: plain markdown, never unsafe HTML

        live = st.container()   # the optimistic bubble + typing indicator for a message being sent appear here

    human_mode = owner_mode == "HUMAN"

    def chips_block():
        """Contextual suggestion chips. Returns the clicked text, if any."""
        if owner_mode == "HUMAN" or awaiting or plain:
            return None
        if simple:
            stage = _suggestions(patient, lang, ctx, has_open=bool(open_here))
            if messages:
                chips, label = stage, t("follow_up", lang)
            else:
                chips, resumed = resume_suggestions(store, patient, conv_id, lang, _is_verified_ui(store, patient, conv),
                                                    stage, limit=4)
                label = "Pick up where you left off" if resumed else t("suggested", lang)
        else:
            chips = _suggestions(patient, lang, ctx, has_open=bool(open_here))
            label = t("follow_up" if messages else "suggested", lang)
        if not chips:
            return None
        st.markdown(f"<div class='an-suggest-label'>{c.esc(label)}</div>", unsafe_allow_html=True)
        clicked = None
        with st.container(key="suggestions"):
            cols = st.columns(len(chips))
            for i, (col, text) in enumerate(zip(cols, chips)):
                if col.button(text, key=f"chip_{i}"):
                    clicked = text
        return clicked

    if simple and fresh:      # new-chat layout: composer first, suggestions underneath
        with st.container(key="an-composer"):
            prompt = st.chat_input(t("composer_human" if human_mode else "composer", lang))
            prev = store.previous_conversation(pid, conv_id)
            if prev:    # earlier messages stay hidden unless the patient opens them with this small button inside the composer
                open_prev = bool(store.open_handoffs_for_conversation(prev["id"]))
                tip = "Previous conversation" + (" (you have an open request)" if open_prev else "")
                if st.button(" ", key="continue_previous_open" if open_prev else "continue_previous", icon=":material/history:", help=tip):
                    st.session_state["conversation_id"] = prev["id"]
                    st.session_state["conversation_patient_id"] = pid
                    st.rerun()
        queued = chips_block() or queued
    else:
        queued = chips_block() or queued
        with (st.container(key="an-composer") if plain else nullcontext()):   # plain: the composer is pinned under the scrolling messages
            prompt = st.chat_input(t("composer_human" if human_mode else "composer", lang))
            if plain and not messages:      # earlier chat stays one small icon away, inside the composer (bottom-left)
                prev = store.previous_conversation(pid, conv_id)
                if prev:
                    open_prev = bool(store.open_handoffs_for_conversation(prev["id"]))
                    if st.button(" ", key="continue_previous_open" if open_prev else "continue_previous", icon=":material/history:",
                                 help="Previous conversation" + (" (you have an open request)" if open_prev else "")):
                        st.session_state["conversation_id"] = prev["id"]
                        st.session_state["conversation_patient_id"] = pid
                        st.rerun()
    if not simple:
        st.markdown(f"<div class='an-composer-note{' human' if human_mode else ''}'>"
                    f"{c.esc(t('composer_note_human' if human_mode else 'composer_note', lang))}</div>", unsafe_allow_html=True)

    text = prompt or queued
    if text:
        with live:
            slot = st.empty()
            with slot.container():
                with st.chat_message("user", avatar=AVATAR["patient"]):
                    label = (speaker or t("family", lang)) if role == "family" else t("you", lang)
                    st.markdown(c.msg_meta("patient", label, None), unsafe_allow_html=True)
                    st.markdown(text)
                if human_mode:
                    st.markdown(f"<div class='an-delivered'>{c.esc(t('delivered_human', lang))}</div>", unsafe_allow_html=True)
                else:
                    with st.chat_message("assistant", avatar=AVATAR["assistant"]):
                        st.markdown(c.typing_indicator(lang), unsafe_allow_html=True)
        result = send(patient, conv_id, text, role, speaker)
        if result:
            if result.get("notice"):
                st.toast(result["notice"])
            st.rerun()
        slot.empty()     # failure: send() already showed the error; do not leave a bubble that looks delivered


def _is_verified_ui(store, patient, conv):
    return _is_verified(patient, conv.get("role") or "patient", conv.get("speaker_name"))


def _suggestions(patient, lang, ctx, has_open):
    idx = 1 if lang == "hi" else 0
    if ctx.get("offered_slot"):           # an appointment slot is on offer: the answer chips come first and alone
        return [pair[idx] for pair in OFFER_CHIPS if pair[idx]]
    out = []
    facts = patient.get("facts") or {}
    for en, hi, needs in STAGE_SUGGESTIONS.get(patient["stage"], []):
        if needs and not (patient.get(needs) or facts.get(needs)):
            continue
        out.append((en, hi)[idx])
    for pair in reversed(TOPIC_FOLLOWUPS.get(ctx.get("topic") or "", [])):
        out.insert(0, pair[idx])
    if patient.get("booked_appointments"):             # already booked: swap booking invitations for a way to check the booking
        out = [o for o in out if not BOOKISH.search(o)]
        if MY_APPOINTMENT_CHIP[idx]:
            out.insert(0, MY_APPOINTMENT_CHIP[idx])
    if not has_open:
        out.append(TALK_TO_PERSON[idx])
    seen, uniq = set(), []
    for s in out:
        if s and s not in seen:
            seen.add(s)
            uniq.append(s)
    return uniq[:5]


# ------------------------------------------------------------------------------------------------ context rail
def _rail(store, patient, conv_id, role, speaker, lang, ctx, memory):
    views = {"journey": t("rail_journey", lang), "memory": t("rail_memory", lang), "requests": t("rail_requests", lang)}
    view = st.segmented_control("Panel", list(views.keys()), format_func=views.get, default="journey", key="rail_view",
                                label_visibility="collapsed", width="stretch") or "journey"
    verified = _is_verified(patient, role, speaker)
    if view == "journey":
        _journey(patient, lang, verified)
    elif view == "memory":
        _memory(store, patient, conv_id, lang, ctx, memory, verified)
    else:
        _requests(store, patient, conv_id, lang, verified)


def _locked():
    st.markdown("<div class='an-none'>Record details are shown only to the patient or the family contact on record "
                "(demo identity check in the sidebar).</div>", unsafe_allow_html=True)


def _journey(patient, lang, verified=True):
    n = patient["stage"]
    st.markdown(f"<div class='an-rail-h'>{c.esc(t('j_h', lang))}</div><div class='an-rail-sub'>{c.esc(t('j_sub', lang, n=n))}</div>",
                unsafe_allow_html=True)
    st.markdown(c.journey(_stage_names(lang), n, lang), unsafe_allow_html=True)
    team = patient["stage_owner"]
    person = DEMO_STAFF.get(team)
    record = [(t("j_status", lang), patient.get("appointment_status")), (t("j_visit", lang), patient.get("visit_date")),
              (t("j_next", lang), patient.get("next_update"))] if verified else []
    st.markdown(c.definition_list(record + [(t("j_team", lang), f"{team} · {person}" if person else team)]
                                  + ([(t("j_note", lang), patient.get("journey_note"))] if verified else [])), unsafe_allow_html=True)
    if not verified:
        _locked()
    st.markdown(f"<div class='an-sec-h' style='margin-top:1rem'>{c.esc(t('j_helps', lang))}</div>" + c.bullet_list(STAGE_TASKS[n]),
                unsafe_allow_html=True)


def _mem_row(memory, key, lang):
    f = memory.get(key)
    if not f:
        return ""
    return c.row(MEM_LABELS.get(key, key.replace("_", " ").capitalize()), _fmt_value(f["value"], lang), f.get("source"),
                 detail=c.short_dt(f.get("updated_at")), lang=lang)


def _memory(store, patient, conv_id, lang, ctx, memory, verified):
    pid = patient["id"]
    st.markdown(f"<div class='an-rail-h'>{c.esc(t('m_h', lang))}</div><div class='an-rail-sub'>{c.esc(t('m_sub', lang))}</div>",
                unsafe_allow_html=True)
    if not verified:
        _locked()
        return
    legend = "".join(c.source_badge(s, lang) for s in ("patient_reported", "staff_entered", "hospital_record"))
    st.markdown(f"<div class='an-legend'>{legend}<span>{c.esc(t('src_legend', lang))}</span></div>", unsafe_allow_html=True)
    rec = "hospital_record"
    facts = patient.get("facts") or {}
    html_parts = []
    html_parts.append(c.section(t("sec_prefs", lang), [
        c.row(t("lang_record", lang), patient["language"], rec, lang=lang) if patient.get("language") else "",
        _mem_row(memory, "preferred_language", lang), _mem_row(memory, "preferred_contact_method", lang),
        _mem_row(memory, "appointment_type_preference", lang)]))
    missing = facts.get("insurance_missing_docs") or []
    html_parts.append(c.section(t("sec_ins", lang), [
        c.row(t("ins_status", lang), patient["insurance_status"], rec, detail=patient.get("insurance_detail") or "", lang=lang)
        if patient.get("insurance_status") else "",
        _mem_row(memory, "insurance_type", lang), _mem_row(memory, "insurance_provider", lang), _mem_row(memory, "employer_name", lang),
        c.row(t("ins_missing", lang), ", ".join(missing), rec, lang=lang) if missing else ""]))
    html_parts.append(c.section(t("sec_travel", lang), [
        _mem_row(memory, k, lang) for k in ("out_of_state", "travel_origin", "accommodation_needed", "attendant_required", "attendant_name")]
        + [c.row(t("family_contact", lang), patient["family_contact"], rec, lang=lang) if patient.get("family_contact") else ""]))
    # get_prep() fills unrecorded items with a default PENDING; only rows actually stored for this patient are shown.
    prep = [p for p in store.get_prep(pid) if p.get("updated_at") or p.get("updated_by")]
    prep_names = {p["item"] for p in prep}
    docs = (memory.get("documents") or {}).get("value") or {}
    doc_src = (memory.get("documents") or {}).get("source")
    html_parts.append(c.section(t("sec_docs", lang),
        [c.row(p["item"], status_label("prep", p["status"], lang), "patient_reported" if p["status"] == "PATIENT_REPORTED"
               else ("hospital_record" if p["status"] == "VERIFIED" else None), lang=lang) for p in prep]
        + [c.row(name, str(stt), doc_src, lang=lang) for name, stt in docs.items() if name not in prep_names]))
    html_parts.append(c.section(t("sec_appts", lang), [
        c.row(t("j_visit", lang), patient["visit_date"], rec, detail=patient.get("appointment_status") or "", lang=lang) if patient.get("visit_date") else "",
        c.row(t("j_next", lang), patient["next_update"], rec, lang=lang) if patient.get("next_update") else ""]))
    html_parts.append(c.section(t("sec_follow", lang), [
        c.row(t("day_n", lang, d=f["day"]), status_label("fu", f["status"], lang), rec, detail=t("due", lang, d=f["due_date"]), lang=lang)
        for f in store.list_followups(pid)]))
    topic = {k: ctx[k] for k in ("topic", "specialty", "appointment_type", "date_phrase") if ctx.get(k)}
    html_parts.append(c.section(t("sec_topic", lang), [c.row(k.replace("_", " ").capitalize(), str(v), lang=lang) for k, v in topic.items()]))
    body = "".join(html_parts)
    st.markdown(body, unsafe_allow_html=True)
    if not memory:
        st.markdown(f"<div class='an-none'>{c.esc(t('nothing_yet', lang))}</div>", unsafe_allow_html=True)
    _staff_correction(store, pid, lang)


def _staff_correction(store, patient_id, lang):
    """Existing staff correction form, unchanged in behaviour (moved here from the old memory expander)."""
    with st.expander(t("staff_tools", lang)):
        with st.form(key=f"mem_fix_{patient_id}", clear_on_submit=True):
            st.caption("Replaces what the patient reported; recorded as staff-entered and audited.")
            k_sel = st.selectbox("Fact", list(MEM_LABELS.keys()), format_func=lambda k: MEM_LABELS[k])
            v_in = st.text_input("Correct value (booleans: yes; documents: Name=provided|pending|verified)")
            who = st.text_input("Your name", value="Demo coordinator")
            c_ok, c_del = st.columns(2)
            fix = c_ok.form_submit_button("Save correction")
            drop = c_del.form_submit_button("Remove fact")
        if fix or drop:
            try:
                if drop:
                    st.info("Removed." if store.forget_memory(patient_id, k_sel, who.strip() or "staff") else "That fact is not recorded.")
                else:
                    val = v_in.strip()
                    if k_sel in ("out_of_state", "accommodation_needed", "attendant_required"):
                        val = val.lower() in ("yes", "true", "1")
                    elif k_sel == "documents":
                        n, _, stt = val.partition("=")
                        val = {n.strip(): stt.strip()}
                    res = store.correct_memory(patient_id, k_sel, val, who)
                    if res in ("recorded", "updated", "unchanged"):
                        st.success("Saved.")
                        st.rerun()
                    else:
                        st.error("That value is not an acceptable administrative fact.")
            except Exception as exc:
                st.error(f"Could not save: {exc}")


def _requests(store, patient, conv_id, lang, verified):
    st.markdown(f"<div class='an-rail-h'>{c.esc(t('r_h', lang))}</div><div class='an-rail-sub'>{c.esc(t('r_sub', lang))}</div>",
                unsafe_allow_html=True)
    if not verified:
        _locked()
        return
    mine = store.list_handoffs(patient_id=patient["id"])
    open_ = [h for h in mine if h["status"] in OPEN_STATUSES]
    closed = [h for h in mine if h["status"] not in OPEN_STATUSES][:5]

    def detail(h):
        bits = [h["id"], h["accepted_by"] or h["assigned_to"]]
        if h.get("due_at") and h["status"] in OPEN_STATUSES:
            bits.append(f"{t('h_due', lang)} {c.short_dt(h['due_at'])} UTC")
        if h["conversation_id"] != conv_id:
            bits.append(t("r_other_conv", lang))
        return " · ".join(bits)

    def closed_detail(h):
        state = t("r_confirmed", lang) if h.get("confirmed_at") else (t("r_awaiting", lang) if h["status"] == "RESOLVED" else "")
        return " · ".join(b for b in (h["id"], h.get("resolved_by") or "", c.short_dt(h.get("resolved_at")), state) if b)

    parts = [c.section(t("r_open", lang), [c.row(h["handoff_type"].replace("_", " ").capitalize(), status_label("status", h["status"], lang),
                                                  detail=detail(h), lang=lang) for h in open_])]
    if not open_:
        parts.append(f"<div class='an-sec'><div class='an-sec-h'>{c.esc(t('r_open', lang))}</div>"
                     f"<div class='an-none'>{c.esc(t('r_none', lang))}</div></div>")
    parts.append(c.section(t("r_closed", lang), [c.row(h["handoff_type"].replace("_", " ").capitalize(), status_label("status", h["status"], lang),
                                                      detail=closed_detail(h), lang=lang) for h in closed]))
    st.markdown("".join(parts), unsafe_allow_html=True)
