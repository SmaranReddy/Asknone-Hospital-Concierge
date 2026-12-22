# Pilot deployment (21 Dec 2026)

**What is deployed:** the `pilot-merge` branch (Smaran's backend + our widget, safety fixes, spending guards, review log) as one Streamlit
process on the VPS, behind nginx at **https://asknone.com/pilot/**, protected by a browser password. Mock data only. The marketing site at
`/` is untouched. Access details are in `pilot_runs/PILOT_ACCESS.txt` (local, git-ignored): never commit it.

| Piece | Where |
|---|---|
| Code | `/opt/asknone-pilot/app` (previous version in `app.prev` after a redeploy) |
| Python | `/opt/asknone-pilot/venv` (Python 3.12, `requirements.txt` pins) |
| Service | `systemctl status asknone-pilot` (listens on 127.0.0.1:8601 only; nginx is the only way in) |
| Settings and API key | `/etc/asknone-pilot.env` (root only, mode 600) |
| Data | `/var/lib/asknone-pilot/` : `pilot.db` (SQLite), `pilot_log.jsonl` (review log), `llm_budget.json` (calls today) |
| nginx | `/etc/nginx/sites-available/asknone` (`location /pilot/`); backup before the change: `/root/asknone.nginx.before-pilot.bak`; users in `/etc/nginx/pilot.htpasswd` |

## Safety settings in force
- Model calls capped at **400 a day** and **20 a minute** (`ASKNONE_LLM_DAILY_CALLS`, `ASKNONE_LLM_MAX_PER_MINUTE`, counter kept across restarts). Over the cap the app keeps answering from its fixed rules.
- Demo mode, demo patient list and demo staff sign-in are ON because every record is invented. Production mode refuses all of them.
- The pilot password is the only gate: share it only with invited testers.

## Everyday commands (run on the VPS: `ssh -i ~/.ssh/asknone_vps root@191.215.55.169`)
- Read what testers asked: `tail -n 50 /var/lib/asknone-pilot/pilot_log.jsonl` (one JSON line per turn; feedback lines have `kind":"feedback"`).
- Calls used today: `cat /var/lib/asknone-pilot/llm_budget.json`
- Logs: `journalctl -u asknone-pilot -n 100 --no-pager`
- Restart: `systemctl restart asknone-pilot`. **Switch the pilot off:** `systemctl stop asknone-pilot` (nginx then shows 502). Switch the model off only: set `ASKNONE_USE_LLM=0` in `/etc/asknone-pilot.env` and restart.
- Reset the demo data: stop the service, delete `/var/lib/asknone-pilot/pilot.db`, start it (patients are re-created with dates moved to that day).
- Change the password: `htpasswd -b /etc/nginx/pilot.htpasswd pilot <new>`; nginx needs no reload.
- Redeploy new code: commit locally, then `scripts/deploy_pilot.sh` (keeps the previous version for a quick rollback: stop, swap `app` and `app.prev`, start).
- Remove the pilot completely: delete the `location /pilot/` block, `nginx -t && systemctl reload nginx`, `systemctl disable --now asknone-pilot`.

## Before testers are invited
1. Rotate the Anthropic API key (it was shared in a chat) and put the new one in `/etc/asknone-pilot.env`, then restart.
2. Set a spending limit on that key in the Anthropic console.
3. Two more live runs of the P0 cases on separate days (run 1: 20 Dec, run 2: 21 Dec; the rubric needs three).
4. Outside sign-offs still missing: a clinician's review of the danger-sign rules and the wording of the emergency replies, and a native Hindi review.
