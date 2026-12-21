"""Patient memory lifecycle: extraction -> validation -> persistence -> reuse -> display -> handoff. Synthetic data only."""
import json
import os
import re
import sqlite3
import tempfile
import unittest
from unittest import mock

from streamlit.testing.v1 import AppTest

import tests.apptest_compat  # noqa: F401  (Streamlit 1.50 AppTest segmented_control bug)

from asknone_hospital import memory
from asknone_hospital.agent import handle_message
from asknone_hospital.storage import Store
from tests.helpers import Base
from tests.test_reliability import make_legacy_db


class Extraction(Base):
    pid = "PT-1005"

    def test_insurance_details_are_recorded_with_provenance(self):
        self.send("My insurance is from my employer, it is Star Health, and I work at Infosys")
        m = self.store.get_memory(self.pid)
        self.assertEqual(m["insurance_type"]["value"], "employer-provided")
        self.assertEqual(m["insurance_provider"]["value"], "Star Health")
        self.assertEqual(m["employer_name"]["value"], "Infosys")
        f = m["insurance_provider"]
        self.assertEqual((f["source"], f["status"]), ("patient_reported", "unverified"))   # reported, never "verified"
        self.assertEqual(f["conversation_id"], self.conv)
        self.assertTrue(f["updated_at"])

    def test_travel_attendant_contact_and_accommodation_are_recorded(self):
        self.send("I am coming from Hyderabad and we need a guest house")
        self.send("my wife will stay with me as attendant")
        self.send("please contact me on WhatsApp")
        v = {k: f["value"] for k, f in self.store.get_memory(self.pid).items()}
        self.assertEqual((v["travel_origin"], v["accommodation_needed"]), ("Hyderabad", True))
        self.assertNotIn("out_of_state", v)        # a city alone does not prove "another state": not inferred
        self.send("we are travelling from another state")
        self.assertTrue(self.store.get_memory(self.pid)["out_of_state"]["value"])
        self.assertTrue(v["attendant_required"])
        self.assertEqual(v["preferred_contact_method"], "WhatsApp")

    def test_documents_are_tracked_per_document_and_negation_is_respected(self):
        """Regression: 'I have my reports but not my ID yet' used to record the ID as available."""
        self.send("I have my previous reports but not my ID yet")
        docs = self.store.get_memory(self.pid)["documents"]["value"]
        self.assertEqual(docs, {"Previous reports": "provided", "Photo ID": "pending"})
        prep = {i["item"]: i["status"] for i in self.store.get_prep(self.pid)}
        self.assertEqual((prep["Previous reports"], prep["Photo ID"]), ("PATIENT_REPORTED", "PENDING"))
        self.send("I have my ID now")
        self.assertEqual(self.store.get_memory(self.pid)["documents"]["value"]["Photo ID"], "provided")

    def test_preferred_language_comes_only_from_an_explicit_request(self):
        self.send("मुझे बीमा की स्थिति बताइए")                       # writing in Hindi is not a stated preference
        self.assertNotIn("preferred_language", self.store.get_memory(self.pid))
        self.send("Please reply in Hindi")
        self.assertEqual(self.store.get_memory(self.pid)["preferred_language"]["value"], "Hindi")

    def test_missing_or_vague_information_is_not_invented(self):
        for msg in ["What is my insurance status?", "I might travel sometime", "I live near the hospital", "my insurance is good",
                    "I am coming from Atlantis", "please help"]:
            self.send(msg)
        self.assertEqual(self.store.get_memory(self.pid), {})
        ctx = self.store.get_context(self.conv)
        for k in memory.LABELS:
            self.assertNotIn(k, ctx)                # no profile fact appears in the context either

    def test_clinical_statements_are_never_stored(self):
        self.send("I have diabetes and cancer, my insurance is employer-provided and I work at Cancer Care Clinic")
        m = self.store.get_memory(self.pid)
        self.assertNotIn("employer_name", m)                           # a clinical-looking name is rejected
        self.assertNotRegex(json.dumps(m).lower(), r"diabet|cancer")
        self.assertEqual(memory.validate_fact("employer_name", "Diabetes Centre"), None)
        self.assertEqual(memory.validate_fact("diagnosis", "x"), None)  # unknown keys cannot be stored

    def test_unverified_family_member_cannot_write_memory(self):
        r = self.send("my insurance is from my employer", role="family", speaker_name="Stranger")
        self.assertEqual(self.store.get_memory(self.pid), {})


