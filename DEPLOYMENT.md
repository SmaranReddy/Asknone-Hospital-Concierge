# Deploying the hosted demo at zero cost

How to put the AskNone demonstration on one **Oracle Cloud Always Free** server, reachable over HTTPS from an iPad. Synthetic data only. This is not a production deployment (`DEPLOYMENT_READINESS.md`). Presenting it: `DEMO_RUNBOOK.md`. Why it is built this way: ADR-019, ADR-020, ADR-021.

**Status, 23 Dec 2026: built and tested locally. Not deployed.** No cloud account, server or address has been created.

> **The MAA ENT hospital demo (ADR-024) is not hosted.** It runs on the presenter's laptop: `DEMO_RUNBOOK.md` Part A. Before it may face the internet it needs HTTPS, request limits and real sign-in (`MULTI_TENANCY.md` §8). This file is about the older Streamlit demo.

## 1. What runs

```
iPad (Safari) ── HTTPS ──> caddy ──> gate   access account check on every request
                             └─────> app    Streamlit (staff and patient screens)
                                      │
                              demo-data volume (SQLite) <── worker  overdue requests, follow-ups, every 60 s
```

- `init` checks the patient dataset (next section), installs a copy, and generates 28 days of request history on it. On later starts it changes nothing. If the dataset has changed, it keeps the old databases under another name and builds new ones.
- Only `caddy` publishes ports (80 and 443). It gets and renews the certificate itself.
- `worker`, `init` and `admin` have no network. The Claude key goes only to `app`, the access-account hashes only to `gate`.

### The patient dataset

The demo's patients are Synthea records. The file is **not in Git**: `data/synthetic/sources/hospital-cloud-demo.sqlite`, about 4 MB. Without it the start stops with "bind source path does not exist" or "the patient dataset is missing". It never invents patients instead. Docker Desktop may then leave an **empty folder** with the file's name; delete that folder before adding the file. Two ways to get it:

- **Receive it** from the project owner and put it at that path, or anywhere and set `DEMO_SOURCE_FILE` in `deploy/.env` (relative paths count from `deploy/`). On Linux: `chmod 644`.
- **Build it** (Java 17+ and the `.venv`, or `pip install -r requirements.txt`):

```
python scripts/build_synthetic_env.py fetch
python scripts/build_synthetic_env.py generate
python scripts/build_synthetic_env.py build --hospital hospital-cloud-demo
python scripts/build_synthetic_env.py validate --hospital hospital-cloud-demo
```

The build is repeatable: the digest it prints starts with `4e806149052fd594`. Skip `fetch` and `generate` if `data/synthetic/synthea/` already holds the dataset. Origin, removals and licences: `DEMO_DATA_PROVENANCE.md`.

**Before copying this file to a rented server, the owner must confirm it** (ADR-021). Running it on your own PC, with or without the tunnel, is covered.

## 2. Budget rules

- Create only resources that the Oracle Console labels **Always Free-eligible**, in your **home region**.
- **Never choose "Upgrade" or Pay As You Go.** Without an upgrade, Oracle states that your card is not charged.
- A new account also gets a 30-day, US$300 trial. It cannot be spent safely here: do not create anything outside this guide with it.
- If the console shows any estimated cost above zero for something in this guide, stop.
- **Out of host capacity:** wait and try again, or try another availability domain. Do not switch to a paid shape.

| Needed | Always Free limit (Oracle documentation, 23 Dec 2026) | This guide uses |
|---|---|---|
| VM.Standard.A1.Flex (ARM) | 2 OCPU and 12 GB in total | 1 server: 2 OCPU, 3 GB |
| Boot and block storage | 200 GB in total | 50 GB boot volume |
| Outbound traffic | 10 TB a month | very little |
| Web address | not Oracle | `<ip>.sslip.io`, free |
| Certificate | not Oracle | Let's Encrypt, free |

**Why 3 GB and not 12?** Oracle may take back a server that is idle for 7 days: CPU, network **and** memory all below 20%. This demo uses little, so 12 GB would look idle all the time. Check with `free -m` after starting: memory in use should stay clearly above 20%. If it does not, stop the server and make the memory smaller. This lowers the risk; it does not remove it. Oracle may also suspend an account left idle for 30 days. Keep a backup off the server.

## 3. What only you can do first

1. **Create the Oracle Cloud Free Tier account.** It needs an email address, a mobile number, and a credit card, or a debit card that works like one. Oracle does not accept prepaid, virtual, single-use or PIN-based debit cards. It may place a temporary hold on the card.
2. **Choose the home region carefully: it cannot be changed, and Always Free servers exist only there.** Capacity can be seen only once you are signed in.
3. **Revoke the old Anthropic API key** in the Anthropic console. `PILOT_DEPLOYMENT.md` says it was shared in a chat. Anything still using it will stop working. The demo runs without a key; if you want Claude on, make a new key for this demo with a spending limit. **Claude usage is billed by Anthropic, so the zero-cost setup is `ASKNONE_USE_LLM=0`.**

