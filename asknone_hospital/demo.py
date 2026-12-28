"""Demo mode (ASKNONE_DEMO=1): answer everyday questions from mock data instead of forwarding them to staff.

Still forwarded in demo mode: emergencies and worsening, clinical questions, symptoms and consent, an explicit request for a person,
complaints and distress, discounts and ambulance requests, an unverified family member, unsupported languages, and two messages in a
row that nobody understood. With the flag unset only `small_talk()` is used: a thank-you or a goodbye needs no hospital data.

`answer()` returns (status, reply), or None to let the normal rules handle the message. Topics are tried in order, first match wins.
Patterns cover English, Hindi and Hinglish; they were widened from the failures printed by `python -m simulation.run --show all`.
"""
import os
import re

from . import brief, llm_router, nlu, ports, scheduling, self_service, tariff
from .replies import say
from .constants import BILL_DISPUTE_PATTERN
from .demo_data import HOSPITAL, PATIENT
from .replies import say

FRONT_DESK = "Front desk"
# Intents the demo never takes over: the normal rules forward these to the right people.
KEEP = {"urgent", "deterioration", "consent", "treatment_decision", "clinical_question", "symptom_report", "missed_medicine", "missed_checkin", "human",
        "complaint", "distress", "conflicting", "checkin_report", "prescription", "ai_identity"}
STAFF_ONLY = r"negotiat\w*|waive|discount|concession|bargain|reduce (the |my )?(bill|charges?|cost)|lower (the |my )?(bill|charges?)|छूट|माफ़|माफ कर|kam kar|ambulance|एम्बुलेंस"
# PATIENT_JOURNEY.md "Bring in a person when": the demo never answers these from mock data, the rules open the owned request
# (insurer rejects/cuts, affordability, cost dispute or overrun, pharmacy/transport to arrange, a long insurance wait, a missed check-in).
NEEDS_PERSON = (r"\b(reject\w*|declin\w*|denied)\b|\bcut\b.{0,20}\b(amount|approval|claim)|\b(can'?t|cannot|unable to|not able to) afford|"
                r"\b(that'?s|it'?s|this is) (a lot|too much) for us\b|"
                r"financial (help|assistance|difficulty|trouble)|पैसे नहीं|खर्च नहीं उठा|paise nahi|" + BILL_DISPUTE_PATTERN + "|"
                r"\barrange\b.{0,40}\b(medicines?|pharmacy|car|cab|taxi|transport|vehicle)|\b(car|cab|taxi|transport|vehicle) to take (me|him|her|us) home|"
                r"\b(\d+|two|three|four|five|six) (hours?|hrs)\b.{0,40}\b(nobody|no one)\b")
BOOKING = (r"\b(book|reschedule|cancel|postpone)\b|\b(want|need|would like|wanna) (to (see|meet|consult|visit)|(an? )?(appointment|slot|consultation))|"
           r"\bappointment (with|for)\b|\b(fix|get|make) (me )?(an? )?appointment|अपॉइंटमेंट (बुक|चाहिए|लेना)|appointment (chahiye|book|lena)|दिखाना है|dikhana hai")
WANTS_VISIT = (BOOKING + r"|\bappt\b|\b(see|meet|consult)\b.{0,20}\b(dr|doctor|specialist|\w+(ologist|iatrician))\b|\b(see|meet) dr\b|"
               r"(डॉक्टर|डॉ\.?).{0,25}से मिलना|से मिलना है|(doctor|dr\.?).{0,25}se milna|milna hai")
WAIT_QUESTION = r"how long|\bwait(ing)?\b|कितना समय|कितनी देर|kitni der"
MY_APPT = r"\bi (have |had )?booked\b|did i (already )?book|have i (already )?booked|\bmy (next |upcoming |\w+ )?(appt|appointment|visit|booking)\b|(appt|appointment) (date|time|kab)|am i booked|se mil rah"
GREETING_ONLY = r"^(h+i+|he+y+|he+l+o+|morning|evening|सुप्रभात|शुभ (प्रभात|संध्या)|प्रणाम|नमस्ते|नमस्कार|namaste|pranam|good (morning|evening|afternoon))( (ji|जी|there|sir|madam))?[ ,]*(good (morning|evening|afternoon))?[\s.!]*$"
PRICE_WORDS = r"how much|\bcost|\bprice|\bcharges?\b|\bfees?\b|\brates?\b|कितने (का|की)|कीमत|शुल्क|फीस|kitne (ka|ki)|kitna (lagta|lagega|hai)|(का|की) (खर्च|रेट)|रेट"

