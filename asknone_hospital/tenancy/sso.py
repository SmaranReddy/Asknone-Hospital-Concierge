"""Single sign-on for the multi-tenant backend: the server validates the identity provider's ID token itself (ADR-023).

Nothing the browser or the administration screens say about a login is believed. The signature is checked against the provider's published keys
with joserfc (the library Authlib uses), then AskNone's sign-in policy of ADR-009 applies (exact issuer, our client id in the audience, stable
subject, a login at most five minutes old), and Identity uses each login once.

ASKNONE_BACKEND_AUTH=oidc needs:
  ASKNONE_STAFF_OIDC_ISSUER         exact issuer
  ASKNONE_STAFF_OIDC_CLIENT_ID      this application's client id at the provider
  ASKNONE_STAFF_OIDC_SUBJECT_CLAIM  the stable ACCOUNT claim, default sub
  ASKNONE_STAFF_OIDC_PERSON_CLAIM   the claim that names the PERSON, e.g. an employee number that all accounts of one human share. An e-mail
                                    address or an account id does not do that. Without it people sign in, but nobody counts as an independently
                                    verified person, and nothing that needs independent approval can be approved.
"""
import hashlib
import os
import threading
import time

import requests

from ..staff import oidc

ALGORITHMS = ["RS256", "PS256", "ES256"]
KEYS_FOR_SECONDS = 600
NOT_A_PERSON = {"sub", "email", "preferred_username", "upn", "name", "nonce", "sid", "jti", "at_hash", "iss", "aud", "azp", "email_verified"}


class SsoError(ValueError):
    pass


class IdTokens:
    """verify(id_token) -> claims, or SsoError. `settings` is the ADR-009 OidcSettings."""

    def __init__(self, settings: oidc.OidcSettings, person_claim=None, fetch=None):
        self.settings, self.person_claim = settings, person_claim
        self._fetch = fetch or self._get
        self._keys, self._until, self._lock = None, 0.0, threading.Lock()

    @classmethod
    def from_env(cls, env=None):
        env = env if env is not None else os.environ
        issuer, client = ((env.get(k) or "").strip() for k in ("ASKNONE_STAFF_OIDC_ISSUER", "ASKNONE_STAFF_OIDC_CLIENT_ID"))
        if not issuer or not client:
            raise SsoError("ASKNONE_BACKEND_AUTH=oidc needs ASKNONE_STAFF_OIDC_ISSUER and ASKNONE_STAFF_OIDC_CLIENT_ID")
        if not issuer.startswith("https://") and not issuer.startswith(("http://localhost:", "http://127.0.0.1:")):
            raise SsoError("the identity provider must use HTTPS (plain HTTP only on this computer, for tests)")
        person = (env.get("ASKNONE_STAFF_OIDC_PERSON_CLAIM") or "").strip() or None
        if person in NOT_A_PERSON:
            raise SsoError(f"ASKNONE_STAFF_OIDC_PERSON_CLAIM={person} names an account or a login, not a person")
        return cls(oidc.OidcSettings(issuer, client, (env.get("ASKNONE_STAFF_OIDC_SUBJECT_CLAIM") or "sub").strip()), person)

    @staticmethod
    def _get(url):
        r = requests.get(url, timeout=5, allow_redirects=False)
        r.raise_for_status()
        return r.json()

    def _key_set(self, fresh=False):
        from joserfc.jwk import KeySet
        with self._lock:
            if self._keys is None or fresh or time.monotonic() > self._until:
                meta = self._fetch(self.settings.issuer.rstrip("/") + "/.well-known/openid-configuration")
                if meta.get("issuer") != self.settings.issuer:
                    raise SsoError("the identity provider's metadata names another issuer")
                if self.settings.issuer.startswith("https://") and not str(meta.get("jwks_uri")).startswith("https://"):
                    raise SsoError("the identity provider's keys must be served over HTTPS")
                self._keys, self._until = KeySet.import_key_set(self._fetch(meta["jwks_uri"])), time.monotonic() + KEYS_FOR_SECONDS
            return self._keys

    def verify(self, id_token):
        from joserfc import jwt
        from joserfc.errors import JoseError
        for attempt in (False, True):                     # a second try with fresh keys: the provider may have rotated them
            try:
                claims = dict(jwt.decode(id_token, self._key_set(attempt), algorithms=ALGORITHMS).claims)
                break
            except (JoseError, ValueError, KeyError, TypeError, requests.RequestException) as exc:
                if attempt:
                    raise SsoError("the sign-in token could not be verified") from exc
        exp = claims.get("exp")
        if isinstance(exp, bool) or not isinstance(exp, (int, float)) or exp < time.time() - oidc.CLOCK_SKEW_SECONDS:
            raise SsoError("the sign-in token has expired")
        return {**claims, "is_logged_in": True}

    def person_key(self, claims):
        """An opaque key of the human being, or None when the provider does not vouch for one."""
        value = claims.get(self.person_claim) if self.person_claim else None
        if isinstance(value, bool) or not isinstance(value, (str, int)) or not str(value).strip():
            return None
        return hashlib.sha256(f"{self.settings.issuer}|person|{str(value).strip().lower()}".encode()).hexdigest()
