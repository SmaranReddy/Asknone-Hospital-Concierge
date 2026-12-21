"""MOCK data for the client demo. Everything here is invented: the address, extensions, timings, rates and patient details.

Used only when ASKNONE_DEMO=1 (see demo.py). No medicine, dose or clinical judgement belongs in this file: patient notes say what the
mock care team has recorded and point to the signed documents for anything clinical. The one allowed exception is the doctor-recorded
MOCK prescription list, and it lives in seed.py (SEED_PRESCRIPTIONS, prescribed by "(demo)" doctors), not here: the chat reads it back
verbatim and never adds, changes or explains a medicine. Money figures for a patient must add up with the seeded record (seed.py).
"""

# topic -> (English, Hindi). Hospital-wide information: no patient record needed.
HOSPITAL = {
    "contact": (
        "Here are the desk numbers: front desk Ext. 2100, billing Ext. 2104, insurance desk Ext. 2106, pharmacy Ext. 2108, help desk Ext. 2110, ward nurse station Ext. 2200, and Emergency Ext. 2999 (open 24 hours).",
        "डेस्क के नंबर: फ्रंट डेस्क Ext. 2100, बिलिंग Ext. 2104, इंश्योरेंस डेस्क Ext. 2106, फार्मेसी Ext. 2108, हेल्प डेस्क Ext. 2110, वार्ड नर्स स्टेशन Ext. 2200, इमरजेंसी Ext. 2999 (24 घंटे)।"),
    "visiting": (
        "Visiting hours are 11 AM to 1 PM and 5 PM to 7 PM every day, two visitors at a time. One attendant can stay overnight with an admitted patient; collect the attendant pass from the ward desk. Children under 12 can't visit the ICU.",
        "मिलने का समय रोज़ सुबह 11 से 1 बजे और शाम 5 से 7 बजे है, एक बार में दो लोग। भर्ती मरीज के साथ एक परिचारक रात में रुक सकता है; पास वार्ड डेस्क से लें। 12 साल से कम के बच्चे ICU में नहीं जा सकते।"),
    "food": (
        "The canteen is on the ground floor, open 7 AM to 10 PM. Admitted patients get meals from the hospital kitchen as per the ward's diet chart: breakfast at 8 AM, lunch at 1 PM and dinner at 8 PM. Please check with the ward nurse before bringing food from home.",
        "कैंटीन ग्राउंड फ्लोर पर है, सुबह 7 से रात 10 बजे तक खुली। भर्ती मरीजों को वार्ड के डाइट चार्ट के अनुसार अस्पताल की रसोई से खाना मिलता है: नाश्ता सुबह 8 बजे, दोपहर का खाना 1 बजे और रात का खाना 8 बजे। घर का खाना लाने से पहले वार्ड नर्स से पूछें।"),
    "parking": (
        "Visitor parking is in the basement of the main block and open 24 hours. It costs ₹30 for the first 2 hours, then ₹20 an hour. Patient drop-off is free for 15 minutes, and accessible bays are next to the lift. Spaces are usually available; if the basement is full, the guard sends you to the overflow lot behind the main block.",
        "विज़िटर पार्किंग मुख्य भवन के बेसमेंट में है, 24 घंटे खुली। पहले 2 घंटे ₹30, फिर ₹20 प्रति घंटा। 15 मिनट तक मरीज को छोड़ना मुफ़्त है। आम तौर पर जगह मिल जाती है; बेसमेंट भरा हो तो गार्ड पीछे की दूसरी पार्किंग बता देता है।"),
    "directions": (
        "AskNone Demo Hospital is at 12 Lake View Road, Demo City, about 40 minutes from the airport and 15 minutes from the central railway station by taxi. OPD registration and billing are on Level 1 of the main block, the pharmacy is on the ground floor, the lab is on Level 2 and radiology is in Basement 1. Emergency has its own entrance on the east side.",
        "AskNone Demo Hospital का पता 12 Lake View Road, Demo City है; एयरपोर्ट से लगभग 40 मिनट और सेंट्रल स्टेशन से 15 मिनट। OPD रजिस्ट्रेशन और बिलिंग लेवल 1 पर, फार्मेसी ग्राउंड फ्लोर पर, लैब लेवल 2 पर और रेडियोलॉजी बेसमेंट 1 में है। इमरजेंसी का रास्ता पूर्व दिशा में अलग है।"),
    "accommodation": (
        "The patient-family guest house on campus has twin rooms at ₹1,200 a night. Partner hotels within 1 km cost about ₹1,800 to ₹3,500 a night. The help desk (Ext. 2110) can reserve a room.",
        "कैंपस के गेस्ट हाउस में दो बिस्तर वाला कमरा ₹1,200 प्रति रात है। 1 किमी के भीतर पार्टनर होटल लगभग ₹1,800 से ₹3,500 प्रति रात हैं। कमरा बुक करने के लिए हेल्प डेस्क (Ext. 2110) से संपर्क करें।"),
    "wifi": (
        "Free Wi-Fi is available across the hospital. Join the network \"AskNone-Guest\" and sign in with your mobile number.",
        "पूरे अस्पताल में मुफ़्त Wi-Fi है। \"AskNone-Guest\" नेटवर्क चुनें और मोबाइल नंबर से साइन इन करें।"),
    "atm": (
        "There's an ATM in the ground-floor lobby, next to the pharmacy, open 24 hours.",
        "ग्राउंड फ्लोर लॉबी में फार्मेसी के पास 24 घंटे खुला ATM है।"),
    "wheelchair": (
        "Wheelchairs and stretchers are free at the main entrance. Ask the porter desk there, or call the help desk on Ext. 2110.",
        "व्हीलचेयर और स्ट्रेचर मुख्य द्वार पर मुफ़्त हैं। वहाँ पोर्टर डेस्क से कहें या हेल्प डेस्क Ext. 2110 पर कॉल करें।"),
    "prayer": (
        "There's a quiet prayer room for all faiths on Level 1, open 24 hours.",
        "लेवल 1 पर सभी धर्मों के लिए प्रार्थना कक्ष है, 24 घंटे खुला।"),
    "lost": (
        "Lost and found is at the security desk by the main entrance (Ext. 2112), open 24 hours.",
        "खोया-पाया काउंटर मुख्य द्वार पर सुरक्षा डेस्क (Ext. 2112) पर है, 24 घंटे खुला।"),
    "pharmacy": (
        "The pharmacy is on the ground floor and open 24 hours. It can also deliver to the ward, or to your home within Demo City for ₹100.",
        "फार्मेसी ग्राउंड फ्लोर पर है और 24 घंटे खुली है। यह वार्ड में, या Demo City के भीतर ₹100 में घर पर भी दवा पहुँचाती है।"),
    "lab_hours": (
        "The lab on Level 2 collects samples from 7 AM to 8 PM, Monday to Saturday, and 7 AM to 12 noon on Sunday. No appointment is needed for blood tests.",
        "लेवल 2 की लैब सोमवार से शनिवार सुबह 7 से रात 8 बजे तक और रविवार को सुबह 7 से 12 बजे तक सैंपल लेती है।"),
    "hours": (
        "OPD runs Monday to Saturday, 9 AM to 5 PM (Saturday till 1 PM), and is closed on Sunday. Emergency, pharmacy and billing are open 24 hours.",
        "OPD सोमवार से शनिवार सुबह 9 से शाम 5 बजे तक (शनिवार को 1 बजे तक) है, रविवार बंद। इमरजेंसी, फार्मेसी और बिलिंग 24 घंटे खुले हैं।"),
    "documents": (
        "Bring a photo ID, your insurance card or employer-cover letter, and any old reports and prescriptions. For fasting blood tests, don't eat for 8 to 10 hours before; plain water is fine. If your department gave you different instructions, follow those.",
        "फोटो ID, बीमा कार्ड या कंपनी का कवर पत्र, और पुरानी रिपोर्ट व पर्चे लाएँ। खाली पेट वाले ब्लड टेस्ट से पहले 8 से 10 घंटे कुछ न खाएँ; सादा पानी पी सकते हैं। विभाग ने अलग निर्देश दिए हों तो वही मानें।"),
    "payment": (
        "You can pay by cash, UPI, credit or debit card, or net banking at the billing counter on Level 1, which is open 24 hours. You get a printed GST receipt and a copy by SMS. No-cost EMI over 3 to 6 months is available on bills above ₹25,000.",
        "लेवल 1 के बिलिंग काउंटर (24 घंटे) पर नकद, UPI, क्रेडिट/डेबिट कार्ड या नेट बैंकिंग से भुगतान कर सकते हैं। GST रसीद काउंटर पर और SMS से मिलती है। ₹25,000 से ऊपर के बिल पर 3 से 6 महीने की बिना ब्याज EMI उपलब्ध है।"),
    "payment_help": (
        "There is help with costs: no-cost EMI over 3 to 6 months on bills above ₹25,000, government schemes such as Ayushman, CGHS and ECHS, and the hospital's patient support fund. A financial counsellor sits at Level 1, Monday to Saturday, 9 AM to 5 PM (Ext. 2104).",
        "खर्च में मदद उपलब्ध है: ₹25,000 से ऊपर के बिल पर 3 से 6 महीने की बिना ब्याज EMI, आयुष्मान, CGHS और ECHS जैसी सरकारी योजनाएँ, और अस्पताल का मरीज सहायता कोष। वित्तीय सलाहकार लेवल 1 पर सोमवार से शनिवार 9 से 5 बजे तक मिलते हैं (Ext. 2104)।"),
    "insurers": (
        "Cashless treatment is available with all major insurers and TPAs, employer cover, and government schemes including Ayushman, CGHS and ECHS. Bring your policy card and photo ID to the insurance desk on Level 1 (Ext. 2106).",
        "सभी प्रमुख बीमा कंपनियों और TPA, कंपनी कवर, और आयुष्मान, CGHS, ECHS जैसी सरकारी योजनाओं में कैशलेस इलाज उपलब्ध है। पॉलिसी कार्ड और फोटो ID लेकर लेवल 1 के इंश्योरेंस डेस्क (Ext. 2106) पर आएँ।"),
}