class Lifecycle(Base):
    pid = "PT-1005"

    def test_new_conversation_keeps_patient_memory_but_resets_the_topic(self):
        self.send("I want a cardiology appointment")
        self.send("I am coming from Pune, my insurance is from my employer")
        conv2 = self.store.create_conversation(self.pid)
        ctx = self.store.get_context(conv2)
        self.assertEqual((ctx["travel_origin"], ctx["insurance_type"]), ("Pune", "employer-provided"))   # no need to repeat
        self.assertNotIn("specialty", ctx)                                                                 # topic reset
        self.assertNotIn("topic", ctx)
        self.assertEqual(self.store.get_conversation(conv2)["context"], {})                                # conversation context starts empty
        # and it is used: the new conversation's handoff carries the remembered facts without the patient repeating them
        r = handle_message(self.store, self.store.get_patient(self.pid), conv2, "I need to speak to someone")
        s = self.store.get_handoff(r["handoff_id"])["summary"]
        self.assertIn("travelling from Pune", s)
        self.assertIn("employer-provided", s)

    def test_conversation_context_is_not_persistent_memory(self):
        self.send("I want a cardiology appointment")
        self.assertEqual(self.store.get_context(self.conv)["specialty"], "Cardiology")
        self.assertNotIn("specialty", self.store.get_memory(self.pid))                # topic is conversation-level only
        self.assertNotIn("specialty", self.store.get_conversation(self.store.create_conversation(self.pid))["context"])

    def test_memory_is_isolated_between_patients(self):
        self.send("My insurance is from my employer and I am coming from Hyderabad")
        self.assertEqual(self.store.get_memory("PT-1002"), {})
        other = self.store.create_conversation("PT-1002")
        ctx = self.store.get_context(other)
        for k in ("insurance_type", "travel_origin", "out_of_state"):
            self.assertNotIn(k, ctx)
        r, _ = self.talk("PT-1002", "I need to speak to someone", conv=other)
        self.assertNotIn("Hyderabad", self.store.get_handoff(r["handoff_id"])["summary"])
        with self.assertRaises(KeyError):
            self.store.remember("PT-9999", "insurance_type", "private insurance")

    def test_correction_updates_the_fact_and_is_audited(self):
        self.send("I am coming from Hyderabad")
        self.send("Sorry, actually I am coming from Chennai")
        f = self.store.get_memory(self.pid)["travel_origin"]
        self.assertEqual(f["value"], "Chennai")
        ev = [e for e in self.store.list_audit(50, patient_id=self.pid) if e["event_type"] == "memory.updated"]
        self.assertTrue(any('"from": "Hyderabad"' in e["details"] and '"to": "Chennai"' in e["details"] for e in ev))
        self.send("my insurance is from my employer")
        self.send("actually it is private insurance, Star Health")
        self.assertEqual(self.store.get_memory(self.pid)["insurance_type"]["value"], "private insurance")

    def test_staff_correction_outranks_the_patient_and_cannot_be_overwritten_by_chat(self):
        self.send("my insurance is from my employer")
        self.assertEqual(self.store.correct_memory(self.pid, "insurance_type", "government scheme", "Sunil Pillai"), "updated")
        f = self.store.get_memory(self.pid)["insurance_type"]
        self.assertEqual((f["value"], f["source"], f["status"]), ("government scheme", "staff_entered", "staff-entered"))
        self.send("actually it is private insurance")                     # lower-trust source must not undo the staff entry
        self.assertEqual(self.store.get_memory(self.pid)["insurance_type"]["value"], "government scheme")
        self.assertIn("memory.conflict_blocked", [e["event_type"] for e in self.store.list_audit(50)])
        self.assertEqual(self.store.correct_memory(self.pid, "insurance_type", "not a valid type", "Sunil"), "invalid")
        self.assertTrue(self.store.forget_memory(self.pid, "insurance_type", "Sunil"))
        self.assertNotIn("insurance_type", self.store.get_memory(self.pid))
        self.assertFalse(self.store.forget_memory(self.pid, "insurance_type", "Sunil"))
        with self.assertRaises(ValueError):
            self.store.correct_memory(self.pid, "insurance_type", "private insurance", "")

    def test_memory_survives_application_restart(self):
        self.send("I am coming from Hyderabad and need an attendant, my wife will stay with me")
        s2 = Store(self.db)                                                # a new process would do exactly this
        m = s2.get_memory(self.pid)
        self.assertEqual(m["travel_origin"]["value"], "Hyderabad")
        self.assertTrue(m["attendant_required"]["value"])
        self.assertEqual(s2.get_context(s2.create_conversation(self.pid))["travel_origin"], "Hyderabad")

    def test_humans_get_the_full_transcript_and_the_remembered_facts(self):
        self.send("I am coming from Hyderabad, my insurance is from my employer Infosys, please contact me on WhatsApp")
        self.send("I have my previous reports but not my ID yet")
        r = self.human_request()
        h = self.handoff(r)
        self.assertGreaterEqual(len(h["transcript"]), 5)                   # complete transcript, both sides
        for needle in ("travelling from Hyderabad", "employer: Infosys", "prefers contact by WhatsApp", "documents still pending: Photo ID",
                       "documents said to be available: Previous reports", "unverified"):
            self.assertIn(needle, h["summary"])
        self.assertEqual(h["context"]["travel_origin"], "Hyderabad")        # structured copy for the staff console

    def test_legacy_flat_reported_blob_is_migrated_into_structured_memory(self):
        path = os.path.join(self.tmp.name, "legacy_mem.db")
        make_legacy_db(path)
        s = Store(path)
        with s.connect() as con:                                           # simulate the first version's flat blob
            con.execute("INSERT OR REPLACE INTO patient_facts(patient_id,key,value) VALUES('PT-1001','reported',?)",
                        (json.dumps({"insurance_type": "employer-provided", "out_of_state": True, "documents": ["Photo ID"], "language_pref": "Hindi"}),))
        s2 = Store(path)
        m = s2.get_memory("PT-1001")
        self.assertEqual(m["insurance_type"]["value"], "employer-provided")
        self.assertEqual(m["documents"]["value"], {"Photo ID": "provided"})
        self.assertEqual(m["preferred_language"]["value"], "Hindi")
        self.assertEqual(s2.get_patient("PT-1001")["reported"], {})
        self.assertEqual(Store(path).get_memory("PT-1001")["insurance_type"]["status"], "unverified")      # idempotent


