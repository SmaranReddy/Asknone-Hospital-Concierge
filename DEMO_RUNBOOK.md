# Demo runbook

For the person presenting AskNone to a hospital from an iPad. No technical knowledge needed.

You need: the web address, the **presenter** account, and the **visitor** account if someone else will try it.

## Say this first

> "Everything here is synthetic: the hospital, the patients and their medical histories, the staff. The demo clock is simulated. AskNone is not connected to any hospital system, and it is not used for care."

The yellow **DEMO · SYNTHETIC DATA** badge stays on every screen.

## 15 minutes before

1. On the iPad, open Safari, go to the address and sign in as **presenter**. You land on the AskNone front page. Tap **Demo control** at the top. (Menu hidden there? Tap **»** at the top left.)
2. Open **Reset the hospital**, tick the box, tap **Reset the hospital**.
3. Check the three boxes at the top: data fresh for about **85 min**, background worker **Running**, AI wording as you expect.
4. Tap **Start this scenario**.
5. Open two more Safari tabs at the same address and tap **Demo control** in each. In one tap **Patient: Kenisha Zieme**. In the other tap **Staff member on this request** (available once a request exists, after step 2). Keep the first tab as your control panel.
6. Set the iPad not to sleep (Settings › Display & Brightness › Auto-Lock), and turn on Do Not Disturb.

## Demo 1: Insurance claim rejected (8 to 10 minutes)

Tap **Next** once per step, then show the tab that changed. The patient tab updates by itself within a few seconds.

| Step | What happens | What to say |
|---|---|---|
| 1 | The family asks about insurance; AskNone answers from the insurance feed | "No call, no staff time." |
| 2 | They report a rejected claim; a request opens with a named owner | "It didn't answer. It found the person responsible." |
| 3 | The coordinator accepts; the AI goes quiet | "Only a person accepting pauses the AI." Show the staff tab: the summary and the whole conversation are there. |
| 4, 5 | The coordinator replies; the family writes again | "One chat. The AI does not talk over a person." |
| 6 | The request goes to Billing for a missing document | "A new department, and the family repeats nothing." |
| 7, 8 | Billing accepts and replies | |
| 9 | Billing marks it resolved | "Resolved is not closed. We ask the family." |
| 10 | The family says yes | "Now it is closed, and logged." |
| 11 | The supervisor's view | Tap **Supervisor**, then open **Insights** and **Audit & boundaries**. |

You can also do a staff step by hand in the staff tab. The panel notices and carries on.

## Demo 2: Danger signs (3 minutes)

Choose **Danger signs while a person owns the chat** and tap **Start again**. A person already owns the chat when the father's chest pain is reported. The emergency instruction still appears at once, and an urgent request goes to the rapid response doctor.

Say: "The emergency wording comes from fixed rules, not from the AI. A hospital's clinicians must review the danger-sign list before real use." **Never** say it is clinically validated.

## Demo 3: A worried family (6 minutes)

Choose **A worried family**. The wife of an admitted patient signs in with her own number. AskNone asks for his member ID and date of birth before it shows anything. One request goes from the ward nurse to the consultant, and she never repeats herself.

## Demo 4: Going home (6 minutes)

Choose **Going home**. The coordinator sees what is outstanding: the doctor's approval, the final bill, the claim. The doctor approves the summary, and only then can the family see it. In the supervisor tab, **Patients › Discharges** shows the same patient.

## Demo 5: Nobody picked it up (4 minutes)

Choose **Nobody picked it up**. A request from early this morning was missed and AskNone escalated it by itself. The supervisor reassigns it. It can be played **once per reset**.

## The patient's history (2 minutes)

As **Supervisor**, open **Patients** and search for a name, for example Waelchi. **Coordination** shows requests, owners and every handoff. The other tabs show the recorded history: visits, conditions, medicines, measurements, reports. Say: "This part is a synthetic medical record, read-only. AskNone shows it to staff and does not interpret it. The family chat and the AI never receive it."

For the whole hospital, open **Insights** and **Operations**.

## Letting someone try it themselves

1. They open the address on their own device and sign in as **visitor**. They land on the AskNone front page and can chat straight away. They never see the control panel.
2. To open a patient's record they tap **Sign in** at the top, type a demo number and tap **Send code**. **+1 202 555 0108** (Basil Luettgen) works well: the AI answers. In some other patients' chats a person is already in charge, so the AI stays quiet.
3. In your control panel open **One-time codes for a visitor…**, tap **Refresh codes** and read the code aloud. No text message is sent.
4. Good questions: "How much is my bill so far?", "What is my insurance status?", "I want to talk to someone".

Ask them not to type real names or medical details.

## If something goes wrong

| You see | Do this |
|---|---|
| "Demo data stays fresh for" is low or **Expired** | Reset the hospital |
| "This step did not work" | Tap **Try again**. If it fails again, reset and start again |
| You want to start over halfway through a scenario | Reset the hospital first. **Start again** alone leaves the half-finished request open in the staff list |
| A tab looks frozen or says it is connecting | Reload it. The control panel keeps its place. Patient and staff tabs may need opening again from the panel |
| "Please sign in to the demonstration again" | Sign in again; access lasts 12 hours |
| "Too many attempts" at sign-in | Wait 10 minutes, or use mobile data instead of the shared Wi-Fi. Sign in as presenter **before** you hand out the address |
| Background worker **Not running** | Carry on; the scenarios still work. Tell the technical contact afterwards |
| AI wording **Failing** | Carry on: replies use fixed wording |
| The page does not open | Try the iPad's own mobile data (hospital Wi-Fi often blocks sites), then call the technical contact |

Have a backup plan: a screen recording made on the iPad beforehand.

## Afterwards

Reset the hospital, then tap **Sign out of the demonstration**.

## Do not claim

That AskNone is connected to a hospital system, clinically validated, certified or compliant, in use at a hospital, or that the figures show real results.
