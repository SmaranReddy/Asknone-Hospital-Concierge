"""Data ports, adapters and the second hospital (ADR-008).

Port contracts, fail-closed adapters, freshness, the governed patient view, "unavailable" vs "staff-entered" routing, ADR-003 D8
(no staff-entered structured billing/insurance fact), a second hospital configured with no code change, and tenant binding.
Synthetic patients only; the model is never called.
"""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from asknone_hospital import hospital_config as hc, ports, workflow
from asknone_hospital.agent import handle_message
from asknone_hospital.ports.contract import contract_problems
from asknone_hospital.storage import Store, TenantMismatch

from tests.auth_helpers import confirm
from tests.helpers import T0

HOSPITAL_B = os.path.join(os.path.dirname(__file__), "fixtures", "hospital_b", "manifest.json")
PID = "PT-1001"            # synthetic, stage 5, with insurance and billing values in the prototype record


def manifest(**domains):
    """The demo manifest with some data domains changed, e.g. manifest(insurance={"adapter": "unavailable"})."""
    with open(hc.DEFAULT_MANIFEST, encoding="utf-8") as fh:
        raw = json.load(fh)
    for name, change in domains.items():
        raw["data_domains"][name].update(change)
    return hc.from_dict(raw)


class _Raises:
    name = "raises"

    def read(self, domain, record):
        raise ConnectionError("sandbox down")


class _LeaksAnotherDomain:
    name = "leaks"

    def read(self, domain, record):
        return ports.DomainResult(domain, self.name, ports.AVAILABLE, (ports.Fact(domain, "journey_note", "x", "s", "v", None),))


class _FactsWhileUnavailable:
    name = "inconsistent"

    def read(self, domain, record):
        return ports.DomainResult(domain, self.name, ports.UNAVAILABLE,
                                  (ports.Fact(domain, ports.DOMAIN_FIELDS[domain]["columns"][0], "x", "s", "v", None),), reason="r")


class _Mutates:
    name = "mutates"

    def read(self, domain, record):
        record["insurance_status"] = "changed"
        return ports.DomainResult(domain, self.name, ports.UNAVAILABLE, reason="r")


class PortContract(unittest.TestCase):
    def test_every_shipped_adapter_passes_the_contract(self):
        for name, adapter in ports.ADAPTERS.items():
            self.assertEqual(contract_problems(adapter), [], name)

    def test_the_contract_catches_broken_adapters(self):
        self.assertTrue(any("raised ConnectionError" in p for p in contract_problems(_Raises())))
        self.assertTrue(any("outside its domain" in p for p in contract_problems(_LeaksAnotherDomain())))
        self.assertTrue(any("returned facts with status" in p for p in contract_problems(_FactsWhileUnavailable())))
        self.assertTrue(any("modified the input record" in p for p in contract_problems(_Mutates())))

    def test_prototype_record_facts_carry_provenance(self):
        r = ports.PrototypeRecordAdapter().read("billing", {"estimate_inr": 5, "updated_at": "2026-12-01T00:00:00+00:00", "facts": {}})
        self.assertEqual(r.status, ports.AVAILABLE)
        (fact,) = r.facts
        self.assertEqual((fact.field, fact.value, fact.source, fact.verification, fact.observed_at),
                         ("estimate_inr", 5, "asknone_prototype_record", "synthetic", "2026-12-01T00:00:00+00:00"))


class FailClosed(unittest.TestCase):
    def policy(self, adapter, max_age=None):
        return hc.DomainPolicy("insurance", adapter, "Insurance desk / admission desk", max_age)

    def test_adapter_errors_and_invalid_results_become_unavailable(self):
        record = {"insurance_status": "Approved (synthetic)", "facts": {}}
        for adapter in (_Raises(), _LeaksAnotherDomain(), _FactsWhileUnavailable()):
            r = ports.read_domain(self.policy(adapter.name), record, adapters={adapter.name: adapter})
            self.assertEqual((r.status, r.facts), (ports.UNAVAILABLE, ()), adapter.name)
            self.assertTrue(r.reason)
        r = ports.read_domain(self.policy("not_registered"), record)
        self.assertEqual(r.status, ports.UNAVAILABLE)

    def test_stale_or_undated_values_are_not_used(self):
        now = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
        fresh = {"insurance_status": "x", "updated_at": (now - timedelta(minutes=5)).isoformat(), "facts": {}}
        old = {**fresh, "updated_at": (now - timedelta(hours=3)).isoformat()}
        undated = {**fresh, "updated_at": None}
        self.assertEqual(ports.read_domain(self.policy("prototype_record", 60), fresh, now).status, ports.AVAILABLE)
        self.assertEqual(ports.read_domain(self.policy("prototype_record", 60), old, now).status, ports.STALE)
        self.assertEqual(ports.read_domain(self.policy("prototype_record", 60), undated, now).status, ports.STALE)
        self.assertEqual(ports.read_domain(self.policy("prototype_record", None), old, now).status, ports.AVAILABLE)


