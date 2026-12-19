# Hospital Assumptions Register

Every hospital-specific assumption built into AskNone's two synthetic hospitals, and how to check each one with a real hospital.

**Sources** (read on 16 Dec 2026; quoted values are from these files):
- `config/hospitals/hospital-a-low-maturity/manifest.json` and `staff_directory.json`;
- `config/hospitals/hospital-b-advanced/manifest.json` and `staff_directory.json`;
- `synthetic_env/operational.py` (staffing and shift patterns);
- `asknone_hospital/staff/directory.py` (role permissions);
- `asknone_hospital/hospital_config/__init__.py` (routing rules);
- ADR-012 (roster and escalation).

**Hospital A and Hospital B are fictional.** Both manifests are marked `"approval": {"status": "demo"}`, and production refuses them. Every value below is an engineering guess. **None has been validated by a hospital.** Nothing here recommends the current values as correct: the purpose is to replace them with the hospital's real practice, or to change the product where its model does not fit.

**Priority:**
- **Critical**: patient safety, privacy, or a pilot cannot start without it;
- **High**: the workflow would be wrong without it;
- **Medium**: tuning.

**Configurable vs built in.** Most items are manifest values a hospital can change without code. Items marked **[code]** are built into the product. If a hospital's practice differs on one of those, it is a product question, not a configuration change.

**Stakeholders:** Admin = administrator or operations head; Nursing = nursing superintendent or ward coordinator; Adm/Dis = admission and discharge coordinators; Billing = billing and TPA desk; IT = IT or HIS administrator; Gov = clinical governance, patient safety or quality.

---

## 1. Departments and team names

| ID | Current AskNone assumption | Why it matters | Who validates | How | Priority |
|---|---|---|---|---|---|
| DEP-01 | A has 8 teams: Front office, OPD nursing, Insurance & billing desk, Ward nursing station, Duty doctor, Casualty (emergency), Medical superintendent, Hospital administrator. | Requests can only go to teams that exist. A wrong or missing team means requests land with the wrong people. | Admin | Organogram review; interview | High |
| DEP-02 | B has 14 teams, including separate Billing, TPA & pre-authorisation desk, Financial counselling, Discharge coordination, Care navigation, Language services, Rapid response team and Duty manager. | Larger hospitals may split or merge these differently. Some (care navigation, financial counselling) may not exist at all. | Admin | Organogram review; interview | High |
| DEP-03 | A combines insurance and billing in one desk; B separates them. | It decides who sees insurance-approval and bill requests. | Billing, Admin | Interview; observe the desk | High |
| DEP-04 | Each team has one generic contact label (e.g. "Ward sister on duty (demo)"). | Families see this text. Wrong titles erode trust. | Admin, Nursing | Review real job titles | Medium |
| DEP-05 | Teams are hospital-wide; there are no per-ward or per-floor teams. **[code: no ward dimension]** | A 300-bed hospital probably needs requests to reach *this* ward's nurse-in-charge, not every ward. | Nursing | Interview; ward list | **Critical** for an inpatient pilot |
| DEP-06 | There is no team for pharmacy, laboratory, radiology, housekeeping, dietetics or transport. Their requests go to nursing, OPD nursing or discharge coordination. | Discharge depends on pharmacy and reports. If those departments must own requests themselves, the model is wrong. | Adm/Dis, Nursing | Interview; discharge process mapping | High |

## 2. Request ownership (routing)

There are 45 request types (`routing.handoff_types`). The main assumptions:

