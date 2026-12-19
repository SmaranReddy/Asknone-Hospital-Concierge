"""LIVE check of the Claude integration: one real request per call site, SYNTHETIC text only. Costs a few cents at most.

Usage (from the repo root, with credentials: ANTHROPIC_API_KEY or `ant auth login`):
    .venv\\Scripts\\python scripts\\llm_smoke.py            (Windows)
    .venv/bin/python scripts/llm_smoke.py                  (macOS/Linux)

Prints PASS/FAIL per call site plus the model and token usage, and exits non-zero if any site failed.
Nothing here touches a database or any patient record.
"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from asknone_hospital import config  # noqa: E402

config.load()
os.environ["ASKNONE_USE_LLM"] = "1"

from asknone_hospital import insights_ask, llm_client, llm_router, llm_writer, memory, visitor  # noqa: E402

_usage = []
_orig = llm_client.make_client


def _recording_client(timeout):
    client = _orig(timeout)
    create = client.messages.create

    def wrapped(**kw):
        resp = create(**kw)
        u = resp.usage
        _usage.append(f"{resp.model} in={u.input_tokens} out={u.output_tokens} cache_read={getattr(u, 'cache_read_input_tokens', 0)}")
        return resp
    client.messages.create = wrapped
    return client


llm_client.make_client = _recording_client

HIST = [{"sender": "patient", "body": "Is there parking at the hospital?"},
        {"sender": "assistant", "body": "Yes, there is basement parking for visitors."}]

SYNTH_BUNDLE = {"hospital": "Synthetic test hospital", "reporting_period": {"start": "2026-12-01", "end": "2026-12-14", "timezone": "IST"},
                "filters": {}, "metrics": {"sla": {"breached": 12, "eligible_requests": 40, "breach_rate": "30%", "not_yet_due": 3,
                                                    "by_team": [{"team": "Billing", "breached": 7, "eligible": 20}]}},
                "definitions": {"sla": insights_ask.TOPICS["sla"]}}

CHECKS = [
    ("classify_fallback", lambda: llm_router.classify_fallback("I want to know what my insurance company said about the approval",
                                                               ["insurance", "cost", "appointment", "clinical_question", "general_coordination"]),
     lambda r: r == "insurance"),
    ("pick_option", lambda: llm_router.pick_option("the tuesday one works for me", ["Mon 14 Dec, 9:00 AM", "Tue 15 Dec, 10:30 AM"]),
     lambda r: r == 2),
    ("pick_topic", lambda: llm_router.pick_topic("where can I leave my car", {"parking": "Parking and vehicles", "food": "Canteen"}),
     lambda r: r == "parking"),
    ("standalone", lambda: llm_router.standalone("how much is it?", HIST), lambda r: bool(r) and "park" in r.lower()),
    ("llm_extract", lambda: memory.llm_extract("We are travelling from Pune and my insurance is Star Health (synthetic test)."),
     lambda r: isinstance(r, dict) and bool(r)),
    ("writer.rewrite", lambda: llm_writer.rewrite("Recorded running bill: Rs 1,200 (demo). The billing desk can explain each item.",
                                                  "how much do I owe so far?", HIST, "English"), lambda r: bool(r) and "1,200" in r),
    ("visitor.answer", lambda: visitor.answer("Hello, which floor is the OPD on?")["source"], lambda r: r == "model"),
    # Insights (ADR-017): aggregates only, a fabricated bundle; the answer must pass the grounding check ("used")
    ("insights.pick", lambda: insights_ask.llm_pick("Give me an overview of how late we were this fortnight"),
     lambda r: bool(r) and set(r) <= set(insights_ask.TOPICS)),
    ("insights.answer", lambda: insights_ask._llm_answer("How many requests breached their SLA?", SYNTH_BUNDLE)[1], lambda r: r == "used"),
]


def main() -> int:
    print(f"Models: main={llm_client.main_model()} fast={llm_client.fast_model()}")
    failed = 0
    for name, run, ok in CHECKS:
        start, before = time.time(), len(_usage)
        try:
            result = run()
            good = ok(result)
        except Exception as exc:          # the app never raises here; this only guards the script itself
            result, good = f"{type(exc).__name__}", False
        used = "; ".join(_usage[before:]) or "no response"
        print(f"{'PASS' if good else 'FAIL'}  {name:<18} {time.time() - start:5.1f}s  result={result!r:.80}  [{used}]")
        failed += not good
    st = llm_client.status()
    print(f"\nCalls ok={st['ok']} failed={st['failed']} rejected={st['rejected']}  last_error={st['last_error']}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
