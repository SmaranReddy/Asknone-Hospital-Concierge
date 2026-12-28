"""SYNTHETIC multi-week request workload for the Insights demonstration (ADR-017).

The synthetic hospitals are prepared with patients and a roster but no activity, so Insights would have nothing to show. This
module adds a seeded, reproducible history of family requests BEFORE the environment's "now" (operational.AS_OF), driven
entirely through the app's real interfaces, exactly like synthetic_env.scenarios:
- families write through `handle_message` (routing, de-duplication and data-port gating decide what becomes a request);
- staff accept, reply and resolve through `StaffScope` (role, team and ownership enforced);
- SLA escalation runs through `Store.escalate_overdue` on a 30-minute tick;
- families confirm ("yes") or reopen ("no") through `handle_message`.
No row is inserted or edited directly, and no timestamp is rewritten: each call is made with its own simulated time, in order.

Every message is fabricated (no real patient text). Staff timings and outcomes are drawn from a seeded RNG with
invented parameters: they demonstrate the dashboard, they do NOT describe any real hospital's performance. The LLM is never
called (ASKNONE_USE_LLM is forced off for the run). It is opt-in (`build_synthetic_env.py prepare-db --workload-days N`), so the
existing scenarios and generators are unchanged.
"""
import heapq
import os
import random
from datetime import timedelta
from unittest import mock

from asknone_hospital.agent import handle_message
from asknone_hospital.staff.scope import StaffAuthRequired

from . import operational

WORKLOAD_SEED = 20261218
SOURCE = "synthetic_workload_roster"
TICK = timedelta(minutes=30)

# (fabricated message, base weight, trend per day across the period: >0 rises, <0 falls)
MESSAGES = {
    "hospital-a-low-maturity": (
        ("I'd like to talk to a human", 1.0, 0.0),
        ("Insurance company rejected the claim, please follow up with the TPA", 0.6, 0.0),
        ("Is any document still pending for my pre-authorisation?", 0.8, 0.0),
        ("What is my insurance status?", 1.4, 0.0),
        ("Has the insurance approved the enhancement?", 0.7, 0.0),
        ("Why is the bill higher than the estimate?", 0.8, 0.03),
        ("How much is my bill so far?", 1.0, 0.03),
        ("We cannot afford this estimate", 0.4, 0.0),
        ("Is my scan report ready?", 0.9, 0.0),
        ("How long is the wait in the queue?", 1.2, 0.0),
        ("When will the patient be discharged?", 0.8, 0.0),
        ("Can I get a copy of the discharge summary?", 0.4, 0.0),
        ("Who is the doctor on duty today?", 0.6, 0.0),
        ("Is there a bed available for admission?", 0.5, 0.0),
        ("When is the follow-up visit?", 0.5, 0.0),
        ("I want to make a complaint, the staff at the billing counter were rude", 0.25, 0.0),
        ("Can you arrange a wheelchair at the entrance?", 0.4, 0.0),          # answered without a request
    ),
    "hospital-b-advanced": (
        ("I'd like to talk to a human", 1.0, 0.0),
        ("Insurance company rejected the claim, please follow up with the TPA", 0.7, 0.04),
        ("Is any document still pending for my pre-authorisation?", 1.0, 0.04),
        ("What is my insurance status?", 1.3, 0.0),                           # answered from the synthetic TPA feed
        ("Why is the bill higher than the estimate?", 1.0, 0.0),
        ("How much is my bill so far?", 0.9, 0.0),
        ("We cannot afford this estimate", 0.5, 0.0),
        ("Is my scan report ready?", 1.0, 0.0),                               # answered from the synthetic FHIR feed
        ("How long is the wait in the queue?", 1.0, 0.0),
        ("When will the patient be discharged?", 1.0, 0.0),
        ("What is the status of the discharge?", 0.6, 0.0),
        ("Can I get a copy of the discharge summary?", 0.5, 0.0),
        ("Who is the doctor on duty today?", 0.5, 0.0),
        ("Is there a bed available for admission?", 0.6, 0.0),
        ("When is the follow-up visit?", 0.6, 0.0),
        ("I want to make a complaint, the staff at the billing counter were rude", 0.2, 0.0),
    ),
}
DAILY = {"hospital-a-low-maturity": 9, "hospital-b-advanced": 16}           # mean family messages per weekday
WEEKDAY = (1.0, 1.05, 1.0, 0.95, 1.0, 0.75, 0.55)                          # Monday .. Sunday
HOURLY = [0.15] * 7 + [0.6, 1.0, 1.3, 1.3, 1.2, 1.0, 1.0, 1.1, 1.1, 1.0, 0.9, 0.8, 0.7, 0.6, 0.45, 0.3, 0.2]
MESSAGES["hospital-cloud-demo"], DAILY["hospital-cloud-demo"] = MESSAGES["hospital-b-advanced"], DAILY["hospital-b-advanced"]    # hosted demo
# the hosted demo's patients ask what fits their stage (message -> stages); a message that is not listed fits everybody
SUITS = {"Insurance company rejected the claim, please follow up with the TPA": (6, 7, 8), "Is any document still pending for my pre-authorisation?": (4, 5, 6),
         "What is my insurance status?": (2, 4, 5, 6, 7, 8), "Why is the bill higher than the estimate?": (6, 7, 8), "How much is my bill so far?": (3, 6, 7),
         "We cannot afford this estimate": (4, 5), "Is my scan report ready?": (3, 6), "How long is the wait in the queue?": (3,),
         "When will the patient be discharged?": (6, 7), "What is the status of the discharge?": (7,), "Can I get a copy of the discharge summary?": (7, 8),
         "Is there a bed available for admission?": (4, 5), "When is the follow-up visit?": (8,)}
