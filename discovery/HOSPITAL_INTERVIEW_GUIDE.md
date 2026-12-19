# Hospital Interview Guide

For conversations with hospital staff during discovery (`HOSPITAL_DISCOVERY_STRATEGY.md`). The aim is to learn how the hospital really works, not to confirm what AskNone does.

## How to use this guide

- **Do not read every question.** Pick 8–12 for a 45-minute conversation. The starred (★) questions are the core ones.
- **Always follow up for a specific example:**
  - "Can you tell me about the last time that happened?"
  - "Roughly when was that? What happened next?"
  - "Who did you call? How long did it take?"
  - "How did the family find out?"
  - "Is that typical, or was that a bad day?"
- **Do not mention AskNone features until the end.** If they ask, say: "We'll happily show you later. First we want to understand how it works here, so we don't show you the wrong thing."
- **Avoid leading questions.**

  | Leading (avoid) | Neutral (use) |
  |---|---|
  | "Would you use a platform that routes requests automatically?" | "Walk me through what happens when a family raises something that needs more than one department." |
  | "Isn't it a problem that nobody owns requests?" | "When a request needs two desks, who is responsible for making sure it gets done?" |
  | "Would SLAs help?" | "Are there expected response times? Where are they written down, and how do you know when one is missed?" |
  | "Do families get frustrated by repeated questions?" | "What do families complain about most? Can you show me some recent complaints, with personal details removed?" |

- **Never ask for patient-identifiable information.** Ask for anonymised examples or descriptions.
- **Note register IDs.** When an answer confirms or contradicts an assumption, note its ID from `HOSPITAL_ASSUMPTIONS_REGISTER.md` (for example `OWN-03`).

## Opening (every interview, about 3 minutes)

> "Thank you for your time. We're a small team building software to help hospitals coordinate patient and family requests across departments. We're early, and we may have the wrong picture of how hospitals work, so today we want to understand how it works here: what works well, and where things get stuck. We won't ask for any patient information. Is it all right if I take notes?"

Then: "Could you tell me about your role, and what a typical day looks like?"

## Closing (every interview, about 3 minutes)

- ★ "If you could fix one thing about how requests from patients and families are handled here, what would it be?"
- "Is there anything I should have asked but didn't?"
- "Who else should we speak to? Would you be willing to introduce us?"
- "Could we share a short summary of what we heard, so you can correct anything we got wrong?"

---

## 1. Hospital administrator / operations head / COO

**Why their input matters:** They see problems that cross departments. They own the escalation matrix, the KPIs and the budget, and they decide whether a pilot happens.

**What they understand:** Organisation structure, department heads, escalation chains, service-level expectations, complaint trends, accreditation obligations (for example NABH), and existing IT and vendor commitments.

**Questions**
1. ★ "Walk me through what happens when a family raises an issue that needs more than one department, say the ward, billing and the insurance desk."
   - Follow-up: "Tell me about a recent case. Who ended up resolving it? How long did it take? How did you hear about it?"
2. ★ "When a request from a family isn't resolved, how does it come to your attention?"
   - "Through complaints, a call from a consultant, a review site? What was the last one?"
3. ★ "Which delays most affect patients or the hospital? Admission, insurance approval, discharge, reports, something else?"
   - "How do you know? Is it measured, or is it a sense from complaints?"
4. "Is there a written escalation matrix? Who is the final escalation point during the day? At night? On Sundays?" (Ask to see it.)
5. "Do you have target response times for patient or family requests? Where are they written down? How do you know when one is missed?"
6. "What reports do you look at each week about operations or patient experience? Could we see the format, with no patient data?"
7. "What have you already tried to improve coordination: a coordinator role, a helpdesk, WhatsApp groups, HIS modules, a call centre? What happened?"
8. "Who would need to agree before you tried anything new in this area: IT, quality, medical superintendent, management, legal?"
9. "Are there times of the day, week or year when coordination breaks down more often?"

**Evidence to request:** the escalation matrix or organogram (department level); anonymised complaint register samples or complaint categories with counts; the KPI or MIS report format; any written turnaround-time standards; NABH-related patient-rights or grievance SOPs.

---

## 2. Nursing superintendent / ward coordinator

**Why their input matters:** Most family requests during an inpatient stay land on nurses, whatever the request is about. They know who really owns what, how shift handover works, and what happens at night.

