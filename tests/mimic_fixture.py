"""A tiny, entirely FABRICATED dataset in the MIMIC-IV Demo v2.2 file layout (hosp/, icu/, SHA256SUMS.txt).

No real MIMIC data is used in tests (the real dataset is not in git). Values are deliberately distinctive (ZZ..., 9000000x,
9900000x) so a test can prove none of them ever appears in a request to the model. Mixes .csv.gz and plain .csv, includes a
quoted field with a comma and an embedded newline, missing values, rows out of time order, an ED visit without hadm_id,
an outpatient lab without hadm_id, and (optionally) orphaned references.
"""
import csv
import gzip
import hashlib
import io
from pathlib import Path

ADM_COLS = ["subject_id", "hadm_id", "admittime", "dischtime", "deathtime", "admission_type", "admit_provider_id",
            "admission_location", "discharge_location", "insurance", "language", "marital_status", "race", "edregtime",
            "edouttime", "hospital_expire_flag"]

LEAK_MARKERS = ["90000001", "90000002", "99000001", "99000002", "ZZ Fixture Unit Alpha", "ZZ FIXTURE ICU", "ZZSVC",
                "ZZ Fixture Test", "ZZ-CLINIC", "2150-01-05"]


def _adm(subject, hadm, admit, disch, adm_type, adm_loc, disch_loc, ed=""):
    row = dict.fromkeys(ADM_COLS, "")
    row.update(subject_id=subject, hadm_id=hadm, admittime=admit, dischtime=disch, admission_type=adm_type,
               admission_location=adm_loc, discharge_location=disch_loc, edregtime=ed, hospital_expire_flag="0")
    return [row[c] for c in ADM_COLS]


def tables(orphans=True):
    t = {
        "demo_subject_id.csv": (["subject_id"], [["90000001"], ["90000002"], ["90000003"]]),
        "hosp/patients.csv.gz": (["subject_id", "gender", "anchor_age", "anchor_year", "anchor_year_group", "dod"], [
            ["90000001", "F", "52", "2150", "2014 - 2016", ""],
            ["90000002", "M", "67", "2160", "2017 - 2019", ""],
            ["90000003", "F", "", "2170", "2011 - 2013", ""],          # missing age stays missing
        ]),
        "hosp/admissions.csv.gz": (ADM_COLS, [
            _adm("90000001", "99000002", "2150-03-01 10:00:00", "2150-03-04 09:00:00", "ELECTIVE", "ZZ-CLINIC, REFERRAL", "HOME"),
            _adm("90000001", "99000001", "2150-01-05 08:00:00", "2150-01-09 12:00:00", "URGENT", "ZZ-CLINIC\nWALK-IN",
                 "HOME HEALTH CARE", ed="2150-01-05 06:30:00"),
            _adm("90000002", "99000003", "2160-06-01 00:00:00", "", "EW EMER.", "EMERGENCY ROOM", ""),   # no discharge recorded
        ]),
        "hosp/transfers.csv": (["subject_id", "hadm_id", "transfer_id", "eventtype", "careunit", "intime", "outtime"], [
            ["90000001", "99000001", "31000004", "discharge", "", "2150-01-09 12:00:00", ""],
            ["90000001", "99000001", "31000003", "transfer", "ZZ Fixture Unit Beta", "2150-01-07 09:00:00", "2150-01-09 12:00:00"],
            ["90000001", "99000001", "31000001", "ED", "Emergency Department", "2150-01-05 06:30:00", "2150-01-05 08:00:00"],
            ["90000001", "99000001", "31000002", "admit", "ZZ Fixture Unit Alpha", "2150-01-05 08:00:00", "2150-01-07 09:00:00"],
            ["90000003", "", "31000009", "ED", "Emergency Department", "2170-02-02 10:00:00", "2170-02-02 15:00:00"],  # ED only
            ["90000002", "99000003", "31000010", "admit", "ZZ Fixture Unit Alpha", "2160-06-01 00:00:00", ""],
        ]),
        "hosp/services.csv.gz": (["subject_id", "hadm_id", "transfertime", "prev_service", "curr_service"], [
            ["90000001", "99000001", "2150-01-07 09:00:00", "ZZSVC", "ZZSVC2"],
            ["90000001", "99000001", "2150-01-05 08:05:00", "", "ZZSVC"],
        ]),
        "icu/icustays.csv.gz": (["subject_id", "hadm_id", "stay_id", "first_careunit", "last_careunit", "intime", "outtime", "los"], [
            ["90000001", "99000001", "30000001", "ZZ FIXTURE ICU", "ZZ FIXTURE ICU", "2150-01-07 09:00:00", "2150-01-08 09:00:00", "1.0"],
        ]),
        "hosp/d_labitems.csv.gz": (["itemid", "label", "fluid", "category"], [["51234", "ZZ Fixture Test", "Blood", "Chemistry"]]),
        "hosp/labevents.csv.gz": (["labevent_id", "subject_id", "hadm_id", "specimen_id", "itemid", "order_provider_id", "charttime",
                                   "storetime", "value", "valuenum", "valueuom", "ref_range_lower", "ref_range_upper", "flag",
                                   "priority", "comments"], [
            ["2", "90000001", "99000001", "7", "51234", "", "2150-01-06 07:00:00", "", "9.9", "9.9", "mg/dL", "1", "5", "abnormal", "", ""],
            ["1", "90000001", "99000001", "7", "51234", "", "2150-01-05 09:00:00", "", "4.0", "4.0", "mg/dL", "1", "5", "", "", ""],
            ["3", "90000001", "", "8", "51234", "", "2149-12-01 09:00:00", "", "4.1", "4.1", "mg/dL", "1", "5", "", "", ""],  # outpatient
        ]),
    }
    if orphans:
        t["hosp/transfers.csv"][1].append(["90000001", "99999999", "31000099", "transfer", "ZZ Orphan", "2150-05-01 00:00:00", ""])
        t["hosp/labevents.csv.gz"][1].append(["4", "90000099", "", "9", "51234", "", "2150-01-01 00:00:00", "", "", "", "", "", "",
                                              "", "", ""])
    return t


def _bytes(header, rows):
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def write(root, orphans=True, sums=True):
    root = Path(root)
    digests = []
    for rel, (header, rows) in tables(orphans).items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        data = _bytes(header, rows)
        if rel.endswith(".gz"):
            data = gzip.compress(data, mtime=0)
        path.write_bytes(data)
        digests.append(f"{hashlib.sha256(data).hexdigest()} {rel}")
    if sums:
        (root / "SHA256SUMS.txt").write_text("\n".join(digests) + "\n", encoding="utf-8")
    return root
