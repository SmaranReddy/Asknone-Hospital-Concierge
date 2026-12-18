#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -d .venv ]; then python3 -m venv .venv; fi
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt -r requirements-llm.txt
# Demo mode: everyday questions are answered from mock data. Model wording is on when you are signed in (`ant auth login` or ANTHROPIC_API_KEY).
ASKNONE_DEMO=1 ASKNONE_USE_LLM="${ASKNONE_USE_LLM:-1}" streamlit run app.py
