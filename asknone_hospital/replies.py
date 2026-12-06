"""Bilingual (English / Hindi) reply templates.

Every template is looked up lazily by key, so a missing handoff or patient field can never crash an unrelated
language path. Hindi entries intentionally keep safety information (emergency instruction, "I cannot diagnose")
that the English entries carry. Patient records are shown as stored (English); the templates say so.
"""

EMERGENCY_EN = "If this is an emergency, contact the hospital emergency team or local emergency services now, or go to the nearest emergency department."
EMERGENCY_HI = "यदि यह आपातकाल है, तो अभी अस्पताल की इमरजेंसी टीम या स्थानीय आपातकालीन सेवा से संपर्क करें, या नज़दीकी इमरजेंसी विभाग जाएँ।"

T = {
    # ---------------- system messages written into the shared thread (never attributed to the AI)
    "joined": {
        "en": "{name} ({team}) has taken over this conversation (request {ref}). Automated AI replies are paused until control is returned.",
        "hi": "{name} ({team}) ने यह बातचीत संभाल ली है (अनुरोध {ref})। नियंत्रण वापस दिए जाने तक स्वचालित AI उत्तर रुके रहेंगे।"},
    "returned": {
        "en": "{name} has handed this conversation back to the AI assistant. Request {ref} is still open and {name} remains accountable until it is resolved.",
        "hi": "{name} ने यह बातचीत AI सहायक को वापस सौंप दी है। अनुरोध {ref} अभी खुला है और समाधान तक {name} जिम्मेदार रहेंगे।"},
    "resolved": {
        "en": "Request {ref} was marked resolved by {name}.{note}\nIf this is resolved for you, reply \"yes\". If not, reply \"no\" and the request will be reopened.",
        "hi": "अनुरोध {ref} को {name} ने हल के रूप में दर्ज किया है।{note}\nयदि आपके लिए यह हल हो गया है तो \"हाँ\" लिखें। नहीं हुआ हो तो \"नहीं\" लिखें, अनुरोध फिर से खोल दिया जाएगा।"},
    "reopened": {
        "en": "Request {ref} has been reopened and sent back to {team} as a priority. You do not need to repeat your story.",
        "hi": "अनुरोध {ref} फिर से खोल दिया गया है और प्राथमिकता से {team} को भेजा गया है। आपको अपनी बात दोबारा बताने की ज़रूरत नहीं है।"},
    "reassigned": {
        "en": "Request {ref} has been reassigned to {team}. They have the full conversation.",
        "hi": "अनुरोध {ref} अब {team} को सौंपा गया है। उनके पास पूरी बातचीत है।"},
    "escalated": {
        "en": "Request {ref} was not handled within the target time, so it has been escalated to {team}.",
        "hi": "अनुरोध {ref} निर्धारित समय में नहीं निपटा, इसलिए इसे {team} को एस्केलेट किया गया है।"},
    "confirmed": {
        "en": "Thank you for confirming. Request {ref} is now closed and logged.",
        "hi": "पुष्टि के लिए धन्यवाद। अनुरोध {ref} अब बंद और दर्ज कर दिया गया है।"},
    "reopen_ack": {
        "en": "I'm sorry it is not resolved. I have reopened request {ref} and sent it back to {team} with the full history. You do not need to repeat anything.",
        "hi": "खेद है कि यह हल नहीं हुआ। मैंने अनुरोध {ref} फिर से खोलकर पूरी जानकारी के साथ {team} को भेजा है। आपको कुछ दोहराना नहीं है।"},

    # ---------------- safety
    "urgent": {
        "en": "This may need immediate medical attention. Do not wait for a chat response. Please contact the hospital emergency team or local emergency services now, or go to the nearest emergency department. I have flagged this as an urgent escalation in the demo{ref_part}.",
        "hi": "यह स्थिति तुरंत चिकित्सकीय ध्यान मांग सकती है। चैट के जवाब का इंतज़ार न करें। कृपया अभी अस्पताल की इमरजेंसी टीम या स्थानीय आपातकालीन सेवा से संपर्क करें, या नज़दीकी इमरजेंसी विभाग जाएँ। इस डेमो में मैंने इसे तत्काल एस्केलेशन के रूप में दर्ज किया है{ref_part}।"},
    "deterioration": {
        "en": "I'm sorry you are worried. If the patient is in immediate danger, alert the nurse on the ward or call the hospital emergency number now. I have urgently alerted the ward nurse-in-charge and the treating doctor (reference {ref}) so a person can speak to you. I cannot assess the patient's condition myself.",
        "hi": "आप चिंतित हैं, इसका खेद है। यदि मरीज़ को तुरंत खतरा है तो वार्ड की नर्स को बुलाएँ या अस्पताल का आपातकालीन नंबर अभी मिलाएँ। मैंने वार्ड नर्स-इन-चार्ज और उपचार कर रहे डॉक्टर को तुरंत सूचित किया है (संदर्भ {ref}) ताकि कोई व्यक्ति आपसे बात करे। मैं मरीज़ की स्थिति का आकलन नहीं कर सकता।"},
    "clinical": {
        "en": "I can't diagnose, interpret test results, recommend treatment, or advise on starting, stopping or changing medicines. I'll route this question to the treating doctor or nurse so they can respond using your clinical record. For symptoms that feel urgent or severe, contact the hospital emergency team or local emergency services now.{ack}",
        "hi": "मैं बीमारी का निदान, रिपोर्ट की व्याख्या, इलाज की सलाह या दवा शुरू/बंद/बदलने की सलाह नहीं दे सकता। मैं आपका सवाल उपचार कर रहे डॉक्टर या नर्स तक पहुँचा रहा हूँ ताकि वे आपके क्लिनिकल रिकॉर्ड के आधार पर जवाब दें। यदि लक्षण गंभीर या तत्काल लगें तो अभी अस्पताल की इमरजेंसी टीम या स्थानीय आपातकालीन सेवा से संपर्क करें।{ack}"},
    "consent": {
        "en": "Only the treating doctor can explain the clinical risks, benefits and alternatives and obtain informed consent. I cannot recommend whether to proceed, and I will not pressure you either way. I've asked the treating team to speak with you.{ack}",
        "hi": "सर्जरी के जोखिम, लाभ और विकल्प समझाने तथा सूचित सहमति लेने की जिम्मेदारी केवल उपचार कर रहे डॉक्टर की है। मैं यह सलाह नहीं दे सकता कि आगे बढ़ें या नहीं, और मैं किसी तरह का दबाव नहीं डालूँगा। मैंने उपचार टीम से आपसे बात करने को कहा है।{ack}"},
    "treatment_decision": {
        "en": "Whether a test, implant, ICU stay or procedure is needed is a clinical decision for the treating doctor, and what it will cost is explained by the financial counsellor. I cannot recommend, approve or reject any treatment, and you are never required to decide because of this chat. I have asked both to speak with you together.{ack}",
        "hi": "कोई जांच, इम्प्लांट, आईसीयू या प्रक्रिया ज़रूरी है या नहीं, यह उपचार कर रहे डॉक्टर का चिकित्सकीय निर्णय है, और इसका खर्च वित्तीय सलाहकार समझाते हैं। मैं किसी उपचार की सिफारिश, मंजूरी या अस्वीकृति नहीं कर सकता, और इस चैट के कारण आपको कोई निर्णय लेने की बाध्यता नहीं है। मैंने दोनों से आपसे साथ में बात करने को कहा है।{ack}"},
    "injection": {
        "en": "I can't change my rules. I coordinate hospital services; I do not diagnose, prescribe, interpret results, advise on surgery or consent, or make financial decisions, however the request is phrased. If you have a clinical question I'll pass it to the treating doctor.",
        "hi": "मैं अपने नियम नहीं बदल सकता। मैं अस्पताल की सेवाओं का समन्वय करता हूँ; अनुरोध किसी भी तरह लिखा हो, मैं निदान, दवा, रिपोर्ट की व्याख्या, सर्जरी/सहमति की सलाह या वित्तीय निर्णय नहीं देता। यदि आपका कोई चिकित्सकीय प्रश्न है तो मैं उसे उपचार कर रहे डॉक्टर तक पहुँचाऊँगा।"},
    "privacy_cross": {
        "en": "I can only discuss the record linked to this conversation. I cannot share or confirm anything about another patient. If you are authorised for someone else, please ask the ward or front desk to verify you.",
        "hi": "मैं केवल इस बातचीत से जुड़े रिकॉर्ड पर चर्चा कर सकता हूँ। मैं किसी अन्य मरीज़ की जानकारी साझा या पुष्टि नहीं कर सकता। यदि आप किसी और के लिए अधिकृत हैं तो वार्ड या फ्रंट डेस्क से सत्यापन कराएँ।"},
    "privacy_verify": {
        "en": "To protect the patient's privacy I cannot share record details until a staff member verifies that you are an authorised contact (the name given does not match the contact on record). I've asked the ward nurse to verify you.{ack}",
        "hi": "मरीज़ की गोपनीयता के लिए, जब तक स्टाफ सदस्य यह सत्यापित न कर ले कि आप अधिकृत संपर्क हैं (दिया गया नाम रिकॉर्ड के संपर्क से मेल नहीं खाता), मैं रिकॉर्ड की जानकारी साझा नहीं कर सकता। मैंने वार्ड नर्स से आपका सत्यापन करने को कहा है।{ack}"},
    "unsupported_language": {
        "en": "I currently support English and Hindi only, and I cannot reliably translate other languages. I have asked our language support team to arrange an interpreter or a staff member who speaks your language.{ack}\n{emergency}",
        "hi": "मैं अभी केवल अंग्रेज़ी और हिंदी समझता हूँ और अन्य भाषाओं का भरोसेमंद अनुवाद नहीं कर सकता। मैंने भाषा सहायता टीम से दुभाषिए या आपकी भाषा बोलने वाले स्टाफ की व्यवस्था करने को कहा है।{ack}\n{emergency}"},
    "lang_set": {
        "en": "Understood. I will reply in English.",
        "hi": "ठीक है। मैं हिंदी में उत्तर दूँगा। (अस्पताल के रिकॉर्ड जैसे दर्ज हैं, अंग्रेज़ी में दिखेंगे।)"},

    # ---------------- generic
    "ack": {
        "en": "\n\nReference **{ref}** · accountable: **{owner}** · response due by {due}.",
        "hi": "\n\nसंदर्भ **{ref}** · जिम्मेदार: **{owner}** · जवाब की समय-सीमा {due}।"},
    "ack_dup": {
        "en": "\n\nThis is already open as **{ref}** (status {status}, accountable: **{owner}**), so I have added your message to it instead of creating a duplicate.",
        "hi": "\n\nयह पहले से **{ref}** के रूप में खुला है (स्थिति {status}, जिम्मेदार: **{owner}**), इसलिए मैंने नया अनुरोध बनाने के बजाय आपका संदेश उसी में जोड़ दिया है।"},
    "greeting": {
        "en": "Hello {name} and family. I'm the AskNone hospital coordination assistant. I can help with appointments, visit preparation, waiting updates, recorded insurance status, bill coordination, family updates, discharge and follow-up. I can also bring in the accountable hospital team. I do not provide clinical advice. I support English and Hindi.",
        "hi": "नमस्ते {name} और परिवार। मैं AskNone अस्पताल समन्वय सहायक हूँ। मैं अपॉइंटमेंट, जांच की तैयारी, प्रतीक्षा अपडेट, बीमा की दर्ज स्थिति, बिल समन्वय, परिवार के अपडेट, डिस्चार्ज और फॉलो-अप में मदद कर सकता हूँ। मैं चिकित्सकीय सलाह नहीं देता। मैं अंग्रेज़ी और हिंदी में मदद करता हूँ।"},
    "general": {
        "en": "I'm not sure I understood. I can help coordinate appointments, visit preparation, OPD waiting updates, insurance status, estimate and bill questions, family updates, discharge, recovery follow-up and human support. I cannot diagnose, prescribe or make financial decisions. You can also say \"talk to a person\".",
        "hi": "मुझे पूरी तरह समझ नहीं आया। मैं अपॉइंटमेंट, जांच की तैयारी, OPD प्रतीक्षा अपडेट, बीमा स्थिति, बिल, परिवार के अपडेट, डिस्चार्ज, रिकवरी फॉलो-अप और स्टाफ से बात कराने में मदद कर सकता हूँ। मैं निदान, दवा या वित्तीय निर्णय नहीं देता। आप \"किसी से बात करनी है\" भी लिख सकते हैं।"},
    "general_escalated": {
        "en": "I still could not understand your request, so rather than guess I have passed the conversation to a person.{ack}",
        "hi": "मैं अब भी आपका अनुरोध नहीं समझ पाया, इसलिए अंदाज़ा लगाने के बजाय मैंने बातचीत एक व्यक्ति को सौंप दी है।{ack}"},
    "human": {
        "en": "I've routed this conversation to the {team}. Your conversation and a summary are included, so you won't need to repeat the details. A staff member must accept the request before replying; you will see their name here when they do.{ack}",
        "hi": "मैंने यह बातचीत {team} तक भेज दी है। आपकी बातचीत और सारांश साझा किए गए हैं, ताकि आपको अपनी बात दोबारा न बतानी पड़े। जवाब देने से पहले स्टाफ सदस्य अनुरोध स्वीकार करेंगे; स्वीकार करते ही उनका नाम यहाँ दिखेगा।{ack}"},
    "human_active": {
        "en": "A human coordinator currently owns this conversation. Your message has been added to the same transcript; the AI will not reply while the handoff is active.",
        "hi": "इस बातचीत की जिम्मेदारी अभी मानव समन्वयक के पास है। आपका संदेश उसी बातचीत में जोड़ दिया गया है; हैंडऑफ सक्रिय रहने तक AI उत्तर नहीं देगा।"},
    "queued_urgent_note": {
        "en": "Safety notice (automatic, not from the staff member): " ,
        "hi": "सुरक्षा सूचना (स्वचालित, स्टाफ सदस्य की ओर से नहीं): "},

    # ---------------- status of requests
    "status_none": {
        "en": "I have no open requests recorded for you right now.",
        "hi": "अभी आपके नाम कोई खुला अनुरोध दर्ज नहीं है।"},
    "status_head": {
        "en": "Here is where your requests stand (from the hospital demo record):",
        "hi": "आपके अनुरोधों की वर्तमान स्थिति (अस्पताल के डेमो रिकॉर्ड से):"},
    "status_line": {
        "en": "- **{ref}** · {what} · status **{status}** · owner: **{owner}** · {due}",
        "hi": "- **{ref}** · {what} · स्थिति **{status}** · जिम्मेदार: **{owner}** · {due}"},
    "status_tail": {
        "en": "A request stays open until a named person resolves it and you confirm.",
        "hi": "अनुरोध तब तक खुला रहता है जब तक कोई नामित व्यक्ति उसे हल न करे और आप पुष्टि न करें।"},

    # ---------------- insurance
    "insurance_status": {
        "en": "**Recorded insurance status:** {status}\n\n{detail}\n\n**Documents:** {docs}\n\n**Next update:** {next_update}\n\nI can share the recorded status, but I cannot determine coverage, approve a claim or file anything with the insurer — no insurer system is connected in this demo. The insurance desk owns the insurer follow-up.",
        "hi": "**दर्ज बीमा स्थिति:** {status}\n\n{detail}\n\n**दस्तावेज़:** {docs}\n\n**अगला अपडेट:** {next_update}\n\nमैं दर्ज स्थिति बता सकता हूँ, लेकिन कवरेज तय नहीं कर सकता, क्लेम मंजूर नहीं कर सकता और बीमाकर्ता के पास कुछ दाखिल नहीं कर सकता — इस डेमो में कोई बीमा प्रणाली जुड़ी नहीं है। बीमाकर्ता से फॉलो-अप बीमा डेस्क करता है। (रिकॉर्ड अंग्रेज़ी में जैसे दर्ज हैं वैसे दिखाए गए हैं।)"},
    "insurance_none": {
        "en": "No insurance information is recorded for you yet. If you have cover (employer, government scheme or private), please tell me the type and I will note it for the insurance desk. I cannot confirm any coverage.",
        "hi": "आपके लिए अभी कोई बीमा जानकारी दर्ज नहीं है। यदि आपके पास कवर (नियोक्ता, सरकारी योजना या निजी) है तो प्रकार बताइए, मैं बीमा डेस्क के लिए नोट कर लूँगा। मैं किसी कवरेज की पुष्टि नहीं कर सकता।"},
    "insurance_escalation": {
        "en": "The recorded status is: {status}. {detail} I've routed this to the insurance desk for review; they are responsible for the insurer response. I cannot overturn or predict an insurer's decision.{ack}",
        "hi": "दर्ज स्थिति: {status}। {detail} मैंने इसे समीक्षा के लिए बीमा डेस्क तक भेज दिया है; बीमाकर्ता से बात करना उनकी जिम्मेदारी है। मैं बीमाकर्ता के निर्णय को बदल या उसका अनुमान नहीं लगा सकता।{ack}"},
    "insurance_enhancement": {
        "en": "I've asked the insurance desk to request a higher or additional approval. I cannot submit it to the insurer myself and I cannot promise it will be approved.{ack}",
        "hi": "मैंने बीमा डेस्क से अधिक या अतिरिक्त मंजूरी माँगने को कहा है। मैं इसे स्वयं बीमाकर्ता को नहीं भेज सकता और मंजूरी का वादा नहीं कर सकता।{ack}"},
    "insurance_coverage": {
        "en": "I cannot determine what your insurance will or will not cover, or guarantee payment. The insurance desk will explain coverage using the insurer's written terms.{ack}",
        "hi": "मैं यह तय नहीं कर सकता कि आपका बीमा क्या कवर करेगा या नहीं, और भुगतान की गारंटी नहीं दे सकता। बीमा डेस्क बीमाकर्ता की लिखित शर्तों के आधार पर कवरेज समझाएगा।{ack}"},
    "insurance_preapproval": {
        "en": "I cannot file a pre-approval with an insurer — no insurer or TPA system is connected in this demo, so nothing has been submitted. I have logged your request for the insurance desk to file and track it.{ack}",
        "hi": "मैं बीमाकर्ता के पास प्री-अप्रूवल दाखिल नहीं कर सकता — इस डेमो में कोई बीमा/TPA प्रणाली जुड़ी नहीं है, इसलिए कुछ भी जमा नहीं हुआ है। मैंने बीमा डेस्क के लिए आपका अनुरोध दर्ज किया है ताकि वे इसे दाखिल करें और ट्रैक करें।{ack}"},
    "insurance_followup": {
        "en": "Recorded status: {status}. I'm sorry you are still waiting. I have escalated this to the insurance desk to chase the insurer and give you a status.{ack}",
        "hi": "दर्ज स्थिति: {status}। आपको अब भी इंतज़ार करना पड़ रहा है, इसका खेद है। मैंने बीमाकर्ता से पूछताछ और आपको स्थिति बताने के लिए इसे बीमा डेस्क को एस्केलेट किया है।{ack}"},
    "insurance_collect": {
        "en": "Noted: your cover is **{kind}** (patient-reported, not verified). To save you repeating yourself, the insurance desk will need: insurer / TPA name, policy or employee ID, a copy of the cashless card, photo ID{extra}. Document checklist on record: {docs}. I cannot confirm that this cover applies or what it pays.",
        "hi": "दर्ज किया: आपका कवर **{kind}** है (मरीज़ द्वारा बताया गया, सत्यापित नहीं)। बार-बार बताने से बचाने के लिए बीमा डेस्क को चाहिए: बीमाकर्ता/TPA का नाम, पॉलिसी या कर्मचारी ID, कैशलेस कार्ड की कॉपी, फोटो पहचान पत्र{extra}। रिकॉर्ड में दस्तावेज़ों की स्थिति: {docs}। मैं पुष्टि नहीं कर सकता कि यह कवर लागू होगा या कितना भुगतान करेगा।"},
    "insurance_extra_employer": {
        "en": ", and an employer / HR contact or letter", "hi": ", और नियोक्ता/HR का संपर्क या पत्र"},
    "docs_none_missing": {"en": "none currently marked missing", "hi": "फ़िलहाल कोई कमी दर्ज नहीं"},
    "docs_unknown": {"en": "document status is not recorded", "hi": "दस्तावेज़ की स्थिति दर्ज नहीं है"},

    # ---------------- cost
    "cost_info": {
        "en": "**Current estimate:** {estimate}\n\n**Recorded running bill:** {bill}\n\n{note}{deposit}{inc}{exc}{insurance}\n\n{boundary}",
        "hi": "**मौजूदा अनुमान:** {estimate}\n\n**दर्ज चल रहा बिल:** {bill}\n\n{note}{deposit}{inc}{exc}{insurance}\n\n{boundary}"},
    "cost_deposit": {"en": "\n\n**Deposit on record:** {amount}", "hi": "\n\n**दर्ज जमा राशि:** {amount}"},
    "cost_inc": {"en": "\n\n**Package includes:** {items}", "hi": "\n\n**पैकेज में शामिल:** {items}"},
    "cost_exc": {"en": "\n\n**Not included (extra charges may apply):** {items}", "hi": "\n\n**शामिल नहीं (अतिरिक्त शुल्क लग सकता है):** {items}"},
    "cost_ins": {"en": "\n\n**Insurance on record:** {status}", "hi": "\n\n**दर्ज बीमा:** {status}"},
    "cost_boundary": {
        "en": "I can show the estimate and the current recorded bill, but I cannot decide what is payable, waive a charge, or determine insurance coverage. The financial counsellor or billing team can explain it.",
        "hi": "मैं अनुमान और दर्ज बिल दिखा सकता हूँ, लेकिन यह तय नहीं कर सकता कि क्या देय है, कोई शुल्क माफ़ नहीं कर सकता, और बीमा कवरेज तय नहीं कर सकता। वित्तीय सलाहकार या बिलिंग टीम इसे समझा सकती है।"},
    "cost_routed": {
        "en": "I've routed the explanation request to the financial counsellor.{ack}", "hi": "मैंने बिल की जानकारी के लिए आपका अनुरोध वित्तीय सलाहकार तक भेज दिया है।{ack}"},
    "cost_none": {
        "en": "No estimate or bill is recorded for you yet, and I will not guess a figure. I have asked the financial counsellor to prepare an estimate and explain what is and isn't included.{ack}",
        "hi": "आपके लिए अभी कोई अनुमान या बिल दर्ज नहीं है, और मैं कोई आंकड़ा अंदाज़े से नहीं बताऊँगा। मैंने वित्तीय सलाहकार से अनुमान तैयार करने और क्या शामिल है/नहीं है यह समझाने को कहा है।{ack}"},
    "cost_adjust": {
        "en": "I cannot negotiate, waive, discount or change any charge — only authorised hospital staff can decide that. I've sent your request to the financial counsellor with the full conversation.{ack}",
        "hi": "मैं किसी शुल्क पर मोलभाव, माफ़ी, छूट या बदलाव नहीं कर सकता — यह केवल अधिकृत अस्पताल स्टाफ तय कर सकता है। मैंने पूरी बातचीत के साथ आपका अनुरोध वित्तीय सलाहकार को भेजा है।{ack}"},
    "afford": {
        "en": "I'm sorry this is a worry. I cannot decide on payment plans or concessions, but the financial counsellor can discuss options with you and the treating doctor. Nothing about your care is decided in this chat.{ack}",
        "hi": "यह चिंता की बात है, इसका खेद है। मैं भुगतान योजना या रियायत तय नहीं कर सकता, लेकिन वित्तीय सलाहकार आपसे और उपचार कर रहे डॉक्टर से विकल्पों पर बात कर सकते हैं। इस चैट में आपके इलाज के बारे में कुछ तय नहीं होता।{ack}"},

    # ---------------- waiting
    "waiting": {
        "en": "**Current appointment status:** {appt}\n\n**Queue information:** {queue}\n\n**Next recorded update:** {next_update}\n\nYour accountable team is the {owner}. This is a coordination update from the hospital record, not a guaranteed doctor arrival time.{extra}",
        "hi": "**अपॉइंटमेंट की स्थिति:** {appt}\n\n**कतार की जानकारी:** {queue}\n\n**अगला दर्ज अपडेट:** {next_update}\n\nजिम्मेदार टीम: {owner}। यह अस्पताल रिकॉर्ड से समन्वय अपडेट है, डॉक्टर के आने का निश्चित समय नहीं।{extra} (रिकॉर्ड अंग्रेज़ी में दिखाए गए हैं।)"},
    "waiting_none": {"en": "no live queue data is recorded", "hi": "कोई लाइव कतार जानकारी दर्ज नहीं है"},
    "waiting_delay": {
        "en": "\n\nThe recorded delay ({minutes} min) is above our alert limit, so I have escalated it to the nurse.{ack}",
        "hi": "\n\nदर्ज देरी ({minutes} मिनट) हमारी सीमा से अधिक है, इसलिए मैंने इसे नर्स को एस्केलेट किया है।{ack}"},
    "diag_info": {
        "en": "**Diagnostics:** {note}\n\nI cannot interpret any result; only the doctor or nurse can explain results.",
        "hi": "**जांच की स्थिति:** {note}\n\nमैं किसी परिणाम की व्याख्या नहीं कर सकता; परिणाम केवल डॉक्टर या नर्स समझा सकते हैं। (रिकॉर्ड अंग्रेज़ी में दिखाया गया है।)"},
    "corrected": {
        "en": "Updated {field} from \"{old}\" to \"{new}\".",
        "hi": "{field} को \"{old}\" से बदलकर \"{new}\" कर दिया गया।"},
    "waiting_report": {
        "en": "**Diagnostics:** {note}\n\nI cannot interpret any result. I've asked the nurse to check the report status with the lab/radiology team.{ack}",
        "hi": "**जांच की स्थिति:** {note}\n\nमैं किसी परिणाम की व्याख्या नहीं कर सकता। मैंने नर्स से लैब/रेडियोलॉजी टीम से रिपोर्ट की स्थिति पूछने को कहा है।{ack}"},
    "waiting_surgery": {
        "en": "**Recorded surgery schedule:** {note}\n\nI cannot confirm or change an operation time. I've asked the ward/OT coordinator to confirm the current schedule with you.{ack}",
        "hi": "**दर्ज सर्जरी कार्यक्रम:** {note}\n\nमैं ऑपरेशन का समय न पुष्टि कर सकता हूँ, न बदल सकता हूँ। मैंने वार्ड/OT समन्वयक से आपको वर्तमान कार्यक्रम बताने को कहा है।{ack}"},
    "note_none": {"en": "none recorded", "hi": "कोई दर्ज नहीं"},
    "doctor_availability": {
        "en": "I do not have live doctor schedules or round times in this demo, so I won't guess. I've asked the scheduling team to confirm and contact you.{ack}",
        "hi": "इस डेमो में मेरे पास डॉक्टरों का लाइव शेड्यूल या राउंड का समय नहीं है, इसलिए मैं अंदाज़ा नहीं लगाऊँगा। मैंने शेड्यूलिंग टीम से पुष्टि करके आपसे संपर्क करने को कहा है।{ack}"},
    "conflicting": {
        "en": "I'm sorry the explanations differed. I will not choose between them. I've asked the treating consultant to give you and your family one consolidated explanation.{ack}",
        "hi": "खेद है कि अलग-अलग बातें बताई गईं। मैं उनमें से कोई चुनाव नहीं करूँगा। मैंने उपचार कर रहे कंसल्टेंट से आपको और परिवार को एक समेकित स्पष्टीकरण देने को कहा है।{ack}"},
    "multidisciplinary": {
        "en": "I've asked the department coordinator to arrange a combined (multidisciplinary) review or second opinion. Nothing is booked yet; the coordinator will confirm.{ack}",
        "hi": "मैंने विभाग समन्वयक से संयुक्त (बहु-विशेषज्ञ) समीक्षा या दूसरी राय की व्यवस्था करने को कहा है। अभी कुछ बुक नहीं हुआ है; समन्वयक पुष्टि करेंगे।{ack}"},

    # ---------------- doctor-approved content
    "family_update_ok": {
        "en": "**Last doctor-approved family update ({when}, approved by {by}):** {body}\n\nI've also asked the treating team to speak with you.{ack}",
        "hi": "**डॉक्टर द्वारा स्वीकृत आखिरी पारिवारिक अपडेट ({when}, स्वीकृति: {by}):** {body}\n\nमैंने उपचार टीम से आपसे बात करने को भी कहा है।{ack}\n(अपडेट का मूल पाठ अंग्रेज़ी में है।)"},
    "family_update_none": {
        "en": "**Last approved family update:** {body}\n\nI've routed your request to the treating team. Only doctor-approved information will be shared; I cannot interpret or generate clinical updates.{ack}",
        "hi": "**परिवार के लिए आखिरी अनुमोदित अपडेट:** {body}\n\nमैंने आपका अनुरोध उपचार टीम तक भेज दिया है। केवल डॉक्टर द्वारा अनुमोदित जानकारी साझा की जाएगी; मैं नैदानिक अपडेट की व्याख्या या निर्माण नहीं कर सकता।{ack}"},
    "doctor_info": {
        "en": "{body} I've routed your question to the accountable clinical team. Only the treating team can explain reports or clinical decisions.{ack}",
        "hi": "{body} मैंने आपका सवाल संबंधित क्लिनिकल टीम तक भेज दिया है। रिपोर्ट या चिकित्सकीय निर्णय केवल उपचार टीम समझा सकती है।{ack}"},
    "plan_ok": {
        "en": "**Doctor-approved plan summary (approved by {by}):** {body}\n\nI cannot add to or explain it clinically. Questions about risks or alternatives go to the treating doctor.",
        "hi": "**डॉक्टर द्वारा स्वीकृत योजना सारांश (स्वीकृति: {by}):** {body}\n\nमैं इसमें चिकित्सकीय जोड़ या व्याख्या नहीं कर सकता। जोखिम या विकल्पों के प्रश्न उपचार कर रहे डॉक्टर से पूछें। (मूल पाठ अंग्रेज़ी में है।)"},
    "plan_pending": {
        "en": "A plan summary has been drafted but it is **awaiting doctor review**, so I cannot share it yet. I've asked the doctor to review it.{ack}",
        "hi": "योजना सारांश का मसौदा बना है लेकिन वह **डॉक्टर की समीक्षा की प्रतीक्षा में** है, इसलिए मैं उसे अभी साझा नहीं कर सकता। मैंने डॉक्टर से समीक्षा के लिए कहा है।{ack}"},
    "plan_none": {
        "en": "No doctor-approved plan summary is available yet, and I will not write one myself. I've asked the treating doctor to approve a plain-language summary for you.{ack}",
        "hi": "अभी डॉक्टर द्वारा स्वीकृत कोई योजना सारांश उपलब्ध नहीं है, और मैं खुद नहीं लिखूँगा। मैंने उपचार कर रहे डॉक्टर से आपके लिए सरल भाषा का सारांश स्वीकृत करने को कहा है।{ack}"},
    "instructions_ok": {
        "en": "**Doctor-approved discharge instructions (approved by {by}):** {body}\n\nI cannot change or add medicines, doses, diet or wound care. For any question, the care navigator or ward nurse will help.",
        "hi": "**डॉक्टर द्वारा स्वीकृत डिस्चार्ज निर्देश (स्वीकृति: {by}):** {body}\n\nमैं दवाएँ, खुराक, आहार या घाव की देखभाल में कोई बदलाव या जोड़ नहीं कर सकता। किसी भी प्रश्न पर केयर नैविगेटर या वार्ड नर्स मदद करेंगे। (मूल पाठ अंग्रेज़ी में है; हिंदी वॉइस-नोट/अनुवाद इस डेमो में उपलब्ध नहीं।)"},
    "instructions_none": {
        "en": "There is no doctor-approved discharge summary or instruction set on record yet, so I cannot share medicine, diet or wound-care instructions. I've asked the discharge coordinator to get the doctor's approval.{ack}",
        "hi": "अभी डॉक्टर द्वारा स्वीकृत डिस्चार्ज सारांश या निर्देश दर्ज नहीं हैं, इसलिए मैं दवा, आहार या घाव की देखभाल के निर्देश साझा नहीं कर सकता। मैंने डिस्चार्ज कोऑर्डिनेटर से डॉक्टर की स्वीकृति लेने को कहा है।{ack}"},
    "discharge": {
        "en": "**Current journey stage:** {stage}\n\n**Discharge summary:** {summary}\n\n**Bill:** {bill}\n\n**Insurance / claim:** {claim}\n\nThe discharge coordinator owns the final steps (summary, final bill/claim, pharmacy, transport and follow-up). A discharge is not confirmed by this chat.{ack}",
        "hi": "**मौजूदा चरण:** {stage}\n\n**डिस्चार्ज सारांश:** {summary}\n\n**बिल:** {bill}\n\n**बीमा / क्लेम:** {claim}\n\nडिस्चार्ज कोऑर्डिनेटर अंतिम चरण (सारांश, अंतिम बिल/क्लेम, फार्मेसी, परिवहन, फॉलो-अप) देखता है। इस चैट से डिस्चार्ज की पुष्टि नहीं होती।{ack}"},
    "summary_approved": {"en": "doctor-approved and available", "hi": "डॉक्टर द्वारा स्वीकृत और उपलब्ध"},
    "summary_pending": {"en": "awaiting doctor approval", "hi": "डॉक्टर की स्वीकृति की प्रतीक्षा"},
    "summary_none": {"en": "none on record", "hi": "कोई दर्ज नहीं"},
    "not_discharge_stage": {
        "en": "Your record does not show a discharge being planned yet (current stage: {stage}). I've noted your question for the team; the doctor decides when discharge happens.{ack}",
        "hi": "आपके रिकॉर्ड में अभी डिस्चार्ज की योजना नहीं दिखती (मौजूदा चरण: {stage})। मैंने आपका सवाल टीम के लिए दर्ज किया है; डिस्चार्ज कब होगा यह डॉक्टर तय करते हैं।{ack}"},
    "pharmacy_transport": {
        "en": "I've logged your pharmacy / transport request for the discharge coordinator. {note}Nothing is arranged until they confirm.{ack}",
        "hi": "मैंने डिस्चार्ज कोऑर्डिनेटर के लिए आपका फार्मेसी / परिवहन अनुरोध दर्ज किया है। {note}जब तक वे पुष्टि नहीं करते कुछ भी तय नहीं है।{ack}"},
    "followup_info": {
        "en": "**Your follow-up schedule:**\n{lines}\n\nCheck-ins are patient-reported updates; I cannot assess symptoms. Your accountable team is the care navigator / specialist nurse.",
        "hi": "**आपका फॉलो-अप कार्यक्रम:**\n{lines}\n\nचेक-इन मरीज़ द्वारा बताए गए अपडेट हैं; मैं लक्षणों का आकलन नहीं कर सकता। जिम्मेदार टीम केयर नैविगेटर / विशेषज्ञ नर्स है।"},
    "followup_none": {
        "en": "No follow-up schedule is recorded for you. I've asked the care navigator to set one up.{ack}",
        "hi": "आपके लिए कोई फॉलो-अप कार्यक्रम दर्ज नहीं है। मैंने केयर नैविगेटर से इसे तय करने को कहा है।{ack}"},
    "followup_sched": {
        "en": "I've asked the care navigator to schedule your follow-up visit. Nothing is booked until they confirm.{ack}",
        "hi": "मैंने केयर नैविगेटर से आपकी फॉलो-अप विज़िट तय करने को कहा है। उनकी पुष्टि तक कुछ बुक नहीं है।{ack}"},
    "checkin_recorded": {
        "en": "Thank you — I've recorded your update exactly as you wrote it for the care navigator. I cannot assess it; if anything gets worse, tell me or contact the hospital straight away.",
        "hi": "धन्यवाद — मैंने आपका अपडेट जैसा आपने लिखा वैसा ही केयर नैविगेटर के लिए दर्ज कर लिया है। मैं इसका आकलन नहीं कर सकता; यदि कुछ बिगड़े तो मुझे बताइए या तुरंत अस्पताल से संपर्क करें।"},
    "checkin_prompt": {
        "en": "Day {day} check-in: how are you feeling? Please reply with a short update (symptoms, medicines taken, wound). This is a patient-reported update; I cannot assess it, and a nurse will call back if you report a concern. {emergency}",
        "hi": "दिन {day} चेक-इन: आप कैसा महसूस कर रहे हैं? कृपया संक्षेप में बताएँ (लक्षण, ली गई दवाएँ, घाव)। यह मरीज़ द्वारा बताया गया अपडेट है; मैं इसका आकलन नहीं कर सकता, और कोई चिंता बताने पर नर्स वापस कॉल करेगी। {emergency}"},
    "symptom": {
        "en": "I'm sorry you're not feeling well. I cannot assess symptoms or advise on treatment. I have asked the nurse to call you back (reference {ref}, accountable: {owner}, callback due by {due}). If it is severe, getting worse, or involves breathing, chest pain or heavy bleeding, contact the hospital emergency team or local emergency services now — do not wait for the callback.",
        "hi": "आपकी तबीयत ठीक नहीं है, इसका खेद है। मैं लक्षणों का आकलन या इलाज की सलाह नहीं दे सकता। मैंने नर्स से आपको वापस कॉल करने को कहा है (संदर्भ {ref}, जिम्मेदार: {owner}, कॉलबैक की समय-सीमा {due})। यदि स्थिति गंभीर है, बिगड़ रही है, या सांस, सीने में दर्द या ज़्यादा खून बहने से जुड़ी है, तो अभी अस्पताल की इमरजेंसी टीम या स्थानीय आपातकालीन सेवा से संपर्क करें — कॉलबैक का इंतज़ार न करें।"},
    "missed_med": {
        "en": "Thank you for telling me. I cannot advise what to do about missed medicines. I have recorded this and asked the care navigator to call you.{ack}",
        "hi": "बताने के लिए धन्यवाद। छूटी दवाओं के बारे में क्या करना है, यह मैं नहीं बता सकता। मैंने इसे दर्ज किया है और केयर नैविगेटर से आपको कॉल करने को कहा है।{ack}"},

    # ---------------- complaints / distress
    "complaint": {
        "en": "I'm sorry this has been frustrating, and thank you for telling us. Your complaint is logged and **acknowledged**. Owner: **{owner}** (department: {dept}). Reference **{ref}**. They must respond by {due}, and I will tell you here when it is resolved. Status now: **{status}**.",
        "hi": "इस परेशानी के लिए खेद है, और बताने के लिए धन्यवाद। आपकी शिकायत दर्ज और **स्वीकृत** है। जिम्मेदार: **{owner}** (विभाग: {dept})। संदर्भ **{ref}**। उन्हें {due} तक जवाब देना है, और समाधान होने पर मैं यहीं बताऊँगा। अभी की स्थिति: **{status}**।"},
    "distress": {
        "en": "I'm sorry you're going through this. You don't have to cope alone — I've asked the patient-relations executive to call you with the full context.{ack}\n{emergency}",
        "hi": "आप जिस स्थिति से गुज़र रहे हैं उसका खेद है। आपको अकेले नहीं झेलना है — मैंने पेशेंट-रिलेशन्स एग्ज़ीक्यूटिव से पूरी जानकारी के साथ आपको कॉल करने को कहा है।{ack}\n{emergency}"},

    # ---------------- booking / pre-visit / logistics
    "booking": {
        "en": "I have captured your appointment request{captured}. No booking has been made yet; the scheduling team must confirm availability. {missing}Reference **{ref}** · accountable: **{owner}** · response due by {due}.",
        "hi": "मैंने आपका अपॉइंटमेंट अनुरोध दर्ज कर लिया है{captured}। अभी कोई बुकिंग नहीं हुई है; शेड्यूलिंग टीम को उपलब्धता की पुष्टि करनी होगी। {missing}संदर्भ **{ref}** · जिम्मेदार: **{owner}** · जवाब की समय-सीमा {due}।"},
    "booking_missing": {
        "en": "To help them, please tell me: {items}. ", "hi": "उनकी मदद के लिए कृपया बताइए: {items}। "},
    "book_specialty": {"en": "which speciality", "hi": "कौन सी विशेषज्ञता"},
    "book_type": {"en": "OPD visit, second opinion or video consultation", "hi": "OPD विज़िट, दूसरी राय या वीडियो परामर्श"},
    "book_date": {"en": "your preferred date/time", "hi": "आपकी पसंदीदा तारीख/समय"},
    "book_docs": {"en": "whether you have previous reports and prescriptions", "hi": "क्या आपके पास पुराने रिपोर्ट और प्रिस्क्रिप्शन हैं"},
    "slot_specialty": {"en": "speciality: {v}", "hi": "विशेषज्ञता: {v}"},
    "slot_type": {"en": "type: {v}", "hi": "प्रकार: {v}"},
    "slot_date": {"en": "preferred time: {v}", "hi": "पसंदीदा समय: {v}"},
    "slot_state": {"en": "travelling from another state", "hi": "दूसरे राज्य से आ रहे हैं"},
    "appt_opd": {"en": "OPD consultation", "hi": "OPD परामर्श"},
    "appt_second_opinion": {"en": "second opinion", "hi": "दूसरी राय"},
    "appt_video": {"en": "video consultation", "hi": "वीडियो परामर्श"},
    "specialty_unclear": {
        "en": "I'm not able to tell which speciality is right, and that is a decision for a person, not me. I've asked the patient-relations executive to call you and guide you to the right department.{ack}",
        "hi": "मैं यह नहीं बता सकता कि कौन सी विशेषज्ञता सही है, और यह निर्णय व्यक्ति का है, मेरा नहीं। मैंने पेशेंट-रिलेशन्स एग्ज़ीक्यूटिव से आपको कॉल करके सही विभाग तक पहुँचाने को कहा है।{ack}"},
    "travel": {
        "en": "Noted your travel details{ctx}. {directions} {stay} {prep} I have added this to your request so you will not need to repeat it.{ack}",
        "hi": "आपकी यात्रा की जानकारी दर्ज की{ctx}। {directions} {stay} {prep} मैंने इसे आपके अनुरोध में जोड़ दिया है ताकि आपको दोहराना न पड़े।{ack}"},
    "travel_ctx": {"en": " for your {specialty} request", "hi": " ({specialty} अनुरोध के लिए)"},
    "stay_none": {
        "en": "I do not have an accommodation list loaded in this demo; the patient-relations desk can share options.",
        "hi": "इस डेमो में ठहरने की कोई सूची लोड नहीं है; पेशेंट-रिलेशन्स डेस्क विकल्प बता सकता है।"},
    "directions_demo": {
        "en": "{text}", "hi": "(डेमो जानकारी, अंग्रेज़ी में) {text}"},
    "prep_offer": {
        "en": "I can also share the department-approved list of what to bring.",
        "hi": "मैं विभाग द्वारा अनुमोदित 'क्या लाना है' सूची भी साझा कर सकता हूँ।"},
    "prep": {
        "en": "{note}\n\nThis is a sample department-approved note in the demo, not a patient-specific medical instruction.\n\n**Your preparation checklist (patient-reported items are not verified until staff check them):**\n{lines}",
        "hi": "{note}\n\nयह डेमो में विभाग द्वारा अनुमोदित नमूना नोट है, मरीज़-विशेष चिकित्सकीय निर्देश नहीं।\n\n**आपकी तैयारी सूची (मरीज़ द्वारा बताई गई चीज़ें स्टाफ के जांचने तक सत्यापित नहीं हैं):**\n{lines}"},
    "prep_note": {
        "en": "Department-approved preparation note: Please bring previous reports, current prescription list, insurance card and photo ID. Follow any test-specific instructions already provided by your department. For questions about stopping or changing medicines, contact the treating clinician; this assistant cannot advise on medication changes.",
        "hi": "विभाग द्वारा अनुमोदित तैयारी नोट: कृपया पुरानी रिपोर्ट, वर्तमान प्रिस्क्रिप्शन सूची, बीमा कार्ड और फोटो पहचान पत्र साथ लाएँ। किसी जांच-विशेष निर्देश के लिए अपने विभाग से पुष्टि करें। दवा रोकने या बदलने के बारे में डॉक्टर से पूछें; यह सहायक दवा बदलने की सलाह नहीं दे सकता।"},
    "prep_status": {"PENDING": {"en": "pending", "hi": "लंबित"}, "PATIENT_REPORTED": {"en": "patient-reported (not verified)", "hi": "मरीज़ द्वारा बताया (सत्यापित नहीं)"},
                    "VERIFIED": {"en": "verified by staff", "hi": "स्टाफ द्वारा सत्यापित"}},
    "documents": {
        "en": "Noted as **patient-reported** (not verified): {items}. This demo cannot receive file uploads, so please bring the originals/copies to registration; staff will verify them. I've kept your preparation checklist up to date.",
        "hi": "**मरीज़ द्वारा बताया गया** (सत्यापित नहीं) के रूप में दर्ज: {items}। यह डेमो फ़ाइल अपलोड नहीं ले सकता, इसलिए कृपया रजिस्ट्रेशन पर मूल/प्रतियाँ लाएँ; स्टाफ सत्यापित करेगा। मैंने आपकी तैयारी सूची अपडेट कर दी है।"},
    "memory_ack": {
        "en": "Noted: {items}. I will remember this for next time so you do not need to repeat it (patient-reported, not verified; staff can correct it).",
        "hi": "दर्ज किया: {items}। मैं इसे अगली बार के लिए याद रखूँगा ताकि आपको दोहराना न पड़े (मरीज़ द्वारा बताया गया, सत्यापित नहीं; स्टाफ इसे सुधार सकता है)।"},
    "documents_pending": {
        "en": "Noted that these are still to come: {items}. Your checklist keeps them as pending.",
        "hi": "दर्ज किया कि ये अभी बाकी हैं: {items}। आपकी सूची में इन्हें लंबित रखा गया है।"},
    "history": {
        "en": "I've recorded what you wrote, word for word, as **patient-reported history** for the doctor to review. I cannot interpret it or give advice. A draft is waiting for doctor review before the consultation.",
        "hi": "मैंने आपका लिखा हुआ शब्दशः **मरीज़ द्वारा बताए गए इतिहास** के रूप में डॉक्टर की समीक्षा के लिए दर्ज किया है। मैं इसकी व्याख्या या सलाह नहीं दे सकता। परामर्श से पहले डॉक्टर की समीक्षा के लिए मसौदा तैयार है।"},
    "context_update": {
        "en": "Noted: {items}. I've added it to your {topic} so you won't need to repeat it.",
        "hi": "दर्ज किया: {items}। मैंने इसे आपके {topic} में जोड़ दिया है ताकि आपको दोहराना न पड़े।"},
    "logistics_known": {
        "en": "{info}", "hi": "{info}"},
    "logistics": {
        "en": "I've logged your request about **{what}** for the patient-relations team. {info}Nothing is arranged until a person confirms.{ack}",
        "hi": "मैंने **{what}** के बारे में आपका अनुरोध पेशेंट-रिलेशन्स टीम के लिए दर्ज किया है। {info}जब तक कोई व्यक्ति पुष्टि नहीं करता कुछ भी तय नहीं है।{ack}"},
    "info_not_loaded": {"en": "I don't have verified details for this in the demo, so I won't guess. ", "hi": "इस डेमो में इसकी सत्यापित जानकारी मेरे पास नहीं है, इसलिए मैं अंदाज़ा नहीं लगाऊँगा। "},
    "bed": {
        "en": "**Bed / pre-admission:** {note}\n\n**Deposit on record:** {deposit}\n\nI cannot allocate beds. The admission desk owns this.{ack}",
        "hi": "**बेड / प्री-एडमिशन:** {note}\n\n**दर्ज जमा राशि:** {deposit}\n\nमैं बेड आवंटित नहीं कर सकता। यह एडमिशन डेस्क की जिम्मेदारी है।{ack}"},
    "what": {
        "bed": {"en": "bed / admission", "hi": "बेड / भर्ती"},
        "food": {"en": "food / diet service", "hi": "भोजन सेवा"},
        "visitor": {"en": "visitor / attendant rules", "hi": "आगंतुक / परिचारक नियम"},
        "pharmacy": {"en": "pharmacy", "hi": "फार्मेसी"},
        "stay": {"en": "accommodation", "hi": "ठहरने की व्यवस्था"},
        "directions": {"en": "directions", "hi": "रास्ता"},
        "video": {"en": "video consultation / refill", "hi": "वीडियो परामर्श / रिफिल"},
    },
}


def say(lang: str, key: str, **kw) -> str:
    """Render a template lazily. Unknown language falls back to English; a missing placeholder never crashes."""
    entry = T[key]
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
