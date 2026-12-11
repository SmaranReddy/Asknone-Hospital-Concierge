"""Streamlit AppTest (headless, in-process) UI tests. NOT a browser test: see TEST_REPORT.md for the real-browser check."""
import os
import tempfile
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

import tests.apptest_compat  # noqa: F401  (Streamlit 1.50 AppTest segmented_control bug)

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
        self.empty_state_markdown = " ".join(m.value for m in self.at.markdown)   # captured before any patient is chosen
        self.pick(0)                                                              # most tests start with the first patient selected

    def tearDown(self):
        if self._old is None:
            os.environ.pop("ASKNONE_DB_PATH", None)
        else:
            os.environ["ASKNONE_DB_PATH"] = self._old
        self.tmp.cleanup()

    def pick(self, index):
        sel = self.at.sidebar.selectbox[0]
        sel.select(sel.options[index]).run()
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

    # The redesigned app shows one section at a time (sidebar "nav"); staff controls live in the Staff console section.
    def section(self, index):
        nav = self.at.sidebar.radio(key="nav")
        nav.set_value(nav.options[index]).run()
        self.assertFalse(self.at.exception, [e.value for e in self.at.exception])

    def staff_click(self, prefix):
        """Click a Staff console button (accept_/return_/resolve_/run_tick), then come back to the patient chat."""
        self.section(1)
        self.button(prefix).click().run()
        self.assertFalse(self.at.exception, [e.value for e in self.at.exception])
        self.section(0)

    def staff_reply(self, text):
        self.section(1)
        [t for t in self.at.text_area if t.label.startswith("Reply to patient")][0].set_value(text)
        [b for b in self.at.button if b.label == "Send human reply"][0].click().run()
        self.assertFalse(self.at.exception, [e.value for e in self.at.exception])
        self.section(0)

    def speaking_as(self, label):
        self.at.sidebar.radio(key="speaker_role").set_value(label).run()

    def test_app_starts_without_errors_and_shows_demo_labelling(self):
        self.assertFalse(self.at.exception)
        self.assertEqual(len(self.at.tabs), 0)                                # sections moved to the sidebar
        self.assertEqual(len(self.at.sidebar.radio(key="nav").options), 4)
        self.assertEqual(len(self.at.sidebar.selectbox[0].options), 8)
        self.assertTrue(any("DEMO ONLY" in m.value for m in self.at.markdown))
        # Staff console section (fresh run: the detailed-view widgets of setUp trip a known AppTest/Streamlit 1.50 bug on re-run)
        staff = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        staff.session_state["view"] = "app"
        staff.session_state["nav"] = "🧑‍⚕️ Staff console"
        staff.run()
        self.assertFalse(staff.exception)
        self.assertEqual(len(staff.metric), 5)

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
        self.section(1)                                                    # Staff console
        self.assertTrue(any(b.key and b.key.startswith("resolve_") for b in self.at.button))   # still listed as open
        self.assertTrue(any(b.key and b.key.startswith("accept_") for b in self.at.button))    # can be taken over again

    def test_family_member_with_wrong_name_gets_no_record_details(self):
        self.speaking_as("Family member / attendant")
        self.at.sidebar.text_input[0].set_value("Somebody Else").run()
        self.chat("What is the bill?")
        self.assertIn("can't share their details", self.bodies())
        self.assertNotIn("258,000", self.bodies())

    def test_switching_patient_switches_conversation(self):
        self.chat("I'd like to talk to a human")
        sel = self.at.sidebar.selectbox[0]
        sel.select(sel.options[1]).run()
        self.assertFalse(self.at.exception)
        self.assertNotIn("talk to a human", self.bodies())

    def test_scheduler_tick_and_doctor_review_controls_render_and_work(self):
        self.chat("Please explain my treatment plan")
        self.section(1)                                                    # Staff console
        self.button("run_tick").click().run()
        self.assertFalse(self.at.exception)
        self.assertFalse([e.value for e in self.at.error if "failed" in e.value.lower()])   # (the permanent safety banner is an st.error by design)
        self.assertTrue([s.value for s in self.at.success if s.value.startswith("Escalated:")])   # the tick really ran
        self.at.run()
        self.assertTrue(any("Doctor review queue" in m.value for m in self.at.markdown))

    def test_all_sections_render_for_every_patient(self):
        sel = self.at.sidebar.selectbox[0]
        for opt in list(sel.options):
            self.at.sidebar.selectbox[0].select(opt).run()
            self.assertFalse(self.at.exception, opt)
            for label in self.at.sidebar.radio(key="nav").options:
                self.at.sidebar.radio(key="nav").set_value(label).run()
                self.assertFalse(self.at.exception, (opt, label))
            self.at.sidebar.radio(key="nav").set_value(self.at.sidebar.radio(key="nav").options[0]).run()

    # ---- personalised greeting and patient switching
    def test_greeting_uses_the_selected_patients_first_name_from_the_records(self):
        names = {o: o.split(" · ")[0] for o in self.at.sidebar.selectbox[0].options}
        for i, (opt, full) in enumerate(names.items()):
            self.pick(i)
            self.assertEqual(len(self.greeting()), 1)
            self.assertIn(f"Hi, {full.split()[0]}! How can I help you today?", self.greeting()[0], opt)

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
        self.assertTrue(any("No patient selected" in c.value for c in fresh.sidebar.caption))

    def test_switching_patients_does_not_leak_the_previous_conversation_or_identity(self):
        self.pick(0)
        self.chat("SECRET-ALPHA I want to talk to a human")
        self.speaking_as("Family member / attendant")
        self.at.sidebar.text_input[0].set_value("Rohan Menon").run()
        self.pick(1)                                                       # Kabir Sethi
        self.assertNotIn("SECRET-ALPHA", self.bodies())
        self.assertEqual(self.at.sidebar.radio(key="speaker_role").value, "Patient")        # speaker identity reset
        self.chat("What is my insurance status?")
        self.assertNotIn("SECRET-ALPHA", self.bodies())
        self.pick(0)               # back: the thread holds an open request, so it is reopened, never replaced (conversation_to_open) ...
        self.assertIn("SECRET-ALPHA", self.bodies())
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
        self.assertIn("Demo coordinator has joined the conversation", md)
        self.assertIn("AskNone is paused", md)
        self.assertFalse([b for b in self.at.button if (b.key or "").startswith("chip_")])       # a person owns it: no AI suggestions
        self.staff_reply("Hello from the desk.")
        self.assertIn("Hello from the desk.", self.bodies())
        self.assertIn("<b>Demo coordinator</b>", self.bodies())                                   # staff author shown on the message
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
        self.speaking_as("Family member / attendant")
        self.at.sidebar.text_input[0].set_value("Somebody Else").run()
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
        self.at.sidebar.text_input[0].set_value("Rohan Menon").run()       # the family contact on record sees the details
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
        sel = at.sidebar.selectbox[0]
        sel.select(sel.options[0]).run()
        self.at = at
        md = " ".join(m.value for m in self.at.markdown if "<style>" not in m.value)
        self.assertIn("an-glass-greeting", md)
        self.assertIn("Hey! Aditi", md)
        self.assertIn("How can I help you today?", md)
        for detail in ("an-ident", "an-composer-note", "an-status"):
            self.assertNotIn(detail, md)
        self.assertEqual(len(self.at.chat_input), 1)
        self.assertIn("an-suggest-label", md)                       # suggested messages sit under the composer
        self.assertTrue([b for b in self.at.button if (b.key or "").startswith("chip_")])
        self.at.chat_input[0].set_value("I need to see a doctor").run()
        self.assertFalse(self.at.exception)
        self.assertTrue(any("doctor" in m.markdown[1].value.lower() for m in self.at.chat_message if len(m.markdown) > 1))

