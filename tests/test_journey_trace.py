"""Service Journey trace: journeys come only from answered turns, and each can point back to the patient message that started it."""
from asknone_hospital.journey_trace import build_trace
from ui.journey_panel import journey_html
from tests.helpers import Base


class Trace(Base):
    def test_empty_conversation_is_just_welcome_pointing_to_top(self):
        t = build_trace(self.store, self.conv)
        self.assertEqual([j["title"] for j in t], ["Welcome"])
        self.assertIsNone(t[0]["msg_id"])
        self.assertIn("data-mid='top'", journey_html(t))

    def test_journey_points_at_a_patient_message_of_this_conversation(self):
        self.send("I want to book an appointment")
        t = build_trace(self.store, self.conv)
        book = next(j for j in t if j["title"] == "Book Appointment")
        mine = {m["id"] for m in self.store.list_messages(self.conv) if m["sender"] == "patient"}
        self.assertIn(book["msg_id"], mine)
        self.assertIn(f"data-mid='{book['msg_id']}'", journey_html(t))

    def test_steps_are_only_what_happened(self):
        self.send("I want to book an appointment")
        labels = [s["label"] for j in build_trace(self.store, self.conv) for s in j["steps"]]
        self.assertIn("Doctor Schedule Lookup", labels)
        self.assertNotIn("Book Slot", labels)      # nothing was booked yet
