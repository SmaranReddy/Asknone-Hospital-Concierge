"""Builds StaffAuth from the configuration. Fails closed: no StaffAuth object means nobody can open a staff section.

Modes (ASKNONE_STAFF_AUTH, ADR-009):
- off:  no staff sign-in.
- demo: fabricated "(demo)" directory + one-time codes for the local operator. Never in production.
- oidc: the hospital identity provider. Needs a valid [auth] secrets section, ASKNONE_STAFF_OIDC_ISSUER, vetted library versions
        and a hospital (non-demo) directory with identity bindings. ANY gap returns no StaffAuth with the reason; there is never a
        fallback to demo sign-in.
"""
import os

from ..auth import settings
from . import directory, oidc
from .service import DemoStaffDelivery, StaffAuth


def build(store, env=None, clock=None, auth_section=None):
    """(StaffAuth, None) when staff sign-in can work, else (None, reason for the operator).

    `auth_section` is the [auth] secrets section; by default it is read from Streamlit's secrets store (tests pass a dict)."""
    env = env if env is not None else os.environ
    try:
        mode = settings.staff_auth_mode(env)
        if mode == "off":
            return None, "Staff sign-in is off (ASKNONE_STAFF_AUTH=off)."
        production = settings.is_production(env)
        if mode == "oidc":
            cfg, problems = oidc.validate(oidc.read_auth_section() if auth_section is None else auth_section, env, production)
            if problems:
                return None, "Hospital sign-in is not configured: " + "; ".join(problems)
            accounts, demo = directory.load(store.hospital, env)
            if demo:
                return None, "Hospital sign-in needs the hospital staff directory, not the demo directory (ADR-009)."
            if production and any(oidc.is_loopback_or_plain(iss) for a in accounts for iss, _sub in a.identities):
                return None, "Production refuses identity bindings to a non-HTTPS or loopback issuer (a test provider)."
            if not any(iss == cfg.issuer for a in accounts for iss, _sub in a.identities):
                return None, f"No staff account is bound to the configured issuer {cfg.issuer!r}."
            return StaffAuth(store, accounts, False, None, settings.auth_secret(env), clock=clock, oidc_settings=cfg), None
        # demo
        if production:                                       # validate_startup refuses this too; defence in depth
            return None, "Demo staff sign-in cannot run in production."
        accounts, demo = directory.load(store.hospital, env)
        if not demo:
            return None, ("One-time staff codes work only with the demo directory; a hospital directory needs the hospital identity provider "
                          "(ASKNONE_STAFF_AUTH=oidc).")
        delivery = DemoStaffDelivery((env.get("ASKNONE_DEV_OTP_OUTBOX") or "").strip() or None,
                                     (env.get("ASKNONE_DEMO_OTP_CONSOLE") or "1").strip() != "0")
        return StaffAuth(store, accounts, demo, delivery, settings.auth_secret(env), clock=clock), None
    except (settings.StartupError, directory.DirectoryError) as exc:
        return None, str(exc)