| ID | Current AskNone assumption | Why it matters | Who validates | How | Priority |
|---|---|---|---|---|---|
| OWN-01 | **Journey-stage owners.** These are the default when a request type has no fixed team.<br>A: 1–2 Front office, 3 OPD nursing, 4–5 Insurance & billing desk, 6–7 Ward nursing station, 8 OPD nursing.<br>B: 1 Patient relations, 2 Department coordination, 3 OPD nursing, 4 Financial counselling, 5 TPA desk, 6 Ward nursing, 7 Discharge coordination, 8 Care navigation. | General requests ("I want to talk to someone", symptom reports) go to the stage owner. | Admin, Nursing | Interview: "who does a family go to at each stage?" | High |
| OWN-02 | Discharge coordination goes to the Ward nursing station in A and to Discharge coordination in B. | Who owns a discharge is central to the discharge pilot. | Adm/Dis, Nursing | Discharge walk-through; observation | **Critical** for the discharge pilot |
| OWN-03 | Pre-authorisation, enhancement and insurance follow-up go to the Insurance & billing desk (A) or the TPA desk (B). Insurance escalation is HIGH priority. | Central to the admission and insurance pilot. | Billing | Pre-authorisation walk-through | **Critical** for the admission pilot |
| OWN-04 | In A, "treatment decision" questions go to the **Insurance & billing desk**; in B, to Financial counselling. | A treatment question reaching a billing clerk may be inappropriate. It reflects an assumption that such questions are mostly about cost. | Gov, Admin | Interview | High |
| OWN-05 | Clinical questions, consent discussions and conflicting information go to the Duty doctor (A) or the Treating consultant (B). AskNone never answers them. **[the boundary is code; the team is configuration]** | Real practice may be the resident, the consultant's PA, or the nurse-in-charge first. | Gov, Nursing | Interview | **Critical** |
| OWN-06 | Patient deterioration goes to the Ward nursing station (A) or Ward nursing (B); urgent safety escalation goes to Casualty (A) or the Rapid response team (B). | Emergency routing. A wrong route is a safety risk. | Gov, Nursing | Review the rapid-response policy | **Critical** |
| OWN-07 | Family update requests go to ward nursing, at HIGH priority. | Clinical-update policy may require a doctor. | Gov, Nursing | Interview | High |
| OWN-08 | Pharmacy and transport requests go to the Ward nursing station (A) or Discharge coordination (B). | See DEP-06. | Adm/Dis | Discharge mapping | High |
| OWN-09 | When a data source is missing, stale or staff-entered, the "information request" goes to that data's owner team: in A diagnostics → OPD nursing, billing → billing desk; in B discharge → Discharge coordination. | It decides who receives "please check and tell the family" tasks. | Admin, IT | Interview; system landscape | High |
| OWN-10 | Complaints go to Front office (A) or Patient relations (B). Resolve target: 3 days (A) or 2 days (B). | Grievance SOPs (accreditation) may set different owners and times. | Gov, Admin | Grievance SOP | High |
| OWN-11 | Every request has exactly one owning team and, once accepted, one owning person. Other departments are not formally co-owners. **[code]** | Multi-department requests (discharge) may need parallel tasks rather than one owner. This is a key product question. | Admin, Adm/Dis | Ask for a multi-department example; observe | **Critical** |
| OWN-12 | Only accepting a request makes a person its owner. Creating or routing a request never does. **[code, invariant]** | Some hospitals assign a request to a named person directly; acceptance may feel like extra work. | Nursing, Admin | Interview | High |

## 3. Staff roles and permissions

| ID | Current AskNone assumption | Why it matters | Who validates | How | Priority |
|---|---|---|---|---|---|
| ROL-01 | Six roles **[code]**:<br>coordinator — sees own team's requests and acts on them;<br>doctor — coordinator rights plus review of AI drafts;<br>supervisor — every team, reassign, roster, operations;<br>auditor — read-only audit and metrics;<br>config_editor and config_approver. | Real permissions may be finer, for example a billing clerk who must not see clinical requests, or a nurse-in-charge who reassigns within the ward. | Admin, IT, Gov | Review real role matrix | **Critical** for a pilot |
| ROL-02 | Staff see a patient's record only if the patient has a request in their team, unless they are a supervisor. | Privacy: "minimum necessary" access. | Gov, IT | Policy review | **Critical** |
| ROL-03 | Supervisors in A: Medical superintendent, Hospital administrator. In B: Duty manager (24×7, 3 people), Chief operating officer. | Decides who can override and reassign. | Admin | Interview | High |
| ROL-04 | Configuration changes need a second authenticated person to approve. **[code]** | Governance of routing and SLA changes. | Admin, Gov | Interview | Medium |
| ROL-05 | Staff sign in with the hospital's identity provider (OIDC). Hospital claims never grant roles; roles come from AskNone's directory. **[code]** | The hospital may not have an identity provider, or may want role mapping from it. | IT | System landscape | **Critical** for a pilot |

## 4. Primary and backup assignment

