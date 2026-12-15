"""Read-only service layer over the imported MIMIC-IV Demo database (internal staff view only).

* The connection is opened with `mode=ro` AND `PRAGMA query_only=ON`: any write raises sqlite3.OperationalError.
* Callers address records only by opaque test IDs (MIMIC-P-001 / MIMIC-E-0001). An encounter is only returned together with
  the patient it belongs to; a mismatched pair raises PermissionError (patient isolation).
* This class has NO notion of who is asking. The UI and any other caller must go through `access.ScopedMimicReader`, which
  enforces the requesting staff member's authorised scope (a test checks that ui/ never touches MimicReader directly).
* Everything returned is the historical source record as stored. Nothing is interpreted, recalculated or compared: lab records
  carry the recorded value, unit, reference range and flag verbatim (`lab_records`), and every item carries its provenance
  (source table + source row + source key). Diagnoses and medications are exposed as counts only.
* Missing timestamps stay missing (None) and sort after recorded ones everywhere.
* Never pass anything returned here to an LLM.
"""
import sqlite3
from datetime import datetime
from pathlib import Path

from . import db_path as _configured_path
from . import require_not_quarantined

# The brief's priorities. Detailed clinical tables are summarised as counts only.
EVENT_COUNT_TABLES = {
    "hosp_labevents": "Laboratory events",
    "hosp_microbiologyevents": "Microbiology events",
    "hosp_emar": "Medication administration (eMAR) events",
    "hosp_prescriptions": "Prescriptions",
    "hosp_procedures_icd": "Coded procedures",
    "hosp_diagnoses_icd": "Coded diagnoses",
    "icu_chartevents": "ICU charted observations",
}


LAB_PAGE_MAX = 1000
_TS_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")


class MimicUnavailable(RuntimeError):
    pass


def parse_time(value):
    """('recorded', datetime) | ('missing', None) | ('unparseable', None). The source string itself is never altered."""
    if value is None or str(value).strip() == "":
        return "missing", None
    for fmt in _TS_FORMATS:
        try:
            return "recorded", datetime.strptime(str(value), fmt)
        except ValueError:
            pass
    return "unparseable", None


def time_sort_key(value):
    """Recorded times in true chronological order, then unparseable, then missing (never mixed into the timeline)."""
    status, dt = parse_time(value)
    return ({"recorded": 0, "unparseable": 1, "missing": 2}[status], dt or datetime.min, str(value or ""))


