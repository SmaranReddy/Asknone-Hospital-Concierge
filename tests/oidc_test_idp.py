"""TEST-ONLY OpenID Connect provider for exercising AskNone staff sign-in (ADR-009) without a hospital identity provider.

    .venv\\Scripts\\python tests\\oidc_test_idp.py --port 8790 --client-id asknone-test --redirect-uri http://localhost:8765/oauth2callback
    (the client secret is read from the environment variable ASKNONE_TEST_IDP_CLIENT_SECRET; never from a file or the command line)

What it is:
- A minimal authorization-code provider: discovery, JWKS, an authorize page that lists test users (click one = sign in as them),
  and a token endpoint that checks the client secret and the one-time code. It binds to 127.0.0.1 only.
- Tokens are signed with an RSA key generated in memory at start-up, using joserfc (the JOSE library Authlib itself uses). Nothing
  here implements cryptography by hand, and AskNone never trusts this module: Streamlit + Authlib validate what it issues exactly
  as they would validate a hospital provider's tokens.
- Some users misbehave ON PURPOSE so the rejection paths can be exercised end to end: expired token, wrong audience, wrong issuer,
  a signature from an unknown key, a wrong nonce, a missing subject, an error response, a token issued hours ago, and a valid
  identity that no AskNone staff account is bound to.

What it is not: a production identity provider. AskNone refuses, in production, any staff identity bound to a loopback issuer
(asknone_hospital/staff/oidc.py), so a deployment cannot be pointed at this by mistake.
"""
import argparse
import html
import json
import os
import secrets
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

from joserfc import jwt
from joserfc.jwk import RSAKey

# Test users: key -> (display label, subject, behaviour). Subjects are bound to fixture staff accounts in
# tests/fixtures/oidc/staff_directory.json; the label is only shown on this provider's page.
USERS = {
    "st-012": ("Harish Bhatt (synthetic supervisor)", "sub-st-012", None),
    "st-013": ("Priya Iyer (synthetic supervisor + config approver)", "sub-st-013", None),
    "st-014": ("Vikram Das (synthetic config editor)", "sub-st-014", None),
    "st-005": ("Sunil Pillai (synthetic coordinator, insurance/admission desk)", "sub-st-005", None),
    "st-006": ("Sr. Latha Menon (synthetic coordinator, ward)", "sub-st-006", None),
    "st-015": ("Sana Ali (synthetic auditor)", "sub-st-015", None),
    "unmapped": ("Valid identity with no AskNone account", "sub-nobody", None),
    "expired": ("BAD: expired ID token", "sub-st-012", "expired"),
    "wrong-aud": ("BAD: ID token for another client", "sub-st-012", "wrong_aud"),
    "wrong-iss": ("BAD: ID token from another issuer", "sub-st-012", "wrong_iss"),
    "bad-signature": ("BAD: signed with an unknown key", "sub-st-012", "bad_signature"),
    "wrong-nonce": ("BAD: wrong nonce", "sub-st-012", "wrong_nonce"),
    "no-sub": ("BAD: no subject claim", "sub-st-012", "no_sub"),
    "stale": ("BAD: valid token issued 3 hours ago", "sub-st-012", "stale"),
    "error": ("BAD: provider returns access_denied", "sub-st-012", "error"),
    "azp-only": ("BAD: audience is another client, azp names this one", "sub-st-012", "azp_only"),
}


PERSONS = {}      # user key -> employee number: which human an account belongs to. Two accounts may share one.


class Provider:
    def __init__(self, port: int, client_id: str, client_secret: str, redirect_uris):
        self.issuer = f"http://localhost:{port}"
        self.port, self.client_id, self.client_secret = port, client_id, client_secret
        self.redirect_uris = set(redirect_uris)
        self.key = RSAKey.generate_key(2048, parameters={"kid": "test-key-1", "use": "sig", "alg": "RS256"})
        # Same kid, different key: a token signed with it must fail signature verification, not "unknown key".
        self.rogue = RSAKey.generate_key(2048, parameters={"kid": "test-key-1", "use": "sig", "alg": "RS256"})
        self.codes = {}                                    # code -> (user key, nonce, client_id, redirect_uri, expires)
        self.lock = threading.Lock()

    def metadata(self):
        return {"issuer": self.issuer, "authorization_endpoint": f"{self.issuer}/authorize",
                "token_endpoint": f"{self.issuer}/token", "jwks_uri": f"{self.issuer}/jwks",
                "response_types_supported": ["code"], "subject_types_supported": ["public"],
                "id_token_signing_alg_values_supported": ["RS256"], "scopes_supported": ["openid", "email", "profile"],
                "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"]}

    def jwks(self):
        return {"keys": [self.key.as_dict(private=False)]}

    def id_token(self, user_key, nonce):
        _label, sub, bad = USERS[user_key]
        now = int(time.time())
        claims = {"iss": self.issuer, "sub": sub, "aud": self.client_id, "iat": now, "exp": now + 600, "auth_time": now,
                  "nonce": nonce, "email": f"{user_key}@staff.test.invalid", "name": _label}
        if user_key in PERSONS:
            claims["employee_number"] = PERSONS[user_key]
        key = self.key
        if bad == "expired":
            claims.update(iat=now - 7200, exp=now - 3600)
        elif bad == "wrong_aud":
            claims["aud"] = "some-other-client"
        elif bad == "wrong_iss":
            claims["iss"] = "http://localhost:1"
        elif bad == "bad_signature":
            key = self.rogue
        elif bad == "wrong_nonce":
            claims["nonce"] = "not-the-nonce-you-sent"
        elif bad == "no_sub":
            claims.pop("sub")
        elif bad == "azp_only":                          # Authlib accepts this shape; AskNone's own aud check must not
            claims.update(aud=["some-other-client"], azp=self.client_id)
        elif bad == "stale":
            claims.update(iat=now - 3 * 3600, auth_time=now - 3 * 3600)
        return jwt.encode({"alg": "RS256", "kid": "test-key-1"}, claims, key)


