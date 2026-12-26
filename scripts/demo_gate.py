r"""Sign-in gate for the hosted demonstration (ADR-019). Caddy asks it about EVERY request, WebSocket included (forward_auth), so nothing
of AskNone is reachable from the internet without an access account.

    python scripts/demo_gate.py --add presenter operator     # asks for a password, prints the entry for ASKNONE_DEMO_ACCESS
    python scripts/demo_gate.py                              # serve on 0.0.0.0:9000 (inside the compose network only)

Why not HTTP basic authentication: Streamlit runs over a WebSocket, and Safari does not reliably send basic credentials on one. A
cookie works there, survives a reload, and covers every tab on the iPad.

Standard library only. Logs a username's role and result, never a password, a cookie or an unknown username.
"""
import argparse
import getpass
import html
import ipaddress
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from asknone_hospital import demo_access  # noqa: E402

# Wrong passwords allowed in 10 minutes: on one account from one visitor, on any account from one visitor, and by everyone together.
PER_ACCOUNT, PER_VISITOR, TOTAL, WINDOW = 8, 20, 100, 600
_attempts, _lock, _hashing = [], threading.Lock(), threading.BoundedSemaphore(4)      # scrypt needs 16 MB each: at most 4 at once

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>AskNone demonstration</title><style>
body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#0e1117;color:#ece8e1;font:17px/1.5 -apple-system,system-ui,sans-serif}}
main{{width:min(400px,calc(100vw - 48px))}}h1{{font-size:26px;margin:0 0 6px}}p{{color:#b9b5ad;margin:0 0 22px}}
label{{display:block;margin:16px 0 6px}}input{{box-sizing:border-box;width:100%;min-height:48px;padding:0 14px;font-size:17px;border-radius:10px;
border:1px solid #4a5058;background:#181e24;color:#ece8e1}}button{{width:100%;min-height:50px;margin-top:24px;font-size:17px;font-weight:600;border:0;
border-radius:10px;background:#93c9b1;color:#10201a}}.e{{color:#f0a79d;margin:16px 0 0}}.n{{margin:26px 0 0;font-size:14px}}</style></head><body><main>
<h1>AskNone demonstration</h1><p>A fictional hospital with synthetic data.</p>
<form method="post" action="/__gate/login"><label for="u">Username</label>
<input id="u" name="username" autocomplete="username" autocapitalize="none" autocorrect="off" spellcheck="false" required>
<label for="p">Password</label><input id="p" name="password" type="password" autocomplete="current-password" required>
{error}<button>Sign in</button></form><p class="n">Do not enter real patient information.</p></main></body></html>"""


def _reserve(visitor, user) -> bool:
    """Count this attempt BEFORE the password is checked, so parallel guesses cannot slip past the limit. False when over a limit."""
    now = time.monotonic()
    with _lock:
        _attempts[:] = [a for a in _attempts if now - a[0] < WINDOW]
        mine = [a for a in _attempts if a[1] == visitor]
        if len(_attempts) >= TOTAL or len(mine) >= PER_VISITOR or sum(a[2] == user for a in mine) >= PER_ACCOUNT:
            return False
        _attempts.append((now, visitor, user))
        return True


def _clear(visitor, user) -> None:
    """The right password clears this visitor's count for THIS account only: one account cannot be used to keep guessing another."""
    with _lock:
        _attempts[:] = [a for a in _attempts if a[1:] != (visitor, user)]


def _visitor(address) -> str:
    """One key per visitor: an IPv4 address, or an IPv6 /64 (one household or phone holds a whole /64)."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return "unknown"
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return str(ip if ip.version == 4 else ipaddress.ip_network((ip, 64), strict=False))


def make_handler(accounts):
    class Gate(BaseHTTPRequestHandler):
        server_version, sys_version, timeout = "gate", "", 15

        def log_message(self, *args):
            pass

        def _ip(self):
            return _visitor(self.headers.get("X-Demo-Client") or self.client_address[0])        # Caddy always sets it (deploy/Caddyfile)

        def _access(self):
            for part in (self.headers.get("Cookie") or "").split(";"):
                name, _, value = part.strip().partition("=")
                if name == demo_access.COOKIE:
                    return demo_access.verify(value)
            return None

        def _send(self, code, body="", **headers):
            raw = body.encode()
            self.send_response(code)
            for k, v in {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(raw)), "Cache-Control": "no-store",
                         "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; "
                                                    "frame-ancestors 'none'", "Referrer-Policy": "same-origin", **headers}.items():
                self.send_header(k.replace("_", "-"), v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(raw)

        def _form(self, code=200, error=""):
            self._send(code, PAGE.format(error=f'<p class="e" role="alert">{html.escape(error)}</p>' if error else ""))

        def _cookie(self, value, age):
            return f"{demo_access.COOKIE}={value}; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age={age}"

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/__gate/check":
                if self._access():
                    self._send(204)
                elif "text/html" in (self.headers.get("Accept") or ""):
                    self._send(302, Location="/__gate/login")
                else:
                    self._send(401)
            elif path == "/__gate/login":
                self._send(302, Location="/") if self._access() else self._form()
            elif path == "/__gate/logout":
                self._send(302, Location="/__gate/login", Set_Cookie=self._cookie("", 0))
            elif path == "/__gate/health":
                self._send(200, "ok")
            else:
                self._send(404)

        do_HEAD = do_GET

        def do_POST(self):
            length = self.headers.get("Content-Length") or ""
            if urlsplit(self.path).path != "/__gate/login" or not length.isdigit() or int(length) > 2048:
                return self._send(400)
            form = parse_qs(self.rfile.read(int(length)).decode("utf-8", "replace"))
            origin = self.headers.get("Origin")
            if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                return self._send(403)                                      # a form on another site may not sign this browser in
            ip, user = self._ip(), (form.get("username") or [""])[0].strip().lower()
            if not _reserve(ip, user):
                return self._form(429, "Too many attempts. Wait 10 minutes and try again.")
            with _hashing:
                role = demo_access.check_password(accounts, user, (form.get("password") or [""])[0])
            print(f"gate sign-in {'ok role=' + role if role else 'refused'}", flush=True)
            if not role:
                return self._form(401, "That username or password is not right.")
            _clear(ip, user)
            self._send(303, Location="/", Set_Cookie=self._cookie(demo_access.issue(user, role), demo_access.TTL))
    return Gate


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--add", nargs=2, metavar=("USERNAME", "ROLE"), help="print a new access entry; role: operator or guest")
    ap.add_argument("--port", type=int, default=9000)
    a = ap.parse_args(argv)
    if a.add:
        password = getpass.getpass("Password (8+ characters, random): ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\r\n")
        try:
            print(demo_access.account_entry(*a.add, password))
        except ValueError as exc:
            raise SystemExit(str(exc))
        return 0
    try:
        accounts = demo_access.parse_accounts(os.environ.get("ASKNONE_DEMO_ACCESS", ""))
        demo_access.issue("check", "guest")                                 # the signing secret is present and long enough
    except ValueError as exc:
        raise SystemExit(f"gate refused to start: {exc}")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    print(f"gate ready, {len(accounts)} access account(s)", flush=True)
    ThreadingHTTPServer(("0.0.0.0", a.port), make_handler(accounts)).serve_forever()


if __name__ == "__main__":
    sys.exit(main())
