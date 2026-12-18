@echo off
setlocal
cd /d "%~dp0"
if not exist .venv (
  echo Creating local Python environment...
  py -m venv .venv
  if errorlevel 1 python -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt -r requirements-llm.txt
if errorlevel 1 (
  echo Dependency installation failed. Check your internet connection and Python installation.
  pause
  exit /b 1
)
set ASKNONE_DEMO=1
set ASKNONE_USE_LLM=1
streamlit run app.py