def make_handler(p: Provider):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):                 # quiet: never echo codes or tokens
            pass

        def _send(self, status, body, ctype="application/json", headers=None):
            data = body if isinstance(body, bytes) else (json.dumps(body) if ctype == "application/json" else body).encode()
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            url = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            if url.path == "/.well-known/openid-configuration":
                return self._send(200, p.metadata())
            if url.path == "/jwks":
                return self._send(200, p.jwks())
            if url.path == "/authorize":
                if q.get("client_id") != p.client_id or q.get("redirect_uri") not in p.redirect_uris or q.get("response_type") != "code":
                    return self._send(400, "<h1>invalid authorization request</h1>", "text/html")
                hidden = "".join(f'<input type="hidden" name="{html.escape(k)}" value="{html.escape(v)}">' for k, v in q.items())
                buttons = "".join(f'<button type="submit" name="user" value="{k}" id="user-{k}">{html.escape(v[0])}</button><br>'
                                  for k, v in USERS.items())
                return self._send(200, f"<html><body><h1>AskNone TEST identity provider</h1><p>Not a hospital system.</p>"
                                       f"<form method='post' action='/authorize'>{hidden}{buttons}</form></body></html>", "text/html")
            return self._send(404, {"error": "not_found"})

        def _form(self):
            n = int(self.headers.get("Content-Length") or 0)
            return {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode()).items()}

        def do_POST(self):
            url = urlparse(self.path)
            f = self._form()
            if url.path == "/authorize":
                if f.get("client_id") != p.client_id or f.get("redirect_uri") not in p.redirect_uris or f.get("user") not in USERS:
                    return self._send(400, {"error": "invalid_request"})
                user = f["user"]
                if USERS[user][2] == "error":
                    target = f["redirect_uri"] + "?" + urlencode({"error": "access_denied", "error_description": "test denial",
                                                                  "state": f.get("state", "")})
                    return self._send(302, b"", "text/plain", {"Location": target})
                code = secrets.token_urlsafe(24)
                with p.lock:
                    p.codes[code] = (user, f.get("nonce", ""), f["client_id"], f["redirect_uri"], time.time() + 60)
                target = f["redirect_uri"] + "?" + urlencode({"code": code, "state": f.get("state", "")})
                return self._send(302, b"", "text/plain", {"Location": target})
            if url.path == "/token":
                cid, csec = f.get("client_id"), f.get("client_secret")
                auth = self.headers.get("Authorization") or ""
                if auth.startswith("Basic "):
                    import base64
                    from urllib.parse import unquote
                    raw = base64.b64decode(auth[6:]).decode()
                    cid, _, csec = raw.partition(":")
                    cid, csec = unquote(cid), unquote(csec)
                if cid != p.client_id or not secrets.compare_digest(csec or "", p.client_secret):
                    return self._send(401, {"error": "invalid_client"})
                with p.lock:
                    entry = p.codes.pop(f.get("code", ""), None)             # single use
                if not entry or entry[4] < time.time() or entry[3] != f.get("redirect_uri") or entry[2] != cid:
                    return self._send(400, {"error": "invalid_grant"})
                return self._send(200, {"access_token": secrets.token_urlsafe(24), "token_type": "Bearer", "expires_in": 600,
                                        "id_token": p.id_token(entry[0], entry[1])})
            return self._send(404, {"error": "not_found"})
    return Handler


class LoopbackServer(ThreadingHTTPServer):
    """Answers on ::1 as well as 127.0.0.1, still only on this computer. The issuer is http://localhost:<port>, and Python on Windows tries ::1 first:
    without an answer there every single request to the provider waited 2 seconds."""
    twin = None

    def serve_forever(self, poll_interval=0.5):
        class V6(ThreadingHTTPServer):
            address_family = socket.AF_INET6
        try:
            self.twin = V6(("::1", self.server_port), self.RequestHandlerClass)
            threading.Thread(target=self.twin.serve_forever, daemon=True).start()
        except OSError:                                   # a computer without IPv6 does not try it first either
            self.twin = None
        super().serve_forever(poll_interval)

    def shutdown(self):
        if self.twin:
            self.twin.shutdown()
            self.twin.server_close()
        super().shutdown()


def serve(port, client_id, client_secret, redirect_uris):
    p = Provider(port, client_id, client_secret, redirect_uris)
    return p, LoopbackServer(("127.0.0.1", port), make_handler(p))


def main(argv=None):
    ap = argparse.ArgumentParser(description="TEST-ONLY OIDC provider (localhost)")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--client-id", default="asknone-test")
    ap.add_argument("--redirect-uri", action="append", required=True)
    args = ap.parse_args(argv)
    secret = os.environ.get("ASKNONE_TEST_IDP_CLIENT_SECRET") or ""
    if len(secret) < 16:
        raise SystemExit("set ASKNONE_TEST_IDP_CLIENT_SECRET (16+ characters) in the environment")
    _p, server = serve(args.port, args.client_id, secret, args.redirect_uri)
    print(f"TEST IdP listening on http://localhost:{args.port} (not a hospital system)", file=sys.stderr, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
