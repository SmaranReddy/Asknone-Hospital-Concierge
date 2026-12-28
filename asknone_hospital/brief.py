"""Short, personal replies for the self-service setting (ADR-022): one or two sentences, with the person's first name and their own words for the
complaint. Emergency instructions, self-harm and overdose replies, and doctor-approved text are never shortened."""
import re
from contextvars import ContextVar

MAX = 2
NAME = ContextVar("brief_name", default="")        # ", Kenisha": who is writing in this turn, filled into any "{name}" (replies.say)
_ABBR = re.compile(r"\b(Dr|Mr|Mrs|Ms|Ext|Rs|No|vs)\.\s")


def sentences(text: str) -> list:
    """The sentences and separate lines of a reply. "Dr. Rao" and "Ext. 2104" do not end one."""
    t = _ABBR.sub(lambda m: m.group(1) + ".\x00", (text or "").strip())
    return [s.replace("\x00", " ").strip() for s in re.split(r"(?<=[.!?।])\s+|\n+", t) if re.search(r"\w", s)]


_SAME = {"kid": "children", "kids": "children", "child": "children", "wife": "attendant", "husband": "attendant", "overnight": "overnight", "bike": "parking", "sunday": "sunday", "tea": "canteen"}


def info(text: str, question: str) -> str:
    """The first sentence of a hospital fact, and the one that best matches the question ("can kids visit?" -> the rule about children)."""
    parts = sentences(text)
    if len(parts) <= MAX:
        return text
    asked = {_SAME.get(w, w) for w in re.findall(r"[a-z]{3,}", question.lower())}
    score = [len(asked & set(re.findall(r"[a-z]{3,}", p.lower()))) for p in parts[1:]]
    return f"{parts[0]} {parts[1 + score.index(max(score))]}"


# ---- the complaint, in plain words. Only what the person said: never a cause or a condition they did not name.
_COMPLAINTS = [
    ("headache", "सिरदर्द", r"\bhead ?aches?\b|\bhead\b.{0,15}\b(hurt\w*|pain\w*)|सिर ?(में )?दर्द|\b(sar|sir) (me |mein )?dard\b"),
    ("migraine", "माइग्रेन", r"\bmigraines?\b"),
    ("stomach ache", "पेट दर्द", r"\b(stomach|belly|tummy|abdom\w*)\b.{0,20}\b(ache|aching|pain\w*|hurt\w*|cramps?)|\b(pain|ache|cramps?)\b.{0,15}\b(stomach|belly|tummy|abdom\w*)|पेट (में )?दर्द|\bpet (me |mein )?dard\b"),
    ("toothache", "दाँत दर्द", r"\btooth ?ache|\b(tooth|teeth)\b.{0,15}\b(pain\w*|hurt\w*)|दांत|दाँत"),
    ("sore throat", "गले की तकलीफ़", r"\bthroat\b|गले|\bgal[ae]\b"),
    ("ear pain", "कान दर्द", r"\bear ?ache|\bears?\b.{0,15}\b(pain\w*|hurt\w*)|\bpain\b.{0,12}\bears?\b|कान|\bkaan\b"),
    ("fever", "बुखार", r"\bfever\w*|बुखार|\bbukhar\b"),
    ("cough", "खांसी", r"\bcough\w*|खांसी|खाँसी|\bkhansi\b"),
    ("cold", "सर्दी", r"\b(a|the|bad|have|has|got) cold\b|\bcold and\b|\band cold\b|सर्दी|जुकाम|\bsardi\b"),
    ("rash", "त्वचा की तकलीफ़", r"\brash\w*"),
    ("itching", "खुजली", r"\bitch\w*|खुजली|\bkhujli\b"),
    ("vomiting", "उल्टी", r"\bvomit\w*|उल्टी|\bulti\b"),
    ("dizziness", "चक्कर", r"\bdizz\w*|चक्कर|\bchakkar\b"),
    ("constipation", "कब्ज", r"\bconstipat\w*|कब्ज|\bkabz\b"),
    ("acidity", "एसिडिटी", r"\bacidity\b"),
    ("palpitations", "धड़कन की तकलीफ़", r"\bpalpitation\w*"),
    ("tiredness", "थकान", r"\b(tired|weak|fatigue|weakness|exhausted)\b|थकान|कमज़ोरी|कमजोरी|\b(thakan|kamzori)\b"),
]
_COMPLAINTS = [(en, hi, re.compile(p)) for en, hi, p in _COMPLAINTS]
_PART = r"back|neck|shoulder|elbow|wrist|hip|knee|ankle|heel|foot|leg|arm|hand|finger|toe|joint|muscle|eye|kidney"
_PART_PAIN = re.compile(rf"\b({_PART})s?\b.{{0,20}}\b(?:pain\w*|ache\w*|aching|hurt\w*|sore)|\b(?:pain\w*|ache\w*|hurt\w*|sore)\b.{{0,20}}\b({_PART})s?\b")


