"""OpenID Connect staff sign-in: configuration checks and the AskNone policy applied to a verified login (ADR-009).

Who does what:
- Streamlit's st.login runs the authorization-code flow, and Authlib (a maintained library) validates the ID token: signature
  against the provider's JWKS, issuer against the discovery document, expiry, nonce and authorised party. AskNone never parses or
  verifies a token itself and implements no cryptography.
- This module checks the configuration (fail closed), then applies AskNone's own policy to the already-verified claims that
  Streamlit exposes as st.user:
    * the issuer must be exactly the configured hospital issuer (ASKNONE_STAFF_OIDC_ISSUER);
    * the audience must contain our client id (Authlib alone accepts a foreign audience when `azp` names us);
    * the stable subject claim (default `sub`; per-provider choice) must be present;
    * the login must be FRESH (issued within FRESH_LOGIN_SECONDS): Streamlit's login cookie lives ~30 days and would otherwise
      outlive AskNone's 30-minute idle / 12-hour absolute limits and survive "sign out";
    * the nonce must be present (it keys the one-session-per-login rule in StaffAuth).
  Mapping (issuer, subject) to a staff account, and every permission, stay in AskNone (directory + StaffScope).

Configuration (secrets come only from Streamlit's secrets store, i.e. a secrets.toml or a Kubernetes-style secrets directory
outside the repository, selected with `--secrets.files`; never from the repo or ordinary config):
  [auth] redirect_uri, cookie_secret (>= 32 chars), client_id, client_secret, server_metadata_url   (one provider, flat form)
  ASKNONE_STAFF_OIDC_ISSUER         exact `iss` of the hospital provider (not a secret)
  ASKNONE_STAFF_OIDC_SUBJECT_CLAIM  stable subject claim, default `sub` (a hospital decision: e.g. Entra ID `oid`)
"""
import hashlib
import ipaddress
import os
from dataclasses import dataclass
from importlib import metadata
from typing import Optional
from urllib.parse import urlparse

# Versions vetted for this integration (see ADR-009 "Library versions"). Older Authlib has JWS signature-bypass and HMAC
# algorithm-confusion advisories; Streamlit < 1.52.2 cannot run Authlib >= 1.6.6, and < 1.54.0 has open advisories.
VETTED = {"streamlit": (1, 54, 0), "Authlib": (1, 9, 11)}
REQUIRED_KEYS = ("redirect_uri", "cookie_secret", "client_id", "client_secret", "server_metadata_url")
MIN_COOKIE_SECRET = 32
CALLBACK_PATH = "/oauth2callback"
FRESH_LOGIN_SECONDS = 300          # a login must reach AskNone within 5 minutes of the provider issuing it
CLOCK_SKEW_SECONDS = 120


class OidcConfigError(ValueError):
    pass


@dataclass(frozen=True)
class OidcSettings:
    issuer: str
    client_id: str
    subject_claim: str = "sub"

    @property
    def provider_label(self) -> str:
        """Recorded on sessions, approvals and activations: which identity provider vouched for the person."""
        return f"oidc:{self.issuer}"


def _version(dist: str) -> Optional[tuple]:
    try:
        raw = metadata.version(dist)
    except metadata.PackageNotFoundError:
        return None
    parts = []
    for piece in raw.split(".")[:3]:
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts + [0] * (3 - len(parts)))


def dependency_problems(version=_version) -> list:
    """OIDC refuses to run on libraries older than the vetted ones (a rebuilt environment must not bring back known flaws)."""
    problems = []
    for dist, minimum in VETTED.items():
        have = version(dist)
        if have is None:
            problems.append(f"OIDC staff sign-in needs {dist} >= {'.'.join(map(str, minimum))}, which is not installed")
        elif have < minimum:
            problems.append(f"OIDC staff sign-in needs {dist} >= {'.'.join(map(str, minimum))} (installed: "
                            f"{'.'.join(map(str, have))})")
    return problems


def is_loopback_or_plain(url: str) -> bool:
    """True for http:// or a loopback / localhost host: acceptable for a local test provider, never in production."""
    u = urlparse(url or "")
    if u.scheme != "https":
        return True
    host = (u.hostname or "").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def read_auth_section() -> dict:
    """The [auth] section of Streamlit's secrets store, as a plain dict ({} when absent). Never logged."""
    try:
        import streamlit as st
        section = st.secrets.get("auth")
    except Exception:                              # no secrets file at all: not configured
        return {}
    if section is None:
        return {}
    return section.to_dict() if hasattr(section, "to_dict") else dict(section)


