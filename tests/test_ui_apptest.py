"""Streamlit AppTest (headless, in-process) UI tests. NOT a browser test: see TEST_REPORT.md for the real-browser check."""
import os
import tempfile
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

import tests.apptest_compat  # noqa: F401  (Streamlit 1.50 AppTest segmented_control bug)
from tests.auth_helpers import PATIENTS, mint_staff_token, sign_in

ROOT = Path(__file__).resolve().parent.parent


class UiAppTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = os.environ.get("ASKNONE_DB_PATH")
        os.environ["ASKNONE_DB_PATH"] = os.path.join(self.tmp.name, "ui.db")   # never touch the shipped demo database
        self.at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        self.at.session_state["view"] = "app"
        self.at.session_state["detailed_view"] = True   # most tests exercise the detailed view; the simple board has its own test
        self.at.run()
        self.empty_state_markdown = " ".join(m.value for m in self.at.markdown)   # captured before anyone signs in
        self.staff = None
        self.pick(0)                                                              # most tests start signed in as the first patient

    def tearDown(self):
        if self._old is None:
            os.environ.pop("ASKNONE_DB_PATH", None)
        else:
            os.environ["ASKNONE_DB_PATH"] = self._old
        self.tmp.cleanup()

    def pick(self, index):
        """Patient switching is now: sign out, then sign in as the other patient (a real server-side session; ADR-007)."""
        sign_in(self.at, PATIENTS[index])
        self.at.session_state["detailed_view"] = True      # signing out clears it; these tests exercise the detailed view
        self.at.run()
        self.assertFalse(self.at.exception, [e.value for e in self.at.exception])

    def greeting(self):
        return [m.value for m in self.at.markdown if 'class="greeting"' in m.value]

    def chat(self, text):
        self.at.chat_input[0].set_value(text).run()
        self.assertFalse(self.at.exception, [e.value for e in self.at.exception])

    def markdown(self):
        return " ".join(m.value for m in self.at.markdown)

    def bodies(self):
        return "\n".join(md.value for m in self.at.chat_message for md in m.markdown)

    def button(self, prefix):
        found = [b for b in self.at.button if (b.key or "").startswith(prefix)]
        self.assertTrue(found, f"no button {prefix}")
        return found[0]

    # Staff work happens in a SEPARATE session (a patient session never renders the staff console): one AppTest is the signed-in
    # patient, the other the staff member, sharing the test database, like two browsers.
    def staff_app(self):
        if self.staff is None:
            self.staff = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
            self.staff.session_state["view"] = "app"
            self.staff.session_state["nav"] = "🧑‍⚕️ Staff console"
            self.staff.session_state["staff_token"] = mint_staff_token()     # a verified supervisor session (ADR-009)
        self.staff.run()
        self.assertFalse(self.staff.exception, [e.value for e in self.staff.exception])
        return self.staff

    def staff_click(self, prefix):
        """Click a Staff console button (accept_/return_/resolve_/run_tick) in the staff session, then refresh the patient view."""
        staff = self.staff_app()
        [b for b in staff.button if (b.key or "").startswith(prefix)][0].click().run()
        self.assertFalse(staff.exception, [e.value for e in staff.exception])
        self.at.run()

    def staff_reply(self, text):
        staff = self.staff_app()
        [t for t in staff.text_area if t.label.startswith("Reply to patient")][0].set_value(text)
        [b for b in staff.button if b.label == "Send human reply"][0].click().run()
        self.assertFalse(staff.exception, [e.value for e in staff.exception])
        self.at.run()

    def attendant(self, permissions):
        """Sign in as a verified attendant of PT-1001 (a hospital-verified delegation; never a typed name)."""
        from asknone_hospital.auth.delegations import create_delegation
        from asknone_hospital.storage import Store
        did = create_delegation(Store(), "PT-1001", "+12025550150", "Rohan Menon", permissions, verified_by="Front desk (demo)")
        sign_in(self.at, "PT-1001", kind="attendant", delegation_id=did)
        self.at.session_state["detailed_view"] = True
        self.at.run()

    def test_app_starts_without_errors_and_shows_demo_labelling(self):
        self.assertFalse(self.at.exception)
        self.assertEqual(len(self.at.tabs), 0)                                # sections moved to the sidebar
        self.assertEqual(len(self.at.sidebar.radio(key="nav").options), 1)    # a patient session: the patient chat only
        self.assertEqual(len(self.at.sidebar.selectbox), 0)                   # no patient picker anywhere
        self.assertTrue(any("DEMO ONLY" in m.value for m in self.at.markdown))
        # Staff console section (fresh run: the detailed-view widgets of setUp trip a known AppTest/Streamlit 1.50 bug on re-run)
        staff = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        staff.session_state["view"] = "app"
        staff.session_state["nav"] = "🧑‍⚕️ Staff console"
        staff.session_state["staff_token"] = mint_staff_token()
        staff.run()
        self.assertFalse(staff.exception)
        self.assertEqual(len(staff.metric), 5)
        self.assertEqual(len(staff.sidebar.radio(key="nav").options), 10)     # nine sections (patients, roster, insights, operations, configuration) + the demo codes panel

    def test_patient_chat_round_trip_english_and_hindi(self):
        self.chat("What is my insurance status?")
        self.assertIn("can't confirm coverage", self.bodies())
        self.chat("मेरा बीमा स्टेटस क्या है")
        self.assertIn("दर्ज बीमा स्थिति", self.bodies())

    def test_urgent_message_shows_emergency_instruction(self):
        self.chat("my father has chest pain")
        self.assertIn("emergency", self.bodies().lower())

    def test_human_takeover_end_to_end_through_the_ui(self):
        self.chat("I'd like to talk to a human")
        self.assertIn("Waiting for staff to accept", self.markdown())                       # redesigned: concierge status line (markdown)
        self.staff_click("accept_")
        self.assertFalse(self.at.exception)
        self.assertIn("AI replies paused", self.markdown())                                 # redesigned: concierge status line (markdown)
        self.chat("Any update?")
        self.assertNotIn("can't confirm coverage", self.bodies())
        self.staff_reply("This is Demo coordinator.")
        self.assertFalse(self.at.exception)
        self.assertIn("This is Demo coordinator.", self.bodies())
        self.staff_click("resolve_")
        self.assertFalse(self.at.exception)
        self.assertIn("AI coordination active", self.markdown())                            # redesigned: concierge status line (markdown)
        self.assertIn("marked your request as resolved", self.bodies())

    def test_return_to_ai_keeps_request_open_in_console(self):
        self.chat("I'd like to talk to a human")
        self.staff_click("accept_")
        self.staff_click("return_")
        self.assertFalse(self.at.exception)
        staff = self.staff_app()                                           # Staff console (staff session)
        self.assertTrue(any(b.key and b.key.startswith("resolve_") for b in staff.button))     # still listed as open
        self.assertTrue(any(b.key and b.key.startswith("accept_") for b in staff.button))      # can be taken over again

    def test_family_member_with_wrong_name_gets_no_record_details(self):
        # ADR-007: a typed name no longer exists as a way in. An attendant whose delegation lacks view_record gets no details.
        self.attendant(["chat"])
        self.chat("What is the bill?")
        self.assertIn("can't share their details", self.bodies())
        self.assertNotIn("258,000", self.bodies())

    def test_switching_patient_switches_conversation(self):
        self.chat("I'd like to talk to a human")
        self.pick(1)                                                       # sign out, sign in as Kabir Sethi
        self.assertFalse(self.at.exception)
        self.assertNotIn("talk to a human", self.bodies())

    def test_scheduler_tick_and_doctor_review_controls_render_and_work(self):
        self.chat("Please explain my treatment plan")
        staff = self.staff_app()                                           # Staff console (staff session)
        [b for b in staff.button if b.key == "run_tick"][0].click().run()
        self.assertFalse(staff.exception)
        self.assertFalse([e.value for e in staff.error if "failed" in e.value.lower()])   # (the permanent safety banner is an st.error by design)
        self.assertTrue([s.value for s in staff.success if s.value.startswith("Scheduler tick run for")])   # the tick really ran
        self.assertFalse([s.value for s in staff.success if "['" in s.value])                            # in words, no raw lists
        staff.run()
        self.assertTrue(any("Doctor review queue" in m.value for m in staff.markdown))

    def test_a_doctor_records_a_prescription_in_the_staff_console_and_the_patient_sees_it(self):
        from asknone_hospital.storage import Store
        doc = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        doc.session_state["view"] = "app"
        doc.session_state["nav"] = "🧑‍⚕️ Staff console"
        doc.session_state["staff_token"] = mint_staff_token("ST-009")        # Dr. Arjun Menon (demo)
        doc.run()
        self.assertFalse(doc.exception, [e.value for e in doc.exception])
        self.assertTrue(any("Prescriptions (doctor-recorded" in m.value for m in doc.markdown))
        pick = doc.selectbox(key="rx_patient")
        pick.set_value([o for o in pick.options if "PT-1001" in o][0]).run()
        doc.text_input(key="rx_medicine").set_value("Pantoprazole 40 mg")
        doc.text_area(key="rx_instructions").set_value("1 tablet before breakfast for 14 days (demo)")
        doc.button(key="rx_add").click().run()
        self.assertFalse(doc.exception, [e.value for e in doc.exception])
        rows = Store().list_prescriptions("PT-1001")
        self.assertIn(("Pantoprazole 40 mg", "ST-009"), [(r["medicine"], r["prescribed_by"]) for r in rows])
        self.chat("what are the medicines prescribed by the doctor for me")          # self.at is signed in as PT-1001
        self.assertIn("1 tablet before breakfast for 14 days (demo)", self.bodies())
        rx = [r for r in rows if r["medicine"] == "Pantoprazole 40 mg"][0]
        doc.button(key=f"rx_stop_{rx['id']}").click().run()
        self.assertEqual([r["status"] for r in Store().list_prescriptions("PT-1001") if r["id"] == rx["id"]], ["STOPPED"])

    def test_a_supervisor_sees_no_prescription_form(self):
        staff = self.staff_app()
        self.assertFalse([b for b in staff.button if b.key == "rx_add"])
        self.assertTrue(any("Only a signed-in doctor can record prescriptions" in i.value for i in staff.info))

    def test_all_sections_render_for_every_patient(self):
        for i, pid in enumerate(PATIENTS):
            self.pick(i)
            self.assertFalse(self.at.exception, pid)
            self.assertEqual(self.at.sidebar.radio(key="nav").options, ["💬 Patient & family"], pid)
        staff = self.staff_app()                                          # every staff/internal section, in a staff session
        for label in staff.sidebar.radio(key="nav").options:
            staff.sidebar.radio(key="nav").set_value(label).run()
            self.assertFalse(staff.exception, label)

    # ---- personalised greeting and patient switching
    def test_greeting_uses_the_selected_patients_first_name_from_the_records(self):
        from asknone_hospital.seed import DEMO_PATIENTS
        names = {p["id"]: p["name"] for p in DEMO_PATIENTS}
        for i, pid in enumerate(PATIENTS):
            self.pick(i)
            self.assertEqual(len(self.greeting()), 1)
            self.assertIn(f"Hi, {names[pid].split()[0]}! How can I help you today?", self.greeting()[0], pid)

    def test_greeting_updates_when_switching_patients(self):
        self.pick(0)
        self.assertIn("Hi, Aditi!", self.greeting()[0])
        self.pick(7)                                                      # Rahul Verma (PT-1008)
        self.assertIn("Hi, Rahul! How can I help you today?", self.greeting()[0])
        self.assertNotIn("Aditi", self.greeting()[0])

    def test_no_selection_shows_the_default_welcome_state(self):
        self.assertIn("Welcome to AskNone Hospital Concierge", self.empty_state_markdown)
        self.assertNotIn("Hi, ", self.empty_state_markdown)
        fresh = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        fresh.session_state["view"] = "app"
        fresh.run()
        self.assertFalse(fresh.exception)
        # no PATIENT chat without a patient; only the anonymous front-door contact widget (no record access)
        self.assertEqual([c.key for c in fresh.chat_input], ["visitor_input"])
        self.assertTrue(any("Not signed in" in c.value for c in fresh.sidebar.caption))

    def test_switching_patients_does_not_leak_the_previous_conversation_or_identity(self):
        self.pick(0)
        self.chat("SECRET-ALPHA I want to talk to a human")
        self.pick(1)                                                       # sign out, sign in as Kabir Sethi
        self.assertNotIn("SECRET-ALPHA", self.bodies())
        self.assertEqual(self.at.session_state["conversation_patient_id"], "PT-1002")    # nothing of the previous session carried over
        self.chat("What is my insurance status?")
        self.assertNotIn("SECRET-ALPHA", self.bodies())
        self.pick(0)               # back: every session starts fresh (owner, 23 Dec 2026), even with an open request ...
        self.assertNotIn("SECRET-ALPHA", self.bodies())
        from asknone_hospital.storage import Store
        store = Store()            # ... and Aditi's earlier thread is intact in storage, only under her own record
        with store.connect(False) as con:
            owners = {r[0] for r in con.execute("SELECT c.patient_id FROM messages m JOIN conversations c ON c.id=m.conversation_id "
                                                "WHERE m.body LIKE '%SECRET-ALPHA%'")}
        self.assertEqual(owners, {"PT-1001"})

    # ---- redesigned concierge: identity strip, handoff status card, confirmation, chips
    def test_identity_strip_shows_record_details_for_the_selected_patient(self):
        md = self.markdown()
        for text in ("Aditi Menon", "PT-1001", "Cardiology", "5 of 8", "Admission and insurance approval", "Preferred language"):
            self.assertIn(text, md)
        self.pick(7)
        md = self.markdown()
        self.assertIn("PT-1008", md)
        self.assertNotIn("PT-1001", md)

    def test_handoff_card_follows_every_state_and_the_patient_confirms_in_the_same_thread(self):
        from asknone_hospital.storage import Store
        self.chat("I'd like to talk to a human")
        self.assertIn("Your request has been sent", self.markdown())
        self.assertTrue([b for b in self.at.button if (b.key or "").startswith("chip_")])        # AI still active: suggestions offered
        self.staff_click("accept_")
        md = self.markdown()
        self.assertIn("Harish Bhatt (demo) has joined the conversation", md)      # the signed-in staff member (ADR-009), not a typed name
        self.assertIn("AskNone is paused", md)
        self.assertFalse([b for b in self.at.button if (b.key or "").startswith("chip_")])       # a person owns it: no AI suggestions
        self.staff_reply("Hello from the desk.")
        self.assertIn("Hello from the desk.", self.bodies())
        self.assertIn("<b>Harish Bhatt (demo)</b>", self.bodies())                                   # staff author shown on the message
        self.staff_click("return_")
        self.assertIn("back with AskNone", self.markdown())
        self.assertIn("AI coordination active", self.markdown())
        self.staff_click("accept_")
        self.staff_click("resolve_")
        self.assertIn("Is everything sorted?", self.markdown())
        self.button("confirm_yes").click().run()
        self.assertFalse(self.at.exception)
        store = Store()
        h = store.list_handoffs(patient_id="PT-1001")[0]
        self.assertIsNotNone(h["confirmed_at"])                                                   # loop closed through the chip
        self.assertNotIn("Is everything sorted?", self.markdown())

    def test_confirm_no_chip_reopens_the_request(self):
        from asknone_hospital.storage import Store
        self.chat("I'd like to talk to a human")
        self.staff_click("accept_")
        self.staff_click("resolve_")
        self.button("confirm_no").click().run()
        self.assertFalse(self.at.exception)
        self.assertEqual(Store().list_handoffs(patient_id="PT-1001")[0]["status"], "PENDING")
        self.assertIn("Your request has been sent", self.markdown())

    def test_suggestion_chip_sends_a_real_message(self):
        chip = [b for b in self.at.button if (b.key or "").startswith("chip_") and "insurance" in b.label.lower()][0]
        chip.click().run()
        self.assertFalse(self.at.exception)
        self.assertIn("can't confirm coverage", self.bodies())

    def test_hindi_interface_toggle_keeps_the_greeting_and_adds_hindi(self):
        self.at.session_state["ui_lang"] = "हिन्दी"
        self.at.run()
        self.assertIn("Hi, Aditi! How can I help you today?", self.greeting()[0])
        self.assertIn("नमस्ते, Aditi!", self.greeting()[0])
        self.assertIn("AI समन्वय सक्रिय", self.markdown())                                       # status line in Hindi
        self.assertIn("आपकी देखभाल यात्रा", self.markdown())                                      # journey panel in Hindi
        self.assertIn("AskNone को संदेश लिखें", self.at.chat_input[0].placeholder)

    def test_unverified_family_member_sees_no_record_panels(self):
        self.attendant(["chat"])                                         # verified attendant WITHOUT view_record
        md = self.markdown()                                             # default (Journey) view
        self.assertIn("Record details are shown only", md)
        for record_text in ("Admitted for planned care", "Insurance desk update due by 12:30 PM", "Pre-authorisation is being tracked"):
            self.assertNotIn(record_text, md)
        self.assertIn("Admission and insurance approval", md)              # stage and accountable team stay visible, as before
        for view in ("memory", "requests"):
            self.at.session_state["rail_view"] = view
            self.at.run()
            md = self.markdown()
            self.assertIn("Record details are shown only", md)
            self.assertNotIn("Cashless pre-approval pending", md)
        self.attendant(["chat", "view_record"])                           # an attendant verified WITH view_record sees the details
        self.at.session_state["rail_view"] = "journey"
        self.at.run()
        self.assertIn("Admitted for planned care", self.markdown())

    def test_a_failed_message_shows_an_error_and_leaves_no_delivered_bubble(self):
        from unittest import mock
        with mock.patch("asknone_hospital.agent.handle_message", side_effect=RuntimeError("simulated outage")):
            self.chat("What is my insurance status?")
        self.assertFalse(self.at.exception)
        self.assertTrue(any("could not be processed" in e.value for e in self.at.error))
        self.assertNotIn("What is my insurance status?", self.bodies())

    def test_simple_view_is_just_a_greeting_and_the_composer(self):
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)      # fresh run: simple view is the default
        at.session_state["view"] = "app"
        at.run()
        sign_in(at, "PT-1001")
        self.at = at
        md = " ".join(m.value for m in self.at.markdown if "<style>" not in m.value)
        self.assertIn("an-glass-greeting", md)
        self.assertIn("Hey! Aditi", md)
        self.assertIn("How can I help", md)                          # the assistant's own greeting opens the new session
        for detail in ("an-ident", "an-composer-note", "an-status"):
            self.assertNotIn(detail, md)
        self.assertEqual(len(self.at.chat_input), 1)
        self.assertIn("an-suggest-label", md)                       # suggested messages sit under the composer
        self.assertTrue([b for b in self.at.button if (b.key or "").startswith("chip_")])
        self.at.chat_input[0].set_value("I need to see a doctor").run()
        self.assertFalse(self.at.exception)
        self.assertTrue(any("doctor" in m.markdown[1].value.lower() for m in self.at.chat_message if len(m.markdown) > 1))

