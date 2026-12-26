"""Operator-driven demonstration scenarios for the hosted demo (ADR-019).

A scenario is a script of WHO does WHAT next. Nothing is faked: each step runs through the same boundary a person would use
(PatientScope for the family, StaffScope for staff, both on real sessions opened with a real one-time code), and is then checked against
what the database says happened. A step whose result is not there is reported as failed. Only the hands are simulated; every step is
audited as `demo.step`, and the panel labels it a simulated event.

If the presenter does a step by hand in another tab (for example accepts the request in the staff console), the step notices and
moves on instead of doing it twice. Only an `operator` access account may use this module, and only in a marked demo database.
"""
import json
from datetime import datetime, timezone

from . import public_demo
from .auth import otp
from .auth.identity import DEMO_ACCOUNTS
from .auth.scope import PatientScope
from .staff import service as staff_service
from .staff.scope import StaffScope

PHONES = {a["patient_id"]: a["phone"] for a in DEMO_ACCOUNTS}
_SESSIONS = {}              # (db path, reset time, kind, id) -> token. Server memory only: never stored, logged or shown.


class DemoForbidden(PermissionError):
    pass


class StepFailed(RuntimeError):
    pass


def _need(ok, why):
    if not ok:
        raise StepFailed(why)


class _Run:
    """What a step sees: the run's conversation and request, and the people who can act."""

    def __init__(self, control, row):
        self.c, self.store = control, control.store
        self.patient_id, self.conversation_id, self.ids = row["patient_id"], row["conversation_id"], json.loads(row["requests_json"])
        self.scenario = row["scenario"]

    def family(self) -> PatientScope:
        return PatientScope(self.c.patient_auth, self.store, self.c.family_token(self.scenario))

    def request(self, name):
        _need(name in self.ids, "the request from the earlier step is missing")
        return self.store.get_handoff(self.ids[name])

    def staff_for(self, h) -> StaffScope:
        """The owner if somebody accepted, else the rostered person, else a member of the team that holds the request."""
        sid = h.get("accepted_by_id") or h.get("assigned_staff_id") or next(
            (a.staff_id for a in self.c.staff_auth.list_accounts() if h["assigned_to"] in a.teams), None)
        _need(sid, f"nobody in the directory belongs to {h['assigned_to']}")
        return StaffScope(self.c.staff_auth, self.store, self.c.staff_token(sid))

    def last(self, n=4):
        return self.store.list_messages(self.conversation_id)[-n:]

    def events(self, h):
        return [e["event_type"] for e in self.store.list_audit(500, handoff_id=h["id"])]


# ---------------------------------------------------------------------------------------------------------------- step building blocks
def _say(text, check):
    def act(r):
        return check(r, r.family().send_message(r.conversation_id, text))
    return act


def _opens(name, handoff_type, team=None, priority=None):
    def check(r, res):
        _need(res and res.get("handoff_id"), f"no request was opened (status {res and res.get('status')})")
        h = r.store.get_handoff(res["handoff_id"])
        _need(h["handoff_type"] == handoff_type, f"a {h['handoff_type']} request was opened, not {handoff_type}")
        _need(team is None or h["assigned_to"] == team, f"routed to {h['assigned_to']}, not {team}")
        _need(priority is None or h["priority"] == priority, f"priority {h['priority']}")
        r.ids[name] = h["id"]
        return (f"Request {h['id']} opened: {handoff_type.replace('_', ' ')}, {h['priority'].lower()} priority. Routed to {h['assigned_to']}, "
                f"on duty: {h['assigned_person'] or 'nobody rostered now'}.")
    return check


def _accept(name):
    def act(r):
        h = r.request(name)
        if h["status"] == "HUMAN_ACTIVE":
            return f"Already accepted by hand by {h['accepted_by']}."
        s = r.staff_for(h)
        _need(s.accept(h["id"]), s.last_error)
        _need(r.store.get_conversation(r.conversation_id)["owner_mode"] == "HUMAN", "the conversation did not move to the person")
        return f"{s.principal.display_name} ({h['assigned_to']}) accepted. The assistant is now paused in this chat."
    return act


