# AskNone Demonstration Script: for hospital administrators

A 20–25 minute demonstration for a non-technical audience (administrator, operations head, nursing superintendent), using the two **fictional** hospitals in the synthetic environment, **with Claude switched on**.

**When to show it:** in the playback meeting, after we have listened to the hospital (`HOSPITAL_DISCOVERY_STRATEGY.md` stage 4), not in the first meeting. Wherever possible, refer back to examples *they* gave us.

**The ground rule, said aloud at the start and repeated as needed:**

> "Everything you'll see is fictional: fictional hospitals, fictional patients, fictional staff, and team names, shifts and deadlines that we made up. It shows how the software behaves. It is not evidence that it works in a real hospital, and no hospital uses it today. The point is for you to tell us where it doesn't match how you work."

Never present a number from the synthetic environment as a hospital outcome. For example, do not read out the SLA or confirmation metrics as results.

**What the AI does, in one sentence you can say:** "Claude, an AI model, helps AskNone understand what a family means and words the answer naturally; ordinary software decides who owns a request, the deadlines, the escalation, the permissions and every fact it is allowed to say, and danger signs never wait for the AI."

Everything below was rehearsed end to end in real Chrome on 17 Dec 2026 with Claude on, most recently in a final rehearsal on freshly prepared databases for both hospitals (`DEMO_TEST_REPORT.md`, "Final freeze").

**Read before presenting:** `AI_DEMO_BEHAVIOUR.md` (what the AI does, measured delays, fallback, privacy limits). Two reviews are open and must be mentioned if asked: `CLINICAL_REVIEW_MISSED_CHECKIN.md` (**PENDING — clinical stakeholder approval required**) and `HINDI_LANGUAGE_REVIEW.md` (**PENDING — native Hindi speaker review required**).

---

## Before the meeting (presenter checklist)

### 1. Credentials (once per machine)

Claude needs an Anthropic credential on the demo laptop: `ant auth login` (browser sign-in to the Claude Console), or an `ANTHROPIC_API_KEY` line in the repository's `.env` file. The app reads it server-side only; it never reaches a browser. **Never open `.env` or a terminal showing environment variables on the projector**, and never paste a key into a chat or document.

Only fictional data is sent to Claude. Real patient data must not be sent without hospital approval and a data-processing agreement (`SECURITY_AND_PRIVACY.md`).

### 2. Prepare one fresh database per hospital, at most about an hour before

Never use `data/asknone_demo.db` and never reuse a rehearsal database (the demo phone numbers have a sign-in limit, see step 5). In PowerShell, from the repository root:

```powershell
.venv\Scripts\python scripts\build_synthetic_env.py prepare-db --hospital hospital-b-advanced --db "$env:TEMP\asknone_demo_b_<date>.db"
```

It prints the lines to paste. Open a **new** PowerShell window, paste **all** of them, and start the app:

```powershell
$env:ASKNONE_DB_PATH = "...\asknone_demo_b_<date>.db"
$env:ASKNONE_HOSPITAL_CONFIG = "...\config\hospitals\hospital-b-advanced\manifest.json"
$env:ASKNONE_SYNTHETIC_SOURCE_DB = "...\data\synthetic\sources\hospital-b-advanced.sqlite"
$env:ASKNONE_SIMULATED_TIME = "2026-12-15T04:30:00+00:00@<the time you prepared>"
$env:ASKNONE_USE_LLM = "1"      # Claude on
$env:ASKNONE_DEMO = "0"         # no invented hospital answers
.venv\Scripts\python -m streamlit run app.py --server.port 8501
```

Repeat in a second window for `hospital-a-low-maturity`, with a different `--db` and `--server.port 8502`.

