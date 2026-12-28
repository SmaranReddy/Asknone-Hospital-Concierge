# Demo runbook

For the person presenting AskNone to a hospital from an iPad. No technical knowledge needed.

You need: the web address, the **presenter** account, and the **visitor** account if someone else will try it.

## Say this first

> "Everything here is synthetic: the hospital, the patients and their medical histories, the staff. The demo clock is simulated. AskNone is not connected to any hospital system, and it is not used for care."

The yellow **DEMO · SYNTHETIC DATA** badge stays on every screen.

## 15 minutes before

1. On the iPad, open Safari, go to the address and sign in as **presenter**. You land on the hospital page with the AskNone button at the bottom right, as **Imroze** (ADR-023). The chat opens on a simulated 2022 visit (ADR-025). For the presenter's panel add `?view=app` to the address. (Menu hidden there? Tap **»** at the top left.)
2. Open **Reset the hospital**, tick the box, tap **Reset the hospital**.
3. Check the three boxes at the top: data fresh for about **85 min**, background worker **Running**, AI wording as you expect.
4. Tap **Start this scenario**.
5. Open two more Safari tabs at the same address with `?view=app` at the end. In one tap **Patient: Kenisha Zieme**. In the other tap **Staff member on this request** (available once a request exists, after step 2). Keep the first tab as your control panel.
6. Set the iPad not to sleep (Settings › Display & Brightness › Auto-Lock), and turn on Do Not Disturb.

## Demo 1: Insurance claim rejected (8 to 10 minutes)

Tap **Next** once per step, then show the tab that changed. The patient tab updates by itself within a few seconds.

| Step | What happens | What to say |
|---|---|---|
| 1 | The family asks about insurance; AskNone answers from the insurance feed | "No call, no staff time." |
| 2 | They report a rejected claim and ask for a person; a request opens with a named owner | "They asked for a person, and it found the one responsible." |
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

Choose **A worried family**. The wife of an admitted patient signs in with her own number. AskNone answers her questions at once, the bill included, without asking for an ID (`ASKNONE_RELATIVE_ID_CHECK=off`, for made-up patients only). She then asks to talk to someone, and one request goes from the ward nurse to the consultant, and she never repeats herself.

## Demo 4: Going home (6 minutes)

Choose **Going home**. The family asks to talk to someone about the discharge. The coordinator sees what is outstanding: the doctor's approval, the final bill, the claim. The doctor approves the summary, and only then can the family see it. In the supervisor tab, **Patients › Discharges** shows the same patient.

## Demo 5: Nobody picked it up (4 minutes)

Choose **Nobody picked it up**. A request from early this morning was missed and AskNone escalated it by itself. The supervisor reassigns it. It can be played **once per reset**.

## Symptoms, without a handover (2 minutes)

In a patient chat, type "I have a headache" or "my knee hurts". AskNone names the department and offers a free time; "yes" books it and "thank you" ends the chat. No staff request opens. Spelling mistakes are fine. Then type "should I take a painkiller?": it does not advise, and offers the doctor.

Staff get a request only for danger signs, or when the person asks for someone or says yes to "Would you like me to pass this to …?". **Never** say the symptom list is clinically reviewed. It is not.

## The patient's history (2 minutes)

As **Supervisor**, open **Patients** and search for a name, for example Waelchi. **Coordination** shows requests, owners and every handoff. The other tabs show the recorded history: visits, conditions, medicines, measurements, reports. Say: "This part is a synthetic medical record, read-only. AskNone shows it to staff and does not interpret it. The family chat and the AI never receive it."

For the whole hospital, open **Insights** and **Operations**.

## Letting someone try it themselves

1. They open the address on their own device and sign in as **visitor**. They land on the hospital page and can chat straight away as **Imroze**, by tapping the AskNone button at the bottom right. Each opening of the page has its own chat (ADR-025), but all are the same patient, so bookings are shared and nobody should type real details. They never see the control panel.
2. The page has no other sign-in. To show another patient's chat, the presenter opens it from the control panel.
3. Good questions: "Need an OPD appointment", "I have ear pain", "no, Wednesday is not possible", "I want to talk to someone". Also "same problem", "something new", "what medicine did I take last time?". Apart from that one simulated 2022 visit Imroze has no hospital record, so AskNone says it cannot see a bill or a report until a journey has started.

   **Scripted chat with cards (ADR-027).** Start the app with `ASKNONE_SITE_CHAT=script`. It needs no Claude credits. The lines to say are in `tests/site_script_lines.py`. **−** hides the chat and keeps it; **×** ends it, and the next one starts fresh.

   **Simulated journeys (ADR-026).** Book the visit, then press the buttons above the message box, or type the same thing ("I've paid"). Ask questions at any point.

   | Say this first | Journey |
   |---|---|
   | "something new", then "my ear hurts" (or throat, or blocked nose) | Medicine visit: doctor's notes, medicines, pharmacy payment, goodbye |
   | "same problem" | Sinus surgery: insurance or self-payment, tests, admission, discharge, bill, two check-ups |
   | "there is a hole in my eardrum" | Eardrum repair, two check-ups |
   | "I can't hear properly" | Cochlear implant, three check-ups over six months |

   With **Cashless** or **Aarogyasri** a person has to approve: press "Is it approved yet?" and an insurance officer joins, approves and hands back. Say to the client that everything here is invented.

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
