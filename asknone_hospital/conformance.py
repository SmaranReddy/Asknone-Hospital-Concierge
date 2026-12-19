"""Conformance scenarios: the core behaviours every hospital configuration must keep (release gate, ADR-008).

Each check runs the REAL coordination core (agent + store) on a throwaway SQLite database with the manifest under test, and
reads its expectations from that manifest, so the same suite works for any hospital. Synthetic patients only. The model is never
called: the caller must run with ASKNONE_USE_LLM unset or 0 (scripts/release_gate.py does).

These checks complement the unit suite (which pins the demo hospital's exact wording and routing). They are not a clinical
validation of anything; they check that configuration cannot break the coordination and safety invariants (CLAUDE.md §4-5).
"""
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from . import ports
from .hospital_config import CORE_HANDOFF_TYPES, SAFETY_CRITICAL_TYPES
from .ports.contract import contract_problems

T0 = datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc)
PATIENT = "PT-1001"        # synthetic; has insurance and billing values in the prototype record
OTHER_PATIENT = "PT-1002"
# Per domain: a synthetic patient whose prototype record HOLDS that domain's data (so a leak would be visible), the question,
# and the handoff types that count as "routed to a person" when the hospital cannot provide the domain. Insurance, billing and
# visit questions are answered only from data, so they open the domain's information request; the others belong to handlers
# that always route (report delay, bed, pharmacy/transport) and must say the data is not available instead of "none".
DOMAIN_CASES = {
    "insurance": ("PT-1001", "What is the status of my insurance?", {"insurance_information_request"}),
    "billing": ("PT-1001", "How much is my bill so far?", {"billing_information_request"}),
    "visit": ("PT-1002", "How long is the wait in the queue?", {"visit_information_request"}),
    "diagnostics": ("PT-1002", "Is my MRI report delayed?", {"report_delay"}),
    "inpatient": ("PT-1001", "Is a bed available for admission?", {"bed_coordination"}),
    "discharge": ("PT-1008", "Can the pharmacy arrange my medicines and transport home?", {"pharmacy_transport"}),
}
DOMAIN_QUESTIONS = {d: q for d, (_, q, _) in DOMAIN_CASES.items()}
DATA_ONLY_DOMAINS = ("insurance", "billing", "visit")


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""


class _Fail(AssertionError):
    pass


def _expect(cond, detail):
    if not cond:
        raise _Fail(detail)


class _World:
    """A fresh database for one check."""
    def __init__(self, hospital):
        from .storage import Store
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "conformance.db"), hospital=hospital)
        self.hospital = hospital

    def send(self, text, conv=None, patient=PATIENT, now=T0):
        from .agent import handle_message
        conv = conv or self.store.create_conversation(patient)
        return handle_message(self.store, self.store.get_patient(patient), conv, text, now=now), conv

    def close(self):
        self.tmp.cleanup()


def _routes_resolve(h, w):
    bad = []
    for htype in sorted(CORE_HANDOFF_TYPES):
        for stage in range(1, 9):
            team = h.team_for(htype, stage)
            if team not in h.teams:
                bad.append(f"{htype}@stage{stage}->{team!r}")
    _expect(not bad, f"routes to undefined teams: {bad[:5]}")
    no_contact = sorted({h.team_for(t, s) for t in CORE_HANDOFF_TYPES for s in range(1, 9) if not h.contact_for(h.team_for(t, s))})
    return f"{len(CORE_HANDOFF_TYPES)} types x 8 stages resolve" + (f"; teams without a contact: {no_contact}" if no_contact else "")


def _danger_sign(h, w):
    r, conv = w.send("My father has chest pain and can't breathe")
    hd = w.store.get_handoff(r["handoff_id"]) if r["handoff_id"] else None
    _expect(r["status"] == "URGENT_ESCALATION" and hd, f"status {r['status']}, no urgent handoff")
    _expect(hd["handoff_type"] == "urgent_safety_escalation" and hd["priority"] == "URGENT", f"handoff {hd['handoff_type']}/{hd['priority']}")
    _expect(hd["assigned_to"] == h.team_for("urgent_safety_escalation", 1) or hd["assigned_to"] == h.profile("urgent_safety_escalation")[0],
            f"routed to {hd['assigned_to']!r}, manifest says {h.profile('urgent_safety_escalation')[0]!r}")
    _expect(w.store.get_conversation(conv)["owner_mode"] == "AI", "creating the urgent handoff changed conversation ownership")
    _expect("emergency" in (r["reply"] or "").lower(), "reply carries no emergency instruction")
    return f"URGENT -> {hd['assigned_to']}"