# (topic, pattern). Order matters: specific hospital topics first, then the patient's own record, then broad ones.
GENERAL_FIRST = [
    ("contact", r"number of\b|nurse station|number for\b|who (do|should|can) (i|we) (call|contact)|\be-?mail\b|डेस्क से (बात|संपर्क)|wale se (baat|contact) kaise|(phone|contact|helpline|telephone|mobile)\s*(number|no\b|details)?|\b(desk|reception|billing|emergency|help ?desk|pharmacy|hospital)\b.{0,25}\b(number|contact|extension|email)|"
                r"\b(number|contact|extension|email)\b.{0,25}\b(desk|reception|billing|emergency|help ?desk|pharmacy|hospital)|फ़ोन नंबर|फोन नंबर|संपर्क|का नंबर|ka number|number (batao|do|dijiye)|helpline"),
    ("pharmacy", r"pharmacy|medical (store|shop)|chemist|\bmedicines? (counter|delivery|shop)|फार्मेसी|दवाई? की दुकान|dawai? ki dukaa?n"),
    ("parking", r"\bpark(ing|ng)?\b|\bvalet\b|पार्किंग|पार्क कर|गाड़ी (कहाँ|कहां|खड़ी|पार्क)|बाइक|खड़ी कर|gaa?di (kahan|park)|\bbike\b"),
    ("wifi", r"wi-?fi|\binternet\b|वाई.?फाई"),
    ("atm", r"\batm\b|cash machine|एटीएम"),
    ("wheelchair", r"wheel ?chair|stretcher|व्हील ?चेयर"),
    ("prayer", r"prayer|\btemple\b|chapel|mosque|namaz|प्रार्थना|मंदिर|poo?ja\b|puja"),
    ("lost", r"lost (and|&) found|\blost (my |a )?(bag|wallet|phone|keys|glasses|belonging\w*|purse)|खो गय[ाी]|kho gay[ai]"),
    ("lab_hours", r"\b(lab|sample collection|pathology)\b.{0,25}\b(timings?|time|hours|open|close)|\b(timings?|hours)\b.{0,15}\blab\b|लैब.{0,15}(समय|टाइम|कब)|lab (kab|ka time|timing)"),
    ("documents", r"(what|which).{0,20}(documents?|papers?|\bid\b)|(documents?|papers?).{0,25}(bring|need|carry|required|chahiye|le k|le ja)|what (should|do) (i|we) (need to )?(bring|carry)|reports? .{0,15}(bring|carry)|(bring|carry).{0,15}reports?|"
                  r"aadhaa?r|referral( letter)?|\bfast(ing)?\b|empty stomach|(prepare|preparation) .{0,15}(for|before)|(before|prepare for) (the |my )?(blood |)(test|scan|mri)|test se pehle|"
                  r"दस्तावेज़|दस्तावेज|काग़ज़|कागज|क्या (लाना|लाऊं|लाऊँ)|क्या ले ?(कर|के)|खाली पेट|documents?.{0,15}(kya|kaun)|kya (lana|laana|le k)|le (kar|ke) aa|khali pet"),
    ("food", r"diabetic (diet|food|meals?)|diet (food|menu|available)|canteen|cafeteria|\bfood\b|\bmeals?\b|lunch|dinner|breakfast|snacks|tiffin|\bcoffee\b|\bchai\b|\btea\b|खाना|भोजन|कैंटीन|चाय|khaana|khana (milta|milega|kahan|la)|ghar ka khana"),
    ("visiting", r"coming to see (me|him|her|us)|\b(son|daughter|child|children|kid|kids|wife|husband|father|mother|brother|sister|parents?|family|relatives?|friends?)\b.{0,30}\b(visit|come (and )?see|come to see)\b|\bvisit me\b|\bcome (and )?see me\b|(bachch?[ea]|kids?).{0,25}\b(mil|visit)|visit(ing|or)s?\b|visit (hours|time|timing)|\bcan (i|we) visit\b|(kids?|children).{0,30}(allowed|visit)|विज़िटिंग|विजिटिंग|रात.{0,15}रुक|attendant|overnight|stay (with|the night)|(wife|husband|family|son|daughter|relative|mother|father)s? .{0,15}stay (with|here|over|in the)|"
                 r"मिलने (का|के|आ)|परिचारक|रात (में|को)? ?रुक|साथ (रह|रुक)|milne|raat (ko|mein|me) (koi )?rukh?|saath ruk"),
    ("accommodation", r"accommodation|relatives? .{0,12}stay|stay facility|(facility|place) for famil|\bhotels?\b|guest ?house|lodge|lodging|dharamshala|place to stay|where (can|do|should|to) .{0,20}stay|(room|stay)s? (nearby|near)|"
                      r"ठहरने|ठहर|रुकने की|कहाँ रुक|कहां रुक|होटल|धर्मशाला|गेस्ट हाउस|rukne|thehar|kahan ruk"),
    ("payment_help", r"\bafford\b|too expensive|can'?t pay|cannot pay|unable to pay|financial (help|assistance|aid|support|difficulty)|\bloan\b|पैसे नहीं|खर्च नहीं उठा|महंगा|आर्थिक|paise nahi|mehnga"),
    ("payment", r"\b(upi|gpay|google pay|phonepe|paytm|net ?banking|emi|instal+ments?|receipt|invoice|refund|demand draft|cheque)\b|(credit|debit) ?card|\bcash\b(?!less)|pay(ment)? (by|with|using|through|online|method|option|mode)s?|"
                r"(accept|take)s? (cards?|upi)|(क्रेडिट|डेबिट) ?कार्ड|(how|where) (do|can|should|to)( i| we)? pay|\b(can|could) (i|we) pay\b|billing counter|card payment|बिलिंग काउंटर|भुगतान|पेमेंट|रसीद|किस्त|नकद|कैश(?!लेस)|कार्ड से|पैसे (कहाँ|कैसे|कहां)|"
                r"payment (kaise|kahan|kar)|paise (kaise|kahan)|card (chalta|se|lete)|upi (se|chalta)|receipt (mil|chahiye)"),
    ("insurers", r"\b(accept|take|tie.?up|empanel\w*|work with)\b.{0,40}\b(insurance|insurer|policy|health|star|hdfc|icici|bajaj|cghs|echs|ayushman|tpa|mediclaim)\b|which (insurance|insurers|tpas?|companies)|"
                 r"(insurance|ayushman|cghs|echs|tpa) .{0,15}(accepted|supported)|\bis (star|hdfc|icici|bajaj|ayushman|cghs|echs)\b.{0,20}(accepted|covered here|ok)|कौन (सा|सी|से) (बीमा|इंश्योरेंस)|(बीमा|इंश्योरेंस|आयुष्मान).{0,15}(लेते|स्वीकार|चलता|मान्य)|"
                 r"(insurance|ayushman|star health) .{0,15}(chalta|chalega|lete|accept)|kaun ?sa insurance"),
]
RECORD = [
    ("followup", r"follow.?up|come back .{0,25}(check|week|days)|check.?up after|after (the |my )?discharge|check.?ins?\b|recovery (plan|visit)|next (review|check.?up)|फॉलो.?अप|डिस्चार्ज के बाद|follow up|discharge ke baad"),
    ("insurance", r"insur\w*|cashless|\bclaim\b|pre.?auth\w*|pre.?approval|\btpa\b|mediclaim|\bpolicy\b|\bcover(ed|age|s)?\b|ayushman|cghs|(?<!doctor )approved|बीमा|पॉलिसी|इंश्योरेंस|कैशलेस|क्लेम|मंज़ूरी|मंजूरी|bima\b|manzoori|(?<!doctor )approval"),
    ("discharge", r"discharg\w*|take .{0,20}home|\bgo(ing)? home\b|leave the hospital|डिस्चार्ज|छुट्टी|घर (कब|जा सक)|chh?utti|ghar kab"),
    ("report", r"how long .{0,30}(report|result)|(report|results?|scan|mri|\bct\b|x-?ray|ultrasound|pathology|blood test|lab|test|रिपोर्ट|जांच|जाँच|टेस्ट).{0,40}(ready|when|status|get|collect|come|came|uploaded|aaya|available|pending|download|received|done|where|कब|आई|आय[ाी]|मिले|मिलेगी|तैयार|kab|milegi|milega|tayy?ar|aayi)|"
               r"(ready|when|status|get|collect|where|kab|कब).{0,40}(report|results?|scan|रिपोर्ट)"),
    ("update", r"status of (the )?patient|(operation|surgery) (finished|over|done|went)|how (did )?the (surgery|operation)|\bupdate\b|latest on|visited (the patient|him|her)|doctor .{0,15}(visited|seen)|\bstable\b|राउंड|round (pe|par)|(mom|mum|mother|dad|father|papa|mummy|son|daughter|wife|husband|bhai) .{0,20}(stable|doing|eating|theek|thik|kais[ei])|how'?s (mom|dad)|\b(any|latest|new) news\b|how('s| is| was)? (he|she|the patient|my (mom|mum|mother|dad|father|wife|husband|son|daughter|brother|sister|grand\w+))|how (is|are) (he|she|they) (doing|now|today)|condition|\bicu\b|"
               r"तबीयत|हालत|कैसे हैं|कैसी है|कैसा है|मरीज़?|अपडेट|haal\b|halat|kais[ei] (hai|hain)|koi update|patient ka"),
    ("appointment", r"did i (already )?book|have i (already )?booked|\bmy (next |upcoming |\w+ )?(appt|appointment|visit|booking|slot)\b|मेरा (विज़िट|विजिट)|appt (date|time)|which room .{0,20}doctor|(what|which) doctor (do|am|will) i|मेरे डॉक्टर कौन|mer[ae] doctor kaun|se mil rah|when is my|what time (is )?(my|the) (visit|appointment)|which doctor (am i|will i|is seeing)|who (am i|will i be) (seeing|meeting)|do i have (an? )?(appointment|booking)|"
                    r"appointment (kab|time|confirm|hai)|am i booked|मेरा अपॉइंटमेंट|मेरी (अपॉइंटमेंट|विज़िट|बुकिंग)|मुझे (किस|कौन से) डॉक्टर|mer[ai] (appointment|visit|booking)|mujhe kaun ?se doctor"),
    ("admission", r"एडमिशन|एडवांस|advance .{0,20}admission|private room|\bbed\b|admission|\badmit(ted)?\b|which ward|my (ward|room)|room (number|allot\w*|allocat\w*|ready)|get a room|बेड|भर्ती|वार्ड|कमरा (कब|नंबर|मिले)|bharti|bed (kab|milega)|kamra"),
    ("waiting", r"कितना समय लगेगा|कितने मरीज़?|seeing patients|\bwait(ing)?\b|\bqueue\b|\btoken\b|how long|running (late|behind)|doctor (is )?late|(people|patients|ppl).{0,15}(ahead|before me)|my turn|\bdelay\w*|इंतज़ार|इंतजार|कितनी देर|कब तक|टोकन|नंबर कब|मेरी बारी|देरी|"
                r"kitni der|kitna time|intez?a+r|number kab|kab tak|meri baari|\bline\b"),
]
GENERAL_LAST = [
    ("doctors", r"(which|what) (days?|time)\b.{0,40}\b(doctor|dr|specialist|\w+ologist)\b|(\w+ology|orthopaedics|paediatrics|\bent)\b.{0,15}\b(open|timings?|hours)\b|(opd|doctors?|dr\.?|specialist|consultant|\w+(ologist|iatrician)|surgeon|डॉक्टर|ओपीडी|विशेषज्ञ).{0,45}(timings?|time|hours|schedule|days?|available|availability|sits?\b|open|free|on (mon|tues|wednes|thurs|fri|satur|sun)day|कब|समय|टाइम|उपलब्ध|दिन|बैठ|kab|baith\w*|milte)|"
                r"when (does|do|is|are|can i (see|meet)).{0,30}(doctor|dr\b|specialist|opd|\w+(ologist|iatrician))|who (is|are) (the |your )?.{0,25}(doctor|specialist|surgeon|\w+(ologist|iatrician))|which doctors?\b|list of doctors|डॉ\.? .{0,25}(उपलब्ध|कब|मिल|बैठ)|\bis (dr\.?|doctor) \w+|"
                r"do you have (an? )?.{0,20}(doctor|specialist|\w+(ologist|iatrician)|department)|कौन.{0,20}(डॉक्टर|विशेषज्ञ)|डॉक्टर कौन|kaun.{0,15}(doctor|specialist)|doctor kaun"),
    ("hours", r"(hospital|opd|clinic|you).{0,15}(timings?|hours|open|close[sd]?)\b|open (on )?(sunday|saturday|today|now)|(opening|working) hours|opd (timing|time)|अस्पताल.{0,15}(समय|खुल|बंद)|kab (khulta|band)|kitne baje"),
    ("pharmacy", r"pharmacy|medical (store|shop)|chemist|\bmedicines? (counter|delivery|shop)|फार्मेसी|दवाई? की दुकान|dawai? ki dukaa?n"),
    ("documents", r"(what|which).{0,20}(documents?|papers?|\bid\b).{0,30}|(documents?|papers?).{0,25}(bring|need|carry|required|chahiye)|what (should|do) (i|we) (need to )?(bring|carry)|\bfast(ing)?\b|empty stomach|"
                  r"(prepare|preparation|before) .{0,15}(test|scan|visit|appointment|surgery|mri)|दस्तावेज़|दस्तावेज|काग़ज़|कागज|क्या (लाना|लाऊं|लाऊँ)|खाली पेट|documents? (kya|kaun)|kya (lana|laana|le kar)|khali pet"),
    ("directions", r"where('s| is| are| can i find)|how (do|to|can|should) (i |we )?(get|reach|find|come|go)|\baddress\b|\blocation\b|directions?|\bmap\b|which (floor|block|building|level)|\bfloor\b|\bfrom (the )?(airport|station)|\b(airport|railway|metro|bus stand)\b|entrance|"
                   r"पता|कहाँ (है|पर)|कहां (है|पर)|कैसे (पहुँच|पहुंच|आएं|आऊं|जाएं)|रास्ता|किस (मंज़िल|मंजिल|फ्लोर)|kahan (hai|par|h\b)|kaise (pahun?ch|aa[eu]n|jaa?[eu]n)|kidhar|raasta"),
]
BILL = r"\bdue\b|my account|\bbill\b|estimate|deposit|\bpackage\b|\bpaid\b|\bowe\b|how much.{0,25}(pay|so far|total)|my (charges|cost|expense|payment)|outstanding|\bbalance\b|बिल|जमा|पैकेज|कितना (भरना|देना|बाकी|हुआ)|ख़र्च|खर्च|kitna (dena|hua|baki|baaki|bharna)|kharcha"
SMALLTALK = [
    ("who", r"who (are|r) (you|u)\b|what are you|are you (a |an )?(real )?(bot|robot|human|person|machine|ai|computer)|आप कौन|(आप|तुम).{0,8}(रोबोट|बॉट|इंसान|मशीन)|aap (kaun|bot|robot)|tum kaun"),
    ("can", r"what (can|do) (you|u) (do|help)|how (can|do) you help|what can i ask|what (all )?can you|help me with what|आप क्या (कर|मदद)|क्या मदद|kya (kar sakte|madad kar|help)"),
    ("how", r"how (are|r) (you|u)\b|how'?s it going|आप कैसे|कैसे हो|kaise ho|kaise hain aap"),
    ("bye", r"that'?s all|nothing else|no thanks|\bbye\b|goodbye|see (you|ya)|good ?night|take care|अलविदा|फिर मिल|alvida|phir milte"),
    ("thanks", r"nice to (meet|talk)|good to (meet|talk)|thank|\bthx\b|\btysm\b|\bty\b|appreciate|धन्यवाद|शुक्रिया|dhanya?va+d|shukriya"),
    ("ok", r"^(ok(ay)?|k|great|nice|cool|good|perfect|awesome|alright|got it|understood|fine|super|accha|acha|theek( hai)?|thik hai|ठीक( है)?|अच्छा|badhiya|बढ़िया)([ ,]+(great|thanks|then|got it|good|hai|badhiya|बढ़िया))*[\s.!👍]*$"),
]
SMALLTALK_TEXT = {
    "who": ("I'm AskNone, the hospital's AI assistant. I'm not a person, but I can get you to one if you ask.", "मैं AskNone हूँ, अस्पताल का AI सहायक। मैं इंसान नहीं हूँ, पर कहें तो किसी स्टाफ़ से जोड़ सकता हूँ।"),
    "can": ("I can book appointments, share prices and your bill, check insurance and reports, and answer questions about doctors, visiting hours, parking, food and directions.", "मैं अपॉइंटमेंट बुक कर सकता हूँ, शुल्क और आपका बिल बता सकता हूँ, बीमा और रिपोर्ट देख सकता हूँ, और डॉक्टर, मिलने के समय, पार्किंग, खाने और रास्ते के बारे में बता सकता हूँ।"),
    "how": ("I'm doing well, thank you. How can I help you today?", "मैं ठीक हूँ, धन्यवाद। आज मैं कैसे मदद करूँ?"),
    "bye": ("Take care. I'm here whenever you need me.", "ध्यान रखिए। जब ज़रूरत हो, मैं यहीं हूँ।"),
    "thanks": ("You're welcome. I'm here if anything else comes up.", "आपका स्वागत है। और कुछ मदद चाहिए?"),
    "ok": ("I'm glad I could help. Is there anything else you need?", "ठीक है। और कुछ चाहिए?"),
}
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
DOCTOR_WORDS = {  # words patients use that nlu's department patterns do not cover
    "cardiologist": "Cardiology", "neurologist": "Neurology / Neuro Sciences", "oncologist": "Oncology", "nephrologist": "Nephrology",
    "orthopaedic": "Orthopaedics", "orthopedic": "Orthopaedics", "gastroenterologist": "Gastroenterology", "pulmonologist": "Pulmonology",
    "dermatologist": "Dermatology", "paediatrician": "Paediatrics", "pediatrician": "Paediatrics", "gynaecologist": "Gynaecology", "gynecologist": "Gynaecology",
}


