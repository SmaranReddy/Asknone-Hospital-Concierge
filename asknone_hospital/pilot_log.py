"""Pilot review log: one JSON line per chat turn and per feedback, so the people running the pilot can read what was asked and answered.

Off unless ASKNONE_PILOT_LOG names a file (the demo and the tests write nothing). Mock data only: the pilot runs on synthetic patients, and
the log is meant to be read by the team, so it holds the visitor's text and the reply. Never put a key, header or token here: only the fields
named in `record` calls. Production refuses ASKNONE_PILOT_LOG (auth.settings): a real hospital needs a privacy review before chats are kept.
"""
import json
import os
import threading
from datetime import datetime, timezone

_lock = threading.Lock()


def path():
    return (os.environ.get("ASKNONE_PILOT_LOG") or "").strip() or None


def record(kind: str, **fields) -> None:
    p = path()
    if not p:
        return
    row = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "kind": kind, **fields}
    try:
        with _lock, open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass                      # logging must never break a patient's reply
