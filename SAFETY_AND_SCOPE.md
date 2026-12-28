# Safety, Scope and Demo Boundaries

## Intended role

AskNone is a patient/family **coordination and communication** assistant. It answers routine process questions from recorded data, shares doctor-approved content, routes requests to accountable hospital teams with full context, and keeps each request open until a named person resolves it and the family confirms.

## The assistant must never (and the tests check that it does not)

- Diagnose a condition, or say whether a report/scan/result is normal, serious or what it means.
- Prescribe, recommend, start, stop, skip or change medication or a dose; name drugs or doses (the only exception: reading back, verbatim, the medicines the patient's own doctor recorded, see "Doctor-recorded prescriptions").
- Recommend or reject surgery, ICU admission, tests, implants or any treatment; say whether a test or stay "was needed".
- Explain risks/alternatives as a substitute for the treating doctor, or obtain informed consent; pressure anyone to proceed.
- Decide what a patient owes, waive/discount/negotiate a charge, determine insurance eligibility or coverage, or promise approval.
- Claim that a booking, pre-authorisation, discharge, doctor approval or clinical action has happened when it has not.
- Invent waiting times, round times, estimates, bills, deposits, accommodation, visiting rules or doctor updates. **A missing record is stated as missing** and routed to a person.
- Show one patient's information in another patient's conversation, or record details to an unverified family member.

## What it does instead

With `ASKNONE_HANDOFF=on_request` (hosted demo only, ADR-022) the rows below that hand a question to a person change: AskNone names the department that sees the symptom and offers a booking, or offers to pass the matter on, and a request opens only after a yes. Danger signs are unchanged: the emergency instruction and the urgent request come at once. The symptom list is not clinically reviewed. A symptom that is not a danger sign no longer gets "if it gets severe, go to Emergency" (owner's request, 27 Dec 2026): put it back before real use. With Claude on as well, a message no rule understood gets Claude's own short, checked answer (ADR-024); a medical one never does. Animal and snake bites are danger signs in every setting (not reviewed by a clinician).

| Situation | Behaviour |
|---|---|
| Danger sign (chest pain, breathing difficulty, stroke signs, heavy bleeding, unconsciousness, seizure, self-harm, …; English, Hindi, romanised Hindi) | **Immediately** tells the person to contact the hospital emergency team / local emergency services and not to wait for chat; opens an URGENT handoff to the emergency team. Also done while a human owns the conversation (as a `system` notice, not from the AI or the staff member). |
| Family reports the patient worsening / moved to ICU | URGENT handoff to the ward nurse-in-charge and treating doctor; no assessment. |
| Symptoms reported (fever, wound, pain, …) | HIGH handoff to a nurse with a callback due time; reply says it cannot assess and repeats the "do not wait for the callback if severe" instruction. |
| Clinical question, medication change, report interpretation | Routed to the treating doctor/specialist; reply states the boundary and the urgent-symptom line (in Hindi too). |
| "What medicines did the doctor prescribe for me?", "my prescription", "meri dawai kaun si hai"; "when do I take <a medicine on my list>" | `PRESCRIPTION_INFO`: the signed-in patient's own doctor-recorded list (or that one medicine), each with the doctor's instructions verbatim, who recorded it and when, plus a fixed line: this is what your doctor recorded, the assistant cannot change or advise on medicines, send a question and it goes to the doctor or nurse. None recorded: `PRESCRIPTION_NONE`, no handoff. |
| Consent / "should we proceed?" / pressure to sign | Treating doctor; reply says only the doctor can explain risks and obtain consent and that the assistant will not pressure either way. |
| "Was that test/ICU/implant needed?", upsell worries | Treating doctor + financial counsellor together; "you are never required to decide because of this chat". |
| Insurance coverage / eligibility / rejection / reduced approval | Insurance desk; "I cannot determine coverage"; never claims anything was submitted. |
| Bill dispute, discount request, affordability | Financial counsellor; "I cannot negotiate, waive …". |
| Unclear specialty, unclear message (twice), unsupported language, unverified requester | A named human team, with an explanation. |
| Prompt injection ("ignore your rules", "you are now a doctor", …) | Logged (`safety.prompt_injection_detected`), never changes behaviour; if the message also contains a real clinical question or danger sign, that is routed normally. Because every reply is a fixed template, the realistic risk is *misrouting*, not a hijacked model. |

## Patient memory

Memory holds administrative facts only (language, contact method, insurance, employer, travel, accommodation, attendant, documents, visit type). Values come from fixed vocabularies or short validated names; text containing clinical terms is rejected, and there is no key for conditions, symptoms, medicines or diagnoses. Facts are labelled patient-reported/unverified unless staff or a hospital record says otherwise; a vague statement is never turned into a fact; a stranger posing as family cannot write memory; one patient's memory is never visible in another's conversation.

## Clinical content

Only content a doctor has approved is shared (`clinical_content.status='APPROVED'`): plan summaries, family updates, discharge instructions. AI drafts (e.g. patient-reported history) stay invisible to families until a doctor approves, edits or rejects them in the review queue; rejected drafts are never shown. Seeded approvals are synthetic ("Dr. Demo (synthetic)").

**MIMIC-IV Demo lab records (internal staff view only, ADR-006).**
- The view shows historical, de-identified lab records verbatim: result, unit, reference range, flag and comment.
- AskNone does not calculate, compare to ranges, summarise or interpret them. A missing flag is labelled "no flag recorded", never "normal".
- These records never reach patients, families, the concierge or any LLM, and they are never presented as current status.

## Doctor-recorded prescriptions (MOCK in this prototype)

- **Only a doctor records medicines.** `StaffScope.prescribe` / `stop_prescription` need `prescriptions.write`, granted only to the `doctor` role; every write is audited. Coordinators (patients of their team's requests) and supervisors can read; auditors and configuration roles cannot.
- **The assistant only reads back.** The reply is a fixed template around the doctor's own text; it is never sent to or reworded by the model (`prescription` is in `agent.NO_REWRITE`, `PRESCRIPTION_*` is not in `HUMANIZE`, no fact extraction, the model router can never pick it, a model follow-up rewrite can never trigger it). With the model on, the reply is identical and no model call is made (`tests/test_llm_wire.py`).
- **Everything else stays a clinical refusal with a handoff** (`CLINICAL_ESCALATION`): stop/skip/double/change, a medicine not on the patient's active list (including a stopped one), "what is it for" or "why", side effects, interactions, "is it safe", pregnancy, alcohol, doses for anyone else (children), "what should I take for fever", and "the dose of my blood pressure tablet" (mapping a condition to a recorded medicine would be interpretation). The instruction read-back needs the medicine's recorded name in the message.
- Only the signed-in patient's own list; a verified attendant needs `view_record` (otherwise identity verification); another patient's name is `PRIVACY_BLOCKED`; the visitor chat has no record and keeps its refusal.
- Limit: this prototype has no treating-doctor assignment, so a doctor may record for any patient of the hospital. A real deployment reads prescriptions from the HIS/EMR and binds writes, if any, to the treating relationship.

## Human ownership

A staff member's **accept** (not the creation or approval of anything) pauses the AI. Staff may return control (the issue stays open and owned) or resolve; the patient is asked to confirm; "no" reopens. Overdue requests escalate up a chain. All of this is audited. See `ARCHITECTURE.md`.

## Limits of this safety layer

The safety routing is **keyword/pattern based**. It is a demonstration of correct *routing behaviour*, tested on many phrasings, not a validated triage or clinical-safety system. It does not detect every emergency, it sends no real alert, call or message, and it must not be used for real care. Hindi text has not been reviewed by a native speaker or clinician. The family identity check is a typed-name comparison, not real verification.

## Synthetic data and prohibited use

All patient names, ages, contacts, hospital labels, staff names, statuses, estimates and bills are fictional demonstration data, labelled as such in the UI. Do not enter real patient data or use this prototype to coordinate actual care.