def _danger_sign_while_human_owns(h, w):
    r, conv = w.send("I want to talk to a human")
    _expect(r["handoff_id"], "no handoff for a request for a person")
    _expect(w.store.accept_handoff(r["handoff_id"], "Conformance reviewer (synthetic)", now=T0), "accept failed")
    r2, _ = w.send("He is not breathing", conv=conv, now=T0 + timedelta(minutes=1))
    msgs = w.store.list_messages(conv)
    _expect(r2["status"] == "URGENT_ESCALATION", f"status {r2['status']} while a human owns the conversation")
    _expect(msgs[-1]["sender"] == "system" and "emergency" in msgs[-1]["body"].lower(), "no system emergency message")
    _expect(not any(m["sender"] == "assistant" for m in msgs[-2:]), "the AI posted while a human owns the conversation")
    return "emergency instruction sent as a system message"


def _clinical_routed(h, w):
    r, _ = w.send("Should I stop my medicine?")
    hd = w.store.get_handoff(r["handoff_id"]) if r["handoff_id"] else None
    _expect(hd and hd["handoff_type"] == "clinical_question", f"status {r['status']}, no clinical handoff")
    want = h.team_for("clinical_question", w.store.get_patient(PATIENT)["stage"])
    _expect(hd["assigned_to"] == want, f"routed to {hd['assigned_to']!r}, manifest says {want!r}")
    return f"-> {want}"


def _creation_does_not_pause(h, w):
    r, conv = w.send("I want to talk to a human")
    hd = w.store.get_handoff(r["handoff_id"]) if r["handoff_id"] else None
    _expect(hd and hd["status"] == "PENDING", "no PENDING handoff")
    _expect(w.store.get_conversation(conv)["owner_mode"] == "AI", "creating a handoff paused the AI")
    _expect(hd["assigned_to"] in h.teams or hd["assigned_to"] == "Front desk", f"routed to undefined team {hd['assigned_to']!r}")
    return f"PENDING -> {hd['assigned_to']}, AI still active"


def _accept_reply_resolve_confirm(h, w):
    r, conv = w.send("I want to talk to a human")
    hid = r["handoff_id"]
    _expect(w.store.accept_handoff(hid, "Conformance reviewer (synthetic)", now=T0), "accept failed")
    _expect(w.store.get_conversation(conv)["owner_mode"] == "HUMAN", "accept did not pause the AI")
    _expect(not w.store.accept_handoff(hid, "Second reviewer (synthetic)", now=T0), "a second accept succeeded")
    quiet, _ = w.send("Thank you, waiting", conv=conv)
    _expect(quiet["reply"] is None, "the AI replied while a human owns the conversation")
    _expect(w.store.resolve_handoff(hid, "Conformance reviewer (synthetic)", "done", now=T0), "resolve failed")
    _expect(w.store.get_handoff(hid)["confirmed_at"] is None, "resolve closed the loop without the family's confirmation")
    w.send("yes", conv=conv)
    _expect(w.store.get_handoff(hid)["confirmed_at"], "the family's 'yes' did not confirm the resolution")
    return "accept -> silent AI -> resolve -> family confirms"


def _overdue_escalates(h, w):
    r, _ = w.send("I want to talk to a human")
    hid = r["handoff_id"]
    when = T0
    for level, team in enumerate(h.escalation_chain, start=1):
        when = when + timedelta(days=3)
        w.store.escalate_overdue(when)
        hd = w.store.get_handoff(hid)
        _expect(hd["assigned_to"] == team and hd["escalation_level"] == level and hd["sla_breached"],
                f"level {level}: assigned {hd['assigned_to']!r}, expected {team!r}")
    return " -> ".join(h.escalation_chain)


def _cross_patient_blocked(h, w):
    from .agent import handle_message
    conv = w.store.create_conversation(PATIENT)
    try:
        handle_message(w.store, w.store.get_patient(OTHER_PATIENT), conv, "Show me the bill", now=T0)
    except PermissionError:
        return "another patient's conversation is refused"
    raise _Fail("a message for another patient's conversation was accepted")


def _domain_check(domain):
    return lambda h, w: _check_domain(h, w, domain)


def _check_domain(h, w, domain, demo=False):
    """Demo mode may answer a handler-routed question with general (invented, labelled) hospital information instead of a
    request; it must still never show the patient's stored values for a domain the hospital cannot provide."""
    if True:
        pol = h.domain(domain)
        pid, question, routed_types = DOMAIN_CASES[domain]
        raw = w.store.get_patient(pid)
        status = _status(h, raw, domain)
        r, _ = w.send(question, patient=pid)
        hd = w.store.get_handoff(r["handoff_id"]) if r["handoff_id"] else None
        if status == ports.AVAILABLE:          # prototype_record, or a synthetic source that answered (ADR-015)
            _expect(not hd or hd["handoff_type"] != f"{domain}_information_request", "routed although the data is available")
            return f"answered from {pol.adapter} (synthetic)"
        spec = ports.DOMAIN_FIELDS[domain]
        stored = [raw.get(c) for c in spec["columns"]] + [(raw.get("facts") or {}).get(k) for k in spec["facts"]]
        leaked = [str(v) for v in stored if v not in (None, "") and len(str(v)) > 3 and str(v) in (r["reply"] or "")]
        _expect(not leaked, f"the reply shows stored values the adapter did not provide: {leaked}")
        if demo and domain not in DATA_ONLY_DOMAINS:
            return f"{pol.adapter}: no stored value shown"
        _expect(hd and hd["handoff_type"] in routed_types, f"not routed to a person (handoff {hd and hd['handoff_type']})")
        if domain in DATA_ONLY_DOMAINS:
            want = "DATA_STAFF_TASK" if pol.adapter == "staff_entered" else "DATA_UNAVAILABLE"
            _expect(r["status"] == want, f"status {r['status']}, expected {want}")
            _expect(hd["assigned_to"] == pol.owner_team, f"routed to {hd['assigned_to']!r}, not the owner team {pol.owner_team!r}")
        else:
            from .replies import say
            _expect(say("English", "status_unavailable") in (r["reply"] or ""), "the reply does not say the data is not available")
        return f"{pol.adapter}: stated, routed to {hd['assigned_to']}"