# Per patient. `estimate`/`bill`/`deposit` are only used when the seeded record has none.
PATIENT = {
    "PT-1001": {
        "queue": "You're already admitted, so there's no OPD queue for you today. The insurance desk will update you by 12:30 PM.",
        "report": "Your blood tests and ECG from before the procedure are complete and with the cardiology team. You can also collect copies from the lab on Level 2.",
        "update": "Aditi is settled in Ward 4B. The cardiology team's next round is at 5 PM, and the family will get an update after it.",
        "admission": "You're admitted: Ward 4B, bed 12, private room. The pre-admission checklist is complete.",
        "discharge": "Discharge isn't scheduled yet. It is usually 2 days after the procedure, and the doctor confirms the date.",
        "followup": "Your first follow-up will be 7 days after discharge. The care navigator confirms the date on the day you leave.",
        "coverage": "The pre-approval request is for the room, the procedure and nursing, and the insurer hasn't approved it yet. Consumables beyond the package aren't part of it.",
        "why": "The ₹18,000 above the estimate is cardiac consumables (₹11,000) and extra monitoring (₹7,000).",
    },
    "PT-1002": {
        "queue": "You're checked in with token 14, and 3 patients are ahead of you. Expect about 30 minutes.",
        "report": "Your MRI is booked for 12:30 PM today. The report is usually ready 4 hours after the scan, and you'll get an SMS.",
        "update": "Kabir is checked in and waiting for the neurology consultation, with an MRI to follow at 12:30 PM.",
        "admission": "No admission is planned. Today is an OPD consultation and an MRI.",
        "discharge": "You're an outpatient today, so there's no discharge. You can leave after the consultation and MRI.",
        "followup": "The neurologist usually asks you back once the MRI report is ready. A follow-up within 30 days costs ₹900.",
        "coverage": "OPD visits aren't covered by most policies. The insurance desk can check yours if you share the policy card.",
        "why": "Only the ₹1,500 consultation is billed so far. The ₹8,500 MRI is added after the scan.",
    },
    "PT-1003": {
        "queue": "You're admitted, so there's no OPD queue. The ward round is in the morning and the team updates the family by 6:00 PM.",
        "report": "Yesterday's blood tests are complete and with the oncology team, who will go through them on the ward round.",
        "update": "The morning ward round is complete. The treating team will update the family again by 6:00 PM.",
        "admission": "You're admitted on the oncology ward, room 310, day 2 of your stay.",
        "discharge": "Discharge is expected after this chemotherapy cycle, in about 2 days. The doctor confirms it on the ward round.",
        "followup": "A follow-up is planned 7 days after discharge, with a blood test the same morning.",
        "coverage": "Cashless is approved up to a provisional limit. Consumables, unplanned ICU days and a room above your policy limit are paid by you.",
        "why": "The ₹32,000 above the estimate is one extra ward day (₹14,000), supportive medicines (₹12,000) and consumables (₹6,000).",
    },
    "PT-1004": {
        "queue": "You've been discharged, so there's no queue for you today. Follow-up visits are by appointment.",
        "report": "Your discharge reports are ready. Collect them from the lab on Level 2 or ask for them by email at the front desk.",
        "update": "Dev has been discharged and is on the follow-up plan. The care navigator checks in on the scheduled days.",
        "admission": "Your stay is complete, so no bed is booked. For a new admission, start at the admission desk on Level 1.",
        "discharge": "You've already been discharged. Your discharge summary and instructions are approved and available.",
        "followup": "Your check-ins are on day 1 (done), day 3, day 7 and day 30 after discharge.",
        "coverage": "Your final claim has been submitted. Physiotherapy after discharge isn't covered by the package.",
        "why": "The ₹4,500 above the estimate is an extra physiotherapy session (₹2,500) and consumables (₹2,000).",
    },
    "PT-1005": {
        "queue": "You don't have a visit booked yet, so there's no queue. I can book one for you.",
        "report": "There are no tests on file for you yet. Please bring any old reports to your first visit, and the registration desk will collect copies.",
        "update": "This is a new enquiry, so there's no care-team update yet.",
        "admission": "No admission is planned. A cardiologist decides that after your first consultation.",
        "discharge": "You haven't been admitted, so there's nothing to discharge.",
        "followup": "Follow-ups are set after your first consultation.",
        "coverage": "Share your policy card with the insurance desk and they'll confirm what's covered before any procedure.",
        "why": "Nothing has been billed yet.",
        "estimate": 5600, "bill": 0,
        "estimate_note": "This covers a cardiology consultation (₹1,500), an ECG (₹600) and an echo (₹3,500).",
        "insurance": "No claim has been started yet. Share your policy card with the insurance desk to check cover.",
    },
    "PT-1006": {
        "queue": "Your visit is being arranged, so you're not in a queue yet.",
        "report": "Your old reports haven't been collected yet. Please bring them to your visit, and the registration desk will take copies.",
        "update": "Your first visit is being prepared. The care team will review your reports once they arrive.",
        "admission": "No admission is planned yet. The oncologist decides after your first consultation.",
        "discharge": "You haven't been admitted, so there's nothing to discharge.",
        "followup": "Follow-ups are set after your first consultation.",
        "coverage": "Once the employer letter and ID are in, the insurance desk confirms your cover.",
        "why": "Nothing has been billed yet.",
        "estimate": 8700, "bill": 0,
        "estimate_note": "This covers an oncology consultation (₹1,800), a blood count (₹400) and a CT chest (₹6,500).",
        "insurance": "Your employer cover is noted. The employer letter or TPA card and a photo ID are still needed.",
    },
    "PT-1007": {
        "queue": "You have no OPD queue today. Your next step is the counselling meeting about the planned procedure.",
        "report": "Your tests for the treatment plan are complete and the doctor has used them for the plan.",
        "update": "The treatment plan is approved and the counselling meeting is the next step.",
        "admission": "Admission is booked once you confirm the plan. The ₹100,000 deposit is paid at the admission desk on Level 1, and a bed is usually ready within 2 days.",
        "discharge": "You haven't been admitted yet. The planned stay is about 3 days.",
        "followup": "A follow-up is set 7 days after discharge.",
        "coverage": "Your policy covers the procedure and ward stay. The implant and any room above the policy limit are extra.",
        "why": "Nothing has been billed yet; ₹380,000 is the package estimate.",
    },
    "PT-1008": {
        "queue": "You're being prepared for discharge, so there's no OPD queue.",
        "report": "Your final reports are ready and will be attached to the discharge summary.",
        "update": "Discharge is being prepared. The summary is waiting for the doctor's sign-off.",
        "admission": "You're on the cardiology ward and getting ready to go home.",
        "discharge": "Discharge is in progress: the summary is awaiting the doctor's approval and the final bill is being prepared. It is usually done by 4 PM.",
        "followup": "Your follow-up check-ins are on day 1, day 3, day 7 and day 30 after discharge.",
        "coverage": "The package and ward stay are covered. Consumables beyond the package and extra days are paid by you.",
        "why": "The ₹12,000 above the estimate is one extra ward day (₹9,000) and consumables (₹3,000).",
    },
}