class MimicReader:
    def __init__(self, path=None):
        require_not_quarantined()                                # ADR-015: no read of any MIMIC file while quarantined
        path = Path(path) if path else _configured_path()
        if path is None or not Path(path).is_file():
            raise MimicUnavailable("MIMIC-IV demo database not found (set ASKNONE_MIMIC_DB_PATH; see MIMIC_IMPORT_GUIDE.md)")
        self.path = Path(path).resolve()

    # ------------------------------------------------------------------ connection
    def _con(self):
        con = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only=ON")
        return con

    def _all(self, sql, args=()):
        con = self._con()
        try:
            return [dict(r) for r in con.execute(sql, args).fetchall()]
        finally:
            con.close()

    def _one(self, sql, args=()):
        rows = self._all(sql, args)
        return rows[0] if rows else None

    def has_table(self, name):
        return self._one("SELECT 1 AS x FROM sqlite_master WHERE type='table' AND name=?", (name,)) is not None

    # ------------------------------------------------------------------ dataset
    def dataset_info(self):
        run = self._one("SELECT run_id, dataset, version, finished_at, status FROM _import_runs "
                        "WHERE status IS NOT NULL ORDER BY finished_at DESC LIMIT 1")
        files = self._all("SELECT table_name, rel_path, sha256, row_count, checksum_status FROM _source_files ORDER BY table_name")
        return {"last_run": run, "files": files}

    # ------------------------------------------------------------------ patients
    def list_patients(self):
        return self._all("""
            SELECT mp.test_patient_id, p.gender, p.anchor_age, p.anchor_year_group,
                   (SELECT COUNT(*) FROM map_encounter me WHERE me.test_patient_id = mp.test_patient_id) AS admissions
            FROM map_patient mp JOIN hosp_patients p ON p.subject_id = mp.subject_id
            ORDER BY mp.test_patient_id""")

    def patient(self, test_patient_id):
        row = self._one("""
            SELECT mp.test_patient_id, mp.subject_id AS source_subject_id, p.gender, p.anchor_age, p.anchor_year,
                   p.anchor_year_group, p.dod, p._src_row AS source_row
            FROM map_patient mp JOIN hosp_patients p ON p.subject_id = mp.subject_id WHERE mp.test_patient_id = ?""",
                        (test_patient_id,))
        if row is None:
            raise KeyError(f"unknown test patient {test_patient_id}")
        row["source_table"] = "hosp_patients"
        return row

    # ------------------------------------------------------------------ encounters
    def encounters(self, test_patient_id):
        self.patient(test_patient_id)
        return self._all("""
            SELECT me.test_encounter_id, a.admittime, a.dischtime, a.admission_type, a.admission_location,
                   a.discharge_location
            FROM map_encounter me JOIN hosp_admissions a ON a.hadm_id = me.hadm_id
            WHERE me.test_patient_id = ? ORDER BY a.admittime IS NULL, a.admittime, me.test_encounter_id""", (test_patient_id,))

    def encounter_owner(self, test_encounter_id):
        """The test patient an encounter belongs to, or None if the encounter ID is unknown."""
        row = self._one("SELECT test_patient_id FROM map_encounter WHERE test_encounter_id = ?", (test_encounter_id,))
        return row["test_patient_id"] if row else None

    def _subject(self, test_patient_id):
        row = self._one("SELECT subject_id FROM map_patient WHERE test_patient_id = ?", (test_patient_id,))
        if row is None:
            raise KeyError(f"unknown test patient {test_patient_id}")
        return row["subject_id"]

    def _hadm(self, test_patient_id, test_encounter_id):
        """Source hadm_id for an encounter, only if it belongs to this test patient.

        Checked twice: the encounter map must name this test patient AND the source admission row must carry the same
        subject_id as this test patient's map entry, so a corrupted map can never attach another patient's admission."""
        row = self._one("""SELECT me.hadm_id, me.test_patient_id, me.subject_id AS map_subject, a.subject_id AS adm_subject
                           FROM map_encounter me LEFT JOIN hosp_admissions a ON a.hadm_id = me.hadm_id
                           WHERE me.test_encounter_id = ?""", (test_encounter_id,))
        if row is None:
            raise KeyError(f"unknown test encounter {test_encounter_id}")
        if row["test_patient_id"] != test_patient_id:
            raise PermissionError("This encounter belongs to a different test patient.")
        subject = self._subject(test_patient_id)
        if row["adm_subject"] is None:
            raise KeyError(f"test encounter {test_encounter_id} has no source admission row")
        if not (row["map_subject"] == row["adm_subject"] == subject):
            raise PermissionError("Mapping inconsistency: this admission does not belong to this test patient.")
        return row["hadm_id"]

    def encounter(self, test_patient_id, test_encounter_id):
        hadm = self._hadm(test_patient_id, test_encounter_id)
        row = self._one("""SELECT hadm_id AS source_hadm_id, subject_id AS source_subject_id, admittime, dischtime, deathtime,
                                  admission_type, admission_location, discharge_location, edregtime, edouttime,
                                  hospital_expire_flag, _src_row AS source_row
                           FROM hosp_admissions WHERE hadm_id = ?""", (hadm,))
        row.update(test_patient_id=test_patient_id, test_encounter_id=test_encounter_id, source_table="hosp_admissions")
        return row

    def transfers(self, test_patient_id, test_encounter_id):
        hadm = self._hadm(test_patient_id, test_encounter_id)
        return self._all("""SELECT transfer_id AS source_transfer_id, eventtype, careunit, intime, outtime, _src_row AS source_row,
                                   'hosp_transfers' AS source_table
                            FROM hosp_transfers WHERE hadm_id = ?
                            ORDER BY intime IS NULL, intime, CAST(transfer_id AS INTEGER)""", (hadm,))

    def services(self, test_patient_id, test_encounter_id):
        hadm = self._hadm(test_patient_id, test_encounter_id)
        return self._all("""SELECT transfertime, prev_service, curr_service, _src_row AS source_row, 'hosp_services' AS source_table
                            FROM hosp_services WHERE hadm_id = ?
                            ORDER BY transfertime IS NULL, transfertime, _src_row""", (hadm,))

    def icu_stays(self, test_patient_id, test_encounter_id):
        hadm = self._hadm(test_patient_id, test_encounter_id)
        if not self.has_table("icu_icustays"):
            return []
        return self._all("""SELECT stay_id AS source_stay_id, first_careunit, last_careunit, intime, outtime, los,
                                   _src_row AS source_row, 'icu_icustays' AS source_table
                            FROM icu_icustays WHERE hadm_id = ?
                            ORDER BY intime IS NULL, intime, CAST(stay_id AS INTEGER)""", (hadm,))

    def event_counts(self, test_patient_id, test_encounter_id):
        hadm = self._hadm(test_patient_id, test_encounter_id)
        out = []
        for table, label in EVENT_COUNT_TABLES.items():
            if self.has_table(table):
                n = self._one(f'SELECT COUNT(*) AS n FROM "{table}" WHERE hadm_id = ?', (hadm,))["n"]
                out.append({"source_table": table, "label": label, "count": n})
        return out

    def lab_references(self, test_patient_id, test_encounter_id, limit=200):
        """Lab event REFERENCES only (ID, time, test name, specimen type). Values, units, ranges and flags are deliberately not
        returned: showing them invites interpretation, which AskNone never does."""
        hadm = self._hadm(test_patient_id, test_encounter_id)
        if not self.has_table("hosp_labevents"):
            return []
        join = self.has_table("hosp_d_labitems")
        sel = "d.label, d.fluid, d.category" if join else "NULL AS label, NULL AS fluid, NULL AS category"
        frm = "LEFT JOIN hosp_d_labitems d ON d.itemid = l.itemid" if join else ""
        return self._all(f"""SELECT l.labevent_id AS source_labevent_id, l.charttime, l.itemid, {sel},
                                    l._src_row AS source_row, 'hosp_labevents' AS source_table
                             FROM hosp_labevents l {frm} WHERE l.hadm_id = ?
                             ORDER BY l.charttime IS NULL, l.charttime, CAST(l.labevent_id AS INTEGER) LIMIT ?""", (hadm, int(limit)))

    # ------------------------------------------------------------------ lab records (values verbatim)
    LAB_COLUMNS = ("labevent_id", "specimen_id", "itemid", "charttime", "storetime", "value", "valuenum", "valueuom",
                   "ref_range_lower", "ref_range_upper", "flag", "priority", "comments")

    def _lab_query(self, where, args, itemid, limit, offset):
        if not self.has_table("hosp_labevents"):
            return {"total": 0, "rows": [], "limit": limit, "offset": offset}
        limit = max(1, min(int(limit), LAB_PAGE_MAX))
        offset = max(0, int(offset))
        if itemid is not None:
            where += " AND l.itemid = ?"
            args = tuple(args) + (str(itemid),)
        total = self._one(f"SELECT COUNT(*) AS n FROM hosp_labevents l WHERE {where}", args)["n"]
        join = self.has_table("hosp_d_labitems")
        sel = "d.label, d.fluid, d.category" if join else "NULL AS label, NULL AS fluid, NULL AS category"
        frm = "LEFT JOIN hosp_d_labitems d ON d.itemid = l.itemid" if join else ""
        cols = ", ".join(f"l.{c}" for c in self.LAB_COLUMNS)
        rows = self._all(f"""SELECT {cols}, {sel}, l._src_row AS source_row, 'hosp_labevents' AS source_table
                             FROM hosp_labevents l {frm} WHERE {where}
                             ORDER BY l.charttime IS NULL, l.charttime, CAST(l.labevent_id AS INTEGER), l._src_row
                             LIMIT ? OFFSET ?""", tuple(args) + (limit, offset))
        for r in rows:
            r["source_labevent_id"] = r.pop("labevent_id")
        return {"total": total, "rows": rows, "limit": limit, "offset": offset}

    def lab_records(self, test_patient_id, test_encounter_id, itemid=None, limit=100, offset=0):
        """One page of this admission's lab records, values/units/ranges/flags exactly as recorded, with the total count.
        Nothing is calculated, compared or interpreted. A NULL flag means no flag was recorded, not 'normal'."""
        hadm = self._hadm(test_patient_id, test_encounter_id)
        return self._lab_query("l.hadm_id = ?", (hadm,), itemid, limit, offset)

    def lab_tests(self, test_patient_id, test_encounter_id):
        """Distinct tests recorded for this admission (for filtering), with how many records each has."""
        hadm = self._hadm(test_patient_id, test_encounter_id)
        return self._lab_tests("l.hadm_id = ?", (hadm,))

    def _lab_tests(self, where, args):
        if not self.has_table("hosp_labevents"):
            return []
        join = self.has_table("hosp_d_labitems")
        sel = "d.label, d.fluid" if join else "NULL AS label, NULL AS fluid"
        frm = "LEFT JOIN hosp_d_labitems d ON d.itemid = l.itemid" if join else ""
        return self._all(f"""SELECT l.itemid, {sel}, COUNT(*) AS records FROM hosp_labevents l {frm} WHERE {where}
                             GROUP BY l.itemid ORDER BY label IS NULL, label, CAST(l.itemid AS INTEGER)""", args)

    # ------------------------------------------------------------------ patient-level records with no admission
    def labs_without_admission(self, test_patient_id, itemid=None, limit=100, offset=0):
        """Lab records of this patient with no hadm_id (e.g. outpatient tests). Valid source records, not errors."""
        subject = self._subject(test_patient_id)
        return self._lab_query("l.subject_id = ? AND l.hadm_id IS NULL", (subject,), itemid, limit, offset)

    def lab_tests_without_admission(self, test_patient_id):
        subject = self._subject(test_patient_id)
        return self._lab_tests("l.subject_id = ? AND l.hadm_id IS NULL", (subject,))

    def transfers_without_admission(self, test_patient_id):
        """Transfer rows of this patient with no hadm_id (e.g. ED visits that did not lead to an admission)."""
        subject = self._subject(test_patient_id)
        if not self.has_table("hosp_transfers"):
            return []
        return self._all("""SELECT transfer_id AS source_transfer_id, eventtype, careunit, intime, outtime, _src_row AS source_row,
                                   'hosp_transfers' AS source_table
                            FROM hosp_transfers WHERE subject_id = ? AND hadm_id IS NULL
                            ORDER BY intime IS NULL, intime, CAST(transfer_id AS INTEGER)""", (subject,))

    # ------------------------------------------------------------------ journey
    def journey(self, test_patient_id, test_encounter_id):
        """Chronological administrative timeline of one historical encounter, ordered by the parsed source timestamps.
        Missing or unparseable times stay as recorded (None / the raw string), are marked in `time_status`, and sort last."""
        enc = self.encounter(test_patient_id, test_encounter_id)
        ev = []

        def add(time, kind, detail, table, row, key=None):
            ev.append({"time": time, "time_status": parse_time(time)[0], "event": kind, "detail": detail,
                       "source_table": table, "source_row": row, "source_key": key})

        if enc["edregtime"]:
            add(enc["edregtime"], "Emergency department registration", None, "hosp_admissions", enc["source_row"], "edregtime")
        if enc["edouttime"]:
            add(enc["edouttime"], "Emergency department departure", None, "hosp_admissions", enc["source_row"], "edouttime")
        add(enc["admittime"], "Hospital admission",
            " · ".join(x for x in (enc["admission_type"], enc["admission_location"]) if x) or None,
            "hosp_admissions", enc["source_row"], "admittime")
        for t in self.transfers(test_patient_id, test_encounter_id):
            # The transfers table's own discharge marker is kept as a separate, sourced event: in MIMIC-IV Demo its time is
            # often later than admissions.dischtime, and both source times are shown rather than one silently dropped.
            label = {"discharge": "Discharge recorded in transfers table", "ED": "Emergency department", "admit": "Admitted to care unit", "transfer": "Transferred to care unit"}.get(
                t["eventtype"], t["eventtype"] or "Transfer event")
            add(t["intime"], label, t["careunit"], "hosp_transfers", t["source_row"], t["source_transfer_id"])
        for s in self.services(test_patient_id, test_encounter_id):
            detail = f"{s['prev_service']} → {s['curr_service']}" if s["prev_service"] else s["curr_service"]
            add(s["transfertime"], "Service (department) assigned", detail, "hosp_services", s["source_row"], None)
        for i in self.icu_stays(test_patient_id, test_encounter_id):
            add(i["intime"], "ICU stay started", i["first_careunit"], "icu_icustays", i["source_row"], i["source_stay_id"])
            if i["outtime"]:
                add(i["outtime"], "ICU stay ended", i["last_careunit"], "icu_icustays", i["source_row"], i["source_stay_id"])
        if enc["dischtime"]:
            add(enc["dischtime"], "Hospital discharge", enc["discharge_location"], "hosp_admissions", enc["source_row"], "dischtime")
        # Same-timestamp tie-break follows the administrative sequence; the source times themselves decide everything else.
        order = {"Emergency department registration": 0, "Emergency department": 1, "Emergency department departure": 2,
                 "Hospital admission": 3, "Service (department) assigned": 4, "Admitted to care unit": 5,
                 "Discharge recorded in transfers table": 8, "Hospital discharge": 9}
        ev.sort(key=lambda e: (time_sort_key(e["time"]), order.get(e["event"], 6)))
        return ev