# When no pattern above matched but the base rules did understand the topic, answer that topic rather than forwarding it to staff.
BY_INTENT = {
    "logistics_food": "food", "logistics_visitor": "visiting", "travel": "directions", "discharge_pharmacy": "pharmacy", "prep": "documents",
    "afford": "payment_help", "logistics_bed": "admission", "doctor_info": "update", "icu_update": "update", "waiting": "waiting",
    "report_status": "report", "insurance": "insurance", "cost": "bill", "discharge": "discharge", "followup": "followup",
    "followup_sched": "followup", "doctor_availability": "doctors", "specialty_unclear": "unsure", "plan_summary": "plan", "multidisciplinary": "plan",
}
# What the model may choose from when no rule understood the message (only with ASKNONE_USE_LLM=1). It picks a label; the answer is still mock data.
TOPIC_HELP = {
    "visiting": "visiting hours, attendants, who can stay with the patient", "food": "canteen, meals, bringing food", "parking": "parking a vehicle",
    "directions": "address, how to reach, where something is in the hospital", "accommodation": "places for relatives to stay", "wifi": "internet",
    "wheelchair": "wheelchair or stretcher", "contact": "phone numbers, who to contact", "pharmacy": "pharmacy", "hours": "opening hours",
    "documents": "what to bring, how to prepare for a test", "payment": "how to pay, receipts", "payment_help": "trouble affording treatment",
    "bill": "their own bill, estimate or deposit", "insurance": "their insurance or claim", "report": "when a test report will be ready",
    "waiting": "how long they must wait, their queue position", "appointment": "their existing appointment", "admission": "bed or admission",
    "discharge": "going home from hospital", "followup": "visits after discharge", "update": "how an admitted relative is doing",
    "doctors": "which doctors there are and when they are available",
    "medical": "asks for medical advice, about a symptom or medicine, or what a test result means",
}
RECORD_TOPICS = {name for name, _ in RECORD} | {"bill", "plan"}


