"""Synthea-backed patients of the hosted demo (ADR-021): curation, the read-only clinical record, who may read it, and who must never reach it.
Invented fixture records only; the real dataset is checked by `scripts/build_synthetic_env.py validate`."""
import ast
import contextlib
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from asknone_hospital import clinical_record, nlu, public_demo
from asknone_hospital.auth import runtime as auth_runtime
from asknone_hospital.staff.scope import StaffForbidden
from asknone_hospital.storage import Store
from synthetic_env import curate, environment, fhir_import, manifests, validate
from tests import synthea_fixture as fx

ROOT = Path(__file__).resolve().parents[1]
DEMO = "hospital-cloud-demo"


def dump_of(path) -> str:
    with contextlib.closing(sqlite3.connect(path)) as con:
        return "\n".join(con.iterdump())


class Built(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.source = cls.dir / "source.sqlite"
        cls.fhir = cls.dir / "fhir"
        cls.report = fx.build_cohort_source(cls.source, cls.fhir)
        cls.raw = {p.name: p.read_bytes() for p in cls.fhir.iterdir()}
        cls.env_patch = mock.patch.dict(os.environ, {"ASKNONE_SYNTHETIC_SOURCE_DB": str(cls.source), "ASKNONE_ENV": "development", "ASKNONE_USE_LLM": "0",
                                                     "ASKNONE_HOSPITAL_CONFIG": str(manifests.path_for(DEMO))})
        cls.env_patch.start()
        cls.env = environment.prepare(DEMO, cls.dir / "app.db", cls.source)
        cls.store = cls.env.store

    @classmethod
    def tearDownClass(cls):
        cls.env_patch.stop()
        cls.tmp.cleanup()

    def changed(self, sql, *args):
        """A copy of the source with one defect."""
        path = Path(tempfile.mkdtemp(dir=self.dir)) / "bad.sqlite"
        shutil.copy(self.source, path)
        con = sqlite3.connect(path)
        with con:
            con.execute(sql, args)
        con.close()
        return path


class Curation(Built):
    def test_the_source_passes_every_check(self):
        self.assertEqual([(c.name, c.detail) for c in validate.validate_source(DEMO, self.source) if not c.ok], [])
        self.assertEqual(public_demo.source_problems(self.source), [])

    def test_ids_and_links_are_the_datasets_own(self):
        con = sqlite3.connect(self.source)
        self.addCleanup(con.close)
        cohort = curate.load_cohort()["patients"]
        self.assertEqual(dict(con.execute("SELECT asknone_patient_id, source_patient_ref FROM patient_links")), {p: f"Patient/{x['synthea_id']}" for p, x in cohort.items()})
        self.assertEqual(con.execute("SELECT COUNT(*), COUNT(DISTINCT resource_type || resource_id) FROM fhir_resources").fetchone(), (20 * 9 + 1, 20 * 9 + 1))     # + one pending test

    def test_restricted_and_private_content_is_left_out_and_counted(self):
        dump = dump_of(self.source)
        for word in ("snomed", "ada.org", "Fixture social", "Fixture dental", "questionnaire", "Secret Street", "999-00", "REAL HOSPITAL", "Dr. Provider", "bm90ZQ", "Fixture pressure", "555-0000"):
            self.assertNotIn(word.lower(), dump.lower())
        self.assertEqual(self.report["curation"]["left_out"], {"Condition: social": 20, "DiagnosticReport: clinical note": 20, "Observation: questionnaire": 20, "Procedure: ADA dental code": 20})

    def test_a_term_nobody_reviewed_stops_the_build(self):
        new = {"resourceType": "Condition", "id": "zz", "code": fx._coded(fx.SNOMED, "Brand new term (x)"), "onsetDateTime": "2026-01-01"}
        with self.assertRaisesRegex(curate.CurationError, "Brand new term"):
            fx.build_cohort_source(self.dir / "new.sqlite", self.dir / "fhir_new", extra=(new,))
        self.assertFalse((self.dir / "new.sqlite").exists())

    def test_an_unknown_code_system_and_another_dataset_are_refused(self):
        odd = {"resourceType": "Condition", "id": "zz", "code": fx._coded("http://example.org/licensed", "Something")}
        with self.assertRaisesRegex(curate.CurationError, "unreviewed code system"):
            fx.build_cohort_source(self.dir / "odd.sqlite", self.dir / "fhir_odd", extra=(odd,))
        records, _p, _s = fhir_import.load(self.fhir)
        for args, why in (((records, curate.load_cohort(), "other-dataset"), "chosen from"), ((records[1:], curate.load_cohort()), "missing from the Synthea dataset")):
            with self.assertRaisesRegex(curate.CurationError, why):
                curate.curate(*args, labels=fx.labels())

    def test_building_again_gives_the_same_source_and_leaves_the_dataset_alone(self):
        self.assertEqual(fx.build_cohort_source(self.dir / "again.sqlite", self.dir / "fhir")["content_digest"], self.report["content_digest"])
        self.assertEqual({p.name: p.read_bytes() for p in self.fhir.iterdir()}, self.raw)

    def test_the_reviewed_wording_carries_no_third_party_text(self):
        body = (ROOT / "synthetic_env" / "clinical_labels.json").read_text(encoding="utf-8")
        for mark in ("(disorder)", "(procedure)", "(finding)", "(situation)", "snomed.info", "(regime/therapy)"):
            self.assertNotIn(mark, body)


class Patients(Built):
    def test_the_register_holds_the_synthea_people_and_nobody_else(self):
        people = {p["id"]: p for p in self.store.list_patients()}
        self.assertEqual(set(people), set(curate.load_cohort()["patients"]))
        self.assertEqual((people["PT-1001"]["name"], people["PT-1001"]["age"]), ("Kina Fixfama", 76))
        Store(self.store.db_path)                                    # every page opens the store: nothing may be seeded then
        dump = dump_of(self.store.db_path)
        for name in ("Aditi Menon", "Dev Malhotra", "Rahul Verma"):
            self.assertNotIn(name, dump)
        self.assertEqual(self.store.list_prescriptions("PT-1001"), [])

    def test_the_sample_reset_cannot_empty_this_database(self):
        with self.assertRaises(RuntimeError):
            self.store.reset_demo_data()
        self.assertEqual(len(self.store.list_patients()), 20)

    def test_the_identity_check_uses_the_records_own_date_of_birth(self):
        auth, err = auth_runtime.build(self.store)
        self.assertIsNone(err)
        self.assertEqual(auth.resolver.identifiers("PT-1002")[1], "1951-06-01")
        with mock.patch.dict(os.environ, {"ASKNONE_SYNTHETIC_SOURCE_DB": str(self.dir / "gone.sqlite")}):
            self.assertIsNone(auth.resolver.identifiers("PT-1002"))               # no record, nobody passes

    def test_hindi_sample_names_do_not_attach_to_other_people(self):
        self.assertEqual(nlu.devanagari_names(self.store.get_patient("PT-1001")), ())
        self.assertIn("अदिति", nlu.devanagari_names({"id": "PT-1001", "name": "Aditi Menon"}))


class Record(Built):
    def test_everything_supported_is_read_with_its_visit_unit_and_date(self):
        r = clinical_record.read(DEMO, "PT-1003")
        self.assertEqual((r.name, r.sex, r.birth_date), ("Kinc Fixfamc", "male", "1952-06-01"))
        self.assertEqual([len(getattr(r, k)) for k in clinical_record.SECTIONS], [1] * 8)
        self.assertEqual((r.conditions[0]["name"], r.conditions[0]["status"], r.conditions[0]["visit"]), ("High blood pressure", "active", "Check-up, Outpatient"))
        self.assertEqual((r.medications[0]["name"], r.medications[0]["dose"]), ("Fixtamol 10 MG Oral Tablet", "1 at a time, 2 times every day"))
        self.assertEqual((r.observations[0]["value"], r.observations[0]["kind"]), ("70.13 kg", "Vital sign"))
        self.assertEqual([o["name"] for o in r.reports[0]["results"]], ["Fixture weight"])

    def test_missing_fields_are_said_to_be_missing(self):
        ref = clinical_record.read(DEMO, "PT-1003").source_ref
        bare = json.dumps({"resourceType": "MedicationRequest", "id": f"r-{ref[8:]}", "subject": {"reference": ref}})
        path = self.changed("UPDATE fhir_resources SET json=? WHERE resource_id=?", bare, f"r-{ref[8:]}")
        with mock.patch.dict(os.environ, {"ASKNONE_SYNTHETIC_SOURCE_DB": str(path)}):
            m = clinical_record.read(DEMO, "PT-1003").medications[0]
        self.assertEqual((m["name"], m["dose"], m["status"]), ("not recorded", "dose not recorded", "not recorded"))

    def test_a_broken_source_is_refused_never_replaced(self):
        ref = clinical_record.read(DEMO, "PT-1003").source_ref
        cases = [self.dir / "none.sqlite", self.changed("UPDATE source_meta SET value='hospital-b-advanced' WHERE key='hospital_id'"),
                 self.changed("UPDATE source_meta SET value='false' WHERE key='synthetic'"), self.changed("DELETE FROM patient_links WHERE asknone_patient_id='PT-1003'"),
                 self.changed("DELETE FROM fhir_resources WHERE resource_type='Patient'"), self.changed("UPDATE fhir_resources SET json='{' WHERE resource_type='Condition'"),
                 self.changed("UPDATE fhir_resources SET patient_ref=? WHERE resource_type='Condition'", ref)]                    # everybody's conditions filed under one patient
        for path in cases:
            with self.subTest(path=path), mock.patch.dict(os.environ, {"ASKNONE_SYNTHETIC_SOURCE_DB": str(path)}):
                with self.assertRaises(clinical_record.ClinicalRecordUnavailable):
                    clinical_record.read(DEMO, "PT-1003")
        for h in ("hospital-a-low-maturity", "hospital-b-advanced"):
            with self.assertRaises(clinical_record.ClinicalRecordUnavailable):
                clinical_record.read(h, "PT-1003")

    def test_two_patients_never_share_a_record(self):
        seen = [x["id"] for p in curate.load_cohort()["patients"] for r in [clinical_record.read(DEMO, p)] for k in clinical_record.SECTIONS for x in getattr(r, k)]
        self.assertEqual(len(seen), len(set(seen)))


class WhoMayRead(Built):
    def test_staff_see_histories_of_patients_they_work_for_and_reading_is_audited(self):
        nurse = self.env.staff(self.env.member("Ward nursing"))
        with self.assertRaises(StaffForbidden):
            nurse.clinical_record("PT-1003")
        with self.assertRaises(StaffForbidden):
            nurse.patient_requests("PT-1003")
        conv = self.store.create_conversation("PT-1003")
        self.store.create_handoff(self.store.get_patient("PT-1003"), conv, "family_update_request", "HIGH", "Ward nursing", "s", "r")
        self.assertEqual(nurse.clinical_record("PT-1003").patient_id, "PT-1003")
        self.assertEqual([x["id"] for x in nurse.coordination_board()], ["PT-1003"])
        boss = self.env.staff(self.env.member("Duty manager"))
        self.assertEqual(len(boss.coordination_board()), 20)
        events = [e["event_type"] for e in self.store.list_audit(200, patient_id="PT-1003")]
        self.assertIn("staff.viewed_clinical_record", events)

    def test_the_family_side_and_everything_that_can_call_claude_cannot_reach_it(self):
        allowed = {"asknone_hospital/staff/scope.py", "asknone_hospital/auth/identity.py", "asknone_hospital/clinical_record.py"}
        for path in (ROOT / "asknone_hospital").rglob("*.py"):
            name = path.relative_to(ROOT).as_posix()
            if name in allowed:
                continue
            names = {a.name.split(".")[-1] for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
            mods = {(n.module or "").split(".")[-1] for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(n, ast.ImportFrom)}
            self.assertNotIn("clinical_record", names | mods, name)
        identity = (ROOT / "asknone_hospital/auth/identity.py").read_text(encoding="utf-8")
        self.assertNotIn("clinical_record.read", identity)
        users = [p.name for p in (ROOT / "ui").glob("*.py") if "clinical_record" in p.read_text(encoding="utf-8")]
        self.assertEqual(users, ["patients.py"])


if __name__ == "__main__":
    unittest.main()
