"""DemoPal's model: a small local HTTP server the company landing page's DemoPal widget calls when a visitor types a question.

    .venv/bin/python demopal_server.py            # listens on http://127.0.0.1:8765

POST /ask  {"question": str, "history": [{"question": str, "reply": str}, ...]}  ->  {"reply": str, "handoff": bool}
GET  /health  ->  {"ok": true}   (the page shows DemoPal's text box only when this answers)

Same model setup and safety screen as the hospital agent (asknone_hospital/visitor.py): Claude answers only from the website's facts,
the reply is screened, and anything doubtful becomes a hand-off to a person instead of a guess. Credentials come from the Anthropic SDK
(`ant auth login` or ANTHROPIC_API_KEY); without them every question gets the hand-off reply, so the widget still works.
"""
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from asknone_hospital import nlu
from asknone_hospital.visitor import _tidy, reply_is_safe

PORT = int(os.environ.get("DEMOPAL_PORT", "8765"))
MAX_BODY = 16_000
MAX_Q = 300                     # the widget's input has maxlength=300
HANDOFF_REPLY = "A person from our team can answer that on a live demo call."

# The facts and rules the page's own DemoPal script gives the model, with a tighter length: the widget centres the latest
# message, so a long reply is cut off at the top.
SYSTEM = (
    "You are DemoPal, the human-in-the-loop product demo agent on the asknone website. "
    "Facts from the site: asknone helps businesses build better, more human customer experiences in every conversation, on every channel, "
    "at every hour. It personalises experiences using each customer’s history and intent, lets teams build and refine experiences with "
    "or without engineering support, and keeps one consistent voice across chat, SMS, WhatsApp, email and phone. It remembers context "
    "between conversations and is grounded in the business’s systems of record. Every experience is observable: visibility into "
    "decisions, monitors, experiments, insights, memory and a data platform; teams review and approve before anything ships. Pricing is "
    "outcome-based: Starter is $0 setup for piloting one experience on chat and email; Growth and Enterprise are custom. Industries: "
    "financial services, healthcare, telecom, retail. "
    "About you: you join a live video call, share your screen, log in to the real asknone product and walk prospects through it at any "
    "hour, and you can bring a person from the asknone team into the same call. Companies can run DemoPal to demo their own products. "
    "Rules: answer in 2 or 3 short, friendly sentences, under 40 words in total, using only these facts. Never invent prices, customers, numbers, integrations, "
    "timelines or certification details. Set handoff to true for exact quotes, contracts, security or compliance specifics, custom "
    "integrations, anything not covered, or when the visitor asks for a person, and say a team member can answer it on a live demo call. "
    'Reply with JSON only: {"reply": "...", "handoff": true or false}'
)


def _ask_model(question: str, history: list) -> str:
    import anthropic  # optional dependency, see requirements-llm.txt
    client = anthropic.Anthropic(timeout=15.0, max_retries=0)
    msgs = []
    for h in history:
        msgs += [{"role": "user", "content": h["question"]}, {"role": "assistant", "content": h["reply"]}]
    msgs.append({"role": "user", "content": question})
    resp = client.messages.create(model=os.environ.get("ASKNONE_LLM_MODEL", "claude-sonnet-5-5"), max_tokens=300,
                                  output_config={"effort": "low"},
                                  system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}], messages=msgs)
    return "".join(getattr(b, "text", "") for b in resp.content).strip()


def _clean_history(raw) -> list:
    out = []
    for h in (raw if isinstance(raw, list) else [])[-4:]:
        if isinstance(h, dict) and isinstance(h.get("question"), str) and isinstance(h.get("reply"), str):
            out.append({"question": h["question"][:MAX_Q], "reply": h["reply"][:1000]})
    return out


def answer(question: str, history: list = ()) -> dict:
    """{"reply", "handoff"}. Never raises: any doubt becomes a hand-off to a person."""
    question = (question or "").strip()[:MAX_Q]
    if not question or nlu.is_injection(question):
        return {"reply": "I can help with questions about asknone and DemoPal. What would you like to know?", "handoff": False}
    try:
        raw = _ask_model(question, list(history))
        data = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
        reply = _tidy(str(data.get("reply", "")), question)
        handoff = data.get("handoff") is True
    except Exception:
        return {"reply": HANDOFF_REPLY, "handoff": True}
    if not reply_is_safe(reply):
        return {"reply": HANDOFF_REPLY, "handoff": True}
    return {"reply": reply, "handoff": handoff}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: dict = None):
        data = json.dumps(body).encode() if body is not None else b""
        self.send_response(code)
        self.send_header("Access-Control-Allow-Origin", "*")          # the page is opened as a file (origin "null") or from any host
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        if body is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self._send(204)

    def do_GET(self):
        self._send(200, {"ok": True}) if self.path == "/health" else self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/ask":
            return self._send(404, {"error": "not found"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 < n <= MAX_BODY:
                raise ValueError("size")
            body = json.loads(self.rfile.read(n))
            q = body.get("question")
            if not isinstance(q, str):
                raise ValueError("question")
        except Exception:
            return self._send(400, {"error": "send JSON: {\"question\": \"...\", \"history\": [...]}"})
        self._send(200, answer(q, _clean_history(body.get("history"))))

    def log_message(self, fmt, *args):      # no question text in the log
        pass


if __name__ == "__main__":
    print(f"DemoPal model listening on http://127.0.0.1:{PORT}  (Ctrl+C to stop)")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
