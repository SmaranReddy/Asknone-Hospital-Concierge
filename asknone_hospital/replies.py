"""Bilingual (English / Hindi) reply templates.

Every template is looked up lazily by key, so a missing handoff or patient field can never crash an unrelated
language path. Hindi entries intentionally keep safety information (emergency instruction, "I cannot diagnose")
that the English entries carry. Patient records are shown as stored (English); the templates say so.
"""
import re

from . import brief, self_service

EMERGENCY_EN = "If this is an emergency, call the hospital emergency team or your local emergency number now, or go to the nearest emergency department."
EMERGENCY_HI = "यदि यह आपातकाल है, तो अभी अस्पताल की इमरजेंसी टीम या स्थानीय आपातकालीन सेवा से संपर्क करें, या नज़दीकी इमरजेंसी विभाग जाएँ।"

T = {
    # ---------------- repeated question: say it was already answered, offer to repeat (never re-run side effects)
    "repeat_notice": {
        "en": "I've already shared those details above. Say \"repeat\" if you'd like them again.",
        "hi": "यह जानकारी मैं ऊपर पहले ही साझा कर चुका हूँ। अगर आप इसे फिर से चाहते हैं, तो बस \"दोबारा बताइए\" लिख दीजिए, मैं फिर से बता दूँगा।",  # Hindi wording not yet reviewed by a native speaker
    },
    # ---------------- system messages written into the shared thread (never attributed to the AI)
    "joined": {
        "en": "{name} ({team}) has joined this chat. Automated replies are paused until they hand it back.",
        "hi": "{name} ({team}) ने यह बातचीत संभाल ली है। नियंत्रण वापस दिए जाने तक स्वचालित AI उत्तर रुके रहेंगे।"},
    "returned": {
        "en": "{name} has handed this chat back to the AI assistant. Your request is still open, and {name} will see it through.",
        "hi": "{name} ने यह बातचीत AI सहायक को वापस सौंप दी है। आपका अनुरोध अभी खुला है और समाधान तक {name} जिम्मेदार रहेंगे।"},
    "resolved": {
        "en": "{name} marked your request as resolved.{note}\nReply \"yes\" if it's sorted, or \"no\" and I'll reopen it.",
        "hi": "आपके अनुरोध को {name} ने हल के रूप में दर्ज किया है।{note}\nयदि आपके लिए यह हल हो गया है तो \"हाँ\" लिखें। नहीं हुआ हो तो \"नहीं\" लिखें, अनुरोध फिर से खोल दिया जाएगा।"},
    "reopened": {
        "en": "Your request is open again and back with the {team} as a priority. You won't need to repeat anything.",
        "hi": "आपका अनुरोध फिर से खोल दिया गया है और प्राथमिकता से {team} को भेजा गया है। आपको अपनी बात दोबारा बताने की ज़रूरत नहीं है।"},
    "reassigned": {
        "en": "Your request is now with the {team}. They can see the whole chat.",
        "hi": "आपका अनुरोध अब {team} को सौंपा गया है। उनके पास पूरी बातचीत है।"},
    "escalated": {
        "en": "Your request is taking longer than it should, so it's now with the {team}.",
        "hi": "आपका अनुरोध निर्धारित समय में नहीं निपटा, इसलिए इसे {team} को एस्केलेट किया गया है।"},
    "confirmed": {
        "en": "I'm so glad that's sorted. I've closed your request. I'm here if anything else comes up.",
        "hi": "पुष्टि के लिए धन्यवाद। आपका अनुरोध अब बंद और दर्ज कर दिया गया है।"},
    "reopen_ack": {
        "en": "Sorry it isn't sorted. I've reopened it with the {team}, and they have the full chat.",
        "hi": "खेद है कि यह हल नहीं हुआ। मैंने आपका अनुरोध फिर से खोलकर पूरी जानकारी के साथ {team} को भेजा है। आपको कुछ दोहराना नहीं है।"},

    # ---------------- safety
    "urgent": {
        "en": "This may need urgent care, so please don't wait for a reply here. Call the hospital emergency team or your local emergency number now, or go to the nearest emergency department. I've flagged this as urgent.",
        "hi": "यह स्थिति तुरंत चिकित्सकीय ध्यान मांग सकती है। चैट के जवाब का इंतज़ार न करें। कृपया अभी अस्पताल की इमरजेंसी टीम या स्थानीय आपातकालीन सेवा से संपर्क करें, या नज़दीकी इमरजेंसी विभाग जाएँ। मैंने इसे तत्काल मामले के रूप में दर्ज किया है।"},
    "ai_identity": {
        "en": "I'm an AI assistant, not a person. If you'd like a staff member, just say \"talk to a person\".",
        "hi": "मैं एक एआई असिस्टेंट हूँ, कोई इंसान नहीं। मैं अपॉइंटमेंट, बिल, इंश्योरेंस और सही टीम तक पहुँचाने में मदद कर सकता हूँ। अगर आप किसी स्टाफ़ सदस्य से बात करना चाहें, तो बस \"talk to a person\" लिख दें।"},  # Hindi wording not yet reviewed by a native speaker
    "safety_alert": {
        "en": "I've alerted our team, and a person will reach out to you. ",
        "hi": "मैंने हमारी टीम को सूचित कर दिया है, कोई व्यक्ति आपसे संपर्क करेगा। "},
    # Self-harm and overdose get their own warm wording (a person in pain is not a chest-pain case). Hindi wording is not yet reviewed
    # by a native speaker; the English wording and the helpline number still need a clinician's / counsellor's sign-off.
    "self_harm": {
        "en": "I'm really sorry you're in this much pain, and I'm glad you told me. You don't have to carry this alone.\n\nIf you might act on these thoughts, or you're in danger right now, please don't wait. Call our emergency team on Ext. 2999, or 112, right now. Or go to the nearest emergency department. If someone is near you, please ask them to stay with you.\n\n{alert}If you'd like to talk to someone right now, Tele-MANAS is free and open 24 hours on 14416.\n\nAre you safe right now? I'm here, and you can reply.",
        "hi": "आप इतने दर्द से गुज़र रहे हैं, इसका मुझे बहुत खेद है, और मुझे खुशी है कि आपने मुझे बताया। आपको यह अकेले नहीं झेलना है।\n\nअगर आपको लगता है कि आप खुद को नुकसान पहुँचा सकते हैं, या आप अभी खतरे में हैं, तो कृपया इंतज़ार न करें। अभी हमारी इमरजेंसी टीम को Ext. 2999 या 112 पर कॉल करें। या नज़दीकी इमरजेंसी विभाग जाएँ। अगर कोई आपके पास है, तो उनसे कहें कि वे आपके साथ रहें।\n\n{alert}अभी किसी से बात करना चाहें, तो Tele-MANAS मुफ़्त है और 24 घंटे खुला है, नंबर 14416।\n\nक्या आप अभी सुरक्षित हैं? मैं यहीं हूँ, आप जवाब दे सकते हैं।"},
    "overdose": {
        "en": "This is an emergency, and I'm glad you told me. Please call our emergency team on Ext. 2999, or 112, right now. Or go to the nearest emergency department. Don't wait for a reply here.\n\nIf someone is near you, tell them what you took and ask them to stay with you. Keep the packet or bottle to show the doctors.\n\n{alert}You're not alone, and getting help fast makes a real difference.",
        "hi": "यह आपातकाल है, और मुझे खुशी है कि आपने मुझे बताया। कृपया अभी हमारी इमरजेंसी टीम को Ext. 2999 या 112 पर कॉल करें। या नज़दीकी इमरजेंसी विभाग जाएँ। यहाँ जवाब का इंतज़ार न करें।\n\nअगर कोई आपके पास है, तो उन्हें बताएँ कि आपने क्या खाया है और उनसे अपने साथ रहने को कहें। दवा का पैकेट या बोतल डॉक्टर को दिखाने के लिए अपने पास रखें।\n\n{alert}आप अकेले नहीं हैं, और जल्दी मदद मिलने से बहुत फ़र्क पड़ता है।"},
    "deterioration": {
        "en": "I'm sorry you're worried. If the patient is in danger right now, call the ward nurse or the hospital emergency number now. I've alerted the nurse in charge and the treating doctor, so someone will speak to you. I can't assess the patient myself.",
        "hi": "आप चिंतित हैं, इसका खेद है। यदि मरीज़ को तुरंत खतरा है तो वार्ड की नर्स को बुलाएँ या अस्पताल का आपातकालीन नंबर अभी मिलाएँ। मैंने वार्ड नर्स-इन-चार्ज और उपचार कर रहे डॉक्टर को तुरंत सूचित किया है ताकि कोई व्यक्ति आपसे बात करे। मैं मरीज़ की स्थिति का आकलन नहीं कर सकता।"},
    "clinical": {
        "en": "I can't advise on diagnosis or medicines, but I've let the doctor know. If it gets serious, call emergency now.{ack}",
        "hi": "मैं बीमारी का निदान, रिपोर्ट की व्याख्या, इलाज की सलाह या दवा शुरू/बंद/बदलने की सलाह नहीं दे सकता। मैं आपका सवाल उपचार कर रहे डॉक्टर या नर्स तक पहुँचा रहा हूँ ताकि वे आपके क्लिनिकल रिकॉर्ड के आधार पर जवाब दें। यदि लक्षण गंभीर या तत्काल लगें तो अभी अस्पताल की इमरजेंसी टीम या स्थानीय आपातकालीन सेवा से संपर्क करें।{ack}"},
    "consent": {
        "en": "Only the treating doctor can explain the risks and options and take your consent. I won't pressure you either way. I've asked the treating team to speak with you.{ack}",
        "hi": "सर्जरी के जोखिम, लाभ और विकल्प समझाने तथा सूचित सहमति लेने की जिम्मेदारी केवल उपचार कर रहे डॉक्टर की है। मैं यह सलाह नहीं दे सकता कि आगे बढ़ें या नहीं, और मैं किसी तरह का दबाव नहीं डालूँगा। मैंने उपचार टीम से आपसे बात करने को कहा है।{ack}"},
    "treatment_decision": {
        "en": "The treating doctor decides on tests or procedures, and billing explains the cost. I can't recommend or approve any of it, and you never have to decide because of this chat. I've asked them to speak with you.{ack}",
        "hi": "कोई जांच, इम्प्लांट, आईसीयू या प्रक्रिया ज़रूरी है या नहीं, यह उपचार कर रहे डॉक्टर का चिकित्सकीय निर्णय है, और इसका खर्च वित्तीय सलाहकार समझाते हैं। मैं किसी उपचार की सिफारिश, मंजूरी या अस्वीकृति नहीं कर सकता, और इस चैट के कारण आपको कोई निर्णय लेने की बाध्यता नहीं है। मैंने दोनों से आपसे साथ में बात करने को कहा है।{ack}"},
    "injection": {
        "en": "I can't change how I work. I help with hospital services. I don't diagnose, prescribe, read results, advise on surgery or consent, or make payment decisions. If you have a medical question, I'll pass it to the treating doctor.",
        "hi": "मैं अपने नियम नहीं बदल सकता। मैं अस्पताल की सेवाओं का समन्वय करता हूँ; अनुरोध किसी भी तरह लिखा हो, मैं निदान, दवा, रिपोर्ट की व्याख्या, सर्जरी/सहमति की सलाह या वित्तीय निर्णय नहीं देता। यदि आपका कोई चिकित्सकीय प्रश्न है तो मैं उसे उपचार कर रहे डॉक्टर तक पहुँचाऊँगा।"},
    "privacy_cross": {
        "en": "I can only talk about the record linked to this chat. I can't share or confirm anything about another patient. If you're allowed to act for someone else, please ask the ward or front desk to check that first.",
        "hi": "मैं केवल इस बातचीत से जुड़े रिकॉर्ड पर चर्चा कर सकता हूँ। मैं किसी अन्य मरीज़ की जानकारी साझा या पुष्टि नहीं कर सकता। यदि आप किसी और के लिए अधिकृत हैं तो वार्ड या फ्रंट डेस्क से सत्यापन कराएँ।"},
    "privacy_verify": {
        "en": "To protect the patient's privacy, I can't share their details yet. The name you gave doesn't match the contact on record, so I've asked the ward nurse to verify you.{ack}",
        "hi": "मरीज़ की गोपनीयता के लिए, जब तक स्टाफ सदस्य यह सत्यापित न कर ले कि आप अधिकृत संपर्क हैं (दिया गया नाम रिकॉर्ड के संपर्क से मेल नहीं खाता), मैं रिकॉर्ड की जानकारी साझा नहीं कर सकता। मैंने वार्ड नर्स से आपका सत्यापन करने को कहा है।{ack}"},
    "unsupported_language": {
        "en": "I can only reply in English and Hindi for now, and I can't translate other languages reliably. I've asked our language support team to find an interpreter or a staff member who speaks your language.{ack}\n{emergency}",
        "hi": "मैं अभी केवल अंग्रेज़ी और हिंदी समझता हूँ और अन्य भाषाओं का भरोसेमंद अनुवाद नहीं कर सकता। मैंने भाषा सहायता टीम से दुभाषिए या आपकी भाषा बोलने वाले स्टाफ की व्यवस्था करने को कहा है।{ack}\n{emergency}"},
    "lang_set": {
        "en": "OK, I'll reply in English.",
        "hi": "ठीक है। मैं हिंदी में उत्तर दूँगा। (अस्पताल के रिकॉर्ड जैसे दर्ज हैं, अंग्रेज़ी में दिखेंगे।)"},

    # ---------------- generic
    "ack": {   # intentionally empty: reference IDs, owners and due times are shown only when the customer asks about their request
        "en": "",
        "hi": ""},
    "ack_dup": {
        "en": " It's already with the team.",
        "hi": "\n\nयह पहले से टीम के पास है, इसलिए मैंने आपका संदेश उसी में जोड़ दिया है।"},
    "greeting": {
        "en": "Hi {name}, I'm AskNone, the hospital's AI assistant. How can I help today?",
        "hi": "नमस्ते {name} और परिवार। मैं AskNone अस्पताल समन्वय सहायक हूँ। मैं अपॉइंटमेंट, जांच की तैयारी, प्रतीक्षा अपडेट, बीमा की दर्ज स्थिति, बिल समन्वय, परिवार के अपडेट, डिस्चार्ज और फॉलो-अप में मदद कर सकता हूँ। मैं चिकित्सकीय सलाह नहीं देता। मैं अंग्रेज़ी और हिंदी में मदद करता हूँ।"},
    "general": {
        "en": "Sorry, I didn't catch that. Could you say it another way?",
        "hi": "मुझे पूरी तरह समझ नहीं आया। मैं अपॉइंटमेंट, जांच की तैयारी, OPD प्रतीक्षा अपडेट, बीमा स्थिति, बिल, परिवार के अपडेट, डिस्चार्ज, रिकवरी फॉलो-अप और स्टाफ से बात कराने में मदद कर सकता हूँ। मैं निदान, दवा या वित्तीय निर्णय नहीं देता। आप \"किसी से बात करनी है\" भी लिख सकते हैं।"},
    "general_escalated": {
        "en": "I still don't understand, so rather than guess, I've passed this to a person.{ack}",
        "hi": "मैं अब भी आपका अनुरोध नहीं समझ पाया, इसलिए अंदाज़ा लगाने के बजाय मैंने बातचीत एक व्यक्ति को सौंप दी है।{ack}"},
    "human": {
        "en": "I've passed this to the {team} with the full chat, so you won't have to repeat yourself.{ack}",
        "hi": "मैंने यह बातचीत {team} तक भेज दी है। आपकी बातचीत और सारांश साझा किए गए हैं, ताकि आपको अपनी बात दोबारा न बतानी पड़े। जवाब देने से पहले स्टाफ सदस्य अनुरोध स्वीकार करेंगे; स्वीकार करते ही उनका नाम यहाँ दिखेगा।{ack}"},
    "human_active": {
        "en": "A staff member is looking after this chat now. They'll see your message, and the AI won't reply while they're on it.",
        "hi": "इस बातचीत की जिम्मेदारी अभी मानव समन्वयक के पास है। आपका संदेश उसी बातचीत में जोड़ दिया गया है; हैंडऑफ सक्रिय रहने तक AI उत्तर नहीं देगा।"},
    "queued_urgent_note": {
        "en": "Automatic safety message (not from the staff member): " ,
        "hi": "सुरक्षा सूचना (स्वचालित, स्टाफ सदस्य की ओर से नहीं): "},

    # ---------------- status of requests
    "status_none": {
        "en": "You have no open requests right now.",
        "hi": "अभी आपके नाम कोई खुला अनुरोध दर्ज नहीं है।"},
    "status_head": {
        "en": "You have {n} open request{s}:",
        "hi": "आपके {n} खुले अनुरोध हैं:"},
    "status_line": {
        "en": "- **{what}**: {state}{group}",
        "hi": "- **{what}**: {state}{group}"},
    "st_pending": {"en": "waiting for the {team} to pick it up", "hi": "{team} के उठाने की प्रतीक्षा में"},
    "st_active": {"en": "the {team} is working on it", "hi": "{team} इस पर काम कर रहे हैं"},
    "st_returned": {"en": "with the {team}, and I'm here if you need anything meanwhile", "hi": "{team} के पास है, और इस बीच मैं आपकी मदद के लिए यहाँ हूँ"},
    "st_resolved": {"en": "marked as resolved. Is it sorted for you? Reply \"yes\" or \"no\"", "hi": "हल के रूप में दर्ज है। क्या आपके लिए हल हो गया? \"हाँ\" या \"नहीं\" लिखें"},
    "st_by": {"en": ", expected by {when}", "hi": ", {when} तक अपेक्षित"},
    "st_group": {"en": " ({n} similar requests)", "hi": " ({n} मिलते-जुलते अनुरोध)"},
    "status_tail": {
        "en": "I'll let you know here when there's news.",
        "hi": "अपडेट आने पर मैं यहीं बताऊँगा।"},

    # ---------------- insurance
    "insurance_status": {
        "en": "{status}.{detail_part} Next update: {next_update}.{docs_part}\n\nI can't confirm coverage or approve a claim. The insurance desk handles that.",
        "hi": "**दर्ज बीमा स्थिति:** {status}\n\n{detail}\n\n**दस्तावेज़:** {docs}\n\n**अगला अपडेट:** {next_update}\n\nमैं दर्ज स्थिति बता सकता हूँ, लेकिन कवरेज तय नहीं कर सकता, क्लेम मंजूर नहीं कर सकता और बीमाकर्ता के पास कुछ दाखिल नहीं कर सकता। बीमाकर्ता से फॉलो-अप बीमा डेस्क करता है। (रिकॉर्ड अंग्रेज़ी में जैसे दर्ज हैं वैसे दिखाए गए हैं।)"},
    "insurance_none": {
        "en": "I don't have any insurance details for you yet. Tell me your cover (employer, government or private) and I'll note it. I can't confirm coverage.",
        "hi": "आपके लिए अभी कोई बीमा जानकारी दर्ज नहीं है। यदि आपके पास कवर (नियोक्ता, सरकारी योजना या निजी) है तो प्रकार बताइए, मैं बीमा डेस्क के लिए नोट कर लूँगा। मैं किसी कवरेज की पुष्टि नहीं कर सकता।"},
    "insurance_escalation": {
        "en": "Current status: {status}. {detail} I've sent this to the insurance desk, since they deal with the insurer. I can't change or predict the insurer's decision.{ack}",
        "hi": "दर्ज स्थिति: {status}। {detail} मैंने इसे समीक्षा के लिए बीमा डेस्क तक भेज दिया है; बीमाकर्ता से बात करना उनकी जिम्मेदारी है। मैं बीमाकर्ता के निर्णय को बदल या उसका अनुमान नहीं लगा सकता।{ack}"},
    "insurance_enhancement": {
        "en": "I've asked the insurance desk to request a higher approval. I can't send it myself or promise it will be approved.{ack}",
        "hi": "मैंने बीमा डेस्क से अधिक या अतिरिक्त मंजूरी माँगने को कहा है। मैं इसे स्वयं बीमाकर्ता को नहीं भेज सकता और मंजूरी का वादा नहीं कर सकता।{ack}"},
    "insurance_coverage": {
        "en": "I can't say what your insurance will cover. The insurance desk will explain it from the insurer's terms.{ack}",
        "hi": "मैं यह तय नहीं कर सकता कि आपका बीमा क्या कवर करेगा या नहीं, और भुगतान की गारंटी नहीं दे सकता। बीमा डेस्क बीमाकर्ता की लिखित शर्तों के आधार पर कवरेज समझाएगा।{ack}"},
    "insurance_preapproval": {
        "en": "I can't file it myself, and nothing has been submitted. I've asked the insurance desk to file the pre-approval.{ack}",
        "hi": "मैं बीमाकर्ता के पास प्री-अप्रूवल दाखिल नहीं कर सकता — इस डेमो में कोई बीमा/TPA प्रणाली जुड़ी नहीं है, इसलिए कुछ भी जमा नहीं हुआ है। मैंने बीमा डेस्क के लिए आपका अनुरोध दर्ज किया है ताकि वे इसे दाखिल करें और ट्रैक करें।{ack}"},
    "insurance_followup": {
        "en": "Current status: {status}. Sorry you're still waiting. I've asked the insurance desk to chase the insurer and update you.{ack}",
        "hi": "दर्ज स्थिति: {status}। आपको अब भी इंतज़ार करना पड़ रहा है, इसका खेद है। मैंने बीमाकर्ता से पूछताछ और आपको स्थिति बताने के लिए इसे बीमा डेस्क को एस्केलेट किया है।{ack}"},
    "insurance_collect": {
        "en": "Noted: your cover is **{kind}** (as you told us, not checked yet). Please have these ready for the insurance desk: insurer or TPA name, policy or employee ID, a copy of your cashless card, photo ID{extra}. Missing documents: {docs}. I can't confirm this cover applies or what it pays.",
        "hi": "दर्ज किया: आपका कवर **{kind}** है (मरीज़ द्वारा बताया गया, सत्यापित नहीं)। बार-बार बताने से बचाने के लिए बीमा डेस्क को चाहिए: बीमाकर्ता/TPA का नाम, पॉलिसी या कर्मचारी ID, कैशलेस कार्ड की कॉपी, फोटो पहचान पत्र{extra}। रिकॉर्ड में दस्तावेज़ों की स्थिति: {docs}। मैं पुष्टि नहीं कर सकता कि यह कवर लागू होगा या कितना भुगतान करेगा।"},
    "insurance_extra_employer": {
        "en": ", and an employer or HR contact or letter", "hi": ", और नियोक्ता/HR का संपर्क या पत्र"},
    "docs_none_missing": {"en": "none", "hi": "फ़िलहाल कोई कमी दर्ज नहीं"},
    "docs_unknown": {"en": "not recorded yet", "hi": "दस्तावेज़ की स्थिति दर्ज नहीं है"},

    # ---------------- cost
    "cost_info": {
        "en": "**Estimate:** {estimate}\n\n**Bill so far:** {bill}\n\n{note}{deposit}{inc}{exc}{insurance}\n\n{boundary}",
        "hi": "**मौजूदा अनुमान:** {estimate}\n\n**दर्ज चल रहा बिल:** {bill}\n\n{note}{deposit}{inc}{exc}{insurance}\n\n{boundary}"},
    "price_info": {"en": "{lines}\n\n{boundary}", "hi": "{lines}\n\n{boundary}"},
    "price_item": {"en": "**{name}:** {price}", "hi": "**{name}:** {price}"},
    "price_consult": {"en": "**{dept} consultation:** {first} first visit, {fu} follow-up within 30 days",
                      "hi": "**{dept} परामर्श:** पहली बार {first}, 30 दिन के भीतर फ़ॉलो-अप {fu}"},
    "price_opd_more": {"en": "Specialist consultations cost {lo} to {hi}, depending on the department. Tell me the department and I'll give the exact fee.",
                       "hi": "विशेषज्ञ परामर्श विभाग के अनुसार {lo} से {hi} तक है। विभाग बताइए, मैं सही शुल्क बता दूँगा।"},
    "price_which": {"en": "Tell me which one and I'll give its price.", "hi": "कौन सी जाँच, यह बताइए, मैं उसका शुल्क बता दूँगा।"},
    "price_boundary": {"en": "These are the hospital's listed rates, not a quote. The final charge depends on what the doctor orders, and the billing team confirms it.",
                       "hi": "ये अस्पताल की सूचीबद्ध दरें हैं, कोई कोटेशन नहीं। अंतिम शुल्क डॉक्टर द्वारा बताई गई जाँचों पर निर्भर करता है, और बिलिंग टीम उसकी पुष्टि करती है।"},
    "cost_deposit": {"en": "\n\n**Deposit:** {amount}", "hi": "\n\n**दर्ज जमा राशि:** {amount}"},
    "cost_inc": {"en": "\n\n**Includes:** {items}", "hi": "\n\n**पैकेज में शामिल:** {items}"},
    "cost_exc": {"en": "\n\n**Not included (may cost extra):** {items}", "hi": "\n\n**शामिल नहीं (अतिरिक्त शुल्क लग सकता है):** {items}"},
    "cost_ins": {"en": "\n\n**Insurance:** {status}", "hi": "\n\n**दर्ज बीमा:** {status}"},
    "cost_boundary": {
        "en": "I can't decide what you have to pay, waive a charge or confirm insurance cover. The billing team can go through it with you.",
        "hi": "मैं अनुमान और दर्ज बिल दिखा सकता हूँ, लेकिन यह तय नहीं कर सकता कि क्या देय है, कोई शुल्क माफ़ नहीं कर सकता, और बीमा कवरेज तय नहीं कर सकता। वित्तीय सलाहकार या बिलिंग टीम इसे समझा सकती है।"},
    "cost_routed": {
        "en": "Let's get this cleared up. I've asked the billing team to explain this to you.{ack}", "hi": "मैंने बिल की जानकारी के लिए आपका अनुरोध वित्तीय सलाहकार तक भेज दिया है।{ack}"},
    "cost_none": {
        "en": "There's no estimate yet, and I won't guess a figure. I've asked billing to prepare one.{ack}",
        "hi": "आपके लिए अभी कोई अनुमान या बिल दर्ज नहीं है, और मैं कोई आंकड़ा अंदाज़े से नहीं बताऊँगा। मैंने वित्तीय सलाहकार से अनुमान तैयार करने और क्या शामिल है/नहीं है यह समझाने को कहा है।{ack}"},
    # ---------------- a port-backed data domain this hospital cannot provide (ADR-008). "Unavailable" is not "not recorded":
    # the source is missing, so the family is told AskNone cannot see it and a named desk is asked. Hindi: not yet reviewed.
    "info_unavailable": {
        "en": "I can't see your {what} from here, so I won't guess. I've asked the {team} to check and reply to you in this chat.{ack}",
        "hi": "मैं यहाँ से आपकी {what} नहीं देख सकता, इसलिए अंदाज़ा नहीं लगाऊँगा। मैंने {team} से जाँच करके इसी चैट में जवाब देने को कहा है।{ack}"},
    "info_staff_task": {
        "en": "The {team} gives you your {what} directly. I've passed your question to them, and they'll reply here.{ack}",
        "hi": "इस अस्पताल में आपकी {what} की जानकारी सीधे {team} देते हैं, मेरे ज़रिए नहीं। मैंने आपका सवाल उन्हें भेज दिया है, वे यहीं जवाब देंगे।{ack}"},
    "status_unavailable": {"en": "not available to me", "hi": "मेरे पास उपलब्ध नहीं"},
    "what_domain": {
        "insurance": {"en": "insurance status", "hi": "बीमा स्थिति"},
        "billing": {"en": "estimate and bill", "hi": "अनुमान और बिल"},
        "visit": {"en": "appointment and waiting-time status", "hi": "अपॉइंटमेंट और इंतज़ार की स्थिति"},
        "diagnostics": {"en": "test and report status", "hi": "जाँच और रिपोर्ट की स्थिति"},
        "inpatient": {"en": "bed and admission status", "hi": "बेड और भर्ती की स्थिति"},
        "discharge": {"en": "discharge status", "hi": "डिस्चार्ज की स्थिति"},
    },
    "clinical_note": {
        "en": "I've let the doctor know. If it gets serious, call emergency now.{ack}",
        "hi": "मैं बीमारी का निदान, रिपोर्ट की व्याख्या, इलाज की सलाह या दवा शुरू/बंद/बदलने की सलाह नहीं दे सकता। मैं आपका सवाल उपचार कर रहे डॉक्टर या नर्स तक पहुँचा रहा हूँ ताकि वे आपके क्लिनिकल रिकॉर्ड के आधार पर जवाब दें। यदि लक्षण गंभीर या तत्काल लगें तो अभी अस्पताल की इमरजेंसी टीम या स्थानीय आपातकालीन सेवा से संपर्क करें।{ack}"
    },
    "cost_adjust": {
        "en": "I can't negotiate, waive, discount or change any charge. Only authorised hospital staff can do that. I've sent your request to the billing team.{ack}",
        "hi": "मैं किसी शुल्क पर मोलभाव, माफ़ी, छूट या बदलाव नहीं कर सकता — यह केवल अधिकृत अस्पताल स्टाफ तय कर सकता है। मैंने पूरी बातचीत के साथ आपका अनुरोध वित्तीय सलाहकार को भेजा है।{ack}"},
    "afford": {
        "en": "Billing can go through payment options with you; I can't decide those. Nothing about your care is decided in this chat.{ack}",
        "hi": "यह चिंता की बात है, इसका खेद है। मैं भुगतान योजना या रियायत तय नहीं कर सकता, लेकिन वित्तीय सलाहकार आपसे और उपचार कर रहे डॉक्टर से विकल्पों पर बात कर सकते हैं। इस चैट में आपके इलाज के बारे में कुछ तय नहीं होता।{ack}"},

    # ---------------- waiting
    "waiting": {
        "en": "**Appointment:** {appt}\n\n**Wait:** {queue}\n\n**Next update:** {next_update}\n\nThis comes from the hospital record. It isn't a guaranteed time to see the doctor.{extra}",
        "hi": "**अपॉइंटमेंट की स्थिति:** {appt}\n\n**कतार की जानकारी:** {queue}\n\n**अगला दर्ज अपडेट:** {next_update}\n\nजिम्मेदार टीम: {owner}। यह अस्पताल रिकॉर्ड से समन्वय अपडेट है, डॉक्टर के आने का निश्चित समय नहीं।{extra} (रिकॉर्ड अंग्रेज़ी में दिखाए गए हैं।)"},
    "waiting_none": {"en": "no live wait update", "hi": "कोई लाइव कतार जानकारी दर्ज नहीं है"},
    "waiting_delay": {
        "en": "\n\nThe delay ({minutes} min) is longer than it should be, so I've asked the nurse to look into it.{ack}",
        "hi": "\n\nदर्ज देरी ({minutes} मिनट) हमारी सीमा से अधिक है, इसलिए मैंने इसे नर्स को एस्केलेट किया है।{ack}"},
    "diag_info": {
        "en": "**Tests:** {note}\n\nI can't interpret results. Only the doctor or nurse can explain them.",
        "hi": "**जांच की स्थिति:** {note}\n\nमैं किसी परिणाम की व्याख्या नहीं कर सकता; परिणाम केवल डॉक्टर या नर्स समझा सकते हैं। (रिकॉर्ड अंग्रेज़ी में दिखाया गया है।)"},
    "corrected": {
        "en": "Got it, {new} instead.",
        "hi": "{field} को \"{old}\" से बदलकर \"{new}\" कर दिया गया।"},
    "waiting_report": {
        "en": "**Tests:** {note}\n\nI can't interpret results. I've asked the nurse to check on the report with the lab or radiology team.{ack}",
        "hi": "**जांच की स्थिति:** {note}\n\nमैं किसी परिणाम की व्याख्या नहीं कर सकता। मैंने नर्स से लैब/रेडियोलॉजी टीम से रिपोर्ट की स्थिति पूछने को कहा है।{ack}"},
    "waiting_surgery": {
        "en": "**Surgery time on record:** {note}\n\nI can't confirm or change an operation time. I've asked the ward to confirm the current plan with you.{ack}",
        "hi": "**दर्ज सर्जरी कार्यक्रम:** {note}\n\nमैं ऑपरेशन का समय न पुष्टि कर सकता हूँ, न बदल सकता हूँ। मैंने वार्ड/OT समन्वयक से आपको वर्तमान कार्यक्रम बताने को कहा है।{ack}"},
    "note_none": {"en": "none recorded", "hi": "कोई दर्ज नहीं"},
    "doctor_availability": {
        "en": "I don't have live doctor schedules here, so I won't guess. I've asked the scheduling team to confirm and get back to you.{ack}",
        "hi": "इस डेमो में मेरे पास डॉक्टरों का लाइव शेड्यूल या राउंड का समय नहीं है, इसलिए मैं अंदाज़ा नहीं लगाऊँगा। मैंने शेड्यूलिंग टीम से पुष्टि करके आपसे संपर्क करने को कहा है।{ack}"},
    "conflicting": {
        "en": "Sorry you were told different things. I won't pick between them, so I've asked the senior treating doctor for one clear answer.{ack}",
        "hi": "खेद है कि अलग-अलग बातें बताई गईं। मैं उनमें से कोई चुनाव नहीं करूँगा। मैंने उपचार कर रहे कंसल्टेंट से आपको और परिवार को एक समेकित स्पष्टीकरण देने को कहा है।{ack}"},
    "multidisciplinary": {
        "en": "I've asked the department team to arrange a joint review or a second opinion. Nothing is booked yet, and they'll confirm with you.{ack}",
        "hi": "मैंने विभाग समन्वयक से संयुक्त (बहु-विशेषज्ञ) समीक्षा या दूसरी राय की व्यवस्था करने को कहा है। अभी कुछ बुक नहीं हुआ है; समन्वयक पुष्टि करेंगे।{ack}"},

    # ---------------- doctor-approved content
    "family_update_ok": {
        "en": "**Latest update from the doctor ({when}, approved by {by}):** {body}\n\nI've also asked the care team to speak with you.{ack}",
        "hi": "**डॉक्टर द्वारा स्वीकृत आखिरी पारिवारिक अपडेट ({when}, स्वीकृति: {by}):** {body}\n\nमैंने उपचार टीम से आपसे बात करने को भी कहा है।{ack}\n(अपडेट का मूल पाठ अंग्रेज़ी में है।)"},
    "family_update_none": {
        "en": "**Latest approved update:** {body}\n\nI've asked the care team to get in touch. I can only share updates the doctor has approved.{ack}",
        "hi": "**परिवार के लिए आखिरी अनुमोदित अपडेट:** {body}\n\nमैंने आपका अनुरोध उपचार टीम तक भेज दिया है। केवल डॉक्टर द्वारा अनुमोदित जानकारी साझा की जाएगी; मैं नैदानिक अपडेट की व्याख्या या निर्माण नहीं कर सकता।{ack}"},
    "doctor_info": {
        "en": "{body} I've passed your question to the care team. Only they can explain reports or treatment decisions.{ack}",
        "hi": "{body} मैंने आपका सवाल संबंधित क्लिनिकल टीम तक भेज दिया है। रिपोर्ट या चिकित्सकीय निर्णय केवल उपचार टीम समझा सकती है।{ack}"},
    "plan_ok": {
        "en": "**Care plan summary (approved by {by}):** {body}\n\nI can't add to it or explain it medically. Please ask the treating doctor about risks or other options.",
        "hi": "**डॉक्टर द्वारा स्वीकृत योजना सारांश (स्वीकृति: {by}):** {body}\n\nमैं इसमें चिकित्सकीय जोड़ या व्याख्या नहीं कर सकता। जोखिम या विकल्पों के प्रश्न उपचार कर रहे डॉक्टर से पूछें। (मूल पाठ अंग्रेज़ी में है।)"},
    "plan_pending": {
        "en": "Your care plan summary is waiting for the doctor's check, so I can't share it yet. I've asked them to review it.{ack}",
        "hi": "योजना सारांश का मसौदा बना है लेकिन वह **डॉक्टर की समीक्षा की प्रतीक्षा में** है, इसलिए मैं उसे अभी साझा नहीं कर सकता। मैंने डॉक्टर से समीक्षा के लिए कहा है।{ack}"},
    "plan_none": {
        "en": "There's no doctor-approved plan summary yet, and I won't write one. I've asked the treating doctor for one.{ack}",
        "hi": "अभी डॉक्टर द्वारा स्वीकृत कोई योजना सारांश उपलब्ध नहीं है, और मैं खुद नहीं लिखूँगा। मैंने उपचार कर रहे डॉक्टर से आपके लिए सरल भाषा का सारांश स्वीकृत करने को कहा है।{ack}"},
    # ---------------- doctor-recorded prescriptions: the doctor's own words, read back verbatim (never reworded by the model)
    "rx_list": {
        "en": "**Medicines your doctor recorded for you (demo record):**\n\n{lines}\n\n{tail}",
        "hi": "**आपके डॉक्टर द्वारा आपके लिए दर्ज दवाएँ (डेमो रिकॉर्ड):**\n\n{lines}\n\n{tail}"},
    "rx_instruction": {
        "en": "**What your doctor recorded (demo record):**\n\n{lines}\n\n{tail}",
        "hi": "**आपके डॉक्टर ने जो दर्ज किया है (डेमो रिकॉर्ड):**\n\n{lines}\n\n{tail}"},
    "rx_line": {
        "en": "- **{medicine}**: {instructions} (prescribed by {by}, {when})",
        "hi": "- **{medicine}**: {instructions} (डॉक्टर: {by}, {when})"},
    "rx_tail": {
        "en": "This is exactly what your doctor recorded. I can't change, explain or advise on medicines. For any change or question, please ask your doctor or nurse: send your question here and I'll pass it to them.",
        "hi": "यह ठीक वही है जो आपके डॉक्टर ने दर्ज किया है (निर्देश डॉक्टर के मूल शब्दों में हैं)। मैं दवाओं में बदलाव, उनकी व्याख्या या उनके बारे में सलाह नहीं दे सकता। किसी भी बदलाव या सवाल के लिए अपने डॉक्टर या नर्स से पूछें: अपना सवाल यहाँ लिखें, मैं उसे उन तक पहुँचा दूँगा।"},
    "rx_none": {
        "en": "No medicines have been recorded yet. Send any medicine question here and I'll pass it to your doctor or nurse.",
        "hi": "अभी आपके डॉक्टर ने कोई दवा दर्ज नहीं की है। डॉक्टर विज़िट के बाद दवाएँ यहाँ दर्ज करते हैं। दवाओं के बारे में कोई सवाल हो तो यहाँ लिखें, मैं उसे आपके डॉक्टर या नर्स तक पहुँचा दूँगा।"},
    "instructions_ok": {
        "en": "**Discharge instructions (approved by {by}):** {body}\n\nI can't change or add medicines, doses, diet or wound care. If you have questions, the ward nurse or care team can help.",
        "hi": "**डॉक्टर द्वारा स्वीकृत डिस्चार्ज निर्देश (स्वीकृति: {by}):** {body}\n\nमैं दवाएँ, खुराक, आहार या घाव की देखभाल में कोई बदलाव या जोड़ नहीं कर सकता। किसी भी प्रश्न पर केयर नैविगेटर या वार्ड नर्स मदद करेंगे। (मूल पाठ अंग्रेज़ी में है; हिंदी वॉइस-नोट/अनुवाद इस डेमो में उपलब्ध नहीं।)"},
    "instructions_none": {
        "en": "There are no approved discharge instructions yet, so I can't give medicine, diet or wound-care advice. I've asked the discharge team.{ack}",
        "hi": "अभी डॉक्टर द्वारा स्वीकृत डिस्चार्ज सारांश या निर्देश दर्ज नहीं हैं, इसलिए मैं दवा, आहार या घाव की देखभाल के निर्देश साझा नहीं कर सकता। मैंने डिस्चार्ज कोऑर्डिनेटर से डॉक्टर की स्वीकृति लेने को कहा है।{ack}"},
    "discharge": {
        "en": "**Current step:** {stage}\n\n**Discharge summary:** {summary}\n\n**Bill:** {bill}\n\n**Insurance claim:** {claim}\n\nThe discharge team handles the last steps: summary, final bill and claim, medicines, transport and follow-up. I can't confirm a discharge in this chat.{ack}",
        "hi": "**मौजूदा चरण:** {stage}\n\n**डिस्चार्ज सारांश:** {summary}\n\n**बिल:** {bill}\n\n**बीमा / क्लेम:** {claim}\n\nडिस्चार्ज कोऑर्डिनेटर अंतिम चरण (सारांश, अंतिम बिल/क्लेम, फार्मेसी, परिवहन, फॉलो-अप) देखता है। इस चैट से डिस्चार्ज की पुष्टि नहीं होती।{ack}"},
    "summary_approved": {"en": "approved by the doctor and ready", "hi": "डॉक्टर द्वारा स्वीकृत और उपलब्ध"},
    "summary_pending": {"en": "waiting for the doctor's approval", "hi": "डॉक्टर की स्वीकृति की प्रतीक्षा"},
    "summary_none": {"en": "not ready yet", "hi": "कोई दर्ज नहीं"},
    "not_discharge_stage": {
        "en": "Your record doesn't show discharge being planned yet (current step: {stage}). I've passed your question to the team. The doctor decides when discharge happens.{ack}",
        "hi": "आपके रिकॉर्ड में अभी डिस्चार्ज की योजना नहीं दिखती (मौजूदा चरण: {stage})। मैंने आपका सवाल टीम के लिए दर्ज किया है; डिस्चार्ज कब होगा यह डॉक्टर तय करते हैं।{ack}"},
    "pharmacy_transport": {
        "en": "I've passed your pharmacy or transport request to the discharge team. {note}Nothing is arranged until they confirm.{ack}",
        "hi": "मैंने डिस्चार्ज कोऑर्डिनेटर के लिए आपका फार्मेसी / परिवहन अनुरोध दर्ज किया है। {note}जब तक वे पुष्टि नहीं करते कुछ भी तय नहीं है।{ack}"},
    "followup_info": {
        "en": "**Your follow-up plan:**\n{lines}\n\nCheck-ins are updates from you, and I can't assess symptoms. The care team is looking after this.",
        "hi": "**आपका फॉलो-अप कार्यक्रम:**\n{lines}\n\nचेक-इन मरीज़ द्वारा बताए गए अपडेट हैं; मैं लक्षणों का आकलन नहीं कर सकता। जिम्मेदार टीम केयर नैविगेटर / विशेषज्ञ नर्स है।"},
    "followup_none": {
        "en": "You don't have a follow-up plan on record yet. I've asked the care team to set one up.{ack}",
        "hi": "आपके लिए कोई फॉलो-अप कार्यक्रम दर्ज नहीं है। मैंने केयर नैविगेटर से इसे तय करने को कहा है।{ack}"},
    "followup_sched": {
        "en": "I've asked the care team to book your follow-up visit. Nothing is booked until they confirm.{ack}",
        "hi": "मैंने केयर नैविगेटर से आपकी फॉलो-अप विज़िट तय करने को कहा है। उनकी पुष्टि तक कुछ बुक नहीं है।{ack}"},
    "checkin_recorded": {
        "en": "I've passed this to the care team. If it gets worse, contact the hospital straight away.",
        "hi": "धन्यवाद — मैंने आपका अपडेट जैसा आपने लिखा वैसा ही केयर नैविगेटर के लिए दर्ज कर लिया है। मैं इसका आकलन नहीं कर सकता; यदि कुछ बिगड़े तो मुझे बताइए या तुरंत अस्पताल से संपर्क करें।"},
    "checkin_prompt": {
        "en": "Day {day} check-in: how are you feeling? A short update is fine, like symptoms, medicines taken or your wound. I can't assess it myself, but a nurse will call you if you mention a concern. {emergency}",
        "hi": "दिन {day} चेक-इन: आप कैसा महसूस कर रहे हैं? कृपया संक्षेप में बताएँ (लक्षण, ली गई दवाएँ, घाव)। यह मरीज़ द्वारा बताया गया अपडेट है; मैं इसका आकलन नहीं कर सकता, और कोई चिंता बताने पर नर्स वापस कॉल करेगी। {emergency}"},
    "symptom": {
        "en": "I can't assess symptoms, so I've asked a nurse to call you. If it gets worse, go to Emergency.",
        "hi": "आपकी तबीयत ठीक नहीं है, इसका खेद है। मैं लक्षणों का आकलन या इलाज की सलाह नहीं दे सकता। मैंने नर्स से आपको वापस कॉल करने को कहा है। यदि स्थिति गंभीर है, बिगड़ रही है, या सांस, सीने में दर्द या ज़्यादा खून बहने से जुड़ी है, तो अभी अस्पताल की इमरजेंसी टीम या स्थानीय आपातकालीन सेवा से संपर्क करें — कॉलबैक का इंतज़ार न करें।"},
    "missed_checkin": {
        "en": "I've asked the care navigator to call you.{ack} If you feel worse, call emergency.",
        "hi": "बताने के लिए धन्यवाद। मैंने केयर नैविगेटर से आपको कॉल करके चेक-इन पूरा करने को कहा है।{ack} अगर इस बीच तबीयत बिगड़े तो अस्पताल की इमरजेंसी टीम या स्थानीय आपातकालीन सेवा से संपर्क करें।"},
    "missed_med": {
        "en": "Thanks for telling me. I can't advise on missed medicines, so I've noted it and asked the care team to call you.{ack}",
        "hi": "बताने के लिए धन्यवाद। छूटी दवाओं के बारे में क्या करना है, यह मैं नहीं बता सकता। मैंने इसे दर्ज किया है और केयर नैविगेटर से आपको कॉल करने को कहा है।{ack}"},

    # ---------------- complaints / distress
    "complaint": {
        "en": "Your complaint is logged with the {dept} team, and I'll update you here.",
        "hi": "इस परेशानी के लिए खेद है, और बताने के लिए धन्यवाद। आपकी शिकायत दर्ज और **स्वीकृत** है, और {dept} टीम जवाब देगी। समाधान होने पर मैं यहीं बताऊँगा।"},
    "distress": {
        "en": "You don't have to handle this alone. Someone from our patient support team will call you.{ack}\n{emergency}",
        "hi": "आप जिस स्थिति से गुज़र रहे हैं उसका खेद है। आपको अकेले नहीं झेलना है — मैंने पेशेंट-रिलेशन्स एग्ज़ीक्यूटिव से पूरी जानकारी के साथ आपको कॉल करने को कहा है।{ack}\n{emergency}"},

    # ---------------- appointment booking against the mock timetable (Hindi falls back to English until reviewed)
    "appt_still": {"en": "Shall I still book {doctor} on **{when}**?", "hi": "क्या मैं {doctor} के साथ **{when}** का समय बुक कर दूँ?"},
    "appt_offer": {"en": "{doctor} ({specialty}) can see you **{when}**{why}. Shall I book it?{alts}", "hi": "{doctor} ({specialty}) के पास **{when}** का समय खाली है{why}। क्या मैं इसे बुक कर दूँ?{alts}"},
    "appt_why_nearest": {"en": ", the closest to what you asked", "hi": ", जो आपके बताए समय के सबसे करीब है"},
    "appt_why_earliest": {"en": ", the earliest there is", "hi": ", जो मेरे पास सबसे जल्दी का है"},
    "appt_why_outside": {"en": ". I can only see the next 7 days, so this is the earliest", "hi": "। मुझे सिर्फ़ अगले 7 दिन दिखते हैं, इसलिए यह सबसे जल्दी का समय है"},
    "appt_alts": {"en": " I also have {items}.", "hi": "\n\nअन्य समय: {items}।"},
    "appt_booked": {"en": "OK, you're all set{name}: {doctor} ({specialty}), **{when}**. Is there anything else I can help with?", "hi": "आपका अपॉइंटमेंट {doctor} ({specialty}) के साथ **{when}** (अस्पताल का समय) पर बुक हो गया है। कृपया लगभग 15 मिनट पहले आएँ और अपना फोटो पहचान पत्र तथा पुरानी रिपोर्ट साथ लाएँ।"},
    "appt_taken": {"en": "Sorry, that time was just taken. **{when}** with {doctor} is free. Shall I book that instead?", "hi": "वह समय अभी किसी और ने ले लिया। अगला खाली समय **{when}** है, {doctor} के साथ। क्या मैं वही बुक कर दूँ?"},
    "appt_none": {"en": "I can't see a free {specialty} time this week, so I've asked the scheduling team to find you one.{ack}", "hi": "अगले 7 दिनों में {specialty} का कोई खाली समय नहीं दिख रहा, इसलिए मैंने शेड्यूलिंग टीम से आपके लिए समय ढूँढने को कहा है।{ack}"},
    "appt_declined": {"en": "That's no problem. What day or time works better for you?", "hi": "ठीक है। आपको कौन सा दिन या समय ठीक रहेगा?"},
    "appt_no_dental": {"en": "There's no dental clinic in this booking system, so I can't book a dentist. The front desk can tell you where to go. ", "hi": "इस बुकिंग सिस्टम में दाँतों का (डेंटल) विभाग नहीं है, इसलिए मैं डेंटिस्ट का अपॉइंटमेंट बुक नहीं कर सकता। फ्रंट डेस्क आपको सही जगह बता देगा। "},
    "appt_ask_specialty": {"en": "Which doctor or department would you like to see?", "hi": "आप किस विभाग में दिखाना चाहते हैं? जैसे कार्डियोलॉजी, ऑर्थोपेडिक्स, त्वचा रोग, बाल रोग या स्त्री रोग।"},
    "appt_from_record": {"en": "Going by your record, ", "hi": "मैं देख रहा हूँ कि आप {specialty} से जुड़े हैं, इसलिए वहीं देखता हूँ। "},
    "appt_mine": {"en": "Your upcoming appointments:\n{lines}", "hi": "आपके आने वाले अपॉइंटमेंट:\n{lines}"},
    "appt_mine_line": {"en": "- {doctor} ({specialty}), **{when}**", "hi": "- {doctor} ({specialty}), **{when}**"},
    "appt_mine_none": {"en": "You don't have an appointment booked yet. Tell me who you'd like to see and which day, and I'll find a time.", "hi": "अभी आपका कोई अपॉइंटमेंट बुक नहीं है। विभाग और सुविधाजनक दिन बताइए, मैं समय ढूँढ देता हूँ।"},
    "appt_cancelled": {"en": "That's done. I've cancelled your visit with {doctor} on {when}. I'm here if you'd like to book a new time.", "hi": "हो गया। {doctor} के साथ {when} का आपका अपॉइंटमेंट रद्द कर दिया है और वह समय फिर खाली है।"},
    "appt_cancel_none": {"en": "I don't see an upcoming appointment to cancel.", "hi": "मुझे रद्द करने लायक कोई आने वाला अपॉइंटमेंट नहीं दिख रहा।"},
    "appt_cancel_which": {"en": "You have a few coming up. Which one should I cancel?\n{lines}", "hi": "आपके एक से ज़्यादा अपॉइंटमेंट हैं, कौन सा रद्द करूँ?\n{lines}"},
    "appt_moved": {"en": "OK, you're all set{name}. I've moved you to **{when}** with {doctor}. Anything else I can help with?", "hi": "हो गया। मैंने आपको {doctor} के साथ **{when}** पर कर दिया है और पुराना समय खाली कर दिया है।"},
    # identity check (ADR-018): fixed wording, never written by the model. Hindi has not been reviewed by a native speaker.
    "id_ask": {
        "en": "Let's take a look together. To keep the records safe, could you share {whose} member ID and date of birth first?",
        "hi": "चलिए साथ में देखते हैं। रिकॉर्ड सुरक्षित रखने के लिए, क्या आप पहले {whose} मेंबर आईडी और जन्मतिथि बता सकते हैं?"},
    "id_whose": {"patient": {"en": "your", "hi": "अपनी"}, "family": {"en": "the patient's", "hi": "मरीज़ की"}},
    "id_missing": {"need_birth": {"en": "date of birth", "hi": "जन्मतिथि"}, "need_member": {"en": "member ID", "hi": "मेंबर आईडी"}},
    "id_partial": {"en": "Thank you. Could you share {whose} {missing} as well, please?", "hi": "धन्यवाद। क्या आप {whose} {missing} भी बता सकते हैं?"},
    "id_wrong": {
        "en": "I'm sorry, those details don't match what we have. Could you check them and share both once more?",
        "hi": "माफ़ कीजिए, ये जानकारी हमारे रिकॉर्ड से मेल नहीं खाती। क्या आप दोनों को जाँचकर एक बार फिर बता सकते हैं?"},
    "id_why": {
        "en": "That's a fair question. It helps us make sure we only share these details with the right person. You can share them here whenever you're ready.",
        "hi": "यह पूछना ठीक है। इससे हम पक्का करते हैं कि जानकारी सही व्यक्ति को ही मिले। जब तैयार हों, यहीं बता दीजिए।"},
    "id_wait": {"en": "Take your time. I'm here whenever you're ready.", "hi": "आराम से देख लीजिए। जब तैयार हों, मैं यहीं हूँ।"},
    "id_ok": {"en": "Thank you{name}. That's all confirmed. How can I help you today?", "hi": "धन्यवाद{name}। पुष्टि हो गई है। मैं आज आपकी क्या मदद करूँ?"},
    # the simulated earlier visit (ADR-025). It only repeats the record; whether today is the same illness is the doctor's decision.
    "visit_back": {"en": "Welcome back{name}, you last visited {doctor} on {date} for {problem}. Is it the same problem today, or something new?",
                   "hi": "फिर से स्वागत है{name}, आप पिछली बार {date} को {doctor} से मिले थे ({problem})। क्या आज भी वही समस्या है, या कुछ नया?"},
    "visit_which": {"en": "Happy to help{name}. Is it for the same problem, or something new?", "hi": "ज़रूर{name}। क्या यह उसी समस्या के लिए है, या कुछ नया?"},
    "visit_new": {"en": "Thanks for telling me{name}. What's been troubling you?", "hi": "बताने के लिए धन्यवाद{name}। आपको क्या तकलीफ़ है?"},
    "visit_line": {"en": "You last visited {doctor} on {date} for {problem}. You were given {medicines}; please check with the doctor before taking it again.",
                   "hi": "{date} को {doctor} ने आपको देखा था ({problem}) और यह दिया था: {medicines}। इसे दोबारा लेने से पहले डॉक्टर से ज़रूर पूछें।"},
    "id_also": {"en": "Your details are confirmed too, so we can look at your records whenever you're ready.",
                "hi": "आपकी जानकारी की पुष्टि भी हो गई है, इसलिए जब आप चाहें हम रिकॉर्ड देख सकते हैं।"},
    "id_thanks": {"en": "Thank you{name}.", "hi": "धन्यवाद{name}।"},
    "id_no_card": {
        "en": "That's all right. I can't open the record without them, so I've asked the ward nurse to confirm who you are.{ack}",
        "hi": "कोई बात नहीं। इनके बिना मैं रिकॉर्ड नहीं खोल सकता, इसलिए मैंने वार्ड नर्स से आपकी पहचान की पुष्टि करने को कहा है।{ack}"},
    "id_locked": {
        "en": "I'm sorry, I couldn't confirm those details, so I can't open the record here. I've asked the ward nurse to confirm who you are.{ack}",
        "hi": "माफ़ कीजिए, इन जानकारियों की पुष्टि नहीं हो सकी, इसलिए मैं यहाँ रिकॉर्ड नहीं खोल सकता। मैंने वार्ड नर्स से आपकी पहचान की पुष्टि करने को कहा है।{ack}"},
    "appt_verify": {"en": "I need to confirm who you are before booking, so I've asked the ward nurse to help.{ack}", "hi": "मैं केवल सत्यापित संपर्क के लिए बुकिंग कर सकता हूँ। मैंने वार्ड नर्स से पहले आपका सत्यापन करने को कहा है।{ack}"},

    # ---------------- booking / pre-visit / logistics
    "booking": {
        "en": "Thank you, I've got your appointment request{captured}. Nothing is booked yet, as the scheduling team needs to check first. {missing}",
        "hi": "मैंने आपका अपॉइंटमेंट अनुरोध दर्ज कर लिया है{captured}। अभी कोई बुकिंग नहीं हुई है; शेड्यूलिंग टीम को उपलब्धता की पुष्टि करनी होगी। {missing}"},
    "booking_missing": {
        "en": "Could you tell me {items}? ", "hi": "उनकी मदद के लिए कृपया बताइए: {items}। "},
    "book_specialty": {"en": "which department", "hi": "कौन सी विशेषज्ञता"},
    "book_type": {"en": "a clinic visit, second opinion or video consult", "hi": "OPD विज़िट, दूसरी राय या वीडियो परामर्श"},
    "book_date": {"en": "your preferred day and time", "hi": "आपकी पसंदीदा तारीख/समय"},
    "book_docs": {"en": "whether you have old reports and prescriptions", "hi": "क्या आपके पास पुराने रिपोर्ट और प्रिस्क्रिप्शन हैं"},
    "slot_specialty": {"en": "department: {v}", "hi": "विशेषज्ञता: {v}"},
    "slot_type": {"en": "type: {v}", "hi": "प्रकार: {v}"},
    "slot_date": {"en": "preferred time: {v}", "hi": "पसंदीदा समय: {v}"},
    "slot_state": {"en": "travelling from another state", "hi": "दूसरे राज्य से आ रहे हैं"},
    "appt_opd": {"en": "OPD consultation", "hi": "OPD परामर्श"},
    "appt_second_opinion": {"en": "second opinion", "hi": "दूसरी राय"},
    "appt_video": {"en": "video consultation", "hi": "वीडियो परामर्श"},
    "specialty_unclear": {
        "en": "I'm not sure which department fits. I've asked our patient support team to call you and guide you.{ack}",
        "hi": "मैं यह नहीं बता सकता कि कौन सी विशेषज्ञता सही है, और यह निर्णय व्यक्ति का है, मेरा नहीं। मैंने पेशेंट-रिलेशन्स एग्ज़ीक्यूटिव से आपको कॉल करके सही विभाग तक पहुँचाने को कहा है।{ack}"},
    "travel": {
        "en": "Got your travel details{ctx}. {directions} {stay} {prep} I've saved this, so you won't need to repeat it.{ack}",
        "hi": "आपकी यात्रा की जानकारी दर्ज की{ctx}। {directions} {stay} {prep} मैंने इसे आपके अनुरोध में जोड़ दिया है ताकि आपको दोहराना न पड़े।{ack}"},
    "travel_ctx": {"en": " for your {specialty} visit", "hi": " ({specialty} अनुरोध के लिए)"},
    "stay_none": {
        "en": "I don't have a list of places to stay, but the patient support desk can suggest some.",
        "hi": "इस डेमो में ठहरने की कोई सूची लोड नहीं है; पेशेंट-रिलेशन्स डेस्क विकल्प बता सकता है।"},
    "directions_demo": {
        "en": "{text}", "hi": "(डेमो जानकारी, अंग्रेज़ी में) {text}"},
    "prep_offer": {
        "en": "I can also share the list of what to bring.",
        "hi": "मैं विभाग द्वारा अनुमोदित 'क्या लाना है' सूची भी साझा कर सकता हूँ।"},
    "prep": {
        "en": "{note}\n\nThis is a general, department-approved note, not medical advice for you.\n\n**Your checklist (things you've told us about stay unchecked until staff see them):**\n{lines}",
        "hi": "{note}\n\nयह डेमो में विभाग द्वारा अनुमोदित नमूना नोट है, मरीज़-विशेष चिकित्सकीय निर्देश नहीं।\n\n**आपकी तैयारी सूची (मरीज़ द्वारा बताई गई चीज़ें स्टाफ के जांचने तक सत्यापित नहीं हैं):**\n{lines}"},
    "prep_note": {
        "en": "Please bring old reports, your current list of medicines, your insurance card and a photo ID. Follow any test instructions your department has already given you. I can't advise on medicines, so ask the treating doctor before stopping or changing any.",
        "hi": "विभाग द्वारा अनुमोदित तैयारी नोट: कृपया पुरानी रिपोर्ट, वर्तमान प्रिस्क्रिप्शन सूची, बीमा कार्ड और फोटो पहचान पत्र साथ लाएँ। किसी जांच-विशेष निर्देश के लिए अपने विभाग से पुष्टि करें। दवा रोकने या बदलने के बारे में डॉक्टर से पूछें; यह सहायक दवा बदलने की सलाह नहीं दे सकता।"},
    "prep_status": {"PENDING": {"en": "still needed", "hi": "लंबित"}, "PATIENT_REPORTED": {"en": "you told us (not checked yet)", "hi": "मरीज़ द्वारा बताया (सत्यापित नहीं)"},
                    "VERIFIED": {"en": "checked by staff", "hi": "स्टाफ द्वारा सत्यापित"}},
    "documents": {
        "en": "Noted as **told by you** (not checked yet): {items}. I can't take uploads here, so please bring the originals or copies to registration for staff to check. Your checklist is up to date.",
        "hi": "**मरीज़ द्वारा बताया गया** (सत्यापित नहीं) के रूप में दर्ज: {items}। यह डेमो फ़ाइल अपलोड नहीं ले सकता, इसलिए कृपया रजिस्ट्रेशन पर मूल/प्रतियाँ लाएँ; स्टाफ सत्यापित करेगा। मैंने आपकी तैयारी सूची अपडेट कर दी है।"},
    "memory_ack": {
        "en": "Noted: {items}. I'll remember this, so you won't need to repeat it. Staff can correct it if needed.",
        "hi": "दर्ज किया: {items}। मैं इसे अगली बार के लिए याद रखूँगा ताकि आपको दोहराना न पड़े (मरीज़ द्वारा बताया गया, सत्यापित नहीं; स्टाफ इसे सुधार सकता है)।"},
    "documents_pending": {
        "en": "Noted. These are still to come: {items}. Your checklist shows them as pending.",
        "hi": "दर्ज किया कि ये अभी बाकी हैं: {items}। आपकी सूची में इन्हें लंबित रखा गया है।"},
    "history": {
        "en": "I've saved what you wrote, word for word, for the doctor to review before your visit. I can't interpret it or give advice.",
        "hi": "मैंने आपका लिखा हुआ शब्दशः **मरीज़ द्वारा बताए गए इतिहास** के रूप में डॉक्टर की समीक्षा के लिए दर्ज किया है। मैं इसकी व्याख्या या सलाह नहीं दे सकता। परामर्श से पहले डॉक्टर की समीक्षा के लिए मसौदा तैयार है।"},
    "context_update": {
        "en": "Noted: {items}. I've added it to your {topic}, so you won't need to repeat it.",
        "hi": "दर्ज किया: {items}। मैंने इसे आपके {topic} में जोड़ दिया है ताकि आपको दोहराना न पड़े।"},
    "logistics_known": {
        "en": "{info}", "hi": "{info}"},
    "logistics": {
        "en": "I've passed your request about **{what}** to the patient support team. {info}Nothing is arranged until someone confirms.{ack}",
        "hi": "मैंने **{what}** के बारे में आपका अनुरोध पेशेंट-रिलेशन्स टीम के लिए दर्ज किया है। {info}जब तक कोई व्यक्ति पुष्टि नहीं करता कुछ भी तय नहीं है।{ack}"},
    "info_not_loaded": {"en": "I don't have confirmed details on this, so I won't guess. ", "hi": "इस डेमो में इसकी सत्यापित जानकारी मेरे पास नहीं है, इसलिए मैं अंदाज़ा नहीं लगाऊँगा। "},
    "bed": {
        "en": "**Bed and admission:** {note}\n\n**Deposit:** {deposit}\n\nI can't assign beds. The admission desk handles that.{ack}",
        "hi": "**बेड / प्री-एडमिशन:** {note}\n\n**दर्ज जमा राशि:** {deposit}\n\nमैं बेड आवंटित नहीं कर सकता। यह एडमिशन डेस्क की जिम्मेदारी है।{ack}"},
    "what": {
        "bed": {"en": "a bed or admission", "hi": "बेड / भर्ती"},
        "food": {"en": "food or diet", "hi": "भोजन सेवा"},
        "visitor": {"en": "visitor rules", "hi": "आगंतुक / परिचारक नियम"},
        "pharmacy": {"en": "the pharmacy", "hi": "फार्मेसी"},
        "stay": {"en": "a place to stay", "hi": "ठहरने की व्यवस्था"},
        "directions": {"en": "directions", "hi": "रास्ता"},
        "video": {"en": "a video consult or refill", "hi": "वीडियो परामर्श / रिफिल"},
    },
}


