"""PatientIdentityResolver: which patient account a VERIFIED mobile number belongs to.

An OTP proves that someone controls a number. Which hospital patient that is has to come from a source the hospital controls:
in production, the hospital's verified mobile-number mapping (HIS/EMR or registration system). Nothing here accepts a patient ID
from the browser, a URL or a model.

Outcomes: patient | attendant (verified delegation) | none | ambiguous | inactive. Only the first two may sign in.

Demo (ASKNONE_IDENTITY_MODE=demo): DemoRegistryResolver uses the preconfigured DEMO_ACCOUNTS below, reserved FICTIONAL
numbers (+1 202 555-0101 … 0108) mapped to the eight synthetic demo patients, so a product demo needs no hospital data and no
SMS provider. ASKNONE_DEMO_IDENTITY_FILE may point at a local JSON file with other fabricated accounts instead (tests use it for
ambiguous and inactive cases). Either way it refuses real-looking numbers, MIMIC identifiers and patients that do not exist.
These are TEST identities, not hospital-verified; the UI says so on every signed-in screen.
"""
import json
import os
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import delegations, settings
from .otp import is_fabricated_number
from .phone import InvalidPhone, normalise_phone

SYNTHETIC_PATIENT_ID = re.compile(r"^PT-\d{4}$")       # the synthetic demo patients; MIMIC test cases (PT-ME…) cannot sign in
# Preconfigured demo accounts. The numbers are in the North American range reserved for fiction (555-0100 … 555-0199), so they
# cannot reach a real phone, and they map only to the synthetic demo patients. Never MIMIC IDs.
DEMO_ACCOUNTS = tuple({"phone": f"+12025550{100 + n}", "patient_id": f"PT-{1000 + n}", "status": "active"} for n in range(1, 9))
_REGISTRY_KEYS = {"version", "synthetic", "note", "patients"}
_ENTRY_KEYS = {"phone", "patient_id", "status", "note"}


class IdentityConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Resolution:
    status: str                         # patient | attendant | none | ambiguous | inactive
    patient_id: Optional[str] = None
    delegation_id: Optional[int] = None
    display_name: Optional[str] = None

    @property
    def may_sign_in(self) -> bool:
        return self.status in ("patient", "attendant")


class PatientIdentityResolver(ABC):
    name = "abstract"

    @abstractmethod
    def resolve(self, phone_e164: str, now=None) -> Resolution:
        """Map a normalised, verified number to exactly one account, or say why not. `now` is the caller's clock (delegation expiry)."""

    def is_known(self, phone_e164: str, now=None) -> bool:
        """True if the number is in the identity source at all (even if inactive or ambiguous). Decides whether a code is sent."""
        return self.resolve(phone_e164, now).status != "none"


class DemoRegistryResolver(PatientIdentityResolver):
    name = "demo-registry"

    def __init__(self, store, path=None):
        self.store = store
        self.path = Path(path) if path else None
        self.entries = self._validate(self._read() if self.path else {"patients": list(DEMO_ACCOUNTS)})

    def _read(self) -> dict:
        if not self.path.is_file():
            raise IdentityConfigError(f"demo identity file not found ({self.path.name})")
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except ValueError:
            raise IdentityConfigError("demo identity file is not valid JSON")
        if not isinstance(data, dict) or set(data) - _REGISTRY_KEYS:
            raise IdentityConfigError("demo identity file has unknown keys")
        if data.get("version") != 1 or data.get("synthetic") is not True:
            raise IdentityConfigError("demo identity file must say version 1 and synthetic: true")
        return data

    def _validate(self, data: dict) -> list:
        entries = []
        for e in data.get("patients") or []:
            if not isinstance(e, dict) or set(e) - _ENTRY_KEYS:
                raise IdentityConfigError("registry entry has unknown keys")
            try:
                phone = normalise_phone(e.get("phone"), "1")
            except InvalidPhone:
                raise IdentityConfigError("registry entry has an invalid phone number")
            if not is_fabricated_number(phone):
                raise IdentityConfigError("registry entries must use fabricated numbers (+1 NXX 555-01XX)")
            pid = str(e.get("patient_id") or "")
            if not SYNTHETIC_PATIENT_ID.match(pid):
                raise IdentityConfigError("registry entries may only name synthetic demo patients (PT-####), never MIMIC IDs")
            if self.store.get_patient(pid) is None:
                raise IdentityConfigError(f"registry names a patient that does not exist ({pid})")
            status = e.get("status", "active")
            if status not in ("active", "inactive"):
                raise IdentityConfigError("registry entry status must be active or inactive")
            entries.append({"phone": phone, "patient_id": pid, "status": status})
        return entries

    def resolve(self, phone_e164: str, now=None) -> Resolution:
        own = [e for e in self.entries if e["phone"] == phone_e164]
        delegated = delegations.active_delegations_for_phone(self.store, phone_e164, now)
        if not own and not delegated:
            return Resolution("none")
        if len(own) + len(delegated) > 1:          # one number, several accounts: never guess which one is meant
            return Resolution("ambiguous")
        if own:
            e = own[0]
            if e["status"] != "active":
                return Resolution("inactive", e["patient_id"])
            return Resolution("patient", e["patient_id"])
        d = delegated[0]
        if self.store.get_patient(d["patient_id"]) is None:
            return Resolution("inactive", d["patient_id"])
        return Resolution("attendant", d["patient_id"], d["id"], d["attendant_name"])


class HospitalIdentityResolver(PatientIdentityResolver):
    """Placeholder for the hospital's verified mobile-number mapping. Not connected: construction fails closed."""
    name = "hospital"

    def __init__(self, *_args, **_kwargs):
        raise IdentityConfigError("ASKNONE_IDENTITY_MODE=hospital, but no hospital-approved identity source is connected")

    def resolve(self, phone_e164: str, now=None) -> Resolution:          # pragma: no cover - unreachable until a source is connected
        raise IdentityConfigError("not connected")


def load_resolver(store, env=None) -> PatientIdentityResolver:
    env = env if env is not None else os.environ
    if settings.identity_mode(env) == "hospital":
        return HospitalIdentityResolver(store)
    if settings.is_production(env):
        raise IdentityConfigError("demo identities cannot be used in production")
    return DemoRegistryResolver(store, (env.get("ASKNONE_DEMO_IDENTITY_FILE") or "").strip() or None)


DevelopmentRegistryResolver = DemoRegistryResolver      # earlier name
