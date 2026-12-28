# Patient authentication (prototype)

Status: **implemented and tested in DEMO mode only.** Production SMS delivery and a hospital identity source are **not built**;
production configuration refuses to start or fails closed until both exist. Decision record: ADR-007 in `ARCHITECTURE_DECISIONS.md`.

## 1. What changed

Before: anyone could pick any patient from a dropdown, and a family member was "verified" by typing the family contact's name.
Now:

- A patient signs in with a **mobile number and a one-time code**. A server-side session gets the patient ID from the identity
  resolver. Nothing in the browser picks a patient, and no patient ID is taken from the URL, the browser or a model.
- A family member or attendant gets access only through an **explicit delegation** recorded by hospital staff: patient,
  attendant phone, name, permissions, expiry, revocation and audit. A typed name verifies nothing.
- Every patient-side read and write goes through `PatientScope`, which re-checks the session on every call.

## 2. Demo mode (the default outside production)

We have no hospital patient phone numbers and no SMS provider yet, so the product demo runs in **DEMO mode**:

| | |
|---|---|
| Accounts | 8 preconfigured demo accounts, `DEMO_ACCOUNTS` in `asknone_hospital/auth/identity.py`. They map reserved fictional numbers **+1 202 555-0101 … 0108** to the 8 synthetic patients PT-1001 … PT-1008 (in order: Aditi Menon, Kabir Sethi, Sara Iyer, Dev Malhotra, Meera Kulkarni, Arjun Rao, Farida Khan, Rahul Verma). They are never MIMIC IDs. |
| Codes | Random 6 digits (`secrets`), 5-minute expiry, single use. They are the same codes and the same rules as production. |
| Delivery | **No SMS, ever.** The demo provider refuses any number outside the fictional 555-01XX range. The code goes only to the **local demo operator**: (a) the server console (stderr, `ASKNONE_DEMO_OTP_CONSOLE=1`, on by default; this is the default channel); (b) optionally, the "🔑 Demo sign-in codes (operator)" panel in the internal staff surface, **locked** by `ASKNONE_DEMO_OPERATOR_KEY` (see below); (c) optionally a local file (`ASKNONE_DEV_OTP_OUTBOX`) for the automated browser test. |
| Patient | Still types the code into the normal sign-in form. Authentication is not bypassed. |
| Notice | "DEMO MODE — TEST IDENTITY, NOT HOSPITAL-VERIFIED" appears on the sign-in screen, the landing page, the signed-in sidebar and the operator panel. |

**Why the panel is locked.** The prototype's staff sections are not authenticated. On the local `all` surface anyone who can
open the app can reach them, through the "Hospital staff" button or as a visitor. An open code panel would therefore turn the
code into a formality. So:

- The panel is **off by default**. Codes are then only in the server console.
- It is enabled only when `ASKNONE_DEMO_OPERATOR_KEY` (12+ characters) is set. Even then it shows codes only after the operator
  types that key in the same browser session. The comparison is constant-time, and a wrong key is audited as
  `auth.demo_panel_denied`.
- It appears only in a session where **no patient is signed in**, with the surface `all` and the OTP mode `demo`. A patient
  session never renders it, even with planted session values, and neither does the patient-only surface.
- Production refuses `ASKNONE_DEMO_OPERATOR_KEY`. Signing a patient in or out clears the unlock.

Run the demo on a machine you control, bound to localhost (`--server.address 127.0.0.1`).

### Running a demo

```powershell
$env:ASKNONE_DB_PATH = "$PWD\scratch.db"
.venv\Scripts\python -m streamlit run app.py
# On the sign-in screen type +1 202 555 0101 → "Send code".
# Read the code in the server console. (Optional panel: set ASKNONE_DEMO_OPERATOR_KEY before starting, then in another tab open
# "Hospital staff: internal console" → "🔑 Demo sign-in codes" and type the key.)
# Type the code into the sign-in form.
```

To try ambiguous or inactive accounts, point `ASKNONE_DEMO_IDENTITY_FILE` at a local JSON file. It is git-ignored and must contain
fabricated numbers only:

```json
{"version": 1, "synthetic": true,
 "patients": [{"phone": "+12025550101", "patient_id": "PT-1001", "status": "active", "member_id": "AN-0000-0001", "birth_date": "1980-03-14"}]}
```

`member_id` and `birth_date` are optional, but without them that account can never pass the check in the chat (ADR-018).

The file is validated strictly. Unknown keys, real-looking numbers, IDs that are not `PT-####`, and patients that do not exist
all stop the app from starting sign-in.

## 3. Security rules (enforced in `asknone_hospital/auth/service.py`, tested in `tests/test_patient_auth.py`)