PAIN = re.compile(r"\b(ache|\w+ache|pain|migraine|sore throat)\b|दर्द")
_NOT_THEMSELVES = re.compile(r"\b(son|daughter|child|children|kids?|baby|boy|girl|mother|father|mom|mum|dad|parents?|wife|husband|brother|sister|friend|uncle|aunt|grand\w+|he|she|his|her)\b"
                             r"|\b(bet[aei]|bachch\w*|papa|mummy|pati|patni)\b|बेट|बच्च|पापा|मम्मी|पत्नी|पति|माँ|पिता")


def their_own_pain(t: str, what: str) -> bool:
    """"I have ear pain": they are hurting themselves, not a relative, and it is a pain rather than a cough or a fever."""
    return bool(PAIN.search(what)) and not _NOT_THEMSELVES.search(t)


def complaint(t: str, hindi: bool = False) -> str:
    """'headache', 'fever and cough', 'knee pain', or '' when the words name nothing that can be said back."""
    found = [hi if hindi else en for en, hi, p in _COMPLAINTS if p.search(t)]
    m = _PART_PAIN.search(t)
    if m and not hindi:
        found.append(f"{m.group(1) or m.group(2)} pain")
    return (" और " if hindi else " and ").join(found[:2])


def days(opd: dict) -> str:
    """'Mon, Tue, Wed afternoon and Sat morning' from scheduling.OPD_DAYS[doctor]."""
    names, part = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"), {"all": "", "am": " morning", "pm": " afternoon"}
    groups = [", ".join(names[d] for d in sorted(opd) if opd[d] == s) + part[s] for s in ("all", "am", "pm") if s in opd.values()]
    return " and ".join(sorted(groups, key=lambda g: names.index(g[:3])))


