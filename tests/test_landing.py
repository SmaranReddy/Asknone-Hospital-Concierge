"""Landing page and widget preview. Synthetic data only."""
import os
import tempfile
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

from tests.auth_helpers import otp_sign_in
from tests.helpers import Base
from ui import landing

ROOT = Path(__file__).resolve().parent.parent


class Preview(Base):
    pid = "PT-1006"

    def test_preview_comes_from_the_record_and_names_the_department(self):
        line = landing.preview_line(self.store, self.store.get_patient(self.pid))
        self.assertIn("Oncology", line)
        self.assertIn("OPD appointment confirmed", line)
        self.assertNotIn("demo record", line)

    def test_open_request_takes_priority_and_is_described_in_plain_words(self):
        self.send("I'd like to talk to a human")
        line = landing.preview_line(self.store, self.store.get_patient(self.pid))
        self.assertIn("still open", line)
        self.assertIn("waiting to be picked up", line)

    def test_preview_never_echoes_the_patients_own_words(self):
        self.send("My father has diabetes and I take metformin daily, what is my insurance status?")
        line = landing.preview_line(self.store, self.store.get_patient(self.pid)).lower()
        for w in ("diabetes", "metformin", "father"):
            self.assertNotIn(w, line)

    def test_preview_is_short(self):
        for p in self.store.list_patients():
            self.assertLessEqual(len(landing.preview_line(self.store, p)), 121)


