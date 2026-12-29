"""Findings of the independent review of the platform-manifest-ports commits (PLATFORM_EVOLUTION_PLAN.md §9).

Each test pins one defect that the earlier suite did not catch. Synthetic patients only; the model is never called.
"""
import json
import os
import tempfile
import unittest
from datetime import timedelta
from unittest import mock

from asknone_hospital import conformance, hospital_config as hc, ports
from asknone_hospital.agent import handle_message
from asknone_hospital.auth.scope import PatientScope
from asknone_hospital.auth.service import PatientAuth
from asknone_hospital.storage import Store

from tests.auth_helpers import confirm
from tests.helpers import T0

HOSPITAL_B = os.path.join(os.path.dirname(__file__), "fixtures", "hospital_b", "manifest.json")
PID = "PT-1001"


def _demo_raw():
    with open(hc.DEFAULT_MANIFEST, encoding="utf-8") as fh:
        return json.load(fh)


class _World(unittest.TestCase):
    hospital = None

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "t.db"), hospital=self.hospital)

    def tearDown(self):
        self.tmp.cleanup()


class PortsFailClosed(unittest.TestCase):
    def test_an_ungoverned_record_is_not_available(self):
        """Before: domain_status() of a raw record was AVAILABLE, so a caller that skipped governed_view showed raw values."""
        for domain in ports.DOMAIN_FIELDS:
            self.assertEqual(ports.domain_status({"id": PID, "facts": {}}, domain), ports.UNAVAILABLE)

    def test_an_adapter_reporting_another_adapters_name_is_refused(self):
        class Impostor:
            name = "prototype_record"

            def read(self, domain, record):
                return ports.DomainResult(domain, "fhir_r4", ports.AVAILABLE)
        policy = hc.default().domain("insurance")
        r = ports.read_domain(policy, {"facts": {}}, adapters={"prototype_record": Impostor()})
        self.assertEqual(r.status, ports.UNAVAILABLE)


class ApprovalDate(unittest.TestCase):
    def test_only_a_whole_iso_date_is_accepted(self):
        raw = _demo_raw()
        raw["approval"] = {"status": "approved", "approved_by": "Synthetic approver", "approved_at": "2026-12-14garbage"}
        self.assertTrue(any("approved_at" in p for p in hc.validate(raw)))
        for ok in ("2026-12-14", "2026-12-14T10:30:00+05:30"):
            raw["approval"]["approved_at"] = ok
            self.assertEqual(hc.validate(raw), [], ok)


class ReassignToUndefinedTeam(_World):
    def test_refused_and_the_issue_stays_with_its_team(self):
        conv = self.store.create_conversation(PID)
        r = handle_message(self.store, self.store.get_patient(PID), conv, "I'd like to talk to a human", now=T0)
        before = self.store.get_handoff(r["handoff_id"])
        self.assertFalse(self.store.reassign_handoff(before["id"], "Nobody desk", "supervisor"))
        self.assertIn("not a team", self.store.last_error)
        after = self.store.get_handoff(before["id"])
        self.assertEqual((after["assigned_to"], after["assigned_person"]), (before["assigned_to"], before["assigned_person"]))


class BedDepositUnderUnavailableBilling(_World):
    hospital = hc.load(HOSPITAL_B)             # billing is staff_entered

    def test_the_deposit_is_not_reported_as_none(self):
        """Before: billing blanked deposit_inr, so the bed reply said "none recorded", which a family reads as "no deposit"."""
        conv = self.store.create_conversation(PID)
        r = handle_message(self.store, self.store.get_patient(PID), conv, "Is a bed available for admission?", now=T0)
        self.assertEqual(r["intent"], "logistics_bed")
        self.assertIn("not available to me", r["reply"])


class PatientScopeClock(_World):
    def test_freshness_uses_the_coordination_clock_not_the_wall_or_session_clock(self):
        """Review fix: the patient screen judged freshness on the wall clock; it then used the (injectable) auth clock. ADR-016 moves
        it to the coordination clock, store.now(): the same injectable clock as SLAs, the roster and the assistant, so a synthetic
        demonstration on simulation time is coherent. Sessions keep the real clock, so the session clock must NOT decide freshness:
        here it is set to give the opposite answer."""
        raw = _demo_raw()
        raw["data_domains"]["insurance"]["max_age_minutes"] = 60
        self.store.hospital = hc.from_dict(raw)
        from asknone_hospital.auth import runtime
        auth, err = runtime.build(self.store, {})
        self.assertIsNotNone(auth, err)
        updated = ports._parse(self.store.get_patient(PID)["updated_at"])

        class At:
            simulated, mode = True, "simulated"

            def __init__(self, at):
                self.at = at

            def now(self):
                return self.at

        fresh, old = timedelta(minutes=5), timedelta(days=2)
        for offset, want in ((fresh, ports.AVAILABLE), (old, ports.STALE)):
            self.store.clock = At(updated + offset)
            auth._clock = lambda o=(old if offset == fresh else fresh): updated + o       # the opposite answer
            scope = PatientScope(auth, self.store, confirm(auth, auth._issue_session(PID, "patient", None)))
            self.assertEqual(scope.get_patient()["data_domains"]["insurance"]["status"], want, offset)


class ConformanceCoversTheLeakPaths(unittest.TestCase):
    def test_a_scope_that_skips_the_ports_is_detected(self):
        h = hc.load(HOSPITAL_B)
        raw_get = lambda self, patient_id=None: self._store.get_patient(self._own_patient(patient_id).patient_id)
        with mock.patch.object(PatientScope, "get_patient", raw_get):
            results = {c.name: c for c in conformance.run(h)}
        self.assertFalse(results["patient_scope_governed"].passed)

    def test_demo_mode_answers_that_ignore_the_ports_are_detected(self):
        h = hc.load(HOSPITAL_B)
        with mock.patch("asknone_hospital.ports.domain_status", return_value=ports.AVAILABLE):
            results = {c.name: c for c in conformance.run(h)}
        self.assertFalse(results["demo_mode_does_not_invent"].passed)


if __name__ == "__main__":
    unittest.main()
