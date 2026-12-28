"""Spec section 9: persistence, migration, error handling, robustness."""
import os
import shutil
import sqlite3
import tempfile
import threading
from datetime import datetime, timezone, timedelta
from pathlib import Path

from asknone_hospital.agent import handle_message
from asknone_hospital.storage import Store
from tests.helpers import Base, T0

ROOT = Path(__file__).resolve().parent.parent

LEGACY_SCHEMA = """
CREATE TABLE patients (id TEXT PRIMARY KEY, name TEXT NOT NULL, age INTEGER, language TEXT, hospital TEXT, specialty TEXT,
 stage INTEGER NOT NULL, owner TEXT, family_contact TEXT, visit_date TEXT, appointment_status TEXT, insurance_status TEXT,
 insurance_detail TEXT, estimate_inr INTEGER, running_bill_inr INTEGER, bill_note TEXT, next_update TEXT, last_doctor_update TEXT,
 journey_note TEXT, updated_at TEXT NOT NULL);
CREATE TABLE conversations (id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES patients(id), owner_mode TEXT NOT NULL DEFAULT 'AI',
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id TEXT NOT NULL REFERENCES conversations(id), sender TEXT NOT NULL,
 body TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE handoffs (id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES patients(id), conversation_id TEXT NOT NULL REFERENCES conversations(id),
 handoff_type TEXT NOT NULL, priority TEXT NOT NULL DEFAULT 'NORMAL', status TEXT NOT NULL DEFAULT 'PENDING', assigned_to TEXT NOT NULL,
 requested_by TEXT NOT NULL DEFAULT 'AI assistant', summary TEXT NOT NULL, transcript_json TEXT NOT NULL, latest_request TEXT NOT NULL,
 reviewer_note TEXT, accepted_by TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, resolved_at TEXT);
CREATE TABLE audit_events (id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id TEXT, conversation_id TEXT, handoff_id TEXT, actor TEXT NOT NULL,
 event_type TEXT NOT NULL, details TEXT NOT NULL, created_at TEXT NOT NULL);
"""


def make_legacy_db(path):
    con = sqlite3.connect(path)
    con.executescript(LEGACY_SCHEMA)
    now = "2026-12-01T10:00:00+00:00"
    con.execute("INSERT INTO patients VALUES('PT-1001','Aditi Menon',46,'English','AskNone Demo Hospital','Cardiology',5,'x','Rohan Menon','v','Admitted','Cashless pre-approval pending','d',240000,258000,'n','u','l','j',?)", (now,))
    con.execute("INSERT INTO conversations VALUES('CONV-OLD','PT-1001','HUMAN',?,?)", (now, now))
    con.execute("INSERT INTO messages(conversation_id,sender,body,created_at) VALUES('CONV-OLD','patient','I want a human',?)", (now,))
    con.execute("INSERT INTO handoffs VALUES('HN-OLD0001','PT-1001','CONV-OLD','human_requested','NORMAL','HUMAN_ACTIVE','Insurance desk / admission desk','AI assistant','old summary','[]','I want a human',NULL,'Old Staff',?,?,NULL)", (now, now))
    # Legacy shapes the first version produced: PENDING handoff on a HUMAN conversation (AI wrongly silenced at creation),
    # and a 'return to AI' that was recorded as a closure (RETURNED_TO_AI + resolved_at).
    con.execute("INSERT INTO conversations VALUES('CONV-OLD2','PT-1001','HUMAN',?,?)", (now, now))
    con.execute("INSERT INTO handoffs VALUES('HN-OLD0002','PT-1001','CONV-OLD2','appointment_coordination','NORMAL','PENDING','Patient-relations executive','AI assistant','s','[]','book',NULL,NULL,?,?,NULL)", (now, now))
    con.execute("INSERT INTO conversations VALUES('CONV-OLD3','PT-1001','AI',?,?)", (now, now))
    con.execute("INSERT INTO handoffs VALUES('HN-OLD0003','PT-1001','CONV-OLD3','human_requested','NORMAL','RETURNED_TO_AI','Insurance desk / admission desk','AI assistant','s','[]','x','note','Old Staff',?,?,?)", (now, now, now))
    con.commit()
    con.close()