class _Db(unittest.TestCase):
    hospital = None

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.db")
        self.store = Store(self.db, hospital=self.hospital or hc.default())

    def tearDown(self):
        self.tmp.cleanup()

    def send(self, text, conv=None, pid=PID, now=T0):
        conv = conv or self.store.create_conversation(pid)
        return handle_message(self.store, self.store.get_patient(pid), conv, text, now=now), conv

    def handoff(self, r):
        return self.store.get_handoff(r["handoff_id"]) if r["handoff_id"] else None


class GovernedView(_Db):
    def test_view_blanks_unavailable_domains_without_touching_the_stored_record(self):
        raw = self.store.get_patient(PID)
        view = ports.governed_view(raw, manifest(insurance={"adapter": "unavailable"}))
        self.assertIsNone(view["insurance_status"])
        self.assertNotIn("insurance_missing_docs", view["facts"])
        self.assertEqual(view["estimate_inr"], raw["estimate_inr"])                       # billing still available
        self.assertEqual(view["data_domains"]["insurance"]["status"], ports.UNAVAILABLE)
        self.assertEqual(view["data_domains"]["billing"]["verification"], "synthetic")
        self.assertIsNotNone(self.store.get_patient(PID)["insurance_status"])              # stored record unchanged
        self.assertIsNotNone(raw["insurance_status"])

    def test_demo_view_equals_the_stored_record_for_port_backed_fields(self):
        raw = self.store.get_patient(PID)
        view = ports.governed_view(raw, hc.default())
        for domain, spec in ports.DOMAIN_FIELDS.items():
            for col in spec["columns"]:
                self.assertEqual(view[col], raw[col])
            for key in spec["facts"]:
                self.assertEqual(view["facts"].get(key), raw["facts"].get(key))

    def test_staff_brief_shows_data_sources(self):
        r, _ = self.send("I want to talk to a human")
        h = self.handoff(r)
        self.assertIn("Data sources: billing: available via prototype_record (synthetic", h["summary"])
        self.assertEqual(h["records"]["data_sources"]["insurance"]["adapter"], "prototype_record")


class UnavailableDomainInDemoHospital(_Db):
    """Same hospital, insurance switched to 'unavailable' by configuration only."""
    hospital = manifest(insurance={"adapter": "unavailable"})

    def test_question_is_stated_unavailable_and_routed_to_the_owner_team(self):
        stored = self.store.get_patient(PID)["insurance_status"]
        r, conv = self.send("What is the status of my insurance?")
        h = self.handoff(r)
        self.assertEqual(r["status"], "DATA_UNAVAILABLE")
        self.assertIn("I can't see your insurance status", r["reply"])
        self.assertNotIn(stored, r["reply"])
        self.assertEqual((h["handoff_type"], h["assigned_to"], h["status"]),
                         ("insurance_information_request", "Insurance desk / admission desk", "PENDING"))
        self.assertEqual(self.store.get_conversation(conv)["owner_mode"], "AI")             # creating never pauses the AI
        self.assertNotIn(stored, h["summary"])                                             # nor reaches the staff brief as a fact
        self.assertIn("insurance: unavailable via unavailable", h["summary"])

    def test_specific_escalations_still_route_without_showing_unavailable_data(self):
        stored = self.store.get_patient(PID)["insurance_status"]
        r, _ = self.send("My insurance claim was rejected")
        self.assertEqual(self.handoff(r)["handoff_type"], "insurance_escalation")
        self.assertIn("not available to me", r["reply"])
        self.assertNotIn(stored, r["reply"])

    def test_hindi_question_gets_the_hindi_unavailable_reply(self):
        for text in ("मेरा बीमा स्टेटस क्या है?", "mera insurance status kya hai?"):
            r, _ = self.send(text)
            self.assertEqual(r["status"], "DATA_UNAVAILABLE", text)
            self.assertIn("बीमा स्थिति नहीं देख सकता", r["reply"])


