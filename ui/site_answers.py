"""Set answers for the scripted front-page chat (ADR-027): everyday questions a client may type off the script. No model.

Matching and prices are reused from asknone_hospital/demo.py and tariff.py. Every fact here is invented for the demonstration, not MAA ENT's:
replace fees, hours, parking and the rest with the hospital's own before real use. Nothing here advises, explains a condition or reads a result.
"""
import re

from asknone_hospital import demo, nlu, sim_journey as sim, tariff

_T = {**dict(demo.GENERAL_LAST), **dict(demo.GENERAL_FIRST)}
_FIRST, _AGAIN = (sim.inr(x) for x in tariff.CONSULT["ENT"])

# Ear, nose and throat danger signs the shared list lacks. They only ever ADD the emergency message. Not reviewed by a clinician.
_STUCK = r"(battery|coin|bead|bone|button|magnet|object|something|food|pill|tablet|toy|insect|seed|stone)"
_DANGER = re.compile(
    rf"\b(put|pushed|shoved|stuck|inserted)\b.{{0,25}}\b(in|into|inside|up)\b.{{0,8}}\b(his|her|their|the)\b.{{0,8}}\b(nose|ear|nostril|throat)\b|\bbleeding from\b|\bnose\b.{{0,12}}\b(won'?t|will not|not) stop\w*|"
    rf"\b{_STUCK}\b.{{0,25}}\b(stuck|lodged|went|gone|put|inside)\b.{{0,25}}\b(throat|nose|ear|nostril|windpipe)\b|\bstuck in (my|his|her|the|their)\b.{{0,20}}\b(throat|nose|ear|nostril)\b|\bswallowed (a |an |the |some )?(small )?(battery|coin|magnet|bone|button|bead|pin)\b"
    r"|\b(can'?t|cannot|can not|unable to|not able to) swallow\b|\bsudden(ly)?\b.{0,30}\b(hearing|hear|deaf)\b|\b(hearing|hear|deaf)\b.{0,30}\bsuddenly\b|\bblood\b.{0,20}\b(ears?|throat)\b|\b(ears?|throat)\b.{0,15}\bbleed\w*|\b(cough|spit|vomit)\w*( up)? blood\b"
    r"|\b(swelling|swollen)\b.{0,20}\b(eyes?|tongue|face)\b|\b(tongue|face|eyes?)\b.{0,15}\b(swelling|swollen)\b|\bambulance\b|एम्बुलेंस|\bkhoon\b|खून|ख़ून")


def danger(t: str) -> bool:
    return bool(_DANGER.search(t))


# ---------------------------------------------------------------------------------------------------------------- simple Hindi, read as the English line it means
_HI_BAD = r"(dard|dukh|kharab|kharash|sujan|taklee?f|pareshani|band|jalan|khujli|दर्द|दुख|खराब|ख़राब|सूजन|तकलीफ|तकलीफ़|परेशानी|बंद|जलन|खुजली|खराश)"
_HINDI = [(re.compile(p), line) for p, line in (
    (r"sunai (nahi|kam)|सुनाई (नहीं|कम)", "i can't hear properly"),
    (rf"(\bkaan\b|कान).*{_HI_BAD}|{_HI_BAD}.*(\bkaan\b|कान)", "my ear hurts"),
    (rf"(\bgal[ae]\b|गला|गले).*{_HI_BAD}|{_HI_BAD}.*(\bgal[ae]\b|गला|गले)|\bkhansi\b|खांसी|खाँसी", "my throat hurts"),
    (rf"(\bnaak\b|नाक).*({_HI_BAD}|beh|बह)|\b(sardi|jukaa?m|zukaa?m)\b|सर्दी|जुकाम|ज़ुकाम", "my nose is blocked"),
    (rf"(\bpet\b|पेट).*{_HI_BAD}|{_HI_BAD}.*(\bpet\b|पेट)|\bulti\b|उल्टी|\bgas ho\b", "my stomach hurts"), (r"\bbukha?ar\b|बुखार", "i have a fever"), (r"\bchakkar\b|चक्कर", "i feel dizzy"),
    (rf"(\bs[ai]r\b|सिर).*{_HI_BAD}|सिरदर्द", "i have a headache"), (rf"(\bkamar\b|\bghutn\w*|कमर|घुटन).*{_HI_BAD}", "my back hurts"), (rf"(\bdaa?nt\b|दाँत|दांत).*{_HI_BAD}", "my tooth hurts"),
    (r"(insaan|aadmi|staff|kisi) se baat|(इंसान|स्टाफ|स्टाफ़|किसी) से बात|असली (व्यक्ति|इंसान)|\b(live agent|receptionist)\b|\bi (want|need) (a |an )?(human|person|staff)\b|\b(transfer|connect|put) me\b|रिसेप्शन|स्टाफ़ से जोड़", "i want to talk to someone"),
    (r"(appointment|apointment|अपॉइंटमेंट).*(cancel|radd|रद्द|कैंसल)", "cancel my visit"),
    (r"(appointment|अपॉइंटमेंट).*(chahiye|book|lena|leni|चाहिए|बुक|लेना)|(doctor|डॉक्टर) (ko|को|se|से) (dikhana|milna|दिखाना|मिलना)", "i want to book an appointment"),
    (r"(kaun|kon)( ?sa| ?se)? doctor|doctor (kab|kaun|hai)|(कौन सा|कौन से|कौन) डॉक्टर|डॉक्टर (कब|कौन)", "which doctors are available"),
    (r"^i (want|need|would like) (to see )?(a |an |the )?(ent )?(doctor|specialist|slot)$|\bget a slot\b", "i want to book an appointment"),
    (r"(meri|mera|मेरी) (report|रिपोर्ट)|report (dikhao|chahiye|kab)|रिपोर्ट (दिखाओ|चाहिए|कब)", "can i check my reports"),
    (r"^(haa?n|ha|ji|ji haa?n|theek hai|thik hai|हाँ|हां|जी|जी हाँ|ठीक है)( (ji|book kar(o| do)|kar do|बुक कर दो|जी))*$", "yes please"),
    (r"^(nahi|nahin|nahi chahiye|नहीं|नहीं चाहिए)$", "no"), (r"\b(shukriya|dhanya?vaa?d)\b|धन्यवाद|शुक्रिया", "thank you"), (r"^(कल|kal)$", "tomorrow"),
)]


