# Clinical review request: when an unanswered post-discharge check-in is raised to the care team

> **STATUS: PENDING — Clinical stakeholder approval required.**
> Nothing in this document is clinically approved. The software tests listed in §9 show that the code does what it says; they are **not** clinical validation. All timings, teams and priorities below are invented for two **fictional** hospitals and must be replaced by the reviewing hospital's own.

**For:** a qualified clinical representative of a prospective design-partner hospital (e.g. the head of nursing or the discharge/after-care lead).
**Prepared:** 17 Dec 2026, from the code on branch `feat/synthetic-hospital-env` (change made on 17 Dec 2026 during demo preparation).
**What we are asking:** whether the new timing is safe and appropriate (§7), and the decisions in §8.

---

## 1. Background: what a "check-in" is in AskNone

After discharge, AskNone sends the family a short message on fixed days (the hospital's follow-up days; in the fictional hospitals: days 1, 3, 7 and 30 after discharge for Hospital B, days 3, 7 and 30 for Hospital A). The English message is:

> "Day {day} check-in: how are you feeling? A short update is fine, like symptoms, medicines taken or your wound. I can't assess it myself, but a nurse will call you if you mention a concern." followed by the standard emergency instruction.

What happens to the family's reply (unchanged by this review item):

| Family reply | What AskNone does |
|---|---|
| Contains a danger sign (e.g. breathlessness, chest pain, unconscious) | Emergency instruction **immediately** and an **URGENT** request to the urgent team. Rules only, no AI, no waiting. |
| Reports a concern (e.g. fever, wound swelling) | **HIGH** request to the care team (Hospital B: Care navigation, accept within 30 min; Hospital A: OPD nursing, 45 min). The check-in is marked *escalated*. |
| Says all is well | Recorded verbatim as the patient's report; check-in *completed*. AskNone does not assess it. |
| **No reply** | Handled by the rule in this document: after a waiting period the check-in is marked **missed** and a **HIGH** request goes to the care team. |

**This review is only about the last row: how long AskNone waits for an answer before telling the care team.**

## 2. Previous behaviour (before 17 Dec 2026)

A check-in was marked *missed* on the first scheduler run on which:

```
due date + 1 day  <  today          (dates compared as calendar days in UTC)
```

The waiting period was measured from the **due date**, not from when the family was actually asked.

- If the check-in was sent on its due date (the normal case), the family had about 1–2 days to answer.
- If the check-in was sent **late** (for example, the scheduler had not run, or a staff member owned the conversation so AskNone held the message back), the due date was already in the past, so the check-in was marked missed on the **very next** scheduler run, possibly **minutes** after the family received it, before they could reasonably answer.

This was observed in rehearsal on fictional data: day-3 and day-7 check-ins (due 4 and 8 Dec) were sent on 15 Dec at 10:46 IST and reported *missed*, with a HIGH request opened for the care team, on the next run 45 minutes later.

## 3. Current behaviour (since 17 Dec 2026)

A check-in is marked *missed* on the first scheduler run on which:

```
max(due date, date the check-in was sent) + 1 day  <  today          (calendar days in UTC)
```

The waiting period is now measured from **the later of the due date and the day the family was actually asked**. For an on-time check-in nothing changes. For a late check-in the family now gets the same waiting period as everyone else.

## 4. Exact timing rules, from the code

| Rule | Where | Value |
|---|---|---|
| When a check-in is sent | `asknone_hospital/workflow.py`, `run_followups` | On the first scheduler run on or after its due date (`due ≤ today`), unless a staff member currently owns the conversation (then it is held and retried on the next run) |
| When it is marked missed | same function | First scheduler run with `max(due, sent day) + 1 day < today`. Because the comparison is on whole calendar days (UTC, i.e. the day changes at **05:30 IST**), the effective wait after sending is **between about 24 and 48 hours**, depending on the time of day it was sent and on when the scheduler next runs |
| What "sent day" is | `_prompted_day` in `workflow.py` | The date stamped on the check-in when it was sent (`Store.set_followup(..., now=)`), in the scheduler's coordination time; if missing, the due date (the old behaviour) |
| What happens when missed | `raise_system_event(..., "missed_followup")` | A request "Day N check-in (due …) was not answered" |
| Who receives it, priority, deadline (fictional values) | hospital manifests | Hospital B: **Care navigation**, **HIGH**, accept within **4 h**. Hospital A: **OPD nursing**, **HIGH**, accept within **6 h**. If not accepted, it escalates (B: Duty manager, then COO; A: Medical superintendent, then Hospital administrator) |
| How often the scheduler runs | `scripts/worker.py` | Every 60 s by default when the worker is running. **In the demonstration no worker runs**; the presenter runs it manually from the staff console. A hospital deployment must run it continuously |
| Follow-up days | manifest `followup_days` | B: 1, 3, 7, 30; A: 3, 7, 30 (fictional) |

## 5. Why the change was made

Reporting a check-in as "missed" minutes after it was sent is wrong: the family has not had a chance to answer, the care team receives a HIGH-priority request that is not true ("was not answered"), and staff may call a family who is about to reply. It also creates false alarms that can teach staff to ignore missed-check-in requests. The original test (`test_missed_followup_is_detected_and_stays_open_until_resolved`) already expressed the intended rule — "no answer for more than a day" after asking — and the old code only matched it when the check-in was sent on time.

**The trade-off:** a check-in that was sent late now reaches the care team as *missed* about one to two days **after it is sent**, where before it reached them almost immediately. When the delay was long (e.g. the day-3 check-in sent on day 14), the care team now hears about the silence later than under the old rule.

## 6. Example scenarios (fictional)

Times in IST; assume the scheduler runs continuously.

| # | Situation | Previous behaviour | Current behaviour |
|---|---|---|---|
| A | Discharged 1 Dec. Day-3 check-in due 4 Dec, sent 4 Dec 09:00. No reply. | Missed on 6 Dec at 05:30 (≈ 44 h after sending) | **Same** |
| B | As A, but sent 4 Dec 23:00 (after 18:30 UTC, i.e. still 4 Dec in UTC) | Missed 6 Dec 05:30 (≈ 30 h) | **Same** |
| C | Day-3 check-in due 4 Dec, but it was held back because a nurse owned the chat until 5 Dec 15:00; sent 5 Dec 15:00 | Missed 6 Dec 05:30 (≈ 14 h after sending: the due date, not the sending, started the clock) | Missed 7 Dec 05:30 (≈ 38 h after sending) — **about one day later** |
| D | Scheduler was not running for 10 days (outage). Day-3 check-in due 4 Dec first sent 15 Dec 10:46 | Missed **on the next run, minutes later** (observed: 45 min) | Missed 17 Dec 05:30 (≈ 43 h after sending) — **about 1.8 days later than before** |
| E | Family replies "fever and the wound is swollen" 2 hours after any check-in | HIGH request immediately | **Same** (unaffected) |
| F | Family replies "he is breathless" at any time | Emergency instruction + URGENT immediately | **Same** (unaffected) |

Scenario D is where the change matters most: under the old rule the care team was alerted at once (but with a false "not answered"); under the new rule the care team is alerted only after the family has had a day to answer, so the total time from the **due date** to an alert grows by the length of the outage plus about two days.

## 7. Questions for the clinical reviewer

Please answer each; "not acceptable" with a reason is a useful answer.

1. **Is the new rule safe and appropriate?** Is it acceptable that an unanswered check-in is raised to the care team only after the family has had **about 24–48 hours** to answer, measured from when they were actually asked?
2. **Late check-ins.** When a check-in goes out late (scenarios C and D), should the waiting period start when it is sent (current), at the due date (previous), or should a late check-in be handled differently — e.g. raised to the care team **at once** without waiting, or both sent and raised?
3. **Waiting period.** Is "more than one calendar day" the right length for each check-in day (1, 3, 7, 30)? Should earlier check-ins (day 1, day 3) have a shorter waiting period than later ones?
4. **Patient risk level.** Should the waiting period depend on the patient (e.g. high-risk procedures, elderly patients living alone, cardiac or post-operative patients)? Who would set that, and from which record?
5. **Day boundary.** The day currently changes at 05:30 IST (UTC midnight), so the effective wait varies by time of day. Should it be a fixed number of hours instead (e.g. "24 hours after sending")?
6. **Who receives it and how fast.** Is a missed check-in correctly a **HIGH**-priority request to the after-care team (fictional: Care navigation / OPD nursing) with **4–6 hours** to accept? Should it go to someone else, and what should that person do (call the family, call the alternate contact, other)?
7. **Message wording.** The check-in says "a nurse will call you if you mention a concern". Is that a commitment your hospital can honour, and within what time?
8. **Repeated silence.** Should two missed check-ins in a row, or silence on day 1, trigger a different response?

## 8. Decisions requiring hospital approval

| # | Decision | Current fictional value | Owner (to be confirmed) |
|---|---|---|---|
| D1 | Waiting period before "missed" (start point and length) | From the later of due date and sending; > 1 calendar day (UTC) | Clinical lead / head of nursing |
| D2 | Handling of late (held-back or delayed) check-ins | Same waiting period as on-time ones | Clinical lead |
| D3 | Follow-up days after discharge | B: 1, 3, 7, 30 · A: 3, 7, 30 | Clinical lead per specialty |
| D4 | Team, priority and accept deadline for a missed check-in | B: Care navigation, HIGH, 4 h · A: OPD nursing, HIGH, 6 h | Nursing / operations |
| D5 | Escalation chain if nobody accepts | B: Duty manager → COO · A: Medical superintendent → Hospital administrator | Operations |
| D6 | Check-in wording (English and Hindi) and the "nurse will call you" commitment | As in §1 (Hindi unreviewed, see `HINDI_LANGUAGE_REVIEW.md`) | Clinical lead + language reviewer |
| D7 | How often the scheduler must run in production, and who is alerted if it stops | Worker every 60 s; no alert if it stops | IT / operations |

Until these decisions are made, the timing is a **software default for fictional hospitals only**.

## 9. Relevant tests and their results

All run on 17 Dec 2026 on the final tree that was committed; synthetic data; these prove the software behaves as described, **not** that the behaviour is clinically right.

| Test | What it checks | Result |
|---|---|---|
| `tests/test_demo_polish.py` `MissedCheckinWindow.test_overdue_checkin_is_not_missed_minutes_after_it_was_sent` | An overdue check-in sent on 15 Dec is not reported missed 45 min later; it stays *prompted* | PASS |
| `…MissedCheckinWindow.test_it_is_missed_after_a_full_day_without_an_answer` | Not missed 1 day after sending; missed 2 days after sending | PASS |
| `tests/test_journey_stages.py` `test_missed_followup_is_detected_and_stays_open_until_resolved` | On-time check-in (4 Dec) missed on 6 Dec; HIGH request to the after-care team; escalates if nobody accepts; stays open | PASS (unchanged test) |
| `…test_due_checkin_is_prompted_and_patient_report_is_recorded_verbatim` | Check-in sent once per date; the reply is recorded verbatim | PASS |
| `…test_concerning_checkin_reply_escalates_to_a_nurse` | Danger sign → URGENT; concern → after-care team | PASS |
| `…test_followup_prompt_never_talks_over_a_human` | No check-in is sent while staff own the conversation | PASS |
| Full suite | `python -m unittest discover -s tests` | Ran 855 tests, OK on the final tree (17 Dec 2026) |
| Browser (real Chrome, fictional Hospital B) | Two scheduler runs 45–60 min apart: check-ins are posted; **no** spurious "missed follow-up" request appears (it did before the change) | PASS |

**Reviewer sign-off (to be completed by the hospital):**

| Name | Role | Decision (approve / approve with changes / reject) | Date | Notes |
|---|---|---|---|---|
| | | | | |
