# AskNone pilot readiness tracker

Living document. Started 2026-12-18 by a read-only gap analysis of `llm-layer` (HEAD `239992a` plus uncommitted edits) against
`upstream/main` (`8ad269f`, Smaran's backend; merge-base `15ed794`).

**Goal:** a pilot on the hospital's own channels (website widget first, then WhatsApp and mobile) where real users ask anything
and the model answers well.

**One-line verdict:** neither branch is pilot-ready for "ask anything".
- Upstream has the platform: auth, scopes, manifest, `llm_client`, observability, and production fail-closed rules.
- Ours has the embeddable widget, but its embed mode has a patient-ID-in-URL hole.
- Both lack the thing that makes answers good: an approved, per-hospital knowledge base with grounding.

Evidence labels:
- **[V]**: verified in this analysis, by reading code or running it.
- **[R]**: reported by upstream docs, not re-run.
- **[U]**: unverified.

---

## 0. Decision needed first (P0)

**Pilot scope.** Upstream production config refuses to serve signed-in patients until the hospital supplies the following
(`BACKEND_FRONTEND_AUDIT.md` §9.3, `HANDOVER.md` §7) [R]:
- an SMS/OTP provider (`auth/otp.py`: `SMS_ADAPTERS = {}`);
- a patient identity source;
- an AI-provider DPA;
- approved manifests.

The realistic first pilot is therefore **front-door / visitor mode**: general hospital questions, no patient record, no PII.
Patient sign-in and record answers are phase 2. **Owner: employer / product.**

---

## 1. Missing from ours (upstream has it)

| Area | Upstream | Why it matters for the pilot |
|---|---|---|
| Single audited LLM client | `asknone_hospital/llm_client.py`. Every call goes through `call()`. Fails closed on an exception, a refusal or `max_tokens`. Per-site counters. Logs the error class only. Model ids come from env [V] | Our 6 call sites (`visitor.py:124`, `llm_writer.py:50`, `llm_router.py:29/51/73/100`, `memory.py:183`) each build their own `anthropic.Anthropic()`. They do not check `stop_reason` and keep no failure counters [V] |
| Visitor reply truncation fix | `visitor.py` uses `max_tokens=2048`, because Sonnet 5.5 thinking counts against `max_tokens`. A cut-off reply is rejected [V] | Ours is `max_tokens=300` with no `stop_reason` check. Per upstream's note, a visitor reply can be truncated and still shown [U live] |
| JSON / markdown-fence screen on model replies | `reply_is_safe` rejects replies that start with `{`, `[` or ```` ``` ```` [V] | Small hardening |
| Patient auth | `asknone_hospital/auth/`: OTP with HMAC'd codes, rate limits, single use, idle and absolute expiry, delegations for family. `PatientScope` re-authenticates on every call. Static test `tests/test_patient_scope_static.py` [V] | Ours identifies patients by a picker or a `?patient=` URL param (§4). No real auth |
| Staff auth + RBAC | `staff/`: demo codes plus OIDC (`staff/oidc.py`). `StaffScope` with a role matrix and audited actions [V] | Needed before any hospital staff use the console |
| Hospital manifest + config registry | `config/hospitals/*/manifest.json`, `hospital_config/`, `config_registry.py`. Four-eyes approval. `scripts/release_gate.py` [V] | Per-hospital teams, SLAs, languages, `hospital_info`. Ours has hard-coded `constants.py` |
| Data ports | `ports/`: 6 domains, freshness checks, fail closed to "unavailable". Only synthetic or prototype adapters exist. FHIR, HL7 and vendor adapters are names only [V/R] | The seam for real hospital data. Not needed for a visitor-only pilot |
| Roster / on-duty / backup chain, SLA escalation | `roster.py`, `Store.escalate_overdue`, `scripts/worker.py` [R] | Needed once handoffs go to real staff |
| Privacy-safe event log | `observability.py`: allow-listed JSON fields only, never message text [V] | The base for pilot logging |
| Ops metrics + Insights dashboard | `metrics.py`, `insights.py`, `insights_ask.py`, `ui/ops_dashboard.py`, `ui/insights_dashboard.py` [R] | Staff-side reporting. Two known defects (audit §10.2) |
| Deploy scaffolding | `Dockerfile` (unbuilt per README), `.env.example`, `config.py` .env loader, `scripts/llm_smoke.py`, Streamlit 1.54 (CVE fixes), `toolbarMode="viewer"` [V] | We pin Streamlit 1.50 and show the dev toolbar |
| Synthetic hospital environment | `synthetic_env/` (Synthea, pinned) [R] | Demo data only. MIMIC quarantined (ADR-015) |
| Docs / ADRs | ADR-001..017, `SECURITY_AND_PRIVACY.md`, `LIMITATIONS.md`, `openapi/asknone-api-v1.yaml` (draft) [V] | — |

## 2. Our advantages (upstream lacks)

Most UI is shared, because it existed at merge-base `15ed794`: booking UI, i18n EN/HI, journey panel, visitor widget,
landing page. Only these are ours:

| Item | Where | Value / caveat |
|---|---|---|
| Embeddable chat-only mode `?embed=true&widget=1` and `widget=glass` (transparent, for a host page's frosted panel). Hides hero, demo bar, expand and close | `app.py:96-101`, `ui/landing.py` `EMBED_CSS`, `EMBED_GLASS_CSS`, `ESC_TO_SITE` | **This is the deployable form factor for a hospital website widget.** Upstream has no embed mode. Caveats in §4 |
| Visitor Service Journey | `journey_trace.build_visitor_trace`, `ui/journey_panel.render(..., journeys=)` | The journey panel works for anonymous visitors without claiming record lookups |
| Visitor `status` per reply | `visitor.answer()` returns `status` (URGENT, CLINICAL_QUESTION, HOSPITAL_INFO, intent…) | Gives each visitor reply a topic label. Useful for pilot analytics |
| Visitor widget split layout | `ui/visitor_widget.py` `split=True`, auto-scroll, a11y `role=log` on the message list | Same window layout for visitors and signed-in patients |
| Copy fixes | `visitor.py` no longer says "choose your patient profile in the sidebar". It says "sign in as a patient" or "front desk" | Upstream still has the sidebar wording |
| DemoPal server (separate product, NOT the hospital chat) | `demopal_server.py`, `tests/test_demopal_server.py` | Stdlib HTTP `/ask`. A pattern reference only. It imports `visitor._tidy` and `reply_is_safe` (coupling, see §5) |

## 3. Divergent (both have it, differs)

| Area | Ours | Upstream | Better |
|---|---|---|---|
| `visitor.py` directions | `constants.DEMO_HOSPITAL_INFO` | Active manifest `hospital_info["directions"]` | Upstream (per-hospital) |
| `visitor.py` LLM call | Direct SDK, `max_tokens=300` | `llm_client.call`, 2048, fail closed | Upstream |
| `visitor.py` copy / status | Sign-in wording, `status` field | Sidebar wording, no status | Ours. Merge both (auto-merges cleanly [V]) |
| `app.py` entry | Picker; `?widget=` embed; `?patient=<id>` | OTP sign-in; `query_params` only ever holds the view name; `PatientScope`; surfaces `all/patient/staff` | Upstream for identity. Ours for embed |
| `ui/landing.py` `render()` signature | `(store, patients, patient_map, ensure_conversation, send, go_fullscreen, switch_customer, embed)` | `(scope, patient, ensure_conversation, send, go_fullscreen, sign_out, sign_in)` | Upstream signature. Re-add `embed` |
| `agent.py` routing | Hard-coded teams; family verified by typed name | Manifest teams; family verified by delegation; escalation-trigger guard on LLM follow-up rewrites; urgent text never sent to the LLM for memory | Upstream |
| `nlu.py`, `memory.py`, `ui/concierge.py` | Merge-base | Changed upstream only | Upstream (no conflict) |

## 4. Pilot blockers

Each line is a blocker for "real users ask anything".

| # | Blocker | Evidence | Fix |
|---|---|---|---|
| B1 | **Our embed mode trusts `?patient=<id>`**. Anyone can open any patient's chat by editing the URL. The test asserts this behaviour | `app.py:99-101`; `tests/test_landing.py::test_glass_panel_with_a_patient_still_signs_in` [V] | Embed = visitor only. Patients sign in inside the widget through upstream's `patient_login` (OTP). Delete the test. Never put an ID or token in the URL |
| B2 | **No approved per-hospital knowledge base.** The visitor model may only use about 5 facts (`visitor.FACTS`), or upstream's 4 `HOSPITAL_INFO_KEYS` (directions, accommodation, visiting_rules, food). There is no FAQ, retrieval, departments, doctors, timings, phone or empanelment. Most real questions end in "ask the front desk" | `visitor.py:22-33`; upstream `hospital_config/__init__.py:55` [V] | A manifest-backed, hospital-approved FAQ / knowledge section (versioned in the config registry), fed to the visitor prompt. Retrieval only if it outgrows the prompt |
| B3 | **No grounding on the visitor path (either branch).** Only `reply_is_safe` runs: dosage, phrase list, emoji, length. An invented phone number or opening hours passes. `llm_writer.grounded()` exists but only on the patient rewrite path, and it is digit-presence only (misses numbers written as words and mismatched pairings, audit §10.2) | `visitor.py:104-107`, upstream `llm_writer.py:47` [V] | Apply digit grounding against FACTS + KB + the user's text. Add a phone/time/URL screen. Fall back to `SAFE_FALLBACK` |
| B4 | **Visitor demo text is hard-coded:** "This is a DEMO…", demo rates, "Welcome to AskNone Hospital", "Demo with synthetic data" caption | `visitor.py:23`, `visitor_widget.py` [V] | Drive from the manifest (hospital name, rates or none) |
| B5 | **Glass embed drops the emergency notice.** The visitor emergency reply is English only (`EMERGENCY_EN`), whatever language the user writes in | `visitor_widget.py` `if split: pass`; `visitor.py:154` [V] | Always show the emergency line. Language-aware emergency, no-advice and fallback replies (EN/HI first) |
| B6 | **No abuse or cost controls on the anonymous chat.** Every visitor message makes a Sonnet call. No per-session or per-IP rate limit, no message cap, no daily budget. The only rate limits are on OTP | grep: rate limiting only in `auth/service.py` [V] | Per-session and per-IP limits, a max turns per session, a daily spend cap / kill switch, Haiku for simple turns |
| B7 | **No transcripts or quality loop.** Visitor chats live only in `st.session_state`: no storage, no audit, no eval set. "Answers well" cannot be measured | `visitor_widget.py` `KEY="visitor_chat"` [V] | Store redacted visitor transcripts (PII-scrubbed, with a retention policy). Event log via `observability.event`. A 100–200 question pilot eval set per hospital |
| B8 | **Not a channel-neutral service.** Streamlit only. No HTTP API (`openapi/asknone-api-v1.yaml` is a draft with no anonymous/visitor endpoint), no WhatsApp adapter, no SSE | audit §13, ADR-014 [V/R] | Thin FastAPI `/v1/visitor/ask` over `visitor.answer` first. ADR-014's trigger 1 is met by WhatsApp / mobile |
| B9 | **Deployment unproven.** Dockerfile never built. No CI. SQLite single node. Session lost on reload. Iframe embedding not tested cross-origin (cookies, XSRF, Safari) | README / audit §12 [R]; iframe [U] | Build and run the image. Host it behind HTTPS. Browser-test the embed on a foreign origin |
| B10 | **Legal / governance:** no DPA with the AI provider, the danger-sign list is not clinically validated, Hindi not reviewed by a native speaker | `HANDOVER.md` §7, `SAFETY_AND_SCOPE.md` [R] | Hospital and legal sign-off. Clinical review of `constants.py` danger signs |

Already OK on both sides:
- Emergency, clinical-advice and prompt-injection checks run before the model (rules-first, `visitor._answer`).
- The model being down falls back to a deterministic reply (`_fallback`) [V].

## 5. Merge conflict map

Trial merge done in an isolated scratch clone (not this repo): HEAD plus our uncommitted diff, merged with `upstream/main` [V].

| File | Result | Ours changed | Upstream changed | Resolution |
|---|---|---|---|---|
| `app.py` | **CONFLICT** (2 hunks) | `EMBED`/`EMBED_STYLE` from `?widget=`; `?patient=` preselect; `landing.render(..., embed=)` | Picker removed; OTP + `PatientScope`; `set_view` writes only the view; `STAFF_ONLY` surface; live-updates poller; new `landing.render` signature | Take upstream wholesale. Re-add only: `EMBED = st.query_params.get("widget") in ("1","glass")`; when embedding and no view is set, use `view="landing", widget_open=True` with **no patient**; pass `embed=` to the new `render` |
| `ui/landing.py` | **CONFLICT** (2 hunks) | `EMBED_CSS`, `EMBED_GLASS_CSS`, `ESC_TO_SITE`, `embed` param, visitor journey, split visitor | `render(scope, patient, …, sign_out, sign_in)`; `render_select` deleted; demo bar Sign in/out | Upstream signature + `embed=False`. In embed mode show a small "Sign in" that opens `patient_login` in the frame. Must still pass `test_patient_scope_static` (only `PatientScope` methods on `store`; no `storage`/`agent` imports) |
| `asknone_hospital/visitor.py` | auto-merged | sign-in copy, `status` | manifest directions, `llm_client`, 2048 tokens | Check the result keeps both |
| `tests/test_landing.py` | auto-merged | 2 embed tests | OTP `pick()`, poller tests | **Must edit:** delete `test_glass_panel_with_a_patient_still_signs_in` (B1); add "embed ignores `?patient=`" |
| `journey_trace.py`, `journey_panel.py`, `visitor_widget.py` | no upstream change | ours | — | Clean |
| `demopal_server.py`, `tests/test_demopal_server.py` | untracked | — | `visitor.py` now imports `hospital_config`, `llm_client` | Re-run `test_demopal_server` after the merge. Keep DemoPal separate from the hospital model |
| Streamlit 1.50 → 1.54 | — | `EMBED_GLASS_CSS` targets 1.50 `data-testid`s | pin 1.54 | Re-verify the embed CSS in a browser after the merge |

## 6. Test results (2026-12-18, scratch copies, LLM off)

**Ours** (`llm-layer` + uncommitted; Python 3.9.6, Streamlit 1.50): `Ran 441 tests`, **19 errors**, 1 skip [V].
- All 19 errors are in `test_ui_apptest` (18) and `test_memory.MemoryPanelUi` (1). They use the removed sidebar selectbox.
- The same 19 errors occur at merge-base `15ed794` (434 tests), so they predate our work.
- Our 7 new tests pass. Upstream fixed this class of test in `bd00f15`.

**Upstream** (Python 3.13, Streamlit 1.54, deps from its `requirements.txt` in a scratch venv): `Ran 897 tests in 100s`,
**1 failure**, 1 skip [V].
- The failure is `test_demo_polish.MoreModelFailures.test_a_patient_turn_still_gets_the_template_when_the_model_is_unavailable`.
- Cause: the test sets `ASKNONE_USE_LLM=1` in `setUp`, then computes the "off" baseline **outside** the `make_client` mock. On a
  machine with Anthropic credentials (here, very likely an `ant auth login` profile, because no API key was in the env) the
  baseline is a **live Claude rewrite**. The test is not hermetic, and it made real paid calls during this analysis (about 3 short
  calls, synthetic text).
- The upstream audit says this suite passed on Windows (`Ran 897 … OK`). That fits a machine with no live credentials.

**Simulation** (`python -m simulation.run`), identical on both trees [V]:
- overall 503/512;
- held-out 155/163;
- safety 110/111;
- everyday questions answered 393/401.

This measures the signed-in patient routing in demo mode, **not** visitor "ask anything" quality. No visitor eval exists.

## 7. Recommended order of work

**P0: blockers for any pilot**
1. Decide the pilot scope: visitor-first (§0). **S**, product decision.
2. Remove `?patient=` from embed mode now, even before the merge (B1). **S**
3. Merge `upstream/main` into `llm-layer` using the §5 resolutions, and get to green on 3.13 / 1.54. **M**
4. Build a hospital knowledge base in the manifest (FAQ / services / timings / contacts / prices or "not loaded"), approved via the config registry, feeding `visitor.system_prompt()` (B2, B4). **M**
5. Visitor grounding and screens (digits, phones, times, URLs against the KB) (B3). **S–M**
6. Always show the emergency line. Language-aware visitor emergency, no-advice and fallback replies (B5). **S**
7. Rate limits, turn caps, daily budget, kill switch on the anonymous chat (B6). **S–M**
8. Redacted transcript store + `observability` events + a per-hospital eval set (~150 questions incl. out-of-scope, medical, emergency, Hindi, injection), run before every release (B7). **M**
9. Deploy: build the Docker image with `ASKNONE_USE_LLM=1`, host it on HTTPS, test the cross-origin iframe embed (Chrome, Safari, mobile) (B9). **M**
10. Governance: AI-provider DPA, clinical review of danger signs, Hindi review (B10). **External, long lead: start now.**

**P1: channel-neutral and staff loop**
11. FastAPI `/v1/visitor/ask` (stateless plus a session id) over `visitor.answer`. A JS widget can then call the API instead of iframing Streamlit (B8). **M**
12. WhatsApp Business adapter on the same endpoint (Meta Cloud API or a BSP), with opt-in and 24 h-window handling. **L**
13. Visitor "talk to a person": create a handoff without a patient record (needs a design; today visitors cannot reach staff). **M**
14. Use Haiku for simple turns. Prompt caching is already in place. Add per-hospital cost reporting from `llm_client.status()`. **S**
15. Fix the upstream non-hermetic test (`test_demo_polish` line ~291) and the Insights defects (audit §10.2). **S**

**P2: real patients and data**
16. SMS/OTP provider adapter, a hospital identity source, then signed-in patient chat in the widget. **L**, hospital-dependent
17. Real data adapters (FHIR R4 / HL7 v2) through `ports/`. **L**
18. Postgres + Alembic + a job queue (ADR-014 strangler), staff OIDC go-live, notifications / paging for escalation. **L**

## 8. Checklist

| # | Item | Status | Owner | Notes |
|---|---|---|---|---|
| 1 | Pilot scope decision (visitor-first?) | todo | employer | §0 |
| 2 | Remove `?patient=` from embed; delete its test | todo | | B1, `app.py:99-101` |
| 3 | Merge `upstream/main` (conflicts: `app.py`, `ui/landing.py`) | todo | | §5 |
| 4 | Suite green on Py 3.13 / Streamlit 1.54 after the merge | todo | | 897 upstream + ours |
| 5 | Re-verify embed CSS on Streamlit 1.54 (browser) | todo | | |
| 6 | Re-run `test_demopal_server` after the merge | todo | | DemoPal stays separate |
| 7 | Manifest knowledge base + registry approval | todo | | B2 |
| 8 | De-demo visitor copy (name, rates, captions from manifest) | todo | | B4 |
| 9 | Visitor grounding / contact-detail screen | todo | | B3 |
| 10 | Emergency line always visible; EN/HI safety replies | todo | | B5 |
| 11 | Rate limit + turn cap + budget kill switch | todo | | B6 |
| 12 | Redacted visitor transcripts + events + retention | todo | | B7 |
| 13 | Visitor eval set (~150 Qs) + release gate hook | todo | | B7 |
| 14 | Docker build, HTTPS host, cross-origin iframe test | todo | | B9 |
| 15 | DPA / clinical danger-sign review / Hindi review | todo | | B10, external |
| 16 | FastAPI `/v1/visitor/ask` | todo | | P1, B8 |
| 17 | WhatsApp adapter | todo | | P1 |
| 18 | Visitor → staff handoff design | todo | | P1 |
| 19 | Fix non-hermetic upstream test | todo | | §6 |
| 20 | `ESC_TO_SITE` uses `postMessage(..., '*')`: restrict to the host origin | todo | | minor, `ui/landing.py` |
