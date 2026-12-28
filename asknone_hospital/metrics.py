"""Operational outcome metrics from the coordination record itself (ADR-013).

Computed from `handoffs` and `audit_events`, the same rows the workflow writes, so the numbers cannot drift from what actually
happened. Measures whether loops close (the PDF's promise), not chatbot volume: there is deliberately no message count.

Privacy: the report holds counts, durations, team names and staff ids only. It never reads message text, transcripts, summaries,
audit `details` text or patient names. One database serves one hospital (ADR-008), so a report never mixes tenants; it is
labelled with the hospital id and configuration fingerprint it was computed under.
"""
import json
from collections import Counter
from datetime import datetime, timezone
from statistics import median
from typing import Optional

from . import insights

OPEN = ("PENDING", "HUMAN_ACTIVE", "RETURNED_TO_AI")


def _dt(s):
    try:
        d = datetime.fromisoformat(s)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _minutes(a, b):
    a, b = _dt(a), _dt(b)
    return (b - a).total_seconds() / 60 if a and b and b >= a else None


def _summary(values) -> dict:
    v = sorted(x for x in values if x is not None)
    if not v:
        return {"n": 0, "median_min": None, "p90_min": None}
    return {"n": len(v), "median_min": round(median(v), 1), "p90_min": round(v[min(len(v) - 1, int(0.9 * len(v)))], 1)}


def _rate(num, den):
    return round(num / den, 3) if den else None


def operational(store, now: Optional[datetime] = None, since: Optional[datetime] = None) -> dict:
    now = now or store.now()
    cols = ("id, handoff_type, priority, status, assigned_to, accepted_by_id, created_at, accepted_at, first_response_at, "
            "resolved_at, confirmed_at, due_at, escalation_level, sla_breached, reopened_count, assignment_basis")
    with store.connect(write=False) as con:
        rows = [dict(r) for r in con.execute(f"SELECT {cols} FROM handoffs").fetchall()]
        events = Counter(r["event_type"] for r in con.execute(
            "SELECT event_type FROM audit_events" + (" WHERE created_at >= ?" if since else ""),
            ((since.isoformat(timespec="seconds"),) if since else ())).fetchall())
    if since:
        rows = [r for r in rows if (_dt(r["created_at"]) or now) >= since]
    # One definition with the Insights page (ADR-017), so the two never show different figures for the same word: time to accept
    # is to the FIRST acceptance; a breach rate counts requests whose due time passed; a reopen rate is over requests resolved at
    # least once (so it cannot exceed 100%). This report is all time unless `since` is given; Insights uses its chosen period.
    life = [q for q in insights.load(store) if not since or (q.created or now) >= since]
    eligible = [q for q in life if q.breach_eligible(now)]
    ever_resolved = [q for q in life if q.ever_resolved]
    reopened = [q for q in life if q.reopens]
    breached = [q for q in life if q.breached]
    resolved = [r for r in rows if r["resolved_at"]]
    open_ = [r for r in rows if r["status"] in OPEN]
    overdue = [r for r in open_ if r["due_at"] and (_dt(r["due_at"]) or now) < now]
    by_type = Counter(r["handoff_type"] for r in rows)
    return {
        "hospital_id": store.hospital.hospital_id,
        "config_fingerprint": store.hospital.fingerprint[:16],
        "computed_at": now.isoformat(timespec="seconds"),
        "since": since.isoformat(timespec="seconds") if since else None,
        "requests": {"created": len(rows), "open": len(open_), "overdue_open": len(overdue),
                     "urgent_open": sum(1 for r in open_ if r["priority"] == "URGENT")},
        "time_to_accept": _summary(_minutes(q.created.isoformat(), q.first_accept.isoformat()) if q.created and q.first_accept else None
                                   for q in life),
        "time_to_first_staff_reply": _summary(_minutes(r["created_at"], r["first_response_at"]) for r in rows),
        "time_to_resolve": _summary(_minutes(r["created_at"], r["resolved_at"]) for r in resolved),
        "loop_closure": {
            "resolved": len(resolved),
            "family_confirmed": sum(1 for r in resolved if r["confirmed_at"]),
            "confirmation_rate": _rate(sum(1 for r in resolved if r["confirmed_at"]), len(resolved)),
            "reopened": len(reopened),
            "reopen_rate": _rate(len(reopened), len(ever_resolved)),
        },
        "escalation": {
            "sla_breached": len(breached),
            "breach_rate": _rate(len(breached), len(eligible)),
            "escalated_up_chain": sum(1 for r in rows if (r["escalation_level"] or 0) > 0),
            "reassigned_within_team": events["handoff.reassigned_within_team"],
            "unstaffed_on_creation": events["handoff.unstaffed"],
        },
        "repeat_requests_suppressed": events["handoff.duplicate_suppressed"],   # the family asked again about an open issue
        "data_unavailable_requests": {t.replace("_information_request", ""): n for t, n in sorted(by_type.items())
                                      if t.endswith("_information_request")},
        "workload": {
            "open_by_team": dict(Counter(r["assigned_to"] for r in open_).most_common()),
            "accepted_by_staff": dict(Counter(r["accepted_by_id"] for r in rows if r["accepted_by_id"]).most_common()),
            "team_handoffs": events["handoff.reassigned"],
            "assignment_basis": dict(Counter(r["assignment_basis"] or "unknown" for r in rows).most_common()),
        },
        "requests_by_type": dict(by_type.most_common()),
        "security": {"staff_denied": events["staff.denied"], "patient_scope_denied": events["privacy.patient_scope_denied"],
                     "config_changes": events["config.registry_activated"] + events["config.activated"]},
    }


def adapter_health(hospital_id: Optional[str] = None) -> dict:
    """Per adapter and domain: how reads ended since this process started (ports.HEALTH). Not persisted.
    With a hospital id: that hospital's reads only (a process that serves several must never show one the counts of another)."""
    from . import ports
    return {f"{a}/{d}": dict(c) for (a, d), c in sorted((ports.HEALTH_BY_HOSPITAL.get(hospital_id, {}) if hospital_id else ports.HEALTH).items())}


def to_json(report: dict) -> str:
    return json.dumps(report, indent=2, sort_keys=True)