| Rule | Value |
|---|---|
| Code | 6 digits from `secrets.randbelow`; stored only as HMAC-SHA256 with `ASKNONE_AUTH_SECRET`; compared with `hmac.compare_digest` |
| Expiry / use | 5 minutes; single use; a new code supersedes the previous one |
| Wrong attempts | 5 per code, then locked (the right code no longer works) |
| Resend | 60-second cooldown; at most 5 codes per number per hour and 10 per day |
| Phone numbers | Normalised to E.164 (`auth/phone.py`); stored as an HMAC; audit records keep a masked form (`+1 ••• 01`) |
| Enumeration | Unknown numbers get the same "if this number is registered…" answer, the same cooldown and the same attempt counter. No code is sent to them. "No account", "ambiguous" and "inactive" are reported only **after** a correct code, each with a help-desk path |
| Storage | `otp_challenges`, `auth_sessions`, `patient_delegations` in SQLite. A restart cannot revive an expired, used or superseded code because challenge state is persistent |
| Concurrency | Verification runs in one `BEGIN IMMEDIATE` transaction: of concurrent verifications of one code, exactly one wins |
| Sessions | 32-byte random token (`secrets.token_urlsafe`), stored as SHA-256; 15-minute idle and 8-hour absolute expiry (configurable); logout ends the session server-side; the live-update poll does not extend the idle window |
| Attendants | Every request re-checks that the delegation is active. Revoking or expiring it ends the attendant's sessions |
| Audit | `auth.otp_requested`, `auth.otp_failed`, `auth.otp_rate_limited`, `auth.otp_delivery_failed`, `auth.no_account`, `auth.signed_in`, `auth.signed_out`, `auth.session_ended`, `delegation.created`, `delegation.revoked`, `privacy.patient_scope_denied`, `auth.demo_panel_denied`. Records never contain a code, a full phone number or a token |
| Logs and errors | No code in an application log, an error message or a page. The single exception is the demo-mode console line, for the local operator, which only exists for fictional numbers |
| Claude | Never receives phone numbers, codes or tokens (`test_no_phone_code_or_token_reaches_the_model` checks the real request bodies over a mock transport). The auth package never imports MIMIC |

### Member ID and date of birth in the chat (ADR-018, `tests/test_identity_check.py`)

Since 22 Dec 2026 a signed-in patient is never asked: their own session is enough. An attendant with `view_record` is asked for the patient's member ID and date of birth the first time a question needs the record, unless `ASKNONE_RELATIVE_ID_CHECK=off` (the hosted synthetic demo). Until both match:

- `PatientScope` returns no record fields, memory, bookings, prescriptions, requests or earlier messages, and `requester_verified()` is false;
- emergencies, symptoms, complaints, a person, hospital information and listed prices still work;
- 3 wrong answers in a session, or 6 for one patient in an hour, hand the check to staff. The right details then no longer work: the session lock lasts until a new sign-in, the per-patient limit about an hour. Staff cannot unlock the chat from the console yet;
- the typed details are masked before anything is stored, logged or sent to Claude. Audit: `auth.identity_confirmed`, `auth.identity_failed` (no values).

Synthetic details for testers. Never show them on a patient screen:

| Patient | Name (synthetic) | Member ID | Date of birth |
|---|---|---|---|
| PT-1001 | Aditi Menon | `AN-4827-1936` | 1980-03-14 |
| PT-1002 | Kabir Sethi | `AN-7391-5082` | 1968-07-02 |
| PT-1003 | Sara Iyer | `AN-2605-8417` | 1991-05-19 |
| PT-1004 | Dev Malhotra | `AN-9148-3670` | 1997-09-08 |
| PT-1005 | Meera Kulkarni | `AN-6372-0459` | 1974-02-27 |
| PT-1006 | Arjun Rao | `AN-1853-7294` | 1965-06-12 |
| PT-1007 | Farida Khan | `AN-5069-2781` | 1972-10-05 |
| PT-1008 | Rahul Verma | `AN-8416-9325` | 1959-04-23 |

## 4. Service-layer enforcement

`PatientScope(auth, store, token)` (`asknone_hospital/auth/scope.py`) is the only object the patient UI gets.

- Every method re-authenticates the token, so a logged-out, expired or revoked session fails on the next call (`AuthRequired`).
- Every conversation, handoff or patient ID passed in is checked against the session's patient. A mismatch raises `AccessDenied`
  and is audited.
- It has no staff operations: no accept, reply, resolve, memory correction or patient listing.
- `send_message` takes the role, the speaker and the delegation from the session, so the agent's verification check
  (`agent.requester_verified`) relies on the delegation, never on a typed name.
- `tests/test_patient_scope_static.py` checks the source: the patient UI modules call only `PatientScope` methods, and they do not
  import the storage layer, the MIMIC package or the agent.

Staff access and MIMIC authorisation are separate. The staff console and the MIMIC section are rendered only in sessions with no
patient signed in. MIMIC keeps its own grants file (ADR-006). MIMIC test cases have no patient sign-in.