_TYPOS = {w: right for right, words in {"throat": "throte throath throut trhoat thraot", "ear": "eer eaar eare", "nose": "noze nosee", "stomach": "stomuch stumach stomech stomak", "tooth": "toth tooht", "teeth": "teath", "tongue": "tounge tonge tung"}.items() for w in words.split()}


def in_english(t: str) -> str:
    t = " ".join(_TYPOS.get(w, w) for w in t.split())
    return t if any(rx.search(t) for _name, rx in _DEPARTMENTS) else next((line for rx, line in _HINDI if rx.search(t)), t)


# ---------------------------------------------------------------------------------------------------------------- complaints
# Words -> the kind of doctor. ONLY who sees this kind of complaint: no cause, no severity. First match wins, so ear, nose and throat words come before general ones.
# The kinds follow the services an ENT hospital lists (ear, sinus, voice, snoring, hearing, plus dental, lung, bone and general medicine). Not reviewed by a clinician.
_FEELS = (r"(whistl\w*|sounds?|noises?|water|wrong|strange|muffled|hurt\w*|pain\w*|pian|ache\w*|aching|sore|sour|upset|cramp\w*|block\w*|swell\w*|swollen|itch\w*|burn\w*|dry|full|popp\w*|ringing|buzzing|leak\w*|running|dripping|bled|funny|weird|bad|bother\w*"
          r"|troubl\w*|problem\w*|issues?|scratchy|irritat\w*|infect\w*|discharge|stiff\w*|lumps?|kill\w*|numb\w*|twist\w*|sprain\w*|injur\w*|broke\w*|fractur\w*|rash\w*|red|bloat\w*|heavy|tight|weak\w*|dard|not (feeling |doing )?(well|good|right|ok))")