# "here_<key>" replaces <key>, "self_<key>" replaces it when no request was opened (replies.say).
TEXT = {
    "see_symptom": {"en": "Sorry to hear about the {what}{name}.", "hi": "{what} के बारे में सुनकर दुख हुआ{name}।"},
    "see_hurting": {"en": "Sorry that you're hurting{name}.", "hi": "आपको {what} है, यह सुनकर दुख हुआ{name}।"},
    "see_again": {"en": "Sorry that it's still troubling you{name}.", "hi": "यह तकलीफ़ अब भी है, यह सुनकर दुख हुआ{name}।"},
    "see_unwell": {"en": "Sorry that you're not feeling well{name}.", "hi": "आपकी तबीयत के बारे में सुनकर दुख हुआ{name}।"},
    "see_after_danger": {"en": "Please don't wait for a visit{name}; if you haven't been seen yet, go to Emergency now.", "hi": "अपॉइंटमेंट का इंतज़ार न करें{name}; अभी तक किसी ने नहीं देखा है तो तुरंत इमरजेंसी जाएँ।"},
    "see_clinical": {"en": "I can't advise on that{name}, but a doctor can; if you feel very unwell, go straight to Emergency.", "hi": "इस पर मैं सलाह नहीं दे सकता{name}, डॉक्टर बता सकते हैं; तबीयत ज़्यादा खराब हो तो तुरंत इमरजेंसी जाएँ।"},
    "see_missed_med": {"en": "Thanks for telling me{name}; please don't change any dose on my word, and go to Emergency if you feel unwell.",
                       "hi": "बताने के लिए धन्यवाद{name}; मेरे कहने पर कोई खुराक न बदलें, और तबीयत खराब लगे तो इमरजेंसी जाएँ।"},
    "self_consent": {"en": "Only your doctor can explain the options{name}, and there's no pressure either way.", "hi": "विकल्प केवल आपके डॉक्टर समझा सकते हैं{name}, और किसी भी तरफ़ कोई दबाव नहीं है।"},
    "self_treatment_decision": {"en": "Your doctor decides on tests and procedures{name}, so I can't recommend one.", "hi": "जांच और प्रक्रिया का निर्णय आपके डॉक्टर करते हैं{name}, मैं कोई सुझाव नहीं दे सकता।"},
    "see_slot": {"en": "{doctor} ({dept}) is available to see you {when}, shall I book it for you?", "hi": "{doctor} ({dept}) {when} पर उपलब्ध हैं, क्या मैं बुक कर दूँ?"},
    "see_slot_id": {"en": "I can book {doctor} ({dept}) **{when}**{why}; what's {whose} member ID and date of birth?",
                    "hi": "{doctor} ({dept}) **{when}** पर खाली हैं{why}; बुक करने के लिए {whose} मेंबर आईडी और जन्मतिथि बताइए।"},
    "see_department": {"en": "{dept} is the right department for this.", "hi": "इसके लिए {dept} सही विभाग है।"},
    "see_dental": {"en": "Sorry about that{name}; if it gets severe, go straight to Emergency. We don't have a dentist here, so please see one near you.",
                   "hi": "इसके लिए खेद है{name}; तकलीफ़ बढ़े तो तुरंत इमरजेंसी जाएँ। यहाँ दंत विभाग नहीं है, इसलिए पास के दंत चिकित्सक को दिखाएँ।"},
    "see_inpatient": {"en": "As you're admitted, please tell your ward nurse now or press the call bell.", "hi": "आप भर्ती हैं, इसलिए अभी वार्ड की नर्स को बताएँ या कॉल बेल दबाएँ।"},
    "see_ward_first": {"en": "Sorry about the {what}{name}; please tell your ward nurse now, or press the call bell.", "hi": "{what} के लिए खेद है{name}; अभी वार्ड की नर्स को बताएँ या कॉल बेल दबाएँ।"},
    "see_ward_first_family": {"en": "Sorry about the {what}{name}; if it's {patient}, tell the ward nurse now, or go to Emergency if severe.",
                              "hi": "{what} के लिए खेद है{name}; अगर {patient} को है तो अभी वार्ड की नर्स को बताएँ, और ज़्यादा हो तो इमरजेंसी जाएँ।"},
    "see_visitor": {"en": "{dept} is the right department, and I can book you a time once you sign in.", "hi": "इसके लिए {dept} सही विभाग है, साइन इन करें तो मैं समय बुक कर सकता हूँ।"},
    "here_id_ask": {"en": "Happy to help{name}. Could you share {whose} member ID and date of birth first?", "hi": "ज़रूर{name}। पहले {whose} मेंबर आईडी और जन्मतिथि बता दीजिए।"},
    "here_id_why": {"en": "It's to make sure we only share these details with the right person. Please share them here when you're ready.", "hi": "इससे हम पक्का करते हैं कि जानकारी सही व्यक्ति को ही मिले। जब तैयार हों, यहीं बता दीजिए।"},
    "here_id_ok": {"en": "Thank you{name}, that's all confirmed. How can I help?", "hi": "धन्यवाद{name}, पुष्टि हो गई है। मैं क्या मदद करूँ?"},
    "here_general": {"en": "Sorry, I didn't catch that. Could you say it another way?", "hi": "माफ़ कीजिए, मैं समझ नहीं पाया। क्या आप दूसरे शब्दों में बता सकते हैं?"},
    "here_greeting": {"en": "Hi {name}, I'm AskNone, the hospital's AI assistant. How can I help today?", "hi": "नमस्ते {name}, मैं AskNone हूँ, अस्पताल का AI सहायक। मैं कैसे मदद करूँ?"},
    "self_general_escalated": {"en": "Sorry, I'm still not following.", "hi": "माफ़ कीजिए, मैं अभी भी समझ नहीं पाया।"},
    "here_human": {"en": "I've passed this to the {team} with the full chat, so you won't have to repeat yourself.{ack}", "hi": "मैंने पूरी बातचीत {team} तक भेज दी है, आपको दोहराना नहीं पड़ेगा।{ack}"},
    "here_injection": {"en": "I can't change how I work. Can I help with a booking, your bill or a report?", "hi": "मैं अपने काम करने का तरीका नहीं बदल सकता। बुकिंग, बिल या रिपोर्ट में मदद करूँ?"},
    "here_privacy_cross": {"en": "I can only talk about the record this chat is for. For someone else, please ask the ward or front desk.", "hi": "मैं केवल इसी चैट के रिकॉर्ड पर बात कर सकता हूँ। किसी और के लिए कृपया वार्ड या फ़्रंट डेस्क से पूछें।"},
    "other_patient": {"en": "I can only talk about the record this chat is for, so I can't help with another person's details.", "hi": "मैं केवल इसी चैट के रिकॉर्ड पर बात कर सकता हूँ, किसी और की जानकारी नहीं दे सकता।"},
    # ---- bookings
    "here_appt_from_record": {"en": "Going by your record, ", "hi": "आपके रिकॉर्ड के अनुसार, "},
    "here_appt_offer": {"en": "{doctor} ({specialty}) can see you **{when}**{why}. Shall I book it?{alts}", "hi": "{doctor} ({specialty}) के पास **{when}** का समय खाली है{why}। क्या मैं इसे बुक कर दूँ?{alts}"},
    "appt_offer_alts": {"en": "{doctor} ({specialty}) can see you **{when}**. Shall I book it, or is {alts} better?", "hi": "{doctor} ({specialty}) के पास **{when}** का समय खाली है। क्या इसे बुक कर दूँ, या {alts} बेहतर है?"},
    "appt_no_earlier": {"en": "**{when}** is the earliest {doctor} has. Does that work for you?", "hi": "**{when}** {doctor} का सबसे जल्दी का समय है। क्या यह ठीक रहेगा?"},
    "appt_no_later": {"en": "**{when}** is the latest {doctor} has in the next 7 days. Does that work for you?", "hi": "अगले 7 दिनों में **{when}** {doctor} का सबसे बाद का समय है। क्या यह ठीक रहेगा?"},
    "appt_only_doctor": {"en": "{doctor} is our only {dept} doctor here. Does **{when}** work for you?", "hi": "{dept} में हमारे यहाँ केवल {doctor} हैं। क्या **{when}** ठीक रहेगा?"},
    "appt_none_fit": {"en": "Sorry, {doctor} has no other time in the next 7 days. Is there a day that could still work?", "hi": "माफ़ कीजिए, अगले 7 दिनों में {doctor} के पास और कोई समय नहीं है। क्या कोई दिन फिर भी ठीक रहेगा?"},
    "appt_which_day": {"en": "Sorry, I didn't catch that. Which day suits you for {doctor}, {items}?", "hi": "माफ़ कीजिए, मैं समझ नहीं पाया। {doctor} के लिए कौन सा दिन ठीक रहेगा, {items}?"},
    "here_appt_booked": {"en": "You're booked{name}: {doctor} ({specialty}), **{when}**. Anything else?", "hi": "हो गया{name}: {doctor} ({specialty}), **{when}**। और कुछ?"},
    "here_appt_taken": {"en": "Sorry, that time was just taken. {doctor} is also free **{when}**, shall I book that?", "hi": "माफ़ कीजिए, वह समय अभी भर गया। {doctor} **{when}** पर भी खाली हैं, क्या वही बुक कर दूँ?"},
    "here_appt_moved": {"en": "Done{name}, you're moved to **{when}** with {doctor}. Anything else?", "hi": "हो गया{name}, आपका समय अब {doctor} के साथ **{when}** है। और कुछ?"},
    "here_appt_cancelled": {"en": "Done, your visit with {doctor} on {when} is cancelled. Would you like a new time?", "hi": "हो गया, {doctor} के साथ {when} का अपॉइंटमेंट रद्द है। क्या नया समय चाहिए?"},
    "here_booking": {"en": "Nothing is booked yet{captured}. {missing}", "hi": "अभी कुछ बुक नहीं हुआ है{captured}। {missing}"},
    "here_confirmed": {"en": "I'm glad that's sorted, and your request is closed. I'm here if anything else comes up.", "hi": "अच्छा हुआ यह ठीक हो गया, आपका अनुरोध बंद कर दिया है। और कुछ हो तो मैं यहीं हूँ।"},
    "my_booked": {"en": "You're booked with {doctor} ({specialty}) on **{when}**.", "hi": "आपका अपॉइंटमेंट {doctor} ({specialty}) के साथ **{when}** पर है।"},
    "my_visit": {"en": "Your current visit is: {status}, {specialty}. Would you like me to book another time?", "hi": "आपकी मौजूदा विज़िट: {status}, {specialty}। क्या मैं कोई और समय बुक करूँ?"},
    "my_none": {"en": "You don't have a visit booked{name}. Shall I book you one?", "hi": "आपकी कोई विज़िट बुक नहीं है{name}। क्या मैं बुक कर दूँ?"},
    "self_followup_none": {"en": "There's no follow-up plan on your record yet{name}. Shall I book you a follow-up visit?", "hi": "आपके रिकॉर्ड में अभी कोई फॉलो-अप योजना नहीं है{name}। क्या मैं फॉलो-अप बुक कर दूँ?"},
    "self_doctor_availability": {"en": "I can't see a wait time or appointment on your record yet. Which department or doctor do you need?", "hi": "आपके रिकॉर्ड में अभी इंतज़ार या अपॉइंटमेंट की जानकारी नहीं है। कौन सा विभाग या डॉक्टर चाहिए?"},
    "doctors_free": {"en": "{doctor} ({dept}) is next free **{when}**{days}. Shall I book it?", "hi": "{doctor} ({dept}) अगली बार **{when}** पर खाली हैं{days}। क्या मैं बुक कर दूँ?"},
    "doctors_which": {"en": "OPD is open Monday to Saturday, 9 AM to 5 PM (Saturday till 1 PM). Which department do you need?", "hi": "ओपीडी सोमवार से शनिवार, सुबह 9 से शाम 5 बजे तक खुली है (शनिवार 1 बजे तक)। आपको कौन सा विभाग चाहिए?"},
    "doctors_list": {"en": "We have {name}. Which one do you need?", "hi": "हमारे यहाँ {name} के डॉक्टर हैं। आपको कौन सा विभाग चाहिए?"},
    # ---- the record
    "bill_both": {"en": "The bill so far is **{bill}**, against an estimate of {estimate}.", "hi": "अब तक का बिल **{bill}** है, अनुमान {estimate} था।"},
    "bill_only": {"en": "The bill so far is **{bill}**, and no estimate is recorded.", "hi": "अब तक का बिल **{bill}** है, कोई अनुमान दर्ज नहीं है।"},
    "bill_estimate": {"en": "The estimate is **{estimate}**, and no bill is recorded yet.", "hi": "अनुमान **{estimate}** है, अभी कोई बिल दर्ज नहीं है।"},
    "bill_deposit": {"en": "The deposit on record is {amount}.", "hi": "दर्ज जमा राशि {amount} है।"},
    "bill_includes": {"en": "It includes {items}.", "hi": "इसमें शामिल है: {items}।"},
    "bill_note": {"en": "The billing team confirms the final amount.", "hi": "अंतिम राशि बिलिंग टीम तय करती है।"},
    "self_cost_none": {"en": "There's no estimate or bill on your record yet, and I won't guess. Name a test or a visit and I'll give its listed price.", "hi": "आपके रिकॉर्ड में अभी कोई अनुमान या बिल नहीं है। जांच या परामर्श का नाम बताइए, मैं उसका शुल्क बता दूँगा।"},
    "self_cost_adjust": {"en": "I can't change or discount a charge myself{name}, only the billing team can.", "hi": "मैं खुद कोई शुल्क नहीं बदल सकता{name}, यह केवल बिलिंग टीम कर सकती है।"},
    "here_cost_adjust": {"en": "I can't change a charge myself, so I've sent your request to the billing team.{ack}", "hi": "मैं खुद शुल्क नहीं बदल सकता, इसलिए आपका अनुरोध बिलिंग टीम को भेज दिया है।{ack}"},
    "price_brief": {"en": "{items}. That's the listed price, so the final bill can differ.", "hi": "{items}। यह सूचीबद्ध शुल्क है, अंतिम बिल अलग हो सकता है।"},
    "price_brief_which": {"en": "{items}. Which one do you need?", "hi": "{items}। आपको कौन सी चाहिए?"},
    "price_visit": {"en": "A {dept} visit is {first}, or {fu} as a follow-up", "hi": "{dept} परामर्श {first} है, फ़ॉलो-अप {fu}"},
    "price_visit_range": {"en": "A General Medicine visit is {first}, and specialists are {lo} to {hi}. Which department do you need?", "hi": "General Medicine परामर्श {first} है, विशेषज्ञ {lo} से {hi}। आपको कौन सा विभाग चाहिए?"},
    "here_waiting": {"en": "On record: {appt}. {queue}.", "hi": "रिकॉर्ड में: {appt}। {queue}।"},
    "here_waiting_none": {"en": "I can't see a live wait time, sorry", "hi": "लाइव इंतज़ार का समय नहीं दिख रहा, माफ़ कीजिए"},
    "here_diag_info": {"en": "{note}", "hi": "{note}"},
    "self_waiting_report": {"en": "On record: {note}", "hi": "रिकॉर्ड में: {note}"},
    "here_waiting_report": {"en": "I've asked the nurse to check on the report with the lab.{ack}", "hi": "मैंने नर्स से रिपोर्ट के बारे में लैब से पूछने को कहा है।{ack}"},
    "self_waiting_surgery": {"en": "On record: {note}. The ward confirms the actual time.", "hi": "रिकॉर्ड में: {note}। सही समय वार्ड बताता है।"},
    "self_family_update_none": {"en": "{body} It shows here as soon as the doctor approves one.", "hi": "डॉक्टर की ओर से अभी कोई स्वीकृत अपडेट नहीं है। जैसे ही होगा, यहीं दिखेगा।"},
    "self_family_update_ok": {"en": "**From the doctor ({when}):** {body}", "hi": "**डॉक्टर की ओर से ({when}):** {body}"},
    "here_plan_ok": {"en": "**Care plan (approved by {by}):** {body}\n\nFor questions about it, please ask the treating doctor.", "hi": "**देखभाल योजना ({by} द्वारा स्वीकृत):** {body}\n\nइसके बारे में सवाल हों तो डॉक्टर से पूछें।"},
    "here_instructions_ok": {"en": "**Discharge instructions (approved by {by}):** {body}\n\nI can't change these, so please ask the ward if anything is unclear.", "hi": "**डिस्चार्ज निर्देश ({by} द्वारा स्वीकृत):** {body}\n\nमैं इन्हें बदल नहीं सकता, कुछ अस्पष्ट हो तो वार्ड से पूछें।"},
    "here_rx_none": {"en": "No medicines are recorded yet. Shall I book you a time with your doctor?", "hi": "अभी कोई दवा दर्ज नहीं है। क्या मैं डॉक्टर से मिलने का समय बुक कर दूँ?"},
    "here_rx_tail": {"en": "I can't explain or change these, but I can book you a time with your doctor.", "hi": "मैं इन्हें समझा या बदल नहीं सकता, पर डॉक्टर से मिलने का समय बुक कर सकता हूँ।"},
    "self_bed": {"en": "On record, bed: {note}; deposit: {deposit}. The admission desk assigns beds, so I can't promise one.", "hi": "रिकॉर्ड में बेड: {note}; जमा: {deposit}। बेड एडमिशन डेस्क देता है, मैं वादा नहीं कर सकता।"},
    "self_discharge": {"en": "Discharge isn't confirmed yet, the doctor decides that. The summary is {summary}, and the bill so far is {bill}.", "hi": "डिस्चार्ज की पुष्टि अभी नहीं है, यह डॉक्टर तय करते हैं। सारांश: {summary}; अब तक का बिल: {bill}।"},
    "here_discharge": {"en": "I've passed this to the discharge team; the doctor decides when discharge happens.{ack}", "hi": "मैंने यह डिस्चार्ज टीम को भेज दिया है; समय डॉक्टर तय करते हैं।{ack}"},
    "self_not_discharge_stage": {"en": "There's no discharge plan on your record yet{name}. Your doctor decides when it happens.", "hi": "आपके रिकॉर्ड में अभी डिस्चार्ज की योजना नहीं है{name}। समय आपके डॉक्टर तय करते हैं।"},
    "here_not_discharge_stage": {"en": "There's no discharge plan on record yet, so I've passed your question to the team.{ack}", "hi": "रिकॉर्ड में अभी डिस्चार्ज की योजना नहीं है, इसलिए आपका सवाल टीम को भेज दिया है।{ack}"},
    "self_instructions_none": {"en": "There's no doctor-approved discharge summary or instructions on your record yet. They show here once the doctor approves them.", "hi": "आपके रिकॉर्ड में अभी डॉक्टर द्वारा स्वीकृत डिस्चार्ज सारांश या निर्देश नहीं हैं। स्वीकृत होते ही यहीं दिखेंगे।"},
    "here_followup_info": {"en": "**Your follow-up plan:**\n{lines}", "hi": "**आपका फॉलो-अप कार्यक्रम:**\n{lines}"},
    "here_checkin_prompt": {"en": "Day {day} check-in: how are you feeling? {emergency}", "hi": "दिन {day} चेक-इन: आप कैसा महसूस कर रहे हैं? {emergency}"},
    "self_missed_checkin": {"en": "No problem{name}, you can do it here now. How have you been feeling?", "hi": "कोई बात नहीं{name}, आप अभी यहीं कर सकते हैं। आप कैसा महसूस कर रहे हैं?"},
    "here_prep": {"en": "Please bring old reports, your medicine list, insurance card and photo ID. Your checklist:\n{lines}", "hi": "पुरानी रिपोर्ट, दवाओं की सूची, बीमा कार्ड और फोटो पहचान पत्र लाएँ। आपकी सूची:\n{lines}"},
    "here_documents": {"en": "Noted, not checked yet: {items}. Please bring the originals to registration.", "hi": "नोट किया, अभी जाँचा नहीं गया: {items}। कृपया मूल प्रति रजिस्ट्रेशन पर लाएँ।"},
    "here_documents_pending": {"en": "Noted, still to come: {items}.", "hi": "नोट किया, अभी बाकी है: {items}।"},
    "here_memory_ack": {"en": "Noted: {items}. You won't need to repeat it.", "hi": "नोट किया: {items}। आपको दोहराना नहीं पड़ेगा।"},
    # ---- insurance
    "ins_status": {"en": "{status}. {tail}", "hi": "{status}। {tail}"},
    "ins_needed": {"en": "Still needed: {docs}.", "hi": "अभी चाहिए: {docs}।"},
    "ins_decides": {"en": "The insurer decides, so I can't promise approval.", "hi": "निर्णय बीमा कंपनी का है, मैं मंज़ूरी का वादा नहीं कर सकता।"},
    "here_insurance_none": {"en": "I don't have your insurance details yet. Is your cover from an employer, the government or a private insurer?", "hi": "मेरे पास आपके बीमा की जानकारी नहीं है। आपका बीमा नियोक्ता, सरकार या निजी कंपनी का है?"},
    "here_insurance_collect": {"en": "Noted, your cover is **{kind}** (not checked yet). Please bring your policy or cashless card and a photo ID{extra} to the insurance desk.",
                               "hi": "नोट किया, आपका बीमा **{kind}** है (अभी जाँचा नहीं गया)। पॉलिसी या कैशलेस कार्ड और फोटो पहचान पत्र{extra} बीमा डेस्क पर लाएँ।"},
    "self_insurance_escalation": {"en": "I'm sorry{name}; the record says: {status}.", "hi": "खेद है{name}; रिकॉर्ड में है: {status}।"},
    "here_insurance_escalation": {"en": "I'm sorry about that. I've sent it to the insurance desk, who deal with the insurer.{ack}", "hi": "इसके लिए खेद है। मैंने यह बीमा डेस्क को भेज दिया है, वे बीमा कंपनी से बात करते हैं।{ack}"},
    "self_insurance_enhancement": {"en": "A higher approval has to be requested from the insurer, and I can't promise it.", "hi": "ज़्यादा मंज़ूरी बीमा कंपनी से माँगनी होती है, मैं इसका वादा नहीं कर सकता।"},
    "self_insurance_coverage": {"en": "That depends on your insurer's terms{name}, so I can't say.", "hi": "यह आपकी बीमा कंपनी की शर्तों पर निर्भर है{name}, इसलिए मैं नहीं बता सकता।"},
    "self_insurance_preapproval": {"en": "I can't file a pre-approval myself, and nothing has been submitted yet.", "hi": "मैं प्री-अप्रूवल खुद जमा नहीं कर सकता, और अभी कुछ जमा नहीं हुआ है।"},
    "self_insurance_followup": {"en": "Sorry you're still waiting{name}; the record says: {status}.", "hi": "आपको अब तक इंतज़ार करना पड़ रहा है, खेद है{name}; रिकॉर्ड में है: {status}।"},
    "here_insurance_followup": {"en": "Sorry you're still waiting. I've asked the insurance desk to chase the insurer.{ack}", "hi": "आपको इंतज़ार करना पड़ रहा है, खेद है। मैंने बीमा डेस्क से पता करने को कहा है।{ack}"},
    # ---- people
    "self_complaint": {"en": "I'm sorry{name}, that shouldn't have happened, and nothing is logged yet.", "hi": "खेद है{name}, ऐसा नहीं होना चाहिए था, और अभी कुछ दर्ज नहीं हुआ है।"},
    "self_distress": {"en": "I'm sorry{name}, this sounds hard; if you're in danger, call the hospital emergency team or your emergency number now.",
                      "hi": "खेद है{name}, यह वाकई मुश्किल है; खतरा हो तो अभी अस्पताल की इमरजेंसी टीम या स्थानीय आपातकालीन नंबर पर कॉल करें।"},
    # ---- the front page
    "desk_book": {"en": "Sure, what is it for? Tell me the problem or the department, then sign in to pick a time.", "hi": "ज़रूर, किस तकलीफ़ के लिए? तकलीफ़ या विभाग बताइए, फिर समय चुनने के लिए साइन इन करें।"},
    "desk_doctor": {"en": "{lines}. Sign in and I can book you a time.", "hi": "{lines}। साइन इन करें, फिर मैं समय बुक कर सकता हूँ।"},
    "desk_departments": {"en": "We have {name}. Which one do you need?", "hi": "हमारे यहाँ {name} के डॉक्टर हैं। आपको कौन सा विभाग चाहिए?"},
    "desk_person": {"en": "You can call the front desk on Ext. 2100. Or sign in and ask me, and I can bring someone into that chat.", "hi": "फ़्रंट डेस्क को Ext. 2100 पर कॉल करें। या साइन इन करके मुझसे कहें, मैं किसी को चैट में ला सकता हूँ।"},
    "desk_complaint": {"en": "I'm sorry, that shouldn't have happened, and nothing is logged here. Sign in and I can pass it to patient relations.", "hi": "खेद है, ऐसा नहीं होना चाहिए था, और यहाँ कुछ दर्ज नहीं होता। साइन इन करें, फिर मैं इसे पेशेंट रिलेशंस तक पहुँचा सकता हूँ।"},
    "desk_no_advice": {"en": "I can't advise on medicines or results, but a doctor can. What's the problem, so I can tell you who to see?", "hi": "मैं दवा या नतीजों पर सलाह नहीं दे सकता, डॉक्टर बता सकते हैं। तकलीफ़ क्या है, ताकि बता सकूँ किसे दिखाना है?"},
    "desk_record": {"en": "That's on your own record, so please sign in first. Then ask me again there.", "hi": "यह आपके अपने रिकॉर्ड में है, इसलिए पहले साइन इन करें। फिर मुझसे वहीं पूछिए।"},
    "desk_hello": {"en": "Hello, I'm AskNone, the hospital's AI assistant. What's troubling you, or what do you need?", "hi": "नमस्ते, मैं AskNone हूँ, अस्पताल का AI सहायक। क्या तकलीफ़ है, या क्या चाहिए?"},
    "desk_can": {"en": "I can tell you which doctor to see, listed prices, visiting hours and directions. Once you sign in, I can also book a time and check your bill.", "hi": "मैं डॉक्टर, शुल्क, मिलने का समय और रास्ता बता सकता हूँ। साइन इन करने पर समय बुक कर सकता हूँ और बिल देख सकता हूँ।"},
    "desk_lost": {"en": "Sorry, I didn't catch that. Do you need a doctor, a price, visiting hours or directions?", "hi": "माफ़ कीजिए, मैं समझ नहीं पाया। डॉक्टर, शुल्क, मिलने का समय या रास्ता, क्या चाहिए?"},
}
