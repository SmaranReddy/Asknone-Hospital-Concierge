"""Interface copy for the patient/family concierge in English and Hindi.

Only the interface chrome is translated here. Assistant replies come from the existing agent (asknone_hospital.replies), which
already answers in the language of the message. Hospital-record text (appointment status, notes) is shown as stored.
"""

UI_LANGS = {"English": "en", "हिन्दी": "hi"}

STAGES_HI = [
    "पहला संपर्क और बुकिंग",
    "विज़िट से पहले की तैयारी",
    "ओपीडी विज़िट और जांच",
    "उपचार योजना और परामर्श",
    "भर्ती और बीमा स्वीकृति",
    "अस्पताल में भर्ती अवधि",
    "डिस्चार्ज",
    "रिकवरी और लंबी अवधि का फ़ॉलो-अप",
]

S = {
    "greeting_sub": {
        "en": "I'm your AskNone concierge. I can help with appointments, preparation, waiting times, insurance status, bills, family updates, discharge and follow-up, and bring in the right person whenever you need one.",
        "hi": "मैं आपका AskNone कंसीयर्ज हूँ। अपॉइंटमेंट, तैयारी, इंतज़ार, बीमा स्थिति, बिल, परिवार के लिए अपडेट, डिस्चार्ज और फ़ॉलो-अप में मदद कर सकता हूँ, और ज़रूरत पड़ने पर सही व्यक्ति से जोड़ सकता हूँ।"},
    "greeting_hi_line": {"en": "", "hi": "नमस्ते, {first}! आज मैं आपकी क्या मदद कर सकता हूँ?"},
    "k_patient": {"en": "Patient", "hi": "मरीज़"},
    "k_id": {"en": "Patient ID", "hi": "मरीज़ आईडी"},
    "k_dept": {"en": "Department", "hi": "विभाग"},
    "k_stage": {"en": "Journey stage", "hi": "यात्रा का चरण"},
    "k_lang": {"en": "Preferred language", "hi": "पसंदीदा भाषा"},
    "stage_of": {"en": "{n} of 8", "hi": "8 में से {n}"},
    "on_record": {"en": "on record", "hi": "रिकॉर्ड में"},
    "you_told_us": {"en": "you told us", "hi": "आपने बताया"},
    # status line
    "st_ai": {"en": "AskNone is assisting · AI coordination active", "hi": "AskNone मदद कर रहा है · AI समन्वय सक्रिय"},
    "st_pending": {"en": "Request sent · Waiting for staff to accept", "hi": "अनुरोध भेजा गया · स्टाफ़ की स्वीकृति का इंतज़ार"},
    "st_human": {"en": "{who} is with you · AI replies paused", "hi": "{who} आपसे बात कर रहे हैं · AI जवाब रुके हुए हैं"},
    "st_human_generic": {"en": "Hospital team is with you · AI replies paused", "hi": "अस्पताल टीम आपसे बात कर रही है · AI जवाब रुके हुए हैं"},
    "conv_ref": {"en": "Conversation {id}", "hi": "बातचीत {id}"},
    # handoff card
    "h_pending_t": {"en": "Your request has been sent", "hi": "आपका अनुरोध भेज दिया गया है"},
    "h_pending_b": {"en": "Waiting for staff to accept. Until someone accepts, AskNone keeps helping you here, and a person will join this same conversation.",
                    "hi": "स्टाफ़ की स्वीकृति का इंतज़ार है। तब तक AskNone यहीं आपकी मदद करता रहेगा, और कोई व्यक्ति इसी बातचीत में जुड़ेगा।"},
    "h_human_t": {"en": "{who} has joined the conversation", "hi": "{who} बातचीत में जुड़ गए हैं"},
    "h_human_b": {"en": "AskNone is paused while a member of the hospital team helps you. Keep writing here; your messages go straight to them. If you report a danger sign, you will still get an emergency instruction immediately.",
                  "hi": "जब तक अस्पताल टीम का सदस्य आपकी मदद कर रहा है, AskNone रुका हुआ है। यहीं लिखते रहिए; आपके संदेश सीधे उन तक पहुँचेंगे। खतरे का कोई संकेत बताने पर आपको तुरंत आपातकालीन निर्देश मिलेगा।"},
    "h_returned_t": {"en": "You're back with AskNone", "hi": "आप फिर से AskNone के साथ हैं"},
    "h_returned_b": {"en": "{who} handed the conversation back. Your request stays open with the team until it is resolved.",
                     "hi": "{who} ने बातचीत वापस सौंप दी है। आपका अनुरोध हल होने तक टीम के पास खुला रहेगा।"},
    "h_resolved_t": {"en": "Marked as resolved. Is everything sorted?", "hi": "हल के रूप में दर्ज किया गया। क्या सब ठीक हो गया?"},
    "h_resolved_b": {"en": "{who} marked request {ref} as resolved. Please confirm, or tell us it isn't sorted and it will be reopened with the team.",
                     "hi": "{who} ने अनुरोध {ref} को हल के रूप में दर्ज किया है। कृपया पुष्टि करें, या बताएं कि यह हल नहीं हुआ है ताकि इसे टीम के साथ फिर से खोला जा सके।"},
    "h_team": {"en": "Team", "hi": "टीम"},
    "h_person": {"en": "Assigned to", "hi": "ज़िम्मेदार व्यक्ति"},
    "h_due": {"en": "Response due", "hi": "जवाब की समय-सीमा"},
    "h_with": {"en": "With you now", "hi": "अभी आपके साथ"},
    "step_sent": {"en": "Request sent", "hi": "अनुरोध भेजा"},
    "step_accepted": {"en": "Accepted by staff", "hi": "स्टाफ़ ने स्वीकार किया"},
    "step_replied": {"en": "Staff replied", "hi": "स्टाफ़ ने जवाब दिया"},
    "step_resolved": {"en": "Resolved", "hi": "हल हुआ"},
    "step_back": {"en": "Back with AskNone", "hi": "AskNone के पास वापस"},
    "urgent": {"en": "Urgent", "hi": "तत्काल"},
    "confirm_yes": {"en": "Yes thank you", "hi": "हाँ हो गया धन्यवाद"},
    "confirm_no": {"en": "No, nothing has happened yet", "hi": "Nahi, abhi tak kuch nahi hua"},
    # conversation
    "you": {"en": "You", "hi": "आप"},
    "family": {"en": "Family", "hi": "परिवार"},
    "asknone": {"en": "AskNone", "hi": "AskNone"},
    "staff": {"en": "Hospital team", "hi": "अस्पताल टीम"},
    "update": {"en": "Conversation update", "hi": "बातचीत अपडेट"},
    "times_local": {"en": "times in {tz} (hospital time)", "hi": "समय {tz} में (अस्पताल का समय)"},
    "typing": {"en": "AskNone is writing…", "hi": "AskNone लिख रहा है…"},
    "delivered_human": {"en": "Delivered to the hospital team · AskNone is paused", "hi": "अस्पताल टीम तक पहुँचा · AskNone रुका हुआ है"},
    "empty_h": {"en": "Start whenever you're ready", "hi": "जब चाहें शुरू करें"},
    "empty_p": {"en": "Ask in English or Hindi. Medical questions are always passed to your doctor or nurse; AskNone never diagnoses or advises on medicines.",
                "hi": "अंग्रेज़ी या हिन्दी में पूछिए। चिकित्सा से जुड़े सवाल हमेशा आपके डॉक्टर या नर्स को भेजे जाते हैं; AskNone निदान या दवा की सलाह नहीं देता।"},
    "empty_items": {"en": ["Appointments and visit preparation", "Live queue and waiting updates", "Recorded insurance status", "Running bill and estimate",
                           "Doctor-approved family updates", "Discharge and follow-up"],
                    "hi": ["अपॉइंटमेंट और विज़िट की तैयारी", "कतार और इंतज़ार की जानकारी", "दर्ज बीमा स्थिति", "चालू बिल और अनुमान",
                           "डॉक्टर द्वारा स्वीकृत परिवार अपडेट", "डिस्चार्ज और फ़ॉलो-अप"]},
    "suggested": {"en": "Suggested", "hi": "सुझाव"},
    "follow_up": {"en": "Follow up", "hi": "आगे पूछें"},
    "composer": {"en": "Message AskNone…", "hi": "AskNone को संदेश लिखें…"},
    "composer_human": {"en": "Message the hospital team…", "hi": "अस्पताल टीम को संदेश लिखें…"},
    "composer_note": {"en": "English and हिन्दी supported · Medical decisions always stay with your care team.",
                      "hi": "English और हिन्दी समर्थित · चिकित्सा निर्णय हमेशा आपकी देखभाल टीम के पास रहते हैं।"},
    "composer_note_human": {"en": "A person from the hospital team owns this conversation. AskNone will resume when they hand it back.",
                            "hi": "इस बातचीत की ज़िम्मेदारी अस्पताल टीम के व्यक्ति के पास है। उनके वापस सौंपने पर AskNone फिर शुरू होगा।"},
    # rail
    "rail_journey": {"en": "Journey", "hi": "यात्रा"},
    "rail_memory": {"en": "About you", "hi": "आपकी जानकारी"},
    "rail_requests": {"en": "Requests", "hi": "अनुरोध"},
    "j_h": {"en": "Your care journey", "hi": "आपकी देखभाल यात्रा"},
    "j_sub": {"en": "Stage {n} of 8, from the hospital record.", "hi": "अस्पताल रिकॉर्ड के अनुसार 8 में से चरण {n}।"},
    "j_now": {"en": "You are here", "hi": "आप यहाँ हैं"},
    "j_earlier": {"en": "Earlier", "hi": "पहले"},
    "j_ahead": {"en": "Ahead", "hi": "आगे"},
    "j_status": {"en": "Current status", "hi": "वर्तमान स्थिति"},
    "j_visit": {"en": "Visit", "hi": "विज़िट"},
    "j_next": {"en": "Next update", "hi": "अगला अपडेट"},
    "j_note": {"en": "Coordination note", "hi": "समन्वय नोट"},
    "j_team": {"en": "Accountable team", "hi": "ज़िम्मेदार टीम"},
    "j_helps": {"en": "What AskNone helps with at this stage", "hi": "इस चरण में AskNone किसमें मदद करता है"},
    "m_h": {"en": "What AskNone remembers", "hi": "AskNone को क्या याद है"},
    "m_sub": {"en": "So you never have to repeat yourself. Administrative details only; nothing medical is stored here, and nothing is shared with another patient.",
              "hi": "ताकि आपको बार-बार न बताना पड़े। केवल प्रशासनिक जानकारी; यहाँ कुछ भी चिकित्सीय नहीं रखा जाता और किसी दूसरे मरीज़ से साझा नहीं होता।"},
    "src_verified": {"en": "Hospital record", "hi": "अस्पताल रिकॉर्ड"},
    "src_staff": {"en": "Staff entered", "hi": "स्टाफ़ द्वारा दर्ज"},
    "src_reported": {"en": "You told us", "hi": "आपने बताया"},
    "src_unconfirmed": {"en": "Unconfirmed", "hi": "अपुष्ट"},
    "src_legend": {"en": "Only “Hospital record” items are verified by the hospital.", "hi": "केवल “अस्पताल रिकॉर्ड” वाली जानकारी अस्पताल द्वारा सत्यापित है।"},
    "sec_prefs": {"en": "Preferences", "hi": "पसंद"},
    "sec_ins": {"en": "Insurance", "hi": "बीमा"},
    "sec_travel": {"en": "Travel and attendant", "hi": "यात्रा और साथ रहने वाले"},
    "sec_docs": {"en": "Documents and checklist", "hi": "दस्तावेज़ और चेकलिस्ट"},
    "sec_appts": {"en": "Appointments and updates", "hi": "अपॉइंटमेंट और अपडेट"},
    "sec_follow": {"en": "Follow-up check-ins", "hi": "फ़ॉलो-अप चेक-इन"},
    "sec_topic": {"en": "This conversation", "hi": "यह बातचीत"},
    "lang_record": {"en": "Language on hospital record", "hi": "अस्पताल रिकॉर्ड में भाषा"},
    "ins_status": {"en": "Insurance status", "hi": "बीमा स्थिति"},
    "ins_missing": {"en": "Still needed by the insurance desk", "hi": "बीमा डेस्क को अभी चाहिए"},
    "family_contact": {"en": "Family contact on record", "hi": "रिकॉर्ड में परिवार संपर्क"},
    "earlier_hidden": {"en": "Your earlier messages are kept safe. Share your member ID and date of birth here to see them.",
                       "hi": "आपके पहले के संदेश सुरक्षित हैं। उन्हें देखने के लिए यहाँ अपनी मेंबर आईडी और जन्मतिथि बताएँ।"},
    "nothing_yet": {"en": "Nothing has been shared yet. Mention your insurance, travel plans or attendant and AskNone will remember it.",
                    "hi": "अभी कुछ साझा नहीं किया गया। अपना बीमा, यात्रा या साथ रहने वाले के बारे में बताइए, AskNone याद रखेगा।"},
    "day_n": {"en": "Day {d}", "hi": "दिन {d}"},
    "due": {"en": "due {d}", "hi": "नियत {d}"},
    "r_h": {"en": "Requests and follow-through", "hi": "अनुरोध और फ़ॉलो-थ्रू"},
    "r_sub": {"en": "Every request has a reference, an accountable team and a due time.", "hi": "हर अनुरोध का एक संदर्भ, ज़िम्मेदार टीम और समय-सीमा होती है।"},
    "r_open": {"en": "Outstanding", "hi": "खुले अनुरोध"},
    "r_closed": {"en": "Recently closed", "hi": "हाल ही में बंद"},
    "r_none": {"en": "No outstanding requests. Ask for a person at any time and AskNone will bring in the accountable team.",
               "hi": "कोई खुला अनुरोध नहीं है। कभी भी किसी व्यक्ति से बात करने को कहें, AskNone ज़िम्मेदार टीम को जोड़ देगा।"},
    "r_other_conv": {"en": "from an earlier conversation", "hi": "पिछली बातचीत से"},
    "r_confirmed": {"en": "confirmed by you", "hi": "आपने पुष्टि की"},
    "r_awaiting": {"en": "awaiting your confirmation", "hi": "आपकी पुष्टि बाकी"},
    "staff_tools": {"en": "Staff tools · correct a remembered fact", "hi": "स्टाफ़ टूल · याद की गई जानकारी सुधारें"},
    "status_PENDING": {"en": "Waiting for staff", "hi": "स्टाफ़ का इंतज़ार"},
    "status_HUMAN_ACTIVE": {"en": "Staff responding", "hi": "स्टाफ़ जवाब दे रहे हैं"},
    "status_RETURNED_TO_AI": {"en": "Open · back with AskNone", "hi": "खुला · AskNone के पास"},
    "status_RESOLVED": {"en": "Resolved", "hi": "हल हुआ"},
    "fu_COMPLETED": {"en": "Completed", "hi": "पूरा"},
    "fu_SCHEDULED": {"en": "Scheduled", "hi": "निर्धारित"},
    "fu_PROMPTED": {"en": "Check-in sent", "hi": "चेक-इन भेजा गया"},
    "fu_MISSED": {"en": "Missed", "hi": "छूट गया"},
    "fu_ESCALATED": {"en": "Passed to a nurse", "hi": "नर्स को भेजा गया"},
    "prep_PENDING": {"en": "Pending", "hi": "बाकी"},
    "prep_PATIENT_REPORTED": {"en": "Reported, not yet verified", "hi": "बताया गया, सत्यापन बाकी"},
    "prep_VERIFIED": {"en": "Verified", "hi": "सत्यापित"},
    "yes": {"en": "Yes", "hi": "हाँ"},
    "no": {"en": "No", "hi": "नहीं"},
}


def status_label(prefix: str, status: str, lang: str = "en") -> str:
    """Human label for a stored status code; unknown codes fall back to a readable form of the code itself."""
    key = f"{prefix}_{status}"
    return t(key, lang) if key in S else (status or "").replace("_", " ").capitalize()


def t(key: str, lang: str = "en", **kw):
    entry = S[key]
    text = entry.get(lang) or entry["en"]
    if isinstance(text, str) and kw:
        try:
            return text.format(**kw)
        except (KeyError, IndexError):
            return text
    return text