# one request nobody picks up, for the supervisor to find (demo_control, scenario "escalation"): minutes before "now", patient, message
UNANSWERED = {"hospital-cloud-demo": (165, "PT-1001", "Please follow up with the TPA, my pre-authorisation is still not approved")}
# staff behaviour (invented): chance a request is picked up before its SLA, minutes to accept when it is, and resolution times
PICKUP = {"hospital-a-low-maturity": 0.72, "hospital-b-advanced": 0.86}
PICKUP["hospital-cloud-demo"] = PICKUP["hospital-b-advanced"]
FAMILY = (("yes", 0.68), ("no", 0.09), (None, 0.23))                       # after a resolution: confirm, reopen, or no reply


class _Clock:
    """Events in time order: (when, seq, kind, payload)."""

    def __init__(self):
        self.q, self.n = [], 0

    def at(self, when, kind, **payload):
        self.n += 1
        heapq.heappush(self.q, (when, self.n, kind, payload))

    def pop(self):
        return heapq.heappop(self.q)


def _roster(env, days: int) -> int:
    """Shifts for the workload days before the prepared window (same deterministic rotation as operational.roster)."""
    shifts = operational.roster(env.hospital_id, env.directory, days=tuple(range(-(days + 1), -1)))
    with env.store.connect() as con:
        con.execute("DELETE FROM roster_shifts WHERE hospital_id=? AND source=?", (env.hospital_id, SOURCE))
        for s in shifts:
            con.execute("""INSERT INTO roster_shifts(hospital_id,staff_id,team,starts_at,ends_at,role,source,created_by,created_at)
                VALUES(?,?,?,?,?,?,?,?,?)""", (env.hospital_id, s["staff_id"], s["team"], s["starts_at"], s["ends_at"], s["role"],
                                               SOURCE, "synthetic_env", operational.AS_OF.isoformat()))
    return len(shifts)


def generate(env, days: int = 28, seed: int = WORKLOAD_SEED) -> dict:
    """Write `days` of synthetic request history ending at operational.AS_OF into env's scratch database. Returns counts."""
    if days < 1 or days > 120:
        raise ValueError("days must be between 1 and 120")
    if env.hospital_id not in MESSAGES:
        raise ValueError(f"no synthetic workload profile for {env.hospital_id}")
    # The history shows a hospital where rules opened requests by themselves: without this, the hosted demo's self-service setting leaves it almost empty.
    with mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "0", "ASKNONE_HANDOFF": ""}):
        return _generate(env, days, seed)