**What they understand:** Ward staffing, nurse-in-charge duties, shift timings and handover, how families reach the ward, how nurses chase other departments, and what counts as urgent.

**Questions**
1. ★ "When a family member comes to the nursing station with a question that isn't clinical, say about the bill, the discharge time or a report, what happens next?"
   - "Can you think of one from this week? Who did the nurse contact? How did the family hear back?"
2. ★ "What are the shift timings? Walk me through a handover. How do open requests from families get passed on?"
   - "Is there a handover register or sheet? Could I see a blank one?"
   - "Tell me about a time something was dropped at handover."
3. ★ "If a family asks for something and the nurse they asked goes off shift, who owns it then?"
4. "At night, who covers the non-clinical desks (billing, insurance, discharge)? What do nurses do with those requests overnight?"
5. "When a patient's condition worries a family member, how do they reach someone? What happens if they phone or message rather than come to the ward?"
6. "How much of a nurse's shift goes on answering family questions or chasing other departments? Has anyone measured it?"
7. "Do families ask the same thing several times? What are the most common questions?"
8. "Who updates families on daily progress: the doctor, the nurse, a coordinator? How are family contacts recorded? Who is allowed to be told what?"
9. "When something must reach a senior quickly (a nursing supervisor, the duty doctor, the medical superintendent), how does that happen?"

**Evidence to request:** a blank handover sheet or register; shift timings and staffing levels per ward (numbers, not names); the internal phone or extension directory structure; the policy on what may be shared with which family members.

---

## 3. Admission and discharge coordinators

**Why their input matters:** They run the two candidate pilot workflows, and they know where the real delays are.

**What they understand:** The steps and checklists, which departments must sign off, typical and worst-case durations, how families are updated, and what they chase every day.

### Admission questions
1. ★ "Walk me through a planned admission from the moment the doctor advises it to the patient being in a bed."
   - "Which steps happen in parallel? Which wait for something?"
   - "Tell me about the last admission that was delayed. Where did it wait?"
2. ★ "How do cashless (insurance) admissions differ from cash admissions? Who talks to the TPA or insurer?"
3. "How does the family learn about bed availability, the deposit amount and the approval status? Who tells them, and how: call, desk, SMS, WhatsApp?"
4. "What do families ask most during admission? What do they ask repeatedly?"
5. "How do emergency admissions differ? Who coordinates the paperwork afterwards?"

### Discharge questions
6. ★ "Walk me through a discharge from the doctor saying 'discharge today' to the patient leaving the building. Which departments are involved?" (Listen for: discharge summary, pharmacy returns or medicines, pending reports, final bill, TPA final approval, nursing checklist, transport.)
   - "On a typical day, how long does that take? On a bad day? What was the last bad day?"
7. ★ "Who is responsible for knowing where each discharge is stuck? How do they find out?"
8. "How do families find out what they are waiting for? What do they ask the desk?"
9. "Who confirms that a discharge is complete? Is anything recorded?"
10. "After discharge, does anyone contact the patient? Who, when and why: follow-up appointments, reports, medicines?"

**Evidence to request:** the admission and discharge checklists or forms (blank); any discharge turnaround-time measurement; a list of the departments that must sign off; an example of a family update message or script, if one exists.

---

## 4. Billing and insurance (TPA) desk

**Why their input matters:** Pre-authorisation and final-bill clearance are common sources of delay and family anxiety. This is also a sensitive area, because AskNone must never decide coverage or change charges.

**What they understand:** Estimates, deposits, interim bills, TPA and insurer pre-authorisation and enhancement, final approval, how disputes are handled, and what they are and are not allowed to tell families.

**Questions**
1. ★ "Walk me through a cashless pre-authorisation, from the request to the approval reaching the family."
   - "Which steps do you control, and which wait on the TPA or insurer? What is a typical wait? The longest you remember recently?"
2. ★ "How do families find out the status of an approval or enhancement? How often do they call or come to the desk to ask?"
3. "When a family thinks the bill is higher than the estimate, what happens? Who can explain it? Who is allowed to change anything?"
4. "How do you hear that a patient is about to be discharged? How long does final-bill and TPA clearance usually take after that?"
5. "What information do you need from other departments (ward, pharmacy, lab), and how do you get it?"
6. "Is there a rule about when a family is told that the bill has crossed the estimate? Who tells them?"
7. "What can a family be told by someone outside the billing desk, and what must come only from you?"
8. "Which system holds the estimate, interim bill and approval status? Is it the HIS, a TPA portal, a spreadsheet or a register? How current is it during the day?"

