"""MIMIC data validation: patient lookup, admission mapping, chronological history, lab records, patient-to-encounter mapping,
the staff authorization boundary and cross-session isolation. Uses ONLY the fabricated fixture (tests/mimic_fixture.py,
extended=True). The real dataset is validated separately by scripts/validate_mimic.py (counts only)."""
import ast
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

import tests.apptest_compat  # noqa: F401
from asknone_hospital import mimic
from asknone_hospital.mimic import access, importer, link
from asknone_hospital.mimic.access import AccessDenied, AccessPolicy, PolicyError, ScopedMimicReader
from asknone_hospital.mimic.reader import LAB_PAGE_MAX, MimicReader, parse_time
from asknone_hospital.storage import Store
from tests import mimic_fixture as fx


def setUpModule():
    # ADR-015: MIMIC is quarantined. These tests exercise the quarantined CODE against the FABRICATED fixture only (never MIMIC
    # data); the lock is lifted inside this test process alone. No setting can do this in a running app.
    global _quarantine_patch
    _quarantine_patch = mock.patch.object(mimic, "QUARANTINED", False)
    _quarantine_patch.start()


def tearDownModule():
    _quarantine_patch.stop()


ROOT = Path(__file__).resolve().parents[1]
ALL_PATIENTS = ["MIMIC-P-001", "MIMIC-P-002", "MIMIC-P-003", "MIMIC-P-004", "MIMIC-P-005"]
POLICY = {"version": 1, "identity": "unauthenticated-local-test", "staff": {
    "steward": {"display_name": "All test patients (demo)", "patients": ALL_PATIENTS},
    "staff-a": {"display_name": "Test staff A (demo)", "patients": ["MIMIC-P-001"]},
    "staff-b": {"display_name": "Test staff B (demo)", "patients": ["MIMIC-P-002"]},
    "staff-c": {"display_name": "Test staff C (demo)", "encounters": ["MIMIC-E-0005"]},
    "staff-empty": {"display_name": "No grants (demo)"},
    "staff-ghost": {"display_name": "Grant names a missing patient (demo)", "patients": ["MIMIC-P-001", "MIMIC-P-999"]},
}}


def build(tmp, orphans=False):
    src = fx.write(Path(tmp) / "src", orphans=orphans, extended=True)
    db = Path(tmp) / "mimic.sqlite"
    report = importer.run(src, db)
    return src, db, report


