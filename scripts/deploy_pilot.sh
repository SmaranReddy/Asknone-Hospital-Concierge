#!/bin/bash
# Redeploy the pilot code to the VPS (the first install was done by hand; see PILOT_DEPLOYMENT.md).
# usage: scripts/deploy_pilot.sh            (needs the SSH key ~/.ssh/asknone_vps; ships the committed HEAD only, never .env)
set -euo pipefail
HOST=root@191.215.55.169; KEY=~/.ssh/asknone_vps
cd "$(dirname "$0")/.."
git diff --quiet && git diff --cached --quiet || { echo "commit or stash first: only committed code is deployed"; exit 1; }
git archive --format=tar.gz -o /tmp/asknone-pilot.tar.gz HEAD
scp -q -i $KEY /tmp/asknone-pilot.tar.gz $HOST:/tmp/
ssh -i $KEY $HOST 'set -e
  systemctl stop asknone-pilot
  rm -rf /opt/asknone-pilot/app.prev && mv /opt/asknone-pilot/app /opt/asknone-pilot/app.prev
  mkdir /opt/asknone-pilot/app && tar -xzf /tmp/asknone-pilot.tar.gz -C /opt/asknone-pilot/app && rm /tmp/asknone-pilot.tar.gz
  /opt/asknone-pilot/venv/bin/pip install -q -r /opt/asknone-pilot/app/requirements.txt
  chown -R asknone-pilot:asknone-pilot /opt/asknone-pilot
  systemctl start asknone-pilot
  for i in $(seq 1 40); do curl -s -o /dev/null http://127.0.0.1:8601/pilot/_stcore/health && break; sleep 2; done
  echo "health: $(curl -s http://127.0.0.1:8601/pilot/_stcore/health)   (previous version kept in /opt/asknone-pilot/app.prev)"'