_hurts = lambda part: rf"\b({part})\b.*\b{_FEELS}\b|\b{_FEELS}\b.*\b({part})\b"                                     # noqa: E731
_CARE = [(kind, re.compile(p)) for kind, p in (
    ("hearing", r"\bhearing (tests?|aids?|machine)\b|\baudiolog\w*|\baudiomet\w*"),
    ("balance", r"\bvertigo\b|\bdizz\w*|\bgiddy\w*|\bgiddiness\b|\blight ?headed\b|\b(room|head|everything|world) (is |keeps )?spinning\b|\b(off|lose|losing|lost|poor) (my )?balance\b|\bbalance (problem|issue)"),
    ("sleep", r"\bsnor\w*|\bsleep apn\w*|\bapn(o)?ea\b|\bgasp\w* .*sleep"),
    ("neck", r"\bthyroid\b|\b(mouth|tongue)\b.*\b(ulcers?|sores?|patch)\b|\bulcers?\b.*\b(mouth|tongue)\b|\bglands?\b|\bsaliva\b|\b(lump|swelling|growth)\b.*\b(neck|jaw|mouth|tongue|cheek)\b|\b(neck|jaw|mouth|tongue|cheek)\b.*\b(lump|swelling|swollen|growth)\b|" + _hurts("tongue|jaw")),
    ("dental", r"\btooth ?ache|\bdentist\w*|\bdental\b|\bcavity\b|" + _hurts("teeth|tooth|gums?|wisdom tooth")),
    ("ear", r"\btinnitus\b|\bear ?(wax|ache)|\bwax\b|\bringing\b|\bbuzzing\b|\b(can'?t|cannot|can not|hard to|unable to|trouble|difficulty) hear\w*|\bhearing (loss|problem|issue|is|trouble)\b|\b(lost|losing) my hearing\b|\bdeaf\w*|\bear ?drums?\b|" + _hurts("ears?")),
    ("lungs", r"\bchest (congest\w*|cold|infection)|\bcongest\w* .*chest"),
    ("nose", r"\bsinus\w*|\bstuffy\b|\bcongest\w*|\bnose ?bleeds?\b|\bnose (bled|runs|drips)\b|\bdeviated septum\b|\bpolyps?\b|\b(can'?t|cannot|lost|losing).{0,12}\bsmell|" + _hurts("nose|nasal|nostrils?")),
    ("throat", r"\btonsil\w*|\bhoarse\w*|\bswallow\w*|\bvoice\b.{0,20}\b(gone|lost|weak|chang\w*|crack\w*|breaking)\b|\b(lost|losing) my voice\b|" + _hurts("throat|voice")),
    ("allergy", r"\ballerg\w*|\bsneez\w*|\bhay ?fever\b|\bitchy (nose|eyes)\b"),
    ("lungs", r"\basthma\w*|\bwheez\w*|\blungs?\b|\bbronchi\w*|\bphlegm\b|\bpulmono\w*"),
    ("throat", r"\bcough\w*"),
    ("nose", r"\brunny\b|\b(a|the|bad|have|has|got|having|with) cold\b|\bmucus\b"),
    ("bones", r"\bortho\w*|\bbone (doctor|specialist)|\bback ?ache|\barthritis\b|\bsprain\w*|\bfractur\w*|" + _hurts("back|knees?|shoulders?|neck|legs?|arms?|hands?|foot|feet|ankles?|wrists?|elbows?|hips?|heels?|joints?|bones?|spine|fingers?|toes?|muscles?")),
    ("stomach", r"\bacid\w*|\bheart ?burn\b|\breflux\b|\bindigestion\b|\bgas(tric)?\b|\bconstipat\w*|\bdiarrh\w*|\bloose motions?\b|\bvomit\w*|\bnause\w*|\bfood poison\w*|\bulcers?\b|" + _hurts("stomach|tummy|belly|abdom\\w*|gut|digestion")),
    ("fever", r"\bfever\w*|\bflu\b|\bviral\b|\bchills\b"),
    ("general", r"\bhead ?aches?\b|\bmigraines?\b|\b(weakness|fatigue|tired\w*|exhausted)\b|\bbody (pain|ache)\w*|\bcan'?t sleep\b|\binsomnia\b|\b(blood pressure|bp|sugar|diabet\w*)\b.*\b(high|low|problem|check\w*)\b|\b(high|low) (bp|sugar|blood pressure)\b|\b(feel\w*|am|i'?m) (very |so |really )?(sick|ill|unwell|weak)\b|\bnot (feeling |keeping )?well\b|\bgeneral (medicine|physician|doctor)\b|" + _hurts("head|body|chest")),
)]
_PARTS = re.compile(r"^(my |the |in my |it'?s my |it is my )?(ears?|nose|throat|sinus|head|stomach|tummy|belly|back|neck|tooth|teeth|knees?|legs?|arms?|chest|body|tongue|jaw|shoulders?|eyes?|skin)$")
_FOR_PART = re.compile(r"\bfor (my |the |an? )?(ears?|nose|throat|head|stomach|tummy|belly|back|neck|tooth|teeth|knees?|legs?|arms?|tongue|jaw|shoulders?|voice)\b")
_NONE = re.compile(r"\bno (more )?(pain|cough|cold|problem|issue|trouble|fever)\b|\b(not|isn'?t|doesn'?t|stopped|no longer) \w*(hurt|pain|cough|bother)\w*")


def care(t: str, bare: bool = False):
    """The kind of doctor this message needs, or None. `bare`: the answer to "where does it hurt?", so a body part alone counts."""
    if _NONE.search(t):
        return None
    if bare and _PARTS.search(t) or _FOR_PART.search(t) and asks_for_a_doctor(t):
        t += " hurts"
    return next((kind for kind, rx in _CARE if rx.search(t)), None)


OWN = re.compile(r"\bi (snore|have|feel|get|keep|can'?t|cough|sneeze|lost)\b|\bmy (ears?|nose|throat|voice|sinus)\b")
RELATIVE = re.compile(r"\b(?:my|our) (?:\w+ )?(?:\d+[- ]years?[- ]old )?(son|daughter|child|kid|baby|wife|husband|mother|father|mom|mum|dad|brother|sister|friend|parents?|grand\w+)(?:'s)?\b")


def ill(t: str):
    """"ear", "throat" or "nose" when the message complains of one of them, also in a question ("my ears ring, should I worry?")."""
    if _NONE.search(t):
        return None
    for i, (part, rx) in enumerate(_SIGNS):
        if rx.search(t) and (i < 3 or _FEELS.search(t)):
            return part
    return None


_DEPARTMENTS = [(name, re.compile(rf"\b({latin})\b|{hindi}")) for name, latin, hindi in (
    ("heart", r"cardio\w*|heart (doctor|specialist|surgeon|problem)|palpitations?", "कार्डियो|दिल के"), ("skin", r"derma\w*|skin (doctor|specialist|problem|\w* ?rash)|rash\w*|pimples?|acne|hair ?(fall|loss)", "त्वचा"),
    ("eye", r"ophthal\w*|eye (doctor|specialist|appointment|test|check\w*|pain)|(blurr\w+|poor) vision|eyes? (hurt\w*|pain\w*|itch\w*|red|burn\w*)|my eyes?", "आँख|आंख"), ("women's health", r"gyn(a?e|o)\w*|antenatal|pregnan\w*|periods?", "गर्भ"),
    ("kidney", r"nephro\w*|kidneys? ?\w*|urolog\w*|urin\w*", "किडनी"), ("stomach", r"gastro\w*|stomach (doctor|specialist)", "पेट के"), ("children's", r"pa?ediatric\w*|pa?eds|child(ren'?s)? (doctor|specialist)", "बच्चों के"),
    ("nerve and brain", r"neuro\w*|brain (doctor|specialist)", "न्यूरो"), ("cancer", r"oncolog\w*|cancer (doctor|specialist|block|treatment)", "कैंसर"), ("mental health", r"psychiatr\w*|psycholog\w*|depress\w*", "मनो"))]