class Persistence(Base):
    def test_everything_survives_a_new_store_instance(self):
        r = self.human_request(now=T0)
        hid = r["handoff_id"]
        self.store.accept_handoff(hid, "Asha", now=T0)
        self.store.human_reply(hid, "Asha", "On it")
        self.send("What is the bill?")        # blocked: human active
        s2 = Store(self.db)
        h = s2.get_handoff(hid)
        self.assertEqual((h["status"], h["accepted_by"]), ("HUMAN_ACTIVE", "Asha"))
        self.assertEqual(s2.get_conversation(self.conv)["owner_mode"], "HUMAN")
        self.assertIn("On it", " ".join(m["body"] for m in s2.list_messages(self.conv)))
        self.assertTrue(h["due_at"])
        self.assertGreaterEqual(len(s2.list_audit(100)), 4)

    def test_reopening_the_app_does_not_reseed_over_edits(self):
        self.store.update_patient(self.pid, insurance_status="Edited status")
        self.assertEqual(Store(self.db).get_patient(self.pid)["insurance_status"], "Edited status")

    def test_reset_demo_data_restores_seed_values_and_clears_runtime_data(self):
        self.human_request()
        self.store.update_patient(self.pid, insurance_status="Edited status")
        self.store.reset_demo_data()
        self.assertEqual(self.store.get_patient(self.pid)["insurance_status"], "Cashless pre-approval pending")
        self.assertEqual(self.store.list_handoffs(), [])
        self.assertEqual(len(self.store.list_patients()), 8)
        self.assertEqual(len(self.store.list_followups("PT-1004")), 4)


class Migration(Base):
    def test_legacy_database_is_migrated_in_place_and_remains_usable(self):
        path = os.path.join(self.tmp.name, "legacy.db")
        make_legacy_db(path)
        s = Store(path)                                   # must not crash on the old schema
        h = s.get_handoff("HN-OLD0001")
        self.assertEqual((h["status"], h["accepted_by"], h["summary"]), ("HUMAN_ACTIVE", "Old Staff", "old summary"))
        self.assertEqual(s.get_conversation("CONV-OLD")["context"], {})
        self.assertTrue(s.human_reply("HN-OLD0001", "Old Staff", "still works"))
        self.assertTrue(s.resolve_handoff("HN-OLD0001", "Old Staff", "closed"))
        self.assertEqual(s.escalate_overdue(T0 + timedelta(days=400)), [], "legacy rows without a due time are never escalated")
        r = handle_message(s, s.get_patient("PT-1001"), "CONV-OLD", "What is my insurance status?")
        self.assertEqual(r["status"], "INSURANCE_STATUS")
        self.assertEqual(len(s.list_patients()), 8)       # new demo patients were added to the old database
        Store(path)                                       # migrating twice is harmless

    def test_legacy_silenced_conversations_are_released_and_legacy_closures_are_not_reopened(self):
        path = os.path.join(self.tmp.name, "legacy2.db")
        make_legacy_db(path)
        s = Store(path)
        # CONV-OLD has a HUMAN_ACTIVE handoff -> stays human-owned. CONV-OLD2 only had a PENDING one -> AI is released.
        self.assertEqual(s.get_conversation("CONV-OLD")["owner_mode"], "HUMAN")
        self.assertEqual(s.get_conversation("CONV-OLD2")["owner_mode"], "AI")
        r = handle_message(s, s.get_patient("PT-1001"), "CONV-OLD2", "What is my insurance status?")
        self.assertEqual(r["status"], "INSURANCE_STATUS", "the family is no longer left unanswered")
        old3 = s.get_handoff("HN-OLD0003")
        self.assertEqual(old3["status"], "CLOSED_LEGACY")
        self.assertNotIn("HN-OLD0003", [h["id"] for h in s.list_handoffs(["PENDING", "HUMAN_ACTIVE", "RETURNED_TO_AI"])])
        self.assertEqual(s.escalate_overdue(T0 + timedelta(days=400)), [])
        Store(path)                                                   # running the clean-up twice changes nothing
        self.assertEqual(s.get_handoff("HN-OLD0003")["status"], "CLOSED_LEGACY")
        self.assertEqual(s.get_conversation("CONV-OLD")["owner_mode"], "HUMAN")

    def test_new_style_return_to_ai_is_not_mistaken_for_a_legacy_closure(self):
        r = self.human_request()
        self.store.accept_handoff(r["handoff_id"], "Asha")
        self.store.return_to_ai(r["handoff_id"], "Asha")
        Store(self.db)                                                # re-open (runs the normalisation)
        self.assertEqual(self.store.get_handoff(r["handoff_id"])["status"], "RETURNED_TO_AI")

    def test_an_older_demo_database_opens_and_works(self):
        """On a copy the tester names (ASKNONE_TEST_DEMO_DB_COPY), else on a database with history made here. NEVER data/asknone_demo.db itself:
        that file is preserved, and tests/__init__.py refuses to open it."""
        copy = os.path.join(self.tmp.name, "older_copy.db")
        source = os.environ.get("ASKNONE_TEST_DEMO_DB_COPY")
        if not source:
            self.human_request()
            source = self.db
        shutil.copy(source, copy)
        s = Store(copy)
        p = s.get_patient("PT-1001")
        conv = s.create_conversation("PT-1001")
        r = handle_message(s, p, conv, "I want to talk to a person")
        self.assertEqual(r["status"], "HANDOFF_PENDING")
        for h in s.list_handoffs():                       # every pre-existing record still loads
            self.assertIn("status", h)


