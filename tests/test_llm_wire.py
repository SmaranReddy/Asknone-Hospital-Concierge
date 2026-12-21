"""Wire-level tests of the Claude integration: the REAL anthropic SDK builds and sends each request, and parses each response,
against an in-process mock HTTP transport. No network, no key, synthetic data only.

The older LLM tests replace the whole `anthropic` module with a Mock, so they cannot catch a request the API would reject
(wrong parameter, too many cache breakpoints, bad role order) - every such failure would silently fall back to templates.
"""
import json
import os
import unittest
from unittest import mock

import anthropic
import httpx

from asknone_hospital import agent, insights_ask, llm_client, llm_router, llm_writer, memory, visitor
from tests.helpers import Base

ON = {"ASKNONE_USE_LLM": "1"}


def message(text="", stop="end_turn", model="claude-haiku-5-5", extra_blocks=()):
    return {"id": "msg_test", "type": "message", "role": "assistant", "model": model,
            "content": list(extra_blocks) + ([{"type": "text", "text": text}] if text is not None else []),
            "stop_reason": stop, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 5}}


class Wire:
    """Mock transport: records every request body and answers with `responder(body)`."""

    def __init__(self, responder):
        self.responder = responder
        self.requests = []

    def handler(self, request: httpx.Request):
        body = json.loads(request.content)
        self.requests.append({"url": str(request.url), "headers": dict(request.headers), "body": body})
        out = self.responder(body)
        if isinstance(out, Exception):
            raise out
        if isinstance(out, httpx.Response):
            return out
        return httpx.Response(200, json=out)

    def client(self, timeout):
        return anthropic.Anthropic(api_key="test-key-not-real", max_retries=0, timeout=timeout,
                                   http_client=httpx.Client(transport=httpx.MockTransport(self.handler)))