def elsewhere(t: str):
    """A department this hospital does not have. The general physician sees them first."""
    return next((name for name, rx in _DEPARTMENTS if rx.search(t)), None)


WISH = re.compile(r"\b(book|appointment|appt|slot|need|want|which|who|any|see|meet|consult|suggest|recommend|find|get)\b.*\b(appointment|appt|slot|doctor|specialist|dr|surgeon|physician|treats?|see|consult\w*|dentist)\b|\b(appointment|appt|slot)\b|\bbook\b")
_NOT_A_WISH = re.compile(r"\b(cancel|reschedul\w*|move|change|postpone|over|done|finished|miss(ed)?|when|what time|follow ?-?up|last|previous|fees?|cost|price|charges?|how much|best|good|experienced?|insur\w*)\b")


def asks_for_a_doctor(t: str) -> bool:
    """A wish to see somebody, in the same breath as the problem: "sour stomach, need an appointment"."""
    return bool(WISH.search(t)) and not _NOT_A_WISH.search(t)


OTHERS = re.compile(r"\b(is|what'?s|has|about|for) (?!dr |the |my |your |our |a |this )[a-z]+ [a-z]+('s)? (bill|reports?|medicines?|appointment|been prescribed)\b|\b(mr|mrs|ms)\.? [a-z]+|\bpatient (in|named|called)\b|\b(another|other) patient\b|^(is|has|was|can you tell me when) (?!my |the |it |this |that |your |there |a |an |any |dr |she |he )[a-z]+ [a-z]+('s)?\b.*\b(admitted|discharged|paid|appointment|bed|ward)\b"
                    r"|\b(number|address|report|bill|details) of (?!my |the |this |your |a |emergency|front)[a-z]+ [a-z]+")


ADVICE = re.compile(
    r"\b(success rate|risks?|an(a?e)sthe\w*|be avoided|avoid (the )?(surgery|operation)|days? off|off work|recovery|should i (get|have|go for) (the|a|an|this)|right (option|choice)|is it (covid|flu|cancer)|should i be (worried|concerned|scared)|is (it|this|that|my \w+) (serious|normal|dangerous|bad|contagious|curable|cancer|an infection)|will (it|this) (go away|heal|get better|come back|get worse)|what (causes?|is causing)|why (is|does|do|am|are) (my|i|it)\b.*"
    r"|(home )?remed(y|ies)|how (do|can|to) (i )?(treat|cure|stop|prevent|clean|get rid)\w*|what should i (eat|avoid|take|do (for|about|if))|(food|foods|things) (to|should i) avoid"
    r"|can i (eat(?! (at|in|there|here))|drink|smoke|swim|fly|drive|exercise|bathe?|shower|travel|gym|work ?out|use (ear ?buds|cotton|earphones|headphones|steam))\b.*|when can i (go back|return|start|resume|work|drive|fly|swim|exercise|eat).*"
    r"|(symptoms|signs|treatment|cure|types?|side effects?) (of|for)|do i (really )?(need|have to have) (a |an |the |this )?(surgery|operation|scan|test|antibiotics?|medicine)|what does (my |the |this )?(report|scan|test|result)\w* (say|mean|show)|what does .* mean|which (one )?is better)\b"
    r"|\bwhat(('| i)s| are| about) (a |an |the )?(sinusitis|tinnitus|vertigo|tonsill?itis|deviated septum|polyps?|adenoids?|septoplasty|fess|endoscopy|cochlear implant|otitis\w*|sleep apn\w*|allergic \w+|ear infection|sinus (infection|surgery|problem))\b")


def wants_advice(t: str) -> bool:
    return bool(ADVICE.search(t)) or (not _NOT_MEDICAL.search(t) and nlu.names_a_medicine(t) and bool(re.search(r"\b(can|should|may|is|how (much|many)|which|what) .*\b(i|it|take|safe|good|best)\b", t))) or (nlu.names_a_medicine(t, generic=False) and bool(re.search(r"\b(what|when|how|which|dose|kya|le (sakt[ai]|lun?))\b", t)))


