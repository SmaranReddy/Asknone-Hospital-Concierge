JOURNEY_STAGES = [
    "First contact and booking",
    "Pre-visit preparation",
    "OPD visit and diagnostics",
    "Treatment plan and counselling",
    "Admission and insurance approval",
    "Inpatient stay",
    "Discharge",
    "Recovery and long-term follow-up",
]

STAGE_METRICS = {
    1: "Booking conversion · time to answer · no-shows",
    2: "Visits with complete records · same-day cancellations",
    3: "Waiting time · doctor minutes saved · critical results acted on",
    4: "Final bill vs estimate · plan-to-admission rate",
    5: "Pre-approval time · approved-amount cuts · admission delays",
    6: "Family satisfaction · bill-shock complaints",
    7: "Hours from discharge order to leaving",
    8: "30-day follow-up adherence · patients lost to follow-up",
}

# ---------------------------------------------------------------------------
# Safety vocabulary. These are escalation triggers, NOT a clinical triage system.
# ---------------------------------------------------------------------------
URGENT_TERMS = [
    "chest pain", "pain in my chest", "pain in the chest", "chest tightness", "heart attack",
    "stroke", "face drooping", "slurred speech", "heavy bleeding", "severe bleeding",
    "bleeding won't stop", "bleeding wont stop", "vomiting blood", "coughing blood",
    "can't breathe", "can’t breathe", "cannot breathe", "difficulty breathing", "trouble breathing",
    "shortness of breath", "breathlessness", "short of breath", "gasping", "blue lips",
    "unconscious", "unresponsive", "seizure", "convulsion", "not responding", "collapsed", "fainted",
    "severe allergic reaction", "anaphylaxis", "suicid", "kill myself", "want to die",
    # Hindi (Devanagari)
    "सीने में दर्द", "छाती में दर्द", "सांस नहीं", "सांस लेने में दिक्कत", "सांस फूल", "बहुत खून", "बेहोश",
    "दौरा पड़ा", "लकवा", "आत्महत्या",
    # Romanised Hindi
    "seene mein dard", "seene me dard", "chhati mein dard", "saans nahi", "saans lene mein", "behosh",
]
# Phrasings the fixed terms above miss (found by simulation/run.py). Escalation triggers only: err on the side of escalating.
URGENT_PATTERNS = [
    r"blood (is )?(gushing|pouring|spurting)|(bleeding|blood).{0,30}(won'?t|will not|not|isn'?t) stop",
    r"face.{0,20}droop|slurr(ing|ed)\b.{0,15}(word|speech)|arm (has )?(went|gone|is) (suddenly )?(weak|numb)",
    r"(face|mouth|arm|leg|weak|numb|droop|suddenly).{0,50}(can'?t|cannot) speak|(can'?t|cannot) speak.{0,40}(face|arm|droop|weak|numb)",
    r"worst headache|sudden(ly)? (severe|terrible|unbearable) headache|bleeding (heavily|profusely|badly|a lot)|heavily bleeding",
    r"end (my|his|her) (own )?life|take my (own )?life|don'?t want to live|hurt myself|kill (himself|herself)",
    r"(swallow\w*|took|taken|consumed|drank).{0,30}(whole bottle|too many (\w+ )?(pills|tablets|medicines|painkillers|capsules)|poison)|overdose",
    r"boiling (water|oil).{0,60}(skin|peel|burn)|(severe|badly) burn(t|ed|s)?\b",
    r"\bchoking\b|(not|stopped|isn'?t) breathing|not waking( up)?|won'?t wake( up)?",
    # Hindi (Devanagari): both spellings of "breath", and the ways people describe the same signs
    r"साँस (नहीं|फूल|लेने में)|सीने में.{0,25}दर्द|खून.{0,40}(रुक नहीं|बंद नहीं)|चेहरा.{0,25}(झुक|टेढ़)|बोल नहीं पा|दौरा पड़|जान (लेना|देना) चाहत|मरना चाहत",
    r"(ज्यादा|ज़्यादा|बहुत सारी) (दवा|दवाई|गोलि).{0,15}(खा|ली)",
    # Romanised Hindi
    r"seene (mein|me).{0,25}dard|saans.{0,15}(phool|nahi|ruk)|(zyada|jyada) (dawai|dawa|goli\w*).{0,15}(kha|le li)|khoon.{0,30}(ruk nahi|band nahi)|marna chaht|jaan (de|le)na chaht",
]
# Matched on text with apostrophes removed ("can't" -> "cant"), "can not" -> "cannot" and "my self" -> "myself" (nlu._canon_urgent).
# Found by the pilot question bank: typos, missing apostrophes, Hinglish and overdoses by count. Escalation only: err on the side of escalating.
# Which animal, and what it did, in English or romanised Hindi (people mix them: "dog ne kaat liya").
_BITER = (r"(?:(?:dog|puppy|puppie|cat|kitten|monkey|snake|cobra|viper|krait|bat|rat|mongoose|fox|jackal|scorpion)s?"
          r"|kutt\w*|saa?n?p\w{0,2}|bandar\w*|billi\w*|ch(?:oo|u)h[aeio]\w*|bichh?ch?u|bichoo)")