class OptionalClaudeExtraction(Base):
    """The model is optional and untrusted. These tests never call the network."""
    pid = "PT-1005"

    def test_without_api_access_everything_still_works(self):
        with mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "", "ANTHROPIC_API_KEY": ""}):
            self.assertFalse(memory.llm_enabled())
            self.assertEqual(memory.llm_extract("my insurance is from my employer"), {})
            self.send("my insurance is from my employer, I am coming from Pune")
        self.assertEqual(self.store.get_memory(self.pid)["travel_origin"]["value"], "Pune")

    def test_no_paid_call_when_rules_found_facts_or_text_is_tiny(self):
        env = {"ASKNONE_USE_LLM": "1", "ANTHROPIC_API_KEY": "sk-test-not-real"}
        mod = mock.Mock()
        with mock.patch.dict(os.environ, env), mock.patch.dict("sys.modules", {"anthropic": mod}):
            self.assertEqual(memory.llm_extract("I am coming from Pune", {"travel_origin": "Pune"}), {})
            self.assertEqual(memory.llm_extract("ok thanks"), {})
        mod.Anthropic.assert_not_called()

    def test_an_llm_failure_or_garbage_changes_nothing(self):
        env = {"ASKNONE_USE_LLM": "1", "ANTHROPIC_API_KEY": "sk-test-not-real"}
        with mock.patch.dict(os.environ, env), mock.patch.dict("sys.modules", {"anthropic": None}):   # package missing -> import error
            self.assertEqual(memory.llm_extract("anything"), {})
        with mock.patch.object(memory, "llm_extract", side_effect=lambda t, known=None: {"employer_name": "Diabetes Centre", "diagnosis": "x",
                                                                           "travel_origin": "Atlantis", "insurance_type": 5}):
            self.send("hello there")
        self.assertEqual(self.store.get_memory(self.pid), {})              # every candidate failed validation

    def test_llm_candidates_are_labelled_unconfirmed_and_never_overwrite(self):
        self.send("I am coming from Hyderabad")
        with mock.patch.object(memory, "llm_extract", return_value={"travel_origin": "Pune", "employer_name": "Infosys"}):
            self.send("thanks")
        m = self.store.get_memory(self.pid)
        self.assertEqual(m["travel_origin"]["value"], "Hyderabad")         # existing patient-stated fact untouched
        self.assertEqual((m["employer_name"]["value"], m["employer_name"]["status"]), ("Infosys", "unconfirmed"))   # empty slot filled, labelled
        self.assertEqual(m["employer_name"]["source"], "patient_reported_llm")
        self.send("my employer is Wipro")                                   # a stated fact replaces an unconfirmed guess
        self.assertEqual(self.store.get_memory(self.pid)["employer_name"]["value"], "Wipro")


