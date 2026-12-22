"""MIMIC-IV Demo integration: importer, read-only service, test-ID mapping, isolation, link to the coordination workflow, and the
guarantee that no MIMIC data reaches the Claude API. Uses ONLY the fabricated fixture in tests/mimic_fixture.py."""
import ast
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from asknone_hospital import llm_client, mimic
from asknone_hospital.agent import handle_message
from asknone_hospital.mimic import importer, link
from asknone_hospital.mimic.reader import MimicReader, MimicUnavailable
from asknone_hospital.storage import Store
from tests import mimic_fixture as fx
from tests.test_llm_wire import Wire, message
from tests.test_scenarios_with_llm import friendly_model


def setUpModule():
    # ADR-015: MIMIC is quarantined. These tests exercise the quarantined CODE against the FABRICATED fixture only (never MIMIC
    # data); the lock is lifted inside this test process alone. No setting can do this in a running app.
    global _quarantine_patch
    _quarantine_patch = mock.patch.object(mimic, "QUARANTINED", False)
    _quarantine_patch.start()


def tearDownModule():
    _quarantine_patch.stop()

ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc)


class MimicBase(unittest.TestCase):
    orphans = True

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = fx.write(Path(self.tmp.name) / "src", orphans=self.orphans)
        self.db = Path(self.tmp.name) / "mimic.sqlite"
        self.report = importer.run(self.src, self.db)
        self.reader = MimicReader(self.db)

    def raw(self, sql, args=()):
        con = sqlite3.connect(self.db)
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()

    def table(self, name):
        return next(t for t in self.report["tables"] if t["table"] == name)


