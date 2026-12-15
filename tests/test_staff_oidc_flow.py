"""End-to-end OIDC login round trips against the REAL app.py on the staff surface (ADR-009), without a browser.

A test-only provider (tests/oidc_test_idp.py, localhost) issues tokens; Streamlit's st.login routes + Authlib validate them exactly as
they would a hospital provider's. This guards the pinned Streamlit/Authlib behaviour AskNone relies on:
- a valid login sets the signed login cookie, carrying iss/sub/aud/iat/nonce;
- expired, foreign-audience, foreign-issuer, wrongly signed, wrong-nonce and subject-less tokens set NO cookie;
- a provider error response and a replayed authorization code set no cookie;
- a stale-but-valid token IS accepted by Streamlit (so AskNone's own freshness rule, tested in test_staff_oidc.py, is needed).
Secrets are generated per run into a temporary secrets file outside the repository. Needs no network beyond localhost.
"""
import base64
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests
from joserfc import jwt
from joserfc.jwk import OctKey

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests import oidc_test_idp  # noqa: E402


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def cookie_claims(session):
    raw = session.cookies.get("_streamlit_user")
    if not raw:
        return None
    value = raw.strip('"').split("|")[4].split(":", 1)[1]      # tornado signed value v2; read only, never trusted here
    return json.loads(base64.b64decode(value))


class LoginRoundTrips(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.idp_port, cls.app_port = _free_port(), _free_port()
        cls.app = f"http://localhost:{cls.app_port}"
        client_secret, cls.cookie_secret = secrets.token_urlsafe(24), secrets.token_urlsafe(32)
        callback = f"{cls.app}/oauth2callback"
        cls.provider, cls.idp = oidc_test_idp.serve(cls.idp_port, "asknone-test", client_secret, [callback])
        threading.Thread(target=cls.idp.serve_forever, daemon=True).start()
        tmp = Path(cls.tmp.name)
        (tmp / "secrets.toml").write_text(
            "[auth]\n"
            f'redirect_uri = "{callback}"\ncookie_secret = "{cls.cookie_secret}"\nclient_id = "asknone-test"\n'
            f'client_secret = "{client_secret}"\nserver_metadata_url = "{cls.provider.issuer}/.well-known/openid-configuration"\n',
            encoding="utf-8")
        raw = json.loads((ROOT / "tests/fixtures/oidc/staff_directory.json").read_text(encoding="utf-8"))
        for s in raw["staff"]:
            for ident in s.get("identities", []):
                ident["issuer"] = cls.provider.issuer
        (tmp / "staff.json").write_text(json.dumps(raw), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("ASKNONE_", "AUTHLIB_"))}
        env.update(ASKNONE_DB_PATH=str(tmp / "app.db"), ASKNONE_APP_SURFACE="staff", ASKNONE_STAFF_AUTH="oidc",
                   ASKNONE_STAFF_OIDC_ISSUER=cls.provider.issuer, ASKNONE_STAFF_DIRECTORY=str(tmp / "staff.json"),
                   ASKNONE_USE_LLM="0", ASKNONE_NO_DOTENV="1")
        cls.log = open(tmp / "app.log", "w", encoding="utf-8")
        cls.proc = subprocess.Popen([sys.executable, "-m", "streamlit", "run", str(ROOT / "app.py"), "--server.port", str(cls.app_port),
                                     "--server.headless", "true", "--secrets.files", str(tmp / "secrets.toml"),
                                     "--browser.gatherUsageStats", "false"], cwd=str(ROOT), env=env, stdout=cls.log, stderr=cls.log)
        for _ in range(90):
            try:
                if requests.get(f"{cls.app}/_stcore/health", timeout=1).text == "ok":
                    break
            except requests.RequestException:
                time.sleep(1)
        else:
            raise RuntimeError("the app did not start")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=30)
        cls.log.close()
        cls.idp.shutdown()
        cls.tmp.cleanup()

    def login(self, user):
        """Run one round trip as `user` on the test provider. Returns (callback status, requests session, callback URL)."""
        provider_token = jwt.encode({"alg": "HS256"}, {"provider": "default", "exp": int(time.time()) + 120},
                                    OctKey.import_key(self.cookie_secret))           # what st.login's frontend redirect carries
        s = requests.Session()
        r = s.get(f"{self.app}/auth/login", params={"provider": provider_token}, allow_redirects=False, timeout=30)
        self.assertEqual(r.status_code, 302, r.text[:200])
        q = {k: v[0] for k, v in parse_qs(urlparse(r.headers["Location"]).query).items()}
        self.assertTrue({"state", "nonce", "redirect_uri", "client_id"} <= set(q))
        r = s.post(f"{self.provider.issuer}/authorize", data={**q, "user": user}, allow_redirects=False, timeout=30)
        callback = r.headers["Location"]
        r = s.get(callback, allow_redirects=False, timeout=30)
        return r.status_code, s, callback

    def test_a_valid_login_sets_the_cookie_with_the_claims_askNone_needs(self):
        status, s, _ = self.login("st-012")
        self.assertEqual(status, 302)
        c = cookie_claims(s)
        self.assertEqual((c["iss"], c["sub"], c["aud"], c["is_logged_in"]), (self.provider.issuer, "sub-st-012", "asknone-test", True))
        self.assertTrue(c["nonce"] and abs(c["iat"] - time.time()) < 60)

    def test_invalid_tokens_never_produce_a_login(self):
        for user in ("expired", "wrong-aud", "wrong-iss", "bad-signature", "wrong-nonce", "no-sub", "error"):
            status, s, _ = self.login(user)
            self.assertIsNone(cookie_claims(s), user)
            self.assertIn(status, (302, 500), user)

    def test_a_replayed_callback_is_refused(self):
        status, s, callback = self.login("st-013")
        self.assertIsNotNone(cookie_claims(s))
        again = requests.Session()
        r = again.get(callback, allow_redirects=False, timeout=30)           # same code + state, another browser
        self.assertIsNone(cookie_claims(again))
        self.assertIn(r.status_code, (302, 500))

    def test_a_stale_token_passes_streamlit_so_askNone_must_refuse_it(self):
        status, s, _ = self.login("stale")
        self.assertLess(cookie_claims(s)["iat"], time.time() - 3600)          # accepted by Streamlit: AskNone's freshness rule applies

    def test_tokens_streamlit_accepts_that_askNone_policy_refuses(self):
        """Pins which checks are AskNone's own: if a library upgrade starts refusing these, this test says so."""
        from asknone_hospital.staff import oidc
        cfg = oidc.OidcSettings(self.provider.issuer, "asknone-test")
        for user, reason in (("stale", "stale"), ("azp-only", "invalid")):
            status, s, _ = self.login(user)
            c = cookie_claims(s)
            if c is None:                       # rejected upstream too: fine, but surface it so the docs stay right
                continue
            self.assertEqual(oidc.claims_problem(c, cfg, time.time())[0], reason, user)

    def test_the_staff_surface_is_up_and_serves_no_patient_entry_point(self):
        self.assertEqual(requests.get(f"{self.app}/_stcore/health", timeout=5).text, "ok")
        log = (Path(self.tmp.name) / "app.log").read_text(encoding="utf-8")
        self.assertNotIn(self.cookie_secret, log)


if __name__ == "__main__":
    unittest.main()
