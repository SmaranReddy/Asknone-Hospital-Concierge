"""One-time-code generation and delivery.

Two providers:

* DemoOtpProvider (ASKNONE_OTP_MODE=demo): product demos, local development and tests. Nothing is sent to any phone. It accepts
  FABRICATED numbers only (the North American fictional range +1 NXX 555-01XX) and makes the code available to the LOCAL DEMO
  OPERATOR only: printed to the server console (ASKNONE_DEMO_OTP_CONSOLE, on by default), listed in the demo-operator panel of
  the internal staff surface (never inside a patient session), and, only when ASKNONE_DEV_OTP_OUTBOX names a file, appended to
  that file for the browser test. The code never appears on the patient sign-in screen or in an error message, and the patient
  still has to type it into the normal sign-in form. It cannot be used when ASKNONE_ENV=production.

* ProviderOtpProvider: the contract for an approved SMS gateway. No gateway adapter ships with AskNone, so provider mode fails
  closed: load_provider() raises OtpConfigError and nobody can sign in, instead of pretending a text was sent. Adding a gateway
  means implementing SmsAdapter, registering it in SMS_ADAPTERS, and passing the hospital's approval and security review.
"""
import json
import os
import re
import secrets
import sys
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import settings

CODE_DIGITS = 6
FABRICATED_NUMBER = re.compile(r"^\+1[2-9]\d{2}55501\d{2}$")      # +1 NXX 555-0100 … 555-0199: reserved for fiction


class OtpConfigError(RuntimeError):
    """Sign-in cannot work with this configuration. Shown to operators, never contains a code."""


class OtpDeliveryError(RuntimeError):
    """The provider did not accept the message. The challenge is withdrawn; nothing claims a code was sent."""


@dataclass(frozen=True)
class Delivery:
    provider: str
    reference: str


def generate_code() -> str:
    return f"{secrets.randbelow(10 ** CODE_DIGITS):0{CODE_DIGITS}d}"


def is_fabricated_number(phone: str) -> bool:
    return bool(FABRICATED_NUMBER.match(phone or ""))


# ---------------------------------------------------------------------------------------------------------------- development
_OUTBOX = {}                 # phone -> [(code, sent_at, expires_at), …], newest last. In-process: tests and the demo panel.
_LOCK = threading.Lock()


def dev_last_code(phone: str):
    """Test helper: the newest code the development provider 'sent' to this number in this process."""
    with _LOCK:
        codes = _OUTBOX.get(phone) or []
        return codes[-1][0] if codes else None


def dev_sent_count(phone: str) -> int:
    with _LOCK:
        return len(_OUTBOX.get(phone) or [])


def dev_clear():
    with _LOCK:
        _OUTBOX.clear()


def demo_recent_codes(now: datetime = None) -> list:
    """For the demo-operator panel: the newest code per fabricated number that has not expired yet. A code that was already used
    or replaced by a newer one is refused at sign-in regardless of what this list shows."""
    now = now or datetime.now(timezone.utc)
    with _LOCK:
        rows = [(phone, codes[-1]) for phone, codes in _OUTBOX.items() if codes]
    return sorted(({"phone": phone, "code": c, "sent_at": sent, "expires_at": exp} for phone, (c, sent, exp) in rows if exp > now),
                  key=lambda r: r["sent_at"], reverse=True)


class DemoOtpProvider:
    name = "demo"

    def __init__(self, outbox_path: str = None, console: bool = True):
        self.outbox_path = outbox_path or None
        self.console = console

    def send(self, phone: str, code: str, ttl_seconds: int) -> Delivery:
        if not is_fabricated_number(phone):          # demo mode never sends a code towards a real-looking number
            raise OtpDeliveryError("the demo provider only accepts fabricated numbers")
        sent = datetime.now(timezone.utc)
        expires = sent + timedelta(seconds=ttl_seconds)
        if self.console:                              # the local operator reads it here; it is a fabricated test identity
            print(f"[AskNone DEMO OTP] {phone}: {code} (expires {expires:%H:%M:%S} UTC, single use). "
                  "Demo mode: test identity, not hospital-verified.", file=sys.stderr, flush=True)
        with _LOCK:
            _OUTBOX.setdefault(phone, []).append((code, sent, expires))
            if self.outbox_path:
                path = Path(self.outbox_path)
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"phone": phone, "code": code, "ttl_seconds": ttl_seconds,
                                         "sent_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                         "note": "demo OTP outbox: fabricated numbers only"}) + "\n")
        return Delivery(self.name, "dev-" + secrets.token_hex(6))


# ---------------------------------------------------------------------------------------------------------------- provider
class SmsAdapter(ABC):
    """Contract for an approved SMS gateway. Credentials come from environment variables or a secret manager only."""
    name = "abstract"
    required_env = ()

    @classmethod
    @abstractmethod
    def from_env(cls, env):
        """Build the adapter from environment variables (never from the repository)."""

    @abstractmethod
    def send_sms(self, phone: str, text: str) -> str:
        """Hand the message to the gateway. Return the gateway's message id; raise on any failure."""


SMS_ADAPTERS = {}            # name -> SmsAdapter subclass. Empty on purpose: no gateway has been approved or integrated.


class ProviderOtpProvider:
    def __init__(self, adapter: SmsAdapter):
        self.adapter = adapter
        self.name = adapter.name

    def send(self, phone: str, code: str, ttl_seconds: int) -> Delivery:
        text = (f"{code} is your AskNone verification code. It expires in {ttl_seconds // 60} minutes. "
                "Hospital staff will never ask you for it.")
        try:
            reference = self.adapter.send_sms(phone, text)
        except Exception as exc:            # the gateway's error text may echo the message, so it is not passed on
            raise OtpDeliveryError(f"{self.name} did not accept the message ({type(exc).__name__})") from None
        if not reference:
            raise OtpDeliveryError(f"{self.name} returned no message id")
        return Delivery(self.name, str(reference))


def load_provider(env=None):
    env = env if env is not None else os.environ
    mode = settings.otp_mode(env)
    if mode == "demo":
        if settings.is_production(env):
            raise OtpConfigError("the demo OTP provider cannot run in production")
        return DemoOtpProvider((env.get("ASKNONE_DEV_OTP_OUTBOX") or "").strip() or None, settings.demo_console_enabled(env))
    name = (env.get("ASKNONE_SMS_PROVIDER") or "").strip().lower()
    adapter_cls = SMS_ADAPTERS.get(name)
    if adapter_cls is None:
        raise OtpConfigError("ASKNONE_OTP_MODE=provider, but no approved SMS adapter is installed"
                             + (f" for ASKNONE_SMS_PROVIDER={name!r}" if name else " (ASKNONE_SMS_PROVIDER is empty)"))
    missing = [k for k in adapter_cls.required_env if not (env.get(k) or "").strip()]
    if missing:
        raise OtpConfigError(f"the {name} SMS adapter is missing: {', '.join(missing)}")
    return ProviderOtpProvider(adapter_cls.from_env(env))


DevelopmentOtpProvider = DemoOtpProvider      # earlier name