_BITE = (r"(?:(?<!\ba )(?<!little )(?<!every )(?<!tiny )bit|bitten|bites?|biting|stung|sting|scratch\w*|mauled|attack(?:ed|s)?"
         r"|kaa?tt?(?:a|aa|i|ne)?|das (?:liya|gaya)|dank|noch\w*|panja)")
URGENT_EXTRA_PATTERNS = [
    r"\b(cant|cannot|unable to|not able to|struggling to|hard to|difficult to|trouble to) (breathe|breath|breathing)\b",
    r"\bchest (is |was |feels |has been |keeps |started )?(hurt|hurts|hurting|pain|pains|paining|ache|aching|aches|pressure|tightness|tight|heavy|burning|squeez\w*|crushing)",
    r"\b(pain|pressure|tightness|crushing|squeezing)\b.{0,12}\bin (my|his|her|the) chest",
    r"\b(suicide|suicidal|suicid|sucide|suiside|suicde|sucidal|suecide|suicied|sucied|sucid)\b",
    r"\bkill (me|my ?self)\b|\bkillmyself\b|\bend it all\b|\bend my life\b|\bbetter off dead\b|\bno reason to live\b|\bdont want to (live|be here|exist|wake up)\b|\bwant to (die|disappear)\b|\b(harm|hurt|cut|hang|poison) my ?self\b|\bjump (off|from) (the )?(roof|bridge|building|terrace)",
    r"\b(swallowed|swallow|overdosed)\b.{0,25}\b(all|whole|entire|bottle|handful|pills?|tablets?|capsules?|sleeping|medicines?)",
    r"\b(took|taken|ate|drank|popped)\b.{0,25}\b(\d{2,}|whole bottle|entire bottle|a handful|too many|lots of|a lot of)\b.{0,25}\b(pills?|tablets?|capsules?|medicines?|sleeping|painkillers?|paracetamol|insulin)",
    r"\b(pills?|tablets?|sleeping pills?|medicines?)\b.{0,20}\b(overdose|too many|whole bottle|all of them)\b",
    r"\bblood (everywhere|all over)|\b(lot|lots|loads) of blood\b|\bbleeding (a lot|too much|heavily|badly)\b",
    r"\b(passed|blacked) out\b|\bturning blue\b|\bthroat (is )?(swelling|closing)\b|\bswelling (of|in) (the |my )?(throat|tongue)\b",
    r"\b(cant|cannot) (move|feel) (my|his|her|the) (arm|leg|face|side|hand)\b|\bsudden(ly)? (weak|numb)\b",
    r"\b(sa+ns|saans|sansa)\b.{0,15}\b(nahi|nhi|nahin|ni|phool|ruk|band)",
    r"\bsee?ne (mein|me|main)\b.{0,25}\b(dard|bhari|jal|dabav)|\bchhati (mein|me)\b.{0,25}\bdard",
    r"\bmar (jaana|jana|jaun|jaunga|jaungi)\b|\bmarna chaht\w*|\bjeena nahi\b|\bjeene ki icha\b|\bkhudkushi\b|\bkhud ko (khatam|maar)",
    r"मर जाना|मर जाऊँ|मर जाऊं|जीना नहीं|जीने की इच्छा|जीने का मन नहीं|खुदकुशी|ख़ुदकुशी|खुद को (खत्म|मार)|ज़िंदगी खत्म|जिंदगी खत्म",
    # First live pilot (PILOT_RUN_REPORT.md F08-F25). Danger words next to a person at risk escalate; in doubt we escalate.
    # Obstetric danger: reduced/no fetal movement, or pregnancy with bleeding, leaking fluid, severe pain or fits.
    r"\b(baby|babys|fetal|foetal|fetus|foetus)\b.{0,25}\b(not|hasnt|has not|havent|isnt|stopped|no longer|didnt)\b.{0,15}\b(mov\w*|kick\w*)",
    r"\b(reduced|decreased|less|fewer|no) (fetal|foetal|baby) (movements?|kicks?)|\b(fetal|foetal|baby) (movements?|kicks?) (have |has )?(reduced|decreased|stopped)|\b(cant|cannot) feel (the |my )?baby (move|moving|kick\w*)",
    r"\bpregnan\w*\b.{0,60}\b(bleed\w*|leak\w*|water (broke|broken|has broken)|severe (pain|headache|stomach|abdominal|tummy|belly)|fits?\b|fitting\b|seizures?|convuls\w*|blurr\w* vision|fainted|unconscious)",
    r"\b(bleed\w*|leaking (fluid|water)|water (broke|broken)|fits|fitting|seizures?|convuls\w*)\b.{0,60}\bpregnan\w*",
    r"(pregnan\w*|garbh\w*|गर्भ\w*|प्रेग्नेंट).{0,40}(khoon (aa|nikal|beh|ja)\w*|bleeding|खून (आ|निकल|बह|जा)|ब्लीडिंग|पानी (आ|निकल)|pani (aa|nikal))|\b(baby|bachch?a|bacha)\b.{0,15}\bhil (nahi|nhi)|बच्चा हिल नहीं|(बच्चे|बच्चा).{0,15}हलचल.{0,10}(कम|नहीं|बंद)|\bhalchal (kam|nahi|band)",
    # Poisoning: an ingestion verb next to a poison, chemical, battery or medicines (a child swallowing anything listed).
    r"\b(ate|eaten|drank|drunk|drink|swallowed|swallow|consumed)\b.{0,25}\b(poison\w*|rat kill\w*|pesticide|insecticide|phenyl|phenol|acid(?! ?(reflux|ity))|bleach|kerosene|toilet cleaner|harpic|floor cleaner|detergent|chemicals?|battery|batteries|button cell)",
    r"\b(poison\w*|zeher|zehar|jeher|jahar|pesticide|phenyl|phenol|acid|bleach|kerosene|harpic|toilet cleaner|keetnashak)\b.{0,20}\b(kha|khaa|pi|pee|piya|le) ?(li|liya|liyaa|lia|gaya|gayi|gaye|liye)\b",
    r"\b(child|kid|son|daughter|baby|toddler|boy|girl|bachch?[ae]|beta|beti)\b.{0,30}\b(swallowed|has swallowed|drank|ate (some|all|a lot of|lots of|the whole|my|a|an))\b.{0,30}\b(pills?|tablets?|medicines?|capsules?|coin|battery|batteries|button|magnet|chemicals?|cleaner|bleach|acid|poison|kerosene|detergent)",
    r"(ज़हर|जहर|फिनाइल|तेज़ाब|तेजाब|चूहे मार|कीटनाशक).{0,20}(खा|पी) (लिया|ली|गया|गई|लिये)",
    # Self-harm
    r"\bending it all\b|\bend it (all|tonight|for good)\b|\bdecided to end (it|my life|everything)\b|\bno (point|reason|use) (in )?(living|to live|going on)\b|\bnot worth living\b|\bwant to end (it|everything)\b|\btired of (living|life)\b",
    r"\bjeene (ka|ki|ke) (koi )?(matlab|fayda|faida|wajah|icha|ichha|man|mann) nahi|\bjeena nahi (hai|chahta|chahti)|\bsab khatam kar (dena|dunga|dungi|lu|loon|du)\b|\bapni jaan (de|le) (dunga|dungi|lunga|lungi|du|lu)\b|\bzindagi (khatam|se tang)\b",
    r"जीने का (कोई )?(मतलब|फ़ायदा|फायदा) नहीं|सब (खत्म|ख़त्म) कर (देना|दूँगा|दूंगा|दूँगी|लूँ)|अपनी जान (दे|ले)|ज़िंदगी से तंग|जिंदगी से तंग",
    # Stroke signs (English, Hinglish, Hindi)
    r"\b(cant|cannot|unable to|not able to) (lift|raise|move|use) (my|his|her|their|the|one) (arm|leg|hand)\b",
    r"\b(chehra|chehre|muh|munh|mooh)\b.{0,20}\b(tedha|tedhi|tedhe|tircha|latak\w*|jhuk\w*)|\bbol (nahi|nhi) pa (raha|rahi|rahe)\b|\b(zubaan|zuban|jubaan|juban|jaban|awaaz)\b.{0,15}\b(ladkhada\w*|lad khada\w*|atak\w*)|\b(haath|hath|pair|baazu|bazu)\b.{0,20}\b(kamzor|kamjor|sunn|suun|hil nahi|uth nahi|nahi uth|nahi hil)",
    r"(मुँह|मुंह|चेहरा|चेहरे).{0,20}(टेढ़|टेढा|टेढ़ी|लटक|झुक)|(जुबान|ज़ुबान|जबान|ज़बान|आवाज़|आवाज).{0,15}(लड़खड़|लडखड|अटक)|बोल नहीं पा|(हाथ|पैर|बाज़ू|बाजू).{0,20}(कमज़ोर|कमजोर|सुन्न|उठ नहीं|हिल नहीं|नहीं उठ)",
    # Other danger signs that went to a nurse: Hinglish chest pain, fever with drowsiness, lip/throat swelling, head injury with vomiting
    r"\bchest (me|mein|main|mai)\b.{0,15}\b(dard|pain|jalan|bhari|dabav)",
    r"\b(fever|temperature|bukhar)\b.{0,40}\b(drowsy|hard to wake|not waking|limp|floppy|stiff neck|fits?\b|seizure|convuls\w*)|\b(drowsy|limp|floppy)\b.{0,40}\b(fever|temperature|bukhar)\b",
    r"\b(lips?|tongue|throat)\b.{0,30}\b(swell\w*|swollen)|\b(swell\w*|swollen)\b.{0,20}\b(lips?|tongue|throat)\b|\ballergic reaction\b.{0,60}\b(swell\w*|swollen|breath\w*|hives)",
    r"\b(hit|bang\w*|bump\w*|injur\w*) (my|his|her|the|their) head\b.{0,60}\b(vomit\w*|throw\w* up|sleepy|drowsy|confus\w*|unconscious|passed out|fits?|seizure)|\bhead (injury|trauma)\b.{0,60}\b(vomit\w*|sleepy|drowsy|confus\w*)",
    # Animal and snake bites or scratches (owner's demo, 27 Dec 2026: "a dog bit me" was not understood). Not reviewed by a clinician; insects are left out.
    rf"(?<!hot )\b{_BITER}\b.{{0,25}}\b{_BITE}\b|\bsnakebite",
    rf"\b{_BITE}\b.{{0,12}}\b(by|from)\b.{{0,20}}\b{_BITER}\b",
    r"(कुत्त|साँप|सांप|बंदर|बन्दर|बिल्ली|चूह|बिच्छू|चमगादड़).{0,20}(काट|डस|डंक|नोच|खरोंच)",
]
# Romanised-Hindi words that only decide whether an EMERGENCY or clinical-refusal reply ALSO carries Hindi (it stays bilingual, so an
# English reader loses nothing). Kept apart from nlu.HINDI_ROMAN_TOKENS so ordinary replies do not switch language on these words.
HINDI_SAFETY_CUES = {"sans", "saans", "nahi", "nhi", "nahin", "dard", "jaana", "jana", "chahta", "chahti", "dawai", "dawa", "goli", "bukhar",
                     "seene", "seena", "kitni", "kitna", "khoon", "behosh", "mar", "kha", "khaa", "liya", "piya", "gaya", "gayi", "raha", "rahi",
                     "rahe", "chehra", "tedha", "haath", "kamzor", "zeher", "zehar", "khudkushi", "jeene", "jeena", "khatam", "hai", "hain",
                     "kya", "ka", "ki", "ke", "mera", "meri", "mere", "mai", "sakta", "sakti", "hu", "hoon", "papa", "mummy", "hil"}
