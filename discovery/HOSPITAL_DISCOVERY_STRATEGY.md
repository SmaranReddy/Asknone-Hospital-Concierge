# Hospital Discovery Strategy

Status: preparation document, 16 Dec 2026. No hospital has been contacted yet, and nothing here has been validated by a hospital.

Companion documents in this folder:

| Document | Use it for |
|---|---|
| `HOSPITAL_INTERVIEW_GUIDE.md` | Questions per stakeholder, with follow-ups that ask for real examples |
| `HOSPITAL_ASSUMPTIONS_REGISTER.md` | Every hospital-specific assumption in the Hospital A and B configurations, and how to check each one |
| `DESIGN_PARTNER_CRITERIA.md` | How to choose the first design partner |
| `INITIAL_PILOT_PROPOSAL.md` | A narrow first pilot, its preconditions, and what it would measure |
| `ASKNONE_DEMO_SCRIPT.md` | A 20-minute demonstration for an administrator, using the synthetic hospitals |
| `HOSPITAL_OUTREACH_TEMPLATES.md` | Introductory emails, meeting requests, follow-ups |

## 1. What we are trying to learn

We are not selling a validated product. We have a working prototype built on our own assumptions about how hospitals coordinate patient and family requests. The purpose of discovery is to find out where those assumptions are wrong.

By the end of discovery we should be able to answer, with evidence from at least 3 hospitals:

1. **Is the problem real and painful?** When a family raises an issue that needs more than one department, does it reliably reach someone who owns it? Do loops stay open? What does that cost the hospital: complaints, staff time, delayed discharges, bad reviews, accreditation findings?
2. **Who feels the pain, and who would pay for a fix?** Front-line staff, the operations head, the medical superintendent, patient relations, or nobody in particular.
3. **How do hospitals coordinate today?** Phone, WhatsApp groups, registers, the hospital information system (HIS), walking over to a desk. Who owns a request, and how does anyone know it is still open?
4. **Which workflow is the best first target?** Admission and insurance pre-authorisation, or discharge (see `INITIAL_PILOT_PROPOSAL.md`).
5. **What would a pilot need?** Approvals, data access, identity, privacy and clinical-governance steps, and who signs each.
6. **Is there one hospital willing to work with us** as a design partner, giving time and access in exchange for influence over the product, at no cost to them during discovery and a synthetic-data demonstration.

Questions we are **not** trying to answer yet: pricing, contract terms, a full rollout, or HIS integration engineering.

## 2. What we can honestly say about AskNone today

Use this wording, and avoid stronger claims.

| Say | Do not say |
|---|---|
| "We have a working prototype that we have tested on fictional hospitals with fabricated patients." | "Our platform is proven", "hospitals use it", "it reduces discharge delays by X%". |
| "The coordination rules are deterministic code. AI is optional and only helps with wording and understanding. It never makes permission, clinical or operational decisions." | "AI handles your patients." |
| "It does not diagnose, triage, advise on treatment, decide insurance coverage, or change bills. Those always go to a person." | "It answers medical questions." |
| "It does not replace your HIS. It would read from it only through approved interfaces, and could start with staff typing information in." | "It integrates with your HIS" (no real integration exists). |
| "Every team, shift, deadline and escalation step in the demo is our guess. We want to learn yours." | "This is how hospitals work." |

**Verified in engineering, not in a hospital.** Ownership, acceptance, escalation, shift rosters, family confirmation, and stating missing data as missing have all been exercised in automated tests and real-browser runs on synthetic data (`TEST_REPORT.md`, 16 Dec 2026). That shows the software behaves as designed. It does not show the design fits a real hospital.

**Not available.** Production patient sign-in (no SMS provider), a configured staff identity provider, any real HIS connection, an HTTP API, and a production backend. A real pilot depends on these (see `INITIAL_PILOT_PROPOSAL.md` §6).

## 3. Discovery approach

### Principles
- **Process before product.** Spend the first meeting on their process. Show the demo only in a later meeting, or at the end if they ask.
- **Ask about the last time, not "usually".** "Tell me about the last family complaint that involved billing and the ward" gives real data. "How do complaints usually go?" gives the official process.
- **See the artefacts.** Registers, WhatsApp group screenshots (with patient details removed), escalation matrices, shift rosters, discharge checklists, TPA query logs, complaint registers.
- **Observe where possible.** Half a day at an admission desk or a discharge counter shows more than any interview. Ask for this only after trust exists, and never record or photograph patients.
- **Listen for disconfirmation.** We need a list of what we got wrong. If a meeting confirms everything we believed, we probably asked leading questions.
- **No patient data.** We do not need, request or accept identifiable patient information during discovery. If someone offers it, decline and ask for a de-identified example or a verbal description.