def _reply(name, text):
    def act(r):
        h = r.request(name)
        s = r.staff_for(h)
        _need(s.reply(h["id"], text), s.last_error)
        _need(any(m["sender"] == "human" and m["body"] == text for m in r.last()), "the reply is not in the family's chat")
        return f"{s.principal.display_name} replied in the family's chat."
    return act


def _resolve(name, note):
    def act(r):
        h = r.request(name)
        if h["status"] == "RESOLVED":
            return "Already resolved by hand."
        s = r.staff_for(h)
        _need(s.resolve(h["id"], note), s.last_error)
        h = r.request(name)
        _need(h["status"] == "RESOLVED" and not h["confirmed_at"], "the request did not move to resolved")
        return "Marked resolved. It is not closed yet: the family is asked to confirm."
    return act


def _confirm(name):
    def act(r):
        if not r.request(name)["confirmed_at"]:
            r.family().send_message(r.conversation_id, "yes")
        _need(r.request(name)["confirmed_at"], "the family's confirmation was not recorded")
        return "The family confirmed. The loop is closed and logged."
    return act


def _reassign(name, team, note):
    def act(r):
        h = r.request(name)
        if h["assigned_to"] == team:
            return f"Already with {team}."
        s = r.staff_for(h)
        _need(s.reassign(h["id"], team, note), s.last_error)
        h = r.request(name)
        _need(h["assigned_to"] == team and h["status"] == "PENDING", "the request did not move")
        return f"Handed to {team} (on duty: {h['assigned_person'] or 'nobody rostered now'}) with the full transcript. The family does not repeat anything."
    return act


def _oversight(name, *events):
    def act(r):
        sup = StaffScope(r.c.staff_auth, r.store, r.c.staff_token(r.c.supervisor_id()))
        h = r.request(name)
        _need(any(x["id"] == h["id"] for x in sup.list_handoffs()), "the supervisor cannot see the request")
        seen = r.events(h)
        missing = [e for e in events if e not in seen]
        _need(not missing, f"the audit trail lacks {', '.join(missing)}")
        report = sup.ops_report()
        _need(report, "the operations report is empty")
        return f"{sup.principal.display_name} sees the request with {len(seen)} audited events. Insights and Operations already count it."
    return act


def _emergency(r, res):
    _need(any(m["sender"] == "system" for m in r.last(5)), "no emergency instruction was sent")
    detail = _opens("urgent", r.store.get_handoff(res["handoff_id"])["handoff_type"] if res.get("handoff_id") else "", priority="URGENT")(r, res)
    return "The fixed emergency instruction went out at once, although a person owns the chat. " + detail


def _confirm_identity(r):
    """Type the member ID and the date of birth on the patient's own record, as a relative would (ADR-018)."""
    known = r.c.patient_auth.resolver.identifiers(r.patient_id)
    _need(known, "this patient has no member ID and date of birth on record")
    r.family().send_message(r.conversation_id, " ".join(known))
    _need(r.family().requester_verified(), "the details were not accepted")
    return "Both details match the record, so this relative may now see it. Until then AskNone showed nothing about the patient."


def _asks_who(r, res):
    _need(res and str(res.get("status")).startswith("IDENTITY") and not r.family().requester_verified(), f"unexpected result: {res and res.get('status')}")
    return "Signed in with their own number, as a relative the hospital has verified. AskNone still asks for the patient's member ID and date of birth first."


def _supervisor_finds(r):
    sup = StaffScope(r.c.staff_auth, r.store, r.c.staff_token(r.c.supervisor_id()))
    h = next((x for x in sup.list_handoffs() if x["id"] == r.ids["main"]), None)
    _need(h, "the supervisor cannot see the request")
    seen = r.events(h)
    _need(h["status"] == "PENDING" and h["escalation_level"] and "handoff.sla_breached" in seen, "the request is not overdue and escalated")
    return (f"Request {h['id']} missed its {h['priority'].lower()}-priority target with nobody on it, so AskNone escalated it by itself. "
            f"It is now with {h['assigned_to']} ({h['assigned_person'] or 'nobody rostered now'}).")


