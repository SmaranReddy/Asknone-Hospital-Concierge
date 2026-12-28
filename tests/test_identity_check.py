"""The member ID and date of birth check in the chat (ADR-018): what an unconfirmed session can never see, and how it is passed or locked.
Since 22 Dec 2026 a signed-in patient is never asked (their own session is proof enough), so these tests run as an attendant with
view_record, the one session kind the check still applies to."""
import json
import os
import re
import sqlite3
from datetime import date
from unittest import mock

from asknone_hospital import agent, llm_client, pilot_log
from asknone_hospital.auth import delegations, idcheck
from asknone_hospital.auth.identity import DEMO_ACCOUNTS, DemoRegistryResolver
from asknone_hospital.auth.scope import PatientScope
from asknone_hospital.auth.service import ID_ATTEMPTS, ID_ATTEMPTS_PER_HOUR
from asknone_hospital.seed import DEMO_PATIENTS
from tests.auth_helpers import confirm
from tests.test_patient_auth import A, ATTENDANT, PHONE_A, PHONE_B, AuthBase

ID = {a["patient_id"]: a["member_id"] for a in DEMO_ACCOUNTS}
DOB = {a["patient_id"]: a["birth_date"] for a in DEMO_ACCOUNTS}
RIGHT = f"It's {ID[A]} and 14 March 1980"


class Base(AuthBase):
    def delegation(self, pid=A):
        """One attendant delegation with view_record per patient: the session kind the check still applies to."""
        made = self.__dict__.setdefault("_delegations", {})
        if pid not in made:
            made[pid] = delegations.create_delegation(self.store, pid, ATTENDANT, "Rohan Menon (demo)", ("chat", "view_record"),
                                                      verified_by="Front desk (demo)", now=self.clock())
        return made[pid]

    def unconfirmed(self, pid=A):
        """A fresh session that has not passed the check yet (an attendant: a signed-in patient is never asked)."""
        return self.auth._issue_session(pid, "attendant", self.delegation(pid))

    def scope(self, phone=None):
        if phone is None:          # default: an attendant who may see the record, so the check applies
            phone = ATTENDANT
            self.delegation(A)
        s = PatientScope(self.auth, self.store, self.login(phone))
        return s, s.conversation_to_open()

    def raw(self):
        """Every value in the database, as text."""
        con = sqlite3.connect(self.db)
        try:
            tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            return "\n".join(str(row) for t in tables for row in con.execute(f"SELECT * FROM {t}"))
        finally:
            con.close()