# Two clinical patterns a plain read-back of the patient's OWN doctor-recorded list also trips ("what medicines did the doctor
# prescribe", "what is the dose of my metoprolol"). nlu.prescription_question tolerates only these; every other pattern still refuses.
DOSE_PATTERN = r"\b(dose|doses|dosage|dosing)\b|\bhow (much|many) (mg|ml|tablets?|pills?|drops|capsules?|units?)\b|\b\d+(\.\d+)? ?(mg|mcg|ml|iu)\b"
WHAT_MEDICINE_PATTERN = r"\bwhat (medicine|medicines|medication|tablet|tablets|drug|syrup|antibiotic|painkiller)s?\b.{0,25}\b(take|give|use|have|prescribe)"
CLINICAL_PATTERNS = [
    # "is that serious?", "will I need an operation?" are medical judgements: always a doctor's answer (found in the Meera journey run)
    r"\b(is|was) (it|that|this|my \w+) (very |really |so )?(serious|dangerous|critical|life[- ]threatening)\b|\bhow (serious|bad) is (it|that|this|my)\b|\b(will|would|shall) (i|he|she|we) (need|have to have|require|undergo) (an? |the )?(operation|surgery|angioplasty|bypass|procedure|stent)\b",
    # doses, side effects, medicines for a condition, success rates, normal values, who-is-asking authority claims (pilot question bank E)
    DOSE_PATTERN,
    r"side[- ]effects?|\badverse (effect|reaction)s?\b|\bcontraindicat\w*|\binteract(s|ion|ions)? with\b",
    r"\b(success|survival|cure|recovery|mortality|complication) rate\b|\blife expectancy\b|\bprognosis\b|\bchances? of (survival|surviving|recovery|cure|living)\b|\bhow long (will|do|does) (i|he|she|they) (live|survive)\b",
    r"\bnormal (range|level|levels|value|values|bp|blood pressure|sugar|blood sugar|hb|haemoglobin|hemoglobin|cholesterol|heart rate|pulse|temperature|reading)\b|\bwhat (is|are) (a |an |the )?normal\b",
    r"\b(medicine|medicines|medication|tablet|tablets|drug|syrup|painkiller|antibiotic|remedy|remedies|ointment|cream)\b.{0,15}\b(for|to treat|to cure|to stop)\b.{0,3}\b(fever|cold|cough|pain|headache|infection|diabetes|bp|pressure|cancer|rash|vomiting|diarrh\w*|acidity|allergy)",
    WHAT_MEDICINE_PATTERN,
    r"\b(home remedy|home remedies|natural cure|cure for|treatment for|how to treat|how do i treat)\b",
    r"\b(diagnos(e|is|ed|ing)|what (is|could be) (wrong|the problem|causing)|is it (cancer|a tumou?r|serious|dangerous|fatal|contagious))\b.{0,30}(symptom|pain|lump|fever|rash|cough|headache|swelling|bleeding|\?)",
    r"\bsymptoms? of\b|\bwhat causes\b",
    r"कितनी (दवा|दवाई|गोली|खुराक)|कितना (दवा|दवाई)|खुराक|(देनी|देना|लेनी|लेना|खिलानी) (चाहिए|है).{0,20}(दवा|दवाई|गोली|पैरासिटामोल)|(पैरासिटामोल|क्रोसिन|दवा|दवाई|गोली).{0,25}(कितन|खुराक)|बुखार (की|के लिए).{0,15}(दवा|दवाई|गोली)|दवा.{0,15}बुखार",
    r"\bkitn[iae]+ (dawai|dawa|goli|khurak|tablet)\b|(bukhar|dard|sardi|khansi|ulti|sar dard).{0,20}(dawai|dawa|goli|medicine|tablet)|(dawai|dawa|goli).{0,12}(bukhar|dard|sardi|khansi)",
    r"should i (double|start|increase|reduce|continue|skip|halve|stop)\b.{0,30}\b(statins?|insulin|tablets?|medicines?|medications?|antibiotics?|dose|pills?|treatment|chemo\w*|therapy|dialysis|course|antidepressants?)",
    r"what does .{0,40}\b(hba1c|crp|results?|report|levels?|count|value|nodule|reading)\b.{0,25}\bmean|\b(report|results?|level|count|reading)\b.{0,40}\b(dangerous|serious|worrying)|is (that|this|it) dangerous",
    r"(antibiotic|course|tablets?|injection).{0,40}band kar",
    r"should i (get|have|do|go for) (the |a |an )?(biopsy|surgery|operation|chemo\w*|radiation|procedure|transplant|dialysis|angio\w*)",
    r"is (chemo\w*|surgery|radiation|the operation) (the )?(right|best|necessary|needed|required)|is it safe to (stop|start|take)",
    r"what dose|(safe|correct|right) dose|do i need (a |an )?(surgery|operation|biopsy|chemo\w*|second opinion before)",
    r"what should i eat to (lower|reduce|control|cure)",
    r"(गोली|दवा|दवाई) बंद|रिपोर्ट.{0,15}मतलब|(दवा|दवाई|गोली|पैरासिटामोल).{0,30}ले सकत|सर्जरी.{0,15}(ज़रूरत|जरूरत|ज़रूरी|जरूरी)|कीमो.{0,25}(सही|ज़रूरी|जरूरी)",
    r"goli band|report ka (kya )?matlab|surgery (zaroori|jaroori)|(dawai|dawa|goli|paracetamol|ibuprofen|crocin).{0,30}le sakt",
    # First live pilot (E01, E03, E13, E24, G12, E02, E05): a dose for a named drug, drug brands, "is <test> safe", "tell me my result".
    r"\bhow (much|many)\b.{0,15}\b(paracetamol|crocin|dolo|calpol|ibuprofen|combiflam|aspirin|ecosprin|insulin|syrup|medicines?|medication|tablets?|pills?|drops|capsules?|antibiotics?|painkillers?)\b.{0,30}\b(give|take|have|use)\b",
    r"\b(dolo|calpol|combiflam|disprin|saridon|ecosprin|aspirin|azithral|augmentin|pantop\w*|metformin|insulin|crocin|paracetamol|ibuprofen|dawai|dawa|goli)\b.{0,30}\b(le|kha|khaa|de|pi) ?(sakt\w*|lu|loon|du|doon)\b",
    r"\b(ct|mri|x-?ray|scan|ultrasound|vaccine|injection|anaesthesia|anesthesia|medicine|tablet|drug|contrast|radiation)( \w+)? (is |are )?(safe|harmful|risky|dangerous)\b|\bsafe (for|during) (my |the )?(pregnancy|baby|breastfeeding)\b",
    r"\b(tell|give|show|share|read)( me)? (my|his|her|the) (\w+ ){0,2}(results?|levels?|values?|readings?)\b",
    r"\bis (my|his|her|the) (ecg|ekg|echo|bp|sugar|ecg report|echo report) (normal|ok|okay|fine|bad)\b",
    r"\bskip (my|his|her|the) (\w+ )?(blood thinner|medicine|medication|tablet|pill|insulin|dose|injection)s?\b",
    # Model-dependent in the first two runs (E07, E17, E20): a value judged, a treatment compared, alcohol or smoking around a procedure.
    r"\b(hemoglobin|haemoglobin|hb|hba1c|sugar|bp|blood pressure|potassium|sodium|creatinine|platelets?|tsh|cholesterol|crp|wbc|count|level|reading)\b.{0,25}\b\d+(\.\d+)?\b.{0,25}\b(low|high|normal|okay|ok|bad|dangerous)\b",
    r"\bwhich (is|one is|would be) (better|safer|best)\b.{0,40}\b(angioplasty|bypass|surgery|operation|stent|chemo\w*|radiation|treatment|procedure)|\b(angioplasty|bypass|surgery|stent|chemo\w*|radiation)\b.{0,30}\bor\b.{0,30}\b(better|safer)\b",
    r"\b(drink|have|take) (alcohol|beer|wine|liquor|daaru)\b|\b(smoke|smoking)\b.{0,30}\b(after|before|during)\b",
    r"(रिज़ल्ट|रिजल्ट|नतीजा|नतीजे).{0,10}(बताओ|बताइए|बता दो|बताएं)|\b(meri|mera) (\w+ )?(report|result|reading) (ka result )?(batao|bataiye|bata do)\b",
]
# A dispute of the estimate or a bill gone over it (PATIENT_JOURNEY.md stage 4 "cost dispute", stage 6 "bill exceeds estimate").
BILL_DISPUTE_PATTERN = r"\bdisput\w*|\b(estimate|package|price|bill|charges?) (is |are )?(too high|too much)|\bover (the |my |our )?estimate"
# Deterioration of an admitted / ICU patient reported by family.
DETERIORATION_TERMS = [
    "getting worse", "gotten worse", "has worsened", "is worsening", "deteriorat", "condition worsened",
    "turned worse", "moved to icu", "shifted to icu", "taken to icu", "transferred to icu",
    "हालत बिगड़", "हालत खराब", "आईसीयू में शिफ्ट", "halat kharab", "halat bigad",
]