class LandingPage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = os.environ.get("ASKNONE_DB_PATH")
        os.environ["ASKNONE_DB_PATH"] = os.path.join(self.tmp.name, "ui.db")

    def tearDown(self):
        os.environ.pop("ASKNONE_DB_PATH", None) if self._old is None else os.environ.__setitem__("ASKNONE_DB_PATH", self._old)
        self.tmp.cleanup()

    def run_app(self):
        return AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()

    def pick(self, at, pid):
        """ADR-007: the customer picker is gone; a patient signs in with their demo number and a one-time code."""
        otp_sign_in(at, pid)

    def test_every_new_load_starts_at_the_sign_in_screen(self):
        at = self.run_app()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["view"], "select")
        self.assertEqual(len(at.selectbox), 0)                                     # no customer picker any more (ADR-007)
        self.assertEqual([t.key for t in at.text_input], ["login_phone_input"])
        self.assertFalse([b for b in at.button if b.key == "widget_open_btn"])        # no widget yet
        self.assertEqual(len(at.sidebar.radio), 0)

    def test_picking_a_customer_goes_to_the_landing_page_showing_their_name_in_page_and_widget(self):
        at = self.run_app()
        self.pick(at, "PT-1006")
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["view"], "landing")
        md = " ".join(m.value for m in at.markdown)
        self.assertIn("One point of contact for every patient", md)
        self.assertIn("Welcome back, Arjun", md)                                     # on the page
        self.assertIn("signed in as <b>Arjun Rao</b>", md)
        self.assertIn("an-lp-user'>Arjun Rao<", md)                              # the nav shows the selected customer, not "Sign in"
        self.assertNotIn("Sign in", md)
        self.assertIn("an-ax'>Ax<", md)                                          # the Ax logo, top left
        opener = [b for b in at.button if b.key == "widget_open_btn"][0]
        self.assertIn("Hey Arjun!", opener.label)                                      # in the model window
        at.button(key="widget_open_btn").click().run()
        self.assertTrue(any("Hey! Arjun" in m.value for m in at.markdown))             # greeting inside the opened window

    def test_visitor_choice_and_switching_customer(self):
        at = self.run_app()
        at.button(key="pick_visitor").click().run()
        self.assertIn("an-lp-user'>Sign in<", " ".join(m.value for m in at.markdown))      # no customer selected: the nav keeps "Sign in"
        self.assertEqual(at.session_state["view"], "landing")
        self.assertIn("Hey there!", [b for b in at.button if b.key == "widget_open_btn"][0].label)
        at.button(key="sign_in").click().run()                                   # the visitor chooses to sign in
        self.assertEqual(at.session_state["view"], "select")
        self.pick(at, "PT-1003")
        self.assertIn("Hey Sara!", [b for b in at.button if b.key == "widget_open_btn"][0].label)

    def test_the_floating_chat_starts_live_updates_for_its_own_conversation(self):
        """Regression (demo rehearsal, 16 Dec 2026): the landing view stopped before the live poller was started, so a staff reply,
        "Is this resolved?" or an escalation notice reached the floating chat only after the family acted. The poller's fingerprint
        must now be recorded on the landing view, for this family's conversation, and change when another session writes to it."""
        at = self.run_app()
        self.pick(at, "PT-1006")
        at.button(key="widget_open_btn").click().run()
        at.chat_input[0].set_value("I'd like to talk to a human").run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["view"], "landing")                     # still the floating chat, not full screen
        conv = at.session_state["conversation_id"]
        fp = at.session_state["_live_fp"]
        self.assertEqual(fp[0], "patient")
        self.assertEqual(fp[1], conv)
        from asknone_hospital.storage import Store                                # another session (staff) writes to this chat
        Store().append_message(conv, "system", "A colleague has joined this chat (test).")
        at.run()                                                                   # what the poller's rerun does
        self.assertNotEqual(at.session_state["_live_fp"], fp)
        self.assertTrue(any("A colleague has joined this chat (test)." in m.value for m in at.markdown))

    def test_a_visitor_on_the_landing_page_starts_no_poller(self):
        at = self.run_app()
        at.button(key="pick_visitor").click().run()
        self.assertFalse(at.exception)
        self.assertNotIn("_live_fp", at.session_state)

    def test_expanding_the_widget_goes_full_screen_in_the_same_conversation(self):
        at = self.run_app()
        self.pick(at, "PT-1006")
        at.button(key="widget_open_btn").click().run()
        self.assertEqual(len(at.chat_input), 1)
        at.chat_input[0].set_value("What is my insurance status?").run()
        self.assertFalse(at.exception)
        conv = at.session_state["conversation_id"]
        self.assertTrue(any("member ID" in m.value for m in at.markdown))          # the ID check comes first (ADR-018)
        at.chat_input[0].set_value("AN-1853-7294, 12 June 1965").run()
        at.button(key="widget_expand").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["view"], "app")
        self.assertEqual(at.session_state["conversation_id"], conv)
        self.assertTrue(any("nsurance" in m.value for m in at.chat_message[3].markdown))


    def embed(self, **params):
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        at.query_params.update(params)
        return at.run()

    def test_website_glass_panel_greets_a_new_visitor_with_a_service_journey(self):
        at = self.embed(widget="glass")
        self.assertFalse(at.exception)
        md = " ".join(m.value for m in at.markdown)
        self.assertIn("Hey there!<div class='sub'>Welcome to AskNone Hospital. How can I help you today?", md)
        self.assertIn("Service Journey", md)
        self.assertNotIn("Aditi", md)
        at.chat_input(key="visitor_input").set_value("I want to book an appointment").run()
        self.assertFalse(at.exception)
        self.assertIn("front desk", at.session_state["visitor_chat"][-1]["content"])
        journey = next(m.value for m in at.markdown if "an-jp-h'>Service Journey" in m.value)
        self.assertIn("Book Appointment", journey)                    # the journey follows the visitor's chat ...
        self.assertNotIn("Patient Record Lookup", journey)             # ... without claiming record lookups a visitor never gets

    def test_a_patient_id_in_the_url_is_ignored(self):
        """Upstream forbids a patient id in the URL: ?patient= must not open a record, the widget stays a visitor."""
        at = self.embed(widget="glass", patient="PT-1001")
        self.assertFalse(at.exception)
        md = " ".join(m.value for m in at.markdown)
        self.assertNotIn("Aditi", md)
        self.assertIn("Hey there!", md)
        self.assertNotIn("auth_token", at.session_state)


    def embed(self, **params):
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        at.query_params.update(params)
        return at.run()

    def test_website_glass_panel_greets_a_new_visitor_with_a_service_journey(self):
        at = self.embed(widget="glass")
        self.assertFalse(at.exception)
        md = " ".join(m.value for m in at.markdown)
        self.assertIn("Hey there!<div class='sub'>Welcome to AskNone Hospital. How can I help you today?", md)
        self.assertIn("Service Journey", md)
        self.assertNotIn("Aditi", md)
        at.chat_input(key="visitor_input").set_value("I want to book an appointment").run()
        self.assertFalse(at.exception)
        self.assertIn("front desk", at.session_state["visitor_chat"][-1]["content"])
        journey = next(m.value for m in at.markdown if "an-jp-h'>Service Journey" in m.value)
        self.assertIn("Book Appointment", journey)                    # the journey follows the visitor's chat ...
        self.assertNotIn("Patient Record Lookup", journey)             # ... without claiming record lookups a visitor never gets

    def test_glass_panel_with_a_patient_still_signs_in(self):
        at = self.embed(widget="glass", patient="PT-1001")
        self.assertFalse(at.exception)
        self.assertTrue(any("Hey! Aditi" in m.value for m in at.markdown))