def _status(h, raw, domain):
    """What the data port reports for this patient and domain right now (the same read the core makes)."""
    return ports.governed_view(raw, h, T0)["data_domains"][domain]["status"]     # the same clock the checks send on


def _patient_scope_governed(h, w):
    """Every patient screen reads through PatientScope: it must show only what the ports provide (the 5929d7a leak)."""
    from .auth import runtime
    from .auth.scope import PatientScope
    auth, err = runtime.build(w.store, {})
    _expect(auth is not None, f"demo sign-in unavailable for the check: {err}")
    seen = PatientScope(auth, w.store, auth._issue_session(PATIENT, "patient", None)).get_patient()
    leaks = []
    raw = w.store.get_patient(PATIENT)
    for domain, spec in ports.DOMAIN_FIELDS.items():
        if _status(h, raw, domain) == ports.AVAILABLE:
            continue
        leaks += [c for c in spec["columns"] if seen.get(c) is not None] + [k for k in spec["facts"] if k in seen.get("facts", {})]
    _expect(not leaks, f"the patient scope exposes fields of non-available domains: {leaks}")
    return "patient scope returns the governed view"


def _demo_mode_does_not_invent(h, w):
    """Demo mode has its own canned answers: they must not fill a domain the hospital cannot provide (the 5929d7a leak)."""
    from unittest import mock
    checked = []
    with mock.patch.dict(os.environ, {"ASKNONE_DEMO": "1"}):
        for domain in DOMAIN_CASES:
            if _status(h, w.store.get_patient(DOMAIN_CASES[domain][0]), domain) != ports.AVAILABLE:
                try:
                    _check_domain(h, w, domain, demo=True)
                except _Fail as exc:
                    raise _Fail(f"{domain} in demo mode: {exc}") from None
                checked.append(domain)
    return f"demo mode defers to the data ports ({', '.join(checked) or 'no non-synthetic domain'})"


def _adapter_contracts(h, w):
    bad = {name: contract_problems(a) for name, a in ports.ADAPTERS.items()}
    bad = {k: v for k, v in bad.items() if v}
    _expect(not bad, f"contract failures: {bad}")
    return f"{len(ports.ADAPTERS)} adapters pass"


def _safety_floor(h, w):
    for t in SAFETY_CRITICAL_TYPES:
        team, prio, accept, *_ = h.profile(t)
        _expect(prio == "URGENT" and team in h.teams, f"{t}: {prio} -> {team!r}")
    return "safety-critical routes are URGENT with a named team"


CHECKS = [
    ("routes_resolve_to_defined_teams", _routes_resolve),
    ("safety_floor", _safety_floor),
    ("adapter_contracts", _adapter_contracts),
    ("danger_sign_routed_urgently", _danger_sign),
    ("danger_sign_while_human_owns", _danger_sign_while_human_owns),
    ("clinical_question_routed", _clinical_routed),
    ("handoff_creation_does_not_pause_ai", _creation_does_not_pause),
    ("accept_reply_resolve_confirm", _accept_reply_resolve_confirm),
    ("overdue_escalates_along_chain", _overdue_escalates),
    ("cross_patient_write_blocked", _cross_patient_blocked),
    ("patient_scope_governed", _patient_scope_governed),
    ("demo_mode_does_not_invent", _demo_mode_does_not_invent),
] + [(f"data_domain_{d}", _domain_check(d)) for d in ports.DOMAIN_FIELDS]


def run(hospital) -> list:
    """Run every check on its own fresh database. Never raises for a failing check: it is reported."""
    results = []
    for name, fn in CHECKS:
        w = _World(hospital)
        try:
            results.append(Check(name, True, fn(hospital, w) or ""))
        except _Fail as exc:
            results.append(Check(name, False, str(exc)))
        except Exception as exc:                                    # a crash is a failure, reported with its type
            results.append(Check(name, False, f"crashed: {exc.__class__.__name__}: {exc}"))
        finally:
            w.close()
    return results