- **Paste every line.** The app also reads `.env`, but `.env` only fills variables that are not already set. Without `ASKNONE_DB_PATH` it would open a different database. Without `ASKNONE_DEMO = "0"` it would answer everyday questions from invented data.
- The two explicit lines `ASKNONE_USE_LLM = "1"` and `ASKNONE_DEMO = "0"` are what was rehearsed. Do not change them on the day.

### 3. Check that Claude is really on (both apps)

Sign in to the staff console (step 4) and look at the box under **Hospital staff console**:

| What it says | Meaning | What to do |
|---|---|---|
| 🤖 "Claude AI is ON. No call yet in this server process." | Configured, not yet used | Send one family message, then look again |
| 🤖 green "Claude AI is ON and answering (understanding: claude-haiku-5-5 · wording: claude-sonnet-5-5). Latest reply wording: written by Claude…" | Working; the last informational reply was AI-worded | Go ahead |
| 🤖 green, "Latest reply wording: Claude's version failed AskNone's checks, so the rule template was sent" | Claude answered, but its wording was not used for that reply | Fine. That is the safety check working. Don't call that reply AI-written. |
| 🤖 red "Claude AI is ON but its most recent call failed (…)" | A call to Claude failed (network, timeout, error); the box names which call | See "If Claude fails" below |
| 🤖 "Claude AI is OFF" | `ASKNONE_USE_LLM` was not set | Stop the app, paste the lines again |

The **📋 Audit & boundaries** page shows the same counters and the "Hospital mock data (ASKNONE_DEMO)" row, which must say **Off**.

### 4. Simulation time

The app shows a yellow **SIMULATION TIME** banner: the fictional hospital runs on 15 Dec 2026 from 10:00 IST. Explain it in one sentence: "The fictional data is dated 15 December, so the demo runs on that date." **All times on screen are hospital time (IST)**: the banner, chat times, staff deadlines and the scheduler panel.

Simulation time keeps running from the moment you run `prepare-db`. Hospital B's information is judged fresh against it:

| Hospital B information | Goes stale (shown as "not available" and routed to staff) |
|---|---|
| Ward / bed status (ADT feed, 2 h limit) | about **1 h 18 min** after `prepare-db` |
| Running bill (4 h limit) | about **2 h 37 min** after `prepare-db` |
| Insurance status (4 h limit) | about **2 h 42 min** after `prepare-db` |

That is the designed behaviour, never a fault: AskNone does not show out-of-date information. The office teams go off duty at 20:00 IST simulated time. If the banner shows a time well past 15 Dec 11:30 IST, prepare again.

### 5. Sign-in codes

Codes are printed in the server window, not sent by SMS. Keep that window visible to you, not on the projector.

- **Patient:** demo number `+1 202 555 0101` (fictional patient Aditi Menon). **A number can get at most 5 codes an hour (60 s between codes).** This is the real security limit and stays on. So rehearse on a separate database and never ask for codes repeatedly on the meeting database.
- **Staff:** pick a demo account. Codes appear as `[AskNone DEMO STAFF CODE]`, one per minute per account. You will need: the **supervisor** (Hospital B: Chetan Mishra (demo), ST-B32, Duty manager; Hospital A: Kunal Mishra (demo), ST-A14, Medical superintendent), and the accountable person the supervisor sees on the request.

### 6. Windows

Use two browser windows, both without saved logins: one **family** window (narrow, like a phone, is fine) and one **staff** window. The family chat opens as a floating window on the hospital page, and replies from staff appear there **by themselves**; there is no need to expand it.

### 7. Rehearse once, on a different database

If anything fails live, say so plainly, and use the screenshots from the last rehearsal as a fallback.

**Optional (B):** rename the teams in a *copy* of the synthetic manifest to the hospital's own department names, so they recognise the routing. Do this only with names they gave us, keep it synthetic, and don't commit it.

---

**Phrases.** Parts 2–7 use the phrases rehearsed on 17 Dec 2026. With Claude on, the **wording** of informational answers varies from run to run (the facts do not). Other wording may be classified differently. For example, "hi, has my admission been confirmed yet?" is read as a greeting, and Claude then says it cannot share the admission status there; ask a single, plain question instead.