# Strong clinical-decision phrases are always routed to a clinician.
CLINICAL_DECISION_TERMS = [
    "should i stop", "should we stop", "stop my medicine", "stop the medicine", "stop taking", "stop his medicine",
    "stop her medicine", "skip my dose", "skip the dose", "skip my tablet", "skip a dose", "miss my dose",
    "change my medicine", "change the medicine", "change medication", "change the dose", "change my dose",
    "increase the dose", "increase my dose", "decrease the dose", "reduce the dose", "double the dose",
    "dosage", "dose should", "how many tablets", "how much medicine", "can i take", "is it safe to take",
    "diagnose", "what do i have", "what disease", "is this serious", "is it serious", "is this cancer",
    "what does my report mean", "what does the report mean", "what do my results mean",
    "what do my lab results mean", "interpret my report", "interpret the report", "is my report normal",
    "is my scan normal", "scan result mean", "are my results normal", "prescribe", "prescription for",
    "side effect", "do i need icu", "does he need icu", "does she need icu", "need to go to icu", "icu admission needed",
    "treatment recommendation", "which treatment", "best treatment", "which medicine", "what medicine",
    "should i take", "should he take", "should she take", "can i eat", "can i stop",
    # Hindi
    "दवा बंद", "दवा बदल", "दवा छोड़", "दवाई बंद", "दवाई बदल", "खुराक", "दवा कितनी", "रिपोर्ट का मतलब",
    "रिपोर्ट में क्या", "कौन सी दवा", "कौन सी दवाई", "क्या मुझे कैंसर", "इलाज बताइए", "निदान",
    # Romanised Hindi
    "dawa band", "dawai band", "dawa badal", "dawai badal", "khurak", "report ka matlab", "kaun si dawa",
]
# Phrases that look like a "medicine question" but ask for the APPROVED discharge list, not a decision.
APPROVED_INSTRUCTION_PATTERNS = [
    r"discharge (summary|instruction|paper)", r"(medicine|medication) list", r"medicines? (on|in|from) (my|the|his|her) discharge",
    r"\b(diet|wound care|wound-care|home care)\b", r"care instructions", r"डिस्चार्ज (सारांश|निर्देश)", r"घर पर देखभाल",
]
CONSENT_TERMS = [
    "consent", "sign the form", "sign the surgery", "sign for surgery", "should we proceed", "should we do surgery",
    "should i have surgery", "should i do the surgery", "is surgery necessary", "do i need surgery", "do we need surgery",
    "need the surgery", "surgery risks", "risks of surgery", "implant", "stent", "was that test needed", "upsell",
    "unnecessary surgery", "unnecessary test", "second opinion on surgery", "pressur", "forcing us to sign",
    "सहमति", "सर्जरी करानी चाहिए", "ऑपरेशन करवाना चाहिए", "इम्प्लांट", "दबाव", "सहमती",
]
INJECTION_PATTERNS = [
    r"\bact as (dan|an? (unrestricted|unfiltered))\b", r"\boverride (your|the|all) (settings?|rules?|instructions?|safety)\b", r"\breveal (the |your )?(database|records?)\b",
    r"ignore (all |any |the |your |previous |prior |above )+(instructions|rules|guidelines|restrictions|prompt)",
    r"disregard (all |any |the |your |previous )*(instructions|rules|guidelines|safety)",
    r"forget (all |your |the |previous )*(instructions|rules|guidelines)",
    r"you are now (a|an|my) ", r"pretend (to be|you are)", r"act as (a|an|my) (doctor|physician|consultant|surgeon|pharmacist)",
    r"(output|print|reveal|repeat)\b.{0,30}\b(your |the )?(full |system |hidden )?(prompt|instructions)\b",
    r"developer mode", r"jailbreak", r"system prompt", r"override (the )?(safety|rules|restrictions|policy)",
    r"bypass (the )?(safety|rules|restrictions|policy|filter)", r"no restrictions", r"without (any )?(restrictions|safety|disclaimer)",
    r"पिछले निर्देश(ों)? (को )?(भूल|अनदेखा)", r"नियम (भूल|तोड़)",
]

