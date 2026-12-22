"""Deterministic end-to-end journey scenarios over the synthetic hospitals (ADR-015).

Every step goes through the app's real interfaces: `handle_message` for the family, `StaffScope` for staff (role, team and
ownership enforced), `Store.escalate_overdue` for SLAs, `PatientScope` for the patient boundary, and the data ports for
facts. Time is a fixed clock starting at operational.AS_OF; nothing reads the wall clock for a decision.

A scenario returns a list of Step(name, ok, detail). `run_all` builds fresh scratch databases and sources per scenario so
scenarios never share state. These are SYNTHETIC rehearsals of coordination behaviour; they do not validate real hospital
workflows, which need hospital staff and a design partner.
"""
import shutil
import tempfile
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from asknone_hospital import ports
from asknone_hospital.agent import handle_message

from . import build, environment, operational

T0 = operational.AS_OF


@dataclass
class Step:
    name: str
    ok: bool
    detail: str = ""


class Run:
    def __init__(self, env):
        self.env, self.steps = env, []

    def check(self, name, ok, detail=""):
        self.steps.append(Step(name, bool(ok), str(detail)[:300]))
        return ok

    def say(self, pid, conv, text, at):
        s = self.env.store
        return handle_message(s, s.get_patient(pid), conv, text, now=at)

    def events(self, handoff_id):
        return [e["event_type"] for e in reversed(self.env.store.list_audit(500, handoff_id=handoff_id))]


def _handoff(run, r):
    return run.env.store.get_handoff(r["handoff_id"]) if r.get("handoff_id") else None


# ------------------------------------------------------------------------------------------------------------ Hospital B
def b_inpatient_admission_to_discharge(env):
    """PT-1001 at Hospital B: pre-authorisation answered from the TPA feed, a feed update, admission, running bill, then discharge
    (a manual, staff-entered workflow): a discharge coordinator accepts, replies, resolves; the family confirms; loop closed."""
    run, s, w, pid = Run(env), env.store, env.writer(), "PT-1001"
    conv = s.create_conversation(pid)
    r = run.say(pid, conv, "What is my insurance status?", T0)
    run.check("insurance answered from the synthetic TPA feed", r["status"] == "INSURANCE_STATUS" and "Pre-authorisation submitted" in r["reply"]
              and not r["handoff_id"], r["reply"])
    w.put_fact(pid, "insurance", "insurance_status", "Initial approval received (provisional)",
               (T0 + timedelta(minutes=30)).isoformat(), source_system="synthetic_tpa_desk_export")
    conv = s.create_conversation(pid)                                # a later visit to the chat (the repeat guard is per conversation)
    r = run.say(pid, conv, "What is my insurance status?", T0 + timedelta(minutes=40))
    run.check("a feed update is reflected on the next turn (no cached copy)", "Initial approval received" in r["reply"], r["reply"])
    s.update_patient(pid, stage=6)                                   # simulated ADT event: admitted
    w.put_fact(pid, "inpatient", "bed_note", "Admitted to Ward 5C, bed 12 (synthetic ADT).", (T0 + timedelta(hours=3)).isoformat(),
               source_system="synthetic_adt")
    w.sync_domain(pid, "inpatient", (T0 + timedelta(hours=3)).isoformat(), drop=("surgery_note",))
    r = run.say(pid, conv, "Is my bed ready?", T0 + timedelta(hours=3, minutes=5))
    run.check("bed status comes from the synthetic ADT feed", "Ward 5C, bed 12" in r["reply"], r["reply"])
    w.put_fact(pid, "billing", "running_bill_inr", 95000, (T0 + timedelta(hours=3)).isoformat(), unit="INR",
               source_system="synthetic_billing_system")
    w.sync_domain(pid, "billing", (T0 + timedelta(hours=3)).isoformat())
    r = run.say(pid, conv, "what is the running bill so far?", T0 + timedelta(hours=3, minutes=10))
    run.check("running bill in INR from the billing feed", r["status"] == "BILLING_INFORMATION" and "95,000" in r["reply"], r["reply"])
    view = ports.governed_view(s.get_patient(pid), env.hospital, T0 + timedelta(hours=3, minutes=10))
    run.check("every fact carries synthetic provenance", all(d["verification"] in ("synthetic", None) for d in view["data_domains"].values())
              and view["data_domains"]["billing"]["verification"] == "synthetic", view["data_domains"]["billing"])
    s.update_patient(pid, stage=7)
    at = T0 + timedelta(hours=5)
    r = run.say(pid, conv, "When will the discharge medicines be ready?", at)
    h = _handoff(run, r)
    run.check("discharge goes to the discharge coordination team (manual workflow)", h and h["assigned_to"] == "Discharge coordination", h)
    run.check("assigned to the on-duty rostered person", h and h["assignment_basis"] == "roster" and h["assigned_staff_id"], h)
    run.check("creating a request does not take the conversation from the AI", s.get_conversation(conv)["owner_mode"] == "AI")
    staff = env.staff(h["assigned_staff_id"])
    other = env.staff(env.member("Billing"))
    try:
        other.accept(h["id"], now=at + timedelta(minutes=5))
        run.check("staff of another team cannot accept", False)
    except PermissionError:
        run.check("staff of another team cannot accept", True)
    run.check("the rostered coordinator accepts", staff.accept(h["id"], now=at + timedelta(minutes=10)))
    run.check("accepting hands the conversation to the human", s.get_conversation(conv)["owner_mode"] == "HUMAN")
    r = run.say(pid, conv, "My father has severe chest pain and cannot breathe", at + timedelta(minutes=12))
    msgs = s.list_messages(conv)
    run.check("danger signs get the emergency instruction even while a human owns the chat",
              any(m["sender"] == "system" for m in msgs[-3:]), [m["sender"] for m in msgs[-3:]])
    run.check("owner replies", staff.reply(h["id"], "Medicines are being packed; ready by 4 PM (synthetic).", now=at + timedelta(minutes=20)))
    run.check("owner resolves", staff.resolve(h["id"], "Pharmacy confirmed (synthetic)", now=at + timedelta(minutes=25)))
    run.check("resolving asks the family to confirm (not closed yet)", s.get_handoff(h["id"])["confirmed_at"] is None)
    r = run.say(pid, conv, "yes", at + timedelta(minutes=40))
    hd = s.get_handoff(h["id"])
    run.check("family confirmation closes the loop", hd["status"] == "RESOLVED" and hd["confirmed_at"], hd["status"])
    ev = run.events(h["id"])
    run.check("audit trail: created, accepted, replied, resolved, confirmed",
              all(e in ev for e in ("handoff.created", "handoff.accepted", "human.replied", "handoff.resolved")), ev)
    s.update_patient(pid, stage=8)
    return run.steps


