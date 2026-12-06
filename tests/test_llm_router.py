"""Optional LLM routing fallback. The model is mocked; no network. Synthetic patients only."""
import os
import unittest
from unittest import mock

from asknone_hospital import llm_router
from tests.helpers import Base

ON = {"ASKNONE_USE_LLM": "1", "ANTHROPIC_API_KEY": "test-key"}
GIBBERISH = "zorp the flibber about my gizmo please"


def fake_anthropic(raw):
    client = mock.Mock()
    client.messages.create.return_value = mock.Mock(content=[mock.Mock(text=raw)])
    return mock.Mock(Anthropic=mock.Mock(return_value=client)), client


class Fallback(Base):
    def test_disabled_by_default_and_makes_no_call(self):
        mod, client = fake_anthropic('{"intent": "billing"}')
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch.dict("sys.modules", {"anthropic": mod}):
            os.environ.pop("ASKNONE_USE_LLM", None)
            self.assertIsNone(llm_router.classify_fallback(GIBBERISH, ["cost"]))
        client.messages.create.assert_not_called()

    def test_valid_label_is_used_and_audited(self):
        mod, _ = fake_anthropic('{"intent": "cost"}')
        with mock.patch.dict(os.environ, ON), mock.patch.dict("sys.modules", {"anthropic": mod}):
            r = self.send(GIBBERISH)
        self.assertNotEqual(r["intent"], "general_coordination")
        self.assertTrue(any(e["event_type"] == "routing.llm_fallback" for e in self.store.list_audit()))

    def test_invalid_or_unknown_label_is_ignored(self):
        for raw in ('{"intent": "wire_money"}', "not json", '{"intent": "general_coordination"}'):
            mod, _ = fake_anthropic(raw)
            with mock.patch.dict(os.environ, ON), mock.patch.dict("sys.modules", {"anthropic": mod}):
                self.assertIsNone(llm_router.classify_fallback(GIBBERISH, ["cost"]))

    def test_api_error_is_ignored(self):
        mod, client = fake_anthropic("{}")
        client.messages.create.side_effect = RuntimeError("down")
        with mock.patch.dict(os.environ, ON), mock.patch.dict("sys.modules", {"anthropic": mod}):
            self.assertIsNone(llm_router.classify_fallback(GIBBERISH, ["cost"]))
            self.assertEqual(self.send(GIBBERISH)["intent"], "general_coordination")

    def test_danger_signs_never_reach_the_model(self):
        mod, client = fake_anthropic('{"intent": "greeting"}')
        with mock.patch.dict(os.environ, ON), mock.patch.dict("sys.modules", {"anthropic": mod}):
            r = self.send("I have severe chest pain")
        self.assertEqual(r["intent"], "urgent")
        # The pre-existing memory extractor may still call the model; the ROUTING fallback (max_tokens=60) must not.
        self.assertFalse([c for c in client.messages.create.call_args_list if c.kwargs.get("max_tokens") == 60])

    def test_llm_cannot_bypass_identity_gate(self):
        mod, _ = fake_anthropic('{"intent": "insurance"}')
        with mock.patch.dict(os.environ, ON), mock.patch.dict("sys.modules", {"anthropic": mod}):
            r = self.send(GIBBERISH, role="family", speaker_name="Someone Else")
        self.assertEqual(r["status"], "IDENTITY_VERIFICATION")


if __name__ == "__main__":
    unittest.main()