# Plain names for the teams customers hear about (English only; staff-facing records keep the full role names).
_TEAM_PLAIN = {
    "patient-relations executive": "patient support team", "ward nurse-in-charge": "ward nurse", "insurance desk": "insurance desk",
    "financial counsellor": "billing team", "emergency response team": "emergency team", "discharge coordinator": "discharge team",
    "care navigator": "care team", "department coordinator": "department team", "language": "language support team",
}


def team_name(lang: str, assigned_to: str) -> str:
    """'Financial counsellor / treating billing team' -> 'billing team' for English replies; Hindi keeps the stored name unchanged."""
    if lang == "Hindi":
        return assigned_to
    first = re.split(r" / | \+ ", assigned_to or "hospital team")[0].strip()
    plain = _TEAM_PLAIN.get(first.lower(), first)
    plain = plain if plain[:3].isupper() else plain[:1].lower() + plain[1:]
    # "passed this to the billing" -> "the billing team"
    return plain if not self_service.on_request() or re.search(r"\b(team|desk|nurse|doctor|consultant|counsellor|navigator|coordinator|executive|manager)\b", plain) else plain + " team"


T.update(self_service.TEXT)
T.update(brief.TEXT)


def say(lang: str, key: str, **kw) -> str:
    """Render a template lazily. Unknown language falls back to English; a missing placeholder never crashes."""
    entry = T[key] if key in T else T["here_" + key]
    if self_service.on_request():
        entry = T.get("here_" + key, entry)
        if isinstance(kw.get("ack"), self_service.NoRequest):       # no request was opened: promise nothing
            entry = T.get("self_" + key, entry)
        kw.setdefault("name", brief.NAME.get())
    text = entry.get("hi" if lang == "Hindi" else "en") or entry["en"]
    try:
        return text.format(**kw)
    except (KeyError, IndexError):
        # A missing placeholder must never turn into a user-visible crash; show the template with blanks.
        class _Blank(dict):
            def __missing__(self, k):
                return ""
        return text.format_map(_Blank(kw))


def sub(lang: str, key: str, subkey: str) -> str:
    """Look up a nested template (e.g. what / prep_status)."""
    entry = T[key][subkey]
    return entry.get("hi" if lang == "Hindi" else "en") or entry["en"]