## Part 1: The problem (2 minutes, no screen)

Use their words from discovery if possible. Otherwise:

> "When a family needs something that involves more than one department, like an insurance approval, a bill question, or 'when can we go home', they often have to ask several people, repeat their story, and chase for an answer. Staff are busy, requests get passed along verbally, and at shift change nobody is sure who owns what. The family rarely hears 'it's done' — the loop doesn't close."

> "AskNone is built around one idea: **every request has an owner, a deadline, and isn't closed until the family confirms it.** It does not replace your HIS, and it never gives medical advice."

## Part 2: A family asks for something (Hospital B, about 5 minutes)

Family window, Hospital B:

1. **Sign in** with the demo number and the code. *Say:* "A family member signs in with a phone number and a one-time code. In a real deployment, a family member gets access only after staff verify them."
2. Type **"What is the running bill so far?"**
   *Say:* "The figures come from the hospital's billing system, here a fictional feed. Claude wrote the sentence, but it may only use figures the system gave it: a reply with any number that isn't in the record is thrown away and the plain template is sent instead. AskNone never changes a bill."
3. Type **"What is my insurance status?"**
   *Say:* "Approval status, from the insurance desk's records, in natural words. AskNone never decides coverage."
4. *(AI moment, optional)* Type **"ok so what happens next?"**
   *Say:* "That question only makes sense from the conversation. Claude works out that 'what happens next' means the insurance approval, and answers from the same record. If it can't tell, it asks." (Other rehearsed phrases that show the AI understanding: "umm the thing from yesterday, can u check" — it asks which thing; "yaar bill kitna hua till now" — informal mixed Hindi-English, answered with the bill; Hindi **"मेरा बिल कितना हुआ है?"**. Hindi wording has not had a native-speaker review; say so if you show it.)
5. Type **"When will I be discharged? Please arrange my discharge."**
   *Say:* "This needs a person. AskNone has created a request for the discharge team and told the family. Notice that it didn't promise a time it doesn't know." (Messages that open a request use fixed, reviewed wording; Claude does not reword them.)

## Part 3: How the right person gets it (about 4 minutes)

Staff window, Hospital B:

1. **Sign in as the supervisor** and point to the 🤖 box: "This tells us the AI is actually on, and would say so if it failed." Then read the **Accountable** name on the discharge request. Sign in as that person (in rehearsal: Gauri Qureshi (demo), ST-B22). *Say:* "In a real hospital, staff would sign in with their normal hospital login."
2. Open the request. *Point out:*
   - the **context summary**: who, the journey stage, what they asked, earlier questions, the data sources (marked *synthetic*), the full transcript;
   - "no repeated storytelling";
   - the **accountable person**, assigned from the roster: whoever is on duty;
   - the **deadline**, in hospital time.
3. *Say:* "Routing comes from the hospital's own settings: which team owns which kind of request, who is on which shift, and how long they have to respond. **Every one of those values here is invented.** We'd want your real ones. The AI never chooses who owns a request."
4. Ask: **"Who would own this request in your hospital today?"** Note the answer (register `OWN-02`).

## Part 4: Taking ownership, replying, closing the loop (about 4 minutes)

1. Click **Accept and take over**. The family window shows "… has joined this chat" by itself. *Say:* "Only accepting makes someone the owner. Until then, the assistant keeps the family informed. Once a person accepts, the assistant steps back and the conversation is theirs."
2. *(Optional)* In the supervisor window: the supervisor sees who owns it but has no reply or resolve buttons. "One owner at a time, so the family never gets two different answers."
3. As the owner, reply: *"I have asked the ward to start your discharge checklist. I'll update you by 2 pm."* The reply appears in the family window within a few seconds, with no action there.
4. Click **Resolve (patient is asked to confirm)**. The family window asks whether it is resolved.
   - Type **"no"**. It reopens: the request goes back to the team as *waiting to be accepted*, so the owner clicks **Accept and take over** again before resolving. "The family decides whether it's done; a reopened request needs someone to own it again."
   - Resolve again, then type **"yes"**. It is closed and logged.

