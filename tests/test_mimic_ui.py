"""AppTest (headless) checks of the internal MIMIC staff section, on the FABRICATED fixture only."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

import tests.apptest_compat  # noqa: F401
from asknone_hospital import mimic
from asknone_hospital.mimic import importer
from tests import mimic_fixture as fx

ROOT = Path(__file__).resolve().parent.parent


class MimicUi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        src = fx.write(Path(self.tmp.name) / "src")
        self.mdb = Path(self.tmp.name) / "m.sqlite"
        importer.run(src, self.mdb)
        env = mock.patch.dict(os.environ, {"ASKNONE_DB_PATH": os.path.join(self.tmp.name, "ui.db"),
                                           "ASKNONE_MIMIC_DB_PATH": str(self.mdb)})
        env.start()
        self.addCleanup(env.stop)
        self.at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        self.at.session_state["view"] = "app"
        self.at.run()
        self.ok()

    def ok(self):
        self.assertFalse(self.at.exception, [e.value for e in self.at.exception])

    def open_section(self):
        nav = self.at.sidebar.radio(key="nav")
        self.assertEqual(nav.options[-1], "🗂️ MIMIC test data (internal)")
        nav.set_value(nav.options[-1]).run()
        self.ok()

    def text(self):
        return " ".join([w.value for w in self.at.warning] + [m.value for m in self.at.markdown] + [c.value for c in self.at.caption])

    def test_section_shows_banner_journey_and_no_values(self):
        self.open_section()
        self.assertIn(mimic.BANNER, self.text())
        self.at.selectbox(key="mimic_patient").select("MIMIC-P-001").run()
        self.ok()
        self.assertIn(mimic.BANNER, self.text())                      # still on screen with records displayed
        self.assertIn("MIMIC-E-0001 · historical admission of MIMIC-P-001", self.text())
        frames = [d.value for d in self.at.dataframe]
        journey = frames[0]
        self.assertEqual(journey["Event"].iloc[0], "Emergency department registration")
        self.assertEqual(journey["Event"].iloc[-1], "Hospital discharge")
        labs = next(f for f in frames if "Test" in f.columns)
        self.assertEqual(list(labs["Test"]), ["ZZ Fixture Test", "ZZ Fixture Test"])
        for col in ("Value", "value", "Flag", "flag", "valuenum"):
            self.assertNotIn(col, labs.columns)
        self.assertNotIn("9.9", labs.to_csv())                       # the fixture's lab value is never displayed

    def test_create_test_case_and_open_it_in_the_coordination_chat(self):
        self.open_section()
        self.at.selectbox(key="mimic_patient").select("MIMIC-P-001").run()
        create = self.at.button(key="case_create_MIMIC-E-0001")
        self.assertTrue(create.disabled)                              # stage and staff name are required
        self.at.selectbox(key="case_stage_MIMIC-E-0001").select(6).run()
        self.at.text_input(key="case_staff_MIMIC-E-0001").input("Asha (demo)").run()
        self.at.button(key="case_create_MIMIC-E-0001").click().run()
        self.ok()
        self.assertIn("PT-ME0001", " ".join(s.value for s in self.at.success))
        self.at.button(key="open_case_PT-ME0001").click().run()
        self.ok()
        self.assertEqual(self.at.sidebar.radio(key="nav").value, "💬 Patient & family")
        self.assertIn("PT-ME0001", self.at.sidebar.selectbox[0].value)
        self.at.chat_input[0].set_value("I want to speak to a person please").run()
        self.ok()
        self.assertNotIn(mimic.BANNER, self.text())                    # the patient-facing chat shows no MIMIC records


class DefaultAppUnchanged(unittest.TestCase):
    def test_section_hidden_when_not_configured(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
                os.environ, {"ASKNONE_DB_PATH": os.path.join(tmp, "ui.db"), "ASKNONE_MIMIC_DB_PATH": ""}):
            at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
            at.session_state["view"] = "app"
            at.run()
            self.assertFalse(at.exception)
            self.assertEqual(len(at.sidebar.radio(key="nav").options), 4)


if __name__ == "__main__":
    unittest.main()