| ID | Current AskNone assumption | Why it matters | Who validates | How | Priority |
|---|---|---|---|---|---|
| ASG-01 | A new request is assigned to the team's on-duty **primary**, then the backup. Ties go to the earliest shift start. | The hospital may prefer round-robin, a desk queue anyone can pick from, or assignment by bed or ward. | Nursing, Adm/Dis | Observe how work is picked up | High |
| ASG-02 | A missed accept moves to the next on-duty member of the same team first, then up the escalation chain. | It may be better to alert the supervisor at once. | Nursing, Admin | Interview | High |
| ASG-03 | URGENT requests skip the same-team backup and go straight up the chain. **[code]** | A safety design choice that needs Gov's approval. | Gov | Review | **Critical** |
| ASG-04 | A has 2-person office teams and 3 ward nurses; B has 2–6 per team. (`synthetic_env/operational.py`) | Synthetic staffing numbers only. | Nursing, Admin | Staffing numbers | Medium |
| ASG-05 | If nobody is on duty, the request is created **unstaffed**, no person is invented, and it escalates up the chain. | It decides night and weekend behaviour. | Admin, Nursing | Night-cover interview | High |

## 5. Shift schedules

| ID | Current AskNone assumption | Why it matters | Who validates | How | Priority |
|---|---|---|---|---|---|
| SHF-01 | **A:**<br>office teams 09:00–17:00 (primary + backup);<br>ward 08:00–20:00 (primary + backup) and 20:00–08:00 (primary only);<br>duty doctor and casualty 12-hour shifts;<br>no night cover for front office, OPD nursing or the billing desk. | Decides when requests can be accepted and what families are told at night. | Nursing, Admin | Roster review | High |
| SHF-02 | **B:**<br>office teams 08:00–20:00;<br>ward nursing three 8-hour shifts at 07:00, 15:00 and 23:00 (no backup at night);<br>consultant, rapid response and duty manager three shifts, primary only. | As above. | Nursing, Admin | Roster review | High |
| SHF-03 | Shifts are entered in AskNone's roster (the screen or the generator). There is no import from the hospital's rostering system. | Keeping two rosters is a real burden for staff. | Nursing, IT | Ask how rosters are kept | High |
| SHF-04 | An accepted request stays with its owner after their shift ends. It is not handed to the incoming shift. If its resolve deadline passes, it escalates up the chain, not to the incoming nurse. Only *unaccepted* requests move to the next on-duty team member. **[code]** | Real handover may move owned requests to the incoming nurse. This is a key shift-handover question. | Nursing | Handover walk-through | **Critical** for the inpatient and discharge pilot |
| SHF-05 | Holidays, leave and on-call rules are not modelled. | Gaps in cover. | Admin | Interview | Medium |

## 6. Escalation chains

| ID | Current AskNone assumption | Why it matters | Who validates | How | Priority |
|---|---|---|---|---|---|
| ESC-01 | A: team → Medical superintendent → Hospital administrator. | The real matrix may have a nursing supervisor or department head first. | Admin | Escalation matrix | High |
| ESC-02 | B: team → Duty manager → Chief operating officer. | As above. | Admin | Escalation matrix | High |
| ESC-03 | One chain for every request type. **[schema: one chain per hospital]** | Clinical escalation (to the HOD or medical superintendent) and financial escalation (to the billing manager) usually differ. | Admin, Gov | Escalation matrix | High |
| ESC-04 | Each escalated level gets a fixed window: 90 minutes (A) or 45 minutes (B). A NORMAL request becomes HIGH when it escalates. | Too short creates noise; too long leaves families waiting. | Admin | Interview | Medium |
| ESC-05 | An overdue request escalates automatically. Escalation is recorded and shown on the staff screen; there is no SMS, call or pager alert. **[code]** | Supervisors may never look at the screen. A real pilot may need an alert channel. | Admin, Nursing | Interview: "how do you get alerted today?" | High |

## 7. SLA durations

All accept and resolve targets are invented (`routing.handoff_types.*.accept_sla_minutes` / `resolve_sla_minutes`).

