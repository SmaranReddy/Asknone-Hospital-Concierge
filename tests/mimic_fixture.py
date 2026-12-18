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


def tables(orphans=True, extended=False):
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
    if extended:
        _extend(t)
    return t


# Extended fixture (used only by tests that ask for it, so the base fixture's counts stay as they were).
# P-004 (90000004): 3 admissions (one with a missing admission location and an ED departure time), a transfer and a service
#   with no time, 250 records of one test plus edge-case lab rows, and outpatient labs with no admission.
# P-005 (90000005): a patient with no admissions and no other records.
EXT_LAB_VALUE = "ZZLABVAL-7"
EXT_COMMENT = "ZZ Fixture Comment"
EXT_MARKERS = [EXT_LAB_VALUE, EXT_COMMENT, "ZZ Fixture Unit Gamma", "ZZ Unlabelled"]


def _lab(lid, subject, hadm, itemid, time, value, valuenum, uom, lo, hi, flag, comment="", priority="ROUTINE"):
    return [str(lid), subject, hadm, "70", itemid, "", time, "", value, valuenum, uom, lo, hi, flag, priority, comment]


def _extend(t):
    t["demo_subject_id.csv"][1].extend([["90000004"], ["90000005"]])
    t["hosp/patients.csv.gz"][1].extend([["90000004", "M", "71", "2180", "2017 - 2019", ""],
                                         ["90000005", "F", "33", "2190", "2020 - 2022", ""]])
    t["hosp/admissions.csv.gz"][1].extend([
        _adm("90000004", "99000010", "2180-01-01 10:00:00", "2180-01-05 10:00:00", "EW EMER.", "", "HOME",
             ed="2180-01-01 07:00:00"),
        _adm("90000004", "99000011", "2180-03-01 10:00:00", "2180-03-02 10:00:00", "ELECTIVE", "PHYSICIAN REFERRAL", "HOME"),
        _adm("90000004", "99000012", "2180-06-01 10:00:00", "2180-06-09 10:00:00", "URGENT", "TRANSFER FROM HOSPITAL", ""),
    ])
    adm = t["hosp/admissions.csv.gz"]
    edout = ADM_COLS.index("edouttime")
    adm[1][-3][edout] = "2180-01-01 09:30:00"
    t["hosp/transfers.csv"][1].extend([
        ["90000004", "99000010", "31000020", "ED", "Emergency Department", "2180-01-01 07:00:00", "2180-01-01 10:00:00"],
        ["90000004", "99000010", "31000021", "admit", "ZZ Fixture Unit Gamma", "2180-01-01 10:00:00", "2180-01-03 10:00:00"],
        ["90000004", "99000010", "31000022", "transfer", "ZZ Fixture Unit Delta", "", ""],            # time not recorded
        ["90000004", "99000010", "31000023", "discharge", "", "2180-01-05 10:00:00", ""],
        ["90000004", "", "31000024", "ED", "Emergency Department", "2179-12-01 10:00:00", "2179-12-01 12:00:00"],  # ED only
    ])
    t["hosp/services.csv.gz"][1].extend([["90000004", "99000010", "2180-01-01 10:05:00", "", "ZZSVC3"],
                                         ["90000004", "99000010", "", "ZZSVC3", "ZZSVC4"]])          # time not recorded
    t["hosp/d_labitems.csv.gz"][1].append(["51300", "ZZ Second Test", "Urine", "Hematology"])
    labs = t["hosp/labevents.csv.gz"][1]
    for i in range(250):                                   # many records of the same test, out of file order
        n = 249 - i
        labs.append(_lab(1000 + n, "90000004", "99000010", "51234", f"2180-01-0{1 + n // 100} {n % 24:02d}:{n % 60:02d}:00",
                         f"{n}.0", f"{n}.0", "mg/dL", "1", "5", "abnormal" if n % 7 == 0 else ""))
    labs.extend([
        _lab(2001, "90000004", "99000010", "51300", "2180-01-02 08:00:00", "", "", "", "", "", "", EXT_COMMENT),  # no value
        _lab(2002, "90000004", "99000010", "51300", "2180-01-02 09:00:00", EXT_LAB_VALUE, "", "", "", "", ""),     # text result
        _lab(2003, "90000004", "99000010", "51300", "2180-01-02 10:00:00", "7", "7", "x10E3/uL", "4", "", "abnormal",
             priority="STAT"),                                                                                     # half range
        _lab(2004, "90000004", "99000010", "59999", "2180-01-02 11:00:00", "1", "1", "U", "", "", ""),            # no d_labitems
        _lab(2005, "90000004", "99000010", "51300", "", "3", "3", "x10E3/uL", "4", "10", ""),                    # no time
        _lab(2006, "90000004", "99000011", "51234", "2180-03-01 12:00:00", "2.0", "2.0", "mg/dL", "1", "5", ""),
        _lab(2007, "90000004", "", "51234", "2179-11-01 08:00:00", "3.3", "3.3", "mg/dL", "1", "5", ""),          # outpatient
        _lab(2008, "90000004", "", "51300", "2179-11-02 08:00:00", "8", "8", "x10E3/uL", "4", "10", ""),          # outpatient
    ])


def _bytes(header, rows):
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def write(root, orphans=True, sums=True, extended=False):
    root = Path(root)
    digests = []
    for rel, (header, rows) in tables(orphans, extended).items():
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