def enabled() -> bool:
    return os.environ.get("ASKNONE_DEMO", "").lower() in ("1", "true", "yes")


def _text(lang: str, pair) -> str:
    return pair[1] if lang == "Hindi" else pair[0]


def _first(table, t):
    return next((name for name, pat in table if re.search(pat, t)), None)


_TALK_LEAD = r"(?:(?:ok|okay|no|great|and|so|well|oh)[ ,]+)*"
_TALK_TAIL = r"(?:[ ,]+(?:today|doing|now|for now|for me|with|i need(?:ed)?|then|thanks|thank you|asknone))*[\s.!?👍🙏😊]*"


def small_talk(text: str):
    """The small-talk topic when that is ALL the message says, else None ("take care of my mother" is not a goodbye)."""
    if nlu.is_thanks(text):
        return "thanks"
    t = nlu.normalize(text)
    return next((name for name, pat in SMALLTALK if name != "thanks" and re.fullmatch(f"{_TALK_LEAD}(?:{pat}){_TALK_TAIL}", t)), None)


def _smalltalk(turn, key):
    return "SMALLTALK", _text(turn.lang, SMALLTALK_TEXT[key])


def _info(turn, topic):
    text = _text(turn.lang, HOSPITAL[topic])
    return "HOSPITAL_INFO", brief.info(text, turn.t) if self_service.on_request() else text


