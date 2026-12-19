# Initial Pilot Proposal (draft, before discovery)

**Status.** This is a hypothesis to test in discovery, not an agreed plan. No hospital has agreed to a pilot. It is written **before** discovery, so the scope will change when real workflows are understood. Revise it after the design-partner hospital's playback meeting (`HOSPITAL_DISCOVERY_STRATEGY.md` stage 4).

## 1. Two stages

| Stage | Data | Purpose | Approval needed |
|---|---|---|---|
| **A. Configured synthetic demonstration** | Fabricated patients only. The hospital's **real team names, shifts, escalation chain and deadlines**, entered as a new synthetic manifest | Staff try the workflow on their own process and tell us what is wrong | Sponsor agreement; no patient data |
| **B. Controlled pilot** | Real patients who opt in, one workflow, one area | Measure whether loops close faster and more reliably than the baseline | Hospital management, IT/security, clinical governance, legal/privacy (§6) |

Stage A can start as soon as discovery is complete. Stage B **cannot start** until every precondition in §6 is met.

## 2. Which workflow first?

Both candidates are evaluated against the same questions. Decide using the design partner's evidence, not this table.

| Question | Admission and insurance coordination | Discharge coordination |
|---|---|---|
| Departments involved | Admission desk, TPA/insurance desk, billing (deposit, estimate), bed management, sometimes the treating doctor (estimate, documents) | Ward nursing, treating doctor (summary), pharmacy, lab/radiology (pending reports), billing, TPA (final approval), discharge desk, transport |
| Typical family questions | "Is the approval through?" "How much deposit?" "When will we get a bed?" | "When can we go?" "What are we waiting for?" "Why is the bill not ready?" |
| How AskNone could help (to validate) | One place for status questions; requests owned by the TPA desk with deadlines; families told when status changes; missing information stated and routed | One owner for "what are we waiting for"; status from each department entered or read; the family is told; delays escalate; the family confirms completion |
| Data needed | Approval status and its timestamp; deposit or estimate (read-only); bed status | Checklist status per department; final bill and TPA final status; summary ready (yes/no only, never the content) |
| Risks | Insurance decisions are outside our scope (the boundary must be very clear); insurer timelines are outside the hospital's control | **Many departments**: AskNone has one owning team per request (register `OWN-11`), so parallel department tasks may not fit without product work |
| Initial staff entry? | Feasible: a few status fields per patient | Feasible but heavier: several departments must enter their part |
| Likely first-pilot fit | **Simpler**: fewer departments, a clear owner (the TPA desk) | **Higher impact, harder**: the model may need extending for parallel tasks |

**Working recommendation, to be tested:** start Stage A with **both** workflows, because the demo costs little. Choose **one** for Stage B. The default candidate is admission and insurance coordination, because it has fewer departments and a clearer owner. Choose discharge if discovery shows that it is the hospital's bigger pain **and** that one owning team (for example a discharge coordinator) really does chase the other departments.

## 3. Proposed Stage B scope (assuming admission and insurance)

**Included**
- Planned cashless admissions in **one** specialty or department, for families who opt in.
- Families ask about approval status, deposit, bed, documents needed and next steps.
- Requests go to the TPA/insurance desk or the admission desk, with deadlines agreed by the hospital.
- Staff accept, reply, resolve; the family confirms; overdue requests escalate up the hospital's chain.
- Staff enter status changes (approval received or query raised, bed allotted) on the staff screen.
- Emergency danger signs, with hospital-approved wording, always go to the hospital's urgent route.

**Departments required:** admission desk, TPA/insurance desk, billing (deposit and estimate queries), one escalation supervisor per shift, and clinical governance (sign-off and review).

**Information AskNone needs** (from staff entry at first):
- patient name and contact;
- the family delegate, verified by staff;
- specialty;
- pre-authorisation status and when it last changed;
- deposit or estimate amount, shown only if billing agrees to show it;
- bed status.

No clinical information.

**Requires human approval or human action, always:**
- every insurance decision, coverage question or document requirement;
- any amount, waiver or change;
- any clinical question;
- verifying a family member's access;
- resolving and closing a request;
- reassigning requests;
- every configuration change (two-person approval).

**Can stay staff-entered:** all status fields above. The pilot measures how much entry this costs staff (a key result).

**Integrations essential for Stage B:**
- staff sign-in, through the hospital's identity provider or an approved alternative;
- a patient/family sign-in channel (an SMS provider or another approved method) — **not built yet**;
- hosting that meets the hospital's security, residency and backup requirements — **the production backend is not built**.

HIS integration is **not** essential.

**Explicitly outside the pilot:**
- diagnosis, triage, results, treatment or medication advice;
- insurance eligibility or coverage decisions, and negotiating charges;
- emergency admissions;
- writing to the HIS;
- any AI model that sees patient data, unless separately approved (AI stays off by default);
- WhatsApp or IVR channels, unless discovery shows they are essential (that would be new work);
- other wards and specialties;
- post-discharge follow-up.

