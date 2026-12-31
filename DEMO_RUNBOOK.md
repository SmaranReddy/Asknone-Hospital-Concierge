# Demo runbook

Two demonstrations exist. **Part A** is the patient website, chat and staff dashboard of MAA ENT Hospitals, on a laptop. **Part B** is the older coordination demo on an iPad.

# Part A: MAA ENT Hospitals (website, chat, staff dashboard)

> **SYNTHETIC DEMO DATA — NOT REAL PATIENT RECORDS.** The patients, doctors, staff, hours, bills and questions-and-answers are invented. Nothing is connected to a hospital system. Never type a real person's name, number or details.

## A1. Set up a laptop (once, about 10 minutes)

Install [Python 3.11 or newer](https://www.python.org/downloads/), [Git](https://git-scm.com/downloads) and [PostgreSQL 15 or newer](https://www.postgresql.org/download/). The demo uses PostgreSQL's programs only: it starts a private server of its own and never touches an existing one. No database file has to be copied.

```powershell
git clone https://github.com/SmaranReddy/Asknone-Hospital-Concierge.git
cd Asknone-Hospital-Concierge
git checkout feat/asknone-intelligence-reporting
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements-backend.txt
```

Already cloned: `git fetch`, `git checkout feat/asknone-intelligence-reporting`, `git pull`, then the `pip install` line again.

macOS or Linux: `python3 -m venv .venv` and `.venv/bin/python` instead (written for it, not tested there).

## A2. Start

```powershell
.venv\Scripts\python scripts\hospital_demo.py --at 10:05
```

This one command creates the database, runs the migrations, loads the synthetic data, starts the application and prints the addresses. Wait for the box that starts with "SYNTHETIC DEMO DATA".

| | Address |
|---|---|
| Hospital website and chat | http://127.0.0.1:8800/h/maa-ent-hospitals |
| Staff dashboard | http://127.0.0.1:8800/staff |
| AskNone Intelligence | http://127.0.0.1:8800/staff#/intelligence |
| Second hospital | http://127.0.0.1:8800/h/sunrise-ent-clinic |

| Command | Use it for |
|---|---|
| `--at 10:05` | **Presenting.** A new database whose clock starts at 10:05 today, so the clinic is open and the queue is full at any time of day |
| no option | Real time. Keeps its data between starts |
| `--fresh` | Real time, new empty start |
| `--port 8900` | Port 8800 is taken |
| `--no-history` | A new database without the 75 generated days that Intelligence reports on |

- **Start it again on the morning of the presentation.** "Today" is filled when the demo starts, for that day only. On a Sunday the clinics are closed.
- Every `--at` is a new start: what was done before is not in it.
- Ctrl+C stops everything. If the window was closed another way, the next start can stay at "Starting the private database" for a minute or two. Let it finish. Data and generated passwords are in `%LOCALAPPDATA%\AskNone\hospital-demo`, outside the repository. Older databases stay there until that folder is deleted.
- Use `127.0.0.1`, not `localhost`: on Windows it is noticeably faster.

**Setting it up by hand** (own PostgreSQL server): `scripts\backend_db.py bootstrap`, then `upgrade` (`MULTI_TENANCY.md` §6), then `.venv\Scripts\python scripts\seed_hospital_demo.py`, then the API. The seed can run any number of times.

## A3. Sign in

Staff and administrators enter a user ID and a password. That is all: no code, no other window.

> **PUBLIC DEMO-ONLY CREDENTIALS.** Everybody can read them in the public repository. They open synthetic demo accounts on this computer and nothing else. Never use these accounts or this password for a real hospital or anywhere else. Production refuses to start with password sign-in.

**Password for all of them: `AskNone-Demo-2026`**

| User ID | Role | Shows |
|---|---|---|
| `platform-admin` | Platform Super Admin | Administration screens, **AskNone platform**: hospitals and administrators, **no patient** |
| `maa-admin` | Hospital Super Admin, MAA ENT | Administration screens: employees, roles, departments, **no patient** |
| `sunrise-admin` | Hospital Super Admin, Sunrise ENT | The same for the second hospital |
| `maa-reception` | Receptionist | Every patient without clinical details; registration, appointments, queue |
| `maa-doctor` | Doctor, Dr. Arvind S | The full patient overview of their own patients, reports, prescriptions, queue, booking |
| `maa-nurse` | Nurse | Clinical details of own department, prescriptions read-only, queue |
| `maa-billing` | Billing | Bills, no clinical details |
| `maa-supervisor` | Supervisor | All requests, activity figures |
| `maa-coordinator` | Care coordinator | Follow-up requests, patients in their care |
| `maa-approver` | Access approver | Access requests, no patient |
| `maa-ear-doctor` | Doctor, Dr. Nandhini Raj | Their own patients only |
| `maa-throat-doctor` | Doctor, Dr. Farooq Basha | Their own patients only |
| `sunrise-reception` | Receptionist, second hospital | Its own three patients |
| `sunrise-doctor` | Doctor, second hospital | Its own three patients |
| `sunrise-approver` | Access approver, second hospital | Access requests, no patient |
| `relief-reception` | Receptionist at both | Chooses a hospital after signing in |
| `maa-ceo` | Executive | **Intelligence** for the whole hospital, billing by month; no patient, no figures per employee; doctors are named in visit figures |
| `maa-gm` | General Manager | Intelligence for the whole hospital, with workload by employee |
| `maa-operations` | Operations Manager | The same without billing |
| `maa-billing-head` | Department Head, Billing | Intelligence for the billing department only |
| `maa-finance` | Finance Head | Billing figures and bills |
| `maa-hr` | HR Manager | Employees, access and administration figures |
| `sunrise-supervisor` | Supervisor, second hospital | All requests of the second hospital |
| `sunrise-ceo` | Executive, second hospital | The same as `maa-ceo`, with the figures of the other hospital |

- **Where:** staff at `http://127.0.0.1:8800/staff`. Administrators at `http://localhost:8510`, after starting the administration screens in a second PowerShell window:

  ```powershell
  $env:ASKNONE_BACKEND_URL = "http://127.0.0.1:8800"
  .venv\Scripts\python -m streamlit run admin_app.py --server.port 8510 --server.address 127.0.0.1 --server.headless true --theme.base light --theme.primaryColor "#0b4db5"
  ```

- **Hospital or platform:** the choice above the form only says where you want to work. The account decides what is allowed; the wrong choice is refused.
- Five wrong passwords lock a user ID for 15 minutes.
- **A new employee** gets a first password, shown once on the screen after the invitation. Patient access for them cannot be approved in this demo, because a password does not prove who somebody is.
- **A lost password** (for an own PostgreSQL server): `scripts\backend_db.py set-password --login <ID>`.

**Patients need no sign-in in this demo.** The chat opens the example patient, Mrs. Kavitha R, as soon as something about a patient is asked. **Change** in the patient card takes another one. To show the sign-in with a one-time code instead, start with `--patient-codes`; the code appears in the window where the demo runs. The paperclip and the microphone only say that they are not part of the demonstration.

| Patient (website) | Type after **Change** |
|---|---|
| Mrs. Kavitha R, the main example | opens by herself (`+1 312 555 0101` or UHID `ENT0345678`) |
| 23 others | `+1 312 555 0102` … `0124` |

## A4. The demonstration (10 to 12 minutes)

Two browser windows side by side: the website, and the dashboard signed in as **maa-reception**. A second staff role can sign in in another tab.

| Step | Do | Say |
|---|---|---|
| 1 | Open the website. The chat is open and shows **Online** | "Online is the real state of the service." |
| 2 | Type *"I want to book a follow-up for my sinus problem."* | "The assistant understands and shows the patient." |
| 3 | The card shows Mrs. Kavitha R, ENT0345678 | "In real use the patient proves who they are first. That step is switched off for this presentation." |
| 4 | **Confirm & Proceed**, then **Nose & Sinus Care**, **Dr. Arvind S**, **today**, any time, **Confirm booking**. (Another day cannot become a visit in step 8) | "These are the doctor's real free times in the system." |
| 5 | The chat shows the reference `APT-…` | |
| 6 | Dashboard: bell, then **Appointments** | "The hospital has it at the same moment, marked as booked on the website." |
| 7 | Search `ENT0345678`, open Mrs. Kavitha R | "Reception sees who she is, not her diagnosis." |
| 8 | **Register Visit** → token; **Queue & Token** → Call, Start, Finish | "The patient gets a token, and the chat shows it." |
| 9 | Sign in as **maa-doctor**, open the same patient | The full overview: condition, allergies, medicines, timeline |
| 10 | **Documents**: release the report that waits | "Only a doctor releases a report." |
| 11 | Website: **Check Reports** | The report appears now, not before |
| 12 | Website: type *"I'd like to talk to a person"*. Dashboard: sign in as **maa-coordinator**, **Requests**, open Mrs. Kavitha R's, **Accept**, reply | "Accepting pauses the assistant. A person has the conversation." |
| 13 | Still as coordinator: **Resolve**. The patient is asked whether it is solved | "Closed only when the family says so." |

**AskNone Intelligence (5 minutes).** The 75 days before today are generated: made-up requests taken through the real services, plus made-up appointments and bills. How good or bad they look says nothing about any hospital, and the presenter should say so.

| Step | Do | Say |
|---|---|---|
| 1 | Sign in as **maa-gm**, **Intelligence** | "Every figure comes from the records behind it. Select the **i** to see how it is calculated." |
| 2 | Choose a department, then **Last 7 days** | "The page says for whom and for which days it counts." |
| 3 | **Ask**: *"Which request categories are increasing this month?"* | "It shows how it read the question. The figures come from fixed rules, not from AI." |
| 4 | *"What is the average response time this month?"* | "Two things could be meant, so it asks back instead of guessing." |
| 5 | *"What was our profit last month?"* | "It says what is not recorded, and why. It never invents a figure." |
| 6 | **Build a report**: New requests and Resolved requests, group by Department, **Show report**, **Save**, then **Excel** | "The file holds exactly the figures on the screen." |
| 7 | Sign in as **maa-supervisor**, select **New requests** | "The supervisor may open the requests behind the figure. The general manager sees the figure only." |
| 8 | Sign in as **maa-billing-head**, then as **sunrise-ceo** | "One sees one department, the other sees another hospital." |

Also worth showing:
- **Safety:** type *"I can't breathe"*. The emergency instruction comes first, also without signing in.
- **Honesty:** ask *"Do you have a swimming pool?"* It says it has no approved answer.
- **Separation:** at Sunrise ENT Clinic, `ENT0345678` is not found, and the same phone number is another person.

## A5. If something goes wrong

| You see | Do |
|---|---|
| "PostgreSQL 15 or newer was not found" | Install it, or set `ASKNONE_PG_BIN` to its `bin` folder |
| "Port 8800 is in use" | Add `--port 8900` |
| "This demo is already running in another window" | Use that window, or close it |
| "Offline" in the chat | The demo window was closed. Start it again |
| "Too many attempts" at the staff sign-in | Wait 15 minutes, use another account, or start again with `--at` |
| No code arrives in the patient chat (only with `--patient-codes`) | Wait a minute between codes; after five in an hour, use another account or start again with `--at` |
| A page says the session has ended | Sign in again; 30 minutes without use end a session |

## A6. Do not claim

- That it is connected to a hospital system, sends SMS, or is in use. It is not.
- That it is certified, clinically validated, or that any figure comes from MAA ENT. All are invented.
- That patients are shown without proving who they are in real use. That is this demonstration only.
- That sign-in is ready for production: public passwords and codes on a screen are for demonstrations only.

# Part B: the coordination demo on an iPad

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
