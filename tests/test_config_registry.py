"""Hospital configuration governance (ADR-010): propose -> gate -> approve (four eyes) -> activate -> roll back.

Fabricated "(demo)" staff, synthetic data, throwaway databases. No network.
"""
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from asknone_hospital import config_registry as cr, hospital_config as hc
from asknone_hospital.auth import settings
from asknone_hospital.conformance import Check
from asknone_hospital.staff import runtime as staff_runtime
from asknone_hospital.staff.scope import StaffForbidden, StaffScope
from asknone_hospital.storage import Store

ROOT = Path(__file__).resolve().parent.parent
EDITOR, APPROVER, AUDITOR, COORDINATOR = "ST-014", "ST-013", "ST-015", "ST-001"


def demo_raw(**changes):
    raw = json.loads(hc.DEFAULT_MANIFEST.read_text(encoding="utf-8"))
    for path, value in changes.items():
        node = raw
        keys = path.split("__")
        for k in keys[:-1]:
            node = node[k]
        node[keys[-1]] = value
    return raw


class _Base(unittest.TestCase):
    directory = None

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "r.db")
        self.store = Store(self.db)
        env = {"ASKNONE_STAFF_DIRECTORY": self.directory} if self.directory else {}
        self.auth, err = staff_runtime.build(self.store, env)
        self.assertIsNotNone(self.auth, err)
        self.reg = cr.Registry(self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def as_(self, staff_id):
        return StaffScope(self.auth, self.store, self.auth._issue_session(staff_id))

    def approved(self, raw, note="reviewed escalation timings"):
        fp = self.reg.propose(self.as_(EDITOR), raw, "change")["fingerprint"]
        self.reg.approve(self.as_(APPROVER), fp, note)
        return fp


class Lifecycle(_Base):
    def test_propose_gate_approve_activate_and_serve(self):
        raw = demo_raw(config_version="2026-12-14.2", escalation__escalated_sla_minutes=45)
        out = self.reg.propose(self.as_(EDITOR), raw, "shorter escalation SLA")
        self.assertTrue(out["gate_passed"], out["report"])
        self.assertIn("escalation", out["changed_sections"])
        self.reg.approve(self.as_(APPROVER), out["fingerprint"], "checked with the duty manager")
        self.reg.activate(self.as_(EDITOR), out["fingerprint"], "go live")
        cfg, problems = cr.runtime_hospital(self.db, {})
        self.assertEqual(problems, [])
        self.assertEqual((cfg.fingerprint, cfg.escalated_sla_minutes), (out["fingerprint"], 45))
        live = Store(self.db, hospital=cfg)                              # the next request serves the new version, audited
        self.assertEqual(live.deployment_meta()["config_fingerprint"], cfg.fingerprint)
        events = [e["event_type"] for e in live.list_audit(50)]
        for e in ("config.proposed", "config.approved", "config.registry_activated", "config.activated"):
            self.assertIn(e, events)

    def test_rollback_reactivates_an_earlier_approved_version(self):
        v1 = self.approved(demo_raw(config_version="v1"))
        v2 = self.approved(demo_raw(config_version="v2", thresholds__wait_escalation_minutes=20))
        self.reg.activate(self.as_(EDITOR), v1)
        self.reg.activate(self.as_(EDITOR), v2)
        back = self.reg.activate(self.as_(EDITOR), v1, "rollback: wait threshold too aggressive")
        self.assertEqual(back["previous"], v2)
        self.assertEqual(cr.runtime_hospital(self.db, {})[0].fingerprint, v1)
        self.assertEqual({v["fingerprint"] for v in self.reg.versions(self.as_(AUDITOR))}, {v1, v2})   # both retained

    def test_only_approved_versions_activate_and_a_failed_gate_cannot_be_approved(self):
        fp = self.reg.propose(self.as_(EDITOR), demo_raw(config_version="x"))["fingerprint"]
        with self.assertRaisesRegex(cr.RegistryError, "only an APPROVED"):
            self.reg.activate(self.as_(EDITOR), fp)
        failing = [Check("accept_reply_resolve_confirm", False, "broken")]
        with mock.patch("asknone_hospital.conformance.run", return_value=failing):
            bad = self.reg.propose(self.as_(EDITOR), demo_raw(config_version="y"))
        self.assertFalse(bad["gate_passed"])
        with self.assertRaisesRegex(cr.RegistryError, "release gate failed"):
            self.reg.approve(self.as_(APPROVER), bad["fingerprint"], "looks fine")
        with self.assertRaisesRegex(cr.RegistryError, "needs a note"):
            self.reg.approve(self.as_(APPROVER), fp, " ")

    def test_invalid_or_foreign_content_is_never_stored(self):
        with self.assertRaises(hc.ConfigError):
            self.reg.propose(self.as_(EDITOR), demo_raw(routing__handoff_types__critical_result__priority="NORMAL"))
        foreign = json.loads((ROOT / "tests/fixtures/hospital_b/manifest.json").read_text(encoding="utf-8"))
        with self.assertRaisesRegex(cr.RegistryError, "belongs to"):
            self.reg.propose(self.as_(EDITOR), foreign)
        self.assertEqual(self.reg.versions(self.as_(AUDITOR)), [])

    def test_roles_are_enforced(self):
        with self.assertRaises(StaffForbidden):
            self.reg.propose(self.as_(COORDINATOR), demo_raw(config_version="z"))
        fp = self.reg.propose(self.as_(EDITOR), demo_raw(config_version="z"))["fingerprint"]
        with self.assertRaises(StaffForbidden):
            self.reg.approve(self.as_(EDITOR), fp, "self")                   # an editor is not an approver
        self.reg.approve(self.as_(APPROVER), fp, "ok")
        with self.assertRaises(StaffForbidden):
            self.reg.activate(self.as_(APPROVER), fp)                         # an approver does not activate

    def test_tampered_content_is_refused(self):
        fp = self.approved(demo_raw(config_version="t"))
        self.reg.activate(self.as_(EDITOR), fp)
        con = sqlite3.connect(self.db)
        raw = json.loads(con.execute("SELECT content_json FROM config_versions WHERE fingerprint=?", (fp,)).fetchone()[0])
        raw["escalation"]["escalated_sla_minutes"] = 600
        con.execute("UPDATE config_versions SET content_json=? WHERE fingerprint=?", (json.dumps(raw), fp))
        con.commit()
        con.close()
        cfg, problems = cr.runtime_hospital(self.db, {})
        self.assertIsNone(cfg)
        self.assertTrue(any("does not match its fingerprint" in p for p in problems))


class FourEyes(_Base):
    """A person holding both roles still cannot approve their own proposal."""

    def setUp(self):
        raw = json.loads((ROOT / "config/hospitals/demo-hospital/staff_directory.json").read_text(encoding="utf-8"))
        for s in raw["staff"]:
            if s["staff_id"] == EDITOR:
                s["roles"] = ["config_editor", "config_approver"]
        self._dir = tempfile.TemporaryDirectory()
        path = Path(self._dir.name) / "dir.json"
        path.write_text(json.dumps(raw), encoding="utf-8")
        self.directory = str(path)
        super().setUp()

    def tearDown(self):
        super().tearDown()
        self._dir.cleanup()

    def test_the_proposer_cannot_approve(self):
        fp = self.reg.propose(self.as_(EDITOR), demo_raw(config_version="own"))["fingerprint"]
        with self.assertRaisesRegex(cr.RegistryError, "four eyes"):
            self.reg.approve(self.as_(EDITOR), fp, "my own change")


class Production(_Base):
    def test_production_refuses_demo_approvals_and_synthetic_adapters(self):
        fp = self.approved(demo_raw(config_version="p"))
        self.reg.activate(self.as_(EDITOR), fp)
        from tests.auth_helpers import TEST_ISSUER
        cfg, problems = cr.runtime_hospital(self.db, {"ASKNONE_ENV": "production", "ASKNONE_STAFF_OIDC_ISSUER": TEST_ISSUER})
        self.assertIsNone(cfg)
        self.assertTrue(any("demo staff sign-in" in p for p in problems))
        _cfg, no_issuer = cr.runtime_hospital(self.db, {"ASKNONE_ENV": "production"})     # nobody to vouch for approvers at all
        self.assertTrue(any("ASKNONE_STAFF_OIDC_ISSUER" in p for p in no_issuer))
        self.assertTrue(any("prototype_record" in p for p in problems))
        self.assertIsNotNone(cr.runtime_hospital(self.db, {})[0])           # development accepts demo approvals

    def test_production_needs_the_registry_not_a_self_declared_file(self):
        prod = {"ASKNONE_ENV": "production", "ASKNONE_OTP_MODE": "provider", "ASKNONE_IDENTITY_MODE": "hospital",
                "ASKNONE_AUTH_SECRET": "p" * 40, "ASKNONE_HOSPITAL_CONFIG": str(ROOT / "tests/fixtures/hospital_b/manifest.json")}
        self.assertEqual(settings.validate_startup(prod), [])                   # registry is the production default
        problems = settings.validate_startup({**prod, "ASKNONE_CONFIG_SOURCE": "file"})
        self.assertTrue(any("self-declared" in p for p in problems))

    def test_a_verified_approval_of_a_real_adapter_configuration_is_served(self):
        from tests.auth_helpers import seed_registry
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "b.db")
            seed_registry(db, ROOT / "tests/fixtures/hospital_b/manifest.json")
            from tests.auth_helpers import TEST_ISSUER
            cfg, problems = cr.runtime_hospital(db, {"ASKNONE_ENV": "production", "ASKNONE_STAFF_OIDC_ISSUER": TEST_ISSUER})
            self.assertEqual(problems, [])
            self.assertEqual(cfg.hospital_id, "fixture-hospital-b")