## 4. Discharge variant (if chosen instead)

**Included:**
- planned discharges on one ward;
- a discharge coordinator, or the nurse-in-charge, owns the family's "what are we waiting for" request;
- department status entered as a checklist;
- the family is updated when status changes and confirms when they have left.

**Needed from discovery first:**
- who owns discharge (register `OWN-02`);
- whether one owner can realistically chase all the departments;
- the departments' sign-off steps;
- how the final bill and TPA final approval are communicated.

**Product gap to resolve before a pilot:**
- If each department must own its own sub-task, AskNone needs parallel tasks under one family request. **That does not exist today** and would be new platform work. Decide it only with evidence.

## 5. Success metrics

**Rule:** no improvement is predicted. Stage B compares the pilot with a baseline measured in the same hospital before the pilot, using the same definitions. If no baseline can be measured, report the pilot numbers descriptively and do not claim an improvement.

| Metric | Definition | AskNone measures today? | Baseline needed from the hospital |
|---|---|---|---|
| Time to staff acceptance | Request created → a person accepts | **Yes** (`time_to_accept`, median and p90) | Usually not recorded. Use a manual sample from observation, or call logs |
| Time to first response | Created → first staff reply to the family | **Yes** (`time_to_first_staff_reply`) | Manual sample |
| Time to resolution | Created → resolved by staff | **Yes** (`time_to_resolve`) | Registers or complaint logs, if timestamped |
| Overdue requests | Open past their deadline | **Yes** (`overdue_open`, per team) | Needs the hospital's own deadlines first |
| SLA breaches | Requests that missed any deadline | **Yes** (`sla_breached`, `breach_rate`) | Only meaningful once the deadlines are the hospital's |
| Escalation rate | Requests escalated up the chain; reassigned within the team | **Yes** (`escalated_up_chain`, `reassigned_within_team`) | Escalations today are usually informal; ask supervisors for an estimate |
| Family confirmation rate | Resolved requests the family confirmed | **Yes** (`confirmation_rate`) | Not recorded anywhere today, typically |
| Reopened requests | The family said "no, not resolved" | **Yes** (`reopened`, `reopen_rate`) | None |
| Staff workload | Open and handled requests per team and person | **Yes** (`workload`, `open_by_team`) | Staff time is **not** measured by AskNone. Use a time-and-motion sample or a staff survey |
| Repeated requests | The same open request raised again by the family | **Partly**: duplicates merged (`repeat_requests_suppressed`) | Count of repeat calls or desk visits from observation |
| Unstaffed requests | Created when nobody on the team was on duty | **Yes** (`unstaffed_on_creation`) | Roster coverage |
| Data unavailable | Family asked for information AskNone could not read | **Yes** (`data_unavailable_requests`) | None |
| Admission or discharge turnaround | Advice to admit → bed; discharge order → patient leaves | **No**: needs hospital timestamps | HIS or register timestamps |
| Complaints about communication | Grievances in the pilot area | **No** | Hospital grievance register |
| Staff time spent on data entry | Minutes per status update | **No** | Observation sample during the pilot |
| Family experience | Short structured question at closure | **No** (would be a new feature) | Hospital's existing feedback, if any |

Metrics come from `scripts/ops_report.py`. It reads counts and durations only, never message text (ADR-013).

## 6. Preconditions for Stage B (each needs an owner and a sign-off)

| Precondition | Owner at the hospital | Status at AskNone |
|---|---|---|
| Written agreement covering data processing, confidentiality, liability and termination | Management, legal | Not started |
| Privacy assessment under applicable law (for example India's DPDP Act, 2023): consent, purpose, retention, deletion | Legal / data protection | Not started; **get qualified legal advice** |
| IT security review, hosting and data-residency decision | IT head | **Production backend not built** (`BACKEND_ARCHITECTURE_AND_IMPLEMENTATION_PLAN.md`, ADR-014) |
| Staff identity: OIDC provider configured and accounts bound to people | IT head | Built and tested with a test provider; **no hospital configured** |
| Patient/family sign-in channel | IT, management | **Not built** for production (no SMS provider) |
| Clinical-governance sign-off: emergency wording, the red-flag list, what is never said, incident process | Clinical governance | The keyword list is **not clinically validated** |
| The hospital's configuration (teams, routing, deadlines, chain, roster) approved by two named people | Admin, Gov | The mechanism is built (ADR-010) |
| Baseline measurement completed | Operations | Not started |
| Staff trained; fallback to the existing process agreed | Nursing, operations | Not started |
| Exit criteria and a stop rule (for example any safety incident pauses the pilot) | Management, Gov | To be agreed |

## 7. Indicative timeline

None is given until the preconditions in §6 have named owners. Stage A (synthetic, configured) takes days to weeks of AskNone effort after discovery. Stage B depends on the hospital's approvals and on the backend work in §6.