class RobustnessAndErrors(Base):
    def test_unknown_conversation_and_empty_message(self):
        with self.assertRaises(KeyError):
            handle_message(self.store, self.patient, "CONV-NOPE", "hi")
        r = self.send("   ")
        self.assertEqual(r["status"], "EMPTY")
        self.assertEqual(self.store.list_messages(self.conv), [])

    def test_hostile_and_odd_input_is_stored_verbatim_and_safe(self):
        for msg in ["'; DROP TABLE handoffs; --", "<script>alert(1)</script>", "x" * 20000, "😀 मुझे किसी से बात करनी है 😀", "\u0000hello"]:
            with self.subTest(msg=msg[:20]):
                r = self.send(msg)
                self.assertIsNotNone(r["status"])
        self.assertEqual(self.store.list_handoffs() is not None, True)
        self.assertIn("DROP TABLE handoffs", self.text())

    def test_invalid_values_are_rejected_not_silently_accepted(self):
        with self.assertRaises(ValueError):
            self.store.append_message(self.conv, "robot", "x")
        with self.assertRaises(ValueError):
            self.store.update_patient(self.pid, not_a_column="x")
        with self.assertRaises(ValueError):
            self.store.close_handoff("HN-X", "a", "BOGUS")
        with self.assertRaises(ValueError):
            self.store.set_followup(self.pid, 3, "DONE")
        with self.assertRaises(ValueError):
            self.store.set_prep(self.pid, "Nonexistent item", "PENDING")
        with self.assertRaises(ValueError):
            self.store.review_content(1, "Dr", "maybe")

    def test_failed_actions_report_failure_with_a_reason(self):
        self.assertFalse(self.store.accept_handoff("HN-NOPE", "Asha"))
        self.assertIn("Unknown handoff", self.store.last_error)
        r = self.human_request()
        self.assertFalse(self.store.human_reply(r["handoff_id"], "Asha", "hi"))
        self.assertIn("not HUMAN_ACTIVE", self.store.last_error)
        self.assertFalse(self.store.review_content(99999, "Dr. Demo", "approve"))
        self.assertIn("Unknown content", self.store.last_error)

    def test_a_failed_write_rolls_back_completely(self):
        before = len(self.store.list_messages(self.conv))
        try:
            with self.store.connect() as con:
                con.execute("INSERT INTO messages(conversation_id,sender,body,created_at) VALUES(?,?,?,?)", (self.conv, "patient", "half-written", "x"))
                raise RuntimeError("boom")
        except RuntimeError:
            pass
        self.assertEqual(len(self.store.list_messages(self.conv)), before)

    def test_naive_and_aware_clocks_are_both_handled(self):
        r = self.human_request(now=datetime(2026, 12, 3, 9, 0))          # naive: treated as UTC
        self.assertEqual(self.handoff(r)["created_at"], "2026-12-03T09:00:00+00:00")
        self.assertEqual(self.store.escalate_overdue(datetime(2026, 12, 3, 10, 0)), [r["handoff_id"]])

    def test_concurrent_conversations_do_not_corrupt_each_other(self):
        errors = []

        def worker(pid):
            try:
                s = Store(self.db)
                conv = s.create_conversation(pid)
                for m in ("hello", "I want to talk to a person", "What is my insurance status?", "chest pain"):
                    handle_message(s, s.get_patient(pid), conv, m)
            except Exception as exc:       # pragma: no cover - failure path
                errors.append(repr(exc))

        ts = [threading.Thread(target=worker, args=(p,)) for p in ("PT-1001", "PT-1002", "PT-1003", "PT-1004")]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errors, [])
        for h in self.store.list_handoffs():
            self.assertEqual(h["patient_id"], self.store.get_conversation(h["conversation_id"])["patient_id"])

    def test_demo_data_is_labelled_synthetic(self):
        from asknone_hospital.constants import DEMO_NOTICE, DEMO_STAFF
        self.assertIn("synthetic", DEMO_NOTICE.lower())
        self.assertTrue(all("(demo)" in name or "on duty" in name or "on call" in name or "Operations head" in name for name in DEMO_STAFF.values()))
        for p in self.store.list_patients():
            self.assertTrue(p["hospital"].startswith("AskNone Demo"))

    def test_no_state_leaks_between_staff_actions_on_missing_records(self):
        self.assertFalse(self.store.return_to_ai("HN-NOPE", "a"))
        self.assertFalse(self.store.resolve_handoff("HN-NOPE", "a"))
        self.assertFalse(self.store.reassign_handoff("HN-NOPE", "Team", "a"))
        self.assertFalse(self.store.confirm_resolution("HN-NOPE"))
