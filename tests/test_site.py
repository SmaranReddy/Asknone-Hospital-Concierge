"""The hosted demo's front page chat (ui/site.py): what is drawn, and that nothing typed becomes markup."""
import unittest
from datetime import datetime, timezone

from ui import site


def msg(sender, body, at=None):
    return {"sender": sender, "body": body, "created_at": (at or datetime(2026, 12, 15, tzinfo=timezone.utc)).isoformat()}


class Log(unittest.TestCase):
    def test_typed_text_is_never_markup(self):
        out = site.log_html([msg("patient", "<img src=x onerror=alert(1)> **<b>**")], True)
        self.assertNotIn("<img", out)
        self.assertIn("<b>&lt;b&gt;</b>", out)

    def test_bold_and_lists(self):
        self.assertIn("• Dr. A, <b>Wed</b><br>• Dr. B", site.log_html([msg("assistant", "- Dr. A, **Wed**\n- Dr. B")]))

    def test_a_notice_never_covers_an_urgent_instruction(self):
        out = site.log_html([msg("assistant", "old"), msg("patient", "chest pain"), msg("assistant", "Call emergency now"), msg("system", "Dr. X joined")])
        self.assertIn("Call emergency now", out)
        self.assertIn("Dr. X joined", out)
        self.assertNotIn("old", out)

    def test_an_unanswered_message_stays_in_view(self):
        self.assertIn("hello", site.log_html([msg("assistant", "old"), msg("patient", "hello")]))


if __name__ == "__main__":
    unittest.main()
