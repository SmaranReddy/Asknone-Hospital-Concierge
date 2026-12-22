"""Release gate and conformance scenarios (ADR-008): pass for valid hospitals, block production for the demo, and catch regressions."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from asknone_hospital import conformance, hospital_config as hc
from asknone_hospital.storage import Store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOSPITAL_B = os.path.join(ROOT, "tests", "fixtures", "hospital_b", "manifest.json")
GATE = os.path.join(ROOT, "scripts", "release_gate.py")


def by_name(results):
    return {c.name: c for c in results}


class Conformance(unittest.TestCase):
    def test_both_hospitals_conform(self):
        for cfg in (hc.default(), hc.load(HOSPITAL_B)):
            failed = [c for c in conformance.run(cfg) if not c.passed]
            self.assertEqual(failed, [], cfg.hospital_id)

    def test_conformance_detects_a_broken_core_invariant(self):
        """If accepting a handoff stopped pausing the AI, the gate must fail, whatever the manifest says."""
        def accept_without_pausing(store, handoff_id, reviewer, now=None):
            return True
        with mock.patch.object(Store, "accept_handoff", accept_without_pausing):
            results = by_name(conformance.run(hc.default()))
        self.assertFalse(results["accept_reply_resolve_confirm"].passed)
        self.assertIn("did not pause", results["accept_reply_resolve_confirm"].detail)
        self.assertTrue(results["danger_sign_routed_urgently"].passed)

    def test_conformance_detects_data_shown_from_an_unavailable_domain(self):
        """A core that ignored the port (answered from the stored record) must fail the domain check."""
        cfg = hc.load(HOSPITAL_B)
        with mock.patch("asknone_hospital.ports.governed_view", side_effect=lambda patient, hospital, now=None, adapters=None: patient):
            results = by_name(conformance.run(cfg))
        self.assertFalse(results["data_domain_insurance"].passed)
        self.assertFalse(results["data_domain_billing"].passed)


class GateScript(unittest.TestCase):
    def run_gate(self, *args):
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        env.pop("ASKNONE_HOSPITAL_CONFIG", None)
        return subprocess.run([sys.executable, GATE, *args], capture_output=True, text=True, encoding="utf-8", env=env, cwd=ROOT,
                              timeout=180)

    def test_demo_passes_for_development_and_is_blocked_for_production(self):
        dev = self.run_gate()
        self.assertEqual(dev.returncode, 0, dev.stdout + dev.stderr)
        self.assertIn("RESULT: PASSED", dev.stdout)
        prod = self.run_gate("--target", "production")
        self.assertEqual(prod.returncode, 1, prod.stdout + prod.stderr)
        self.assertIn("[FAIL] production_readiness", prod.stdout)
        self.assertIn("approval status is 'demo'", prod.stdout)

    def test_an_approved_hospital_passes_for_production_and_the_report_holds_no_patient_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "report.json")
            res = self.run_gate("--manifest", HOSPITAL_B, "--target", "production", "--json", out)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            with open(out, encoding="utf-8") as fh:
                report = json.load(fh)
        self.assertTrue(report["passed"])
        self.assertEqual(report["hospital_id"], "fixture-hospital-b")
        text = json.dumps(report, ensure_ascii=False)
        for synthetic in ("Aditi Menon", "Rohan Menon", "PT-1001", "240,000"):          # seeded synthetic patient data
            self.assertNotIn(synthetic, text)

    def test_an_invalid_manifest_is_blocked_at_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(hc.DEFAULT_MANIFEST, encoding="utf-8") as fh:
                raw = json.load(fh)
            raw["data_domains"]["insurance"]["adapter"] = "fhir_r4"
            path = os.path.join(tmp, "m.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(raw, fh)
            res = self.run_gate("--manifest", path)
        self.assertEqual(res.returncode, 1)
        self.assertIn("[FAIL] manifest_validation", res.stdout)
        self.assertIn("not implemented in this build", res.stdout)


if __name__ == "__main__":
    unittest.main()
