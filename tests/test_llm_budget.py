"""Spending guards on the single model call site (llm_client): a daily cap that survives a restart, a per-minute cap, and a blocked
call behaving like a failed one. A stub replaces the SDK client: no network, no key."""
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from asknone_hospital import llm_client


class Stub:
    calls = 0

    def __init__(self, timeout):
        pass

    @property
    def messages(self):
        return self

    def create(self, **params):
        Stub.calls += 1
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="ok")])


class Budget(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file = os.path.join(self.tmp.name, "budget.json")
        Stub.calls = 0
        llm_client.reset_status()
        llm_client._day.update(day=None, calls=0)
        env = mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "1", "ASKNONE_LLM_BUDGET_FILE": self.file}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        for k in ("ASKNONE_LLM_DAILY_CALLS", "ASKNONE_LLM_MAX_PER_MINUTE"):
            os.environ.pop(k, None)
        patch = mock.patch.object(llm_client, "make_client", Stub)
        patch.start()
        self.addCleanup(patch.stop)

    def test_no_limit_by_default(self):
        for _ in range(5):
            self.assertIsNotNone(llm_client.call("t", 1.0))
        self.assertEqual(Stub.calls, 5)

    def test_daily_cap_blocks_and_counts(self):
        os.environ["ASKNONE_LLM_DAILY_CALLS"] = "2"
        results = [llm_client.call("t", 1.0) for _ in range(4)]
        self.assertEqual([r is not None for r in results], [True, True, False, False])
        self.assertEqual(Stub.calls, 2)
        self.assertEqual(llm_client.status()["blocked"], 2)

    def test_daily_cap_survives_a_restart(self):
        os.environ["ASKNONE_LLM_DAILY_CALLS"] = "2"
        llm_client.call("t", 1.0)
        llm_client.call("t", 1.0)
        llm_client._day.update(day=None, calls=0)                 # a new process: memory is empty, the file is not
        self.assertIsNone(llm_client.call("t", 1.0))
        self.assertEqual(json.load(open(self.file))["calls"], 2)

    def test_a_new_day_starts_again(self):
        os.environ["ASKNONE_LLM_DAILY_CALLS"] = "1"
        self.assertIsNotNone(llm_client.call("t", 1.0))
        self.assertIsNone(llm_client.call("t", 1.0))
        with mock.patch.object(llm_client, "_today", return_value="2999-01-01"):
            self.assertIsNotNone(llm_client.call("t", 1.0))

    def test_per_minute_cap(self):
        os.environ["ASKNONE_LLM_MAX_PER_MINUTE"] = "3"
        results = [llm_client.call("t", 1.0) is not None for _ in range(5)]
        self.assertEqual(results, [True, True, True, False, False])
        with mock.patch.object(llm_client.time, "monotonic", return_value=llm_client.time.monotonic() + 61):
            self.assertIsNotNone(llm_client.call("t", 1.0))

    def test_a_blocked_call_leaves_the_caller_on_its_template(self):
        """visitor.answer falls back to its deterministic reply when the cap is reached."""
        from asknone_hospital import visitor
        os.environ["ASKNONE_LLM_DAILY_CALLS"] = "1"
        os.environ["ASKNONE_LLM_BUDGET_FILE"] = ""
        llm_client._day.update(day=llm_client._today(), calls=1)
        with mock.patch.dict(os.environ, {"ASKNONE_DEMO": "1", "ANTHROPIC_API_KEY": "x"}):
            r = visitor.answer("what are the visiting hours?", [])
        self.assertEqual(r["source"], "fallback")
        self.assertIn("11", r["reply"])


if __name__ == "__main__":
    unittest.main()