class MemoryPanelUi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = os.environ.get("ASKNONE_DB_PATH")
        os.environ["ASKNONE_DB_PATH"] = os.path.join(self.tmp.name, "ui.db")
        self.at = self.open_memory_panel("PT-1005")

    def tearDown(self):
        os.environ.pop("ASKNONE_DB_PATH", None) if self._old is None else os.environ.__setitem__("ASKNONE_DB_PATH", self._old)
        self.tmp.cleanup()

    @staticmethod
    def open_memory_panel(patient_id):
        """Redesigned UI: the memory panel is the "About you" view of the concierge side panel (ui/concierge.py).
        ADR-007: a new browser session signs in (a real server-side session) instead of picking the patient from a list."""
        from tests.auth_helpers import mint_token
        at = AppTest.from_file(os.path.join(os.path.dirname(__file__), "..", "app.py"), default_timeout=60)
        at.session_state["auth_token"] = mint_token(patient_id)
        at.session_state["rail_view"] = "memory"
        at.session_state["view"] = "app"
        at.session_state["detailed_view"] = True   # the memory panel lives in the detailed view
        return at.run()

    @staticmethod
    def facts(at):
        """{label: (value, provenance badge class, badge text)} parsed from the rendered memory rows."""
        html = " ".join(m.value for m in at.markdown if "an-row" in m.value)
        rows = re.findall(r"<div class='l'>([^<]*)</div><div class='r'><span class='v'>([^<]*)</span>(?:<span class='an-src ([a-z]*)'>([^<]*)</span>)?", html)
        return {label: (value, cls, badge) for label, value, cls, badge in rows}

    def test_panel_shows_honest_empty_state_then_recorded_facts_that_survive_refresh(self):
        self.assertTrue(any("Nothing has been shared yet" in m.value for m in self.at.markdown))
        self.assertNotIn("Travel origin", self.facts(self.at))
        self.at.chat_input[0].set_value("My insurance is from my employer, I am coming from Hyderabad").run()
        self.assertFalse(self.at.exception)
        facts = self.facts(self.at)
        self.assertEqual(facts["Insurance"][0], "employer-provided")
        self.assertEqual(facts["Travel origin"][0], "Hyderabad")
        # unverified + patient reported is shown as the "You told us" badge, distinct from "Hospital record"
        self.assertEqual(facts["Travel origin"][1:], ("reported", "You told us"))
        self.assertEqual(facts["Insurance"][1:], ("reported", "You told us"))
        self.assertFalse(any("Nothing has been shared yet" in m.value for m in self.at.markdown))
        # "browser refresh": a brand-new session against the same database still shows it
        fresh = self.open_memory_panel("PT-1005")                           # the same patient signs in again
        self.assertEqual(self.facts(fresh)["Travel origin"][0], "Hyderabad")
        fresh = self.open_memory_panel("PT-1002")                           # another patient: nothing leaks
        self.assertFalse([m for m in fresh.markdown if "Hyderabad" in m.value])
        self.assertNotIn("Travel origin", self.facts(fresh))