class ImportTests(MimicBase):
    def test_successful_import_of_every_file_with_checksums(self):
        s = self.report["summary"]
        self.assertEqual(s["failed"], [])
        self.assertEqual(s["files"], 8)
        self.assertEqual(s["imported"], 8)
        self.assertTrue(all(t["checksum"] == "ok" for t in self.report["tables"]))
        self.assertEqual(self.table("hosp_transfers")["file"], "hosp/transfers.csv")          # plain CSV
        self.assertEqual(self.table("hosp_admissions")["file"], "hosp/admissions.csv.gz")     # gzipped CSV

    def test_row_counts_reconcile_with_the_source_files(self):
        for rel, (header, rows) in fx.tables(orphans=True).items():
            name = rel.replace(".csv.gz", "").replace(".csv", "").replace("/", "_")
            t = self.table(name)
            self.assertEqual(t["rows_in_file"], len(rows), name)
            self.assertEqual(t["rows_stored"], len(rows), name)
            self.assertEqual(self.raw(f'SELECT COUNT(*) FROM "{name}"')[0][0], len(rows), name)
        # a quoted field containing a comma AND a newline is one row, kept verbatim
        locs = [r[0] for r in self.raw("SELECT admission_location FROM hosp_admissions ORDER BY _src_row")]
        self.assertEqual(locs[:2], ["ZZ-CLINIC, REFERRAL", "ZZ-CLINIC\nWALK-IN"])

    def test_repeat_import_creates_no_duplicates_and_keeps_test_ids(self):
        before = self.raw("SELECT test_encounter_id, hadm_id FROM map_encounter ORDER BY 1")
        again = importer.run(self.src, self.db)
        self.assertEqual(again["summary"]["unchanged"], 8)
        self.assertEqual(again["summary"]["imported"], 0)
        forced = importer.run(self.src, self.db, force=True)
        self.assertEqual(forced["summary"]["imported"], 8)
        self.assertEqual(self.raw("SELECT COUNT(*) FROM hosp_admissions")[0][0], 3)
        self.assertEqual(self.raw("SELECT COUNT(*) FROM hosp_transfers")[0][0], 7)
        self.assertEqual(self.raw("SELECT test_encounter_id, hadm_id FROM map_encounter ORDER BY 1"), before)
        self.assertEqual(self.raw("SELECT COUNT(*) FROM _import_runs")[0][0], 3)

    def test_changed_file_is_reimported_and_new_ids_are_appended(self):
        p = self.src / "hosp" / "admissions.csv.gz"
        import gzip
        text = gzip.decompress(p.read_bytes()).decode()
        text += "90000003,99000004,2170-02-03 00:00:00,,,URGENT,,,,,,,,,,0\n"
        p.write_bytes(gzip.compress(text.encode(), mtime=0))
        r = importer.run(self.src, self.db, verify=False)          # file changed, so the old checksum no longer applies
        self.assertEqual(next(t for t in r["tables"] if t["table"] == "hosp_admissions")["status"], "imported")
        ids = dict(self.raw("SELECT hadm_id, test_encounter_id FROM map_encounter"))
        self.assertEqual(ids["99000001"], "MIMIC-E-0001")
        self.assertEqual(ids["99000004"], "MIMIC-E-0004")

    def test_checksum_mismatch_fails_the_table_and_keeps_previous_rows(self):
        p = self.src / "hosp" / "services.csv.gz"
        p.write_bytes(p.read_bytes() + b"\x00")                    # corrupted after the checksums were published
        r = importer.run(self.src, self.db)
        t = next(t for t in r["tables"] if t["table"] == "hosp_services")
        self.assertEqual((t["status"], t["checksum"]), ("failed", "MISMATCH"))
        self.assertEqual(r["status"], "failed")
        self.assertEqual(self.raw("SELECT COUNT(*) FROM hosp_services")[0][0], 2)

    def test_malformed_row_fails_that_table_atomically(self):
        (self.src / "hosp" / "transfers.csv").write_text(
            "subject_id,hadm_id,transfer_id,eventtype,careunit,intime,outtime\n90000001,99000001,1,admit\n", encoding="utf-8")
        r = importer.run(self.src, self.db, verify=False)
        t = next(t for t in r["tables"] if t["table"] == "hosp_transfers")
        self.assertEqual(t["status"], "failed")
        self.assertIn("malformed", t["error"])
        self.assertEqual(self.raw("SELECT COUNT(*) FROM hosp_transfers")[0][0], 7)   # previous good import untouched

    def test_missing_values_are_null_not_invented(self):
        self.assertEqual(self.raw("SELECT anchor_age, dod FROM hosp_patients WHERE subject_id='90000003'"), [(None, None)])
        self.assertEqual(self.raw("SELECT dischtime, discharge_location FROM hosp_admissions WHERE hadm_id='99000003'"), [(None, None)])
        enc = self.reader.encounter("MIMIC-P-002", "MIMIC-E-0003")
        self.assertIsNone(enc["dischtime"])
        self.assertNotIn("Hospital discharge", [e["event"] for e in self.reader.journey("MIMIC-P-002", "MIMIC-E-0003")])

    def test_orphaned_references_are_reported_not_hidden(self):
        c = self.report["checks"]
        self.assertEqual(c["hosp_transfers: hadm_id not in admissions (orphan)"]["count"], 1)
        self.assertFalse(c["hosp_transfers: hadm_id not in admissions (orphan)"]["ok"])
        self.assertEqual(c["hosp_labevents: subject_id not in patients (orphan)"]["count"], 1)
        self.assertEqual(c["hosp_transfers: rows without hadm_id (allowed: e.g. ED-only visits, outpatient tests)"]["count"], 1)
        self.assertTrue(c["hosp_transfers: rows without hadm_id (allowed: e.g. ED-only visits, outpatient tests)"]["ok"])
        self.assertEqual(self.report["status"], "ok_with_warnings")
        # the orphaned transfer is never attached to any encounter
        for e in ("MIMIC-E-0001", "MIMIC-E-0002"):
            self.assertNotIn("ZZ Orphan", json.dumps(self.reader.transfers("MIMIC-P-001", e)))

    def test_report_contains_counts_only(self):
        md = importer.report_markdown(self.report)
        blob = md + json.dumps(self.report)
        for marker in fx.LEAK_MARKERS:
            self.assertNotIn(marker, blob)

    def test_database_is_never_written_inside_the_source_folder(self):
        with self.assertRaises(ValueError):
            importer.run(self.src, self.src / "x.sqlite")


class CleanImportTests(MimicBase):
    orphans = False

    def test_clean_fixture_passes_every_check(self):
        self.assertEqual(self.report["status"], "ok")
        self.assertEqual(self.report["summary"]["failed_checks"], [])