class Passing(Base):
    def test_the_agent_asks_then_answers_the_original_question(self):
        s, conv = self.scope()
        out = s.send_message(conv, "What is my bill so far?")
        self.assertEqual(out["status"], "IDENTITY_CHECK")
        self.assertIn("member ID and date of birth", out["reply"])
        self.assertIsNone(out["handoff_id"])
        self.assertFalse(s.requester_verified())
        self.assertEqual(s.send_message(conv, "What is my bill so far?")["status"], "IDENTITY_CHECK")       # asking again is not "you already asked"
        out = s.send_message(conv, RIGHT)
        self.assertTrue(out["reply"].startswith("Thank you. "), out["reply"])
        self.assertNotEqual(out["status"], "IDENTITY_CHECK")
        self.assertIn("₹", out["reply"])
        self.assertTrue(s.requester_verified())
        self.assertNotIn(s.send_message(conv, "What is my insurance status?")["status"], ("IDENTITY_CHECK", "IDENTITY_VERIFICATION"))   # asked once per session

    def test_the_details_can_come_in_two_messages_and_in_any_order(self):
        for first, second, missing in ((ID[A], "14/03/1980", "date of birth"), ("March 14, 1980", ID[A].replace("-", " ").lower(), "member ID")):
            s, conv = self.scope()
            s.send_message(conv, "What is my insurance status?")
            out = s.send_message(conv, first)
            self.assertEqual(out["status"], "IDENTITY_CHECK")
            self.assertIn(missing, out["reply"])
            self.assertIn("Thank you.", s.send_message(conv, second)["reply"])
            self.clock.advance(minutes=2)

    def test_details_and_question_in_the_first_message(self):
        s, conv = self.scope()
        out = s.send_message(conv, f"My member ID is {ID[A]}, born 14-03-1980. What is my bill so far?")
        self.assertIn("₹", out["reply"])

    def test_details_alone_are_confirmed_warmly(self):
        s, conv = self.scope()
        self.assertEqual(s.send_message(conv, f"{ID[A]}, 14.03.1980")["status"], "IDENTITY_CONFIRMED")

    def test_an_id_sent_unasked_then_the_date_alone(self):
        s, conv = self.scope()
        self.assertIn("date of birth", s.send_message(conv, ID[A])["reply"])
        self.assertEqual(s.send_message(conv, "14/03/1980")["status"], "IDENTITY_CONFIRMED")

    def test_the_check_works_while_a_person_owns_the_chat(self):
        s, conv = self.scope()
        h = s.send_message(conv, "I'd like to talk to a human")["handoff_id"]
        self.store.accept_handoff(h, "Demo coordinator")
        self.clock.advance(minutes=2)
        s, conv = self.scope()
        self.assertTrue(s.earlier_hidden(conv))
        self.assertEqual(s.send_message(conv, "any update?")["status"], "HUMAN_ACTIVE")
        self.assertIn("IDENTITY NOT CONFIRMED", self.store.get_handoff(h)["summary"])
        s.send_message(conv, ID[A])
        self.assertIn("date of birth", s.list_messages(conv)[-1]["body"])
        s.send_message(conv, "14/03/1980")
        self.assertEqual(s.list_messages(conv)[-1]["body"], "Thank you.")
        self.assertFalse(s.earlier_hidden(conv))
        self.assertNotIn("IDENTITY NOT CONFIRMED", self.store.get_handoff(h)["summary"])
        self.assertEqual(self.store.get_conversation(conv)["owner_mode"], "HUMAN")

    def test_a_request_raised_before_the_check_can_still_be_closed(self):
        s, conv = self.scope()
        h = s.send_message(conv, "I'd like to talk to a human")["handoff_id"]
        self.store.accept_handoff(h, "Demo coordinator")
        self.store.resolve_handoff(h, "Demo coordinator", "Sorted")
        self.assertEqual(s.get_context(conv).get("awaiting_confirmation"), h)
        s.send_message(conv, "yes")
        self.assertTrue(self.store.get_handoff(h)["confirmed_at"])

    def test_booking_waits_for_the_check_and_then_goes_on(self):
        s, conv = self.scope()
        self.assertEqual(s.send_message(conv, "I'd like to book an appointment with a cardiologist")["status"], "IDENTITY_CHECK")
        self.assertTrue(s.send_message(conv, RIGHT)["status"].startswith("APPOINTMENT"))

    def test_open_questions_need_no_id(self):
        s, conv = self.scope()
        for text in ("Hello", "What are the visiting hours?", "I'd like to talk to a human", "How much is an MRI?", "I want to complain about the noise"):
            self.assertNotIn(s.send_message(conv, text)["status"], ("IDENTITY_CHECK", "IDENTITY_VERIFICATION"), text)

    def test_why_wait_and_no_card(self):
        s, conv = self.scope()
        s.send_message(conv, "What is my bill so far?")
        self.assertIn("right person", s.send_message(conv, "why do you need that?")["reply"])
        self.assertIn("Take your time", s.send_message(conv, "one moment, let me find it")["reply"])
        out = s.send_message(conv, "I don't have my card with me")
        self.assertEqual(out["status"], "IDENTITY_VERIFICATION")
        self.assertEqual(self.store.get_handoff(out["handoff_id"])["handoff_type"], "identity_verification")

    def test_hindi(self):
        s, conv = self.scope()
        self.assertIn("मेंबर आईडी", s.send_message(conv, "मेरा बिल कितना है?")["reply"])
        self.assertIn("धन्यवाद", s.send_message(conv, f"{ID[A]} 14/03/1980")["reply"])