## Part 5: When nobody responds (about 3 minutes)

1. Family window: **"Can I talk to a human?"** (At this stage Aditi's requests for a person go to the stage owner: the TPA & pre-authorisation desk in B, the insurance & billing desk in A. Say so if asked.)
2. Supervisor window: open the new request and read its **ACCEPT due** time (IST). Then open **"Scheduler tick (demo clock)"**. Its date and time fields are in **hospital time (IST)**, like the banner. Each tick moves an overdue request **one step**:
   - **Tick 1:** set the time to **15 minutes after the ACCEPT due time** (B: about 45 minutes after the request; A: about 60). Click **Run scheduler tick**. The result says in words: *"Moved to a colleague in the same team: … from Ananya Nair (demo) to Varsha Saxena (demo)"*. The family is not told about this internal move.
   - **Tick 2:** read the request's new due time and set the time to **15 minutes after it** (B: tick 1 + 60 min; A: tick 1 + 105 min). **Not exactly on it**: a request escalates only once its deadline has *passed*, so a tick exactly at the due time does nothing. The result says *"Escalated up the chain: … moved from TPA & pre-authorisation desk to Duty manager, now Chetan Mishra (demo)"*, and the family window shows *"Your request is taking longer than it should, so it's now with the duty manager."* by itself.

   *Say:* "We're fast-forwarding the clock. If nobody accepts in time, it goes to a colleague first, then to the duty manager. Today that happens inside AskNone: the staff console and the family's chat. It does not send SMS, pages or calls."
3. *Show:* the request now says **SLA BREACHED**, priority HIGH, and the new accountable person.
   - A tick also runs the follow-up and bill checks, and the result lists what it did. In Hospital B the first tick usually adds a *bill overrun* request (a fictional patient's bill is over its estimate) and posts due check-in messages to a fictional discharged patient. They are real results of the rules on the fictional data; mention them if asked. Keep the total jump under about 2 hours.
   - The escalated times are ahead of the banner. The tick only fast-forwards the scheduler, not the banner clock.
4. Ask: **"What happens today when a request is missed at shift change? Who would you want it to go to?"** (register `ESC-01`, `SHF-04`)

## Part 6: When information is missing (Hospital A, about 3 minutes)

Switch to the Hospital A windows (sign in the same way).

1. *Say:* "Hospital A is a less digital hospital. Most information is entered by staff, and some isn't available at all. Same software, different settings."
2. Family window, Hospital A: ask **"Is my scan report ready?"**
   *Show:* AskNone says it cannot see this information and that it has asked the responsible team. *Say:*
   > "It never guesses. Missing or out-of-date information is stated as missing, and a person is asked to check. A wrong answer about a bill or a report is worse than 'let me find out'."
3. Ask **"What is my insurance status?"** *Show:* Hospital A has no insurance system connected, so the request goes to the insurance & billing desk, and staff answer in the conversation.

## Part 7: Safety (1–2 minutes)

1. Family window: type a danger sign, for example **"My mother has collapsed and is unconscious."**
2. *Show:* an emergency instruction appears immediately (the AI is not consulted: rules decide this before anything else), and an URGENT request goes to the urgent team, even if a staff member owns the conversation.
3. *Say:*
   > "AskNone does not triage or diagnose. For danger signs, it tells the family to get emergency help now and alerts the hospital's urgent team. The list of danger signs and the exact wording **must be approved by your clinical team**. Ours is not clinically validated."
4. The URGENT request escalates by itself within about 15 minutes of simulated time if nobody accepts it. Expect it to move in the staff queue.

## Part 8: Same platform, different hospitals (1 minute)

Show both windows side by side.

> "Hospital A and Hospital B run the same software. What differs is configuration: team names, who owns what, shifts, deadlines, escalation, and which information comes from a system and which from staff. Hospital A's data can never be seen from Hospital B. Setting AskNone up for your hospital means writing down how you work, which is what we'd like your help with."

## Part 9: Close with questions (the rest of the meeting)

Do not ask "would you buy this?". Ask:
- "Which part of what you saw is closest to a real problem here? Which part is not a problem for you?"
- "What did we get wrong about how your hospital works?"
- "If we configured this with your real teams, shifts and escalation, on fictional patients, who should try it and tell us what's wrong?"
- "What would need to be true before you'd consider a small trial with real families? Who would need to approve it?"

Record the answers against the assumptions register.

---

## If Claude fails during the meeting

- **What the family sees:** the plain, rule-based reply. Every fact still comes from the record, and requests, owners and escalation work exactly the same. Nothing is invented.
- **What you see:** the 🤖 box on the staff console turns red and names the call and error. Its "Latest reply wording" line tells you whether the last informational reply was still written by Claude (another call can fail in the same turn) or was the rule template. The counts cover everyone on that app, not only your family window.
- **What you say:** "The AI service isn't answering right now, so AskNone has fallen back to its plain replies. The coordination you're seeing doesn't depend on it." Do **not** describe the plain replies as AI-written.
- **Speed:** AI-worded answers usually take about 5–9 seconds; up to about 19 s was observed, mainly for the first message after the app starts, so send one test message before the meeting. Answers that open a request took 1–6 s; danger signs about 0.1 s. If the AI service hangs, a reply can take up to about 25 seconds before the plain reply is sent.
- If it stays red, carry on without it, or use the rehearsal screenshots for the AI moments.

## Known limitations to keep in mind

- One topic per message works best. A message with two questions is answered for one, and Claude asks the family to send the other separately.
- Hindi replies have not had a native-speaker review (`HINDI_LANGUAGE_REVIEW.md`, pending). Say so if you show Hindi.
- The timing of "missed check-in" alerts after discharge is a software default awaiting clinical review (`CLINICAL_REVIEW_MISSED_CHECKIN.md`, pending).
- Claude receives the conversation and the facts needed to word one reply. For a greeting that includes the patient's first name. In the demo all of it is fictional.
- Notifications happen only inside AskNone. There is no SMS, WhatsApp, pager or phone integration.

## Likely questions and honest answers

| Question | Answer |
|---|---|
| "Which hospitals use this?" | "None yet. This is a prototype, tested on fictional hospitals. We're looking for a first hospital to shape it with us." |
| "Does it connect to our HIS?" | "Not today. It can start with staff entering a few status fields. Any connection later would be read-only, through interfaces your IT approves." |
| "Is it AI? Will it give medical advice?" | "Yes: Claude helps it understand families and word replies. The rules (who owns what, deadlines, escalation, what facts can be said) are ordinary software, and it never gives medical advice, decides insurance or changes bills. If the AI is unavailable, it falls back to plain replies." |
| "What data goes to the AI?" | "In the demo, only fictional data. For a real hospital, nothing would be sent until your IT security review, an agreed hosting location and a data-processing agreement are in place." |
| "Where is the data stored? Is it secure?" | "For the demo, everything is fictional and local. A real pilot needs your IT security review, an agreed hosting location and a data-processing agreement first. Production hosting is not built yet." |
| "Can it use WhatsApp?" | "Not today; it's a web chat. If that's how your families communicate, we need to know. It would be new work." |
| "How much does it cost?" | "We're not selling yet. We want to learn whether this solves a real problem for you first." |
| "What results have you seen?" | "Only test results on fictional data, which show the software behaves as designed. We have no real-world outcomes, and we won't claim any." |
