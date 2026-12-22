"""The one place AskNone calls the Anthropic API.

Every model call in the package goes through `call()`, so the rules below hold everywhere:

- Off unless ASKNONE_USE_LLM=1. Credentials come from the SDK's normal chain (ANTHROPIC_API_KEY, or an `ant auth login`
  profile); the key is read server-side only and never reaches the browser.
- Fail closed: any exception, refusal or truncated output returns None and the caller keeps its deterministic template.
- Failures are no longer silent: each one is counted per call site and logged with the exception class and HTTP status only.
  Message text, drafts and keys are never logged.
- The model is advisory. Callers validate whatever comes back before using it (see each call site).

Model IDs are configurable. Defaults were checked against Anthropic's model list (December 2026):
  ASKNONE_LLM_MODEL       default claude-sonnet-5-5   (writing replies)
  ASKNONE_LLM_FAST_MODEL  default claude-haiku-5-5    (labels and JSON: thinking off, which Haiku 5.5 accepts at its default effort)

Spending guards (off unless set, so tests and the demo are unchanged; a pilot sets them). A call over a limit returns None, exactly
like a failed call, so every caller keeps its deterministic reply:
  ASKNONE_LLM_DAILY_CALLS      most model calls per UTC day (kept in ASKNONE_LLM_BUDGET_FILE so a restart does not reset it)
  ASKNONE_LLM_MAX_PER_MINUTE   most model calls in any rolling minute (a runaway loop or a spammer)
"""
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from typing import Optional

log = logging.getLogger("asknone.llm")

DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_FAST_MODEL = "claude-haiku-5-5"

_lock = threading.Lock()
_stats = {"ok": 0, "failed": 0, "rejected": 0, "blocked": 0, "last_error": None, "last_error_at": None, "last_ok_at": None,
          "last_failed": None, "last_failed_at": None, "last_rejected": None, "last_rejected_at": None, "by_site": {}}


_recent = []                 # monotonic times of the calls made in the last minute
_day = {"day": None, "calls": 0}


def _limit(name: str) -> int:
    try:
        return max(0, int(os.environ.get(name, "0") or 0))
    except ValueError:
        return 0


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _budget_file() -> Optional[str]:
    return (os.environ.get("ASKNONE_LLM_BUDGET_FILE") or "").strip() or None


def _load_day() -> None:
    """Today's call count: from the budget file when there is one (so a restart cannot reset the cap), else from memory."""
    today = _today()
    path = _budget_file()
    if path:
        try:
            with open(path, encoding="utf-8") as f:
                saved = json.load(f)
            _day.update(day=saved.get("day"), calls=int(saved.get("calls", 0)))
        except (OSError, ValueError, TypeError):
            pass
    if _day["day"] != today:
        _day.update(day=today, calls=0)


def _save_day() -> None:
    path = _budget_file()
    if path:
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(_day, f)
        except OSError:
            log.warning("llm budget file could not be written")


def _spend_allowed() -> Optional[str]:
    """None when a call may go ahead (and it is counted), else why it must not."""
    daily, per_minute = _limit("ASKNONE_LLM_DAILY_CALLS"), _limit("ASKNONE_LLM_MAX_PER_MINUTE")
    if not (daily or per_minute):
        return None
    with _lock:
        now = time.monotonic()
        _recent[:] = [t for t in _recent if now - t < 60]
        if per_minute and len(_recent) >= per_minute:
            return "per-minute limit"
        _load_day()
        if daily and _day["calls"] >= daily:
            return "daily limit"
        _recent.append(now)
        _day["calls"] += 1
        _save_day()
    return None


def enabled() -> bool:
    return os.environ.get("ASKNONE_USE_LLM", "").lower() in ("1", "true", "yes")


def main_model() -> str:
    return os.environ.get("ASKNONE_LLM_MODEL", DEFAULT_MODEL)


def fast_model() -> str:
    return os.environ.get("ASKNONE_LLM_FAST_MODEL", DEFAULT_FAST_MODEL)