class Refusing(Base):
    def test_a_wrong_answer_never_says_which_part_was_wrong(self):
        replies = set()
        for text in (f"AN-0000-0000 and 14 March 1980", f"{ID[A]} and 15 March 1980", "AN-0000-0000 and 1 January 1990", f"{ID['PT-1002']} and {DOB['PT-1002']}"):
            s, conv = self.scope()
            s.send_message(conv, "What is my bill so far?")
            out = s.send_message(conv, text)
            self.assertEqual(out["status"], "IDENTITY_CHECK", text)       # includes another patient's own valid details
            self.assertFalse(s.requester_verified())
            replies.add(out["reply"])
            self.clock.advance(minutes=2)
        self.assertEqual(len(replies), 1)

    def test_three_wrong_answers_lock_the_session_even_for_the_right_one(self):
        s, conv = self.scope()
        s.send_message(conv, "What is my bill so far?")
        out = [s.send_message(conv, "AN-1111-2222 and 1 January 1990") for _ in range(ID_ATTEMPTS)][-1]
        self.assertEqual(out["status"], "IDENTITY_VERIFICATION")
        self.assertIn("IDENTITY NOT CONFIRMED", self.store.get_handoff(out["handoff_id"])["summary"])
        self.assertEqual(s.send_message(conv, RIGHT)["status"], "IDENTITY_VERIFICATION")
        self.assertFalse(s.requester_verified())
        self.assertNotIn("₹", s.send_message(conv, "What is my bill so far?")["reply"])

    def test_signing_in_again_does_not_buy_unlimited_guesses(self):
        for _ in range(ID_ATTEMPTS_PER_HOUR // 2):
            token = self.unconfirmed()
            for _ in range(2):
                self.auth.confirm_identity(token, "11112222", "1990-01-01")
        token = self.unconfirmed()
        self.assertEqual(self.auth.confirm_identity(token, idcheck.find(ID[A], True).member_digits, DOB[A]), "locked")
        self.clock.advance(hours=1, minutes=1)
        confirm(self.auth, self.unconfirmed())                    # and it opens again after an hour

    def test_the_check_belongs_to_the_session_not_the_conversation(self):
        s, conv = self.scope()
        s.send_message(conv, "What is my bill so far?")
        s.send_message(conv, RIGHT)
        s.send_message(conv, "I'd like to talk to a human")                                 # an open request in the earlier thread
        self.clock.advance(minutes=2)
        with self.store.connect() as con:                                                   # the first session was earlier, not in this same second
            for table in ("messages", "handoffs"):
                con.execute(f"UPDATE {table} SET created_at='2026-01-01T00:00:00+00:00'")
        s2, _ = self.scope()
        conv2 = conv                                                                        # continuing the earlier thread ("continue previous conversation")
        self.assertEqual(s2.list_messages(conv2), [])
        self.assertNotIn("topic", s2.get_context(conv2))
        self.assertEqual(s2.open_handoffs_for_conversation(conv2), [])                       # nor the earlier request
        h = s2.send_message(conv2, "I want to complain about the noise")["handoff_id"]
        self.assertEqual([x["id"] for x in s2.open_handoffs_for_conversation(conv2)], [h])   # their own request does show
        for text in ("What is my bill so far?", "What is my bill so far?", "say that again please"):
            out = s2.send_message(conv2, text)
            self.assertNotIn("₹", out["reply"], text)
        s2.send_message(conv2, RIGHT)
        self.assertGreater(len(s2.list_messages(conv2)), 6)                                 # the earlier thread is back once confirmed

    def test_no_details_on_record_means_nobody_can_pass(self):
        with mock.patch.object(DemoRegistryResolver, "identifiers", return_value=None):
            s, conv = self.scope()
            self.assertEqual(s.send_message(conv, "What is my bill so far?")["status"], "IDENTITY_VERIFICATION")

    def test_a_chat_only_attendant_stays_out_with_the_right_details(self):
        delegations.create_delegation(self.store, A, ATTENDANT, "Rohan Menon (demo)", ("chat",), verified_by="Front desk (demo)", now=self.clock())
        s, conv = self.scope(ATTENDANT)
        s.send_message(conv, "What is the bill?")
        out = s.send_message(conv, f"{RIGHT}, what is the bill?")
        self.assertNotIn("₹", out["reply"])
        self.assertFalse(s.requester_verified())
        self.assertNotIn(ID[A], self.raw())

    def test_an_attendant_with_permission_is_asked_for_the_patients_details(self):
        delegations.create_delegation(self.store, A, ATTENDANT, "Rohan Menon (demo)", ("chat", "view_record"), verified_by="Front desk (demo)", now=self.clock())
        s, conv = self.scope(ATTENDANT)
        self.assertIn("the patient's member ID", s.send_message(conv, "What is the bill?")["reply"])
        out = s.send_message(conv, RIGHT)
        self.assertTrue(out["reply"].startswith("Thank you. "), out["reply"])


class Emergencies(Base):
    def test_an_emergency_is_never_held_back(self):
        s, conv = self.scope()
        s.send_message(conv, "What is my bill so far?")
        for text in ("he has chest pain and can't breathe", f"{ID[A]} and 15 March 1980 but my chest pain is getting worse", f"{RIGHT}, and I can't breathe"):
            out = s.send_message(conv, text)
            self.assertEqual(out["status"], "URGENT_ESCALATION", text)
        s2, conv2 = self.scope(PHONE_B)
        for _ in range(ID_ATTEMPTS):
            s2.send_message(conv2, "AN-1111-2222 and 1 January 1990")
        self.assertEqual(s2.send_message(conv2, "I have chest pain")["status"], "URGENT_ESCALATION")


class NothingIsSwallowed(Base):
    """A symptom, a clinical question or a request for a person typed together with the ID is answered, whatever the check says."""
    CASES = (("I've also had a fever since last night", "SYMPTOM_ESCALATION"), ("but I'd rather talk to a person", None), ("should I stop my blood thinner before surgery?", None))

    def test_with_the_id_in_every_state(self):
        states = {"ok": f"{ID[A]}, 14 March 1980", "need_birth": ID[A], "need_member": "14 March 1980", "wrong": "AN-1111-2222, 1 January 1990", "locked": "AN-1111-2222, 1 January 1990"}
        for state, details in states.items():
            for words, status in self.CASES:
                with self.subTest(state=state, words=words):
                    self.clock.advance(hours=2)
                    s = PatientScope(self.auth, self.store, self.unconfirmed())
                    conv = self.store.create_conversation(A)
                    s.send_message(conv, "What is my bill so far?")
                    for _ in range(ID_ATTEMPTS if state == "locked" else 0):
                        s.send_message(conv, details)
                    out = s.send_message(conv, f"{details}. {words}")
                    self.assertNotIn(out["status"], ("IDENTITY_CHECK", "IDENTITY_CONFIRMED", "IDENTITY_VERIFICATION", "BILLING_INFORMATION"))
                    self.assertTrue(out["handoff_id"], out["reply"])
                    if status:
                        self.assertEqual(out["status"], status)
                    self.assertEqual(s.requester_verified(), state == "ok")
                    self.assertEqual("details are confirmed" in out["reply"], state == "ok")
                    self.assertEqual("₹" in s.send_message(conv, "What is my bill so far?")["reply"], state == "ok")

    def test_the_other_half_still_counts_afterwards(self):
        s, conv = self.scope()
        s.send_message(conv, "What is my bill so far?")
        s.send_message(conv, f"{ID[A]}. I've also had a fever since last night")
        self.assertIn("₹", s.send_message(conv, "14/03/1980")["reply"])

    def test_clinical_consent_and_treatment_questions_reach_staff_without_an_id(self):
        for intent in ("clinical_question", "consent", "treatment_decision", "symptom_report", "missed_medicine"):
            s = PatientScope(self.auth, self.store, self.unconfirmed())
            conv = self.store.create_conversation(A)
            with mock.patch.object(agent, "classify_intent", return_value=intent), mock.patch.dict(os.environ, {"ASKNONE_DEMO": "0"}):
                out = s.send_message(conv, "please help me with this")
            self.assertNotIn(out["status"], ("IDENTITY_CHECK", "IDENTITY_VERIFICATION"), intent)
            self.assertTrue(out["handoff_id"], intent)


class NothingLeaks(Base):
    def test_older_requests_and_staff_replies_stay_closed(self):
        conv = self.store.create_conversation(A)
        old = agent.handle_message(self.store, self.store.get_patient(A), conv, "I'd like to talk to a human")["handoff_id"]
        self.store.accept_handoff(old, "Demo coordinator")
        self.store.human_reply(old, "Demo coordinator", "SECRET-REPLY your claim was cut")
        with self.store.connect() as con:
            for table in ("messages", "handoffs"):
                con.execute(f"UPDATE {table} SET created_at='2026-01-01T00:00:00+00:00'")
        s, conv2 = self.scope()
        self.assertEqual(conv2, conv)
        self.assertIsNone(s.get_handoff(old))
        self.assertEqual(s.list_audit(), [])
        self.store.human_reply(old, "Demo coordinator", "Hello again")
        self.assertEqual([e["actor"] for e in s.list_audit()], ["Demo coordinator"])           # a reply on screen keeps its author's name
        confirm(self.auth, s._token)
        self.assertEqual((s.get_handoff(old)["id"], len(s.list_audit())), (old, 2))

    def test_no_handler_gives_record_values_before_the_check(self):
        texts = ("What is my bill so far?", "tell me about that", "is my MRI report ready", "when is my appointment", "which medicines am I on",
                 "what did the doctor say", "when can I go home", "what happens next", "remember I take the bus", "cancel my appointment", "who is my doctor")
        for demo_on in ("0", "1"):
            for n, p in enumerate(DEMO_PATIENTS, 1):
                pid = p["id"]
                self.clock.advance(minutes=2)
                secrets = self.secrets(self.store.get_patient(pid), self.store)
                self.assertTrue(secrets)
                with mock.patch.dict(os.environ, {"ASKNONE_DEMO": demo_on}):
                    s = PatientScope(self.auth, self.store, self.unconfirmed(pid))
                    conv = s.new_conversation_with_context()
                    for intent in agent.HANDLERS:
                        with mock.patch.object(agent, "classify_intent", return_value=intent):
                            self.clean(s.send_message(conv, "please tell me about it"), secrets, (demo_on, pid, intent))
                    for text in texts:
                        self.clean(s.send_message(conv, text), secrets, (demo_on, pid, text))
                    view = json.dumps([s.get_patient(), s.get_memory(), s.get_prep(), s.list_followups(), s.list_prescriptions(), s.patient_bookings(),
                                       s.previous_conversation(), s.list_handoffs(), s.conversation_audit(conv), s.get_context(conv), s.get_conversation(conv), s.list_audit(),
                                       s.open_handoffs_for_conversation(conv), *(s.get_handoff(h["id"]) for h in s.open_handoffs_for_conversation(conv))], default=str, ensure_ascii=False)
                    for secret in secrets:
                        self.assertNotIn(secret, view)

    def secrets(self, p, store):
        out = [p.get(k) for k in ("visit_date", "appointment_status", "insurance_status", "insurance_detail", "next_update", "journey_note", "bill_note", "last_doctor_update", "specialty", "stage_name")]
        out += [str(v) for f in (p.get("facts") or {}).values() for v in (f if isinstance(f, list) else [f]) if not isinstance(f, (bool, int))]
        out += [f"{p[k]:,}" for k in ("estimate_inr", "running_bill_inr") if p.get(k)]
        out += [r["medicine"] for r in store.list_prescriptions(p["id"])]
        for kind in ("plan_summary", "discharge_summary", "discharge_instructions", "family_update"):
            row = store.get_approved_content(p["id"], kind)
            out.append((row["body"] if row else "")[:60])
        return [x for x in out if x and len(str(x)) > 4]

    def clean(self, out, secrets, where):
        reply = re.sub(r"We have doctors in [^.]*\.", "", out["reply"] or "")          # the public list of every department
        self.assertEqual([x for x in secrets if str(x) in reply], [], (where, reply))

    def test_typed_details_are_never_stored_logged_or_sent_to_the_model(self):
        import anthropic
        import httpx
        bodies, logged = [], []

        def handler(request):
            bodies.append(request.content.decode("utf-8"))
            return httpx.Response(200, json={"id": "m", "type": "message", "role": "assistant", "model": "claude-haiku-5-5", "content": [{"type": "text", "text": "{}"}],
                                             "stop_reason": "end_turn", "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})

        def client(timeout):
            return anthropic.Anthropic(api_key="test-key-not-real", max_retries=0, timeout=timeout, http_client=httpx.Client(transport=httpx.MockTransport(handler)))

        s, conv = self.scope()
        llm_client.reset_status()
        with mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "1"}), mock.patch.object(llm_client, "make_client", client), \
                mock.patch.object(pilot_log, "record", lambda *a, **kw: logged.append(str(kw))):
            for text in ("I'm so worried, what is my bill so far?", "48270000 and 15/03/1980", f"sorry, {ID[A]}", "14th March 1980, thanks", "What is my insurance status?",
                         f"my ID was {ID[A]}, is that ok?"):
                s.send_message(conv, text)
        self.assertTrue(s.requester_verified())
        self.assertTrue(bodies and logged, "nothing was sent or logged, so this test proves nothing")
        for name, hay in (("db", self.raw()), ("model", "\n".join(bodies)), ("log", "\n".join(logged))):
            for secret in (ID[A], ID[A].replace("-", ""), "48271936", "4827-1936", "48270000", "1980-03-14", "14/03/1980", "15/03/1980", "14th March 1980"):
                self.assertNotIn(secret, hay, name)

    def test_the_details_are_not_in_the_record_or_the_prompt(self):
        s, _ = self.scope()
        confirm(self.auth, s._token)
        prompt = open(os.path.join(os.path.dirname(agent.__file__), "..", "prompts", "humanized_tone.md"), encoding="utf-8").read()
        for where in (json.dumps(s.get_patient(), default=str), prompt, self.raw()):
            self.assertFalse([v for v in (*ID.values(), *DOB.values()) if v in where])


class TurnedOff(Base):
    """ASKNONE_RELATIVE_ID_CHECK=off (the synthetic demo): a relative's own sign-in is enough. Everything else about their access stays."""
    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, {"ASKNONE_RELATIVE_ID_CHECK": "off", "ASKNONE_HANDOFF": "on_request", "ASKNONE_DEMO": "0", "ASKNONE_USE_LLM": "0"})
        p.start()
        self.addCleanup(p.stop)

    def test_a_relative_books_and_sees_the_record_without_being_asked(self):
        s, conv = self.scope()
        for text in ("hey i am having a stomach ace need an appointment", "no, another day", "yes", "What is my bill so far?", "What is my insurance status?", "when is my appointment"):
            out = s.send_message(conv, text)
            self.assertFalse(out["status"].startswith("IDENTITY"), (text, out["reply"]))
            self.assertNotRegex(out["reply"], "member ID|date of birth")
        self.assertEqual(len(self.store.patient_bookings(A)), 1)

    def test_other_patients_and_chat_only_relatives_stay_locked_out(self):
        s, conv = self.scope()
        other = next(p["name"] for p in DEMO_PATIENTS if p["id"] != A)
        self.assertIn(s.send_message(conv, f"what is {other}'s bill")["status"], ("OTHER_PATIENT", "PRIVACY_BLOCKED"))
        chat_only = delegations.create_delegation(self.store, A, "+12025550177", "Chat Only (demo)", ("chat",), verified_by="Front desk (demo)", now=self.clock())
        limited = PatientScope(self.auth, self.store, self.auth._issue_session(A, "attendant", chat_only))
        self.assertFalse(limited.requester_verified())
        self.assertNotIn("₹", limited.send_message(limited.conversation_to_open(), "What is the bill so far?")["reply"])