class MemoryStatementsAreAcknowledged(Base):
    pid = "PT-1005"

    def test_a_plain_statement_of_a_fact_is_acknowledged_and_never_counts_as_confusion(self):
        r = self.send("please contact me on WhatsApp")
        self.assertEqual(r["status"], "MEMORY_RECORDED")
        self.assertIn("Preferred contact method: WhatsApp", r["reply"])
        self.assertNotIn("unknown_streak", self.store.get_context(self.conv))
        self.assertIsNone(r["handoff_id"])
        r2 = self.send("my wife will stay with me as attendant")       # also an attendant-logistics topic: a person is asked, and it is remembered
        self.assertEqual(r2["status"], "LOGISTICS_REQUEST")
        self.assertTrue(self.store.get_memory(self.pid)["attendant_required"]["value"])

    def test_acknowledgement_is_in_hindi_when_asked_and_unverified_senders_get_nothing_recorded(self):
        self.send("Please reply in Hindi")
        from tests.helpers import has_devanagari
        self.assertTrue(has_devanagari(self.send("please contact me on WhatsApp")["reply"]))
        r = self.send("please contact me on SMS", role="family", speaker_name="Stranger")
        self.assertEqual(r["status"], "IDENTITY_VERIFICATION")
        self.assertEqual(self.store.get_memory(self.pid)["preferred_contact_method"]["value"], "WhatsApp")   # unchanged by the stranger


class ModelGuessedLanguageNeverOverridesTheMessage(Base):
    """Writing in Hindi is not a language preference. A model-extracted 'preferred_language' is not stored, and one already stored (source
    patient_reported_llm) does not change the language of later replies (found on the live pilot, where a shared demo patient kept answering in Hindi)."""
    def test_model_extraction_cannot_set_the_preferred_language(self):
        with mock.patch("asknone_hospital.memory.llm_extract", return_value={"preferred_language": "Hindi"}):
            self.send("मुझे बीमा की स्थिति बताइए")
        self.assertNotIn("preferred_language", self.store.get_memory(self.pid))

    def test_a_stored_model_guess_does_not_override_an_english_message(self):
        self.store.remember(self.pid, "preferred_language", "Hindi", "patient_reported_llm", self.conv, "assistant-llm")
        r = self.send("what is my bill so far")
        self.assertNotRegex(r["reply"], r"[ऀ-ॿ]")           # no Devanagari: the reply follows the message
        self.assertIn("preferred_language", self.store.get_memory(self.pid))      # still visible as an unconfirmed fact, just not acted on

    def test_an_explicit_request_still_sets_the_language(self):
        self.send("Please reply in Hindi")
        r = self.send("what is my bill so far")
        self.assertRegex(r["reply"], r"[ऀ-ॿ]")
