# Deployment readiness: hosted demo

23 Dec 2026, branch `feat/cloud-hospital-demo`, based on `origin/aahil/llm-layer` (21f169c).

**Verdict: ready for synthetic demonstrations from the owner's PC. A rented server also needs an Oracle account and the owner's confirmation that the patient dataset may be copied there (ADR-021). Not ready for real patients.**

**The Synthea-backed version (25 Dec 2026)** was tested on a separate local Intel/AMD Compose stack: 1,203 unit tests with 0 failures (Windows), and 83 browser checks (five scenarios, patient pages, visitor sign-in, 24 layout checks, access gate, reset). The ARM64, package-install, crash and tunnel rows below were done **before** the patient data changed and have not been repeated.

## Tested, all locally

| Area | Result |
|---|---|
| Unit tests, Linux container | 1,180, 0 failures (25 Dec 2026, before the Synthea change) |
| Hosted data | 23 of 23 source checks. Rebuilt from an independent Synthea run with the same digest |
| Local Synthea environment | Hospital A and B manifests and source databases unchanged; `validate` and `scenarios` pass (`validate` rewrites its own report, `data/synthetic/validation_report.json`) |
| Package | 105 files, no data. The stack below was built from it, with new volumes |
| Intel/AMD stack | iPad-sized WebKit: both scenarios, guest sign-in, access checks, reset, 7 staff pages at 3 sizes with no sideways scroll |
| ARM64 stack (emulated) | All libraries install as ready-made ARM64 packages. App, worker, gate and Caddy run as `aarch64` |
| ARM64 workflows | All 17 scenario steps complete when run inside the app container. In the browser: emergency, reset and access checks pass. The claim scenario stopped early, see below |
| ARM64 data | App and worker use the same database file. Restart, `down`/`up`, backup, reset and restore pass. A second worker is refused |
| Crash (earlier version, Intel/AMD) | App and worker killed: both restarted, app healthy in 5 s |
| Claude | On with no key: fixed wording is used. Three live questions on one synthetic patient answered, 7 calls, 0 failed; no medical history disclosed. All five scenarios completed in-process with Claude on |

**ARM64 claim scenario in the browser: not completed end to end.** The test browser crashed after 6 of its checks, twice (WebKit, then Chromium). The PC had 1 to 2 GB of memory free. The same scenario completed on the Intel/AMD stack, and a separate 3-minute run with three tabs, also on Intel/AMD, showed steady memory. Low memory on the PC is the likely cause, not a proven one. Run this scenario first on the real server.

**26 Dec 2026, native ARM64 (Apple Silicon Mac, Docker through Colima), with the Synthea-backed patients:** this scenario and the other four completed in a desktop-size browser through the control panel, Claude off. `down`/`up` and reset passed. It is not a cloud server. Details: `IMPLEMENTATION_STATUS.md`.

**25 Dec 2026, Cloudflare Quick Tunnel from the owner's PC:** the same browser checks passed through a public HTTPS address, tested from that PC. See `DEPLOYMENT.md` §7.

## Not tested

- A real server, its own certificate, or a server reboot. Only container restarts were tested.
- The Quick Tunnel address from another network or a second device.
- Oracle itself: capacity, firewall behaviour with Docker, and whether 3 GB keeps the server above the idle limit.
- Real ARM64 speed. Emulation is far slower.
- **A physical iPad:** real Safari, on-screen keyboard, tabs suspended in the background, Split View, password autofill, hospital Wi-Fi.
- Many people at once.
- The scenarios with Claude on, in the browser.
- The Synthea-backed version through the tunnel.
- `tests/browser/patient_auth_smoke.py` (the older local sign-in check) stops at step 7, also on the untouched base branch.

## Blocking the deployment

1. An Oracle Cloud Free Tier account, which only the owner can create (`DEPLOYMENT.md` §3).
2. Free ARM capacity in its home region, visible only after sign-in.
3. The old Anthropic key must be revoked by its owner.

## Known limits

- Everyone shares one hospital. A reset affects every viewer.
- The synthetic feeds go stale about 85 minutes after a reset, by design.
- One app process and one SQLite file: fine for a demo, not for a hospital.
- The access cookie cannot be revoked one by one; changing the gate secret ends all of them.
- Failed sign-in counts are held in memory and clear when the gate restarts. About 100 wrong passwords from several addresses pause new sign-ins for up to 10 minutes.
- The small filter chips on Insights are 32 px high, below the 44 px Apple recommends.

## Before any real patient

None of this exists yet: hospital approval and agreements, a hospital identity provider, real patient sign-in, real system integration, clinical review of the danger-sign rules, native review of the Hindi wording, an approved arrangement for sending data to Anthropic, and a legal and security review. The production settings refuse this demo configuration.