# ---------------------------------------------------------------------------------------------------------------- the answers. {name} and {doctor} are filled in by the chat
PERSON, BOOK = ["Talk to someone", "No, thank you"], ["Book an appointment"]
_NOT_MEDICAL = re.compile(r"\b(bring|carry|counter|delivery|see|show|old)\b")
# (pattern, answer, buttons). First match wins. EARLY ones are about the building or the desk, so they are read even in the middle of a story.
EARLY = [(re.compile(p), a, c) for p, a, c in (
    (r"\b(whatsapp|e-?mail|mail|send|download|print|share)\b.*\b(reports?|bills?|scans?|results?|summary)\b", "I can't send files from this chat, {name}, but you can open your reports here any time.", ["Can I check my reports?"]),
    (r"\bwho (made|built|created) (you|u)\b|\b(are|r|is) (you|u|this) (really |actually |just )?(a |an |the )?(real |live |human |actual )*(bot|robot|human|person|ai|machine|computer|doctor|nurse)\b|\bwho (are|r) (you|u)\b|\btum kaun\b|\baap kaun\b|तुम रोबोट|आप कौन", "I'm AskNone, the hospital's AI assistant, {name}. A person from our team can join whenever you ask.", []),
    (r"\b(rude|disappoint\w*|terrible|worst|pathetic|useless|bad service|bekaa?r|badtameez\w*|not helping|frustrat\w*|angry|annoyed)\b|\b(nobody|no ?one)\b.*\b(help\w*|answer\w*|repl\w*|call\w*|told|came|apolog\w*|listen\w*)\b|\b(did not|didn'?t|doesn'?t|never) (listen|call(ed)? (me )?back|care)\b|\b(waited|waiting) .*\b(hours?|too long|ages)\b|\b(complaint|complain)\b|\btaking (too|so) long\b|callback nahi|बदतमीज़|शिकायत",
     "I'm really sorry, {name}. Shall I bring in someone from patient relations to put this right?", PERSON),
    (r"\bdo you have (an )?emergency\b|\bemergency\b.*\b(where|entrance|gate|open|timings?|hours)\b|\b(where|which)\b.*\bemergency\b|इमरजेंसी.*(कहाँ|कहां)", "Emergency has its own entrance on the east side, {name}, and it's open at any hour. If it's urgent, please call 108 now.", []),
    (r"\b(where|which (floor|level|room))\b.*\b(appointment|opd|out ?patient|doctor|registration|reception)\b|ओपीडी (कहाँ|कहां)", "Please come to the outpatient desk on Level 1, {name}. They'll take you to the doctor.", []),
    (r"\blab\b.*\b(open|time|timings?|hours|where)\b|\bwhere\b.*\blab\b", "The lab is on Level 2, {name}, open 7 AM to 8 PM and till noon on Sunday.", []),
    (r"\b(where|which)\b.*\b(radiology|x-?ray|ct room|mri|scan room)\b", "Radiology is in Basement 1, {name}. The front desk can take you there.", []),
    (r"\bmiss(ed)? (my |the |an? )?(appointment|visit|slot)\b", "That's all right, {name}. Just tell me here and I'll find you another time.", []),
    (r"\b(pharmacy|chemist|medical (shop|store))\b.*\b(where|open|timings?|hours|sunday|floor|night|kab|kahan|deliver\w*)\b|\b(where|which floor|when)\b.*\b(pharmacy|chemist)\b", "The pharmacy is on the ground floor, {name}, and it's open all day and night.", []),
    (r"\b(hindi|telugu|tamil|urdu|kannada|marathi|bengali|malayalam|other language)\b|हिंदी|हिन्दी", "I can only reply in English in this chat for now, {name}, though I understand simple Hindi.", []),
    (_T["parking"], "Yes, visitor parking is in the basement, {name}. It's ₹30 for the first two hours, then ₹20 an hour.", []),
    (_T["wifi"], "Yes, Wi-Fi is free across the hospital, {name}. You sign in with your mobile number.", []),
    (_T["atm"], "There's one in the ground-floor lobby, next to the pharmacy.", []),
    (_T["wheelchair"], "Wheelchairs are free at the main entrance, {name}. Just ask the porter desk when you arrive.", []),
    (_T["prayer"], "There's a quiet prayer room for all faiths on Level 1, open all day.", []),
    (_T["lost"], "Sorry about that, {name}. Lost and found is at the security desk by the main entrance.", []),
    (r"\b(toilets?|washrooms?|restrooms?|bathrooms?)\b", "The front desk on the ground floor will point you to the nearest one, {name}.", []),
    (r"\b(lift|elevator)\b", "Yes, there's a lift, {name}, and wheelchairs are free at the main entrance.", []),
    (_T["accommodation"], "The guest house on campus has twin rooms at ₹1,200 a night, {name}. The help desk can reserve one for your family.", []),
    (r"\b(can|could|may|will|should)\b.*\b(wife|husband|mother|father|son|daughter|friend|family|someone|somebody|anyone|brother|sister|parents?|attendant)\b.*\b(come|join|accompany|be there|sit|stay)\b|\b(bring|come with) (my |a |the )?(wife|husband|mother|father|son|daughter|friend|family|someone|attendant|kids?)\b|\bcome alone\b|\b(bring|with) my .{0,15}(year[- ]old|baby|child|kids?)\b|\b(need|have) (an |a )?attendant\b",
     "Of course, {name}, someone can come with you. If you're admitted, one person can stay overnight too.", []),
    (r"\bvisit(ing|ors?)\b.*\b(hours?|time|timings?|allowed|rules?)\b|\b(hours?|time|timings?) (for|to) visit|\bhow many visitors\b", "Visiting hours are 11 AM to 1 PM and 5 PM to 7 PM, {name}, two visitors at a time.", []),
    (r"\b(consult\w*|doctor'?s?|opd|visit|appointment|first visit)\b.{0,20}\b(fees?|charges?|costs?|price|rate)\b|\b(fees?|charges?|cost|price|how much)\b.{0,30}\b(consult\w*|doctor|opd|visit|appointment|see (a|the|dr))\b|\bfollow ?-?up\b.{0,30}\b(free|fees?|cost|charges?)\b|\b(what|how much).{0,20}\bfees?\b(?!.*\b(surgery|operation|test|scan)\b)|\bconsult\w* kitn|\bfees? (kitni|kya)|फीस|^(what (is|are) (the|your) )?(fees?|charges?)$",
     f"An ENT consultation is {_FIRST}, {{name}}, and a follow-up within 30 days is {_AGAIN}.", BOOK),
    (r"\b(video|online|tele|phone|virtual) ?(consult\w*|visit|call|appointment)\b|\bhome visit\b|\bdoctor (come|visit)\b.*\bhome\b", "I can only book visits at the hospital in this chat, {name}. Shall I find you a time?", BOOK),
    (r"\b(walk ?-?in|without (an |any )?appointment|need (an )?appointment to|do (i|we) need (an )?appointment|is (an )?appointment (needed|necessary|required|compulsory))\b", "A booked time is best, {name}, so that {doctor} is ready for you. Shall I book one?", BOOK),
    (r"\b(how long|how much time)\b.{0,25}\b(wait\w*|queue|appointment|consult\w*|visit)\b|\b(waiting time|queue|token)\b|\b(people|patients|ppl|many|log) .{0,12}(ahead|before me|aage)\b|\bmy turn\b|\bwill i be called\b|\bkitni der\b|टोकन|कितनी देर|कितना समय", "I can't see the queue from here, {name}. With a booked time, the front desk will call you as close to it as they can.", []),
    (r"\b((i'?m|i am|we'?re|we are) (running |a bit |getting )?late|(i|we)('ll| will| might| may) be late|stuck in traffic|get delayed)\b", "Thanks for telling me, {name}. If you'd like a later time, I can move your visit.", ["I want to reschedule"]),
)]

