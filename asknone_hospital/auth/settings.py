"""Authentication settings and the startup guard.

  ASKNONE_ENV             development (default) | production
  ASKNONE_OTP_MODE        demo | provider               (production: must be provider; "development" is accepted as "demo")
  ASKNONE_IDENTITY_MODE   demo | hospital               (production: must be hospital; "development" is accepted as "demo")
  ASKNONE_DEMO_OTP_CONSOLE  1 (default) prints demo codes to the server console for the local operator; 0 turns that off
  ASKNONE_APP_SURFACE     all | patient | staff         (production: patient or staff, deployed separately; 'all' (local demo:
                          patient sign-in + staff sections in one process) is refused in production. 'staff' serves only the
                          staff sections and, in production, requires ASKNONE_STAFF_AUTH=oidc fully configured)
  ASKNONE_AUTH_SECRET     HMAC key for OTP and phone hashes (production: required, at least 32 characters)
  ASKNONE_SESSION_IDLE_MINUTES (default 15) · ASKNONE_SESSION_ABSOLUTE_HOURS (default 8)
  ASKNONE_STAFF_AUTH      off | demo | oidc             (default: demo in development, off in production; production refuses demo.
                          oidc = the hospital identity provider via st.login (staff/oidc.py): needs the [auth] secrets section,
                          ASKNONE_STAFF_OIDC_ISSUER and vetted library versions. ADR-009)
  ASKNONE_STAFF_DIRECTORY path to the staff directory (default: config/hospitals/<hospital-id>/staff_directory.json)
  ASKNONE_CONFIG_SOURCE   file | registry            (default: file in development, registry in production; production refuses
                          file: a manifest's own approval block is self-declared. ADR-010)
  ASKNONE_HOSPITAL_CONFIG path to the hospital manifest (default: the bundled demo manifest; production: must be 'approved'
                          and must not serve any data domain from the synthetic prototype_record adapter). ADR-008.

`validate_startup()` returns the list of problems; app.py refuses to serve anything while the list is not empty.
"""
import os
import secrets

ENVIRONMENTS = ("development", "production")
OTP_MODES = ("demo", "provider")
IDENTITY_MODES = ("demo", "hospital")
ALIASES = {"development": "demo"}
DEMO_NOTICE = "DEMO MODE — TEST IDENTITY, NOT HOSPITAL-VERIFIED"
SURFACES = ("all", "patient", "staff")
STAFF_AUTH_MODES = ("off", "demo", "oidc")
MIN_SECRET_LENGTH = 32

_PROCESS_SECRET = secrets.token_bytes(32)    # demo/development only: a restart invalidates every outstanding code


class StartupError(RuntimeError):
    pass


def _env(env):
    return env if env is not None else os.environ


def _choice(env, name, allowed, default, aliases=None):
    value = (_env(env).get(name) or "").strip().lower() or default
    value = (aliases or {}).get(value, value)
    if value not in allowed:
        raise StartupError(f"{name}={value!r} is not one of {', '.join(allowed)}")
    return value


def environment(env=None) -> str:
    return _choice(env, "ASKNONE_ENV", ENVIRONMENTS, "development")


def is_production(env=None) -> bool:
    return environment(env) == "production"


def otp_mode(env=None) -> str:
    """No silent default in production: the operator must name the mode."""
    return _choice(env, "ASKNONE_OTP_MODE", OTP_MODES, "" if is_production(env) else "demo", ALIASES)


def identity_mode(env=None) -> str:
    return _choice(env, "ASKNONE_IDENTITY_MODE", IDENTITY_MODES, "" if is_production(env) else "demo", ALIASES)


def relative_id_check(env=None) -> bool:
    """Does the chat ask a signed-in relative for the patient's member ID and date of birth (ADR-018)? Off only in the synthetic demo."""
    return _choice(env, "ASKNONE_RELATIVE_ID_CHECK", ("on", "off"), "on") == "on"


def app_surface(env=None) -> str:
    return _choice(env, "ASKNONE_APP_SURFACE", SURFACES, "patient" if is_production(env) else "all")


