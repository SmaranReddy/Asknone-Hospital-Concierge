"""AppTest (headless) checks of the internal MIMIC staff section, on the FABRICATED fixture only."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

from tests.auth_helpers import mint_staff_token

import tests.apptest_compat  # noqa: F401
from asknone_hospital import mimic
from asknone_hospital.mimic import importer
from tests import mimic_fixture as fx


def setUpModule():
    # ADR-015: MIMIC is quarantined. These tests exercise the quarantined CODE against the FABRICATED fixture only (never MIMIC
    # data); the lock is lifted inside this test process alone. No setting can do this in a running app.
    global _quarantine_patch
    _quarantine_patch = mock.patch.object(mimic, "QUARANTINED", False)
    _quarantine_patch.start()


def tearDownModule():
    _quarantine_patch.stop()

ROOT = Path(__file__).resolve().parent.parent


class MimicUi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        src = fx.write(Path(self.tmp.name) / "src")
        self.mdb = Path(self.tmp.name) / "m.sqlite"
        importer.run(src, self.mdb)
        policy = Path(self.tmp.name) / "access.json"
        policy.write_text(json.dumps(POLICY), encoding="utf-8")
        env = mock.patch.dict(os.environ, {"ASKNONE_DB_PATH": os.path.join(self.tmp.name, "ui.db"),
                                           "ASKNONE_MIMIC_DB_PATH": str(self.mdb),
                                           "ASKNONE_MIMIC_ACCESS_FILE": str(policy)})
        env.start()
        self.addCleanup(env.stop)
        self.at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        self.at.session_state["view"] = "app"
        self.at.session_state["staff_token"] = mint_staff_token()     # internal section: a verified supervisor session (ADR-009)
        self.at.run()
        self.ok()

    def ok(self):
        self.assertFalse(self.at.exception, [e.value for e in self.at.exception])

    def open_section(self, staff="test-staff-a"):
        nav = self.at.sidebar.radio(key="nav")
        self.assertEqual(nav.options[-1], "🗂️ MIMIC test data (internal)")
        nav.set_value(nav.options[-1]).run()
        self.ok()
        if staff:
            self.at.selectbox(key="mimic_identity_choice").select(staff).run()
            self.at.button(key="mimic_start_session").click().run()
            self.ok()

    def text(self):
        return " ".join([w.value for w in self.at.warning] + [m.value for m in self.at.markdown] + [c.value for c in self.at.caption])

    def test_section_shows_banner_journey_and_lab_records_as_recorded(self):
        # Changed in ADR-006: lab records now show the recorded result, unit, range and flag verbatim (previously hidden).
        self.open_section()
        self.assertIn(mimic.BANNER, self.text())
        self.at.selectbox(key="mimic_patient").select("MIMIC-P-001").run()
        self.ok()
        self.assertIn(mimic.BANNER, self.text())                      # still on screen with records displayed
        self.assertIn("MIMIC-E-0001 · historical admission of MIMIC-P-001", self.text())
        self.assertEqual(len(self.at.dataframe), 0)                   # st.table only: no CSV download toolbar
        frames = [t.value for t in self.at.table]
        journey = frames[0]
        self.assertEqual(journey["Event"].iloc[0], "Emergency department registration")
        self.assertEqual(journey["Event"].iloc[-1], "Hospital discharge")
        labs = next(f for f in frames if "Result (as recorded)" in f.columns)
        self.assertEqual(list(labs["Test"]), ["ZZ Fixture Test", "ZZ Fixture Test"])
        self.assertEqual(list(labs["Result (as recorded)"]), ["4.0", "9.9"])          # verbatim, oldest first
        self.assertEqual(list(labs["Unit"]), ["mg/dL", "mg/dL"])
        self.assertEqual(list(labs["Reference range (as recorded)"]), ["1 – 5", "1 – 5"])
        self.assertEqual(list(labs["Flag (as recorded)"]), ["no flag recorded", "abnormal"])
        self.assertTrue(all(src.startswith("hosp_labevents row ") for src in labs["Source"]))
        self.assertIn("does not mean the result was normal", self.text())

    def test_create_test_case_and_open_it_in_the_coordination_chat(self):
        self.open_section()
        self.at.selectbox(key="mimic_patient").select("MIMIC-P-001").run()
        create = self.at.button(key="case_create_MIMIC-E-0001")
        self.assertTrue(create.disabled)                              # the stage is required
        self.at.selectbox(key="case_stage_MIMIC-E-0001").select(6).run()
        self.at.button(key="case_create_MIMIC-E-0001").click().run()
        self.ok()
        self.assertIn("PT-ME0001", " ".join(s.value for s in self.at.success))
        # Changed in ADR-007: a test case has no patient sign-in, so it can no longer be opened as a patient chat from here
        # (that put a staff-chosen identity into the patient chat). It is driven by the scenario sender, then by staff.
        self.assertFalse([b for b in self.at.button if (b.key or "").startswith("open_case_")])
        scen = self.at.selectbox(key="scen_PT-ME0001")
        human = next(o for o in scen.options if "person" in o.lower() or "human" in o.lower())
        scen.select(human).run()
        self.at.button(key="scen_send_PT-ME0001").click().run()
        self.ok()
        self.assertIn("opened for staff", " ".join(s.value for s in self.at.success))
        from asknone_hospital.storage import Store
        conv = Store().conversation_to_open("PT-ME0001", "patient", None)
        bodies = " ".join(m["body"] for m in Store().list_messages(conv))
        self.assertNotIn(mimic.BANNER, bodies)                          # the coordination chat holds no MIMIC records
        self.assertNotIn("ZZ Fixture Test", bodies)


POLICY = {"version": 1, "identity": "unauthenticated-local-test", "staff": {
    "test-staff-a": {"display_name": "Test staff A (demo)", "patients": ["MIMIC-P-001"]},
    "test-staff-b": {"display_name": "Test staff B (demo)", "patients": ["MIMIC-P-002"]},
}}


class DefaultAppUnchanged(unittest.TestCase):
    def test_section_hidden_when_not_configured(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
                os.environ, {"ASKNONE_DB_PATH": os.path.join(tmp, "ui.db"), "ASKNONE_MIMIC_DB_PATH": ""}):
            at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
            at.session_state["view"] = "app"
            at.run()
            self.assertFalse(at.exception)
            options = at.sidebar.radio(key="nav").options
            self.assertNotIn("🗂️ MIMIC test data (internal)", options)
            self.assertEqual(len(options), 10)                         # 9 sections (patients, roster, insights, operations, configuration) + the demo sign-in codes panel


if __name__ == "__main__":
    unittest.main()