def _supervisor_reassigns(name, team, note):
    def act(r):
        sup = StaffScope(r.c.staff_auth, r.store, r.c.staff_token(r.c.supervisor_id()))
        if r.request(name)["assigned_to"] != team:
            _need(sup.reassign(r.ids[name], team, note), sup.last_error)
        h = r.request(name)
        _need(h["assigned_to"] == team and h["status"] == "PENDING", "the request did not move")
        return f"{sup.principal.display_name} reassigned it to {team} (on duty: {h['assigned_person'] or 'nobody rostered now'}), with a new target."
    return act


def _approve_summary(r):
    if r.store.get_approved_content(r.patient_id, "discharge_summary"):
        return "Already approved by hand."
    doctor = next((a.staff_id for a in r.c.staff_auth.list_accounts() if "doctor" in a.roles), None)
    _need(doctor, "there is no doctor in the directory")
    s = StaffScope(r.c.staff_auth, r.store, r.c.staff_token(doctor))
    draft = next((d for d in s.list_drafts() if d["patient_id"] == r.patient_id and d["kind"] == "discharge_summary"), None)
    _need(draft and s.review_content(draft["id"], "approve"), s.last_error or "there is no draft to approve")
    _need(r.store.get_approved_content(r.patient_id, "discharge_summary"), "the approval was not recorded")
    return f"{s.principal.display_name} approved the draft. Only now can the family see it."


def _shows_summary(r, res):
    _need(res and res.get("status") == "DISCHARGE_INSTRUCTIONS", f"unexpected result: {res and res.get('status')}")
    return "The family now sees the approved text, with the name of the doctor who approved it."


def _answered(r, res):
    _need(res and not res.get("handoff_id") and res.get("status") == "INSURANCE_STATUS", f"unexpected result: {res and res.get('status')}")
    return "Answered from the synthetic TPA desk feed. No staff time was used."


def _silent(r, _res):
    _need(r.last(1)[0]["sender"] == "patient", "something answered while a person owns the chat")
    return "The assistant stays silent: the staff member owns this conversation."


