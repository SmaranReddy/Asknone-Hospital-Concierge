"""The synthetic environment drives the REAL Streamlit app (AppTest): patient and staff surfaces of Hospital B, and the MIMIC
quarantine as an operator sees it. Fixture data only (tests/synthea_fixture.py)."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

import tests.apptest_compat  # noqa: F401
from asknone_hospital import mimic
from asknone_hospital.ports import synthetic_source as ss
from synthetic_env import build, environment, manifests
from tests import synthea_fixture as fx
from tests.auth_helpers import mint_staff_token, sign_in

ROOT = Path(__file__).resolve().parent.parent
B = "hospital-b-advanced"


class HospitalBApp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="asknone-synth-ui-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        src = Path(build.build_source(B, self.tmp / "b.sqlite", fhir_dir=fx.write(self.tmp / "fhir"))["path"])
        self.db = self.tmp / "app.db"
        env = mock.patch.dict(os.environ, {"ASKNONE_DB_PATH": str(self.db), "ASKNONE_HOSPITAL_CONFIG": str(manifests.path_for(B)),
                                           ss.SOURCE_ENV: str(src), "ASKNONE_STAFF_AUTH": "demo", "ASKNONE_DEMO_OTP_CONSOLE": "0"})
        env.start()
        self.addCleanup(env.stop)
        self.env = environment.prepare(B, self.db, src)
        self.at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        self.at.session_state["view"] = "app"
        self.at.run()
        self.ok()

    def ok(self):
        self.assertFalse(self.at.exception, [e.value for e in self.at.exception])

    def bodies(self):
        return "\n".join(md.value for m in self.at.chat_message for md in m.markdown)

    def test_patient_sees_source_facts_and_never_the_old_demo_values(self):
        sign_in(self.at, "PT-1002")
        self.ok()
        self.at.chat_input[0].set_value("Is my scan report ready?").run()
        self.ok()
        text = self.bodies()
        self.assertIn("does not have a final report yet", text)
        everything = text + " ".join(m.value for m in self.at.markdown)
        for demo_value in ("MRI is scheduled for 12:30 PM", "Token 14", "Checked in; waiting for consultation"):
            self.assertNotIn(demo_value, everything)

    def test_staff_of_hospital_b_sign_in_and_accept_from_their_team_queue(self):
        from asknone_hospital.agent import handle_message
        conv = self.env.store.create_conversation("PT-1008")
        r = handle_message(self.env.store, self.env.store.get_patient("PT-1008"), conv, "When will the discharge medicines be ready?")
        hid = r["handoff_id"]
        self.assertTrue(hid)
        staff_id = self.env.member("Discharge coordination")
        self.at.session_state["nav"] = "🧑‍⚕️ Staff console"
        self.at.session_state["staff_token"] = mint_staff_token(staff_id, str(self.db))
        self.at.run()
        self.ok()
        accept = [b for b in self.at.button if (b.key or "").startswith("accept_")]
        self.assertTrue(accept, "the discharge coordinator sees the request in the staff console")
        accept[0].click().run()
        self.ok()
        h = self.env.store.get_handoff(hid)
        self.assertEqual((h["status"], h["accepted_by_id"]), ("HUMAN_ACTIVE", staff_id))


class MimicQuarantineUi(unittest.TestCase):
    def test_setting_the_mimic_path_shows_a_refusal_and_no_mimic_section(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        fake = tmp / "anything.sqlite"
        fake.write_bytes(b"")
        with mock.patch.object(mimic, "QUARANTINED", True), \
                mock.patch.dict(os.environ, {"ASKNONE_DB_PATH": str(tmp / "ui.db"), "ASKNONE_MIMIC_DB_PATH": str(fake)}):
            at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
            at.session_state["view"] = "app"
            at.session_state["staff_token"] = mint_staff_token(db_path=str(tmp / "ui.db"))
            at.run()
            self.assertFalse(at.exception, [e.value for e in at.exception])
            nav = at.sidebar.radio(key="nav")
            self.assertFalse(any("MIMIC" in o for o in nav.options), nav.options)
            self.assertTrue(any("quarantined" in e.value for e in at.error), [e.value for e in at.error])


if __name__ == "__main__":
    unittest.main()
