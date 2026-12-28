"""Tone guard for the English reply templates (see prompts/humanized_tone.md, "Reply style guide for templates").

Checks meaning-neutral properties only, so wording can change freely: no internal/system words, no exclamation marks or
emoji, short sentences, and a real appointment offer that names the doctor once and shows at most two other times.
"""
import re
import string
import unittest
from datetime import datetime, timezone

from asknone_hospital.replies import T, say, sub
from tests.helpers import Base

# Plausible values for every placeholder used by the templates.
DUMMY = {
    "date": "14 March 2022", "problem": "a sinus problem", "medicines": "a nasal spray for 8 weeks",
    'alert': "I've alerted our team. ",
    "price": "₹600", "first": "₹800", "fu": "₹500", "lo": "₹900", "hi": "₹2,000", "lines": "**ECG:** ₹600",
    "name": "Asha", "team": "billing team", "note": "Your scan is booked for today.", "ack": "", "emergency": "",
    "status": "Cashless pre-approval pending", "detail": "The insurer asked for one more letter.", "detail_part": "",
    "next_update": "today, 5:00 PM", "docs_part": "", "docs": "nothing missing", "kind": "employer-provided", "extra": "",
    "estimate": "₹45,000", "bill": "₹58,000", "deposit": "", "inc": "", "exc": "", "insurance": "", "boundary": "",
    "amount": "₹10,000", "items": "photo ID, previous reports", "appt": "Checked in", "queue": "About 20 minutes",
    "whose": "your", "missing": "date of birth", "minutes": "75", "when": "Thu 10 Dec, 9:00 AM", "by": "Dr. Rao", "body": "Stable and comfortable today.",
    "stage": "Discharge", "summary": "waiting for the doctor's approval", "claim": "Final claim not yet submitted.",
    "lines": "- Day 3 · due 10 Dec · pending", "day": "3", "dept": "Billing", "doctor": "Dr. Farah Khan",
    "specialty": "Gastroenterology", "why": "", "alts": "", "captured": "", "missing": "", "v": "Cardiology",
    "ctx": "", "directions": "The main entrance is on Level 1.", "stay": "", "prep": "", "text": "Level 1, main block.",
    "topic": "booking request", "info": "", "what": "food or diet", "n": "2", "s": "s", "state": "with the billing team",
    "group": "", "new": "Thursday", "old": "Monday", "field": "date", "ref": "H-1", "ref_part": "", "owner": "", "due": "",
    "days": " (Mon, Tue)", "patient": "Raymon", "medicine": "Atorvastatin 20 mg", "instructions": "1 tablet at night after dinner.", "tail": "This is what your doctor recorded.",
}

BANNED = [
    (re.compile(r"date phrase", re.I), "debug text"), (re.compile(r"\bfield\b", re.I), "debug text"),
    (re.compile(r"\bUpdated \w+ from\b"), "debug text"), (re.compile(r"escalat", re.I), "system word"),
    (re.compile(r"workflow", re.I), "system word"), (re.compile(r"\bSLA\b"), "system word"),
    (re.compile(r"\bqueue\b", re.I), "system word"), (re.compile(r"coordination", re.I), "system word"),
    (re.compile(r"\bassigned\b", re.I), "system word"), (re.compile(r"hand-?off", re.I), "system word"),
    (re.compile(r"\bstage\b", re.I), "system word"), (re.compile(r"record shows", re.I), "system word"),
    (re.compile(r"financial counsellor", re.I), "use 'billing team'"), (re.compile(r"\bNone\b"), "leaked None"),
    (re.compile(r"[{}]"), "leftover placeholder"),
]
EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF️]")
MAX_WORDS, MAX_AVG = 20, 12      # style guide aims for <= ~18 words; a little slack for long names


def english_templates():
    """(key, raw English template) for every entry, including nested ones such as what/prep_status."""
    for key, entry in T.items():
        if "en" in entry:
            yield key, entry["en"], lambda k=key: say("English", k, **DUMMY)
        else:
            for subkey, e in entry.items():
                yield f"{key}/{subkey}", e["en"], lambda k=key, s=subkey: sub("English", k, s)


def sentences(text):
    text = text.replace("**", "").replace("Dr. ", "Dr ")
    parts = re.split(r"(?<=[.?!:])\s+|\n+", text)
    return [p for p in (x.strip(" -") for x in parts) if re.search(r"\w", p)]


class TemplateTone(unittest.TestCase):
    def test_every_placeholder_has_a_dummy_value(self):
        for key, raw, _render in english_templates():
            for _lit, field, _spec, _conv in string.Formatter().parse(raw):
                if field:
                    self.assertIn(field, DUMMY, f"{key}: add a dummy value for {{{field}}}")

    def test_no_debug_or_system_words(self):
        for key, raw, render in english_templates():
            out = render()
            for pat, why in BANNED:
                if pat.pattern == r"[{}]":
                    self.assertNotRegex(out, pat, f"{key}: {why}")
                else:
                    self.assertNotRegex(re.sub(r"\{\w+\}", "", raw), pat, f"{key}: {why}")   # placeholder names don't count
                    self.assertNotRegex(out, pat, f"{key}: {why}")

    def test_no_exclamation_marks_or_emoji(self):
        for key, raw, render in english_templates():
            out = render()
            self.assertNotIn("!", out, key)
            self.assertIsNone(EMOJI.search(out), key)

    def test_sentences_are_short(self):
        all_lengths = []
        for key, raw, render in english_templates():
            lengths = [len(s.split()) for s in sentences(render())]
            all_lengths += lengths
            for s in sentences(render()):
                self.assertLessEqual(len(s.split()), MAX_WORDS, f"{key}: sentence too long: {s!r}")
        self.assertLessEqual(sum(all_lengths) / len(all_lengths), MAX_AVG)

    def test_at_most_one_question_per_template(self):
        for key, raw, render in english_templates():
            self.assertLessEqual(render().count("?"), 1, key)

    def test_internal_correction_line_is_not_customer_text(self):
        self.assertNotIn("from", T["corrected"]["en"])
        self.assertNotIn("{old}", T["corrected"]["en"])


