"""Handle it here, or offer a person (ADR-022, ASKNONE_HANDOFF=on_request).

With the policy on, AskNone answers from the record, books the right doctor, or says plainly what it cannot do. A staff request opens only
when the patient asks for a person, or says yes to the offer of one. Two things still open one by themselves: danger signs
and a locked identity check. With the setting absent, every rule keeps opening its request as before.

This file holds the policy and its wording. The routing that uses it is in agent.py (`Turn.open`, `_route`).
"""
import os
import re

SETTING = "ASKNONE_HANDOFF"
ALWAYS_OPEN = {"urgent_safety_escalation", "patient_deterioration"}       # never made to wait for a yes
# Topics AskNone can only explain, not finish: it offers the team. Every other topic is answered and closed in the chat.
OFFER_PERSON = {"insurance_escalation", "insurance_enhancement", "insurance_coverage_question", "insurance_preapproval_request", "insurance_followup",
                "insurance_information_request", "billing_information_request", "visit_information_request", "diagnostics_information_request",
                "inpatient_information_request", "discharge_information_request", "billing_adjustment_request", "billing_explanation",
                "affordability_concern", "delay_escalation", "report_delay", "surgery_schedule_query", "consent_discussion", "treatment_decision_question",
                "conflicting_information", "multidisciplinary_review", "patient_complaint", "patient_distress", "language_support_request",
                "appointment_coordination", "identity_verification", "human_requested", "pharmacy_transport"}
STATUS = {"CLINICAL_ESCALATION": "DOCTOR_SUGGESTED", "MISSED_MEDICINE_ESCALATION": "DOCTOR_SUGGESTED", "SYMPTOM_ESCALATION": "DOCTOR_SUGGESTED",
          "DISTRESS_ESCALATION": "SUPPORT_OFFERED", "MISSED_CHECKIN_ESCALATION": "CHECKIN_INVITED", "GENERAL_ESCALATED": "GENERAL_HELP"}


class NoRequest(str):
    """The `ack` of a request that was NOT opened. `replies.say` sees it and uses the wording that promises nothing."""


def on_request() -> bool:
    return os.environ.get(SETTING, "").strip() == "on_request"


def status_of(status: str) -> str:
    return STATUS.get(status, status.replace("_ESCALATION", "_HELP"))


# A sentence that says staff were told or asked. False when no request was opened, whoever wrote it.
CLAIMS_REQUEST = re.compile(
    r"\b(i|we)(['’](ve|ll)| have| will| am| are|['’]m|['’]re)? (just |already |also |now )*(pass(ed|ing)?|ask(ed|ing)?|notif(y|ied)|alert(ed|ing)?|inform(ed|ing)?|t(ell|old)|forward(ed|ing)?|"
    r"escalat(e|ed|ing)|flag(ged|ging)?|sen[dt]|let) (this|that|it|your|you|the|our|them|someone|a) ?(?!know if|know when|know once)"
    r"|\b(someone|a (nurse|doctor|person|colleague)|the \w+( \w+)? (team|desk)|they)( from .{0,30})? (will|is going to) (call|contact|reach|reply|get (back|in touch))"
    r"|\bcomplaint is logged\b|(कह दिया|भेज दिया|भेजा है|को कहा है|दर्ज किया है|सूचित कर)", re.I)

# ---------------------------------------------------------------------------- symptom -> department
# ONLY which department sees this kind of complaint: no cause, no urgency, no severity. Read from the patient's words, never from the record.
# Not reviewed by a clinician. Oncology and Transplant are never inferred: the patient has to name them. First match wins.
_CHILD = re.compile(r"\b(my|our|the) (little |small |younger |elder )?(\d{1,2}[ -]?(years?|yrs?|months?|weeks?|days?)[ -]old )?(son|daughter|child|kid|kids|children|baby|infant|toddler|boy|girl)\b"
                    r"|\b(baby|infant|toddler|newborn)\b|\b([1-9]|1[0-7])[ -]?(years?|yrs?)[ -]old\b|\b\d{1,2}[ -]?(months?|weeks?)[ -]old\b|मेरे (बेटे|बच्चे)|मेरी (बेटी|बच्ची)|\bmer[ei] (bet[aei]|bachch\w*)\b")
