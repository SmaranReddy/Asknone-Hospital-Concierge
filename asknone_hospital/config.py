"""Load deployment settings into os.environ before the app starts.

Order (first wins, nothing is ever overwritten):
1. Real environment variables (shell, Docker `-e`/`--env-file`, hosting platform settings).
2. `.env` in the repository root (local development; git-ignored). See `.env.example`.
3. Root-level string keys of Streamlit secrets (`.streamlit/secrets.toml` or Streamlit Community Cloud "Secrets").

Secrets stay on the server: they are read by Python only and never rendered into the page.
No third-party dependency: the `.env` parser handles `KEY=value`, optional quotes, comments and blank lines.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KNOWN = ("ANTHROPIC_API_KEY", "ASKNONE_USE_LLM", "ASKNONE_DEMO", "ASKNONE_DB_PATH", "ASKNONE_MIMIC_DB_PATH", "ASKNONE_LLM_MODEL", "ASKNONE_LLM_FAST_MODEL",
         "ASKNONE_HOSPITAL_CONFIG", "ASKNONE_STAFF_AUTH", "ASKNONE_STAFF_DIRECTORY", "ASKNONE_CONFIG_SOURCE", "ASKNONE_EVENT_LOG",
         "ASKNONE_STAFF_OIDC_ISSUER", "ASKNONE_STAFF_OIDC_SUBJECT_CLAIM")   # identifiers, not secrets: [auth] is never copied


def parse_env_file(path: Path) -> dict:
    out = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if key:
            out[key] = value
    return out


def load(env_file: Path = ROOT / ".env", secrets=None) -> list:
    """Fill missing os.environ entries. Returns the names that were set (never their values)."""
    filled = []
    if os.environ.get("ASKNONE_NO_DOTENV") == "1":      # tests: a developer's .env must not switch features on
        return filled
    for key, value in parse_env_file(env_file).items():
        if key not in os.environ and value != "":
            os.environ[key] = value
            filled.append(key)
    if secrets is not None:
        try:
            items = [(k, secrets[k]) for k in KNOWN if k in secrets]
        except Exception:            # no secrets file configured: Streamlit raises on access
            items = []
        for key, value in items:
            if key not in os.environ and isinstance(value, (str, int, bool)) and str(value) != "":
                os.environ[key] = str(value)
                filled.append(key)
    return filled