class Base(unittest.TestCase):
    orphans = False

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.src, cls.db, cls.report = build(cls._tmp.name, cls.orphans)
        cls.reader = MimicReader(cls.db)
        cls.policy = AccessPolicy(POLICY)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def scoped(self, staff, audit=None):
        return ScopedMimicReader(self.reader, self.policy, staff, audit=audit)

    def raw(self, sql, args=()):
        con = sqlite3.connect(f"file:{self.db.as_posix()}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in con.execute(sql, args).fetchall()]
        finally:
            con.close()


# ---------------------------------------------------------------------------------------------------------- 1. patient lookup
class PatientLookup(Base):
    def test_every_patient_is_found_by_its_exact_id_and_maps_to_its_own_subject(self):
        s = self.scoped("steward")
        mapping = {r["test_patient_id"]: r["subject_id"] for r in self.raw("SELECT * FROM map_patient")}
        self.assertEqual(sorted(mapping), ALL_PATIENTS)
        for tpid, subject in mapping.items():
            res = s.find(tpid)
            self.assertEqual((res["status"], res["test_patient_id"]), ("found", tpid))
            self.assertEqual(s.patient(tpid)["source_subject_id"], subject)

    def test_lookup_normalises_case_and_whitespace_only(self):
        s = self.scoped("steward")
        self.assertEqual(s.find("  mimic-p-004\t")["test_patient_id"], "MIMIC-P-004")
        self.assertEqual(s.find("mimic-e-0005")["test_patient_id"], "MIMIC-P-004")      # admission ID -> its own patient
        self.assertEqual(s.find("mimic-e-0005")["test_encounter_id"], "MIMIC-E-0005")

    def test_invalid_empty_and_partial_ids_never_match_anything(self):
        s = self.scoped("steward")
        for q in ("", "   ", None):
            self.assertEqual(s.find(q)["status"], "empty")
        for q in ("001", "P-001", "MIMIC-P-01", "MIMIC-P-00", "MIMIC-P-", "MIMIC-P-001x", "90000001", "99000001",
                  "MIMIC-P-001; DROP TABLE map_patient", "%", "MIMIC-P-%", "MIMIC-E-01"):
            res = s.find(q)
            self.assertEqual(res["status"], "invalid", q)
            self.assertIsNone(res["test_patient_id"])
        for q in ("MIMIC-P-999", "MIMIC-P-0001", "MIMIC-E-9999"):                  # well-formed but unknown
            self.assertEqual(s.find(q)["status"], "no_match", q)

    def test_ids_are_unique_by_construction(self):
        rows = self.raw("SELECT COUNT(*) AS n, COUNT(DISTINCT test_patient_id) AS a, COUNT(DISTINCT subject_id) AS b FROM map_patient")
        self.assertEqual(rows[0]["n"], rows[0]["a"])
        self.assertEqual(rows[0]["n"], rows[0]["b"])
        copy = Path(self._tmp.name) / "dup.sqlite"
        shutil.copy(self.db, copy)
        con = sqlite3.connect(copy)
        try:
            for sql in ("INSERT INTO map_patient VALUES ('MIMIC-P-001','12345','x')",       # same test ID twice
                        "INSERT INTO map_patient VALUES ('MIMIC-P-777','90000001','x')",    # same subject twice
                        "INSERT INTO map_encounter VALUES ('MIMIC-E-0777','99000001','90000001','MIMIC-P-001','x')"):
                with self.assertRaises(sqlite3.IntegrityError):
                    con.execute(sql)
        finally:
            con.close()

    def test_patients_with_several_or_no_admissions(self):
        s = self.scoped("steward")
        self.assertEqual([e["test_encounter_id"] for e in s.encounters("MIMIC-P-004")],
                         ["MIMIC-E-0004", "MIMIC-E-0005", "MIMIC-E-0006"])          # chronological
        self.assertEqual(s.encounters("MIMIC-P-005"), [])                          # no admissions: empty, not an error
        self.assertEqual(s.transfers_without_admission("MIMIC-P-005"), [])
        self.assertEqual(s.labs_without_admission("MIMIC-P-005")["total"], 0)
        self.assertEqual(s.encounters("MIMIC-P-003"), [])                          # ED visit only
        ed = s.transfers_without_admission("MIMIC-P-003")
        self.assertEqual([t["eventtype"] for t in ed], ["ED"])

    def test_out_of_scope_and_unknown_ids_get_the_same_answer_but_are_audited_differently(self):
        log = []
        a = self.scoped("staff-a", audit=lambda **k: log.append(k))
        self.assertEqual(a.find("MIMIC-P-002"), a.find("MIMIC-P-999") | {"query": "MIMIC-P-002"})
        self.assertEqual([(e["action"], e["outcome"]) for e in log], [("lookup", "denied"), ("lookup", "not_found")])
        self.assertEqual(a.find("MIMIC-E-0003")["status"], "no_match")              # another patient's admission

    def test_a_grant_naming_a_missing_patient_is_harmless(self):
        g = self.scoped("staff-ghost")
        self.assertEqual(g.find("MIMIC-P-999")["status"], "no_match")
        self.assertEqual([p["test_patient_id"] for p in g.list_patients()], ["MIMIC-P-001"])
        with self.assertRaises(KeyError):
            g.patient("MIMIC-P-999")                                              # in scope but absent: not found, no data


# -------------------------------------------------------------------------------------------- 2. admission / encounter mapping
class AdmissionMapping(Base):
    def test_every_admission_maps_to_the_right_patient_with_source_values(self):
        s = self.scoped("steward")
        adm = {r["hadm_id"]: r for r in self.raw("SELECT * FROM hosp_admissions")}
        maps = self.raw("SELECT me.*, mp.subject_id AS p_subject FROM map_encounter me JOIN map_patient mp USING (test_patient_id)")
        self.assertEqual(len(maps), len(adm))
        for m in maps:
            enc = s.encounter(m["test_patient_id"], m["test_encounter_id"])
            src = adm[m["hadm_id"]]
            self.assertEqual(enc["source_hadm_id"], m["hadm_id"])
            self.assertEqual(enc["source_subject_id"], m["p_subject"])
            self.assertEqual(src["subject_id"], m["p_subject"])
            for col in ("admittime", "dischtime", "deathtime", "admission_type", "admission_location", "discharge_location",
                        "edregtime", "edouttime", "hospital_expire_flag"):
                self.assertEqual(enc[col], src[col], col)
            self.assertEqual(enc["source_row"], src["_src_row"])
            hadm = m["hadm_id"]
            for fn, table in ((s.transfers, "hosp_transfers"), (s.services, "hosp_services"), (s.icu_stays, "icu_icustays")):
                n = self.raw(f"SELECT COUNT(*) AS n FROM {table} WHERE hadm_id=?", (hadm,))[0]["n"]
                self.assertEqual(len(fn(m["test_patient_id"], m["test_encounter_id"])), n, table)

    def test_incomplete_admissions_keep_missing_values_missing(self):
        s = self.scoped("steward")
        e4 = s.encounter("MIMIC-P-004", "MIMIC-E-0004")
        self.assertIsNone(e4["admission_location"])
        self.assertEqual(e4["edouttime"], "2180-01-01 09:30:00")
        e6 = s.encounter("MIMIC-P-004", "MIMIC-E-0006")
        self.assertIsNone(e6["discharge_location"])
        e3 = s.encounter("MIMIC-P-002", "MIMIC-E-0003")
        self.assertIsNone(e3["dischtime"])
        self.assertEqual(s.icu_stays("MIMIC-P-004", "MIMIC-E-0004"), [])

    def test_corrupted_mapping_can_never_attach_another_patients_admission(self):
        copy = Path(self._tmp.name) / "corrupt.sqlite"
        shutil.copy(self.db, copy)
        con = sqlite3.connect(copy)
        con.execute("UPDATE map_encounter SET subject_id='90000002' WHERE test_encounter_id='MIMIC-E-0001'")
        con.execute("UPDATE map_encounter SET test_patient_id='MIMIC-P-002', subject_id='90000002' "
                    "WHERE test_encounter_id='MIMIC-E-0002'")
        con.commit()
        con.close()
        r = MimicReader(copy)
        with self.assertRaises(PermissionError):
            r.encounter("MIMIC-P-001", "MIMIC-E-0001")          # map subject no longer matches the admission row
        with self.assertRaises(PermissionError):
            r.journey("MIMIC-P-002", "MIMIC-E-0002")            # map says P-002 but the admission belongs to P-001's subject
        with self.assertRaises(PermissionError):
            r.encounter("MIMIC-P-001", "MIMIC-E-0002")          # and the real owner is refused too: the map disagrees


# ------------------------------------------------------------------------------------------------- 3. chronological history
class History(Base):
    def test_journey_follows_parsed_source_times_with_missing_times_last_and_marked(self):
        s = self.scoped("steward")
        j = s.journey("MIMIC-P-004", "MIMIC-E-0004")
        recorded = [e for e in j if e["time_status"] == "recorded"]
        missing = [e for e in j if e["time_status"] == "missing"]
        self.assertEqual(j, recorded + missing)
        self.assertEqual([parse_time(e["time"])[1] for e in recorded], sorted(parse_time(e["time"])[1] for e in recorded))
        self.assertEqual(len(missing), 2)
        self.assertTrue(all(e["time"] is None for e in missing))
        events = [e["event"] for e in recorded]
        self.assertEqual(events[:4], ["Emergency department registration", "Emergency department",
                                      "Emergency department departure", "Hospital admission"])
        self.assertEqual(events[-2:], ["Discharge recorded in transfers table", "Hospital discharge"])   # same time here
        self.assertEqual(sum(e["source_table"] == "hosp_transfers" for e in j),
                         len(s.transfers("MIMIC-P-004", "MIMIC-E-0004")))     # no transfer row is dropped

    def test_every_history_entry_traces_back_to_its_source_row(self):
        s = self.scoped("steward")
        col = {"hosp_transfers": "intime", "hosp_services": "transfertime", "hosp_admissions": None, "icu_icustays": None}
        for m in self.raw("SELECT test_patient_id, test_encounter_id FROM map_encounter"):
            for e in s.journey(m["test_patient_id"], m["test_encounter_id"]):
                row = self.raw(f'SELECT * FROM "{e["source_table"]}" WHERE _src_row=?', (e["source_row"],))
                self.assertEqual(len(row), 1)
                row = row[0]
                if e["source_table"] == "hosp_admissions":
                    self.assertEqual(row[e["source_key"]], e["time"])
                elif e["source_table"] == "icu_icustays":
                    self.assertIn(e["time"], (row["intime"], row["outtime"]))
                else:
                    self.assertEqual(row[col[e["source_table"]]], e["time"])

    def test_transfer_service_and_icu_lists_put_missing_times_last(self):
        s = self.scoped("steward")
        tr = s.transfers("MIMIC-P-004", "MIMIC-E-0004")
        self.assertEqual([t["source_transfer_id"] for t in tr], ["31000020", "31000021", "31000023", "31000022"])
        self.assertIsNone(tr[-1]["intime"])
        sv = s.services("MIMIC-P-004", "MIMIC-E-0004")
        self.assertEqual([x["curr_service"] for x in sv], ["ZZSVC3", "ZZSVC4"])
        self.assertIsNone(sv[-1]["transfertime"])

    def test_parse_time_distinguishes_missing_unreadable_and_recorded(self):
        self.assertEqual(parse_time(None), ("missing", None))
        self.assertEqual(parse_time(""), ("missing", None))
        self.assertEqual(parse_time("not a time")[0], "unparseable")
        self.assertEqual(parse_time("2150-01-05 06:30:00")[0], "recorded")


# ------------------------------------------------------------------------------------------------------------ 4. lab records
class LabRecords(Base):
    def test_values_units_ranges_and_flags_are_returned_exactly_as_recorded(self):
        s = self.scoped("steward")
        page = s.lab_records("MIMIC-P-004", "MIMIC-E-0004", limit=LAB_PAGE_MAX)
        self.assertEqual(page["total"], 255)
        raw = {r["_src_row"]: r for r in self.raw("SELECT * FROM hosp_labevents")}
        for rec in page["rows"]:
            src = raw[rec["source_row"]]
            self.assertEqual(rec["source_table"], "hosp_labevents")
            self.assertEqual(rec["source_labevent_id"], src["labevent_id"])
            for c in ("charttime", "value", "valuenum", "valueuom", "ref_range_lower", "ref_range_upper", "flag", "comments",
                      "priority", "itemid", "specimen_id"):
                self.assertEqual(rec[c], src[c], c)
        self.assertEqual(set(page["rows"][0]), {
            "source_labevent_id", "specimen_id", "itemid", "charttime", "storetime", "value", "valuenum", "valueuom",
            "ref_range_lower", "ref_range_upper", "flag", "priority", "comments", "label", "fluid", "category", "source_row",
            "source_table"})                                                      # nothing derived or interpreted is added

    def test_missing_values_stay_missing(self):
        rows = {r["source_labevent_id"]: r for r in self.scoped("steward").lab_records(
            "MIMIC-P-004", "MIMIC-E-0004", limit=LAB_PAGE_MAX)["rows"]}
        self.assertIsNone(rows["2001"]["value"])
        self.assertEqual(rows["2001"]["comments"], fx.EXT_COMMENT)
        self.assertEqual(rows["2002"]["value"], fx.EXT_LAB_VALUE)                 # text result kept as text
        self.assertIsNone(rows["2002"]["valuenum"])
        self.assertEqual((rows["2003"]["ref_range_lower"], rows["2003"]["ref_range_upper"]), ("4", None))
        self.assertIsNone(rows["2004"]["label"])                                    # itemid without a dictionary entry
        self.assertIsNone(rows["2005"]["charttime"])
        self.assertIsNone(rows["1001"]["flag"])                                     # no flag recorded (not "normal")
        self.assertEqual(rows["1007"]["flag"], "abnormal")

    def test_many_records_paginate_completely_in_time_order_with_missing_times_last(self):
        s = self.scoped("steward")
        seen, offset = [], 0
        while True:
            page = s.lab_records("MIMIC-P-004", "MIMIC-E-0004", limit=40, offset=offset)
            self.assertEqual(page["total"], 255)
            if not page["rows"]:
                break
            seen += page["rows"]
            offset += 40
        self.assertEqual(len(seen), 255)
        self.assertEqual(len({r["source_row"] for r in seen}), 255)
        times = [r["charttime"] for r in seen]
        self.assertIsNone(times[-1])
        self.assertEqual(times[:-1], sorted(times[:-1]))
        self.assertEqual(s.lab_records("MIMIC-P-004", "MIMIC-E-0004", limit=10 ** 9)["limit"], LAB_PAGE_MAX)

    def test_same_test_filter_and_test_list(self):
        s = self.scoped("steward")
        tests = {t["itemid"]: t["records"] for t in s.lab_tests("MIMIC-P-004", "MIMIC-E-0004")}
        self.assertEqual(tests, {"51234": 250, "51300": 4, "59999": 1})
        only = s.lab_records("MIMIC-P-004", "MIMIC-E-0004", itemid="51234", limit=LAB_PAGE_MAX)
        self.assertEqual(only["total"], 250)
        self.assertEqual({r["itemid"] for r in only["rows"]}, {"51234"})

    def test_labs_without_admission_are_kept_apart_and_need_a_whole_patient_grant(self):
        s = self.scoped("steward")
        out = s.labs_without_admission("MIMIC-P-004")
        self.assertEqual([r["source_labevent_id"] for r in out["rows"]], ["2007", "2008"])
        for e in ("MIMIC-E-0004", "MIMIC-E-0005", "MIMIC-E-0006"):
            ids = {r["source_labevent_id"] for r in s.lab_records("MIMIC-P-004", e, limit=LAB_PAGE_MAX)["rows"]}
            self.assertFalse(ids & {"2007", "2008"})
        c = self.scoped("staff-c")                                     # granted one admission of P-004 only
        for fn in (c.labs_without_admission, c.lab_tests_without_admission, c.transfers_without_admission):
            with self.assertRaises(AccessDenied):
                fn("MIMIC-P-004")


# ----------------------------------------------------------------------------- 5. authorization and isolation (service level)
class Authorization(Base):
    ENC_METHODS = ("encounter", "transfers", "services", "icu_stays", "journey", "event_counts", "lab_references",
                   "lab_records", "lab_tests")
    PAT_METHODS = ("patient", "encounters", "labs_without_admission", "lab_tests_without_admission",
                   "transfers_without_admission")

    def assert_denied(self, s, tpid, teid=None):
        for m in self.PAT_METHODS:
            with self.assertRaises(AccessDenied, msg=m):
                getattr(s, m)(tpid)
        if teid:
            for m in self.ENC_METHODS:
                with self.assertRaises(AccessDenied, msg=m):
                    getattr(s, m)(tpid, teid)

    def test_a_sees_a_b_sees_b_and_neither_sees_the_other(self):
        a, b = self.scoped("staff-a"), self.scoped("staff-b")
        self.assertEqual([p["test_patient_id"] for p in a.list_patients()], ["MIMIC-P-001"])
        self.assertEqual([p["test_patient_id"] for p in b.list_patients()], ["MIMIC-P-002"])
        self.assertTrue(a.journey("MIMIC-P-001", "MIMIC-E-0001"))
        self.assertTrue(b.journey("MIMIC-P-002", "MIMIC-E-0003"))
        self.assert_denied(a, "MIMIC-P-002", "MIMIC-E-0003")
        self.assert_denied(b, "MIMIC-P-001", "MIMIC-E-0001")
        for p in ("MIMIC-P-003", "MIMIC-P-004", "MIMIC-P-005"):
            self.assert_denied(a, p)
            self.assert_denied(b, p)

    def test_manually_changed_identifiers_cannot_cross_the_boundary(self):
        a = self.scoped("staff-a")
        with self.assertRaises(AccessDenied):
            a.journey("MIMIC-P-001", "MIMIC-E-0003")            # own patient ID + another patient's admission
        with self.assertRaises(AccessDenied):
            a.lab_records("MIMIC-P-002", "MIMIC-E-0001")        # other patient ID + own admission
        with self.assertRaises(AccessDenied):
            a.patient("MIMIC-P-999")                            # out of scope is denied before existence is checked
        for bad in (None, 1, ["MIMIC-P-001"], " MIMIC-P-001", "mimic-p-001"):
            with self.assertRaises(AccessDenied):
                a.patient(bad)                                  # only the exact in-scope string is accepted
        c = self.scoped("staff-c")
        self.assertEqual([p["test_patient_id"] for p in c.list_patients()], ["MIMIC-P-004"])
        self.assertEqual(c.list_patients()[0]["admissions"], 1)
        self.assertEqual([e["test_encounter_id"] for e in c.encounters("MIMIC-P-004")], ["MIMIC-E-0005"])
        self.assertTrue(c.lab_records("MIMIC-P-004", "MIMIC-E-0005")["total"] >= 1)
        self.assert_denied(c, "MIMIC-P-001", "MIMIC-E-0001")
        for m in self.ENC_METHODS:
            with self.assertRaises(AccessDenied, msg=m):
                getattr(c, m)("MIMIC-P-004", "MIMIC-E-0004")    # sibling admission of the same patient
            with self.assertRaises(AccessDenied, msg=m):
                getattr(c, m)("MIMIC-P-001", "MIMIC-E-0005")    # granted admission under a different patient's ID
        self.assertIsNone(c.encounter_owner("MIMIC-E-0004"))
        self.assertEqual(c.find("MIMIC-E-0004")["status"], "no_match")

    def test_invalid_or_missing_identity_and_policy_are_denied(self):
        for staff in (None, "", "nobody", "STAFF-A", "staff-a "):
            with self.assertRaises(AccessDenied):
                self.scoped(staff)
        with self.assertRaises(AccessDenied):
            ScopedMimicReader(self.reader, None, "staff-a")
        with self.assertRaises(AccessDenied):
            ScopedMimicReader(self.reader, {"staff-a": {"patients": ALL_PATIENTS}}, "staff-a")   # a raw dict is not a policy
        empty = self.scoped("staff-empty")
        self.assertEqual(empty.list_patients(), [])
        self.assert_denied(empty, "MIMIC-P-001", "MIMIC-E-0001")
        with mock.patch.dict(os.environ, {"ASKNONE_MIMIC_ACCESS_FILE": ""}):
            self.assertIsNone(AccessPolicy.from_env())

    def test_grants_come_from_the_policy_not_the_caller(self):
        import inspect
        self.assertEqual(list(inspect.signature(ScopedMimicReader).parameters), ["reader", "policy", "staff_id", "audit"])
        a = self.scoped("staff-a")
        with self.assertRaises(AccessDenied):
            a.patient("MIMIC-P-002")

    def test_malformed_policies_fail_closed(self):
        good = json.loads(json.dumps(POLICY))
        bad = []
        for mutate in (lambda d: d.update(version=2), lambda d: d.update(identity="oidc"), lambda d: d.update(extra=1),
                       lambda d: d["staff"]["staff-a"].update(patients="*"),
                       lambda d: d["staff"]["staff-a"].update(patients=["*"]),
                       lambda d: d["staff"]["staff-a"].update(patients=["90000001"]),
                       lambda d: d["staff"]["staff-a"].update(encounters=["MIMIC-P-001"]),
                       lambda d: d["staff"]["staff-a"].update(role="admin"),
                       lambda d: d["staff"]["staff-a"].pop("display_name"),
                       lambda d: d["staff"].update({"Bad ID": {"display_name": "x"}}),
                       lambda d: d.update(staff={})):
            d = json.loads(json.dumps(good))
            mutate(d)
            bad.append(d)
        for d in bad:
            with self.assertRaises(PolicyError):
                AccessPolicy(d)
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "p.json"
            f.write_text("{not json", encoding="utf-8")
            with self.assertRaises(PolicyError):
                AccessPolicy.from_file(f)
            with self.assertRaises(PolicyError):
                AccessPolicy.from_file(Path(t) / "missing.json")
        AccessPolicy(json.loads((ROOT / "mimic_access.example.json").read_text(encoding="utf-8")))   # the shipped example is valid

    def test_every_decision_is_audited_with_opaque_ids_only(self):
        log = []
        a = self.scoped("staff-a", audit=lambda **k: log.append(k))
        a.journey("MIMIC-P-001", "MIMIC-E-0001")
        with self.assertRaises(AccessDenied):
            a.lab_records("MIMIC-P-002", "MIMIC-E-0003")
        self.assertEqual([(e["action"], e["outcome"]) for e in log], [("journey", "allowed"), ("lab_records", "denied")])
        self.assertTrue(all(e["staff_id"] == "staff-a" and "unauthenticated" in e["actor"] for e in log))
        blob = json.dumps(log)
        for marker in fx.LEAK_MARKERS + fx.EXT_MARKERS + ["90000001", "99000001"]:
            self.assertNotIn(marker, blob)

    def test_link_to_the_coordination_workflow_goes_through_the_boundary(self):
        with tempfile.TemporaryDirectory() as t:
            store = Store(os.path.join(t, "app.db"))
            a = self.scoped("staff-a")
            with self.assertRaises(AccessDenied):
                link.link_encounter(store, a, "MIMIC-P-002", "MIMIC-E-0003", 6, a.actor)
            pid, created = link.link_encounter(store, a, "MIMIC-P-001", "MIMIC-E-0001", 6, a.actor)
            self.assertTrue(created)
            self.assertIn("[staff-a]", link.get_link(store, pid)["created_by"])

    def test_the_ui_never_reads_through_the_unscoped_reader(self):
        """Static half of the 'no bypass' check (the dynamic half is UiAccess.test_ui_reads_only_through_the_boundary)."""
        for f in [ROOT / "app.py"] + sorted((ROOT / "ui").glob("*.py")):
            tree = ast.parse(f.read_text(encoding="utf-8"))
            names = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and \
                        getattr(node.value.func, "id", None) == "MimicReader":
                    names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in names:
                    self.fail(f"{f.name} calls {node.value.id}.{node.attr} on an unscoped MimicReader")


class OrphansAndStability(Base):
    orphans = True

    def test_orphans_are_counted_and_never_attached(self):
        c = self.report["checks"]
        self.assertEqual(c["hosp_transfers: hadm_id not in admissions (orphan)"]["count"], 1)
        self.assertEqual(c["hosp_labevents: subject_id not in patients (orphan)"]["count"], 1)
        self.assertEqual(c["mapping: admissions without a test encounter ID"]["count"], 0)
        s = self.scoped("steward")
        for m in self.raw("SELECT test_patient_id, test_encounter_id FROM map_encounter"):
            self.assertNotIn("ZZ Orphan", json.dumps(s.transfers(m["test_patient_id"], m["test_encounter_id"])))
        self.assertNotIn("90000099", json.dumps([s.labs_without_admission(p, limit=LAB_PAGE_MAX) for p in ALL_PATIENTS]))

    def test_mapping_is_stable_across_reimports_and_identical_on_a_fresh_import(self):
        q = "SELECT test_patient_id, subject_id FROM map_patient UNION ALL SELECT test_encounter_id, hadm_id FROM map_encounter"
        before = sorted(map(tuple, (r.values() for r in self.raw(q))))
        importer.run(self.src, self.db)
        importer.run(self.src, self.db, force=True)
        self.assertEqual(sorted(map(tuple, (r.values() for r in self.raw(q)))), before)
        with tempfile.TemporaryDirectory() as t:
            fresh = Path(t) / "fresh.sqlite"
            importer.run(self.src, fresh)
            con = sqlite3.connect(fresh)
            try:
                self.assertEqual(sorted(con.execute(q).fetchall()), before)
            finally:
                con.close()


# --------------------------------------------------------------------------------------------- 6. UI: access and isolation
class UiAccess(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        _, cls.mdb, _ = build(cls._tmp.name)
        cls.policy = Path(cls._tmp.name) / "access.json"
        cls.policy.write_text(json.dumps(POLICY), encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def setUp(self):
        self.appdb = os.path.join(self._tmp.name, f"ui-{self._testMethodName}.db")
        self.env(ASKNONE_MIMIC_ACCESS_FILE=str(self.policy))

    def env(self, **extra):
        p = mock.patch.dict(os.environ, {"ASKNONE_DB_PATH": self.appdb, "ASKNONE_MIMIC_DB_PATH": str(self.mdb), **extra})
        p.start()
        self.addCleanup(p.stop)

    def app(self, staff=None):
        from tests.auth_helpers import mint_staff_token
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        at.session_state["view"] = "app"
        at.session_state["staff_token"] = mint_staff_token()     # the internal section needs a verified staff session (ADR-009)
        at.run()
        nav = at.sidebar.radio(key="nav")
        nav.set_value(nav.options[-1]).run()
        self.ok(at)
        if staff:
            at.selectbox(key="mimic_identity_choice").select(staff).run()
            at.button(key="mimic_start_session").click().run()
            self.ok(at)
        return at

    def ok(self, at):
        self.assertFalse(at.exception, [e.value for e in at.exception])

    @staticmethod
    def text(at):
        return " ".join([x.value for x in list(at.warning) + list(at.error) + list(at.info) + list(at.markdown) + list(at.caption)])

    def plant(self, at, **values):
        """Put a value into the session while the MIMIC widgets are off-screen (AppTest cannot hold an out-of-options value
        in a rendered selectbox), then come back to the section: the same path as a stale or tampered session value."""
        nav = at.sidebar.radio(key="nav")
        nav.set_value(nav.options[1]).run()
        for k, v in values.items():
            at.session_state[k] = v
        at.sidebar.radio(key="nav").set_value(nav.options[-1]).run()

    def records_shown(self, at):
        return len(at.table) + len(at.dataframe)

    def test_no_policy_or_no_identity_shows_no_records(self):
        self.env(ASKNONE_MIMIC_ACCESS_FILE="")
        at = self.app()
        self.assertIn("No MIMIC access policy is configured", self.text(at))
        self.assertEqual(self.records_shown(at), 0)
        self.assertEqual(len([s for s in at.selectbox if s.key == "mimic_patient"]), 0)

        bad = Path(self._tmp.name) / "bad.json"
        bad.write_text(json.dumps({**POLICY, "version": 9}), encoding="utf-8")
        self.env(ASKNONE_MIMIC_ACCESS_FILE=str(bad))
        at = self.app()
        self.assertIn("access policy is invalid", self.text(at))
        self.assertEqual(self.records_shown(at), 0)

        self.env(ASKNONE_MIMIC_ACCESS_FILE=str(self.policy))
        at = self.app()                                              # policy present but no identity chosen
        self.assertIn("NOT authenticated", self.text(at))
        self.assertEqual(self.records_shown(at), 0)
        self.assertEqual(len([s for s in at.selectbox if s.key == "mimic_patient"]), 0)

    def test_staff_sees_only_their_patients_and_unauthorised_attempts_are_refused_and_audited(self):
        at = self.app("staff-a")
        self.assertEqual(at.selectbox(key="mimic_patient").options[0].split(" · ")[0], "MIMIC-P-001")
        self.assertEqual(len(at.selectbox(key="mimic_patient").options), 1)
        at.text_input(key="mimic_lookup").input("MIMIC-P-002").run()        # typed lookup of another patient
        at.button(key="mimic_find").click().run()
        self.ok(at)
        self.assertIn(access.NO_MATCH, self.text(at))
        self.assertEqual(self.records_shown(at), 0)
        self.plant(at, mimic_patient="MIMIC-P-002")                      # selection planted into the session
        self.ok(at)
        self.assertIn("not in your authorised scope", self.text(at))
        self.assertEqual(self.records_shown(at), 0)
        at.text_input(key="mimic_lookup").input("mimic-e-0001").run()       # exact admission ID in scope
        at.button(key="mimic_find").click().run()
        self.ok(at)
        self.assertIn("MIMIC-E-0001 · historical admission of MIMIC-P-001", self.text(at))
        self.assertGreater(len(at.table), 0)
        self.assertEqual(len(at.dataframe), 0)                              # no download toolbar anywhere in the section
        audit = Store(self.appdb).list_audit(500)
        denied = [json.loads(e["details"]) for e in audit if e["event_type"] == "mimic.denied"]
        self.assertTrue(any(d["test_patient_id"] == "MIMIC-P-002" for d in denied))
        blob = json.dumps([e["details"] for e in audit if e["event_type"].startswith("mimic.")])
        for marker in fx.LEAK_MARKERS + fx.EXT_MARKERS:
            self.assertNotIn(marker, blob)

    def test_lookup_of_a_granted_but_missing_patient_does_not_crash(self):
        at = self.app("staff-ghost")
        at.text_input(key="mimic_lookup").input("MIMIC-P-999").run()
        at.button(key="mimic_find").click().run()
        self.ok(at)
        self.assertIn(access.NO_MATCH, self.text(at))
        self.assertEqual(self.records_shown(at), 0)

    def test_two_sessions_never_share_identity_selection_or_records(self):
        a = self.app("staff-a")
        b = self.app("staff-b")
        a.selectbox(key="mimic_patient").select("MIMIC-P-001").run()
        self.ok(a)
        b.run()
        self.ok(b)
        self.assertEqual(b.session_state["mimic_staff_id"], "staff-b")
        self.assertIsNone(b.selectbox(key="mimic_patient").value)          # A's selection did not leak into B
        self.assertEqual([o.split(" · ")[0] for o in b.selectbox(key="mimic_patient").options], ["MIMIC-P-002"])
        b.selectbox(key="mimic_patient").select("MIMIC-P-002").run()
        a.run()
        self.assertEqual(a.selectbox(key="mimic_patient").value, "MIMIC-P-001")
        self.assertIn("historical admission of MIMIC-P-001", self.text(a))
        self.assertNotIn("MIMIC-P-002", self.text(a))
        self.assertIn("historical admission of MIMIC-P-002", self.text(b))
        self.assertNotIn("MIMIC-P-001", self.text(b))
        tables_b = " ".join(t.value.to_csv() for t in b.table)
        self.assertNotIn("99000001", tables_b)                               # A's admission never appears in B's tables

    def test_ending_the_session_clears_every_selection(self):
        at = self.app("steward")
        at.selectbox(key="mimic_patient").select("MIMIC-P-004").run()
        at.selectbox(key="mimic_enc_MIMIC-P-004").select("MIMIC-E-0005").run()
        self.ok(at)
        self.assertIn("MIMIC-E-0005 · historical admission of MIMIC-P-004", self.text(at))
        at.button(key="mimic_end_session").click().run()
        self.ok(at)
        self.assertNotIn("mimic_staff_id", at.session_state)
        self.assertNotIn("mimic_patient", at.session_state)
        self.assertNotIn("mimic_enc_MIMIC-P-004", at.session_state)
        self.assertEqual(self.records_shown(at), 0)
        at.selectbox(key="mimic_identity_choice").select("staff-b").run()
        at.button(key="mimic_start_session").click().run()
        self.assertIsNone(at.selectbox(key="mimic_patient").value)

    def test_lab_tab_paginates_and_encounter_grant_hides_patient_level_records(self):
        at = self.app("steward")
        at.selectbox(key="mimic_patient").select("MIMIC-P-004").run()
        self.ok(at)
        self.assertIn("255 lab record(s); showing 1–100", self.text(at))
        at.number_input(key="mimic_lab_MIMIC-E-0004_page_None").set_value(3).run()
        self.ok(at)
        self.assertIn("showing 201–255", self.text(at))
        lab = next(t.value for t in at.table if "Result (as recorded)" in t.value.columns and len(t.value) == 55)
        self.assertEqual(lab["Time (shifted)"].iloc[-1], "not recorded")
        self.assertEqual(list(lab.index)[:1], [201])
        at.selectbox(key="mimic_lab_MIMIC-E-0004_test").select("51300").run()      # one test, several records
        self.ok(at)
        self.assertIn("4 lab record(s) for this test", self.text(at))
        lab = next(t.value for t in at.table if "Result (as recorded)" in t.value.columns and len(t.value) == 4)
        self.assertEqual(lab["Time (shifted)"].iloc[-1], "not recorded")
        self.assertIn("no value recorded", list(lab["Result (as recorded)"]))
        self.assertIn(fx.EXT_LAB_VALUE, list(lab["Result (as recorded)"]))
        self.assertIn(fx.EXT_COMMENT, list(lab["Comment (as recorded)"]))
        self.assertIn("4 – not recorded", list(lab["Reference range (as recorded)"]))
        self.assertIn("Records without an admission", " ".join(t.label for t in at.tabs))
        self.assertIn("valid records, not errors", self.text(at))

        c = self.app("staff-c")
        self.assertEqual([o.split(" · ")[0] for o in c.selectbox(key="mimic_patient").options], ["MIMIC-P-004"])
        c.selectbox(key="mimic_patient").select("MIMIC-P-004").run()
        self.ok(c)
        self.assertEqual(c.selectbox(key="mimic_enc_MIMIC-P-004").options[0].split(" · ")[0], "MIMIC-E-0005")
        self.assertEqual(len(c.selectbox(key="mimic_enc_MIMIC-P-004").options), 1)
        self.assertIn("records that are not tied to an admission are not shown", self.text(c))
        self.plant(c, mimic_patient="MIMIC-P-004", **{"mimic_enc_MIMIC-P-004": "MIMIC-E-0004"})               # sibling admission planted into the session
        self.ok(c)
        self.assertIn("not in your authorised scope", self.text(c))
        self.assertNotIn("MIMIC-E-0004 · historical admission", self.text(c))

    def test_ui_reads_only_through_the_boundary(self):
        """Dynamic half of the 'no bypass' check: every MimicReader data method refuses callers outside the service layer."""
        allowed = {"asknone_hospital.mimic.access", "asknone_hospital.mimic.reader"}
        calls = []

        def guard(name, fn):
            def wrapped(*a, **k):
                caller = sys._getframe(1).f_globals.get("__name__")
                calls.append((name, caller))
                if caller not in allowed:
                    raise AssertionError(f"{name} called directly from {caller}")
                return fn(*a, **k)
            return wrapped

        for name in ("list_patients", "patient", "encounters", "encounter", "transfers", "services", "icu_stays", "journey",
                     "event_counts", "lab_references", "lab_records", "lab_tests", "labs_without_admission",
                     "lab_tests_without_admission", "transfers_without_admission", "encounter_owner"):
            p = mock.patch.object(MimicReader, name, guard(name, getattr(MimicReader, name)))
            p.start()
            self.addCleanup(p.stop)
        at = self.app("steward")
        at.selectbox(key="mimic_patient").select("MIMIC-P-004").run()
        self.ok(at)
        self.assertIn("historical admission of MIMIC-P-004", self.text(at))
        self.assertTrue(calls)
        self.assertTrue(all(c in allowed for _, c in calls))


if __name__ == "__main__":
    unittest.main()