class Reading(Base):
    def test_dates_and_ids_people_type(self):
        for text in ("14/03/1980", "14-3-1980", "14.03.80", "14 03 1980", "14 March 1980", "14th of march, 1980", "March 14th 1980", "1980-03-14", "14 Mar '80", "03/14/1980"):
            self.assertEqual(idcheck.find(text, True).birth, "1980-03-14", text)
        for text in ("AN-4827-1936", "an 4827 1936", "AN48271936", "4827 1936", "४८२७ १९३६", "AN-4827-1936 14/03/1980"):
            self.assertEqual(idcheck.find(text, True).member_digits, "48271936", text)
        both = idcheck.find("AN-4827-1936 14/03/1980", False)
        self.assertEqual((both.birth, both.masked.split()), ("1980-03-14", ["••••-••36", "••/••/••••"]))
        self.assertEqual(idcheck.find("31/02/1980", True).birth, "invalid")

    def test_ordinary_messages_are_left_alone(self):
        for text in ("Book me for 14 March 2027", "My policy number is 88123456", "Call me on 9876543210", "the bill is 1,85,000"):
            self.assertEqual(idcheck.find(text, False).masked, text)
        self.assertEqual(idcheck.find("can I come on 14 March 2099?", True).masked, "can I come on 14 March 2099?")
        # The demo's clock is behind the computer's: a day still to come there is a wish for an appointment, not a wrong date of birth.
        for text in ("friday 18 dec 2026", "18/12/2026", "18/12", "friday 18 dec", "18-12-2026", "2026-12-18", "dec 18 2026", "18 12 2026", "18.12.2026", "friday 18-12-26", "wed 16 dec 9 30 am",
                     "16 17 18 dec not possible", "18-12-2026 or 19-12-2026"):
            found = idcheck.find(text, True, date(2026, 12, 15))
            self.assertEqual((found.birth, found.member_digits, found.masked), (None, None, text), text)
        mixed = idcheck.find("AN-4827-1936 14/03/1980 and friday 18-12-2026", True, date(2026, 12, 15))
        self.assertEqual((mixed.member_digits, mixed.birth), ("48271936", "1980-03-14"))
        self.assertIn("friday 18-12-2026", mixed.masked)

    def test_the_synthetic_birth_dates_match_the_recorded_ages(self):
        for p in DEMO_PATIENTS:
            y, m, d = map(int, DOB[p["id"]].split("-"))
            self.assertEqual(2026 - y - ((12, 12) < (m, d)), p["age"], p["id"])
        self.assertEqual(len(set(ID.values())), 8)
        self.assertTrue(all(re.fullmatch(r"AN-\d{4}-\d{4}", v) for v in ID.values()))
