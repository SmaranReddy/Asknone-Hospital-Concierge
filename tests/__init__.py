"""Test package. Tests never read a developer's .env or Streamlit secrets (see asknone_hospital/config.py), and never pick up a
developer's MIMIC database: the MIMIC tests point ASKNONE_MIMIC_DB_PATH at their own fabricated fixture explicitly."""
import os

os.environ["ASKNONE_NO_DOTENV"] = "1"
os.environ.pop("ASKNONE_MIMIC_DB_PATH", None)
# Patient sign-in: tests use the built-in demo accounts and the in-process demo OTP outbox. A developer's shell settings must not
# switch modes, and demo codes are not printed to the test output.
for _k in ("ASKNONE_ENV", "ASKNONE_OTP_MODE", "ASKNONE_IDENTITY_MODE", "ASKNONE_RELATIVE_ID_CHECK", "ASKNONE_APP_SURFACE", "ASKNONE_DEMO_IDENTITY_FILE",
           "ASKNONE_DEV_OTP_OUTBOX", "ASKNONE_SMS_PROVIDER", "ASKNONE_SESSION_IDLE_MINUTES", "ASKNONE_SESSION_ABSOLUTE_HOURS",
           "ASKNONE_HOSPITAL_CONFIG"):           # tests use the bundled demo manifest unless a test passes another one explicitly
    os.environ.pop(_k, None)
os.environ["ASKNONE_DEMO_OTP_CONSOLE"] = "0"
