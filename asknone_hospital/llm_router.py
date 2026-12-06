"""Optional Claude fallback for messages the rule-based classifier cannot place.

Safety design (same stance as memory.llm_extract):
- Off unless ASKNONE_USE_LLM=1 and ANTHROPIC_API_KEY are set. Any error or invalid output means "no opinion".
- Only the message text is sent (no name, id or record data).
- Claude may only CHOOSE a label from the fixed intent list. It never writes a reply: every reply is still a
  deterministic template, and every downstream gate (identity check, privacy check, human-owns-conversation)
  still applies. A wrong label can only send the patient to the wrong template or to a human, never invent facts.
- It is never consulted for danger signs: those are decided by rules alone before this runs.
"""
import json
import os
from typing import Iterable, Optional

from .memory import llm_enabled

PROMPT = ("You route messages from a hospital patient or family member to ONE category. Reply with a JSON object "
          '{{"intent": "<category>"}} and nothing else. Categories: {intents}. If the message does not clearly fit '
          'one, or is a medical question, use "clinical_question". If unsure, use "general_coordination". '
          "Do not answer the message.\n\nMessage:\n{text}")


def classify_fallback(text: str, allowed: Iterable[str]) -> Optional[str]:
    """Return an intent from `allowed`, or None when disabled, unavailable or invalid."""
    if not llm_enabled():
        return None
    allowed = sorted(set(allowed))
    try:
        import anthropic  # optional dependency, see requirements-llm.txt
        client = anthropic.Anthropic(timeout=10.0, max_retries=0)
        msg = client.messages.create(
            model=os.environ.get("ASKNONE_LLM_MODEL", "claude-sonnet-5-5"), max_tokens=60,
            messages=[{"role": "user", "content": PROMPT.format(intents=", ".join(allowed), text=text[:1000])}])
        raw = "".join(getattr(b, "text", "") for b in msg.content)
        label = json.loads(raw[raw.index("{"): raw.rindex("}") + 1]).get("intent")
    except Exception:
        return None
    return label if label in allowed and label != "general_coordination" else None