| ID | Current AskNone assumption | Why it matters | Who validates | How | Priority |
|---|---|---|---|---|---|
| SLA-01 | B's targets (accept / resolve): most NORMAL requests 240 min / 24 h; HIGH 120 min / 24 h; discharge 120 / 480 min; delay escalation 30 / 240 min; symptom report 30 / 240 min. | These decide what counts as "overdue", and so the escalation volume. | Admin, department heads | Ask for any existing turnaround standards; measure in observation | High |
| SLA-02 | A's targets are roughly 1.5× B's (e.g. NORMAL 360 min / 36 h; discharge 180 / 720 min; symptom report 45 / 360 min), assuming a smaller hospital is slower. | This assumption is unsupported. | Admin | Interview | Medium |
| SLA-03 | URGENT (critical result, patient deterioration, urgent safety escalation) is 5 min to accept, 60 min to resolve, in **both** hospitals. The safety floor is enforced in code. **[code floor]** | Emergencies must not wait for an accept at all. The patient gets the emergency instruction immediately, and the 5 minutes applies only to the staff hand-off. | Gov | Rapid-response policy | **Critical** |
| SLA-04 | Complaints: accept in 240 (B) or 360 (A) minutes, resolve in 2 days (B) or 3 days (A). | Grievance SOPs may require acknowledgement within a fixed time. | Gov | Grievance SOP | High |
| SLA-05 | Deadlines run around the clock, including nights and weekends when office teams are closed. | Requests may become overdue overnight because nobody is on duty. | Admin | Interview | High |

## 8. Urgency definitions

| ID | Current AskNone assumption | Why it matters | Who validates | How | Priority |
|---|---|---|---|---|---|
| URG-01 | Danger signs are detected by a fixed keyword and phrase list (English and Hindi). **The list is not clinically validated** (CLAUDE.md §4.3). **[code]** | Missing a real emergency, or alarming families with false positives. | Gov | Clinical review of the list; test on the hospital's own red-flag list | **Critical** |
| URG-02 | On danger signs the family immediately gets an emergency instruction, even when a person owns the conversation, and an URGENT request goes to the urgent team. **[code]** | The exact wording (call which number, go where) must be the hospital's. | Gov | Approve the wording | **Critical** |
| URG-03 | Three priorities: URGENT, HIGH, NORMAL, set per request type. **[code: `hospital_config.PRIORITIES`]** | The hospital's categories may differ. | Gov, Admin | Interview | Medium |
| URG-04 | AskNone never triages, diagnoses or interprets results. Symptom reports go to a person as HIGH. **[code]** | Required boundary; Gov must agree where it sits. | Gov | Review `SAFETY_AND_SCOPE.md` with them | **Critical** |

## 9. Data freshness

| ID | Current AskNone assumption | Why it matters | Who validates | How | Priority |
|---|---|---|---|---|---|
| FRS-01 | A's billing data counts as stale after 24 hours (a nightly export). | Showing a stale bill as current is misinformation. | Billing, IT | Ask how often the bill updates | High |
| FRS-02 | B's insurance and billing data are stale after 4 hours, inpatient status after 2 hours. | As above. | Billing, IT, Nursing | Ask about update frequency | High |
| FRS-03 | Stale or missing data is never shown. The family is told it is not available, and a staff task goes to the owner team. **[code]** | The hospital may want an "as of" value shown instead. | Gov, Admin | Interview | Medium |
| FRS-04 | Each data area comes from a configured source.<br>A: insurance, visit, inpatient and discharge are staff-entered; billing from a nightly export; diagnostics unavailable.<br>B: insurance, billing and inpatient from operational feeds; visit and diagnostics from FHIR; discharge staff-entered. | It decides what can be automated at all. | IT | System landscape | **Critical** for a pilot |

## 10. Waiting-time and billing thresholds

| ID | Current AskNone assumption | Why it matters | Who validates | How | Priority |
|---|---|---|---|---|---|
| THR-01 | A wait beyond 60 minutes (A) or 30 minutes (B) triggers a delay escalation. | It drives OPD and diagnostics delay escalations. | Admin, Adm/Dis | Ask for existing waiting standards | Medium |
| THR-02 | A bill more than 15% (A) or 10% (B) above the estimate raises a bill-overrun request to billing, at HIGH priority. | Overrun communication is sensitive. Some hospitals must inform the family at a set threshold. | Billing, Admin | Billing policy | High |
| THR-03 | AskNone never changes, waives or negotiates charges, and never decides coverage. **[code]** | Required boundary. | Billing, Gov | Confirm | **Critical** |

