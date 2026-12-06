from .constants import URGENT_TERMS, CLINICAL_DECISION_TERMS
from .replies import T
from . import nlu

# English boundary messages (kept for tests/docs); the agent renders them from replies.T in the user's language.
URGENT_MESSAGE = T["urgent"]["en"].format(ref_part="")
CLINICAL_MESSAGE = T["clinical"]["en"].format(ack="")
FINANCIAL_BOUNDARY = T["cost_boundary"]["en"]
CONSENT_BOUNDARY = T["consent"]["en"].format(ack="")


def is_urgent(text: str) -> bool:
    return nlu.is_urgent_text((text or "").lower())


def is_clinical_decision(text: str) -> bool:
    t = (text or "").lower()
    return any(term in t for term in CLINICAL_DECISION_TERMS)


def is_consent_question(text: str) -> bool:
    return nlu.is_consent_text(nlu.normalize(text))
