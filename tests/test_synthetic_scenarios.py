"""The SYNTHETIC coordination scenarios route as documented, on the demo patients and on a linked MIMIC test case."""
import json
import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from asknone_hospital import synthetic_scenarios as scen
from asknone_hospital.constants import HANDOFF_PROFILES
from asknone_hospital.mimic import importer, link
from asknone_hospital.mimic.reader import MimicReader
from tests import mimic_fixture as fx
from tests.helpers import Base, T0

REQUIRED = {"Appointment requests", "OPD waiting updates", "Insurance and TPA follow-ups", "Billing questions", "Missing documents",
            "Family communication", "Staff handoffs", "Complaints", "SLA escalation and follow-up"}


class SyntheticScenarios(Base):
    def test_catalogue_covers_every_required_category(self):
        self.assertEqual({s["category"] for s in scen.SCENARIOS}, REQUIRED)
        self.assertEqual(len({s["key"] for s in scen.SCENARIOS}), len(scen.SCENARIOS))
        for s in scen.SCENARIOS:
            for step in s["steps"]:
                self.assertTrue(step["expect"] is None or step["expect"] in HANDOFF_PROFILES, step)

    def test_each_scenario_routes_as_documented(self):
        for s in scen.SCENARIOS:
            with self.subTest(s["key"]):
                out = scen.run(self.store, s, T0)
                for step, got in zip(s["steps"], out):
                    self.assertEqual(got["intent"], step["intent"])
                    self.assertEqual(got["handoff_type"], step["expect"])

    def test_staff_handoff_scenario_full_loop(self):
        s = next(x for x in scen.SCENARIOS if x["key"] == "staff_handoff")
        r = scen.run(self.store, s, T0)[0]
        hid, conv = r["handoff_id"], r["conversation_id"]
        self.assertEqual(self.store.get_conversation(conv)["owner_mode"], "AI")      # creation never pauses the AI
        self.assertTrue(self.store.accept_handoff(hid, "Asha (synthetic)", now=T0))
        self.assertEqual(self.store.get_conversation(conv)["owner_mode"], "HUMAN")
        self.assertTrue(self.store.human_reply(hid, "Asha (synthetic)", "Calling you in five minutes.", now=T0))
        self.assertTrue(self.store.resolve_handoff(hid, "Asha (synthetic)", "called", now=T0))
        self.assertEqual(self.store.get_handoff(hid)["status"], "RESOLVED")

    def test_sla_scenario_escalates_when_nobody_accepts(self):
        s = next(x for x in scen.SCENARIOS if x.get("sla"))
        hid = scen.run(self.store, s, T0)[0]["handoff_id"]
        before = self.store.get_handoff(hid)
        self.store.escalate_overdue(now=T0 + timedelta(days=3))
        after = self.store.get_handoff(hid)
        self.assertGreater(after["escalation_level"] or 0, before["escalation_level"] or 0)
        self.assertTrue(after["sla_breached"])

    def test_known_gaps_are_still_documented_honestly(self):
        # If the understanding improves, move the phrase into SCENARIOS and delete it here.
        for g in scen.KNOWN_GAPS:
            r = scen.run(self.store, {"patient_id": "PT-1006", "steps": [{"text": g["text"]}]}, T0)[0]
            self.assertIsNone(r["handoff_type"], g["text"])


class ScenariosOnALinkedTestCase(Base):
    def test_scenarios_on_a_mimic_test_case_route_and_state_missing_data(self):
        # ADR-015: MIMIC is quarantined; this exercises the quarantined code on the FABRICATED fixture only, lifting the lock
        # inside this test alone.
        from unittest import mock
        from asknone_hospital import mimic
        lift = mock.patch.object(mimic, "QUARANTINED", False)
        lift.start()
        self.addCleanup(lift.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        src = fx.write(Path(tmp.name) / "src")
        db = Path(tmp.name) / "m.sqlite"
        importer.run(src, db)
        pid, _ = link.link_encounter(self.store, MimicReader(db), "MIMIC-P-001", "MIMIC-E-0001", 6, "Asha (synthetic)")
        for key in ("billing_question", "complaint", "staff_handoff", "insurance_rejection"):
            s = next(x for x in scen.SCENARIOS if x["key"] == key)
            with self.subTest(key):
                out = scen.run(self.store, s, T0, patient_id=pid)
                self.assertIsNotNone(out[0]["handoff_type"])     # still routed to a person on the empty test record
        dump = json.dumps([self.store.list_messages(c["id"]) for c in self._convs(pid)])
        for marker in fx.LEAK_MARKERS:
            self.assertNotIn(marker, dump)

    def _convs(self, pid):
        with self.store.connect(False) as con:
            return [dict(r) for r in con.execute("SELECT id FROM conversations WHERE patient_id=?", (pid,)).fetchall()]


if __name__ == "__main__":
    unittest.main()