class ReaderTests(MimicBase):
    def test_patient_to_admission_mapping(self):
        self.assertEqual([p["test_patient_id"] for p in self.reader.list_patients()], ["MIMIC-P-001", "MIMIC-P-002", "MIMIC-P-003"])
        self.assertEqual(dict(self.raw("SELECT test_patient_id, subject_id FROM map_patient")),
                         {"MIMIC-P-001": "90000001", "MIMIC-P-002": "90000002", "MIMIC-P-003": "90000003"})
        encs = self.reader.encounters("MIMIC-P-001")
        self.assertEqual([e["test_encounter_id"] for e in encs], ["MIMIC-E-0001", "MIMIC-E-0002"])   # chronological
        self.assertEqual(self.reader.encounter("MIMIC-P-001", "MIMIC-E-0001")["source_hadm_id"], "99000001")
        self.assertEqual(self.reader.encounters("MIMIC-P-003"), [])                                   # ED-only, no admission

    def test_patient_isolation(self):
        with self.assertRaises(PermissionError):
            self.reader.encounter("MIMIC-P-002", "MIMIC-E-0001")
        for fn in (self.reader.transfers, self.reader.services, self.reader.icu_stays, self.reader.journey,
                   self.reader.lab_references, self.reader.event_counts):
            with self.assertRaises(PermissionError):
                fn("MIMIC-P-002", "MIMIC-E-0001")
        with self.assertRaises(KeyError):
            self.reader.encounter("MIMIC-P-001", "MIMIC-E-9999")
        with self.assertRaises(KeyError):
            self.reader.patient("MIMIC-P-999")
        self.assertNotIn("99000001", json.dumps(self.reader.encounters("MIMIC-P-002")))

    def test_transfers_and_journey_are_in_time_order(self):
        tr = self.reader.transfers("MIMIC-P-001", "MIMIC-E-0001")
        self.assertEqual([t["source_transfer_id"] for t in tr], ["31000001", "31000002", "31000003", "31000004"])
        j = self.reader.journey("MIMIC-P-001", "MIMIC-E-0001")
        times = [e["time"] for e in j]
        self.assertEqual(times, sorted(times))
        self.assertEqual(j[0]["event"], "Emergency department registration")
        self.assertEqual(j[-1]["event"], "Hospital discharge")
        self.assertEqual([e["event"] for e in j].count("ICU stay started"), 1)
        self.assertTrue(all(e["source_table"] and e["source_row"] for e in j))     # provenance on every entry
        self.assertEqual([s["curr_service"] for s in self.reader.services("MIMIC-P-001", "MIMIC-E-0001")], ["ZZSVC", "ZZSVC2"])

    def test_lab_references_expose_no_values_or_flags(self):
        labs = self.reader.lab_references("MIMIC-P-001", "MIMIC-E-0001")
        self.assertEqual([l["source_labevent_id"] for l in labs], ["1", "2"])        # time order; outpatient lab excluded
        for l in labs:
            for banned in ("value", "valuenum", "valueuom", "flag", "ref_range_lower", "ref_range_upper", "comments"):
                self.assertNotIn(banned, l)
        counts = {c["source_table"]: c["count"] for c in self.reader.event_counts("MIMIC-P-001", "MIMIC-E-0001")}
        self.assertEqual(counts["hosp_labevents"], 2)

    def test_access_is_read_only(self):
        before = self.db.read_bytes()
        con = self.reader._con()
        try:
            for sql in ("INSERT INTO map_patient VALUES ('X','Y','Z')", "DELETE FROM hosp_patients", "CREATE TABLE t(x)"):
                with self.assertRaises(sqlite3.OperationalError):
                    con.execute(sql)
        finally:
            con.close()
        self.reader.journey("MIMIC-P-001", "MIMIC-E-0001")
        self.assertEqual(self.db.read_bytes(), before)

    def test_unconfigured_integration_is_off(self):
        with mock.patch.dict(os.environ, {"ASKNONE_MIMIC_DB_PATH": ""}):
            self.assertFalse(mimic.enabled())
            with self.assertRaises(MimicUnavailable):
                MimicReader()
        with mock.patch.dict(os.environ, {"ASKNONE_MIMIC_DB_PATH": str(self.db) + ".missing"}):
            self.assertFalse(mimic.enabled())
        with mock.patch.dict(os.environ, {"ASKNONE_MIMIC_DB_PATH": str(self.db)}):
            self.assertTrue(mimic.enabled())


