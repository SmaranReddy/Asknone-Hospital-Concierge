"""Builds StaffAuth from the configuration. Fails closed: no StaffAuth object means nobody can open a staff section."""
import os

from ..auth import settings
from . import directory
from .service import DemoStaffDelivery, StaffAuth


def build(store, env=None, clock=None):
    """(StaffAuth, None) when staff sign-in can work, else (None, reason for the operator)."""
    env = env if env is not None else os.environ
    try:
        mode = settings.staff_auth_mode(env)
        if mode == "off":
            return None, "Staff sign-in is off (ASKNONE_STAFF_AUTH=off)."
        if settings.is_production(env):                      # validate_startup refuses this too; defence in depth
            return None, "Demo staff sign-in cannot run in production."
        accounts, demo = directory.load(store.hospital, env)
        if not demo:
            return None, "A non-demo staff directory needs the hospital identity provider, which is not built (ADR-009)."
        delivery = DemoStaffDelivery((env.get("ASKNONE_DEV_OTP_OUTBOX") or "").strip() or None,
                                     (env.get("ASKNONE_DEMO_OTP_CONSOLE") or "1").strip() != "0")
        return StaffAuth(store, accounts, demo, delivery, settings.auth_secret(env), clock=clock), None
    except (settings.StartupError, directory.DirectoryError) as exc:
        return None, str(exc)