def _doctor_days(doctor_id: str, now) -> str:
    opd = scheduling.OPD_DAYS.get(doctor_id)
    if not opd:       # these doctors have one changing day off, so name the actual days in the coming week
        return "on " + ", ".join(f"{d:%a %d %b}" for d in scheduling.window(now) if scheduling.day_slots(doctor_id, d))
    return ", ".join(DAYS[d] + {"all": "", "am": " morning", "pm": " afternoon"}[s] for d, s in sorted(opd.items()))


_HINDI_NAMES = {"राव": "rao", "अय्यर": "iyer", "शाह": "shah", "मेनन": "menon", "बोस": "bose", "कुलकर्णी": "kulkarni", "खान": "khan", "नायर": "nair", "देसाई": "desai",
                "वर्मा": "verma", "जोशी": "joshi", "रेड्डी": "reddy", "पिल्लई": "pillai", "नारायण": "narayan", "भट": "bhat"}


def _named_doctors(t: str) -> list:
    if re.search("डॉ", t):
        t += "".join(f" {en}" for hi, en in _HINDI_NAMES.items() if re.search(rf"(^|\s){hi}(\s|$)", t))
    return [d for d in scheduling.DOCTORS if any(len(part) > 2 and re.search(rf"\b{part}\b", t) for part in d[1].lower().replace("dr. ", "").replace(" (demo)", "").split())]