_GROWN = re.compile(r"\b(1[89]|[2-9]\d)[ -]?(years?|yrs?)[ -]old\b|\bpregnan")
_SURGICAL = re.compile(r"\b(stitch\w*|incision|surgical wound|dressing)\b|\b(after|since) (my|the|his|her) (surgery|operation|procedure)\b|टांक|\btaank\w*")
_BY_SYMPTOM = [
    ("Gynaecology", r"\bpregnan\w*|\bperiods?\b.{0,20}\b(pain|cramps?|heavy|late|irregular|missed)|\b(missed|irregular|heavy|painful|late) periods?\b|menstru\w*|vaginal|गर्भ|माहवारी|mahwari|garbhvati"),
    ("Dermatology", r"\brash\w*|\bitch\w*|\bskin\b|\bacne\b|\bpimples?\b|eczema|psoriasis|\bhives\b|hair ?(fall|loss)|खुजली|त्वचा|दाने|khujli|\bdaane\b"),
    ("ENT", r"\bears?\b|\bearache\b|throat|\bnose\b|nasal|sinus|tonsil|\bhearing\b|\bhoarse|गले|\bकान\b|नाक|\b(gale|gala|kaan|naak)\b"),
    ("Ophthalmology", r"\beyes?\b|\bvision\b|eyesight|blurr(y|ed)|आँख|आंख|\ba+nkh\w*"),
    ("Nephrology", r"\bkidneys?\b|\burin\w*|\bpee(ing)?\b|किडनी|पेशाब|peshab"),
    ("Cardiology", r"palpitation\w*|\bheart\b|heartbeat|धड़कन|dhadkan"),
    ("General Medicine", r"\b(cold|flu|fever)\b.{0,30}\bcough|\bcough\w*.{0,30}\b(cold|flu|fever)\b"),
    ("Pulmonology", r"\bwheez\w*|\basthma\w*|\blungs?\b|\bcough\w*|खांसी|खाँसी|\bkhansi\b"),
    ("Gastroenterology", r"\bstomach\w*|\babdom\w*|\bbelly\b|\btummy\b|\bacidity\b|heartburn|constipat\w*|diarrh\w*|loose motions?|\bvomit\w*|nausea|indigestion|bloat\w*|\bliver\b|पेट|उल्टी|दस्त|कब्ज|\bpet (me|mein|dard)\b|\bulti\b|\bkabz\b"),
    ("Orthopaedics", r"\b(back|neck|shoulder|elbow|wrist|hip|knee|ankle|heel|foot|leg|arm|hand|finger|toe|joint|bone|muscle)s?\b.{0,25}\b(pain\w*|ache\w*|aching|hurt\w*|sore|swell\w*|swollen|stiff\w*|injur\w*|twist\w*)"
                     r"|\b(pain\w*|ache\w*|aching|hurt\w*|sore|swell\w*|swollen|stiff\w*|twisted|injured)\b.{0,25}\b(back|neck|shoulder|elbow|wrist|hip|knee|ankle|heel|foot|leg|arm|hand|finger|toe|joint|bone|muscle)s?\b"
                     r"|backache|\bspine\b|\bsprain\w*|fractur\w*|कमर|घुटन|जोड़|गर्दन|\b(kamar|ghutn\w*|jodo?n?|gardan)\b"),
    ("Neurology / Neuro Sciences", r"\bmigraines?\b|\bnumb\w*|\btingling\b|\btremors?\b|\bmemory (loss|problem)"),
    # Last: a complaint in its own right, so "I have a headache" after a skin problem is not sent to Dermatology.
    ("General Medicine", r"\bhead ?aches?\b|\bhead (hurts?|is hurting|pain)|\bfever\w*|\b(cold|flu|viral|dizz\w*|tired|weak\w*|fatigue|exhausted|insomnia)\b|\bcan'?t sleep\b|\bbody (ache|pain)|\bnot (feeling |doing |been )?well\b"
                         r"|बुखार|सर्दी|जुकाम|ज़ुकाम|सिर ?दर्द|कमज़ोरी|कमजोरी|थकान|\b(bukhar|sardi|jukaa?m|kamzori|thakan|sar ?dard|sir ?dard)\b"),
]
_BY_SYMPTOM = [(d, re.compile(p)) for d, p in _BY_SYMPTOM]
# Everyday words for feeling ill that nlu's symptom list lacks. Used only with this policy, where the worst case is an extra booking offer.
_MORE_SYMPTOMS = re.compile(
    r"\bitch\w*|\b(sore|aching|aches?|hurts?|hurting|paining|cramps?|migraines?|numbness|tingling|palpitations?|constipat\w*|acidity|heartburn|indigestion|bloat\w*|sprain\w*|insomnia|backache|earache|stomachache|toothache|wheez\w*|tremors?)\b"
    r"|\b(feel\w*|am|i'm|is|been|getting) (very |so |really |always |a bit |quite )*(tired|weak|sick|ill|exhausted|dizzy|feverish|numb)\b|\bfatigue\b|\bweakness\b|\bloose motions?\b|\b(runny|blocked|stuffy) nose\b|\bsneez\w*"
    r"|\b(have|has|got|having|with|caught) (a |an )?(bad |severe |terrible |mild )?(cold|flu|infection|allergy|lump|viral)\b|\b(blurry|blurred) vision\b|\bcan'?t sleep\b|\bhair ?(fall|loss)\b|\b(irregular|painful|heavy|missed) periods?\b"
    r"|\b(twisted|injured|hurt|broke|broken|sprained|fractured)\b.{0,20}\b(back|neck|shoulder|elbow|wrist|hip|knee|ankle|heel|foot|leg|arm|hand|finger|toe)\b"
    r"|\bnot (feeling |doing |been )?(well|good|fine|ok|okay|great|right)\b|\b(don'?t|do not) feel (well|good|right|ok|okay)\b"
    r"|खुजली|जुकाम|ज़ुकाम|सर्दी|खांसी|खाँसी|कमज़ोरी|कमजोरी|थकान|दस्त|कब्ज|\b(khujli|jukaa?m|sardi|khansi|kamzori|thakan|kabz|peshab)\b")