### Stages

| Stage | What happens | Time per hospital | Output |
|---|---|---|---|
| 0. Preparation | Choose a target geography, build a list of 10–15 candidate hospitals, find warm introductions | 1–2 weeks overall | Candidate list with how we know each |
| 1. First conversation | 45–60 minutes with the operations head or administrator (see §4). Process questions only. | 1 meeting | Interview notes, a pain-point hypothesis, names of the next people to meet |
| 2. Workflow interviews | 30–45 minutes each with 2–4 people who do the work: nursing, admission and discharge, billing and TPA | 1–2 visits | Filled assumptions register, process maps |
| 3. Observation (optional) | Shadow an admission or discharge desk for 2–4 hours, with permission | 1 visit | Timed observations of hand-offs and waits |
| 4. Playback | Show them what we heard (process map, pain points, the assumptions we got wrong), then a short demo configured with **their** team names on synthetic data | 1 meeting | Confirmation or correction; interest in a design partnership |
| 5. Design-partner decision | Agree scope and roles in writing (non-binding) | 1 meeting | Design-partner letter of intent, or a clear no |

Aim for 3–5 hospitals through stage 2. Choose one design partner after stage 4 (`DESIGN_PARTNER_CRITERIA.md`).

## 4. Target stakeholders, in priority order

| Priority | Stakeholder | Why first or later |
|---|---|---|
| 1 | **Hospital administrator / operations head / COO** | Owns cross-department problems, can open doors, and is the most likely sponsor. First meeting. |
| 2 | **Nursing superintendent or ward coordinator** | Most family requests during a stay land on nurses. They know the real ownership gaps and the shift-handover reality. |
| 3 | **Admission and discharge coordinators** | They live the two candidate pilot workflows every day. |
| 4 | **Billing and insurance (TPA) desk** | Pre-authorisation and final-bill clearance are the most likely sources of delay and family anxiety. |
| 5 | **IT head / HIS administrator** | Decides what data can ever be read, and how. Important before a pilot, not for the first meeting. |
| 6 | **Clinical governance / patient safety / quality (often the NABH coordinator, if the hospital is accredited)** | Must approve safety boundaries, emergency wording, and what never goes to families. Required before any pilot. |

Optional and valuable: a patient-relations or front-office lead; one or two families of recently discharged patients, contacted only through the hospital and with its consent.

## 5. Meeting logistics

- **Two people from AskNone if possible:** one asks, one takes notes. Ask permission before recording audio; default to notes only.
- **Notes template per interview:** date, hospital (code name in shared files), role (not the person's name in shared files), what they described, the specific examples, artefacts seen, assumptions confirmed or contradicted (by register ID), and follow-ups promised.
- **Storage:** keep interview notes out of this repository. Store them in a private, access-controlled folder. Do not put hospital names or staff names in git.
- **Thank-you note within 24 hours** with a 3-line summary of what we heard, so they can correct it.

## 6. How we will decide what we learned

After each hospital, update one row per hospital in a summary sheet:

- top 3 pain points, in their words, with an example for each;
- who owns family requests today, and where ownership breaks;
- assumptions confirmed, contradicted or unknown (register IDs);
- severity: how often it happens, and what it costs them (time, complaints, revenue, accreditation);
- a sponsor (a named role) and their stated interest level, quoted, not inferred.

**Signals that the problem is real:** examples come quickly and specifically; they have already tried to fix it (a WhatsApp group, a coordinator post, a register); a senior person spends their own time on it; it shows up in complaints or audits.

**Signals that it is not, or not for us:** "it's handled"; no examples; the pain is purely clinical (outside our scope); the fix they want is an HIS change.

Treat "we need this" from one enthusiastic person as one data point, not validation.

## 7. Risks and how to handle them

| Risk | Mitigation |
|---|---|
| The hospital hears a sales pitch and becomes polite rather than honest | Open with "we are early and want to learn how you work; we may have it wrong" |
| Discussion drifts into clinical AI | Restate the boundaries: no diagnosis, triage or treatment advice; emergencies always go to people |
| Asked for real patient data or an HIS connection early | Explain that the first step is a synthetic demonstration; a real pilot needs their approvals first |
| Data-privacy concern | We need no patient data for discovery. A pilot would need a written data-processing arrangement and their IT and legal approval under applicable Indian law (for example the Digital Personal Data Protection Act, 2023). Get qualified legal advice; do not offer legal opinions. |
| Over-promising a timeline | Give no pilot date until the preconditions in `INITIAL_PILOT_PROPOSAL.md` §6 have owners |