**Evidence to request:** the estimate and interim-bill format (blank or synthetic); the stages of a TPA query and their names; the desk's working hours and night or weekend cover; any internal turnaround standard.

---

## 5. IT head / HIS administrator

**Why their input matters:** They decide what data AskNone could ever read and how; they own security review and staff identity. These answers determine whether a pilot is feasible, not whether the problem is real, so speak to them after stages 1–2.

**What they understand:** The HIS/EMR vendor and modules, integration options (HL7 v2, FHIR, vendor APIs, an interface engine, exports), staff login (Active Directory, Google, Microsoft, or HIS-only), security policies, hosting, and data-protection obligations.

**Questions**
1. ★ "Which systems hold admission, bed, billing, insurance-approval and discharge status? Who supplies them?"
2. ★ "Has anything been integrated with those systems before? How was it done: an API, HL7, a database export, a vendor module? How long did approval take?"
3. "How do staff sign in today? Is there a central identity system that a new application could use for single sign-on?"
4. "What would a security review of a new vendor involve? Is there a questionnaire or a checklist we could see?"
5. "Where would a pilot application need to be hosted: on site, on a particular cloud, or in India specifically?"
6. "How often are statuses such as bed allocation and bill updates written into the HIS: live, at the end of a shift, overnight?"
7. "Are there any HIS reports or exports that are already produced and could be shared under an approved arrangement?"
8. "For a first pilot, would staff entering a few status fields by hand be acceptable, instead of any integration?"

**Evidence to request:** a system landscape diagram (high level); the vendor security questionnaire; the HIS vendor's integration documentation, if they are allowed to share it.

**Do not ask for:** database access, credentials, schema dumps, or exports of patient data. AskNone never writes to undocumented hospital tables (CLAUDE.md §4.8).

---

## 6. Clinical governance / patient safety / quality

**Why their input matters:** They must approve the safety boundaries before any pilot: what counts as an emergency, the exact wording of emergency instructions, what may never be said to families, and how incidents are reported.

**What they understand:** Incident reporting, escalation of clinical deterioration, rapid-response or code systems, consent, patient-rights and grievance policy, accreditation requirements, and communication of clinical information.

**Questions**
1. ★ "If a family member reports something worrying by phone or message (breathing difficulty, chest pain, confusion), what should happen today, and in what time?"
   - "Who must be informed? Is there a rapid-response team? What is the exact instruction a family should be given?"
2. ★ "What information must never come from a non-clinical person, or from an automated message? For example, results, prognosis, changes to medication."
3. "How are complaints and grievances recorded and closed? Is the family asked to confirm that it is resolved?"
4. "Who approves wording that goes to patients and families (forms, SMS templates, discharge instructions)?"
5. "How would the hospital want to review a new communication channel before it is used with real patients?"
6. "What would count as a reportable incident for a coordination tool, for example a missed escalation or a message to the wrong family?"
7. "Do you have a list of danger signs or red flags already used, for example in a triage or call-centre script?"

**Evidence to request:** the grievance-redressal SOP; the rapid-response or code activation policy (the parts that can be shared); communication or consent policy headings; any existing red-flag list. AskNone's own keyword list is not clinically validated (CLAUDE.md §4.3).

---

## 7. Optional: patient-relations lead, front office, families

**Patient relations or front office**
- "What do people ask at the front desk or on the phone that you can't answer yourself? Where do you send them?"
- "How do you know whether the person you sent them to actually helped?"

**Families**, only through the hospital, with its consent and the family's consent, and never discussing clinical details:
- "Think about your last stay here. Was there a time you needed an answer and didn't know whom to ask? What happened?"
- "How many times did you have to explain the same thing to different people?"
- "When something was promised, how did you find out whether it had been done?"

---

## Notes template (one per interview)

```
Hospital code:            Date:             Interviewer / note-taker:
Role interviewed (no name):
Process described (steps, actors, systems):
Specific examples (date range, what happened, duration, outcome):
Artefacts seen or promised:
Pain points (their words):
Assumptions confirmed (register IDs):
Assumptions contradicted (register IDs + what is actually true):
Unknown / to ask someone else:
People suggested for next conversation (role):
Follow-ups promised by us:
```