_NOT_ILL = re.compile(r"\b(no|not|without|never had) (any )?(fever|pain|cough|swelling|vomiting|bleeding)\b|\bif (i|he|she|they) (get|gets|feel|feels|fall|falls)\b")


def describes_symptom(t: str) -> bool:
    from . import nlu
    t = _NOT_ILL.sub(" ", t)
    return nlu.has_symptom_text(t) or bool(_MORE_SYMPTOMS.search(t))


def department_for(t: str, named=None, treating=None):
    """The department to suggest for a complaint in the patient's own words, or None when the words name no body part or known complaint. `named`: one they asked for. `treating`: their own department, used only
    for a wound or a problem after surgery, where the team that operated is the one to see."""
    if named in ("Oncology", "Transplant") or (named and re.search(r"\b\w+(ologist|iatrician|opaedic|opedic)\b|\bspecialist\b", t)):
        return named
    if _CHILD.search(t) and not _GROWN.search(t):
        return "Paediatrics"
    if treating and _SURGICAL.search(t):
        return treating
    return next((d for d, p in _BY_SYMPTOM if p.search(t)), None)


# ---------------------------------------------------------------------------- wording. "self_<key>" replaces <key> when no request was opened.
# Rule for every line: say what is known, what AskNone cannot do, and nothing that suggests somebody was told. Hindi not reviewed by a native speaker.
TEXT = {
    "person_offer": {"en": "Would you like me to pass this to the {team}?", "hi": "क्या मैं इसे {team} तक पहुँचा दूँ?"},
    "go_on": {"en": "Sure. What do you need?", "hi": "ज़रूर। बताइए, आपको क्या चाहिए?"},
    "person_declined": {"en": "That's no problem. I'm here if you need anything else.", "hi": "कोई बात नहीं। और कुछ चाहिए तो मैं यहीं हूँ।"},
    "see_ward_doctor": {"en": "As you're admitted, please ask the doctor on your next ward round.", "hi": "आप भर्ती हैं, इसलिए कृपया अगले राउंड पर अपने डॉक्टर से पूछें।"},
    # the front page: nobody is signed in, so it can name the doctor but not book or open a record
    "desk_sign_in": {"en": "Tap Sign in. After that I can book a time, and check your bill, insurance and reports.", "hi": "साइन इन दबाएँ। उसके बाद मैं समय बुक कर सकता हूँ और बिल, बीमा और रिपोर्ट देख सकता हूँ।"},
    "see_sign_in": {"en": "Sign in and I can book you a time.", "hi": "साइन इन करें, फिर मैं आपका समय बुक कर सकता हूँ।"},
    "self_privacy_verify": {"en": "To protect the patient's privacy, I can't share their details with you yet. The name you gave doesn't match the contact on record.",
                            "hi": "मरीज की गोपनीयता के लिए मैं अभी उनकी जानकारी साझा नहीं कर सकता। आपका नाम दर्ज संपर्क से मेल नहीं खाता।"},
    "self_appt_verify": {"en": "I need to confirm who you are before I can book.", "hi": "बुकिंग से पहले मुझे आपकी पहचान की पुष्टि करनी होगी।"},
    "self_id_no_card": {"en": "That's all right. I can't open the record without them, but I can still help with doctors, visiting hours, prices and directions.",
                        "hi": "कोई बात नहीं। इनके बिना मैं रिकॉर्ड नहीं खोल सकता, पर डॉक्टर, मिलने का समय, शुल्क और रास्ते में मदद कर सकता हूँ।"},
    "self_unsupported_language": {"en": "I can only reply in English and Hindi for now, and I can't translate other languages reliably.\n\n{emergency}",
                                  "hi": "अभी मैं केवल अंग्रेज़ी और हिंदी में जवाब दे सकता हूँ।\n\n{emergency}"},
    "self_cost_routed": {"en": "These are the figures on record.", "hi": "दर्ज आंकड़े यही हैं।"},
    "self_info_unavailable": {"en": "I can't see your {what} from here, so I won't guess.", "hi": "मुझे यहाँ से आपकी {what} नहीं दिख रही, इसलिए मैं अंदाज़ा नहीं लगाऊँगा।"},
    "self_info_staff_task": {"en": "At this hospital the {team} gives you your {what} directly.", "hi": "इस अस्पताल में {what} की जानकारी सीधे {team} देती है।"},
    "self_afford": {"en": "That's a lot to manage. I can't decide payment options, but nothing about your care is decided in this chat.", "hi": "यह मुश्किल है, मैं समझता हूँ। भुगतान के विकल्प मैं तय नहीं कर सकता, पर इस चैट में आपके इलाज के बारे में कुछ तय नहीं होता।"},
    "self_waiting_delay": {"en": "\n\nThe delay ({minutes} min) is longer than it should be, and I'm sorry about that.", "hi": "\n\nयह देरी ({minutes} मिनट) ज़्यादा है, इसका खेद है।"},
    "self_conflicting": {"en": "I'm sorry you were told different things. I won't pick between them; the senior treating doctor should give you one clear answer.",
                         "hi": "आपको अलग-अलग बातें बताई गईं, इसका खेद है। सही जवाब वरिष्ठ उपचार करने वाले डॉक्टर ही दे सकते हैं।"},
    "self_multidisciplinary": {"en": "A joint review has to be arranged by the department, so nothing is booked yet. I can book you with one specialist at a time.",
                               "hi": "संयुक्त समीक्षा विभाग तय करता है, इसलिए अभी कुछ बुक नहीं है। मैं एक बार में एक विशेषज्ञ की बुकिंग कर सकता हूँ।"},
    "self_doctor_info": {"en": "{body} Only the treating team can explain reports or treatment decisions. I can book you a time with the doctor if you'd like.", "hi": "{body} रिपोर्ट या इलाज के निर्णय केवल उपचार टीम समझा सकती है। चाहें तो मैं डॉक्टर से मिलने का समय बुक कर सकता हूँ।"},
    "self_plan_pending": {"en": "Your care plan summary is waiting for the doctor's check, so I can't share it yet. It shows here once it's approved.", "hi": "आपकी उपचार योजना डॉक्टर की जाँच में है, इसलिए अभी साझा नहीं कर सकता। स्वीकृत होते ही यहाँ दिखेगी।"},
    "self_plan_none": {"en": "There's no doctor-approved plan summary yet, and I won't write one. It shows here once the doctor approves it.", "hi": "अभी डॉक्टर द्वारा स्वीकृत योजना नहीं है, और मैं खुद नहीं लिखूँगा। स्वीकृत होते ही यहाँ दिखेगी।"},
    "self_pharmacy_transport": {"en": "{note}I can't arrange medicines or transport myself, so nothing is arranged yet.", "hi": "{note}मैं दवा या परिवहन की व्यवस्था खुद नहीं कर सकता, इसलिए अभी कुछ तय नहीं है।"},
    "self_followup_sched": {"en": "I can book that for you. Which day suits you?", "hi": "मैं इसे बुक कर सकता हूँ। आपको कौन सा दिन ठीक रहेगा?"},
    "self_appt_none": {"en": "I can't see a free {specialty} time this week.", "hi": "अगले 7 दिनों में {specialty} का कोई खाली समय नहीं दिख रहा।"},
    "self_specialty_unclear": {"en": "I can help you find the right doctor. What's the main problem you'd like seen?", "hi": "मैं सही डॉक्टर ढूँढने में मदद कर सकता हूँ। आपको मुख्य तकलीफ़ क्या है?"},
    # "here_<key>" replaces <key> whenever the policy is on: these lines promise to pass a question on, whatever opened
    "here_checkin_recorded": {"en": "Thank you, I've noted that on your record. If it gets worse, contact the hospital straight away.", "hi": "धन्यवाद, यह आपके रिकॉर्ड में लिख लिया है। तबीयत बिगड़े तो तुरंत अस्पताल से संपर्क करें।"},
    "self_travel": {"en": "{directions} {stay} {prep}", "hi": "यात्रा की जानकारी: {directions} {stay} {prep}"},
    "self_logistics": {"en": "{info}I don't have more than that on **{what}**.", "hi": "{info}**{what}** के बारे में मेरे पास इससे ज़्यादा जानकारी नहीं है।"},
}
