"""Shared fixtures. All tests use a temporary database and SYNTHETIC patients only."""
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from asknone_hospital.agent import handle_message
from asknone_hospital.storage import Store

T0 = datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc)
Hindi_RANGE = range(0x0900, 0x0980)


def has_devanagari(text: str) -> bool:
    return any(ord(c) in Hindi_RANGE for c in (text or ""))


class Base(unittest.TestCase):
    pid = "PT-1001"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "test.db")
        self.store = Store(self.db)
        self.patient = self.store.get_patient(self.pid)
        self.conv = self.store.create_conversation(self.pid)

    def tearDown(self):
        self.tmp.cleanup()

    def send(self, text, **kw):
        return handle_message(self.store, self.store.get_patient(self.pid), self.conv, text, **kw)

    def talk(self, pid, text, conv=None, **kw):
        """Send a message as another synthetic patient; returns (result, conversation_id)."""
        conv = conv or self.store.create_conversation(pid)
        return handle_message(self.store, self.store.get_patient(pid), conv, text, **kw), conv

    def handoff(self, result):
        return self.store.get_handoff(result["handoff_id"])

    def senders(self, conv=None):
        return [m["sender"] for m in self.store.list_messages(conv or self.conv)]

    def text(self, conv=None):
        return "\n".join(m["body"] for m in self.store.list_messages(conv or self.conv))

    def events(self, handoff_id):
        return [e["event_type"] for e in reversed(self.store.list_audit(500, handoff_id=handoff_id))]

    def human_request(self, **kw):
        return self.send("I'd like to talk to a human", **kw)