def auth_secret(env=None) -> bytes:
    value = _env(env).get("ASKNONE_AUTH_SECRET") or ""
    if value:
        if len(value) < MIN_SECRET_LENGTH:
            raise StartupError(f"ASKNONE_AUTH_SECRET must be at least {MIN_SECRET_LENGTH} characters")
        return value.encode("utf-8")
    if is_production(env):
        raise StartupError("ASKNONE_AUTH_SECRET is required in production")
    return _PROCESS_SECRET


def _int(env, name, default, low, high) -> int:
    raw = (_env(env).get(name) or "").strip()
    try:
        value = int(raw) if raw else default
    except ValueError:
        raise StartupError(f"{name} must be a whole number")
    if not low <= value <= high:
        raise StartupError(f"{name} must be between {low} and {high}")
    return value


def session_idle_minutes(env=None) -> int:
    return _int(env, "ASKNONE_SESSION_IDLE_MINUTES", 15, 1, 120)


def session_absolute_hours(env=None) -> int:
    return _int(env, "ASKNONE_SESSION_ABSOLUTE_HOURS", 8, 1, 24)


def coordination_clock(env=None) -> str:
    """ADR-016: the coordination clock's mode. A simulation is a synthetic-demonstration tool: refused in production, refused on the
    default demo database (its records would carry simulated timestamps), and a malformed value refuses to start rather than falling
    back to the real clock."""
    from .. import clock
    try:
        c = clock.from_env(_env(env))
    except clock.ClockError as exc:
        raise StartupError(str(exc)) from None
    if c.simulated:
        if is_production(env):
            raise StartupError(f"production refuses {clock.ENV}: simulation time is for synthetic demonstrations only; production "
                               "always runs on the real clock")
        from pathlib import Path
        db = (_env(env).get("ASKNONE_DB_PATH") or "").strip()
        demo_db = Path(__file__).resolve().parents[2] / "data" / "asknone_demo.db"
        if not db or Path(db).resolve() == demo_db.resolve():
            raise StartupError(f"{clock.ENV} needs a scratch database: set ASKNONE_DB_PATH (never data/asknone_demo.db)")
    return c.mode


