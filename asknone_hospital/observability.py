"""Structured, privacy-safe operational events (ADR-013).

`event(name, **fields)` writes one JSON line to the `asknone.events` logger. Fields are filtered by an ALLOW-list: identifiers,
counts, statuses and timings only. Message text, notes, names, phone numbers, codes and tokens can never be logged through
here, even if a caller passes them. Nothing is printed unless the operator configures the logger (ASKNONE_EVENT_LOG=1 sends it
to stderr), so tests and the demo stay quiet.

This is the hook for a log pipeline (and later traces); it is not a monitoring system. Tenant: every event carries hospital_id.
"""
import json
import logging
import os
import sys
from datetime import datetime, timezone

log = logging.getLogger("asknone.events")
ALLOWED = {"hospital_id", "handoff_id", "event_type", "adapter", "domain", "status", "reason_code", "duration_ms", "model",
           "outcome", "count", "level", "team", "priority", "staff_id", "config_fingerprint", "assignment_basis"}

if (os.environ.get("ASKNONE_EVENT_LOG") or "").strip() == "1" and not log.handlers:
    _h = logging.StreamHandler(sys.stderr)
    _h.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)


def safe_fields(fields: dict) -> dict:
    return {k: v for k, v in fields.items() if k in ALLOWED and isinstance(v, (str, int, float, bool, type(None)))}


def event(name: str, **fields) -> dict:
    record = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": name, **safe_fields(fields)}
    if log.isEnabledFor(logging.INFO):
        log.info(json.dumps(record, sort_keys=True))
    return record