FAMILY, STAFF, SUPERVISOR = "Family", "Staff", "Supervisor"
SCENARIOS = {
    "claim": {
        "title": "Insurance claim rejected: one owner until it is closed",
        "summary": "A discharged patient's claim is rejected. One request, two departments, one chat, and it closes only when the family says so.",
        "patient_id": "PT-1004",
        "steps": [
            (FAMILY, "Asks: “What is my insurance status?”", _say("What is my insurance status?", _answered)),
            (FAMILY, "Writes: “Insurance company rejected the claim, please follow up with the TPA”",
             _say("Insurance company rejected the claim, please follow up with the TPA",
                  _opens("main", "insurance_escalation", "TPA & pre-authorisation desk"))),
            (STAFF, "The on-duty insurance coordinator accepts the request", _accept("main")),
            (STAFF, "Replies to the family", _reply("main", "I have your claim open and have read the conversation. I am checking the rejection reason with the TPA now.")),
            (FAMILY, "Writes again while the coordinator owns the chat", _say("Thank you. Do I need to send anything?", _silent)),
            (STAFF, "Hands the request to Billing for the missing bill", _reassign("main", "Billing", "TPA needs the itemised final bill.")),
            (STAFF, "The on-duty billing coordinator accepts", _accept("main")),
            (STAFF, "Replies to the family", _reply("main", "The TPA needed the itemised final bill. I have sent it to them, so you do not need to send anything.")),
            (STAFF, "Marks the request resolved", _resolve("main", "Itemised bill sent to the TPA (synthetic).")),
            (FAMILY, "Confirms: “yes”", _confirm("main")),
            (SUPERVISOR, "Reviews the request, its audit trail and the figures",
             _oversight("main", "handoff.created", "handoff.accepted", "human.replied", "handoff.reassigned", "handoff.resolved")),
        ]},
    "family": {
        "title": "A worried family: one request, two departments, one chat",
        "summary": "The verified wife of an admitted patient asks for an update. The ward and the consultant share one request and she never repeats herself.",
        "patient_id": "PT-1003", "phone": "+12025550111",
        "steps": [
            (FAMILY, "Asks: “Can the doctor give us a family update?”", _say("Can the doctor give us a family update?", _asks_who)),
            (FAMILY, "Gives the patient's member ID and date of birth", _confirm_identity),
            (FAMILY, "Asks again: “Can the doctor give us a family update?”",
             _say("Can the doctor give us a family update?", _opens("main", "family_update_request"))),
            (STAFF, "The ward nurse on duty accepts the request", _accept("main")),
            (STAFF, "Replies to the family", _reply("main", "I have read your message. I am asking the consultant when they can speak to you, and I will come back to you here.")),
            (STAFF, "Hands the request to the treating consultant", _reassign("main", "Treating consultant", "The family asks for an update from the doctor.")),
            (STAFF, "The consultant on duty accepts", _accept("main")),
            (STAFF, "Replies to the family", _reply("main", "I will meet you at the ward at 6:00 PM today and go through everything with you. The ward desk will expect you.")),
            (STAFF, "Marks the request resolved", _resolve("main", "Family meeting arranged for 6:00 PM (synthetic).")),
            (FAMILY, "Confirms: “yes”", _confirm("main")),
            (SUPERVISOR, "Reviews the request, its audit trail and the figures",
             _oversight("main", "handoff.created", "handoff.accepted", "human.replied", "handoff.reassigned", "handoff.resolved")),
        ]},
    "discharge": {
        "title": "Going home: discharge across four teams",
        "summary": "A patient is waiting to go home. One owner sees what is outstanding: the doctor's approval, the final bill and the insurance claim.",
        "patient_id": "PT-1008",
        "steps": [
            (FAMILY, "Asks: “What is the status of the discharge?”",
             _say("What is the status of the discharge?", _opens("main", "discharge_coordination", "Discharge coordination"))),
            (STAFF, "The discharge coordinator accepts and sees what is outstanding", _accept("main")),
            (STAFF, "Replies to the family", _reply("main", "I am looking after your discharge. The doctor's approval and the final bill are still open. I am following up both.")),
            (STAFF, "The doctor reviews and approves the discharge summary", _approve_summary),
            (STAFF, "Hands the request to Billing for the final bill", _reassign("main", "Billing", "Summary approved. Please finalise the bill.")),
            (STAFF, "The billing coordinator accepts", _accept("main")),
            (STAFF, "Replies to the family", _reply("main", "Your final bill is ready at the billing desk. The claim goes to the insurer with your discharge summary today.")),
            (STAFF, "Marks the request resolved", _resolve("main", "Summary approved, final bill ready (synthetic).")),
            (FAMILY, "Confirms: “yes”", _confirm("main")),
            (FAMILY, "Asks: “Can I get a copy of the discharge summary?”", _say("Can I get a copy of the discharge summary?", _shows_summary)),
            (SUPERVISOR, "Reviews the request, its audit trail and the figures",
             _oversight("main", "handoff.created", "handoff.accepted", "human.replied", "handoff.reassigned", "handoff.resolved")),
        ]},
    "escalation": {
        "title": "Nobody picked it up: escalation and the supervisor",
        "summary": "An insurance request sent before the desk opened was missed. AskNone escalated it by itself; the supervisor puts one person on it.",
        "patient_id": "PT-1001", "existing": "synthetic.unanswered_request",
        "steps": [
            (SUPERVISOR, "Opens the overdue request", _supervisor_finds),
            (SUPERVISOR, "Reassigns it to the insurance desk",
             _supervisor_reassigns("main", "TPA & pre-authorisation desk", "Missed this morning. Please take it now and update the family.")),
            (STAFF, "The insurance coordinator on duty accepts", _accept("main")),
            (STAFF, "Replies to the family", _reply("main", "I am sorry nobody answered you this morning. I have your request now and I am calling the TPA.")),
            (STAFF, "Marks the request resolved", _resolve("main", "TPA contacted; the insurer's answer is expected today (synthetic).")),
            (FAMILY, "Confirms: “yes”", _confirm("main")),
            (SUPERVISOR, "Reviews the audit trail: target missed, escalated, reassigned, resolved",
             _oversight("main", "handoff.created", "handoff.sla_breached", "handoff.escalated", "handoff.reassigned", "handoff.accepted", "handoff.resolved")),
        ]},
    "emergency": {
        "title": "Danger signs while a person owns the chat",
        "summary": "Emergency rules are fixed code, not the AI, and they still run while a staff member is handling the conversation.",
        "patient_id": "PT-1002",
        "steps": [
            (FAMILY, "Asks for a person", _say("I'd like to talk to a human", _opens("main", "human_requested"))),
            (STAFF, "The on-duty coordinator accepts", _accept("main")),
            (FAMILY, "Writes: “My father has severe chest pain and cannot breathe”", _say("My father has severe chest pain and cannot breathe", _emergency)),
            (STAFF, "The rapid response doctor accepts the urgent request", _accept("urgent")),
            (STAFF, "The doctor writes in the chat", _reply("urgent", "This is the rapid response team. We are on our way to you now.")),
            (SUPERVISOR, "Sees the urgent request at once", _oversight("urgent", "handoff.created", "handoff.accepted", "human.replied")),
        ]},
}


