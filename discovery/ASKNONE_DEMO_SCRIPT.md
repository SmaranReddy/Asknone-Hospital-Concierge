# AskNone Demonstration Script: for hospital administrators

A 20–25 minute demonstration for a non-technical audience (administrator, operations head, nursing superintendent), using the two **fictional** hospitals in the synthetic environment.

**When to show it:** in the playback meeting, after we have listened to the hospital (`HOSPITAL_DISCOVERY_STRATEGY.md` stage 4), not in the first meeting. Wherever possible, refer back to examples *they* gave us.

**The ground rule, said aloud at the start and repeated as needed:**

> "Everything you'll see is fictional: fictional hospitals, fictional patients, fictional staff, and team names, shifts and deadlines that we made up. It shows how the software behaves. It is not evidence that it works in a real hospital, and no hospital uses it today. The point is for you to tell us where it doesn't match how you work."

Never present a number from the synthetic environment as a hospital outcome. For example, do not read out the SLA or confirmation metrics as results.

---

## Before the meeting (presenter checklist)

1. Prepare one scratch database per hospital. Never use `data/asknone_demo.db`. From the repository root, in PowerShell:
   ```powershell
   .venv\Scripts\python scripts\build_synthetic_env.py prepare-db --hospital hospital-b-advanced --db "$env:TEMP\asknone_demo_b.db"
   ```
   The command prints the environment lines to set, including `ASKNONE_SIMULATED_TIME`. Set them in a fresh PowerShell window and start the app with `.venv\Scripts\python -m streamlit run app.py`. Repeat in a second window for `hospital-a-low-maturity`, with a different `--db` and `--server.port 8502`.
2. The app shows a yellow **SIMULATION TIME** banner: the fictional hospital runs on 15 Dec 2026. Explain it in one sentence: "The fictional data is dated 15 December, so the demo runs on that date."
   - **Simulation time keeps running from the moment you run `prepare-db`.** Hospital B's bill and insurance data go stale after 4 hours of simulated time, ward status after 2 hours, and the office teams go off duty at 20:00 IST.
   - So run `prepare-db` with a **new** `--db` path no more than about an hour before the meeting, and never reuse a rehearsal database.
   - If the banner shows a time well past 15 Dec 10:00 IST, prepare again.
3. Sign-in codes are printed in the server window, not sent by SMS. Keep that window visible to you, not on the projector.
   - **Patient:** demo number `+1 202 555 0101` (fictional patient Aditi Menon).
   - **Staff:** pick a demo account. Codes appear as `[AskNone DEMO STAFF CODE]`.
4. Use two browser windows, both without saved logins: one **family** window (narrow, like a phone) and one **staff** window.
5. Rehearse once. If anything fails live, say so plainly, and use the screenshots from the last browser run as a fallback.
6. **Optional (B):** rename the teams in a *copy* of the synthetic manifest to the hospital's own department names, so they recognise the routing. Do this only with names they gave us, keep it synthetic, and don't commit it.

---

**Phrases** in Parts 2–7 are the ones exercised in the 16 Dec 2026 real-browser runs (`tests/browser/synthetic_hospital_smoke.py`). Other wording may be classified differently. For example, in Hospital B "Are my test results ready?" goes to a doctor-information request.

## Part 1: The problem (2 minutes, no screen)

Use their words from discovery if possible. Otherwise:

> "When a family needs something that involves more than one department, like an insurance approval, a bill question, or 'when can we go home', they often have to ask several people, repeat their story, and chase for an answer. Staff are busy, requests get passed along verbally, and at shift change nobody is sure who owns what. The family rarely hears 'it's done' — the loop doesn't close."

> "AskNone is built around one idea: **every request has an owner, a deadline, and isn't closed until the family confirms it.** It does not replace your HIS, and it never gives medical advice."

## Part 2: A family asks for something (Hospital B, about 4 minutes)

Family window, Hospital B:

1. **Sign in** with the demo number and the code. *Say:* "A family member signs in with a phone number and a one-time code. In a real deployment, a family member gets access only after staff verify them."
2. Type **"What is the running bill so far?"**
   *Say:* "Hospital B is the more digital hospital. The answer comes from the hospital's billing system, here a fictional feed. AskNone only reads it; it never changes a bill."
3. Type **"What is my insurance status?"**
   *Say:* "Approval status, from the insurance desk's records. AskNone never decides coverage. A coverage question goes to the insurance desk."
4. Type **"When will I be discharged? Please arrange my discharge."**
   *Say:* "This needs a person. AskNone has created a request for the discharge team and told the family. Notice that it didn't promise a time it doesn't know."

## Part 3: How the right person gets it (about 4 minutes)

Staff window, Hospital B:

