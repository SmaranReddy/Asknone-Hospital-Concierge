"""Operational metrics, adapter health, privacy-safe events and the background worker (ADR-013).
Synthetic patients and fabricated "(demo)" staff only; no network."""
import io
import json
import logging
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest import mock

from asknone_hospital import metrics, observability, ports
from asknone_hospital.agent import handle_message
from asknone_hospital.staff import runtime as staff_runtime
from asknone_hospital.staff.scope import StaffForbidden, StaffScope
from asknone_hospital.storage import Store

T0 = datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc)
SECRET_TEXT = "Kamala here, why is the bill higher than the estimate?"         # must never appear in any report


class Metrics(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "m.db")
        self.store = Store(self.db)
        self.auth, _ = staff_runtime.build(self.store, {})

    def tearDown(self):
        self.tmp.cleanup()

    def request(self, pid, text, at=T0):
        conv = self.store.create_conversation(pid)
        r = handle_message(self.store, self.store.get_patient(pid), conv, text, now=at)
        return conv, r["handoff_id"]

    def scope(self, sid):
        return StaffScope(self.auth, self.store, self.auth._issue_session(sid))

    def test_loop_closure_sla_and_workload_come_from_the_record(self):
        conv1, h1 = self.request("PT-1001", "I'd like to talk to a human")
        self.assertTrue(self.store.accept_handoff(h1, "x", T0 + timedelta(minutes=10), reviewer_id="ST-005"))
        self.store.human_reply(h1, "x", "Looking into it", T0 + timedelta(minutes=20), reviewer_id="ST-005")
        self.store.resolve_handoff(h1, "x", "done", T0 + timedelta(minutes=60), reviewer_id="ST-005")
        self.store.confirm_resolution(h1, T0 + timedelta(minutes=70))
        conv2, h2 = self.request("PT-1003", SECRET_TEXT)
        typ = self.store.get_handoff(h2)["handoff_type"]
        _, created = self.store.create_handoff(self.store.get_patient("PT-1003"), conv2, typ, "NORMAL", "Billing office", "s", "again",
                                               now=T0 + timedelta(minutes=1))              # the same open issue raised again
        self.assertFalse(created)
        self.store.escalate_overdue(T0 + timedelta(days=2))
        r = metrics.operational(self.store, T0 + timedelta(days=2))
        self.assertEqual(r["hospital_id"], self.store.hospital.hospital_id)
        self.assertEqual(r["time_to_accept"], {"n": 1, "median_min": 10.0, "p90_min": 10.0})
        self.assertEqual(r["time_to_first_staff_reply"]["median_min"], 20.0)
        self.assertEqual(r["time_to_resolve"]["median_min"], 60.0)
        self.assertEqual((r["loop_closure"]["resolved"], r["loop_closure"]["family_confirmed"], r["loop_closure"]["confirmation_rate"]),
                         (1, 1, 1.0))
        self.assertGreaterEqual(r["escalation"]["sla_breached"], 1)
        self.assertGreaterEqual(r["repeat_requests_suppressed"], 1)
        self.assertEqual(r["workload"]["accepted_by_staff"], {"ST-005": 1})
        self.assertNotIn("messages", r)                                   # no chatbot volume metric

    def test_the_report_never_contains_patient_text_or_names(self):
        self.request("PT-1003", SECRET_TEXT)
        blob = metrics.to_json(metrics.operational(self.store, T0)).lower()
        patient = self.store.get_patient("PT-1003")
        for needle in ("kamala", "higher than the estimate", patient["name"].lower(), "PT-1003".lower()):
            self.assertNotIn(needle, blob)

    def test_only_ops_view_may_read_it_and_the_read_is_audited(self):
        with self.assertRaises(StaffForbidden):
            self.scope("ST-005").ops_report()
        r = self.scope("ST-015").ops_report(T0)                          # auditor
        self.assertIn("adapter_health", r)
        self.assertTrue(any(e["event_type"] == "staff.action" and "ops.viewed_report" in json.dumps(e["details"])
                            for e in self.store.list_audit(50)))

    def test_adapter_failures_are_counted_not_hidden(self):
        class Broken:
            def read(self, domain, record):
                raise RuntimeError("boom")
        before = dict(ports.HEALTH.get(("prototype_record", "billing"), {}))
        res = ports.read_domain(self.store.hospital.domain("billing"), self.store.get_patient("PT-1001"), T0,
                                adapters={"prototype_record": Broken()})
        self.assertEqual(res.status, ports.UNAVAILABLE)
        after = ports.HEALTH[("prototype_record", "billing")]
        self.assertEqual(after["failed"], before.get("failed", 0) + 1)


class Events(unittest.TestCase):
    def test_only_allow_listed_scalar_fields_are_logged(self):
        rec = observability.event("handoff.created", hospital_id="h", handoff_id="HN-1", body="private text", phone="+1",
                                  team="Billing office", code="123456", token="t", count=2, details={"x": 1})
        self.assertEqual(set(rec) - {"ts", "event"}, {"hospital_id", "handoff_id", "team", "count"})

    def test_events_are_json_lines_when_enabled(self):
        buf = io.StringIO()
        h = logging.StreamHandler(buf)
        observability.log.addHandler(h)
        observability.log.setLevel(logging.INFO)
        try:
            observability.event("worker.tick", hospital_id="h", count=3, note="secret")
        finally:
            observability.log.removeHandler(h)
            observability.log.setLevel(logging.NOTSET)
        line = json.loads(buf.getvalue().strip())
        self.assertEqual((line["event"], line["count"]), ("worker.tick", 3))
        self.assertNotIn("note", line)


class Worker(unittest.TestCase):
    def test_one_tick_escalates_overdue_work_without_a_page_render(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("worker", os.path.join(os.path.dirname(__file__), "..", "scripts", "worker.py"))
        worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(worker)
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "w.db")
            with mock.patch.dict(os.environ, {"ASKNONE_DB_PATH": db, "ASKNONE_CONFIG_SOURCE": "file", "ASKNONE_USE_LLM": "0"}):
                store = Store(db)
                conv = store.create_conversation("PT-1001")
                hid = handle_message(store, store.get_patient("PT-1001"), conv, "I'd like to talk to a human", now=T0)["handoff_id"]
                out = io.StringIO()
                with redirect_stdout(out):
                    worker.main(["--once"])
                tick = json.loads(out.getvalue())
                self.assertGreaterEqual(tick["escalated"], 1)
                self.assertEqual(store.get_handoff(hid)["escalation_level"], 1)
                self.assertIn("worker.tick", [e["event_type"] for e in store.list_audit(20)])


if __name__ == "__main__":
    unittest.main()