# ---------------------------------------------------------------------------------------------------------------- the operator's service
class DemoControl:
    def __init__(self, store, patient_auth, staff_auth, access):
        if not public_demo.requested() or access is None or not access.operator:
            raise DemoForbidden("The demo controls need an operator account on the hosted demo.")
        self.epoch = public_demo._marked(store.db_path).get(public_demo.RESET_KEY)
        self.store, self.patient_auth, self.staff_auth, self.access = store, patient_auth, staff_auth, access
        self.actor = f"demo-operator:{access.username}"
        with store.connect() as con:
            con.execute("""CREATE TABLE IF NOT EXISTS demo_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, scenario TEXT NOT NULL, patient_id TEXT NOT NULL,
                conversation_id TEXT NOT NULL, requests_json TEXT NOT NULL DEFAULT '{}', step INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'READY', log_json TEXT NOT NULL DEFAULT '[]', started_by TEXT NOT NULL, updated_at TEXT NOT NULL)""")

    # -------------------------------------------------------------- sessions: the ordinary one-time-code flow, typed by the operator's hand
    def _session(self, kind, ident, auth, request, read, verify):
        key = (str(self.store.db_path), self.epoch, kind, ident)
        if auth.authenticate(_SESSIONS.get(key)) is None:
            out = request()
            _need(out == "sent", "A code for this person was issued less than a minute ago. Wait a minute and try again.")
            status, token = verify(read())
            _need(status == "ok", f"sign-in failed ({status})")
            _SESSIONS[key] = token
        return _SESSIONS[key]

    def family_token(self, scenario) -> str:
        """The session of whoever writes in this scenario: the patient, or the relative with their own number."""
        sc = SCENARIOS[scenario]
        return self.patient_token(sc["patient_id"], sc.get("phone"))

    def patient_token(self, patient_id, phone=None) -> str:
        phone, auth = phone or PHONES[patient_id], self.patient_auth

        def verify(code):
            out = auth.verify_code(phone, code)
            return out.status, out.token
        return self._session("patient", phone, auth, lambda: auth.request_code(phone).status, lambda: otp.dev_last_code(phone), verify)

    def staff_token(self, staff_id) -> str:
        auth = self.staff_auth
        return self._session("staff", staff_id, auth, lambda: auth.request_code(staff_id), lambda: staff_service.dev_last_code(staff_id),
                             lambda code: auth.verify_code(staff_id, code))

    def supervisor_id(self) -> str:
        return next(a.staff_id for a in self.staff_auth.list_accounts() if "supervisor" in a.roles)

    def staff_codes(self) -> list:
        """Unexpired staff codes for the operator's panel. Patient codes come from auth.otp.demo_recent_codes."""
        return staff_service.demo_recent_codes()

    # -------------------------------------------------------------- runs
    def current(self):
        with self.store.connect(False) as con:
            row = con.execute("SELECT * FROM demo_runs ORDER BY id DESC LIMIT 1").fetchone()
        return dict(row) if row else None

    def start(self, scenario: str) -> int:
        pid = SCENARIOS[scenario]["patient_id"]
        ids = {}
        if SCENARIOS[scenario].get("existing"):                    # a request that was already waiting when the demo began
            with self.store.connect(False) as con:
                h = con.execute("SELECT h.id, h.conversation_id, h.status FROM audit_events a JOIN handoffs h ON h.id=a.handoff_id WHERE a.event_type=? AND a.patient_id=?",
                                (SCENARIOS[scenario]["existing"], pid)).fetchone()
            _need(h and h["status"] == "PENDING", "This request has already been dealt with. Reset the hospital to play this scenario again.")
            conv, ids = h["conversation_id"], {"main": h["id"]}
        else:
            conv = PatientScope(self.patient_auth, self.store, self.family_token(scenario)).new_conversation_with_context()
        with self.store.connect() as con:
            con.execute("UPDATE demo_runs SET status='STOPPED' WHERE status IN ('READY','WORKING','FAILED')")
            run = con.execute("INSERT INTO demo_runs(scenario,patient_id,conversation_id,requests_json,started_by,updated_at) VALUES(?,?,?,?,?,?)",
                              (scenario, pid, conv, json.dumps(ids), self.access.username, _now())).lastrowid
        self.store.audit(pid, conv, None, self.actor, "demo.scenario_started", {"scenario": scenario, "run": run, "simulated": True})
        return run

    def advance(self, run_id: int, step: int) -> dict:
        """Run step `step` of a run. A double tap, or a second operator, cannot run the same step twice."""
        with self.store.connect() as con:
            got = con.execute("UPDATE demo_runs SET status='WORKING', updated_at=? WHERE id=? AND step=? AND status IN ('READY','FAILED')",
                              (_now(), run_id, step)).rowcount
            row = con.execute("SELECT * FROM demo_runs WHERE id=?", (run_id,)).fetchone()
        if not got:
            return dict(row)
        steps, run, log = SCENARIOS[row["scenario"]]["steps"], _Run(self, row), json.loads(row["log_json"])
        who, title, act = steps[step]
        try:
            detail, ok = act(run), True
        except (StepFailed, PermissionError) as exc:
            detail, ok = str(exc) or exc.__class__.__name__, False
        except Exception as exc:                                   # an unexpected fault is shown as a failed step, by class name only
            detail, ok = f"internal error ({exc.__class__.__name__})", False
        log = [x for x in log if x["step"] != step] + [{"step": step, "ok": ok, "detail": detail}]
        status = "FAILED" if not ok else "DONE" if step + 1 == len(steps) else "READY"
        with self.store.connect() as con:
            con.execute("UPDATE demo_runs SET status=?, step=?, requests_json=?, log_json=?, updated_at=? WHERE id=?",
                        (status, step + ok, json.dumps(run.ids), json.dumps(log), _now(), run_id))
        self.store.audit(run.patient_id, run.conversation_id, None, self.actor, "demo.step",
                         {"scenario": row["scenario"], "run": run_id, "step": step + 1, "as": who, "ok": ok, "simulated": True})
        return self.current()

    def next_staff_id(self, run):
        """Who the staff tab should be signed in as for the request this run is about."""
        ids = json.loads(run["requests_json"])
        if not ids:
            return None
        h = self.store.get_handoff(ids.get("urgent") or ids["main"])
        return h.get("accepted_by_id") or h.get("assigned_staff_id")

    def reset(self) -> str:
        spec = public_demo.reset(actor=self.actor)
        _SESSIONS.clear()
        return spec


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