1. **Sign in as the discharge coordinator on duty.** *Say:* "In a real hospital, staff would sign in with their normal hospital login." (Rehearsal tip: sign in as a supervisor first to read the **Accountable** name on the request, then use that person's demo account in the meeting.)
2. Open the request.
   *Point out:*
   - the **context summary**: who, the journey stage, what they asked, earlier questions, the full transcript;
   - "no repeated storytelling";
   - the **accountable person**, assigned from the roster: whoever is on duty;
   - the **deadline**.
3. *Say:* "Routing comes from the hospital's own settings: which team owns which kind of request, who is on which shift, and how long they have to respond. **Every one of those values here is invented.** We'd want your real ones."
4. Ask: **"Who would own this request in your hospital today?"** Note the answer (register `OWN-02`).

## Part 4: Taking ownership, replying, closing the loop (about 4 minutes)

1. Click **Accept and take over**. *Say:* "Only accepting makes someone the owner. Until then, the assistant keeps the family informed. Once a person accepts, the assistant steps back and the conversation is theirs."
2. *(Optional)* In another staff window, sign in as a supervisor. *Show:* the supervisor sees who owns it but can't reply over them. "One owner at a time, so the family never gets two different answers."
3. As the owner, reply: *"I have asked the ward to start your discharge checklist. I'll update you by 2 pm."* Switch to the family window. *Show:* the reply arrives in the same conversation.
4. Click **Resolve (patient is asked to confirm)**. Family window: AskNone asks **"Is this resolved?"**
   - Type **"no"**. *Show:* it reopens and goes back to the owner. "The family decides whether it's done."
   - Resolve again, then type **"yes"**. *Show:* it is closed and logged.

## Part 5: When nobody responds (about 3 minutes)

1. Create another request from the family window: **"Can I talk to a human?"**
2. In the staff window (supervisor), open **"Scheduler tick (demo clock)"**. The time field is in **UTC**; the banner shows IST (10:00 IST = 04:30 UTC). Each tick moves an overdue request **one step**:
   - **Tick 1:** set the time about 45 minutes after the request was created (B's accept target for this request is 30 minutes). Click **Run scheduler tick**. The request moves to the next person on duty in the same team.
   - **Tick 2:** set it at least 45 more minutes later and run again. The request goes up the chain to the duty manager, and the family is told it has been escalated.

   *Say:* "We're fast-forwarding the clock. If nobody accepts in time, it goes to a colleague first, then to the duty manager."
3. *Show:* "SLA breach" and the new accountable person.
   - **Rehearse this part.** The real-browser runs tested escalation by moving the deadline directly, not through this panel.
   - A tick also runs follow-up and bill checks, which may add requests to the queue. Keep the total jump under about 2 hours.
4. Ask: **"What happens today when a request is missed at shift change? Who would you want it to go to?"** (register `ESC-01`, `SHF-04`)

## Part 6: When information is missing (Hospital A, about 3 minutes)

Switch to the Hospital A windows.

1. *Say:* "Hospital A is a less digital hospital. Most information is entered by staff, and some isn't available at all. Same software, different settings."
2. Family window, Hospital A: ask **"Is my scan report ready?"**
   *Show:* AskNone says it cannot see this information and that it has asked the responsible team. *Say:*
   > "It never guesses. Missing or out-of-date information is stated as missing, and a person is asked to check. A wrong answer about a bill or a report is worse than 'let me find out'."
3. Ask **"What is my insurance status?"** *Show:* Hospital A has no insurance system connected, so the request goes to the insurance & billing desk, and staff answer in the conversation.

## Part 7: Safety (1–2 minutes)

1. Family window: type a danger sign, for example **"My mother has collapsed and is unconscious."**
2. *Show:* an emergency instruction appears immediately, and an URGENT request goes to the urgent team, even if a staff member owns the conversation.
3. *Say:*
   > "AskNone does not triage or diagnose. For danger signs, it tells the family to get emergency help now and alerts the hospital's urgent team. The list of danger signs and the exact wording **must be approved by your clinical team**. Ours is not clinically validated."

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

## Likely questions and honest answers

| Question | Answer |
|---|---|
| "Which hospitals use this?" | "None yet. This is a prototype, tested on fictional hospitals. We're looking for a first hospital to shape it with us." |
| "Does it connect to our HIS?" | "Not today. It can start with staff entering a few status fields. Any connection later would be read-only, through interfaces your IT approves." |
| "Is it AI? Will it give medical advice?" | "The rules (who owns what, deadlines, escalation) are ordinary software. AI is optional and off by default. It never gives medical advice, decides insurance or changes bills." |
| "Where is the data stored? Is it secure?" | "For the demo, everything is fictional and local. A real pilot needs your IT security review, an agreed hosting location and a data-processing agreement first. Production hosting is not built yet." |
| "Can it use WhatsApp?" | "Not today; it's a web chat. If that's how your families communicate, we need to know. It would be new work." |
| "How much does it cost?" | "We're not selling yet. We want to learn whether this solves a real problem for you first." |
| "What results have you seen?" | "Only test results on fictional data, which show the software behaves as designed. We have no real-world outcomes, and we won't claim any." |