class SecondHospital(_Db):
    """A different (fictional) hospital, onboarded by manifest only: tests/fixtures/hospital_b/manifest.json."""
    hospital = hc.load(HOSPITAL_B)

    def test_clinical_urgent_symptom_and_complaint_routes_follow_the_manifest(self):
        cases = [("Should I stop my medicine?", "clinical_question", "Clinical team"),
                 ("My father has chest pain and can't breathe", "urgent_safety_escalation", "Emergency team"),
                 ("I have a fever and rash since yesterday", "symptom_report", "Ward desk"),          # stage 5 -> team_by_stage
                 ("I want to complain about the bill", "patient_complaint", "Billing office"),
                 ("I want to talk to a human", "human_requested", "Insurance cell")]                  # stage 5 owner
        for text, htype, team in cases:
            h = self.handoff(self.send(text)[0])
            self.assertEqual((h["handoff_type"], h["assigned_to"]), (htype, team), text)
            self.assertEqual(h["assigned_person"], self.hospital.contact_for(team))
            self.assertIn("(synthetic)", h["assigned_person"])

    def test_unavailable_insurance_and_staff_entered_billing(self):
        raw = self.store.get_patient(PID)
        r1, conv = self.send("What is the status of my insurance?")
        r2, _ = self.send("How much is my bill so far?", conv=conv)
        h1, h2 = self.handoff(r1), self.handoff(r2)
        self.assertEqual((r1["status"], h1["assigned_to"]), ("DATA_UNAVAILABLE", "Insurance cell"))
        self.assertEqual((r2["status"], h2["assigned_to"]), ("DATA_STAFF_TASK", "Billing office"))
        self.assertNotEqual(h1["id"], h2["id"])                                # one request per domain, not de-duplicated together
        self.assertIn("billing office gives you your estimate and bill directly", r2["reply"])
        self.assertNotIn(f"{raw['estimate_inr']:,}", r2["reply"])

    def test_staff_entered_billing_never_becomes_a_structured_fact(self):
        """ADR-003 D8: staff answer in free text; nothing they type is stored or shown as a billing fact."""
        r, conv = self.send("How much is my bill so far?")
        hid = r["handoff_id"]
        before = self.store.get_patient(PID)
        self.assertTrue(self.store.accept_handoff(hid, "Farah Ali (synthetic)", now=T0))
        self.assertTrue(self.store.human_reply(hid, "Farah Ali (synthetic)", "Your bill so far is Rs 1,11,111.", now=T0))
        after = self.store.get_patient(PID)
        for col in ports.DOMAIN_FIELDS["billing"]["columns"]:
            self.assertEqual(after[col], before[col])
        self.assertIsNone(ports.governed_view(after, self.hospital)["running_bill_inr"])
        self.assertNotIn("running_bill", json.dumps(self.store.get_memory(PID)))

    def test_patient_screens_see_only_what_the_ports_provide(self):
        """PatientScope is the patient UI's only data access: its record must be the governed view (no side-panel leak)."""
        from asknone_hospital.auth import runtime
        from asknone_hospital.auth.scope import PatientScope
        auth, err = runtime.build(self.store, {})
        self.assertIsNotNone(auth, err)
        scope = PatientScope(auth, self.store, confirm(auth, auth._issue_session(PID, "patient", None)))
        seen = scope.get_patient()
        self.assertIsNotNone(self.store.get_patient(PID)["insurance_status"])
        for domain, spec in ports.DOMAIN_FIELDS.items():
            for col in spec["columns"]:
                self.assertIsNone(seen[col], col)
            for key in spec["facts"]:
                self.assertNotIn(key, seen["facts"])
        self.assertEqual(seen["data_domains"]["insurance"]["status"], ports.UNAVAILABLE)

    def test_demo_mode_never_fills_an_unavailable_domain_with_invented_figures(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {"ASKNONE_DEMO": "1"}):
            for text, status in (("What is the status of my insurance?", "DATA_UNAVAILABLE"),
                                 ("Which insurance documents are still missing?", None),
                                 ("How much is my bill so far?", "DATA_STAFF_TASK"),
                                 ("Why is my bill higher than the estimate?", "DATA_STAFF_TASK")):
                r, _ = self.send(text)
                if status:
                    self.assertEqual(r["status"], status, text)
                self.assertNotIn("₹", r["reply"] or "", text)
                self.assertNotIn("Ext. 2104", r["reply"] or "", text)            # the demo-mode invented billing answer
                self.assertNotIn("Ext. 2106", r["reply"] or "", text)            # the demo-mode invented insurance answer

    def test_escalation_chain_sla_threshold_and_followups_follow_the_manifest(self):
        r, _ = self.send("I want to talk to a human")
        self.store.escalate_overdue(T0 + timedelta(days=2))
        h = self.handoff(r)
        self.assertEqual((h["assigned_to"], h["assigned_person"]), ("Nursing supervisor", "Nursing supervisor on call (synthetic)"))
        self.assertEqual(datetime.fromisoformat(h["due_at"]), T0 + timedelta(days=2, minutes=30))
        self.store.schedule_followups("PT-1006", (T0 + timedelta(days=1)).date())
        self.assertEqual(sorted(f["day"] for f in self.store.list_followups("PT-1006") if f["day"] in (2, 14)), [2, 14])
        self.assertIsNotNone(workflow.raise_system_event(self.store, PID, "delay_exceeded", "", T0, minutes=40))   # B: 30 min
        demo = Store(os.path.join(self.tmp.name, "demo.db"), hospital=hc.default())
        self.assertIsNone(workflow.raise_system_event(demo, PID, "delay_exceeded", "", T0, minutes=40))           # demo: 45 min

    def test_bill_overrun_job_never_compares_billing_it_cannot_see(self):
        self.store.update_patient(PID, estimate_inr=100, running_bill_inr=1000)
        self.assertEqual(workflow.check_bill_overruns(self.store, T0), [])
        demo = Store(os.path.join(self.tmp.name, "demo.db"), hospital=hc.default())
        demo.update_patient(PID, estimate_inr=100, running_bill_inr=1000)
        self.assertIn(PID, workflow.check_bill_overruns(demo, T0))

    def test_handoff_audit_records_which_configuration_routed_it(self):
        r, _ = self.send("I want to talk to a human")
        ev = [e for e in self.store.list_audit(50, handoff_id=r["handoff_id"]) if e["event_type"] == "handoff.created"][0]
        details = json.loads(ev["details"])
        self.assertEqual((details["hospital_id"], details["config_version"]), ("fixture-hospital-b", "2026-12-14.fixture-2"))
        self.assertEqual(details["config_fingerprint"], self.hospital.fingerprint[:16])


