"""Who may open the hosted demonstration (ADR-019): access accounts, password hashes and the signed gate cookie.

This gate stands in FRONT of AskNone. It does not replace patient or staff sign-in: past the gate, both still need a one-time code.

- Accounts: `username:role:salt:hash` separated by commas (ASKNONE_DEMO_ACCESS, given only to the gate container). scrypt, no clear
  passwords. Roles: `operator` (control panel and one-time codes) and `guest` (the product only; codes come from the operator).
- Cookie: `__Host-` prefixed, Secure, HttpOnly, SameSite=Lax, HMAC-SHA256 signed, 12 h. scripts/demo_gate.py issues and checks it
  for every request, and the app checks it again on every run, so a proxy mistake does not open the demo.
- Changing ASKNONE_DEMO_GATE_SECRET signs everybody out.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import time
from dataclasses import dataclass
from typing import Optional

from .public_demo import GATE_SECRET, MIN_SECRET

COOKIE = "__Host-asknone_demo"
ROLES = ("operator", "guest")
TTL = 12 * 3600
MIN_PASSWORD = 8          # short on purpose, for a temporary synthetic demo; the gate's attempt limits are what make it safe. Use random ones.
_USER = re.compile(r"^[a-z][a-z0-9_-]{2,31}$")


@dataclass(frozen=True)
class Access:
    username: str
    role: str
    expires: int

    @property
    def operator(self) -> bool:
        return self.role == "operator"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)


def account_entry(username: str, role: str, password: str) -> str:
    if not _USER.match(username) or role not in ROLES:
        raise ValueError(f"username: 3-32 lower-case letters, digits, - or _; role: {' or '.join(ROLES)}")
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"the password needs at least {MIN_PASSWORD} characters")
    salt = os.urandom(16)
    return f"{username}:{role}:{_b64(salt)}:{_b64(_scrypt(password, salt))}"


def parse_accounts(text: str) -> dict:
    out = {}
    for item in filter(None, (x.strip() for x in (text or "").split(","))):
        parts = item.split(":")
        if len(parts) != 4 or not _USER.match(parts[0]) or parts[1] not in ROLES or parts[0] in out or len(_unb64(parts[3])) != 32:
            raise ValueError("ASKNONE_DEMO_ACCESS has a malformed or repeated entry (create entries with scripts/demo_gate.py --add)")
        out[parts[0]] = (parts[1], _unb64(parts[2]), _unb64(parts[3]))
    if not any(role == "operator" for role, _s, _h in out.values()):
        raise ValueError("ASKNONE_DEMO_ACCESS needs at least one operator account")
    return out


def check_password(accounts: dict, username: str, password: str) -> Optional[str]:
    """The account's role, or None. An unknown name costs the same work as a wrong password."""
    role, salt, want = accounts.get(username, (None, b"\0" * 16, b"\0" * 32))
    ok = hmac.compare_digest(_scrypt(password[:256], salt), want)
    return role if ok and role else None


def _key(env=None) -> bytes:
    value = ((env if env is not None else os.environ).get(GATE_SECRET) or "").strip()
    if len(value) < MIN_SECRET:
        raise ValueError(f"{GATE_SECRET} needs at least {MIN_SECRET} characters")
    return hmac.new(value.encode(), b"asknone-demo-gate-v1", hashlib.sha256).digest()


def issue(username: str, role: str, env=None, now: Optional[float] = None) -> str:
    body = _b64(json.dumps({"u": username, "r": role, "x": int((now or time.time()) + TTL)}, separators=(",", ":")).encode())
    return f"{body}.{_b64(hmac.new(_key(env), body.encode(), hashlib.sha256).digest())}"


def verify(token, env=None, now: Optional[float] = None) -> Optional[Access]:
    try:
        body, _, sig = str(token or "").partition(".")
        if not hmac.compare_digest(_unb64(sig), hmac.new(_key(env), body.encode(), hashlib.sha256).digest()):
            return None
        d = json.loads(_unb64(body))
        return Access(d["u"], d["r"], d["x"]) if d["r"] in ROLES and d["x"] > (now or time.time()) else None
    except (ValueError, KeyError, TypeError):
        return None


def current(cookies) -> Optional[Access]:
    """The access account behind this browser connection (the app's own check, behind the gate's)."""
    return verify(cookies.get(COOKIE))