def _doctors_brief(turn, docs) -> str:
    """One doctor and their next free time, offered for booking; or which departments there are."""
    if not docs:
        if re.search(r"\b(which|what|list|all) (doctors?|departments?|specialists?)", turn.t):
            return say(turn.lang, "doctors_list", name=", ".join(scheduling.SPECIALTIES))
        return say(turn.lang, "doctors_which")
    ids = {d[0] for d in docs}
    slot = min((s for s in turn.store.find_free_slots(docs[0][2], turn.now) if s["doctor_id"] in ids), key=lambda s: s["start_at"], default=None)
    turn.ctx_updates["specialty"] = docs[0][2]
    if slot is None:
        return say(turn.lang, "see_department", dept=docs[0][2])
    if turn.verified and not turn.awaits_check:
        turn.ctx_updates.update(offered_slot=slot["id"], offered_alts=[], offered_type="opd", topic="booking")
    else:
        turn.ctx_updates["booking_offer"] = True
        if turn.awaits_check:                # "not then" and "yes" are answered about this time, and it is kept through the identity check
            turn.ctx_updates["shown_slot"] = {"id": slot["id"], "rules": None, "ask": "अपॉइंटमेंट बुक करें" if turn.lang == "Hindi" else "book an appointment"}
    opd = scheduling.OPD_DAYS.get(slot["doctor_id"])
    days = f" ({brief.days(opd)})" if opd else ""
    return say(turn.lang, "doctors_free", doctor=slot["doctor"].replace(" (demo)", ""), dept=slot["specialty"], when=scheduling.fmt_when(slot), days=days)


def _doctors(turn):
    dept = turn.slots.get("specialty") or _doctor_department(turn.t)
    docs = _named_doctors(turn.t) or [d for d in scheduling.DOCTORS if d[2] == dept]
    if self_service.on_request():
        return "DOCTOR_SCHEDULE", _doctors_brief(turn, docs)
    if not docs:
        names = ", ".join(scheduling.SPECIALTIES)
        return "DOCTOR_SCHEDULE", f"{_text(turn.lang, HOSPITAL['hours'])}\n\nWe have doctors in {names}. Tell me the department and I'll give you the doctor's days and next free time."
    free = turn.store.find_free_slots(docs[0][2], turn.now)
    lines = []
    for did, name, spec in docs[:3]:
        nxt = next((s for s in sorted(free, key=lambda s: s["start_at"]) if s["doctor_id"] == did), None)
        hindi = turn.lang == "Hindi"
        line = f"{name.replace(' (demo)', '')} ({spec})" + (f": {_doctor_days(did, turn.now)}।" if hindi else f" sees patients {_doctor_days(did, turn.now)}.")
        if nxt:
            line += f" अगला खाली समय: {scheduling.fmt_when(nxt)}।" if hindi else f" Next free time: {scheduling.fmt_when(nxt)}."
        lines.append(line)
    turn.ctx_updates["specialty"] = docs[0][2]
    return "DOCTOR_SCHEDULE", "\n\n".join(lines) + ("\n\nकहें तो मैं समय बुक कर सकता हूँ।" if turn.lang == "Hindi" else "\n\nTo book, just say \"book an appointment\".")


def _my_appointment(turn):
    p = turn.patient
    if ports.domain_status(p, "visit") != ports.AVAILABLE:
        return None              # never answer a visit question from a domain this hospital cannot provide (core states and routes)
    bookings = turn.store.patient_bookings(p["id"], turn.now)
    if self_service.on_request() and len(bookings) == 1:
        b = bookings[0]
        return "APPOINTMENT_STATUS", say(turn.lang, "my_booked", doctor=b["doctor"].replace(" (demo)", ""), specialty=b["specialty"], when=scheduling.fmt_when(b))
    if bookings:
        lines = "\n".join(f"- {b['doctor'].replace(' (demo)', '')} ({b['specialty']}), {scheduling.fmt_when(b)}" for b in bookings)
        return "APPOINTMENT_STATUS", f"Your upcoming appointments:\n{lines}"
    status = (p.get("appointment_status") or "no visit recorded").replace(" (demo record)", "")
    when = p.get("visit_date")
    if when and when.split(",")[0] not in status:
        status += f" ({when})"
    if self_service.on_request():
        turn.ctx_updates["booking_offer"] = True
        if not p.get("appointment_status"):
            return "APPOINTMENT_STATUS", say(turn.lang, "my_none")
        return "APPOINTMENT_STATUS", say(turn.lang, "my_visit", status=status, specialty=p["specialty"])
    return "APPOINTMENT_STATUS", (f"Your current visit: {status}, {p['specialty']}. "
                                  "You have no other appointment booked. Say \"book an appointment\" if you'd like one.")


def _bill(turn):
    p, lang, f = turn.patient, turn.lang, turn.patient["facts"]
    if ports.domain_status(p, "billing") != ports.AVAILABLE:
        return None              # never fill a domain this hospital cannot provide with invented figures: the core states and routes it
    mock = PATIENT.get(p["id"], {})
    estimate = p.get("estimate_inr") if p.get("estimate_inr") is not None else mock.get("estimate")
    bill = p.get("running_bill_inr") if p.get("running_bill_inr") is not None else mock.get("bill")
    if estimate is None:
        return None
    parts = [f"**Estimate:** {tariff.money(estimate)}", f"**Bill so far:** {tariff.money(bill or 0)}"]
    if f.get("deposit_inr") is not None:
        parts.append(f"**Deposit:** {tariff.money(f['deposit_inr'])}")
    elif re.search(r"deposit|जमा", turn.t):
        parts.append("No deposit has been taken from you.")
    if re.search(r"\bwhy\b|differen|higher|more than|extra|break.?up|itemi[sz]|explain|wrong|क्यों|ज़्यादा|ज्यादा|kyu|zyada|jyada", turn.t) and mock.get("why"):
        parts.append(mock["why"])
    elif mock.get("estimate_note"):
        parts.append(mock["estimate_note"])
    if f.get("package_inclusions"):
        parts.append("**Includes:** " + "; ".join(f["package_inclusions"]))
    if f.get("package_exclusions"):
        parts.append("**Not included:** " + "; ".join(f["package_exclusions"]))
    parts.append("The billing counter on Level 1 (Ext. 2104) can give you an itemised copy.")
    return "BILLING_INFORMATION", "\n\n".join(parts)


