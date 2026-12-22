# AskNone Patient Journey

This map follows the supplied one-page journey flow. The eight stages are retained.

| Stage | Patient journey | Routine AI coordination | Bring in a person when | Accountable role |
|---|---|---|---|---|
| 1 | First contact and booking | Answer calls/WhatsApp in patient's language; route specialty; coordinate OPD/second opinion/video slot; collect reports and prescriptions | Emergency red flags; unclear specialty/complex referral; caller asks for a person | Patient-relations executive |
| 2 | Pre-visit preparation | Department-approved reminders; collect insurance/employer-cover details and ID; travel/stay/attendant help; short history questionnaire | Medicine change question; cover unclear/likely exclusion; symptoms worsen | Department coordinator / insurance desk |
| 3 | OPD visit and diagnostics | Queue updates and directions; prepare history summary; draft notes for doctor sign-off; coordinate tests and report alerts | Danger-sign symptoms; critical result; doctor edits/rejects draft | OPD nurse / consulting doctor |
| 4 | Treatment plan and counselling | Doctor-approved plain-language plan; package vs itemised estimate; check insurance/scheme details; coordinate multidisciplinary review | Cost dispute; patient unsure about surgery/risk; consent itself | Financial counsellor / treating doctor |
| 5 | Admission and insurance approval | Bed/pre-admission checklist; insurance pre-authorisation; track queries/missing documents; reminders | Insurer rejects/cuts amount; policy dispute; abnormal pre-op test | Insurance desk / admission desk |
| 6 | Inpatient stay | Doctor-approved family updates; running bill vs estimate; higher approval request; attendant logistics questions | Patient worsens/ICU; bill exceeds estimate; complaint/distress | Ward nurse-in-charge / treating doctor / billing |
| 7 | Discharge | Coordinate doctor-approved summary, final bill and claim; approved home-care instructions; pharmacy, transport and follow-up | Doctor approval of summary; insurer query; nurse teaching needed | Discharge coordinator / ward nurse |
| 8 | Recovery and long-term follow-up | Day 1/3/7/30 check-ins; track reported readings/photos; reminders; coordinate video consult/refills/reviews | Fever/wound/breathlessness; repeated missed care; patient stops responding | Care navigator / specialist nurse |

## Common patient conversation pain points represented

- No one owns the issue; families are bounced between departments and repeat their story.
- Unclear estimates, exclusions, deposits and bill differences.
- Insurance approval status is unclear and documents are requested repeatedly.
- Families cannot reliably reach doctors or reconcile different explanations.
- Waiting without updates.
- Limited ICU/family updates.
- Language barriers and out-of-town logistics.
- High-pressure decisions and consent confusion.
- Discharge paperwork without a clear contact for recovery questions.
- Complaints with no acknowledgement or closure.

## Loop closure model

1. Detect a trigger: red flag, dispute, low confidence, delay beyond target or request for a person.
2. Identify the correct accountable person for the patient and specialty.
3. Transfer summary, full transcript, available records and suggested next step.
4. The person resolves the issue; AskNone tracks agreed coordination actions.
5. Confirm the outcome, record resolution time and escalate if there is no response within the target.

The local prototype implements every step of the loop: trigger detection, accountable team + named (synthetic) person, summary + full transcript, staff accept / same-thread reply / return to AI / resolve / reassign, patient confirmation (or reopening), SLA escalation up a chain when nobody responds (run on console render or the *Run scheduler tick* button, not by a background timer), and an audit history. Real staff paging, an on-duty directory and authentication are not implemented.

## Implementation status per stage

Demo patient for each stage: S1 PT-1005 · S2 PT-1006 · S3 PT-1002 · S4 PT-1007 · S5 PT-1001 · S6 PT-1003 · S7 PT-1008 · S8 PT-1004. Full detail and test names: `REQUIREMENTS_TRACEABILITY.md`.

| Stage | Implemented and tested | Simulated / not implemented |
|---|---|---|
| 1 First contact | Speciality routing (cardiac, cancer, neuro, transplant, kidney, ortho, gastro, lung), OPD / second-opinion / video **requests**, report & prescription capture (patient-reported), emergency escalation, unclear-specialty handoff | No booking is made (no scheduling system); no 24×7 phone/WhatsApp channel |
| 2 Pre-visit | Approved prep note, persisted checklist, employer-cover collection, travel/stay request, medicine questions → clinician | No file upload; accommodation list not loaded |
| 3–8 After a doctor visit | The patient can ask "what medicines did the doctor prescribe for me": a verbatim read-back of the doctor-recorded (MOCK) list, recorded by a doctor in the Staff console; any medicine question beyond the read-back → clinician | No HIS/pharmacy link; mock data; no treating-doctor assignment |
| 3 OPD & diagnostics | Recorded queue/diagnostic notes, delay escalation, patient-history **draft for doctor review**, critical-result → URGENT doctor handoff, multidisciplinary request | Critical-result feed is simulated; consultation-note drafting not implemented |
| 4 Plan & counselling | Doctor-approved plan summary only, package vs inclusions/exclusions/deposit, affordability and dispute routing, consent → doctor | Scheme-eligibility check not implemented (routed to insurance desk) |
| 5 Admission & insurance | Recorded bed/pre-admission, pre-auth status, missing documents, rejection/reduction/enhancement/unresolved-claim escalation | No bed system, no real pre-authorisation filing, no deposit links |
| 6 Inpatient | Approved family updates, bill vs estimate, bill-overrun early warning, worsening/ICU/complaint/distress escalation, attendant/visitor/food/pharmacy requests | Visiting/food rules not loaded (stated honestly) |
| 7 Discharge | Readiness (summary approval + final bill + claim), approved instructions only, pharmacy/transport/follow-up requests | No local-language voice notes |
| 8 Recovery | Day 1/3/7/30 schedule, check-in prompts and verbatim reports, symptom escalation, missed-follow-up detection | No BP/sugar/wound-photo tracking, chemo/dialysis reminders, refills or video consults |