if __name__ == "__main__":
    unittest.main()


class ConfigurationScreen(unittest.TestCase):
    def test_editor_proposes_and_approver_approves_through_the_ui(self):
        from streamlit.testing.v1 import AppTest
        from tests.auth_helpers import mint_staff_token
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"ASKNONE_DB_PATH": os.path.join(tmp, "ui.db")}):
            def app(staff_id):
                at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90)
                at.session_state["view"] = "app"
                at.session_state["nav"] = "⚙️ Hospital configuration"
                at.session_state["staff_token"] = mint_staff_token(staff_id)
                at.run()
                self.assertFalse(at.exception, [e.value for e in at.exception])
                return at
            ed = app(EDITOR)
            raw = demo_raw(config_version="ui-1", thresholds__wait_escalation_minutes=25)
            ed.text_area(key="cfg_propose_text").set_value(json.dumps(raw))
            ed.text_input(key="cfg_propose_note").set_value("shorter wait threshold")
            ed.button(key="cfg_propose").click().run()
            self.assertTrue(any("gate PASSED" in s.value for s in ed.success), [e.value for e in ed.error])
            fp = hc.fingerprint(raw)
            self.assertFalse([b for b in ed.button if b.key == f"cfg_approve_{fp}"])          # an editor cannot approve
            ap = app(APPROVER)
            ap.text_input(key=f"cfg_note_{fp}").set_value("reviewed with operations")
            ap.button(key=f"cfg_approve_{fp}").click().run()
            self.assertFalse(ap.exception)
            ed = app(EDITOR)
            ed.button(key=f"cfg_activate_{fp}").click().run()
            self.assertEqual(cr.runtime_hospital(os.path.join(tmp, "ui.db"), {})[0].fingerprint, fp)