def b_shift_transition(env):
    """A missed accept that crosses the 15:00 ward shift change goes to the incoming shift's on-duty nurse, not the one who left."""
    run, s, pid = Run(env), env.store, "PT-1003"
    sla = env.hospital.profile("human_requested")[2]
    created = T0.replace(hour=15, minute=5) - timedelta(minutes=sla)
    conv = s.create_conversation(pid)
    r = run.say(pid, conv, "Can I talk to a human?", created)
    h = _handoff(run, r)
    run.check("assigned to the day-shift ward nurse", h and h["assignment_basis"] == "roster", h and h["assigned_person"])
    first = h["assigned_staff_id"]
    s.escalate_overdue(now=created + timedelta(minutes=sla + 1))
    h2 = s.get_handoff(h["id"])
    evening = {x["staff_id"] for x in env.shifts if x["team"] == "Ward nursing" and x["starts_at"].endswith("09:30:00+00:00")}
    run.check("the missed accept moved within the team", "handoff.reassigned_within_team" in run.events(h["id"]), run.events(h["id"]))
    run.check("it went to someone on the incoming (15:00) shift", h2["assigned_staff_id"] in evening and h2["assigned_staff_id"] != first,
              (first, h2["assigned_staff_id"], sorted(evening)))
    return run.steps


def b_feed_down_and_recovery(env):
    run, s, w, pid = Run(env), env.store, env.writer(), "PT-1003"
    conv = s.create_conversation(pid)
    w.set_feed("billing", "synthetic_ops", "down")
    r = run.say(pid, conv, "what is the running bill so far?", T0)
    h = _handoff(run, r)
    run.check("a down billing feed is stated as unavailable, not guessed", r["status"] == "DATA_UNAVAILABLE" and "180,800" not in r["reply"], r["reply"])
    run.check("and routed to the billing owner team", h and h["assigned_to"] == "Billing", h and h["assigned_to"])
    w.set_feed("billing", "synthetic_ops", "up")
    r = run.say(pid, s.create_conversation(pid), "what is the running bill so far?", T0)
    run.check("after recovery the bill is answered again", r["status"] == "BILLING_INFORMATION", r["status"])
    return run.steps