## 5. Configuration

| Variable | Default | Meaning |
|---|---|---|
| `ASKNONE_ENV` | `development` | `production` turns on the refusals below |
| `ASKNONE_OTP_MODE` | `demo` (dev) / *required* (prod) | `demo` or `provider` (`development` is accepted as an alias of `demo`) |
| `ASKNONE_RELATIVE_ID_CHECK` | `on` | `on`, or `off` in the hosted synthetic demo: a relative is not asked for the member ID and date of birth (production refuses `off`) |
| `ASKNONE_IDENTITY_MODE` | `demo` (dev) / *required* (prod) | `demo` or `hospital` |
| `ASKNONE_APP_SURFACE` | `all` (dev) / `patient` (prod) | `all` = sign-in plus the unauthenticated staff sections; `patient` = sign-in only |
| `ASKNONE_AUTH_SECRET` | random per process (dev) / *required* (prod) | HMAC key, 32+ characters |
| `ASKNONE_DEMO_OTP_CONSOLE` | `1` | print demo codes to the server console |
| `ASKNONE_DEMO_OPERATOR_KEY` | empty (panel off) | 12+ characters; enables the staff-side code panel, which must be unlocked with it per session |
| `ASKNONE_DEMO_IDENTITY_FILE` | empty | local fabricated accounts instead of the built-in ones |
| `ASKNONE_DEV_OTP_OUTBOX` | empty | append demo codes to a local file (browser test) |
| `ASKNONE_SMS_PROVIDER` | empty | registered SMS adapter name (none exist) |
| `ASKNONE_SESSION_IDLE_MINUTES` / `_ABSOLUTE_HOURS` | 15 / 8 | session limits |
| `ASKNONE_DEFAULT_COUNTRY_CODE` | 91 | added to 10-digit numbers |

**Production refuses to start** (`settings.validate_startup`; the app shows the reasons and stops) when any of these is true:

- the OTP mode is not `provider`;
- the identity mode is not `hospital`;
- the surface is not `patient`;
- an outbox file, a demo identity file or a demo operator key is set;
- the secret is missing or short.

Even with a valid production configuration, sign-in **fails closed**:

- `SMS_ADAPTERS` is empty on purpose, so `provider` mode raises `OtpConfigError`;
- `HospitalIdentityResolver` raises `IdentityConfigError`.

The page says sign-in is unavailable and shows no form. Nothing pretends an SMS was sent. A failed delivery returns
`unavailable` and withdraws the code.

## 6. Known limits (honest list)

- **Streamlit sessions are not HTTP-only cookies.** The token lives in the server-side `st.session_state` of one websocket
  session. It is never in a URL or browser storage, but a browser refresh opens a new session and the patient must sign in
  again. The conversation itself is kept and reopens after the next sign-in. A production HTTP API would use a `Secure;
  HttpOnly; SameSite` cookie instead (`API_REFERENCE.md` draft v1).
- **Staff are still not authenticated.** The staff console, journey/audit views and the MIMIC section are unauthenticated
  internal sections in `ASKNONE_APP_SURFACE=all`. Anyone who can open the app reaches them from the sign-in screen ("Hospital
  staff" button or "Continue as a visitor"). Only the demo code panel has its own lock (the operator key). Production must run
  `patient` and needs real staff authentication (planned).
- **No production SMS provider or hospital identity source.** Both need the hospital and a vendor: the approved SMS gateway
  and its DLT/sender registration, the source of registered mobile numbers, and how mismatches are handled at the help desk.
- **Delegations are created in code** (`auth/delegations.create_delegation`, used by tests and the synthetic scenario). There
  is no staff screen to record or revoke one yet. The hospital must define how an attendant is verified at the desk.
- Rate limits are per number only. Per-IP and per-device limits need the HTTP layer.
- In development without `ASKNONE_AUTH_SECRET`, the HMAC key changes per process. A restart therefore resets per-number
  cooldowns and rate limits, and pending codes stop verifying. Sessions are unaffected.
- **For the future SMS integration:** `request_code` calls the provider only for registered numbers. Against a real gateway the
  extra latency would reveal registration. Provider sends must be queued (asynchronous), or response times padded, before
  production.
- A patient with several numbers, shared family phones and number changes need hospital policy before production.

## The hosted demo's front page (ADR-023)

`PatientAuth.site_sign_in` opens a session **without a code** for one hard-coded, fabricated patient (Imroze, `PT-2001`). It refuses unless `ASKNONE_PUBLIC_DEMO=1` and demo mode are on, takes no patient ID, and never keeps
another patient's session. It is audited as `auth.signed_in` with challenge `demo-front-page`. When the session ends, the page opens a new one, so the idle limit does not lock this page. Access to it is limited by the demo's access account only.