class LandingPageAssets(unittest.TestCase):
    def test_video_hero_loops_muted_with_both_formats_and_the_files_exist(self):
        from ui import landing
        top, rest = landing._lp_html("Arjun")
        for needle in ("<video", "autoplay", "muted", "loop", "playsinline", "asknone-hero.webm", "asknone-hero.mp4"):
            self.assertIn(needle, top)
        for f in ("asknone-hero.webm", "asknone-hero.mp4"):
            self.assertTrue((ROOT / "static" / f).exists(), f)
        self.assertIn("enableStaticServing = true", (ROOT / ".streamlit" / "config.toml").read_text())

    def test_page_uses_poppins_and_has_the_brand_sections(self):
        from ui import landing
        top, rest = landing._lp_html()
        self.assertIn("Poppins", landing.CSS)
        for needle in ("Trusted by care teams at", "What care teams see with AskNone", "How AskNone works", "What hospitals say", "Safe by design"):
            self.assertIn(needle, top + rest)
        self.assertIn("fictional", top + rest)                       # mock customers and quotes are labelled as such

    def test_chat_card_and_window_stay_above_the_video(self):
        from ui import landing
        css = landing.CSS
        self.assertRegex(css, r"\.an-lp-hero \{[^}]*z-index:0")      # the video lives in its own stacking context
        self.assertRegex(css, r"\.st-key-model-widget-collapsed \{[^}]*z-index:50")
        self.assertRegex(css, r"\.st-key-model-widget \{[^}]*z-index:1000")

    def test_video_is_never_hidden_or_paused_for_reduced_motion(self):
        from ui import landing
        self.assertNotIn("prefers-reduced-motion", landing.CSS)       # the hero video plays whatever the OS motion setting
        self.assertNotRegex(landing.CSS, r"\.an-lp-video \{[^}]*(display:\s*none|visibility:\s*hidden)")
        self.assertIn("asknone-hero-poster.jpg", landing.CSS)          # poster still frame if a browser refuses to play

    def test_videos_are_served_with_video_mime_types(self):
        from streamlit.web.server import app_static_file_handler as h
        from ui import landing
        landing.serve_video_with_real_mime_types()
        for ext in (".mp4", ".webm"):
            self.assertIn(ext, h.SAFE_APP_STATIC_FILE_EXTENSIONS)     # otherwise Streamlit sends text/plain + nosniff

    def test_a_single_persistent_controller_keeps_the_video_playing(self):
        from ui import landing
        js = landing.VIDEO_CONTROLLER
        self.assertIn("w.__anHeroVideo) return", js)                  # installed once into the parent page, survives reruns
        for needle in ("v.muted = true", "playsInline", "'pause'", "'ended'", "visibilitychange", "MutationObserver", "S.t"):
            self.assertIn(needle, js)
        self.assertIn("window.parent", landing.VIDEO_NUDGE)


class WidgetLines(Base):
    pid = "PT-1006"

    def test_no_suggestions_and_the_record_status_is_shown(self):
        lines = landing.widget_lines(self.store, self.store.get_patient(self.pid))
        self.assertIn(landing.preview_line(self.store, self.store.get_patient(self.pid)), lines)
        self.assertFalse(any(l.startswith("Try") for l in lines))

    def test_picks_up_where_the_last_conversation_stopped(self):
        self.send("I'd like to book an appointment")
        self.conv = self.store.create_conversation(self.pid)      # a new visit
        lines = landing.widget_lines(self.store, self.store.get_patient(self.pid))
        self.assertTrue(any("Last time we were on your appointment booking" in l for l in lines))

    def test_visitor_line_and_markup_is_escaped(self):
        self.assertEqual(landing.widget_lines(self.store, None), landing.VISITOR_LINES)
        self.assertNotIn("<script", landing.tips_html(["<script>x</script>"]))