def validate_startup(env=None) -> list:
    """Every reason this configuration must not serve patients. Empty list = may start."""
    problems = []
    checks = [environment, app_surface, auth_secret, staff_auth_mode, coordination_clock]
    try:
        serves_patients = app_surface(env) != "staff"
    except StartupError:
        serves_patients = True
    if serves_patients:                       # patient sign-in settings matter only where patients sign in
        checks += [otp_mode, identity_mode, relative_id_check, session_idle_minutes, session_absolute_hours]
    for check in checks:
        try:
            check(env)
        except StartupError as exc:
            problems.append(str(exc))
    from .. import config_registry
    try:
        config_source = config_registry.source(env)
    except StartupError as exc:
        problems.append(str(exc))
        config_source = None
    manifest, manifest_problems = _manifest(env) if config_source == "file" else (None, [])
    problems += manifest_problems
    from .. import public_demo
    if public_demo.requested(env):                 # a synthetic demo on a public address needs guards development does not have (ADR-019)
        problems += public_demo.problems(env)
    if problems:
        return problems
    if is_production(env):
        surface = app_surface(env)
        if surface == "all":
            problems.append("production refuses ASKNONE_APP_SURFACE=all: deploy the patient surface and the staff surface separately")
        if surface == "patient":
            if otp_mode(env) != "provider":
                problems.append("production refuses ASKNONE_OTP_MODE=demo: codes would not be delivered by an approved SMS provider")
            if identity_mode(env) != "hospital":
                problems.append("production refuses ASKNONE_IDENTITY_MODE=demo: the fabricated demo accounts are not hospital-verified")
            if not relative_id_check(env):
                problems.append("production refuses ASKNONE_RELATIVE_ID_CHECK=off: a relative's session alone would open a real patient's record")
            if staff_auth_mode(env) != "off":
                problems.append("production refuses staff sign-in on the patient surface: the staff surface is a separate deployment, "
                                "so the identity-provider client and its secret never reach the patient-facing process")
        if surface == "staff":
            if staff_auth_mode(env) != "oidc":
                problems.append("the production staff surface needs ASKNONE_STAFF_AUTH=oidc (the hospital identity provider)")
            else:
                from ..staff import oidc
                _cfg, oidc_problems = oidc.validate(oidc.read_auth_section(), env, production=True)
                problems += oidc_problems
        if (_env(env).get("AUTHLIB_INSECURE_TRANSPORT") or "").strip():
            problems.append("production refuses AUTHLIB_INSECURE_TRANSPORT: identity traffic must use HTTPS")
        if (_env(env).get("ASKNONE_DEV_OTP_OUTBOX") or "").strip():
            problems.append("production refuses ASKNONE_DEV_OTP_OUTBOX: codes must never be written to a file")
        if (_env(env).get("ASKNONE_DEMO_IDENTITY_FILE") or "").strip():
            problems.append("production refuses ASKNONE_DEMO_IDENTITY_FILE: demo accounts are not hospital-verified")
        if staff_auth_mode(env) == "demo":
            problems.append("production refuses ASKNONE_STAFF_AUTH=demo: fabricated staff accounts are not hospital-verified")
        if (_env(env).get("ASKNONE_DEMO_OPERATOR_KEY") or "").strip():
            problems.append("production refuses ASKNONE_DEMO_OPERATOR_KEY: there is no demo code panel in production")
        if (_env(env).get("ASKNONE_PILOT_LOG") or "").strip():
            problems.append("production refuses ASKNONE_PILOT_LOG: keeping chat text for review needs a privacy review first")
        if (_env(env).get("ASKNONE_DEMO_PICKER") or "").strip():
            problems.append("production refuses ASKNONE_DEMO_PICKER: choosing a patient from a list skips the patient's own proof of identity")
        if config_source != "registry":
            problems.append("production refuses ASKNONE_CONFIG_SOURCE=file: a manifest's approval block is self-declared; "
                            "production serves only a configuration approved and activated in the registry (ADR-010)")
    return problems


def staff_auth_mode(env=None) -> str:
    """How staff sign in (ADR-009): off | demo | oidc. Whether oidc is fully configured is checked by staff/oidc.validate (at
    startup in production, and by staff/runtime.build everywhere)."""
    default = "off" if is_production(env) else "demo"
    return _choice(env, "ASKNONE_STAFF_AUTH", STAFF_AUTH_MODES, default)


def _manifest(env=None):
    """(HospitalConfig, []) or (None, problems): an invalid hospital manifest stops every environment, not only production."""
    from .. import hospital_config
    try:
        return hospital_config.load(hospital_config.configured_path(_env(env))), []
    except hospital_config.ConfigError as exc:
        return None, [f"hospital manifest {exc.source}: {p}" for p in exc.problems]


def is_demo(env=None) -> bool:
    """True when sign-in uses demo codes or demo identities: DEMO_NOTICE must be on screen."""
    try:
        return otp_mode(env) == "demo" or identity_mode(env) == "demo"
    except StartupError:
        return False


MIN_OPERATOR_KEY_LENGTH = 12


def demo_operator_key(env=None) -> str:
    """Key that unlocks the demo-operator code panel. Empty (the default) = the panel is off and codes are only in the server
    console. Demo OTP mode only; too-short keys count as unset."""
    if otp_mode_or_none(env) != "demo":
        return ""
    key = (_env(env).get("ASKNONE_DEMO_OPERATOR_KEY") or "").strip()
    return key if len(key) >= MIN_OPERATOR_KEY_LENGTH else ""


def otp_mode_or_none(env=None):
    try:
        return otp_mode(env)
    except StartupError:
        return None


def demo_console_enabled(env=None) -> bool:
    """Demo codes are printed to the server console for the local operator (never in demo mode's absence, never in production)."""
    return otp_mode(env) == "demo" and (_env(env).get("ASKNONE_DEMO_OTP_CONSOLE") or "1").strip() != "0"