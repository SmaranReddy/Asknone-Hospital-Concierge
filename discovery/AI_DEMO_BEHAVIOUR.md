# How the AI behaves in the AskNone demonstration

For presenters and for hospital reviewers who ask "what does the AI actually do, how fast is it, and what happens when it fails?".
All figures are **observations from our test environment on 17 Dec 2026** (one laptop in India, the public Anthropic API, fictional
data). They are not guarantees and not production performance. No percentiles are given because the samples are small.
Sources: `DEMO_TEST_REPORT.md`, `MODEL_SELECTION.md`, and the preserved evidence in `C:\Users\Asus\Documents\AskNone\DemoEvidence\`.

## A. Normal behaviour: who decides what

**Claude (the AI) helps with language:**
- understanding a follow-up from the conversation ("ok so what happens next?" → "what happens next with the insurance approval?");
- choosing a category for a message the rules could not place (from a fixed list only);
- picking up administrative facts the family mentions (e.g. their insurer), stored as *unconfirmed, reported by the family*;
- wording informational answers (bills, insurance status, appointment and request status, greetings) naturally, in English or Hindi,
  from facts AskNone has already retrieved and checked.

**Ordinary software decides everything that matters operationally**, and the AI cannot change it:
- who the patient or staff member is, and what each may see or do;
- which facts may be said (from the hospital's systems or staff entry, with source and freshness checked; out-of-date or missing
  information is stated as missing and sent to a person);
- whether a request is opened, which team and on-duty person own it, its deadline, escalation, and when it is closed;
- danger signs and the emergency instruction;
- anything clinical, consent-related or financial (always routed to a person, never answered).

Every AI output is checked before use. A reply is thrown away (and the plain template sent) if, for example, it contains a number that
is not in the record, claims an action that did not happen, sounds like JSON, or fails the safety screen. A label outside the fixed list
is ignored. Messages that open a request use fixed, reviewed wording — the AI does not reword them.

**Models used** (repository configuration): `claude-haiku-5-5` for understanding and labels; `claude-sonnet-5-5` for wording.

## B. Response times (measured, not guaranteed)

| What the family sends | Observed time until the reply appears | Measured where |
|---|---|---|
| A danger sign ("my mother has chest pain and is sweating a lot") | **0.06–0.14 s**, with **0** AI calls | Live scenario runs, both fictional hospitals (4 runs) |
| A message that opens a request (discharge, "talk to a person", clinical question) | **1.0–6.2 s** observed (AI used only to understand, not to word) | Live scenario runs (4 runs) |
| An informational question answered with AI wording (bill, insurance, status) | **3.6–18.8 s** observed; most between about 5 and 9 s. The 18.8 s turn was the first message after the app started (two AI calls of 8.3 s and 7.6 s) | Live scenario runs (16 messages per hospital, 4 runs) and browser walks |
| Any turn while the AI service **hangs** | **≈ 25 s**, then the plain reply | Live test with an endpoint that never answers |
| Any turn while the AI service **rejects the request** (e.g. unknown model) | **1.4–1.9 s**, plain reply | Live test with an invalid model name (HTTP 404), 4 runs |

Totals from the live runs: `scripts/llm_smoke.py` **7/7** call sites passed in every run; the scenario runs made **137** live calls
with **0** failed calls (first runs: 37 for Hospital B, 31 for Hospital A; final runs: 37 and 32). In the final B run one AI wording
failed AskNone's checks and the plain template was sent. The Claude-on browser rehearsals made 12–14 calls each.

Why a hang costs ~25 s: AskNone does not retry a slow AI call (so a family is never kept waiting for retries); each call has its own
time limit (10 s for understanding, 15 s for wording) and a turn can involve up to three calls before the plain reply is sent.

## C. What happens when the AI fails

In every case below the family still gets an answer built only from AskNone's own checked facts, requests are still opened and routed,
and nothing is invented. Only the wording becomes the plain template.

| Failure | How AskNone handles it | How it was tested |
|---|---|---|
| API error (server error, overload, bad credentials, bad request) | Call counted as failed; plain reply | Mocked transport with the real SDK (`tests/test_llm_wire.py`) |
| Model unavailable / unknown model | Same | **Live** (real HTTP 404) and mocked |
| Timeout or network failure | Same (≈ 25 s worst case per turn) | **Live** (real client timeout) and mocked |
| Invalid structured output (not JSON, a label outside the list, an out-of-range choice) | Output ignored; the rules decide; counted as "output not used" | Mocked; also seen live as the model correctly answering "unsure", which is now treated as no opinion |
| Empty response / no content | Output not used; plain reply | Mocked (`tests/test_demo_polish.py`) |
| Malformed response (e.g. a proxy's web page instead of an API answer) | Counted as a failed call; plain reply | Mocked |
| Refusal or cut-off answer | Never shown or parsed; plain reply | Mocked |
| A reply that fails AskNone's checks (wrong number, invented action, unsafe text) | Plain template sent instead | Unit tests (`tests/test_writer.py`) |

The family is never told that the AI answered when it did not.

## D. Emergencies never wait for the AI

Danger signs are recognised by fixed rules **before** any AI call. The emergency instruction is sent immediately — also when a staff
member owns the conversation — and an URGENT request goes to the hospital's urgent team. Waiting 5–25 seconds for an AI service, or
depending on it being available, is not acceptable for an emergency, so the AI is not consulted at all.
The danger-sign list and the wording are **not clinically validated** and must be approved by the hospital's clinicians.

## E. Presenter guidance

- **Check before the meeting:** the 🤖 box on the staff console must say "Claude AI is ON and answering". See
  `ASKNONE_DEMO_SCRIPT.md`, step 3.
- **While waiting for an AI-worded answer (usually 5–9 s, up to about 19 s observed, especially for the first message after start-up):**
  send one message yourself before the meeting so the first slow call is behind you, and keep talking — e.g. "it is reading the record and wording the answer". Do not
  re-send the message.
- **"Latest reply wording" line:** "written by Claude" means the last informational answer was AI-worded; "Claude's version failed
  AskNone's checks, so the rule template was sent" means the safety check replaced it — fine, but don't call that reply AI-written.
- **If the box turns red** ("its most recent call failed …"): say "the AI service isn't answering right now, so AskNone has fallen back
  to its plain replies; the coordination you're seeing doesn't depend on it". Expect replies to take up to ~25 s while it hangs. Carry
  on; use the rehearsal screenshots for the AI moments if it stays red.
- The counts in the box cover everyone using that app process, not only your family window.

## F. Privacy limitations of the current demonstration

In the demonstration, AskNone sends Claude (Anthropic's API):
- the family's message and, for follow-ups, up to 8 earlier messages;
- for AI-worded replies: the conversation, the rule-based draft answer, which contains the **record facts needed for that answer**
  (e.g. bill and estimate amounts, insurance status), and — in greetings — the **patient's first name**;
- the fixed instructions (tone and limits).

Measured on 17 Dec 2026 by scanning every live request of the final scenario runs (69 requests, after removing the fixed tone
prompt): the **only** patient identifier sent was the patient's **first name** (in greeting drafts and the conversation history
carried into later replies). **No** patient ID, full name, surname, demo phone number, hospital MRN (`MRN-A-…`) or linked Synthea
patient ID was found. All data in the demonstration is **fictional**.

**Real patient information must not be used with the AI until the hospital's privacy, information-security, contractual and
AI-provider data-processing requirements have been reviewed and approved** (including where processing happens and how long the
provider retains data). See `SECURITY_AND_PRIVACY.md`. Until then, AskNone can run with the AI switched off, using only its plain,
rule-based replies.
