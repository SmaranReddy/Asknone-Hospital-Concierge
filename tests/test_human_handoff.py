"""Spec section 4: human-in-the-loop. Trigger -> right person -> full context -> human resolves -> follow-through -> closed and logged."""
import threading
from datetime import timedelta

from asknone_hospital.storage import Store
from asknone_hospital.constants import ESCALATION_CHAIN
from tests.helpers import Base, T0


class TakeoverFlow(Base):
    def test_full_takeover_reply_resolve_and_ai_resumes(self):
        self.send("Hello")
        r = self.human_request(now=T0)
        hid = r["handoff_id"]
        h = self.handoff(r)
        self.assertEqual(h["status"], "PENDING")
        self.assertEqual(self.store.get_conversation(self.conv)["owner_mode"], "AI")   # routing != takeover
        self.assertIn(hid, [x["id"] for x in self.store.list_handoffs(["PENDING"])])    # staff console queue

        self.assertTrue(self.store.accept_handoff(hid, "Asha (staff)", now=T0))
        self.assertEqual(self.store.get_conversation(self.conv)["owner_mode"], "HUMAN")
        n_ai = self.senders().count("assistant")
        blocked = self.send("Any news?")
        self.assertEqual(blocked["status"], "HUMAN_ACTIVE")
        self.assertIsNone(blocked["reply"])
        self.assertEqual(self.senders().count("assistant"), n_ai, "AI must stay silent while a human owns the thread")

        self.assertTrue(self.store.human_reply(hid, "Asha (staff)", "I am looking into it now."))
        last = self.store.list_messages(self.conv)[-1]
        self.assertEqual((last["sender"], last["body"]), ("human", "I am looking into it now."))

        self.assertTrue(self.store.resolve_handoff(hid, "Asha (staff)", "Booked for Monday"))
        self.assertEqual(self.store.get_conversation(self.conv)["owner_mode"], "AI")
        self.assertEqual(self.handoff(r)["status"], "RESOLVED")
        self.assertIn("resolved", self.store.list_messages(self.conv)[-1]["body"].lower())   # patient is told
        self.assertEqual(self.send("What is my insurance status?")["status"], "INSURANCE_STATUS")

    def test_return_to_ai_keeps_issue_open_and_owned(self):
        r = self.human_request()
        hid = r["handoff_id"]
        self.store.accept_handoff(hid, "Asha")
        self.assertTrue(self.store.return_to_ai(hid, "Asha", "back to you"))
        h = self.handoff(r)
        self.assertEqual(h["status"], "RETURNED_TO_AI")
        self.assertEqual(h["accepted_by"], "Asha")
        self.assertIn(hid, [x["id"] for x in self.store.list_handoffs(["RETURNED_TO_AI"])])
        self.assertEqual(self.store.get_conversation(self.conv)["owner_mode"], "AI")
        self.assertEqual(self.send("What is my insurance status?")["status"], "INSURANCE_STATUS")  # AI resumed only after return
        self.assertTrue(self.store.resolve_handoff(hid, "Asha", "done"))                          # still resolvable later

    def test_accepting_does_not_close_the_issue(self):
        r = self.human_request(now=T0)
        self.store.accept_handoff(r["handoff_id"], "Asha", now=T0)
        open_ids = [h["id"] for h in self.store.list_handoffs(["PENDING", "HUMAN_ACTIVE", "RETURNED_TO_AI"])]
        self.assertIn(r["handoff_id"], open_ids)
        self.assertIsNone(self.handoff(r)["resolved_at"])

    def test_repeated_accept_and_invalid_transitions(self):
        r = self.human_request()
        hid = r["handoff_id"]
        self.assertFalse(self.store.resolve_handoff(hid, "Asha"), "cannot resolve a PENDING handoff")
        self.assertFalse(self.store.return_to_ai(hid, "Asha"))
        self.assertFalse(self.store.human_reply(hid, "Asha", "hi"))
        self.assertFalse(self.store.accept_handoff(hid, ""), "blank reviewer rejected")
        self.assertTrue(self.store.accept_handoff(hid, "Asha"))
        self.assertFalse(self.store.accept_handoff(hid, "Bala"))
        self.assertEqual(self.handoff(r)["accepted_by"], "Asha")
        self.assertTrue(self.store.resolve_handoff(hid, "Asha"))
        self.assertFalse(self.store.resolve_handoff(hid, "Asha"), "cannot resolve twice")
        self.assertFalse(self.store.human_reply(hid, "Asha", "late"))
        self.assertFalse(self.store.reopen_handoff("HN-DOESNOTEXIST"))

    def test_only_owner_can_reply_resolve_or_return(self):
        r = self.human_request()
        hid = r["handoff_id"]
        self.store.accept_handoff(hid, "Asha")
        self.assertFalse(self.store.human_reply(hid, "Bala", "I will take this"))
        self.assertIn("owned by Asha", self.store.last_error)
        self.assertFalse(self.store.resolve_handoff(hid, "Bala"))
        self.assertFalse(self.store.return_to_ai(hid, "Bala"))
        self.assertEqual(self.handoff(r)["status"], "HUMAN_ACTIVE")

    def test_duplicate_reply_is_ignored(self):
        r = self.human_request()
        hid = r["handoff_id"]
        self.store.accept_handoff(hid, "Asha")
        self.assertTrue(self.store.human_reply(hid, "Asha", "Same text"))
        self.assertFalse(self.store.human_reply(hid, "Asha", "Same text"))   # double click
        self.assertEqual(self.senders().count("human"), 1)
        self.assertFalse(self.store.human_reply(hid, "Asha", "   "))

    def test_simultaneous_acceptance_exactly_one_winner(self):
        r = self.human_request()
        hid = r["handoff_id"]
        results, barrier = [], threading.Barrier(6)

        def worker(name):
            s = Store(self.db)
            barrier.wait()
            results.append((name, s.accept_handoff(hid, name)))

        ts = [threading.Thread(target=worker, args=(f"staff{i}",)) for i in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        winners = [n for n, ok in results if ok]
        self.assertEqual(len(winners), 1, results)
        self.assertEqual(self.handoff(r)["accepted_by"], winners[0])
        self.assertEqual(self.events(hid).count("handoff.accepted"), 1)

    def test_simultaneous_patient_requests_create_one_handoff(self):
        barrier = threading.Barrier(5)
        ids = []

        def worker():
            s = Store(self.db)
            from asknone_hospital.agent import handle_message
            barrier.wait()
            ids.append(handle_message(s, s.get_patient(self.pid), self.conv, "I want to talk to a human")["handoff_id"])

        ts = [threading.Thread(target=worker) for _ in range(5)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(set(ids)), 1)
        self.assertEqual(len([h for h in self.store.list_handoffs() if h["handoff_type"] == "human_requested"]), 1)

    def test_ai_cannot_write_into_human_owned_conversation(self):
        r = self.human_request()
        self.store.accept_handoff(r["handoff_id"], "Asha")
        self.assertFalse(self.store.append_message(self.conv, "assistant", "I am the AI and I am talking over staff"))
        self.assertNotIn("talking over staff", self.text())
        self.assertIn("assistant.blocked_human_active", [e["event_type"] for e in self.store.list_audit(50)])

    def test_human_messages_are_not_attributed_to_ai(self):
        r = self.human_request()
        hid = r["handoff_id"]
        self.store.accept_handoff(hid, "Asha")
        self.store.human_reply(hid, "Asha", "Hello, this is Asha.")
        msg = [m for m in self.store.list_messages(self.conv) if m["body"] == "Hello, this is Asha."][0]
        self.assertEqual(msg["sender"], "human")
        ev = [e for e in self.store.list_audit(100, handoff_id=hid) if e["event_type"] == "human.replied"][0]
        self.assertEqual(ev["actor"], "Asha")

    def test_approval_of_a_draft_is_not_takeover(self):
        r = self.human_request()
        cid = self.store.upsert_draft(self.pid, "plan_summary", "draft text")
        self.assertTrue(self.store.review_content(cid, "Dr. Demo", "approve"))
        self.assertEqual(self.store.get_conversation(self.conv)["owner_mode"], "AI")
        self.assertEqual(self.handoff(r)["status"], "PENDING")
        self.assertFalse(self.store.review_content(cid, "Dr. Demo", "approve"), "already reviewed")
        # and takeover is not approval: accepting a handoff leaves drafts untouched
        cid2 = self.store.upsert_draft(self.pid, "family_update", "another draft")
        self.store.accept_handoff(r["handoff_id"], "Asha")
        self.assertEqual(self.store.list_content(self.pid, "family_update", "DRAFT")[0]["id"], cid2)

    def test_conversation_stays_human_until_every_active_handoff_is_closed(self):
        a = self.human_request()
        b = self.send("I have a complaint, nobody called me back")
        self.assertNotEqual(a["handoff_id"], b["handoff_id"])
        self.store.accept_handoff(a["handoff_id"], "Asha")
        self.store.accept_handoff(b["handoff_id"], "Bala")
        self.store.resolve_handoff(a["handoff_id"], "Asha")
        self.assertEqual(self.store.get_conversation(self.conv)["owner_mode"], "HUMAN")   # Bala still owns it
        self.store.resolve_handoff(b["handoff_id"], "Bala")
        self.assertEqual(self.store.get_conversation(self.conv)["owner_mode"], "AI")


class AccountabilityAndLoopClosure(Base):
    def test_sla_breach_escalates_up_the_chain_and_notifies_patient(self):
        r = self.human_request(now=T0)                                  # accept SLA 30 min
        hid = r["handoff_id"]
        self.assertEqual(self.store.escalate_overdue(T0 + timedelta(minutes=10)), [])
        self.assertEqual(self.store.escalate_overdue(T0 + timedelta(minutes=31)), [hid])
        h = self.handoff(r)
        self.assertEqual((h["assigned_to"], h["escalation_level"], h["sla_breached"]), (ESCALATION_CHAIN[0], 1, 1))
        self.assertIn("taking longer than it should", self.store.list_messages(self.conv)[-1]["body"].lower())   # patient is told it was passed up
        self.store.escalate_overdue(T0 + timedelta(minutes=31 + 61))
        self.assertEqual(self.handoff(r)["assigned_to"], ESCALATION_CHAIN[1])
        self.store.escalate_overdue(T0 + timedelta(minutes=31 + 61 + 61))       # top of chain: still flagged, not lost
        self.assertEqual(self.handoff(r)["assigned_to"], ESCALATION_CHAIN[1])
        ev = self.events(hid)
        self.assertEqual(ev.count("handoff.escalated"), 2)
        self.assertGreaterEqual(ev.count("handoff.sla_breached"), 3)

    def test_accepted_but_unresolved_handoff_also_breaches_resolution_sla(self):
        r = self.human_request(now=T0)
        self.store.accept_handoff(r["handoff_id"], "Asha", now=T0)
        self.assertEqual(self.store.escalate_overdue(T0 + timedelta(minutes=60)), [])
        self.assertEqual(self.store.escalate_overdue(T0 + timedelta(minutes=481)), [r["handoff_id"]])
        self.assertEqual(self.handoff(r)["accepted_by"], "Asha", "owner is kept, escalation is added on top")

    def test_resolved_handoffs_never_escalate(self):
        r = self.human_request(now=T0)
        self.store.accept_handoff(r["handoff_id"], "Asha", now=T0)
        self.store.resolve_handoff(r["handoff_id"], "Asha", now=T0)
        self.assertEqual(self.store.escalate_overdue(T0 + timedelta(days=30)), [])

    def test_complaint_overdue_escalates_and_is_traceable(self):
        r = self.send("I made a complaint but nobody called back", now=T0)
        h = self.handoff(r)
        self.assertEqual(h["handoff_type"], "patient_complaint")
        self.assertTrue(h["assigned_person"])                           # named accountable person
        self.assertIn("complaint is logged", r["reply"])                 # acknowledged (no reference ID unless the customer asks)
        self.assertEqual(self.store.escalate_overdue(T0 + timedelta(hours=5)), [h["id"]])
        self.assertEqual(self.handoff(r)["assigned_to"], ESCALATION_CHAIN[0])

    def test_reassignment_is_recorded_and_returns_to_pending(self):
        r = self.human_request()
        hid = r["handoff_id"]
        self.store.accept_handoff(hid, "Asha")
        self.assertFalse(self.store.reassign_handoff(hid, "", "supervisor"))
        self.assertTrue(self.store.reassign_handoff(hid, "Insurance desk / admission desk", "supervisor", "wrong team"))
        h = self.handoff(r)
        self.assertEqual((h["status"], h["assigned_to"], h["accepted_by"]), ("PENDING", "Insurance desk / admission desk", None))
        self.assertEqual(self.store.get_conversation(self.conv)["owner_mode"], "AI")   # needs a new acceptance
        ev = [e for e in self.store.list_audit(50, handoff_id=hid) if e["event_type"] == "handoff.reassigned"][0]
        self.assertIn("Insurance desk", ev["details"])
        self.assertIn("Asha", ev["details"])

    def test_resolution_requires_patient_confirmation_and_can_be_reopened(self):
        r = self.human_request(now=T0)
        hid = r["handoff_id"]
        self.store.accept_handoff(hid, "Asha", now=T0)
        self.store.resolve_handoff(hid, "Asha", "Called the family", now=T0)
        self.assertIsNone(self.handoff(r)["confirmed_at"])
        no = self.send("no, nothing has happened", now=T0)
        self.assertEqual(no["status"], "REQUEST_REOPENED")
        h = self.handoff(r)
        self.assertEqual((h["status"], h["priority"], h["reopened_count"], h["resolved_at"]), ("PENDING", "HIGH", 1, None))
        self.store.accept_handoff(hid, "Asha", now=T0)
        self.store.resolve_handoff(hid, "Asha", "Fixed", now=T0)
        yes = self.send("yes thanks")
        self.assertEqual(yes["status"], "RESOLUTION_CONFIRMED")
        self.assertIsNotNone(self.handoff(r)["confirmed_at"])
        ev = self.events(hid)
        for e in ("handoff.created", "handoff.accepted", "handoff.resolved", "handoff.reopened", "handoff.confirmed_by_patient"):
            self.assertIn(e, ev)

    def test_only_short_answers_confirm_or_reopen_a_resolved_request(self):
        """Regression: any message starting with 'ok' confirmed the resolution (dropping the real question) and any message starting
        with 'still' reopened it."""
        r = self.human_request(now=T0)
        hid = r["handoff_id"]
        self.store.accept_handoff(hid, "Asha", now=T0)
        self.store.resolve_handoff(hid, "Asha", "done", now=T0)
        q = self.send("ok, what is my insurance status?")
        self.assertEqual(q["status"], "INSURANCE_STATUS")                     # answered, not swallowed as a confirmation
        self.assertIsNone(self.handoff(r)["confirmed_at"])
        w = self.send("still waiting for the insurance approval for 5 hours")
        self.assertEqual(w["status"], "INSURANCE_FOLLOWUP")
        self.assertEqual(self.handoff(r)["status"], "RESOLVED")               # an unrelated message must not reopen it
        self.assertEqual(self.send("yes")["status"], "RESOLUTION_CONFIRMED")  # a plain 'yes' still closes the loop

    def test_status_query_shows_what_where_and_when_in_plain_words(self):
        r = self.human_request(now=T0)
        self.store.accept_handoff(r["handoff_id"], "Asha", now=T0)
        self.store.return_to_ai(r["handoff_id"], "Asha")           # AI answers again; the issue is still open
        s = self.send("What is the status of my request?")
        self.assertEqual(s["status"], "STATUS_CHECK")
        for needle in ("Request to talk to a person", "I'm here if you need anything meanwhile", "expected by"):
            self.assertIn(needle, s["reply"])
        for jargon in (r["handoff_id"], "RETURNED_TO_AI", "Asha", "UTC"):
            self.assertNotIn(jargon, s["reply"])                      # no IDs, status codes, staff names or UTC times

    def test_status_query_with_no_open_requests_says_so(self):
        self.assertIn("no open requests", self.send("Any update on my request?")["reply"].lower())

    def test_full_context_reaches_the_human(self):
        self.send("I want a cardiology appointment")
        self.send("My insurance is from my employer")
        r = self.human_request(now=T0)
        h = self.handoff(r)
        s = h["summary"]
        for needle in ("Aditi Menon", "PT-1001", "Journey stage: 5/8", "Admission and insurance approval", "Rohan Menon",
                       "Reason for escalation", "Recommended next step", "Accountable:", "Response due:", "Cardiology",
                       "employer-provided", "I'd like to talk to a human", "Cashless pre-approval pending"):
            self.assertIn(needle, s)
        self.assertGreaterEqual(len(h["transcript"]), 6)                # full transcript, both sides
        self.assertEqual(h["stage"], 5)
        self.assertTrue(h["due_at"] and h["assigned_person"])
        self.assertEqual(h["records"]["insurance_status"], "Cashless pre-approval pending")

    def test_summary_never_invents_facts(self):
        r, conv = self.talk("PT-1005", "I'd like to talk to a human")
        s = self.handoff(r)["summary"]
        self.assertNotIn("₹", s)                                        # no estimate/bill exists for this patient
        self.assertNotIn("Cashless", s)
        self.assertIn("I'd like to talk to a human", s)
        self.assertNotIn("Reported by patient/family", s)               # nothing was reported in chat

    def test_patient_message_during_takeover_reaches_every_open_handoff_transcript(self):
        r = self.human_request()
        self.store.accept_handoff(r["handoff_id"], "Asha")
        self.send("I am at the admission desk now")
        self.assertIn("admission desk now", " ".join(m["body"] for m in self.handoff(r)["transcript"]))

    def test_audit_trail_records_every_transition_in_order(self):
        r = self.human_request()
        hid = r["handoff_id"]
        self.store.accept_handoff(hid, "Asha")
        self.store.human_reply(hid, "Asha", "hello")
        self.store.return_to_ai(hid, "Asha")
        self.store.accept_handoff(hid, "Asha")
        self.store.resolve_handoff(hid, "Asha", "ok")
        ev = self.events(hid)
        self.assertEqual([e for e in ev if e.startswith(("handoff.", "human."))],
                         ["handoff.created", "handoff.accepted", "human.replied", "handoff.returned_to_ai", "handoff.retaken", "handoff.resolved"])

    def test_duplicate_requests_do_not_create_duplicate_actions(self):
        a = self.human_request()
        b = self.human_request()
        self.assertEqual(a["handoff_id"], b["handoff_id"])
        self.assertIn("already with the team", b["reply"])
        self.assertIn("handoff.duplicate_suppressed", self.events(a["handoff_id"]))

    def test_unanswered_system_event_handoff_is_not_lost(self):
        from asknone_hospital.workflow import raise_system_event
        h, created = raise_system_event(self.store, "PT-1002", "critical_result", "potassium flagged critical by lab feed", T0)
        self.assertTrue(created)
        self.assertEqual((h["priority"], h["assigned_to"]), ("URGENT", "Consulting doctor"))
        self.assertEqual(self.store.escalate_overdue(T0 + timedelta(minutes=6)), [h["id"]])
        self.assertIn("simulated system event", h["summary"])
