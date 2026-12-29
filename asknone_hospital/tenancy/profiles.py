"""Which patient a verified number belongs to, for a SYNTHETIC hospital that keeps registration details (ADR-024).

Each hospital answers from its own rows, so the same number can be two different people at two hospitals and one hospital never learns about the
other. Fabricated numbers only (+1 NXX 555-01XX), demo sign-in only: production still has no approved identity source (auth/identity.py).
A hospital uses it when it says so (deployment_meta `patient_identity` = `profiles`); every other hospital keeps the demo registry.
"""
import hashlib
import os
import re

from ..auth import settings
from ..auth.identity import DemoRegistryResolver, IdentityConfigError
from ..auth.otp import is_fabricated_number
from ..auth.phone import InvalidPhone, normalise_phone

UHID = re.compile(r"^[A-Za-z]{2,5}\s?-?\d{5,10}$")


class ProfileResolver(DemoRegistryResolver):
    name = "patient-profiles"

    def __init__(self, store):
        if settings.is_production() or settings.identity_mode() != "demo" or not store.synthetic:
            raise IdentityConfigError("registration details of a synthetic hospital are for demo sign-in only")
        self.store, self.entries = store, []

    def _own(self, phone_e164):
        if not is_fabricated_number(phone_e164):
            return []
        with self.store.connect(False) as con:
            return [{"patient_id": r["patient_id"], "status": "active"} for r in
                    con.execute("SELECT patient_id FROM patient_profiles WHERE mobile=?", (phone_e164,)).fetchall()]


def resolver_for(store):
    return ProfileResolver if store.deployment_meta().get("patient_identity") == "profiles" else None


def open_demo(store):
    """True when patients of this synthetic hospital are shown without proving who they are (ASKNONE_DEMO_PICKER=1, for presenting; ADR-026).
    Every condition is needed. Production refuses the setting at start-up and the demo sign-in as well."""
    return bool(os.environ.get("ASKNONE_DEMO_PICKER") == "1" and settings.is_demo() and not settings.is_production() and store.synthetic and resolver_for(store))


def demo_patient(store, typed=None):
    """The patient the demonstration opens: the one with this mobile number or UHID, or the hospital's example patient. None if there is none."""
    if not open_demo(store):
        return None
    if not (typed or "").strip():
        return store.deployment_meta().get("demo_patient")
    try:
        found = ProfileResolver(store)._own(normalise_phone(number_for(store, typed)))
    except InvalidPhone:
        return None
    return found[0]["patient_id"] if len(found) == 1 else None


def number_for(store, typed):
    """A UHID stands for the number registered with it. An unknown UHID becomes a number nobody has, so the answer, the waiting time and the
    limits are the same as for a known one and nobody can find out which UHIDs exist."""
    typed = (typed or "").strip()
    if not UHID.match(typed) or resolver_for(store) is None:
        return typed
    uhid = re.sub(r"[\s-]", "", typed).upper()
    with store.connect(False) as con:
        r = con.execute("SELECT mobile FROM patient_profiles WHERE uhid=?", (uhid,)).fetchone()
    return r["mobile"] if r and r["mobile"] else "+999" + str(int(hashlib.sha256(f"{store.tenant_id}|{uhid}".encode()).hexdigest(), 16))[:10]
