# Design Partner Criteria

How to choose AskNone's first hospital design partner from the 3–5 hospitals met during discovery (`HOSPITAL_DISCOVERY_STRATEGY.md`).

No hospital has been approached or selected. This document names no hospitals: candidates are chosen only after a target geography is decided and real conversations have taken place.

## 1. What a design partner is, and is not

**A design partner:**
- gives us time (a sponsor, a few staff interviews, perhaps an observation visit);
- shares process knowledge and documents (with no patient data);
- reviews our configuration and demo against their reality;
- considers a controlled pilot if the evidence supports one.

**In return, AskNone offers:**
- a product shaped around their workflow;
- no cost during discovery and the synthetic-data stage;
- honest reporting of what works and what does not;
- the option, never the obligation, to pilot.

**It is not:**
- a sale, an endorsement or a reference customer;
- permission to use their name, logo or data;
- a commitment to a pilot.

Record what is agreed in a short, non-binding letter of intent. Do not use the hospital's name publicly without written permission.

## 2. Must-haves (any "no" rules a hospital out as the *first* partner)

| # | Criterion | How to check |
|---|---|---|
| M1 | **A named sponsor** with authority across departments (administrator, COO, medical superintendent or operations head) who has personally described the coordination problem with examples | Their own words in the interview notes, not inferred |
| M2 | **The problem exists here.** At least 2 specific, recent examples of requests needing several departments that stalled, were dropped at a handover, or generated complaints | Interview notes; artefacts seen |
| M3 | **Multi-department coordination** in admission, insurance or discharge. Several desks are involved, not one person doing everything | Process walk-through |
| M4 | **Willing to share process knowledge** (rosters, escalation matrix, checklists) and to have 2–4 staff interviewed | They agree to the next meetings |
| M5 | **No requirement for real patient data or HIS access before a synthetic demonstration** | Explicit agreement on step 1 |
| M6 | **A clinical-governance or quality contact** is reachable before any pilot | Name of the role |

## 3. Scoring (only for hospitals that pass all must-haves)

Score each 1–5 from evidence in interview notes. Write the evidence next to the score.

| # | Criterion | Weight | 1 = | 5 = |
|---|---|---|---|---|
| S1 | Pain severity: frequency × impact (complaints, delays, staff time, revenue) | 3 | Occasional inconvenience | Daily, measurable, discussed at management level |
| S2 | Sponsor engagement | 3 | Polite interest | Sponsor has given us their own time and opened doors to others |
| S3 | Workflow fit with a narrow first pilot (admission and insurance, or discharge) | 2 | The pain is elsewhere (purely clinical, or an HIS problem) | The pain sits squarely in a pilot workflow |
| S4 | Pilot feasibility: staff-entered status is acceptable; an identity provider or a simple staff login is possible; IT is cooperative | 2 | Integration needed first; IT resistant | Staff entry acceptable; IT engaged |
| S5 | A baseline can be measured (registers, HIS timestamps, complaint logs) | 2 | Nothing recorded | Timestamps already exist |
| S6 | Accessibility: travel distance, language, and the staff's time to meet | 1 | Hard to reach | Easy, regular access |
| S7 | Learning value: representative of hospitals we want to serve | 1 | Unusual | Typical of the target segment |
| S8 | Governance readiness: grievance SOP, escalation matrix, quality team | 1 | None | Documented and active |

Maximum 75. Don't treat the score as a decision. Use it to make the discussion explicit. A hospital with lower scores but a strongly engaged sponsor (S2) often beats a "perfect" hospital with a lukewarm one.

### Red flags
- The only interest is in AI or chatbots, not in ownership or follow-through.
- They expect clinical triage or medical advice from the product.
- They want a sales demo only and won't let us talk to front-line staff.
- Real patient data is offered informally, outside any approval process.
- The sponsor is about to leave, or the hospital is mid-way through an HIS migration.
- They expect performance guarantees.

## 4. Smaller hospital or large multispecialty hospital?

| | Smaller hospital (roughly 50–150 beds, often closer to Hospital A) | Large multispecialty (roughly 300+ beds, often closer to Hospital B) |
|---|---|---|
| **Advantages** | Faster decisions; the sponsor is close to the work; fewer approval layers; more manual coordination (larger relative gain); staff entry is natural because there is little to integrate | More departments, so the coordination problem is larger and more visible; dedicated coordinators, TPA and discharge teams; more likely to have measurable baselines; stronger reference value later |
| **Disadvantages** | Fewer staff, so each interview costs them more; may lack an identity provider, IT staff or a quality team; problems may be solved informally by one person; less able to fund a product later | Slower approvals (IT security, legal, quality, management); more stakeholders; existing vendors and HIS modules may compete; pilot scope tends to grow |
| **Pilot fit** | A whole-hospital pilot of one workflow is possible | One ward or one workflow only |
| **Key risk** | No governance capacity for a safe pilot | Stalls in approvals |

**Recommendation for the first partner:** a **mid-sized multispecialty hospital (roughly 100–300 beds)** that has separate admission, TPA, billing and ward teams but a short decision path, with an operations head as sponsor. This is a starting hypothesis, not a rule: it combines a visible multi-department problem with feasible approvals. If discovery shows that smaller hospitals feel the pain more and decide faster, revise it.

## 5. Finding candidates (once a geography is chosen)

1. **Choose a geography first.** One city or region, so that observation visits are practical. Record why it was chosen.
2. **Prefer warm introductions:**
   - doctors, hospital administrators, alumni networks of healthcare-management programmes;
   - hospital associations;
   - investors and advisors with healthcare portfolios.
3. **Build the list from public sources only:**
   - the hospital's own website;
   - accreditation directories (for example NABH's public list);
   - the hospital's published bed count and specialties.

   Record the source for every fact, and do not record anything that is not public.
4. **Assess each candidate against M1–M6** only after a first conversation. Public information cannot tell us about pain or sponsorship.
5. **Keep the candidate list out of this repository.** Store it in a private, access-controlled place.

## 6. Decision record (one per candidate, private)

```
Candidate code:        Geography:          Beds / type (public source + link):
Sponsor role:          Meetings held (dates, roles):
Must-haves M1–M6:      pass / fail, with evidence
Scores S1–S8:          with evidence
Red flags:
Assumption register findings (IDs confirmed / contradicted):
Proposed first workflow: admission+insurance / discharge / other
Decision:              invite as design partner / keep warm / decline
Decided by / date:
```