## 4. Install

**On your computer** (repository root):

```
python scripts/pack_demo.py ../asknone-demo.tgz
```

It packs an allowlist of code files and refuses anything that looks like data or a secret. The patient dataset is therefore copied separately, once confirmed: `scp data/synthetic/sources/hospital-cloud-demo.sqlite ubuntu@SERVER:`, then on the server `mkdir -p /srv/asknone/data/synthetic/sources` and move it there.

**In the Oracle Console** (check the label and the estimated cost on every screen):

1. Networking › Virtual cloud networks › **Create VCN** (for example `10.0.0.0/16`). Inside it create one **internet gateway**, add a route for `0.0.0.0/0` to that gateway in the default route table, and create one **public subnet** (for example `10.0.0.0/24`). Do not use the VCN Wizard: it also creates a NAT gateway and a service gateway, which this demo does not need.
2. In the public subnet's security list, add ingress rules for TCP **80** and **443** from `0.0.0.0/0`. Change the existing rule for port **22** to your own IP address only.
3. Compute › Instances › **Create instance**. Image: **Canonical Ubuntu 24.04** (the aarch64 version). Shape: Ampere, **VM.Standard.A1.Flex, 2 OCPU, 3 GB**. Public subnet, assign a public IPv4 address, add your SSH key, keep the default boot volume size.

Note the public IP address. It stays with the server through restarts, and is lost if the server is deleted.

**Copy the code** (`SERVER` is the public IP):

```bash
scp ../asknone-demo.tgz ubuntu@SERVER:
```

**On the server:**

```bash
# 1. Docker, from Ubuntu's own packages; starts again after a reboot
sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2 docker-buildx
sudo systemctl enable --now docker

# 2. Code. The image is built on the server, so it is ARM64
sudo mkdir -p /srv/asknone && sudo chown ubuntu /srv/asknone
tar -xzf ~/asknone-demo.tgz -C /srv/asknone && cd /srv/asknone
sudo docker build -t asknone-demo:local .
sudo docker image inspect asknone-demo:local --format '{{.Architecture}}'   # arm64

# 3. Settings
cp deploy/.env.example deploy/.env && chmod 600 deploy/.env
python3 -c "import secrets; print(secrets.token_urlsafe(48))"        # run twice: ASKNONE_AUTH_SECRET, ASKNONE_DEMO_GATE_SECRET
sudo docker run --rm -it asknone-demo:local python scripts/demo_gate.py --add presenter operator
sudo docker run --rm -it asknone-demo:local python scripts/demo_gate.py --add visitor guest
nano deploy/.env            # DEMO_SITE (IP with dashes, e.g. 203-0-113-10.sslip.io), both secrets, both account entries joined by a comma

# 4. Start
sudo docker compose -f deploy/compose.yaml up -d --wait app worker caddy
```

Passwords need 8 characters or more: random (never a pattern such as 12345678) and different per account. For a server that stays up, use 14 or more.

**Check from another network** (for example a phone on mobile data) before calling it deployed:

```bash
curl -s https://YOUR-SITE/healthz                                      # ok, with no certificate warning
curl -s -o /dev/null -w '%{http_code}\n' https://YOUR-SITE/            # 401 without an account
```

Then restart the server once (`sudo reboot`), run both checks again, and run one scenario from the iPad.

**If the address does not answer:**
- Oracle's Ubuntu image has its own firewall that rejects everything except port 22. Docker normally opens its published ports past it, but this has not been tested on Oracle. First try `sudo systemctl restart docker`, which makes Docker add its rules again. Do not run `netfilter-persistent save` while Docker is running: it would store Docker's temporary rules and could break the next reboot.
- Check the security list rules from step 2.

**If there is a certificate error:** `sudo docker compose -f deploy/compose.yaml logs caddy`. If it says *rate limited*, change `DEMO_SITE` to the same name under `nip.io` (the same service, a separate limit) and start again. Until the check above passes without a warning, HTTPS is not ready.

## 5. Operate

Run these in `/srv/asknone`. `dc` stands for `sudo docker compose -f deploy/compose.yaml`.

| Task | Command |
|---|---|
| State of everything | `dc ps` and `dc run --rm admin status` |
| Logs | `dc logs --tail 100 app worker gate caddy` |
| Reset | the control panel, or `dc run --rm admin reset` |
| Back up | `dc run --rm admin backup` (written to the `demo-backups` volume) |
| Copy a backup off the server | `dc run --rm -T --entrypoint cat admin /backups/NAME.db > NAME.db` |
| Restore | `dc run --rm admin restore /backups/NAME.db` (saves the current state first) |
| Stop, keep the data | `dc down` |
| Start after a stop | `dc up -d --wait app worker caddy` |
| Update the code | back up, unpack the new archive over `/srv/asknone`, `sudo docker build -t asknone-demo:local .`, then start |
| Remove an account, or sign everyone out | edit `ASKNONE_DEMO_ACCESS`, or change `ASKNONE_DEMO_GATE_SECRET`, then start |