class TenantBinding(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.db")

    def tearDown(self):
        self.tmp.cleanup()

    def activations(self, store):
        return [json.loads(e["details"]) for e in store.list_audit(500) if e["event_type"] == "config.activated"]

    def test_a_database_belongs_to_one_hospital(self):
        Store(self.db, hospital=hc.default())
        with self.assertRaises(TenantMismatch) as ctx:
            Store(self.db, hospital=hc.load(HOSPITAL_B))
        self.assertIn("demo-hospital", str(ctx.exception))
        self.assertEqual(Store(self.db, hospital=hc.default()).deployment_meta()["hospital_id"], "demo-hospital")

    def test_configuration_changes_for_the_same_hospital_are_audited_once(self):
        s = Store(self.db, hospital=hc.default())
        Store(self.db, hospital=hc.default())                                # same configuration: no new event
        self.assertEqual(len(self.activations(s)), 1)
        changed = manifest(billing={"adapter": "unavailable"})
        Store(self.db, hospital=changed)
        acts = self.activations(s)
        self.assertEqual(len(acts), 2)
        self.assertEqual((acts[0]["previous_fingerprint"], acts[0]["fingerprint"]), (hc.default().fingerprint, changed.fingerprint))
        self.assertEqual(s.deployment_meta()["config_fingerprint"], changed.fingerprint)


if __name__ == "__main__":
    unittest.main()