def validate(section: dict, env=None, production: bool = False) -> tuple:
    """(OidcSettings, []) when OIDC can run, else (None, problems). Problems never contain secret values."""
    env = env if env is not None else os.environ
    problems = list(dependency_problems())
    section = section or {}
    missing = [k for k in REQUIRED_KEYS if not str(section.get(k) or "").strip()]
    if missing:
        problems.append(f"the [auth] secrets section is missing {', '.join(missing)}")
    nested = [k for k, v in section.items() if isinstance(v, dict) and k != "client_kwargs"]
    if nested:
        problems.append(f"configure exactly one provider in the flat [auth] form; named provider sections are not supported "
                        f"({', '.join(sorted(nested))})")
    if len(str(section.get("cookie_secret") or "")) < MIN_COOKIE_SECRET:
        problems.append(f"[auth] cookie_secret must be at least {MIN_COOKIE_SECRET} characters")
    redirect = str(section.get("redirect_uri") or "")
    if redirect and urlparse(redirect).path.rstrip("/") != CALLBACK_PATH:
        problems.append(f"[auth] redirect_uri must end with {CALLBACK_PATH}")
    issuer = (env.get("ASKNONE_STAFF_OIDC_ISSUER") or "").strip()
    if not issuer:
        problems.append("ASKNONE_STAFF_OIDC_ISSUER must name the hospital identity provider's exact issuer")
    subject_claim = (env.get("ASKNONE_STAFF_OIDC_SUBJECT_CLAIM") or "sub").strip()
    if not subject_claim.replace("_", "").isalnum():
        problems.append("ASKNONE_STAFF_OIDC_SUBJECT_CLAIM must be a claim name such as sub or oid")
    if production:
        for name, url in (("[auth] redirect_uri", redirect), ("[auth] server_metadata_url", str(section.get("server_metadata_url") or "")),
                          ("ASKNONE_STAFF_OIDC_ISSUER", issuer)):
            if url and is_loopback_or_plain(url):
                problems.append(f"production refuses {name} that is not HTTPS on a real host")
        if (env.get("AUTHLIB_INSECURE_TRANSPORT") or "").strip():
            problems.append("production refuses AUTHLIB_INSECURE_TRANSPORT: identity traffic must use HTTPS")
    if problems:
        return None, problems
    return OidcSettings(issuer, str(section["client_id"]).strip(), subject_claim), []


def subject_hash(issuer: str, subject: str) -> str:
    """Opaque reference for audit records: who signed in, without storing the provider's identifier in the audit log."""
    return hashlib.sha256(f"{issuer}|{subject}".encode()).hexdigest()[:16]


def login_key(issuer: str, subject: str, iat, nonce: str) -> str:
    """One provider login = one AskNone session: the key under which a login is consumed."""
    return hashlib.sha256(f"{issuer}|{subject}|{iat}|{nonce}".encode()).hexdigest()


def claims_problem(claims: dict, settings: OidcSettings, now_ts: float) -> Optional[tuple]:
    """None when the verified claims satisfy AskNone's policy, else (status, reason). status: invalid | stale."""
    if not isinstance(claims, dict) or claims.get("is_logged_in") is not True:
        return "invalid", "not signed in at the identity provider"
    if claims.get("iss") != settings.issuer:
        return "invalid", "issuer is not the configured hospital identity provider"
    aud = claims.get("aud")
    auds = aud if isinstance(aud, list) else [aud]
    if settings.client_id not in auds:
        return "invalid", "the ID token was not issued to AskNone (audience)"
    subject = claims.get(settings.subject_claim)
    if not (isinstance(subject, str) and subject.strip()):
        return "invalid", f"the stable subject claim {settings.subject_claim!r} is missing"
    nonce = claims.get("nonce")
    if not (isinstance(nonce, str) and nonce):
        return "invalid", "the login has no nonce"
    iat = claims.get("iat")
    if isinstance(iat, bool) or not isinstance(iat, (int, float)):
        return "invalid", "the login has no issue time"
    if iat > now_ts + CLOCK_SKEW_SECONDS:
        return "invalid", "the login is dated in the future"
    if now_ts - iat > FRESH_LOGIN_SECONDS:
        return "stale", "the login is not fresh; sign in again"
    return None
