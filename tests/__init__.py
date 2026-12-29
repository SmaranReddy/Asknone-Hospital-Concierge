"""Test package. Tests never read a developer's .env or Streamlit secrets (see asknone_hospital/config.py), and never pick up a
developer's MIMIC database: the MIMIC tests point ASKNONE_MIMIC_DB_PATH at their own fabricated fixture explicitly."""
import os
import sys
import tempfile

os.environ["ASKNONE_NO_DOTENV"] = "1"
os.environ.pop("ASKNONE_MIMIC_DB_PATH", None)
# Patient sign-in: tests use the built-in demo accounts and the in-process demo OTP outbox. A developer's shell settings must not
# switch modes, and demo codes are not printed to the test output.
for _k in ("ASKNONE_ENV", "ASKNONE_OTP_MODE", "ASKNONE_IDENTITY_MODE", "ASKNONE_APP_SURFACE", "ASKNONE_DEMO_IDENTITY_FILE",
           "ASKNONE_DEV_OTP_OUTBOX", "ASKNONE_SMS_PROVIDER", "ASKNONE_SESSION_IDLE_MINUTES", "ASKNONE_SESSION_ABSOLUTE_HOURS",
           "ASKNONE_HOSPITAL_CONFIG"):           # tests use the bundled demo manifest unless a test passes another one explicitly
    os.environ.pop(_k, None)
os.environ["ASKNONE_DEMO_OTP_CONSOLE"] = "0"

# Tests must never open data/asknone_demo.db. Each test sets its own ASKNONE_DB_PATH, but a screen test that times out can go on running after
# that setting is gone, and would then open (and change) the default database. This is what it finds instead.
_PRESERVED = os.path.normcase(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "asknone_demo.db"))


def _refuse_preserved(event, args):
    """And a hard stop: no test process can open that file, by any route in Python, for reading or for writing."""
    if event in ("open", "sqlite3.connect", "shutil.copyfile", "os.remove", "os.rename") and args and isinstance(args[0], (str, bytes, os.PathLike)):
        name = os.fsdecode(args[0])
        if "asknone_demo.db" in name:                     # also as a sqlite URI, relative or absolute
            path = name.partition("?")[0]
            if path.startswith("file:"):
                path = path[5:].lstrip("/") if os.name == "nt" else "/" + path[5:].lstrip("/") if path[5:6] == "/" else path[5:]
            path = os.path.normcase(os.path.abspath(path))
            if path.startswith(_PRESERVED):
                raise RuntimeError("a test tried to open data/asknone_demo.db, which is preserved")


sys.addaudithook(_refuse_preserved)
os.environ.setdefault("ASKNONE_DB_PATH", os.path.join(tempfile.gettempdir(), f"asknone-tests-stray-{os.getpid()}.db"))