class QuarantineTests(MimicBase):
    """ADR-015: the project owner is not authorised to use MIMIC for AskNone. The lock is code-level; nothing lifts it at runtime."""

    def test_setting_the_path_does_not_enable_mimic_while_quarantined(self):
        with mock.patch.object(mimic, "QUARANTINED", True), mock.patch.dict(os.environ, {"ASKNONE_MIMIC_DB_PATH": str(self.db)}):
            self.assertTrue(mimic.requested())
            self.assertIsNone(mimic.db_path())
            self.assertFalse(mimic.enabled())

    def test_reader_and_importer_refuse_while_quarantined(self):
        with mock.patch.object(mimic, "QUARANTINED", True):
            with self.assertRaises(mimic.Quarantined):
                MimicReader(self.db)
            with self.assertRaises(mimic.Quarantined):
                importer.run(fx.write(Path(self.tmp.name) / "src2"), Path(self.tmp.name) / "again.sqlite")

    def test_the_shipped_code_is_quarantined_and_has_no_environment_override(self):
        src = (Path(mimic.__file__)).read_text(encoding="utf-8")
        self.assertIn("\nQUARANTINED = True\n", src)
        self.assertNotIn("environ.get(\"ASKNONE_MIMIC_QUARANTINE", src)

    def test_import_and_validate_scripts_refuse_while_quarantined(self):
        import importlib.util
        root = Path(__file__).resolve().parents[1]
        for name in ("import_mimic", "validate_mimic"):
            spec = importlib.util.spec_from_file_location(name, root / "scripts" / f"{name}.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            with mock.patch.object(mimic, "QUARANTINED", True), mock.patch("sys.argv", [name, "--source", str(self.tmp.name)]):
                self.assertEqual(module.main(), 3)


class LinkTests(MimicBase):
    def setUp(self):
        super().setUp()
        self.store = Store(os.path.join(self.tmp.name, "app.db"))

    def test_link_creates_a_test_case_with_no_mimic_data(self):
        before = {p["id"] for p in self.store.list_patients()}
        pid, created = link.link_encounter(self.store, self.reader, "MIMIC-P-001", "MIMIC-E-0001", 6, "Asha (demo)")
        self.assertTrue(created)
        self.assertEqual(pid, "PT-ME0001")
        p = self.store.get_patient(pid)
        for field in ("age", "visit_date", "appointment_status", "insurance_status", "insurance_detail", "estimate_inr",
                      "running_bill_inr", "bill_note", "next_update", "last_doctor_update"):
            self.assertIsNone(p[field], field)
        self.assertEqual(p["stage"], 6)                                        # chosen by staff, not derived from the record
        con = sqlite3.connect(os.path.join(self.tmp.name, "app.db"))
        dump = "\n".join(con.iterdump())
        con.close()
        for marker in fx.LEAK_MARKERS:
            self.assertNotIn(marker, dump)                                     # nothing from MIMIC is copied into the app DB
        self.assertEqual({p["id"] for p in self.store.list_patients()} - before, {pid})
        self.assertEqual(link.get_link(self.store, pid)["test_encounter_id"], "MIMIC-E-0001")

    def test_link_is_idempotent_and_checks_ownership_stage_and_staff(self):
        a = link.link_encounter(self.store, self.reader, "MIMIC-P-001", "MIMIC-E-0001", 6, "Asha (demo)")
        b = link.link_encounter(self.store, self.reader, "MIMIC-P-001", "MIMIC-E-0001", 3, "Ravi (demo)")
        self.assertEqual((a[0], b[0], b[1]), ("PT-ME0001", "PT-ME0001", False))
        self.assertEqual(len(link.list_links(self.store)), 1)
        with self.assertRaises(PermissionError):
            link.link_encounter(self.store, self.reader, "MIMIC-P-002", "MIMIC-E-0001", 6, "Asha (demo)")
        with self.assertRaises(ValueError):
            link.link_encounter(self.store, self.reader, "MIMIC-P-001", "MIMIC-E-0002", None, "Asha (demo)")
        with self.assertRaises(PermissionError):
            link.link_encounter(self.store, self.reader, "MIMIC-P-001", "MIMIC-E-0002", 4, "  ")
        audit = [e for e in self.store.list_audit(50, patient_id="PT-ME0001") if e["event_type"].startswith("test_case.")]
        self.assertEqual(len(audit), 1)

    def test_coordination_workflow_runs_on_the_test_case_and_states_missing_data(self):
        pid, _ = link.link_encounter(self.store, self.reader, "MIMIC-P-001", "MIMIC-E-0001", 6, "Asha (demo)")
        patient = self.store.get_patient(pid)
        conv = self.store.create_conversation(pid)
        r = handle_message(self.store, patient, conv, "What is my bill so far?", now=T0)
        self.assertTrue(r["reply"])
        for marker in fx.LEAK_MARKERS:
            self.assertNotIn(marker, r["reply"])
        r = handle_message(self.store, patient, conv, "I want to speak to a person please", now=T0)
        hid = r["handoff_id"]
        self.assertEqual(self.store.get_handoff(hid)["handoff_type"], "human_requested")
        self.assertTrue(self.store.accept_handoff(hid, "Asha (demo)", now=T0))
        self.assertEqual(self.store.get_conversation(conv)["owner_mode"], "HUMAN")
        self.assertTrue(self.store.human_reply(hid, "Asha (demo)", "Checking for you.", now=T0))
        self.assertTrue(self.store.resolve_handoff(hid, "Asha (demo)", "done", now=T0))


class NoMimicToClaude(MimicBase):
    LLM_MODULES = ("agent", "llm_client", "llm_router", "llm_writer", "memory", "visitor", "replies", "nlu", "workflow",
                   "storage", "synthetic_scenarios", "demo", "demo_data", "scheduling")

    def test_modules_that_reach_the_model_never_import_mimic(self):
        for name in self.LLM_MODULES:
            src = (ROOT / "asknone_hospital" / f"{name}.py").read_text(encoding="utf-8")
            for node in ast.walk(ast.parse(src)):
                if isinstance(node, ast.ImportFrom):
                    mods = [node.module or ""] + [a.name for a in node.names]
                elif isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                else:
                    continue
                self.assertFalse(any("mimic" in m for m in mods), f"{name}.py imports {mods}")
        # and the MIMIC package never imports the model client
        for f in (ROOT / "asknone_hospital" / "mimic").glob("*.py"):
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    mods = [getattr(node, "module", None) or ""] + [a.name for a in node.names]
                    self.assertFalse(any("llm" in m or "anthropic" in m or "agent" in m for m in mods), f"{f.name}: {mods}")

    def test_no_mimic_value_appears_in_any_model_request(self):
        sent = self._chat_on_linked_case(plant=None)
        for marker in fx.LEAK_MARKERS + ["MIMIC-E-0001", "MIMIC-P-001"]:
            self.assertNotIn(marker, sent)

    def test_the_leak_check_would_catch_a_leak(self):
        """Control: if a MIMIC value were ever copied into a record field that is sent to the model, the check above sees it."""
        sent = self._chat_on_linked_case(plant="ZZ Fixture Unit Alpha")
        self.assertIn("ZZ Fixture Unit Alpha", sent)

    def _chat_on_linked_case(self, plant):
        llm_client.reset_status()
        wire = Wire(friendly_model)
        for p in (mock.patch.dict(os.environ, {"ASKNONE_USE_LLM": "1", "ASKNONE_MIMIC_DB_PATH": str(self.db)}),
                  mock.patch.object(llm_client, "make_client", wire.client)):
            p.start()
            self.addCleanup(p.stop)
        store = Store(os.path.join(self.tmp.name, "app.db"))
        pid, _ = link.link_encounter(store, self.reader, "MIMIC-P-001", "MIMIC-E-0001", 6, "Asha (demo)")
        if plant:
            with store.connect() as con:
                con.execute("UPDATE patients SET insurance_status=? WHERE id=?", (plant, pid))
        conv = store.create_conversation(pid)
        for text in ("What is my insurance status?", "and what about my bill?", "When will the discharge happen?",
                     "Can you tell me about the parking?", "I want to talk to a person"):
            handle_message(store, store.get_patient(pid), conv, text, now=T0)
        self.assertTrue(wire.requests, "the model was called, so the check is meaningful")
        return json.dumps([r["body"] for r in wire.requests])


if __name__ == "__main__":
    unittest.main()