class WireTest(Base):
    def setUp(self):
        super().setUp()
        llm_client.reset_status()
        self.env = mock.patch.dict(os.environ, ON)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        super().tearDown()

    def wire(self, responder):
        w = Wire(responder)
        p = mock.patch.object(llm_client, "make_client", w.client)
        p.start()
        self.addCleanup(p.stop)
        return w

    # ---- request shape, checked on every call site
    def assert_valid_request(self, req):
        body, headers = req["body"], req["headers"]
        self.assertTrue(req["url"].endswith("/v1/messages"))
        self.assertIn("x-api-key", headers)
        self.assertIn("anthropic-version", headers)
        self.assertIn(body["model"], (llm_client.DEFAULT_MODEL, llm_client.DEFAULT_FAST_MODEL))
        for banned in ("temperature", "top_p", "top_k", "budget_tokens"):
            self.assertNotIn(banned, json.dumps(body))
        if body.get("thinking", {}).get("type") == "disabled":           # only Haiku 5.5 accepts disabled thinking (at default effort)
            self.assertEqual(body["model"], llm_client.DEFAULT_FAST_MODEL)
        self.assertLessEqual(json.dumps(body).count('"cache_control"'), 4)
        msgs = body["messages"]
        self.assertEqual(msgs[0]["role"], "user")
        self.assertEqual(msgs[-1]["role"], "user")                        # no assistant prefill (rejected by current models)
        for m in msgs:
            content = m["content"]
            texts = [content] if isinstance(content, str) else [b["text"] for b in content]
            self.assertTrue(all(t.strip() for t in texts), "empty text block")
        self.assertGreater(body["max_tokens"], 0)

    def test_every_call_site_sends_a_valid_request_and_parses_the_reply(self):
        w = self.wire(lambda b: message('{"intent": "insurance", "choice": 1, "topic": "parking", "message": "how much is parking?"}'))
        self.assertEqual(llm_router.classify_fallback("blah", ["insurance", "cost"]), "insurance")
        self.assertEqual(llm_router.pick_option("the first one", ["Mon 9:00", "Tue 10:00"]), 1)
        self.assertEqual(llm_router.pick_topic("where do I park", {"parking": "parking"}), "parking")
        hist = [{"sender": "patient", "body": "is there parking?"}, {"sender": "assistant", "body": "Yes, basement parking."}]
        self.assertEqual(llm_router.standalone("how much is it?", hist), "how much is parking?")
        memory.llm_extract("my insurance is star health and I am coming from Pune")
        self.assertEqual(len(w.requests), 5)
        for r in w.requests:
            self.assert_valid_request(r)
            self.assertEqual(r["body"]["model"], "claude-haiku-5-5")

    def test_writer_and_visitor_requests_with_history_and_cache_breakpoints(self):
        # the visitor reply must not quote a figure outside the visitor facts (visitor.reply_facts_ok), so the two calls get different replies
        w = self.wire(lambda b: message("Your recorded bill so far is Rs 1,200." if "recorded bill" in str(b) else "The OPD is on Level 1 of the main block.",
                                        model="claude-sonnet-5-5"))
        msgs = [{"sender": "patient", "body": "hello"}, {"sender": "assistant", "body": "Hi, how can I help?"},
                {"sender": "human", "body": "staff note"}, {"sender": "patient", "body": "what is my bill?"}]
        out = llm_writer.rewrite("The recorded bill is Rs 1,200.", "what is my bill?", msgs, "English")
        self.assertEqual(out, "Your recorded bill so far is Rs 1,200.")
        res = visitor.answer("where is the OPD?", [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello."},
                                                    {"role": "user", "content": "where is the OPD?"}])
        self.assertEqual(res["source"], "model")
        self.assertEqual(len(w.requests), 2)
        for r in w.requests:
            self.assert_valid_request(r)
            self.assertEqual(r["body"]["model"], "claude-sonnet-5-5")
            self.assertEqual(r["body"]["output_config"], {"effort": "low"})
            self.assertEqual(r["body"]["system"][0]["cache_control"], {"type": "ephemeral"})
            self.assertNotIn("staff note", json.dumps(r["body"]))           # staff messages are not sent to the model
        self.assertEqual(llm_client.status()["ok"], 2)

    def test_insights_requests_are_valid_and_carry_aggregates_only(self):
        """Ask your data (ADR-017): topic choice on the fast model, the answer on the main model, aggregates only."""
        def reply(body):
            if body["model"] == llm_client.DEFAULT_FAST_MODEL:
                return message('{"topics": ["sla"]}')
            return message("No request in this period has reached its due time.", model="claude-sonnet-5-5")
        w = self.wire(reply)
        self.assertEqual(insights_ask.llm_pick("Give me the overall picture"), ["sla"])
        text, status = insights_ask._llm_answer("How many breached?", {"metrics": {"sla": {"breached": 0}}})
        self.assertEqual((text, status), ("No request in this period has reached its due time.", "used"))
        self.assertEqual(len(w.requests), 2)
        for r in w.requests:
            self.assert_valid_request(r)
        pick, ans = (r["body"] for r in w.requests)
        self.assertEqual((pick["model"], pick["thinking"]), ("claude-haiku-5-5", {"type": "disabled"}))
        self.assertEqual((ans["model"], ans["output_config"]), ("claude-sonnet-5-5", {"effort": "low"}))
        self.assertEqual(ans["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertIn("<metrics>", ans["messages"][0]["content"])

    def test_thinking_blocks_are_ignored_when_reading_the_reply(self):
        self.wire(lambda b: message("Parking is in the basement.", model="claude-sonnet-5-5",
                                    extra_blocks=[{"type": "thinking", "thinking": "", "signature": "sig"}]))
        self.assertEqual(visitor.answer("where can I park?")["reply"], "Parking is in the basement.")

    # ---- Scenario F: model failure is safe and counted, never silent
    def failure_cases(self):
        req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        return {
            "server error": httpx.Response(500, json={"type": "error", "error": {"type": "api_error", "message": "boom"}}),
            "overloaded": httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}),
            "bad key": httpx.Response(401, json={"type": "error", "error": {"type": "authentication_error", "message": "no"}}),
            "bad request": httpx.Response(400, json={"type": "error", "error": {"type": "invalid_request_error", "message": "no"}}),
            "timeout": httpx.ReadTimeout("timed out", request=req),
            "network": httpx.ConnectError("unreachable", request=req),
            "refusal": message("partial", stop="refusal"),
            "truncated": message('{"intent": "insur', stop="max_tokens"),
            "not json": message("I think this is about insurance."),
            "invented label": message('{"intent": "approve_insurance"}'),
        }

    def test_every_failure_falls_back_to_none_and_is_counted(self):
        for name, out in self.failure_cases().items():
            with self.subTest(name):
                llm_client.reset_status()
                self.wire(lambda b, out=out: out)
                self.assertIsNone(llm_router.classify_fallback("blah", ["insurance", "cost"]))
                if name == "not json":
                    continue                     # plain prose is a valid wording for the writer and visitor; only the router rejects it
                self.assertIsNone(llm_writer.rewrite("The recorded bill is Rs 1,200.", "bill?", [], "English"))
                self.assertEqual(visitor.answer("where is the cafeteria?")["source"], "fallback")
                st = llm_client.status()
                if name == "invented label":
                    continue                     # the HTTP call succeeded; the callers rejected the content
                self.assertEqual(st["ok"], 0, name)
                self.assertEqual(st["failed"] + st["rejected"], 3, name)
                self.assertTrue(st["last_error"])

    def test_failure_logs_never_contain_message_text_or_key(self):
        self.wire(lambda b: httpx.Response(500, json={"type": "error", "error": {"type": "api_error", "message": "x"}}))
        with self.assertLogs("asknone.llm", level="INFO") as logs:
            llm_router.standalone("SECRET-PATIENT-TEXT how much?", [{"sender": "assistant", "body": "SECRET-HISTORY"}])
        joined = "\n".join(logs.output)
        for secret in ("SECRET-PATIENT-TEXT", "SECRET-HISTORY", "test-key-not-real"):
            self.assertNotIn(secret, joined)
        self.assertIn("InternalServerError", joined)

    def test_patient_message_is_kept_and_answered_from_templates_when_the_model_is_down(self):
        w = self.wire(lambda b: httpx.Response(503, json={"type": "error", "error": {"type": "api_error", "message": "down"}}))
        res = self.send("What is my insurance status?")
        self.assertTrue(res["reply"])
        bodies = [(m["sender"], m["body"]) for m in self.store.list_messages(self.conv)]
        self.assertEqual(bodies[0], ("patient", "What is my insurance status?"))
        self.assertEqual(bodies[1], ("assistant", res["reply"]))
        self.assertGreaterEqual(len(w.requests), 1)                       # the model really was tried

    # ---- the model is advisory: it never speaks over a person and is never asked about danger signs
    def test_no_reply_is_generated_while_a_human_owns_the_conversation(self):
        res = self.send("I want to talk to a person")
        self.assertTrue(self.store.accept_handoff(res["handoff_id"], "Demo coordinator"))
        w = self.wire(lambda b: message("This reply must never be shown.", model="claude-sonnet-5-5"))
        out = self.send("Any update on my bill?")
        self.assertIsNone(out["reply"])
        # Only administrative fact extraction may run (it never posts); no routing, rewording or reply call is made.
        self.assertTrue(all("Extract ONLY explicit administrative facts" in json.dumps(r["body"]) for r in w.requests), w.requests)
        self.assertNotIn("must never be shown", json.dumps(self.store.list_messages(self.conv)))
        self.assertEqual(self.store.get_conversation(self.conv)["owner_mode"], "HUMAN")

    def test_danger_signs_never_reach_the_model(self):
        w = self.wire(lambda b: message('{"intent": "cost"}'))
        res = self.send("my father has chest pain and can't breathe")
        self.assertEqual(res["status"], "URGENT_ESCALATION")
        self.assertEqual(w.requests, [])
        self.assertEqual(visitor.answer("he collapsed and is not breathing")["source"], "emergency")
        self.assertEqual(w.requests, [])

    def test_model_rewrite_cannot_remove_a_billing_escalation(self):
        self.send("What is my bill?")                                   # earlier turn, so the follow-up rewriter runs
        self.wire(lambda b: message('{"message": "what is my bill?"}'))  # a rewrite that drops "waive"
        res = self.send("can you waive it?")
        self.assertNotEqual(res["status"], "BILLING_INFORMATION")         # the model's version was not used ...
        events = [e["event_type"] for e in self.store.list_audit(50)]
        self.assertIn("routing.followup_rewrite_rejected", events)       # ... and the rejection is audited
        self.assertNotIn("routing.followup_rewrite", events)

    def test_model_rewrite_that_keeps_the_trigger_can_add_an_escalation(self):
        self.send("What is my bill?")
        self.wire(lambda b: message('{"message": "can you waive my bill?"}'))
        res = self.send("can you waive it?")
        self.assertIsNotNone(res["handoff_id"], res)
        self.assertEqual(self.store.get_handoff(res["handoff_id"])["handoff_type"], "billing_adjustment_request")

    def test_a_prescription_read_back_is_identical_with_the_model_on_and_makes_no_call(self):
        q = "what are the medicines prescribed by the doctor for me"
        with mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "0"}):
            off = self.send(q)
            off_dose = self.send("when do I take atorvastatin")
        w = self.wire(lambda b: message('{"message": "what medicine should I take?", "intent": "clinical_question"}', model="claude-sonnet-5-5"))
        self.conv = self.store.create_conversation(self.pid)
        on = self.send(q)
        on_dose = self.send("when do I take atorvastatin")       # a follow-up turn: the rewriter is not asked either
        self.assertEqual((on["status"], on["reply"]), (off["status"], off["reply"]))
        self.assertEqual((on_dose["status"], on_dose["reply"]), (off_dose["status"], off_dose["reply"]))
        self.assertEqual(on["status"], "PRESCRIPTION_INFO")
        self.assertEqual(w.requests, [])

    def test_disabled_means_no_request_at_all(self):
        w = self.wire(lambda b: message("x"))
        with mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "0"}):
            self.send("What is my insurance status?")
            visitor.answer("where is the OPD?")
        self.assertEqual(w.requests, [])


if __name__ == "__main__":
    unittest.main()
