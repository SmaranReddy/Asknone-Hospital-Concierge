"""Builds PatientAuth from the configuration. Configuration errors are returned as text for the operator, never raised to a patient."""
import os

from . import settings
from .identity import IdentityConfigError, load_resolver
from .otp import OtpConfigError, load_provider
from .service import PatientAuth


def build(store, env=None, resolver=None):
    """(PatientAuth, None) when sign-in can work, else (None, reason). Fails closed: no auth object means nobody signs in.
    `resolver`: the hospital's own identity source, if it has one (tenancy/profiles.py); otherwise the configured one."""
    env = env if env is not None else os.environ
    try:
        provider = load_provider(env)
        resolver = resolver(store) if resolver else load_resolver(store, env)
        return PatientAuth(store, provider, resolver, settings.auth_secret(env), idle_minutes=settings.session_idle_minutes(env),
                           absolute_hours=settings.session_absolute_hours(env)), None
    except (OtpConfigError, IdentityConfigError, settings.StartupError) as exc:
        return None, str(exc)