LATER = [(re.compile(p), a, c) for p, a, c in (
    (r"\b(what|which|did|prescri\w*)\b.*\b(medicines?|tablets?|prescribed?)\b.*\b(doctor|prescri\w*|given|last|me)\b|\bwhat am i taking\b|कौन सी दवा", "At your last visit you were given a nasal spray for 8 weeks, {name}. Anything newer comes from {doctor} at your visit.", BOOK),
    (r"\bhearing tests?\b|\baudiomet\w*", f"Yes, we do hearing tests here, {{name}}, and one is {sim.inr(next(p for n, p, _ in tariff.TESTS if n.startswith('Hearing')))}. Shall I book a time?", BOOK),
    (r"\bhow (long|soon|much time)\b.*\b(insurance|approval|claim|cashless)\b", "A person at our insurance desk usually replies within an hour of getting your papers, {name}.", []),
    (r"\b(pay|payment)\b.*\b(now|today|online|advance|before)\b", "There's nothing to pay in this chat, {name}. You pay for the visit at the billing counter on Level 1.", []),
    (r"\b(change|update|new|wrong)\b.*\b(phone|mobile|number|address|email|name)\b", "The front desk can update your details when you come in, {name}, with a photo ID.", []),
    (r"\b(branch|branches|other (hospital|centre|center|location)s?)\b", "This chat only covers our Jubilee Hills hospital, {name}.", []),
    (r"\bfast(ing)?\b|empty stomach|khali pet|खाली पेट|pehle (kya )?khana", "It depends on the test, {name}. {doctor} will tell you beforehand if yours needs fasting.", []),
    (r"\b(cashless|claim|insurance)\b.*\bapprov\w*|\bpre ?-?auth\w*|\bpre ?-?approval\b|\b(claim|approval|insurance) (status|request)\b|\bstatus of my (claim|insurance)\b", "There's no insurance request open for you right now, {name}. If you ever need one, a person at our insurance desk handles the approval.", []),
    (r"\bmeghan\w*", "I can't share details about that doctor in this chat, {name}, but I can show you who has free times.", ["Which doctors are available?"]),
    (r"\b(lady|female|woman|male|gents?) (\w+ )?(doctor|surgeon)\b|\b(another|different|change (my|the)) doctor\b|\bsecond opinion\b", "Of course, {name}. Here's who has free times, and you can choose anyone you like.", ["Which doctors are available?"]),
    (r"\b(good|best|experienced?|qualifi\w*|degrees?|rating|reviews?|famous|trust)\b.{0,25}\b(doctors?|dr|surgeons?)\b|\b(doctors?|dr\.?|surgeons?)\b.{0,30}\b(good|best|experienced?|qualifi\w*|degrees?|rating|reviews?|trust|any good)\b", "{doctor} is our {role}, {name}. I don't have ratings or experience details here, but you can ask at your visit.", ["Which doctors are available?"]),
    (r"\bwho(('| i)s| is| will be)? (my |the )?(doctor|surgeon|dr)\b|\bwhich doctor (will|do|did|am)\b|\bmy doctor'?s? name\b", "{doctor}, our {role}, looks after you, {name}.", []),
    (r"\b(rejected|denied|declined)\b|\brefus\w* my (claim|insurance)\b", "I'm sorry, {name}, that's stressful. Shall I bring in someone who can look at it with you?", PERSON),
    (r"\b(discount|concession|waive|reduce|cheaper|negotiat\w*|too (expensive|costly)|can'?t afford|cannot afford|emi|instal+ments?|loan|financial (help|support))\b", "I can't change charges myself, {name}, but our team can go through the payment options. Shall I bring someone in?", PERSON),
    (r"\brefund\b|\b(wrong|over) ?charged\b|\b(wrong|incorrect|mistake in (my |the )?) ?bill\b|\bbill\b.{0,15}\b(wrong|incorrect|mistake|too high)\b", "I'm sorry about that, {name}. Shall I bring in someone who can check it with you?", PERSON),
    (r"\b(what|will|does|is|how much).{0,40}\b(insurance|policy)\b.{0,20}\bcover\w*|\bcover(ed)?\b.{0,20}\b(insurance|policy)\b|\bis (the |this |it |my )?\w* ?covered\b", "That depends on your own policy, {name}. A person at our insurance desk confirms it before anything goes ahead.", []),
    (_T["insurers"] + r"|\b(insurance|star health|hdfc|icici|bajaj|niva|care health|mediclaim|cghs|echs|ayushman)\b", "We work with all major insurers, {name}, and Aarogyasri. A person at our insurance desk checks what your own policy covers.", []),
    (r"a+ro+gya\w*", "Yes, we take Aarogyasri, {name}. Please bring the card and a photo ID, and a person at our insurance desk handles the approval.", []),
    (r"\b(cost|price|charges?|how much|estimate|expens\w*|rate)\b.{0,40}\bsinus\b|\bsinus\b.{0,25}\b(cost|price|charges?|estimate)\b", f"Sinus surgery is usually estimated at {sim.inr(sim.SURGERY['sinus']['estimate'])}, {{name}}. {{doctor}} confirms the figure after seeing you.", BOOK),
    (r"\b(cost|price|charges?|how much|estimate)\b.{0,40}\b(implant|cochlear)\b|\b(implant|cochlear)\b.{0,25}\b(cost|price|charges?|estimate)\b", f"A cochlear implant is usually estimated at {sim.inr(sim.SURGERY['implant']['estimate'])}, {{name}}. {{doctor}} confirms the figure after seeing you.", BOOK),
    (r"\b(cost|price|charges?|how much|estimate)\b.{0,40}\b(surgery|operation|treatment|septoplasty|fess|tonsil\w*|rhinoplasty|nose job)\b|\b(surgery|operation|treatment|septoplasty|fess|tonsil\w*|rhinoplasty|nose job)\b.{0,25}\b(cost|price|charges?|estimate)\b", "It depends on the surgery, {name}. {doctor} gives you an estimate after seeing you, before you decide anything.", BOOK),
    (r"\bhow long\b.{0,40}\b(surgery|operation|procedure|stay|admitted|admission|hospital)\b", "It depends on the surgery, {name}. After sinus or eardrum surgery you'd usually go home the same evening.", []),
    (r"\b(can'?t|cannot|don'?t|do not) (pay|have (the )?money)\b", "Please don't worry, {name}. Shall I bring in someone who can go through the options with you?", PERSON),
    (r"\b(unhappy|not happy|not satisfied)\b", "I'm really sorry, {name}. Shall I bring in someone from patient relations to put this right?", PERSON),
    (r"\b(medical|fitness|sick|leave) (certificate|note|leave)\b|\bcertificate\b", "{doctor} can write one for you at your visit, {name}. Shall I book a time?", BOOK),
    (r"\b(refill|renew|lost my prescription|new prescription|prescription|more (medicine|tablets|drops|spray)|(finished|ran out of|run out of) (my |the )?(medicines?|tablets?|drops|spray))\b", "{doctor} needs to see you before renewing a prescription, {name}. Shall I book a time?", BOOK),
    (r"\b(blood|sample) (test|collection)\b", "The lab is on Level 2, {name}, open 7 AM to 8 PM and till noon on Sunday.", []),
    (r"\b(pharmacy|chemist|medical (shop|store))\b|dawai? ki dukaa?n|फार्मेसी", "The pharmacy is on the ground floor, {name}, and it's open all day and night.", []),
    (r"\b(home|outside|ghar)\b.*\b(food|khana|tiffin)\b|\b(food|khana|tiffin)\b.*\b(home|outside|ghar)\b", "Please check with the ward nurse before bringing food from outside, {name}.", []),
    (r"\b(kids?|children|child|bachch\w*)\b.*\b(allowed|visit|ward|icu|mil)\b", "Children under 12 can't visit the ICU, {name}. Visiting hours are 11 AM to 1 PM and 5 PM to 7 PM.", []),
    (r"\b(canteen|cafeteria|coffee|tea|snacks|lunch|dinner|breakfast|food|meals?|diet|eat (at|in|there|here)|chai)\b|कैंटीन|खाना", "The canteen is on the ground floor, {name}, open 7 AM to 10 PM.", []),
    (r"\b(phone|contact|helpline|telephone|mobile|desk|whatsapp|emergency) ?(number|no|numbers|details|contact)\b|\bnumber (of|for)\b|\bcall (you|the hospital)\b|\bwho (do|should|can) (i|we) (contact|call|ask)\b|\b(e-?mail|helpline|help ?desk|coordinator)\b|\bcontact\b|\bse baat\b|\bka number\b|संपर्क|नंबर", "You can reach the front desk on Ext. 2100, {name}, or just tell me here what you need.", []),
    (_T["payment"], "You can pay by cash, card, UPI or net banking at the billing counter on Level 1, {name}.", []),
    (r"\b(bring|carry)\b|" + _T["documents"] + r"|\bprepare\b|\bbefore i come\b", "Just a photo ID and any old reports, {name}. If you're using insurance, bring that card too.", []),
    (r"\b(open|closed?|timings?|hours|sunday|holiday|working days?|saturday)\b|" + _T["hours"], "Outpatient visits run Monday to Saturday, {name}, and emergency care is open at any hour.", []),
    (r"\b(treat|can you (remove|fix|operate|cure)|do you (do|have|offer|provide)|speciali[sz]\w*|services|facilities|departments?|what kind of hospital)\b", "We look after ear, nose, throat, hearing and balance problems, {name}. Tell me what's troubling you and I'll find the right doctor.", ["Which doctors are available?"]),
    (r"\b(address|location|located|reach (you|there|the)|get there|directions?|google maps?|map|metro|bus|airport|station|landmark|which (floor|level)|kahan)\b|कहाँ|कहां|पता", "We're on Road No. 36, Jubilee Hills, {name}, near the Checkpost. The outpatient desk is on Level 1.", []),
    (r"\b(health|full ?body|master|basic|executive) ?(check\w*|package)", "We don't have health packages here, {name}, only ear, nose and throat care. I can book you a visit if you'd like.", BOOK),
    (r"\badmi(t|ssion|tted)\w*|\bbed\b|\bbharti\b|एडमिशन|बेड|भर्ती", "{doctor} decides at your visit whether you need to stay, {name}. If you do, I'll take you through every step here.", BOOK),
    (r"\bdischarg\w*|डिस्चार्ज|छुट्टी", "You're not admitted at the moment, {name}. If you ever are, I'll take you through going home here, papers and all.", []),
    (r"\b(bill|deposit|package|estimate|outstanding|balance|charged|due)\b|बिल|डिपॉज़िट|पैकेज", "There's no bill open for you right now, {name}. If you need treatment, you'll get an estimate before you decide anything.", []),
    (r"\bhow much (is it|does (it|he|she) (cost|charge)|do you charge|will it (be|cost))\b|\bkitn[ae] (paisa|paise|kharcha|lagega)\b", f"An ENT consultation is {_FIRST}, {{name}}, and a follow-up within 30 days is {_AGAIN}.", BOOK),
    (_T["visiting"], "Visiting hours are 11 AM to 1 PM and 5 PM to 7 PM, {name}, two visitors at a time.", []),
    (r"\b(privacy|private|confidential|my (data|details|information)|safe to share|who can see|save (this|my) chat|recorded)\b", "This demonstration chat isn't saved, {name}. Please don't type real medical details into it.", []),
    # small talk
    (r"\bhow (are|r) (you|u)\b|\bhow'?s it going\b|\bkaise ho\b|\baap kaise\b", "I'm doing well, thank you, {name}. How are you feeling today?", []),
    (r"\bwhat (can|do|else can) (you|u) (do|help)\b|\bhow (can|do) (you|u) help\b|\bwhat can i ask\b", "I can book or move your visit, show your reports, and help with insurance, bills and everyday questions, {name}.", []),
    (r"\bjokes?\b|\bsing\b|\bstory\b|\bbored\b", "I'm better at appointments than jokes, {name}. Is there anything I can help you with?", []),
    (r"\b(i (don'?t|do not) know|not sure|i'?m confused|let me think|thinking|maybe)\b", "That's all right, {name}, there's no hurry. Tell me what you're unsure about, or tap a button below.", []),
    (r"\b(what do you mean|don'?t understand|didn'?t (get|understand)|explain)\b", "Sorry, let me put it simply, {name}: tell me what's troubling you, or what you'd like to do, and I'll take it from there.", []),
    (r"\b(never ?mind|forget it|leave it)\b", "No problem, {name}. I'm here whenever you need me.", []),
    (r"^(please )?wait\b|\b(hold on|one (minute|moment|second)|give me a (minute|moment)|just a (minute|second|sec))\b", "Take your time, {name}. I'm right here.", []),
    (r"\b(sorry|my bad|my mistake|typo)\b", "No problem at all, {name}. What can I do for you?", []),
    (r"\b(i'?m|i am|feeling|so|very) (scared|afraid|nervous|worried|anxious|stressed|sad|upset|tense)\b|\bghabra\w*|\bdar lag", "I'm sorry you're feeling this way, {name}. Would it help to talk to someone from our team?", PERSON),
    (r"\b(you'?re|you are|that'?s|this is|it'?s) (very |so |really )?(great|good|nice|helpful|amazing|awesome|kind|sweet|cool|smart|wonderful)\b|\bgood (job|work)\b|\bwell done\b|\blove (it|this|you)\b", "That's kind of you, {name}. I'm here if you need anything else.", []),
    (r"^(ok(ay)?|k|great|nice|cool|good|perfect|awesome|alright|got it|understood|fine|super|hmm+|i see|oh|right|accha|acha|yes|yeah|sure)( (ok(ay)?|great|thanks|then|got it|good|please|sure))*$", "I'm here whenever you need me, {name}. Is there anything else?", []),
    (r"\b(i'?m|i am|feeling) (fine|good|well|better|great|okay|ok|doing well)\b|\bfeel (much )?better\b", "That's lovely to hear, {name}. I'm here whenever you need me.", []),
)]


def find(table, t: str):
    return next(((answer, buttons) for rx, answer, buttons in table if rx.search(t)), None)


_ENT_TESTS = {"Nasal endoscopy", "Hearing test (audiometry)", "Skin allergy patch test", "Complete blood count (CBC)", "ECG"}


def test_price(t: str):
    """"How much is a hearing test?" from the demo price list, or None."""
    if not re.search(demo.PRICE_WORDS, t):
        return None
    hit = next(((name, price) for name, price, rx in tariff.TESTS if re.search(rx, t)), None)
    if hit and hit[0] not in _ENT_TESTS:
        return "I don't have that price here, {name}. The billing desk on Level 1 can tell you."
    return hit and f"{hit[0]} is {sim.inr(hit[1])}, {{name}}."
