"""Test package. Tests never read a developer's .env or Streamlit secrets (see asknone_hospital/config.py), and never pick up a
developer's MIMIC database: the MIMIC tests point ASKNONE_MIMIC_DB_PATH at their own fabricated fixture explicitly."""
import os

os.environ["ASKNONE_NO_DOTENV"] = "1"
os.environ.pop("ASKNONE_MIMIC_DB_PATH", None)