def _generate(env, days, seed):
    hid, store = env.hospital_id, env.store
    rng = random.Random(f"{seed}:{hid}")
    end = operational.AS_OF
    start = (end - timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
    shifts = _roster(env, days)
    q = _Clock()
    # family messages
    msgs, stages = MESSAGES[hid], operational.stages(hid)

    def asks(text):
        """Who writes this. Hospitals A and B keep their published history: any of the eight sample patients."""
        fits = SUITS.get(text) if stages is not operational.STAGES else None
        return rng.choice([p for p, s in stages.items() if not fits or s in fits])
    day, total_days = start, (end - start).days + 1
    while day < end:
        d = (day - start).days
        n = max(0, round(rng.gauss(DAILY[hid] * WEEKDAY[day.weekday()], 2.0)))
        weights = [max(0.05, w * (1 + trend * (d - total_days / 2))) for _m, w, trend in msgs]
        for _ in range(n):
            hour = rng.choices(range(24), HOURLY)[0]
            at = day + timedelta(hours=hour, minutes=rng.randrange(60))
            if at < end:
                text = rng.choices([m for m, _w, _t in msgs], weights)[0]
                q.at(at, "message", text=text, patient=asks(text))
        day += timedelta(days=1)
    t = start
    while t < end:
        q.at(t, "tick")
        t += TICK
    if hid in UNANSWERED:
        before, pid, text = UNANSWERED[hid]
        q.at(end - timedelta(minutes=before), "unanswered", patient=pid, text=text)
    sessions, counts = {}, {"messages": 0, "requests": 0, "accepted": 0, "resolved": 0, "confirmed": 0, "reopened": 0,
                            "roster_shifts": shifts}

    def scope(staff_id):
        s = sessions.get(staff_id)
        try:
            if s is not None:
                s.principal
                return s
        except StaffAuthRequired:
            pass
        sessions[staff_id] = env.staff(staff_id)
        return sessions[staff_id]

    def who(h):
        """The person who acts: the rostered assignee if any, else a member of the team holding the request now."""
        if h.get("assigned_staff_id"):
            return h["assigned_staff_id"]
        members = [s["staff_id"] for s in env.directory["staff"] if h["assigned_to"] in s["teams"] and s.get("active", True)]
        return rng.choice(members) if members else None

    def plan_accept(hid_, at, profile):
        accept_sla = profile[2] or 120
        if rng.random() < PICKUP[hid]:
            delay = rng.uniform(0.1, 0.95) * accept_sla
        else:
            delay = accept_sla * rng.uniform(1.1, 2.2) + env.hospital.escalated_sla_minutes * rng.uniform(0, 1.2)
        q.at(at + timedelta(minutes=delay), "accept", handoff=hid_)

    while q.q:
        at, _n, kind, p = q.pop()
        if at >= end:
            break
        if kind == "tick":
            store.escalate_overdue(now=at)
            continue
        if kind == "message":
            counts["messages"] += 1
            conv = store.create_conversation(p["patient"])
            r = handle_message(store, store.get_patient(p["patient"]), conv, p["text"], now=at)
            if r.get("handoff_id"):
                counts["requests"] += 1
                h = store.get_handoff(r["handoff_id"])
                plan_accept(h["id"], at, env.hospital.profile(h["handoff_type"]))
                if rng.random() < 0.08:                       # the family asks again while it is open (absorbed, not duplicated)
                    q.at(at + timedelta(minutes=rng.uniform(20, 180)), "again", conv=conv, patient=p["patient"], text=p["text"])
            continue
        if kind == "unanswered":
            conv = store.create_conversation(p["patient"])
            r = handle_message(store, store.get_patient(p["patient"]), conv, p["text"], now=at)
            store.audit(p["patient"], conv, r["handoff_id"], "synthetic_env", "synthetic.unanswered_request", {"simulated": True})
            continue
        if kind == "again":
            handle_message(store, store.get_patient(p["patient"]), p["conv"], p["text"], now=at)
            continue
        h = store.get_handoff(p["handoff"])
        if kind == "accept":
            if h["status"] not in ("PENDING", "RETURNED_TO_AI"):
                continue
            sid = who(h)
            if not sid or not scope(sid).accept(h["id"], now=at):
                continue
            counts["accepted"] += 1
            q.at(at + timedelta(minutes=rng.uniform(3, 40)), "reply", handoff=h["id"], staff=sid)
            resolve_sla = env.hospital.profile(h["handoff_type"])[3] or 1440
            q.at(at + timedelta(minutes=resolve_sla * rng.uniform(0.05, 1.3)), "resolve", handoff=h["id"], staff=sid)
        elif kind == "reply":
            if h["status"] == "HUMAN_ACTIVE" and h.get("accepted_by_id") == p["staff"]:
                scope(p["staff"]).reply(h["id"], "Thank you, I am checking this for you now (synthetic reply).", now=at)
        elif kind == "resolve":
            if h["status"] not in ("HUMAN_ACTIVE", "RETURNED_TO_AI") or h.get("accepted_by_id") != p["staff"]:
                continue
            if scope(p["staff"]).resolve(h["id"], "Resolved (synthetic)", now=at):
                counts["resolved"] += 1
                answer = rng.choices([a for a, _w in FAMILY], [w for _a, w in FAMILY])[0]
                if answer:
                    q.at(at + timedelta(minutes=rng.uniform(15, 360)), "family", handoff=h["id"], answer=answer)
        elif kind == "family":
            if h["status"] != "RESOLVED" or h.get("confirmed_at"):
                continue
            handle_message(store, store.get_patient(h["patient_id"]), h["conversation_id"], p["answer"], now=at)
            h2 = store.get_handoff(h["id"])
            if p["answer"] == "yes" and h2.get("confirmed_at"):
                counts["confirmed"] += 1
            elif p["answer"] == "no" and h2["status"] != "RESOLVED":
                counts["reopened"] += 1
                plan_accept(h["id"], at, env.hospital.profile(h["handoff_type"]))
    store.audit(None, None, None, "synthetic_env", "synthetic.workload_generated",
                {"hospital_id": hid, "days": days, "seed": seed, "messages": counts["messages"], "requests": counts["requests"]})
    return counts
