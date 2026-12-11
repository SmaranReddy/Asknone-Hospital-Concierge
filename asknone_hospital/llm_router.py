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

from .memory import FAST_MODEL, llm_enabled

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
            model=FAST_MODEL(), max_tokens=60, thinking={"type": "disabled"},
            messages=[{"role": "user", "content": PROMPT.format(intents=", ".join(allowed), text=text[:1000])}])
        raw = "".join(getattr(b, "text", "") for b in msg.content)
        label = json.loads(raw[raw.index("{"): raw.rindex("}") + 1]).get("intent")
    except Exception:
        return None
    return label if label in allowed and label != "general_coordination" else None


PICK_PROMPT = ("A patient was offered these appointment slots:\n{options}\nThey replied: \"{text}\"\n"
               'Reply with a JSON object {{"choice": n}} where n is the number of the one slot they are clearly accepting, or 0 if they are '
               "declining, asking a question, asking for something else, or it is not clear. Do not answer the message.")


def pick_option(text: str, options: list) -> Optional[int]:
    """1-based number of the offered option the patient accepts, or None (disabled, unclear, unavailable or out of range)."""
    if not llm_enabled() or not options:
        return None
    try:
        import anthropic  # optional dependency, see requirements-llm.txt
        client = anthropic.Anthropic(timeout=10.0, max_retries=0)
        msg = client.messages.create(
            model=FAST_MODEL(), max_tokens=40, thinking={"type": "disabled"},
            messages=[{"role": "user", "content": PICK_PROMPT.format(options="\n".join(f"{i}. {o}" for i, o in enumerate(options, 1)), text=text[:300])}])
        raw = "".join(getattr(b, "text", "") for b in msg.content)
        n = json.loads(raw[raw.index("{"): raw.rindex("}") + 1]).get("choice")
    except Exception:
        return None
    return n if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= len(options) else None


TOPIC_PROMPT = ("A patient or relative sent this message to a hospital assistant: \"{text}\"\nTopics:\n{topics}\n"
                'Reply with a JSON object {{"topic": "<name>"}} naming the one topic the message clearly asks about, or {{"topic": null}} if none fits, '
                "it asks about a different patient's records, or it is not about the hospital. Do not answer the message.")


def pick_topic(text: str, topics: dict) -> Optional[str]:
    """One key of `topics` that the message is about, or None (disabled, unsure, unavailable or not in the list)."""
    if not llm_enabled():
        return None
    try:
        import anthropic  # optional dependency, see requirements-llm.txt
        client = anthropic.Anthropic(timeout=10.0, max_retries=0)
        msg = client.messages.create(
            model=FAST_MODEL(), max_tokens=40, thinking={"type": "disabled"},
            messages=[{"role": "user", "content": TOPIC_PROMPT.format(text=text[:500], topics="\n".join(f"- {k}: {v}" for k, v in topics.items()))}])
        raw = "".join(getattr(b, "text", "") for b in msg.content)
        topic = json.loads(raw[raw.index("{"): raw.rindex("}") + 1]).get("topic")
    except Exception:
        return None
    return topic if topic in topics else None


STANDALONE_PROMPT = ("Chat between a hospital patient and the hospital's assistant:\n{history}\n\nThe patient's next message: \"{text}\"\n\n"
                     "Rewrite that next message so it makes sense on its own, filling in only what it refers to from the chat (which department, "
                     "doctor, test, place or topic). Example: after talking about parking, \"how much is it?\" becomes \"how much is parking?\". "
                     "Always say what they want to know, carried over from the chat: after a price question, \"and a thyroid test?\" becomes "
                     "\"how much is a thyroid test?\", and a question about returning later asks the price of a follow-up visit. "
                     "Keep the patient's language and meaning, keep any day or time they said, do not answer it and do not add a new request. "
                     "If it already makes sense on its own, or you are not sure what it refers to, return it unchanged. "
                     'Reply with only a JSON object {{"message": "..."}}.')


def standalone(text: str, history: list) -> Optional[str]:
    """A follow-up rewritten as a self-contained message, or None (disabled, unavailable, invalid or unchanged)."""
    if not llm_enabled():
        return None
    try:
        import anthropic  # optional dependency, see requirements-llm.txt
        client = anthropic.Anthropic(timeout=10.0, max_retries=0)
        lines = "\n".join(f"{'Patient' if m['sender'] == 'patient' else 'Assistant'}: {m['body'][:500]}" for m in history)
        msg = client.messages.create(model=FAST_MODEL(), max_tokens=150, thinking={"type": "disabled"},
                                     messages=[{"role": "user", "content": STANDALONE_PROMPT.format(history=lines, text=text[:500])}])
        raw = "".join(getattr(b, "text", "") for b in msg.content)
        new = json.loads(raw[raw.index("{"): raw.rindex("}") + 1]).get("message")
    except Exception:
        return None
    if not isinstance(new, str) or not new.strip() or len(new) > 300:
        return None
    return None if new.lower().strip(" ?.!") == text.lower().strip(" ?.!") else new.strip()