- **Never use `dc down -v`:** it deletes the demo database and the certificate.
- An access cookie lasts 12 hours. Removing an account stops new sign-ins; change the gate secret to end cookies already issued.
- In Git Bash on Windows, put `MSYS_NO_PATHCONV=1` before the restore command, or it rewrites the `/backups/...` path.
- Reset and restore refuse any database without the demo marker, or one built from another patient dataset. Nothing deletes old backups; each is about 5 MB.
- Every reset restarts the demo clock. The synthetic feeds then stay fresh for a limited time (ADR-016); the panel shows how long.
- Use the volume backups above. Do not turn on Oracle's scheduled volume backups: only five are free.

## 6. Try it locally

Pack and unpack into an empty folder, then follow "On the server" from the build step, with `DEMO_SITE=demo.localhost` and these extra lines in `deploy/.env`: `COMPOSE_PROJECT_NAME=asknone-local`, `HTTP_PORT=28080`, `HTTPS_PORT=28443`. Open `https://demo.localhost:28443` (self-signed certificate). The browser checks are in `tests/browser/public_demo_smoke.py`. For ARM64, build with `docker buildx build --platform linux/arm64 --load`; under emulation this is slow.

## 6a. Try a new version beside a running demo

Give the new version its own project, image and ports, so the running one is not touched:

```
docker build -t asknone-demo:next .
docker compose --env-file next.env -f deploy/compose.yaml up -d --wait app worker caddy
```

`next.env` is a copy of `deploy/.env` kept outside Git, with `COMPOSE_PROJECT_NAME=asknone-next`, `DEMO_IMAGE=asknone-demo:next`, `DEMO_SITE=localhost`, `HTTP_PORT=127.0.0.1:38080` and `HTTPS_PORT=127.0.0.1:38443`.

## 6b. Switch the running demo to the Synthea-backed version, and back

Rehearsed on 26 Dec 2026 with a copy of the live data. The new version gets its own project and volume, so the old one stays complete and can be started again. The web address (tunnel) stays the same; the site is down for a minute or two. PowerShell, repository root:

```powershell
# switch
docker compose -p asknone-demo -f deploy/compose.yaml down          # never add -v
$env:DEMO_IMAGE = "asknone-demo:synthea"
docker compose -p asknone-demo-synthea -f deploy/compose.yaml up -d --no-build --wait app worker caddy

# go back
docker compose -p asknone-demo-synthea -f deploy/compose.yaml down
Remove-Item Env:DEMO_IMAGE
docker compose -p asknone-demo --env-file deploy/.env -f ../_backups/pre-synthea-20261225T230221/deploy/compose.yaml up -d --no-build --wait app worker caddy
```

- Going back uses the image `asknone-demo:local`, so do not rebuild that tag until you no longer need the old version.
- After switching, use `-p asknone-demo-synthea` in the commands of §5, with `DEMO_IMAGE` set in that window (or in `deploy/.env`).
- Upgrading the old project in place also works: `init` keeps the old databases and hospital source as `*.superseded-*` files. Going back is then manual, so the way above is better.

## 7. Temporary public address from this PC (Cloudflare Quick Tunnel)

For a short demonstration without a server. **This PC is the server:** the demo stops if it sleeps, loses internet or closes the tunnel. The address changes every time the tunnel starts. Cloudflare gives no uptime guarantee and calls Quick Tunnels a testing tool. Cloudflare can read the traffic, so use demo passwords and synthetic data only.

In `deploy/.env`: `DEMO_SITE=:80`, `HTTP_PORT=127.0.0.1:28080`, `HTTPS_PORT=127.0.0.1:28443`, `TRUSTED_PROXY=private_ranges`, `ASKNONE_USE_LLM=0`. Start the stack (§4, step 4), check it at `http://localhost:28080` in Chrome, then:

```powershell
& "C:\Program Files (x86)\cloudflared\cloudflared.exe" tunnel --no-autoupdate --url http://127.0.0.1:28080
```

- **Point the tunnel only at 28080.** Port 8501 would skip the sign-in gate; it and 9000 are not published.
- **Do not add `--http-host-header`:** sign-in and live updates then fail with 403.
- **`TRUSTED_PROXY=private_ranges` only while both ports are on `127.0.0.1`.** It makes the gate count wrong passwords per real visitor, using the address Cloudflare reports. Without it all tunnel visitors share one limit. On a public server leave it unset, or visitors could fake their address.
- Wrong passwords allowed in 10 minutes: 8 per account from one visitor, 20 per visitor, 100 for everyone together. People already signed in are never affected.
- **People on one Wi-Fi usually count as one visitor.** So the presenter signs in before sharing the address (access lasts 12 hours); mobile data gives a separate address; and `docker compose -f deploy/compose.yaml restart gate` clears the counts without signing anyone out.
- `deploy/.env` holds secrets and is git-ignored, but a cloud-synced folder such as OneDrive still copies it.