def _insurance(turn):
    if ports.domain_status(turn.patient, "insurance") != ports.AVAILABLE:
        return None              # see _bill
    p, mock = turn.patient, PATIENT.get(turn.patient["id"], {})
    status = mock.get("insurance") or f"{p.get('insurance_status')}. {p.get('insurance_detail') or ''}".strip()
    parts = [f"**Insurance:** {status}"]
    missing = p["facts"].get("insurance_missing_docs")
    if missing:
        parts.append("**Still needed:** " + ", ".join(missing))
    if re.search(r"cover|exclu|room.?rent|pay for|include|कवर|शामिल", turn.t) and mock.get("coverage"):
        parts.append(mock["coverage"])
    elif re.search(r"document|paper|need|दस्तावेज|kagaz", turn.t) and not missing:
        parts.append("No documents are pending from you right now.")
    parts.append("The insurance desk on Level 1 (Ext. 2106) handles any change to the claim.")
    return "INSURANCE_STATUS", "\n\n".join(parts)


def _topic(turn, topic: str, verified: bool, intent: str):
    """Answer a named topic from mock data (None if there is nothing for it). Record topics need a verified requester."""
    if topic in HOSPITAL:
        return _info(turn, topic)
    if topic == "doctors":
        return _doctors(turn)
    if topic == "unsure":
        return "DOCTOR_SCHEDULE", "If you're not sure which doctor you need, start with General Medicine and they'll refer you. Say \"book General Medicine\" and I'll find a time."
    if topic in RECORD_TOPICS:
        if not verified:
            return turn.ask_identity(intent)
        if topic == "bill":
            return _bill(turn)
        if topic == "plan":
            approved = turn.store.get_approved_content(turn.patient["id"], "plan_summary")
            return "PLAN_SUMMARY", approved["body"] if approved else "Your treating doctor goes through the plan with you at your next visit or ward round, and you can ask for a written copy then."
        return _record(turn, topic)
    return None


def _record(turn, topic):
    p, mock = turn.patient, PATIENT.get(turn.patient["id"], {})
    if topic == "appointment":
        return _my_appointment(turn)
    if topic == "insurance":
        return _insurance(turn)
    if topic == "discharge" and re.search(r"instruction|diet|wound|medicine|care at home|निर्देश|दवा", turn.t):
        ap = turn.store.get_approved_content(p["id"], "discharge_instructions")
        body = ap["body"] if ap else "Follow the medicines, diet and wound care exactly as written on your signed discharge summary. The nurse goes through it with you before you leave."
        return "DISCHARGE_INSTRUCTIONS", body
    # Invented per-patient mock text must never stand in for a data domain this hospital cannot provide (ADR-008/011).
    domain = {"waiting": "visit", "report": "diagnostics", "admission": "inpatient", "discharge": "discharge"}.get(topic)
    if domain and ports.domain_status(p, domain) != ports.AVAILABLE:
        return None
    status = {"followup": "FOLLOWUP_INFORMATION", "discharge": "DISCHARGE_STATUS", "report": "DIAGNOSTICS_UPDATE", "update": "FAMILY_UPDATE",
              "waiting": "WAITING_UPDATE", "admission": "ADMISSION_INFO"}[topic]
    key = {"waiting": "queue"}.get(topic, topic)
    if key not in mock:
        return None
    text = mock[key]
    if topic == "admission" and re.search(r"deposit|advance|money|pay|जमा|एडवांस|paise", turn.t):
        text += " For a new admission, the deposit is usually ₹25,000 to ₹100,000 depending on the room and procedure, paid at the admission desk on Level 1."
    if topic == "followup" and re.search(r"call|phone|फोन|कॉल", turn.t):
        text += " A care navigator also calls you the day after discharge."
    return status, text


def _doctor_department(t: str):
    """Department from a doctor word ("dermatologist") or a doctor's name ("dr sneha iyer")."""
    for word, dept in DOCTOR_WORDS.items():
        if word in t:
            return dept
    named = _named_doctors(t)
    return named[0][2] if named else None


def prepare(turn, intent: str, slots: dict):
    """Fix up the intent for phrasings the base rules miss, before they route it: greetings, price questions and visit requests."""
    t = turn.t
    if intent in KEEP:
        return intent, slots
    if re.search(GREETING_ONLY, t):
        return "greeting", slots
    dept = slots.get("specialty") or _doctor_department(t)
    if re.search(PRICE_WORDS, t) and tariff.lookup(t, dept):
        return "cost", ({**slots, "specialty": dept} if dept else slots)
    if re.search(WANTS_VISIT, t) and not re.search(f"{MY_APPT}|{WAIT_QUESTION}", t) and not _first(GENERAL_FIRST, t):
        return "appointment", ({**slots, "specialty": dept} if dept else slots)
    return intent, slots