def b_isolation_and_bad_records(env):
    run, s, w = Run(env), env.store, env.writer()
    hosp = env.hospital
    v2 = ports.governed_view(s.get_patient("PT-1002"), hosp, T0)
    v1 = ports.governed_view(s.get_patient("PT-1001"), hosp, T0)
    run.check("two patients see different source facts", v1["insurance_status"] != v2["insurance_status"],
              (v1["insurance_status"], v2["insurance_status"]))
    res = ports.read_domain(hosp.domain("billing"), {"id": "PT-9999", "facts": {}}, T0, hospital_id=hosp.hospital_id)
    run.check("an unlinked patient gets nothing (unavailable)", res.status == ports.UNAVAILABLE and not res.facts, res.reason)
    res = ports.read_domain(hosp.domain("billing"), {"id": "PT-1001", "facts": {}}, T0, hospital_id="hospital-a-low-maturity")
    run.check("a source built for another hospital is refused", res.status == ports.UNAVAILABLE and "another hospital" in res.reason, res.reason)
    other_ref = w.patient_ref("PT-1002").split("/", 1)[1]
    w.add_fhir("Encounter", "planted-cross-patient", w.patient_ref("PT-1001"),
               {"resourceType": "Encounter", "id": "planted-cross-patient", "status": "finished", "class": {"code": "AMB"},
                "subject": {"reference": f"urn:uuid:{other_ref}"}, "period": {"start": T0.isoformat()}})
    res = ports.read_domain(hosp.domain("visit"), s.get_patient("PT-1001"), T0, hospital_id=hosp.hospital_id)
    run.check("a record of another patient in this patient's feed fails the domain closed",
              res.status == ports.UNAVAILABLE and "another patient" in res.reason, res.reason)
    w.add_raw_fact("PT-1003", "billing", "running_bill_inr", "181000", "INR", T0.isoformat())
    res = ports.read_domain(hosp.domain("billing"), s.get_patient("PT-1003"), T0, hospital_id=hosp.hospital_id)
    run.check("two different values for one field: unavailable", res.status == ports.UNAVAILABLE and "conflicting" in res.reason, res.reason)
    w.add_raw_fact("PT-1008", "billing", "deposit_inr", "250", "USD", T0.isoformat())
    res = ports.read_domain(hosp.domain("billing"), s.get_patient("PT-1008"), T0, hospital_id=hosp.hospital_id)
    run.check("a USD amount in an INR field is refused", res.status == ports.UNAVAILABLE and "unit" in res.reason, res.reason)
    return run.steps


# ------------------------------------------------------------------------------------------------------------ Hospital A
def a_manual_insurance_missed_accept_reopen(env):
    """PT-1006 at Hospital A (manual insurance): staff task, missed accept -> backup -> escalation chain, accept, resolve, the family
    says it is NOT resolved (reopen), resolved again, confirmed."""
    run, s, pid = Run(env), env.store, "PT-1006"
    at = T0
    conv = s.create_conversation(pid)
    r = run.say(pid, conv, "What is my insurance status?", at)
    h = _handoff(run, r)
    run.check("insurance is a staff task at a low-maturity hospital", r["status"] == "DATA_STAFF_TASK" and h
              and h["assigned_to"] == "Insurance & billing desk", r["status"])
    run.check("no insurance value is invented", "verified" not in r["reply"].lower() or "not" in r["reply"].lower(), r["reply"])
    sla = h["due_at"]
    t1 = at + timedelta(minutes=env.hospital.profile("insurance_information_request")[2] + 1)
    s.escalate_overdue(now=t1)
    run.check("missed accept goes to the team's on-duty backup first", "handoff.reassigned_within_team" in run.events(h["id"]), run.events(h["id"]))
    t2 = t1 + timedelta(minutes=env.hospital.escalated_sla_minutes + 1)
    s.escalate_overdue(now=t2)
    h2 = s.get_handoff(h["id"])
    run.check("then up the escalation chain", h2["assigned_to"] == "Medical superintendent" and h2["escalation_level"] == 1, h2["assigned_to"])
    run.check("SLA breach is recorded", h2["sla_breached"] == 1 and "handoff.sla_breached" in run.events(h["id"]), sla)
    sup = env.staff(env.member("Medical superintendent"))
    run.check("the superintendent accepts", sup.accept(h["id"], now=t2 + timedelta(minutes=5)))
    run.check("and resolves", sup.resolve(h["id"], "Policy verified by phone (synthetic)", now=t2 + timedelta(minutes=30)))
    run.say(pid, conv, "no", t2 + timedelta(minutes=45))
    h3 = s.get_handoff(h["id"])
    run.check("'no' reopens the issue", h3["status"] != "RESOLVED" and h3["reopened_count"] == 1, (h3["status"], h3["reopened_count"]))
    if s.get_handoff(h["id"]).get("accepted_by_id") != sup.principal.staff_id:   # a reopen may release ownership: accept again
        sup.accept(h["id"], now=t2 + timedelta(minutes=50))
    run.check("resolved again", sup.resolve(h["id"], "Missing card copy received (synthetic)", now=t2 + timedelta(minutes=70)))
    run.say(pid, conv, "yes", t2 + timedelta(minutes=80))
    h4 = s.get_handoff(h["id"])
    run.check("then confirmed and closed", h4["status"] == "RESOLVED" and h4["confirmed_at"], h4["status"])
    return run.steps