## 11. Patient and family communication

| ID | Current AskNone assumption | Why it matters | Who validates | How | Priority |
|---|---|---|---|---|---|
| COM-01 | Patients sign in with a phone number and a one-time code. Production patient sign-in does not exist yet: there is no SMS provider. **[code]** | The channel decides adoption. Many families in India prefer WhatsApp or a phone call. | Admin, IT | Ask how families are contacted today | **Critical** for a pilot |
| COM-02 | Family members get access only through a verified delegation from the patient, recorded by staff. **[code]** | Indian families are often the main contact. The verification process must match hospital policy on who may be told what. | Gov, Nursing | Policy on attendant information | **Critical** |
| COM-03 | The interface is a web chat, not WhatsApp, SMS or IVR. **[code]** | Families may not use a web chat. | Admin | Interview; family interviews | High |
| COM-04 | Languages: English and Hindi templates. | Regional languages may be essential. | Admin | Interview | High |
| COM-05 | Hospital information (visiting rules, food, accommodation) is empty (`null`) in both manifests, so the assistant says it does not know. | Families ask these often. | Admin | Collect the actual information | Medium |
| COM-06 | Follow-up check-ins after discharge: days 3, 7 and 30 (A); 1, 3, 7 and 30 (B). | This may overlap the hospital's own follow-up calls, or conflict with them. | Adm/Dis, Gov | Interview | Medium |
| COM-07 | AI wording is optional and off by default. Only doctor-approved clinical content reaches families. **[code]** | Gov must agree to any AI use. No patient data goes to an AI provider without an approved arrangement. | Gov, IT | Review | **Critical** |

## 12. Closure confirmation

| ID | Current AskNone assumption | Why it matters | Who validates | How | Priority |
|---|---|---|---|---|---|
| CLO-01 | When staff resolve a request, the family is asked to confirm. "No" reopens it; "yes" closes it. **[code]** | It defines "done". Some requests (a complaint closed by policy) may close without the family's agreement. | Gov, Admin | Grievance SOP; interview | High |
| CLO-02 | If the family does not reply, the request stays resolved but unconfirmed. There is no automatic closure timeout. | It affects metrics and workload. | Admin | Interview | Medium |
| CLO-03 | Returning a request to the AI keeps it open and owned. **[code]** | Staff may expect "return" to mean "done". | Nursing | Demo playback | Medium |
| CLO-04 | Open requests of the same type in the same conversation are merged (de-duplicated). **[code]** | Repeated asks are counted once. Staff must see that the family asked again. | Nursing | Demo playback | Medium |

## 13. Hospital integration

| ID | Current AskNone assumption | Why it matters | Who validates | How | Priority |
|---|---|---|---|---|---|
| INT-01 | The first pilot can run with staff entering status by hand, with no HIS connection. | It decides whether a pilot is feasible quickly. | IT, Adm/Dis | Interview; estimate the staff effort per entry | **Critical** |
| INT-02 | Any future integration is read-only, through hospital-approved interfaces (FHIR, HL7 v2, vendor API). AskNone never writes to undocumented tables. **[policy, CLAUDE.md §4.8]** | IT's trust. | IT | Discussion | **Critical** |
| INT-03 | A database holds one hospital; production refuses synthetic data sources and unapproved configuration. **[code]** | Tenant isolation. | IT | Security review | High |
| INT-04 | Current hosting is a single Streamlit process on SQLite. Production needs the planned backend (PostgreSQL, durable jobs), **which is not built**. | A real pilot with patient data needs backups, encryption and audit retention. | IT | Security questionnaire | **Critical** for a real-data pilot |
| INT-05 | Hosting location and data residency are not decided. | Likely a legal or contract requirement. | IT, legal | Ask | **Critical** for a real-data pilot |

---

## Validation log (fill in during discovery)

| ID | Hospital code | Date | Validated by (role) | Result: Confirmed / Different / Not applicable / Unknown | What is actually true | Product or config change implied |
|---|---|---|---|---|---|---|
| | | | | | | |

**Rule:** a manifest value changes only to reflect what a specific hospital has stated, and only in that hospital's own manifest. A synthetic manifest is not edited to make it look realistic.
