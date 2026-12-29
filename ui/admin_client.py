"""The administration screens' only way to data: the HTTP API of the multi-tenant backend, with the signed-in person's own token (ADR-023).

This process holds no database credentials and decides nothing. Every permission, the hospital and every rule are checked by the API on each call.
"""
import os
from urllib.parse import urlparse

import requests


class ApiError(Exception):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status = status


def base_url():
    url = (os.environ.get("ASKNONE_BACKEND_URL") or "http://127.0.0.1:8800").rstrip("/")
    u = urlparse(url)
    if u.scheme != "https" and u.hostname not in ("127.0.0.1", "localhost"):
        raise ApiError(0, "ASKNONE_BACKEND_URL must use HTTPS unless the backend runs on this computer")
    return url


def send(method, path, token=None, body=None):
    """(status, content type, parsed JSON or text). Replaced in tests by the API in the same process."""
    try:
        r = requests.request(method, base_url() + "/api/v1" + path, json=body, timeout=60, allow_redirects=False,
                             headers={"Authorization": f"Bearer {token}"} if token else {})
    except requests.RequestException:
        raise ApiError(0, "The AskNone backend cannot be reached. Is it running?") from None
    kind = r.headers.get("content-type", "")
    return r.status_code, r.json() if "json" in kind else r.text


class Client:
    def __init__(self, token=None):
        self.token = token

    def _call(self, method, path, **body):
        status, out = send(method, path, self.token, body or None)
        if status >= 400:
            detail = out.get("detail") if isinstance(out, dict) else None
            if isinstance(detail, list):                  # the API's field checks
                detail = "; ".join(f"{'.'.join(str(x) for x in d['loc'][1:])}: {d['msg']}" for d in detail)
            raise ApiError(status, detail or "The backend refused this.")
        return out

    def get(self, path):
        return self._call("GET", path)

    def post(self, path, **body):
        return self._call("POST", path, **body)

    def put(self, path, **body):
        return self._call("PUT", path, **body)

    def patch(self, path, **body):
        return self._call("PATCH", path, **body)

    def delete(self, path):
        return self._call("DELETE", path)