class ReferenceCallTone(unittest.TestCase):
    """The voice of the three reference calls (22 Dec 2026): settled moments close kindly, safety and refusal replies never do."""
    CLOSE = re.compile(r"I hope|I'm here if|I'm (so )?glad|all set", re.I)

    def test_settled_moments_close_kindly(self):
        for key in ("appt_booked", "appt_cancelled", "appt_moved", "confirmed"):
            self.assertRegex(say("English", key, **DUMMY), self.CLOSE, key)

    def test_safety_and_refusal_replies_have_no_kind_close(self):
        for key in ("urgent", "deterioration", "symptom", "clinical", "consent", "injection", "privacy_cross", "privacy_verify"):
            self.assertIn(key, T)
            self.assertNotRegex(say("English", key, **DUMMY), self.CLOSE, key)

    def test_symptom_reply_does_not_assume_the_writer_is_the_patient(self):
        self.assertNotIn("you're not feeling well", say("English", "symptom", **DUMMY))


class AppointmentOfferTone(Base):
    """The real case from the screenshot: the patient changes the day to Thursday."""
    pid = "PT-1005"
    NOW = datetime(2026, 12, 7, 3, 30, tzinfo=timezone.utc)     # Mon 7 Dec, 9:00 AM hospital time

    def test_thursday_offer_names_the_doctor_once_and_shows_at_most_two_alternatives(self):
        self.send("I want a gastroenterology appointment on monday", now=self.NOW)
        r = self.send("I can come on thursday", now=self.NOW)
        self.assertEqual(r["status"], "APPOINTMENT_OFFERED")
        reply = r["reply"]
        ctx = self.store.get_context(self.conv)
        slot = self.store.get_slot(ctx["offered_slot"])
        doctor = slot["doctor"].replace(" (demo)", "")
        self.assertEqual(reply.count(doctor), 1, reply)
        times = re.findall(r"\d{1,2}:\d{2} [AP]M", reply)
        self.assertGreaterEqual(len(times), 1)
        self.assertLessEqual(len(times) - 1, 2, reply)
        self.assertNotRegex(reply, r"(?i)updated|date phrase|monday")       # no debug "Updated date phrase from monday" line
        self.assertIn("Thu", reply)
        self.assertEqual(datetime.fromisoformat(slot["start_at"]).strftime("%a"), "Thu")
        for when in re.findall(r"(\w{3} \d{2} \w{3}), \d{1,2}:\d{2} [AP]M", reply.split("Other times:")[-1])[:2]:
            day = datetime.strptime(when + " 2026", "%a %d %b %Y").date()
            self.assertGreaterEqual(day, datetime.fromisoformat(slot["start_at"]).date(), f"earlier day shown first: {reply}")
        for s in sentences(reply):
            self.assertLessEqual(len(s.split()), MAX_WORDS, s)


class AlternativeChoice(unittest.TestCase):
    """At most two other times; nothing earlier than the requested day unless that is all there is."""
    def slot(self, iso, doctor="Dr. A (demo)"):
        return {"id": iso, "start_at": iso, "doctor": doctor}

    def test_earlier_days_are_not_shown_when_later_ones_exist(self):
        from datetime import date
        from asknone_hospital import agent
        wed, fri, tue = self.slot("2026-12-09T16:30:00+05:30"), self.slot("2026-12-11T09:30:00+05:30"), self.slot("2026-12-08T16:30:00+05:30")
        pref = {"date": date(2026, 12, 10), "range": None}
        ordered = agent._alts_for([wed, fri, tue], pref)
        self.assertEqual(ordered, [fri, wed, tue])                          # all kept for "another time", later days first
        self.assertEqual(agent._shown_alts(ordered, pref), [fri])
        self.assertEqual(agent._shown_alts([wed, tue], pref), [wed, tue])   # nothing later: earlier ones are still offered
        self.assertEqual(agent._shown_alts([wed, fri, tue], {"date": None, "range": None}), [wed, fri])

    def test_doctor_is_named_only_when_different(self):
        from asknone_hospital import agent
        offered = self.slot("2026-12-10T09:00:00+05:30")
        text = agent._alts_text([self.slot("2026-12-10T09:30:00+05:30"), self.slot("2026-12-11T09:00:00+05:30", "Dr. B (demo)")], offered, "English")
        self.assertEqual(text, "Thu 10 Dec, 9:30 AM or Fri 11 Dec, 9:00 AM (Dr. B)")


if __name__ == "__main__":
    unittest.main()