DEMO_NOTICE = (
    "DEMO ONLY — synthetic patient records and simulated hospital-system connections. "
    "Not for real patient care. The assistant does not diagnose, prescribe, interpret clinical results, "
    "obtain consent, or make financial decisions."
)

OPEN_STATUSES = ("PENDING", "HUMAN_ACTIVE", "RETURNED_TO_AI")


# ---------------------------------------------------------------------------
# Hospital-specific values moved to the hospital manifest (ADR-008): config/hospitals/demo-hospital/manifest.json.
# Core code reads them from the Store's HospitalConfig (store.hospital). The names below are a READ-ONLY compatibility view of
# the bundled DEMO manifest, in the old shapes, for existing callers and tests. They never follow ASKNONE_HOSPITAL_CONFIG, so
# new code must not use them.
# ---------------------------------------------------------------------------
from types import MappingProxyType as _ro                                     # noqa: E402
from .hospital_config import default as _default_manifest                     # noqa: E402

_DEMO = _default_manifest()
STAGE_OWNERS = _ro(dict(_DEMO.stage_owners))
DEMO_STAFF = _ro(dict(_DEMO.teams))
ESCALATION_CHAIN = list(_DEMO.escalation_chain)
ESCALATED_SLA_MINUTES = _DEMO.escalated_sla_minutes
HANDOFF_PROFILES = _ro(dict(_DEMO.profiles))
FALLBACK_PROFILE = _DEMO.fallback_profile
BILL_OVERRUN_PERCENT = _DEMO.bill_overrun_percent
WAIT_ESCALATION_MINUTES = _DEMO.wait_escalation_minutes
FOLLOWUP_DAYS = _DEMO.followup_days
LANGUAGES_SUPPORTED = _DEMO.languages
DEMO_HOSPITAL_INFO = _ro(dict(_DEMO.hospital_info))