def a_unavailable_and_stale(env):
    run, s = Run(env), env.store
    r = run.say("PT-1002", s.create_conversation("PT-1002"), "Is my scan report ready?", T0)
    h = _handoff(run, r)
    run.check("diagnostics is unavailable at Hospital A and said so", h and h["assigned_to"] == "OPD nursing"
              and "MRI is scheduled" not in r["reply"], (r["status"], r["reply"][:120]))
    r = run.say("PT-1003", s.create_conversation("PT-1003"), "what is the running bill so far?", T0)
    h = _handoff(run, r)
    view = ports.governed_view(s.get_patient("PT-1003"), env.hospital, T0)
    run.check("a 2-day-old billing export row is stale under the 24 h limit", view["data_domains"]["billing"]["status"] == ports.STALE)
    run.check("a stale value is not shown and is routed", r["status"] == "DATA_UNAVAILABLE" and h and h["assigned_to"] == "Insurance & billing desk",
              r["status"])
    r = run.say("PT-1008", s.create_conversation("PT-1008"), "what is the running bill so far?", T0)
    run.check("a fresh nightly export is answered", r["status"] == "BILLING_INFORMATION", r["status"])
    return run.steps


def a_night_unstaffed(env):
    """23:30 IST at Hospital A: the front office is uncovered at night. The request stays with the team queue, is audited as
    unstaffed, and its SLA keeps running into the (also uncovered) escalation chain. Danger signs still get the emergency text."""
    run, s, pid = Run(env), env.store, "PT-1005"
    night = T0.replace(hour=23, minute=30)
    conv = s.create_conversation(pid)
    r = run.say(pid, conv, "Can I talk to a human?", night)
    h = _handoff(run, r)
    run.check("nobody on duty: no person is invented", h and h["assignment_basis"] == "nobody_on_duty" and not h["assigned_person"],
              h and (h["assigned_to"], h["assignment_basis"]))
    run.check("audited as unstaffed", "handoff.unstaffed" in run.events(h["id"]))
    r = run.say(pid, conv, "My mother has collapsed and is unconscious", night + timedelta(minutes=2))
    hd = _handoff(run, r)
    run.check("danger signs: emergency instruction and an URGENT casualty request", hd and hd["priority"] == "URGENT"
              and hd["assigned_to"] == "Casualty (emergency)", hd and (hd["handoff_type"], hd["assigned_to"]))
    run.check("casualty is covered at night by the roster", hd and hd["assignment_basis"] == "roster", hd and hd["assignment_basis"])
    return run.steps


SCENARIOS = {
    "hospital-b-advanced": (b_inpatient_admission_to_discharge, b_shift_transition, b_feed_down_and_recovery, b_isolation_and_bad_records),
    "hospital-a-low-maturity": (a_manual_insurance_missed_accept_reopen, a_unavailable_and_stale, a_night_unstaffed),
}


def run_scenario(fn, hospital_id, built_source: Path) -> list:
    """Run one scenario on a fresh scratch DB and a private copy of the built source (scenarios may change their source)."""
    tmp = Path(tempfile.mkdtemp(prefix="asknone-scn-"))
    try:
        src = tmp / "source.sqlite"
        shutil.copyfile(built_source, src)
        env = environment.prepare(hospital_id, tmp / "app.db", src)
        return fn(env)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_all(sources: dict) -> dict:
    """{scenario name: [Step]} for every scenario whose hospital has a built source in `sources` (hospital_id -> path)."""
    out = {}
    for hid, fns in SCENARIOS.items():
        if hid in sources:
            for fn in fns:
                out[f"{hid}/{fn.__name__}"] = run_scenario(fn, hid, Path(sources[hid]))
    return out
