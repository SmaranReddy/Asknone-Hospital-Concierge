"""Synthetic hospital environment (ADR-015): adapters, FHIR mapping, pipeline reproducibility, data quality, scenarios, interfaces.

Runs on the HAND-WRITTEN Synthea-shaped fixture (tests/synthea_fixture.py): no Java, no download, no network. The real Synthea
pipeline is exercised by scripts/build_synthetic_env.py; its results are recorded in TEST_REPORT.md.
"""
import ast
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from asknone_hospital import hospital_config, ports
from asknone_hospital.ports import contract, fhir_r4_mapping as fm, synthetic_source as ss
from synthetic_env import build, environment, fhir_import, manifests, operational, scenarios, synthea, validate
from tests import synthea_fixture as fx

ROOT = Path(__file__).resolve().parent.parent
A, B = "hospital-a-low-maturity", "hospital-b-advanced"
T0 = operational.AS_OF


class Built:
    """Fixture FHIR + both hospital sources, built once per test class into a temporary folder."""
    tmp = None

    @classmethod
    def build_all(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="asknone-synth-test-"))
        cls.fhir = fx.write(cls.tmp / "fhir")
        cls.src = {h: Path(build.build_source(h, cls.tmp / f"{h}.sqlite", fhir_dir=cls.fhir)["path"]) for h in (A, B)}

    @classmethod
    def cleanup(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def copy(cls, h, name):
        dst = cls.tmp / f"{name}.sqlite"
        shutil.copyfile(cls.src[h], dst)
        shutil.copyfile(cls.src[h].with_suffix(".report.json"), dst.with_suffix(".report.json"))
        return dst


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Built.build_all()

    @classmethod
    def tearDownClass(cls):
        Built.cleanup()

    def setUp(self):
        p = mock.patch.dict(os.environ, {})          # anything a test sets in os.environ is undone afterwards
        p.start()
        self.addCleanup(p.stop)

    def use(self, path):
        os.environ[ss.SOURCE_ENV] = str(path)

    def read(self, h, domain, pid, now=T0, hospital_id=None):
        cfg = build.manifest_for(h)
        return ports.read_domain(cfg.domain(domain), {"id": pid, "facts": {}}, now, hospital_id=hospital_id or h)


# ------------------------------------------------------------------------------------------------------------ adapters
class Adapters(Base):
    def test_both_adapters_pass_the_port_contract_without_and_with_a_source(self):
        for a in (ports.ADAPTERS["synthetic_ops"], ports.ADAPTERS["synthea_fhir_r4"]):
            os.environ.pop(ss.SOURCE_ENV, None)
            self.assertEqual(contract.contract_problems(a), [])
            self.use(Built.src[B])
            self.assertEqual(contract.contract_problems(a), [])

    def test_not_configured_missing_or_foreign_source_is_unavailable(self):
        os.environ.pop(ss.SOURCE_ENV, None)
        self.assertIn("not configured", self.read(B, "billing", "PT-1003").reason)
        self.use(Built.tmp / "nope.sqlite")
        self.assertIn("not found", self.read(B, "billing", "PT-1003").reason)
        self.use(Built.src[A])
        r = self.read(B, "billing", "PT-1003")
        self.assertEqual((r.status, r.facts), (ports.UNAVAILABLE, ()))
        self.assertIn("another hospital", r.reason)

    def test_a_source_not_marked_synthetic_or_of_another_schema_is_refused(self):
        for key, value, words in (("synthetic", "false", "not marked synthetic"), ("schema_version", "2", "schema")):
            p = Built.copy(B, f"meta-{key}")
            con = sqlite3.connect(p)
            con.execute("UPDATE source_meta SET value=? WHERE key=?", (value, key))
            con.commit()
            con.close()
            self.use(p)
            self.assertIn(words, self.read(B, "billing", "PT-1003").reason)

    def test_unlinked_is_unavailable_but_linked_with_nothing_recorded_is_available(self):
        self.use(Built.src[A])
        self.assertEqual(self.read(A, "billing", "PT-9999").status, ports.UNAVAILABLE)
        r = self.read(A, "billing", "PT-1005")                       # stage 1 enquiry: no bill yet
        self.assertEqual((r.status, r.facts), (ports.AVAILABLE, ()))

    def test_every_fact_has_synthetic_provenance_and_inr_amounts(self):
        self.use(Built.src[B])
        r = self.read(B, "billing", "PT-1003")
        self.assertEqual(r.status, ports.AVAILABLE)
        self.assertTrue(r.facts)
        for f in r.facts:
            self.assertEqual(f.verification, "synthetic")
            self.assertTrue(f.source.startswith("synthetic_"))
            self.assertIsNotNone(f.observed_at)
            if f.field.endswith("_inr"):
                self.assertIsInstance(f.value, int)
        self.assertEqual(r.observed_at, min((f.observed_at for f in r.facts), key=fm.parse_time))

    def test_malformed_conflicting_and_identical_duplicate_rows(self):
        cases = [("running_bill_inr", '"181000"', "INR", "not an integer"), ("running_bill_inr", "181000", "USD", "unit"),
                 ("running_bill_inr", "-5", "INR", "out of range"), ("bill_note", '"x"', "INR", "unit on a non-numeric"),
                 ("bill_note", "{bad json", None, "malformed"), ("bed_note", '"Ward 9"', None, "not a billing field"),
                 ("running_bill_inr", "999", "INR", "conflicting")]
        for i, (field, value, unit, words) in enumerate(cases):
            p = Built.copy(B, f"bad-{i}")
            build.SourceWriter(p).add_raw_fact("PT-1003", "billing", field, value, unit, T0.isoformat())
            self.use(p)
            r = self.read(B, "billing", "PT-1003")
            self.assertEqual((r.status, r.facts), (ports.UNAVAILABLE, ()), (field, value, unit))
            self.assertIn(words, r.reason)
        p = Built.copy(B, "dup-same")
        con = sqlite3.connect(p)
        row = con.execute("SELECT value_json, unit, observed_at FROM ops_facts WHERE asknone_patient_id='PT-1003' AND field='estimate_inr'").fetchone()
        con.close()
        build.SourceWriter(p).add_raw_fact("PT-1003", "billing", "estimate_inr", row[0], row[1], row[2])
        self.use(p)
        r = self.read(B, "billing", "PT-1003")
        self.assertEqual(r.status, ports.AVAILABLE)
        self.assertEqual(sum(f.field == "estimate_inr" for f in r.facts), 1)

    def test_missing_observation_time_or_source_is_malformed(self):
        p = Built.copy(B, "no-time")
        build.SourceWriter(p).add_raw_fact("PT-1001", "insurance", "insurance_detail", '"x"', None, "not a time")
        self.use(p)
        self.assertIn("observation time", self.read(B, "insurance", "PT-1001").reason)

    def test_feed_down_is_unavailable(self):
        p = Built.copy(B, "down")
        build.SourceWriter(p).set_feed("billing", "synthetic_ops", "down")
        self.use(p)
        self.assertIn("feed is down", self.read(B, "billing", "PT-1003").reason)

    def test_freshness_is_judged_on_the_oldest_fact_and_future_times_are_stale(self):
        self.use(Built.src[B])
        self.assertEqual(self.read(B, "insurance", "PT-1001", now=T0).status, ports.AVAILABLE)
        self.assertEqual(self.read(B, "insurance", "PT-1001", now=T0 + timedelta(hours=6)).status, ports.STALE)
        r = self.read(B, "insurance", "PT-1001", now=T0 - timedelta(days=1))
        self.assertEqual(r.status, ports.STALE)
        self.assertIn("future", r.reason)
        self.use(Built.src[A])
        self.assertEqual(self.read(A, "billing", "PT-1003").status, ports.STALE)      # the planned stale export row
        self.assertEqual(self.read(A, "billing", "PT-1008").status, ports.AVAILABLE)

    def test_fhir_adapter_serves_only_visit_and_diagnostics(self):
        self.use(Built.src[B])
        a = ports.ADAPTERS["synthea_fhir_r4"]
        self.assertEqual(a.read("billing", {"id": "PT-1001"}, hospital_id=B).status, ports.UNAVAILABLE)
        raw = json.loads(manifests.render(B))
        raw["data_domains"]["billing"]["adapter"] = "synthea_fhir_r4"
        with self.assertRaises(hospital_config.ConfigError) as cm:
            hospital_config.from_dict(raw)
        self.assertIn("cannot serve billing", str(cm.exception))

    def test_fhir_fact_provenance_names_the_resource_origin(self):
        """A record from AskNone's own generator is never labelled as Synthea output, nor the other way round."""
        self.use(Built.src[B])
        con = sqlite3.connect(f"file:{Built.src[B]}?mode=ro", uri=True)
        origins = {f"{t}/{i}": o for t, i, o in con.execute("SELECT resource_type, resource_id, origin FROM fhir_resources")}
        con.close()
        seen = set()
        for pid in [f"PT-100{i}" for i in range(1, 9)]:
            for domain in ("visit", "diagnostics"):
                for f in self.read(B, domain, pid).facts:
                    adapter, origin, rec = f.source.split(":", 2)
                    self.assertEqual((adapter, origin), ("synthea_fhir_r4", origins[rec]), f.source)
                    seen.add(origin)
        self.assertEqual(seen, {"synthea", "asknone_ops"})     # the fixture serves both kinds

    def test_cross_patient_fhir_record_fails_the_domain_closed(self):
        p = Built.copy(B, "cross")
        w = build.SourceWriter(p)
        other = w.patient_ref("PT-1002").split("/", 1)[1]
        w.add_fhir("Encounter", "planted", w.patient_ref("PT-1001"), {"resourceType": "Encounter", "id": "planted", "status": "finished",
                   "class": {"code": "AMB"}, "subject": {"reference": f"urn:uuid:{other}"}, "period": {"start": T0.isoformat()}})
        self.use(p)
        r = self.read(B, "visit", "PT-1001")
        self.assertEqual((r.status, r.facts), (ports.UNAVAILABLE, ()))
        self.assertIn("another patient", r.reason)

    def test_tenant_id_reaches_only_tenant_aware_adapters(self):
        class Plain:
            name = "prototype_record"

            def read(self, domain, record):           # the original signature: must still be called this way
                return ports.DomainResult(domain, self.name, ports.AVAILABLE)
        pol = hospital_config.DomainPolicy("billing", "prototype_record", "Billing", None)
        self.assertEqual(ports.read_domain(pol, {"id": "x"}, adapters={"prototype_record": Plain()}, hospital_id=B).status, ports.AVAILABLE)

    def test_production_refuses_every_synthetic_adapter(self):
        for h in (A, B):
            blockers = hospital_config.production_blockers(build.manifest_for(h), check_self_declared=False)
            self.assertTrue(any("synthetic adapter" in b for b in blockers), blockers)
        raw = json.loads(manifests.render(A))
        raw["approval"] = {"status": "approved", "approved_by": "x", "approved_at": "2026-12-16"}
        self.assertTrue(hospital_config.production_blockers(hospital_config.from_dict(raw)))
        for d in raw["data_domains"].values():
            d["adapter"] = "staff_entered"
        self.assertEqual(hospital_config.production_blockers(hospital_config.from_dict(raw)), [])


# ------------------------------------------------------------------------------------------------------------ FHIR mapping
class FhirMapping(unittest.TestCase):
    P = "p1"
    SUBJ = {"reference": "urn:uuid:p1"}

    def enc(self, i, start, status="finished", cls="AMB"):
        return {"resourceType": "Encounter", "id": f"e{i}", "status": status, "class": {"code": cls}, "subject": self.SUBJ,
                "period": {"start": start}}

    def test_active_appointment_wins_over_encounters(self):
        appt = {"resourceType": "Appointment", "id": "a1", "status": "booked", "start": "2026-12-17T10:00:00+05:30",
                "participant": [{"actor": {"reference": "Patient/p1"}}]}
        out = dict((f, v) for f, v, *_ in fm.map_visit([self.enc(1, "2026-12-01T09:00:00+05:30"), appt], self.P, []))
        self.assertEqual(out, {"visit_date": "17 Dec 2026, 10:00", "appointment_status": "Appointment booked"})

    def test_historical_encounter_is_stated_as_last_recorded_and_current_one_as_current(self):
        out = dict((f, v) for f, v, *_ in fm.map_visit([self.enc(1, "2025-01-01T09:00:00+05:30"), self.enc(2, "2026-03-01T09:00:00+05:30")], self.P, []))
        self.assertIn("No upcoming appointment on record. Last recorded outpatient visit: finished (01 Mar 2026", out["appointment_status"])
        out = dict((f, v) for f, v, *_ in fm.map_visit([self.enc(3, "2026-12-13T08:00:00+05:30", "in-progress", "IMP")], self.P, []))
        self.assertTrue(out["appointment_status"].startswith("Recorded as a current inpatient stay"))

    def test_diagnostics_reports_status_and_date_only_and_ignores_notes(self):
        note = {"resourceType": "DiagnosticReport", "id": "n", "status": "final", "subject": self.SUBJ, "effectiveDateTime": "2026-12-10T09:00:00+05:30",
                "category": [{"coding": [{"code": "34117-2"}]}], "conclusion": "SECRET NOTE"}
        lab = {"resourceType": "DiagnosticReport", "id": "l", "status": "final", "subject": self.SUBJ, "effectiveDateTime": "2026-11-01T09:00:00+05:30",
               "category": [{"coding": [{"code": "LAB"}]}], "code": {"text": "HbA1c"}, "conclusion": "HIGH VALUE 9.1"}
        out = fm.map_diagnostics([note, lab], self.P, [])
        self.assertEqual(len(out), 1)
        text = out[0][1]
        self.assertIn("01 Nov 2026", text)
        for leak in ("SECRET", "HbA1c", "9.1", "HIGH"):
            self.assertNotIn(leak, text)
        pending = dict(lab, status="preliminary", effectiveDateTime="2026-12-12T09:00:00+05:30")
        self.assertIn("does not have a final report yet", fm.map_diagnostics([lab, pending], self.P, [])[0][1])
        skipped = []
        self.assertEqual(fm.map_diagnostics([dict(lab, status="cancelled")], self.P, skipped), [])
        self.assertTrue(skipped)

    def test_malformed_resources_are_skipped_and_another_patient_raises(self):
        skipped = []
        out = fm.map_visit([None, {"resourceType": "Encounter", "id": "x", "subject": self.SUBJ, "period": {"start": "garbage"}},
                            {"resourceType": "Encounter", "id": "y", "period": {"start": "2026-01-01"}}], self.P, skipped)
        self.assertEqual(out, [])
        self.assertEqual(len(skipped), 3)
        with self.assertRaises(fm.CrossPatientRecord):
            fm.map_visit([dict(self.enc(1, "2026-01-01T00:00:00Z"), subject={"reference": "urn:uuid:p2"})], self.P, [])

    def test_mapping_table_lists_every_mapped_field_and_the_unmapped_resources(self):
        self.assertEqual({(d, f) for d, f, *_ in fm.MAPPING_TABLE},
                         {("visit", "visit_date"), ("visit", "appointment_status"), ("diagnostics", "diagnostics_note")})
        for rtype in ("Observation", "Claim", "Coverage", "Condition", "MedicationRequest", "Procedure"):
            self.assertIn(rtype, fm.NOT_MAPPED)


# ------------------------------------------------------------------------------------------------------------ pipeline
class Pipeline(Base):
    def test_committed_manifests_and_directories_equal_the_generator(self):
        for h in (A, B):
            self.assertEqual(manifests.path_for(h).read_text(encoding="utf-8"), manifests.render(h))
            committed = json.loads(manifests.path_for(h).with_name("staff_directory.json").read_text(encoding="utf-8"))
            self.assertEqual(committed, operational.staff_directory(h))

    def test_generators_are_deterministic(self):
        for h in (A, B):
            raw = build.manifest_for(h).raw
            self.assertEqual(operational.ops_facts(h, raw), operational.ops_facts(h, raw))
            d = operational.staff_directory(h)
            self.assertEqual(operational.roster(h, d), operational.roster(h, d))

    def test_rebuilding_gives_the_same_content_digest(self):
        r = build.build_source(B, Built.tmp / "again.sqlite", fhir_dir=Built.fhir)
        first = json.loads(Built.src[B].with_suffix(".report.json").read_text(encoding="utf-8"))
        self.assertEqual(r["content_digest"], first["content_digest"])

    def test_linking_pairs_by_age_and_reports_who_cannot_be_matched(self):
        rep = json.loads(Built.src[B].with_suffix(".report.json").read_text(encoding="utf-8"))
        self.assertEqual(rep["unmatched"], [])
        self.assertEqual(sorted(rep["links"]), sorted(operational.DEMO_PATIENTS))
        self.assertTrue(all(abs(v["synthea_age"] - v["asknone_age"]) <= build.TOLERANCE_YEARS for v in rep["links"].values()))
        few = fx.write(Built.tmp / "few", n=3)
        records, _, _ = fhir_import.load(few)
        links, unmatched = fhir_import.link_patients(records, build.demo_ages(), operational.STAGES, T0)
        self.assertEqual(len(links), 3)
        self.assertEqual(len(unmatched), 5)

    def test_hospital_b_needs_fhir_and_hospital_a_does_not(self):
        with self.assertRaises(ValueError):
            build.build_source(B, Built.tmp / "nofhir.sqlite")
        r = build.build_source(A, Built.tmp / "a-nofhir.sqlite")
        self.assertEqual(r["counts"]["fhir_resources"], 0)

    def test_importer_reports_structural_problems_without_repairing(self):
        for broken, words in (("two_patients", "2 Patient resources"), ("invalid_json", "not valid JSON")):
            d = fx.write(Built.tmp / f"broken-{broken}", n=2, broken=broken)
            records, problems, _ = fhir_import.load(d)
            self.assertTrue(any(words in p for p in problems), problems)
        d = fx.write(Built.tmp / "broken-two", n=2, broken="two_patients")
        self.assertEqual(len(fhir_import.load(d)[0]), 1)

    def test_synthea_command_carries_every_pinned_input(self):
        pin = synthea.load_pin()
        cmd = synthea.command(pin, Path("out"))
        for flag, value in (("-s", str(pin["run"]["seed"])), ("-cs", str(pin["run"]["clinician_seed"])),
                            ("-r", pin["run"]["reference_date"]), ("-p", str(pin["run"]["population"]))):
            self.assertEqual(cmd[cmd.index(flag) + 1], value)
        self.assertIn(f"-Duser.timezone={pin['run']['java_timezone']}", cmd)
        self.assertEqual(cmd[-1], pin["run"]["state"])
        self.assertEqual(pin["synthea"]["jar_sha256"], "ed43c20ad40ba5c3bc724503a5af032715fe3c491620b766148e7c2361e6ecc1")

    def test_fetch_refuses_a_jar_that_does_not_match_the_pin(self):
        with mock.patch.object(synthea, "JAR_DIR", Built.tmp / "jar"):
            (Built.tmp / "jar").mkdir()
            (Built.tmp / "jar" / "synthea-with-dependencies.jar").write_bytes(b"not the jar")
            with self.assertRaises(RuntimeError):
                synthea.fetch(synthea.load_pin())

    def test_compare_runs_ignores_csv_row_order_and_reports_real_differences(self):
        a, b = Built.tmp / "run-a", Built.tmp / "run-b"
        for d, rows in ((a, ["h", "1", "2"]), (b, ["h", "2", "1"])):
            (d / "csv").mkdir(parents=True)
            (d / "csv" / "x.csv").write_text("\n".join(rows), encoding="utf-8")
            (d / "fhir").mkdir()
        (a / "fhir" / "p.json").write_text("{}", encoding="utf-8")
        (b / "fhir" / "p.json").write_text('{"x":1}', encoding="utf-8")
        r = synthea.compare_runs(a, b)
        self.assertEqual((r["identical"], r["different"]), (["csv/x.csv"], ["fhir/p.json"]))


# ------------------------------------------------------------------------------------------------------------ data quality
class DataQuality(Base):
    def assertAllOk(self, checks):
        bad = [(c.category, c.name, c.detail) for c in checks if not c.ok]
        self.assertEqual(bad, [])

    def test_fixture_synthea_passes_every_check(self):
        checks, stats = validate.validate_synthea(Built.fhir)
        self.assertAllOk(checks)
        self.assertEqual(stats["patients"], len(fx.BIRTHS))

    def test_invalid_units_and_dangling_references_are_detected(self):
        for broken, name in (("bad_unit", "Observation quantities use UCUM units"),
                             ("dangling_encounter", "every encounter reference resolves within the bundle")):
            checks, _ = validate.validate_synthea(fx.write(Built.tmp / f"dq-{broken}", n=2, broken=broken))
            self.assertIn(name, [c.name for c in checks if not c.ok])

    def test_both_sources_and_staffing_pass_every_check(self):
        for h in (A, B):
            self.assertAllOk(validate.validate_source(h, Built.src[h]))
            self.assertAllOk(validate.validate_staffing(h))

    def test_a_usd_amount_or_a_payer_word_in_the_source_is_detected(self):
        p = Built.copy(B, "dq-usd")
        build.SourceWriter(p).add_raw_fact("PT-1001", "billing", "deposit_inr", "500", "USD", T0.isoformat())
        build.SourceWriter(p).put_fact("PT-1002", "insurance", "insurance_status", "Medicare (Government)", T0.isoformat())
        failed = {c.name for c in validate.validate_source(B, p) if not c.ok}
        self.assertIn("every money field is in INR", failed)
        self.assertIn("insurance status is a workflow status, never a payer category", failed)

    def test_insurance_and_billing_facts_stay_distinct(self):
        for h in (A, B):
            for pid, domain, field, value, unit, *_ in operational.ops_facts(h, build.manifest_for(h).raw):
                if domain == "insurance":
                    self.assertFalse(any(w in json.dumps(value) for w in ("₹", "INR", "USD")), value)
                if field.endswith("_inr"):
                    self.assertEqual(unit, "INR")

    def test_a_roster_gap_in_a_24x7_team_is_detected(self):
        d = operational.staff_directory(B)
        shifts = [s for s in operational.roster(B, d) if not (s["team"] == "Ward nursing" and s["starts_at"].endswith("09:30:00+00:00"))]
        failed = {c.name for c in validate.validate_staffing(B, d, shifts) if not c.ok}
        self.assertIn("24x7 teams have a primary on duty every hour (shift transitions leave no gap)", failed)


# ------------------------------------------------------------------------------------------------------------ scenarios
class Scenarios(Base):
    def run_named(self, h, fn):
        steps = scenarios.run_scenario(fn, h, Built.src[h])
        bad = [(s.name, s.detail) for s in steps if not s.ok]
        self.assertEqual(bad, [])
        self.assertGreater(len(steps), 2)

    def test_b_inpatient_admission_to_discharge(self):
        self.run_named(B, scenarios.b_inpatient_admission_to_discharge)

    def test_b_shift_transition(self):
        self.run_named(B, scenarios.b_shift_transition)

    def test_b_feed_down_and_recovery(self):
        self.run_named(B, scenarios.b_feed_down_and_recovery)

    def test_b_isolation_and_bad_records(self):
        self.run_named(B, scenarios.b_isolation_and_bad_records)

    def test_a_manual_insurance_missed_accept_reopen(self):
        self.run_named(A, scenarios.a_manual_insurance_missed_accept_reopen)

    def test_a_unavailable_and_stale(self):
        self.run_named(A, scenarios.a_unavailable_and_stale)

    def test_a_night_unstaffed(self):
        self.run_named(A, scenarios.a_night_unstaffed)

    def test_every_scenario_is_covered_by_a_test(self):
        names = {n for n in dir(self) if n.startswith("test_")}
        for fns in scenarios.SCENARIOS.values():
            for fn in fns:
                self.assertIn(f"test_{fn.__name__}", names)


# ------------------------------------------------------------------------------------------------------------ environment
class EnvironmentPrep(Base):
    def test_prepare_clears_demo_values_and_binds_the_hospital(self):
        db = Built.tmp / "prep.db"
        env = environment.prepare(B, db, Built.copy(B, "prep"))
        p = env.store.get_patient("PT-1001")
        self.assertEqual(p["hospital"], env.hospital.hospital_name)
        self.assertTrue(all(p[c] is None for c in environment.PORT_COLUMNS))
        self.assertTrue(all((p["facts"] or {}).get(k) is None for k in environment.PORT_FACTS))
        self.assertEqual(env.store.deployment_meta()["hospital_id"], B)
        with self.assertRaises(Exception):
            from asknone_hospital.storage import Store
            Store(str(db))                                     # the demo manifest cannot open a Hospital B database

    def test_prepare_refuses_the_default_demo_database(self):
        with self.assertRaises(ValueError):
            environment.prepare(B, environment.DEMO_DB, Built.src[B])

    def test_staff_scope_enforces_team_and_the_roster_assigns_on_duty_people(self):
        env = environment.prepare(A, Built.tmp / "staff.db", Built.copy(A, "staff"))
        from asknone_hospital.agent import handle_message
        conv = env.store.create_conversation("PT-1006")
        r = handle_message(env.store, env.store.get_patient("PT-1006"), conv, "What is my insurance status?", now=T0)
        h = env.store.get_handoff(r["handoff_id"])
        on_duty = [s["staff_id"] for s in env.shifts if s["team"] == "Insurance & billing desk" and s["role"] == "primary"
                   and fm.parse_time(s["starts_at"]) <= T0 < fm.parse_time(s["ends_at"])]
        self.assertEqual([h["assigned_staff_id"]], on_duty)
        with self.assertRaises(PermissionError):
            env.staff(env.member("Front office")).accept(h["id"], now=T0)
        self.assertTrue(env.staff(on_duty[0]).accept(h["id"], now=T0 + timedelta(minutes=3)))


# ------------------------------------------------------------------------------------------------------------ boundaries
class Boundaries(unittest.TestCase):
    def imports(self, path):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        out = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                out |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                out.add(node.module)
        return out

    def test_the_app_never_imports_the_dataset_tooling(self):
        for p in list((ROOT / "asknone_hospital").rglob("*.py")) + list((ROOT / "ui").rglob("*.py")) + [ROOT / "app.py"]:
            self.assertFalse(any(m.startswith("synthetic_env") for m in self.imports(p)), p)

    def test_dataset_tooling_and_synthetic_adapters_never_touch_mimic_or_an_llm(self):
        files = list((ROOT / "synthetic_env").rglob("*.py")) + [ROOT / "asknone_hospital" / "ports" / "synthetic_source.py",
                                                                ROOT / "asknone_hospital" / "ports" / "fhir_r4_mapping.py"]
        for p in files:
            mods = self.imports(p)
            self.assertFalse(any("mimic" in m or "llm" in m or m == "anthropic" for m in mods), (p, mods))

    def test_no_restricted_dataset_is_fetched_or_read(self):
        for p in (ROOT / "synthetic_env").rglob("*.py"):
            text = p.read_text(encoding="utf-8").lower()
            for name in ("sparcs", "nidaan", "physionet", "mimic"):
                self.assertNotIn(name, text, p)

    def test_generated_people_are_labelled_demo(self):
        for h in (A, B):
            for s in operational.staff_directory(h)["staff"]:
                self.assertIn("(demo)", s["display_name"])


if __name__ == "__main__":
    unittest.main()