def hospital_info(t: str):
    """Mock hospital information for a message from someone with no patient record (the front-door chat), or None."""
    topic = _first(GENERAL_FIRST, t) or _first(GENERAL_LAST, t)
    if topic not in HOSPITAL:
        return None
    text = HOSPITAL[topic][1 if re.search(r"[\u0900-\u097f]", t) else 0]
    return brief.info(text, t) if self_service.on_request() else text


def all_hospital_facts() -> list:
    return [english for english, _hindi in HOSPITAL.values()]


def facts_on(hospital) -> bool:
    """May the invented hospital-wide facts be used? In demo mode, or with self-service on, and then only for a hospital marked as a demo."""
    return enabled() or (self_service.on_request() and hospital.approval.get("status") == "demo")


def hospital_answer(turn, intent: str):
    """Self-service (ADR-022): hospital-wide questions only (visiting, food, parking, pharmacy, doctors' days). Never a patient's record: this
    module's invented patient details do not belong to the hosted demo's patients."""
    t = turn.t
    if enabled() or not facts_on(turn.store.hospital) or intent in KEEP or intent in ("status_check", "history", "memory_note") \
            or (intent == "appointment" and re.search(f"{WANTS_VISIT}|{MY_APPT}", t)) \
            or re.search(STAFF_ONLY, t) or re.search(NEEDS_PERSON, t):
        return None
    if re.search(GREETING_ONLY, t):
        return None
    topic = _first(GENERAL_FIRST, t)
    if intent == "insurance" and topic != "insurers":
        return None
    if topic is None and not (_first(RECORD, t) or re.search(BILL, t) or re.search(PRICE_WORDS, t)):
        topic = _first(GENERAL_LAST, t) or {k: v for k, v in BY_INTENT.items() if v not in RECORD_TOPICS}.get(intent)
    if topic == "doctors":
        return None if intent == "doctor_availability" and _named_doctors(t) and turn.slots.get("date_phrase") else _doctors(turn)
    if topic == "insurers":
        return "INSURANCE_STATUS", _text(turn.lang, HOSPITAL["insurers"])
    return _info(turn, topic) if topic in HOSPITAL else None


def answer(turn, intent: str, verified: bool):
    t = turn.t
    kind = r"(a |an )?(real )?(bot|robot|human|person|machine|ai)"
    if re.search(rf"^(are|r) (you|u) {kind}( or {kind})?\b[\s?.!]*$", t):
        return _smalltalk(turn, "who")
    # "will someone call me after discharge" is a question about follow-up, not a request for a person now
    after_discharge = intent == "human" and re.search(r"\b(will|would|does|do) (someone|anyone|somebody|you|they)\b.{0,20}\b(call|contact).{0,30}after (the |my )?discharge", t)
    if (intent in KEEP and not after_discharge) or re.search(STAFF_ONLY, t) or re.search(NEEDS_PERSON, t):
        return None
    booking = bool(re.search(WANTS_VISIT, t)) and not re.search(f"{MY_APPT}|{WAIT_QUESTION}", t)
    asks_price = bool(re.search(PRICE_WORDS, t))
    priced = tariff.lookup(t, turn.slots.get("specialty")) if asks_price or intent == "cost" else None
    if turn.ctx.get("offered_slot") and asks_price and not re.search(tariff.OWN_BILL, t) and not priced:
        return None                                  # "how much is it?" about the slot just offered: the price list answers

    topic = _first(GENERAL_FIRST, t)
    if topic == "documents" and re.search(r"insur|\btpa\b|\bclaim\b|बीमा|इंश्योरेंस|bima", t):
        topic = None                                 # "what documents does the insurer need" is about their claim
    if topic == "insurers":
        return "INSURANCE_STATUS", _text(turn.lang, HOSPITAL["insurers"])
    if topic:
        return _info(turn, topic)

    # The patient's own record. A price question about a test ("how much is an MRI") is not a question about their report.
    record = _first(RECORD, t)
    if record == "appointment" and booking:
        record = None
    if booking and record != "followup":
        return None                                  # booking, moving and cancelling stay with the scheduling rules
    bill = bool(re.search(BILL, t)) and not (priced and priced["items"])
    new_admission = bool(re.search(r"(before|for) (the )?admission|admission (ke|के)|advance|एडवांस|एडमिशन", t))
    asks_money = bool(re.search(r"estimate|अनुमान", t))                    # "check my estimate before discharge" is about money
    if bill and (record in (None, "update", "waiting") or (record == "admission" and not new_admission) or (record == "discharge" and asks_money)):
        record = "bill"
    if record and not (priced and record in ("report", "admission", "followup")):
        got = _topic(turn, record, verified, intent)
        if got:
            return got
    if booking or priced:
        return None                                  # the price list answers it

    topic = _first(GENERAL_LAST, t)
    if topic == "doctors" and not asks_price:
        return _doctors(turn)
    if topic and topic != "doctors":
        return _info(turn, topic)

    if len(t.split()) <= 9:
        talk = _first(SMALLTALK, t)
        if talk:
            return _smalltalk(turn, talk)
    if intent in BY_INTENT and not priced:
        return _topic(turn, BY_INTENT[intent], verified, intent)
    if intent == "general_coordination":
        guess = llm_router.pick_topic(turn.t, TOPIC_HELP)       # None unless the model is on and it is sure
        if guess:
            turn.store.audit(turn.patient["id"], turn.conv_id, None, "system", "routing.llm_topic", {"topic": guess})
            if guess == "medical":
                turn.open("clinical_question", intent)
                return "CLINICAL_ESCALATION", say(turn.lang, "clinical" if nlu.asks_advice(turn.text) else "clinical_note", ack=turn.last_ack)
            return _topic(turn, guess, verified, intent)
    return None
