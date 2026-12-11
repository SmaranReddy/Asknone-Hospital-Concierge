"""Test package. Tests never read a developer's .env or Streamlit secrets (see asknone_hospital/config.py)."""
import os

os.environ["ASKNONE_NO_DOTENV"] = "1"