def make_client(timeout: float):
    """The SDK client. Retries are off: a slow model must not hold up a patient's reply (the template is the fallback).
    Tests replace this function to drive the real SDK against a mock HTTP transport."""
    import anthropic  # pinned in requirements.txt
    return anthropic.Anthropic(timeout=timeout, max_retries=0)


def _note(site: str, outcome: str, error: Optional[str] = None):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with _lock:
        _stats[outcome] += 1
        s = _stats["by_site"].setdefault(site, {"ok": 0, "failed": 0, "rejected": 0})
        s[outcome] += 1
        s["last"], s["last_at"] = outcome, now          # each call site's own latest outcome (the presenter indicator reads the writer's)
        if outcome == "ok":
            _stats["last_ok_at"] = now
        else:
            _stats["last_error"] = f"{site}: {error}"
            _stats["last_error_at"] = now
            _stats[f"last_{outcome}"] = f"{site}: {error}"   # failed = the call did not work; rejected = it worked, output not used
            _stats[f"last_{outcome}_at"] = now


def note_rejected(site: str, why: str):
    """A call that succeeded but whose output failed validation (caller-side). Counted, never logged with content."""
    _note(site, "rejected", why)
    log.info("llm output rejected site=%s reason=%s", site, why)


def status() -> dict:
    """Counters for the staff/audit view: is the model actually being used, and why not."""
    with _lock:
        snap = {k: (dict(v) if isinstance(v, dict) else v) for k, v in _stats.items()}
        snap["by_site"] = {k: dict(v) for k, v in _stats["by_site"].items()}
    snap.update(enabled=enabled(), model=main_model(), fast_model=fast_model())
    return snap


def reset_status():
    with _lock:
        _recent.clear()
        _stats.update(ok=0, failed=0, rejected=0, blocked=0, last_error=None, last_error_at=None, last_ok_at=None, last_failed=None,
                      last_failed_at=None, last_rejected=None, last_rejected_at=None, by_site={})


def _describe(exc: Exception) -> str:
    if isinstance(exc, TypeError) and "authentication" in str(exc).lower():
        return "no Anthropic credentials (set ANTHROPIC_API_KEY or run `ant auth login`)"
    if isinstance(exc, ImportError):
        return "anthropic package not installed (pip install -r requirements.txt)"
    code = getattr(exc, "status_code", None)
    return type(exc).__name__ + (f" (HTTP {code})" if code else "")


def call(site: str, timeout: float, **params):
    """messages.create(**params), or None when disabled, failed, refused or cut off. Never raises."""
    if not enabled():
        return None
    over = _spend_allowed()
    if over:
        with _lock:
            _stats["blocked"] += 1
        log.warning("llm call blocked site=%s reason=%s", site, over)
        return None
    try:
        resp = make_client(timeout).messages.create(**params)
    except Exception as exc:                      # network, auth, 4xx/5xx, timeout, missing package: all fail closed
        why = _describe(exc)
        _note(site, "failed", why)
        log.warning("llm call failed site=%s error=%s", site, why)
        return None
    stop = getattr(resp, "stop_reason", None)
    if stop in ("refusal", "max_tokens"):          # a refused or truncated answer is never shown or parsed
        note_rejected(site, f"stop_reason={stop}")
        return None
    if stop is None or not isinstance(getattr(resp, "content", None), list):
        _note(site, "failed", "malformed response")  # e.g. a proxy's HTML page: the call did not reach a working model
        log.warning("llm call failed site=%s error=malformed response", site)
        return None
    _note(site, "ok")
    return resp


def text_of(resp) -> str:
    """Concatenated text blocks (thinking blocks carry no .text and are skipped)."""
    out = []
    for b in getattr(resp, "content", None) or []:
        kind = getattr(b, "type", None)
        if isinstance(kind, str) and kind != "text":
            continue
        t = getattr(b, "text", "")
        out.append(t if isinstance(t, str) else "")
    return "".join(out).strip()
