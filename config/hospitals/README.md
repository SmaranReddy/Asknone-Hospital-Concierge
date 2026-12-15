# Hospital manifests

One directory per hospital: `config/hospitals/<hospital-id>/manifest.json`. The coordination core is identical for every hospital. Only this file changes (ADR-008, `PLATFORM_EVOLUTION_PLAN.md`).

| Manifest | Status | Use |
|---|---|---|
| `demo-hospital/` | `demo` | The bundled default: the prototype's invented roster, SLAs and escalation chain, and synthetic record data (`prototype_record`). **Production refuses it.** |

A second, fictional hospital used by the tests lives in `tests/fixtures/hospital_b/manifest.json`. Copy it to start a new manifest: it shows unavailable and staff-entered domains.

## Onboarding a hospital (forward deployment)

1. Collect from the hospital, with an accountable owner for each item:
   - teams and their on-duty contact;
   - stage owners;
   - who handles each kind of request;
   - accept and resolve SLAs;
   - the escalation matrix;
   - follow-up days;
   - the bill-overrun and waiting thresholds;
   - hospital information (directions, visiting rules …);
   - for each data domain, which system can provide it, if any.

   Never invent these (CLAUDE.md §4.11).
2. Write `config/hospitals/<id>/manifest.json`:
   - start with `approval.status: "draft"`;
   - for every data domain without an approved integration, use `unavailable`, or `staff_entered` if a desk answers in person;
   - `fhir_r4`, `hl7v2_inbox`, `vendor_api` and `file_import` are rejected until they are built and pass `ports/contract.py`.
3. Check it:
   ```powershell
   .venv\Scripts\python scripts\release_gate.py --manifest config\hospitals\<id>\manifest.json
   ```
   This runs validation, the adapter contracts and the conformance scenarios. It never touches `data/asknone_demo.db` and never calls a model.
4. After the hospital's workflow owner has reviewed it, set `approval.status: "approved"`, `approved_by` and `approved_at`, then re-run the gate with `--target production`.

   The approval block in the file is informational only. **Production runs from the configuration registry** (ADR-010): an editor proposes the manifest in the staff "⚙️ Hospital configuration" section (the gate runs automatically), a *different* authenticated approver approves that exact fingerprint with a note, and an editor activates it. Rollback = activating an earlier approved version. At startup the active content is re-hashed and refused if it was altered. This needs a production staff identity provider (ADR-009), which is not built yet.
   Staff accounts for the hospital go in `config/hospitals/<id>/staff_directory.json` (or `ASKNONE_STAFF_DIRECTORY`); shifts are entered in the "🗓️ Roster" section (ADR-012). For hospital sign-in (ADR-009, `ASKNONE_STAFF_AUTH=oidc`) the directory has `"demo": false`, and each account lists the identities that may sign in as it: `"identities": [{"issuer": "<the provider's issuer>", "subject": "<the stable subject claim value>"}]`. A pair maps to exactly one account. Roles and teams come only from this file, never from the provider's claims. The issuer, the subject claim and each binding are the hospital's to supply; `tests/fixtures/oidc/` shows the shape with synthetic values only.
5. Run with `ASKNONE_HOSPITAL_CONFIG=<path>` and a database for that hospital (`ASKNONE_DB_PATH`). A database belongs to the first hospital that opens it. Each configuration change is audited as `config.activated`.

## What a manifest cannot change

These are core code, enforced by the validator, so that no hospital configuration can weaken them:
- the danger-sign and clinical/consent/injection rules;
- the set of handoff types;
- the safety floor: urgent, deterioration and critical-result requests stay `URGENT`, go to one named team, and must be accepted within 15 minutes or less.
