"""Validate the IMPORTED MIMIC-IV Demo database end to end through the same service layer the UI uses.

COUNTS AND PASS/FAIL ONLY: this script never prints or writes a record value, and on an unexpected error it prints only the
exception type and line (a traceback could contain values). The database is opened read-only and its SHA256 is checked
before and after, so the run provably changes nothing.

    .venv\\Scripts\\python -I scripts\\validate_mimic.py --db data\\mimic_iv_demo.sqlite
        [--source data\\external\\src\\mimic-iv-clinical-database-demo-2.2]   # also re-import into a scratch copy and a fresh
                                                                              # scratch DB and compare the ID mapping
        [--report data\\mimic_validation_report.json]                        # git-ignored (data/mimic*)

Checks: record counts; exact patient lookup for every patient; every admission's mapping and fields against the source row;
transfer/service/ICU counts; chronological history ordering and source-row traceability; every lab record against its source
row; missing values; orphaned references; the authorization matrix and cross-user isolation; mapping stability on re-import.
"""
import argparse
from contextlib import closing
import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
import time
import traceback
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from asknone_hospital.mimic import importer  # noqa: E402
from asknone_hospital.mimic.access import AccessDenied, AccessPolicy, ScopedMimicReader  # noqa: E402
from asknone_hospital.mimic.reader import LAB_PAGE_MAX, MimicReader, parse_time  # noqa: E402

EXPECTED = {"patients": 100, "admissions": 275, "tables": 32, "rows": 1398600}
LAB_FIELDS = ("charttime", "storetime", "value", "valuenum", "valueuom", "ref_range_lower", "ref_range_upper", "flag",
              "priority", "comments", "itemid", "specimen_id")


class Checks:
    def __init__(self):
        self.items = []

    def add(self, section, name, ok, **counts):
        self.items.append({"section": section, "check": name, "ok": bool(ok), **counts})
        detail = " ".join(f"{k}={v}" for k, v in counts.items())
        print(f"{'PASS' if ok else 'FAIL'} [{section}] {name}" + (f" ({detail})" if detail else ""))

    @property
    def failed(self):
        return [i for i in self.items if not i["ok"]]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ro(db):
    con = sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only=ON")
    return con


def denied(fn, *a, **k):
    try:
        fn(*a, **k)
    except AccessDenied:
        return True
    return False


def run(db, source=None):
    c = Checks()
    t0 = time.monotonic()
    digest_before = sha256(db)
    con = ro(db)
    q = lambda sql, args=(): con.execute(sql, args).fetchall()          # noqa: E731
    reader = MimicReader(db)

    # ---------------------------------------------------------------- counts
    tables = [r[0] for r in q("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE '\\_%' ESCAPE '\\' "
                               "AND name NOT LIKE 'map\\_%' ESCAPE '\\'")]
    rows = sum(q(f'SELECT COUNT(*) FROM "{t}"')[0][0] for t in tables)
    n_pat, n_adm = q("SELECT COUNT(*) FROM hosp_patients")[0][0], q("SELECT COUNT(*) FROM hosp_admissions")[0][0]
    n_mp, n_me = q("SELECT COUNT(*) FROM map_patient")[0][0], q("SELECT COUNT(*) FROM map_encounter")[0][0]
    c.add("counts", "imported tables", len(tables) == EXPECTED["tables"], tables=len(tables))
    c.add("counts", "imported rows", rows == EXPECTED["rows"], rows=rows)
    c.add("counts", "patients", n_pat == EXPECTED["patients"] == n_mp, source=n_pat, mapped=n_mp)
    c.add("counts", "admissions", n_adm == EXPECTED["admissions"] == n_me, source=n_adm, mapped=n_me)

    patients = [r["test_patient_id"] for r in q("SELECT test_patient_id FROM map_patient ORDER BY test_patient_id")]
    subj = {r["test_patient_id"]: r["subject_id"] for r in q("SELECT * FROM map_patient")}
    encs = [dict(r) for r in q("SELECT * FROM map_encounter ORDER BY test_encounter_id")]
    by_pat = Counter(e["test_patient_id"] for e in encs)

    # policy built from opaque IDs only: a steward with every patient, A and B with one patient each, C with one admission
    multi = max(patients, key=lambda p: (by_pat[p], p))
    a_pat, b_pat = patients[0], next(p for p in patients[1:] if by_pat[p] >= 1)
    c_enc = sorted(e["test_encounter_id"] for e in encs if e["test_patient_id"] == multi)[0]
    policy = AccessPolicy({"version": 1, "identity": "unauthenticated-local-test", "staff": {
        "steward": {"display_name": "Validation steward", "patients": patients},
        "staff-a": {"display_name": "A", "patients": [a_pat]},
        "staff-b": {"display_name": "B", "patients": [b_pat]},
        "staff-c": {"display_name": "C", "encounters": [c_enc]}}})
    audit = []
    s = ScopedMimicReader(reader, policy, "steward")
    A = ScopedMimicReader(reader, policy, "staff-a", audit=lambda **k: audit.append(k))
    B = ScopedMimicReader(reader, policy, "staff-b")
    C = ScopedMimicReader(reader, policy, "staff-c")

    # ---------------------------------------------------------------- 1. patient lookup
    found = sum(s.find(p)["test_patient_id"] == p and s.patient(p)["source_subject_id"] == subj[p] for p in patients)
    lower = sum(s.find(f"  {p.lower()} ")["test_patient_id"] == p for p in patients)
    c.add("lookup", "every patient found by exact ID and mapped to its own subject", found == len(patients),
          patients=len(patients), correct=found)
    c.add("lookup", "case/whitespace-normalised exact lookup", lower == len(patients), correct=lower)
    probes = ["", "  ", "001", "P-001", "MIMIC-P-1", "MIMIC-P-00", "MIMIC-P-%", "MIMIC-E-1", subj[patients[0]], "x' OR '1'='1"]
    statuses = Counter(s.find(x)["status"] for x in probes)
    c.add("lookup", "empty/invalid/partial inputs never match", statuses.get("found", 0) == 0, **dict(statuses))
    unknown = [s.find(x)["status"] for x in ("MIMIC-P-999", "MIMIC-P-0001", "MIMIC-E-9999")]
    c.add("lookup", "well-formed unknown IDs give no match", set(unknown) == {"no_match"}, probes=len(unknown))
    multi_n = sum(1 for p in patients if by_pat[p] > 1)
    none_n = sum(1 for p in patients if by_pat[p] == 0)
    c.add("lookup", "patients with multiple admissions resolve to all their admissions",
          all(len(s.encounters(p)) == by_pat[p] for p in patients), multi_admission_patients=multi_n,
          max_admissions=max(by_pat.values()), patients_without_admissions=none_n)
    enc_lookup = sum(s.find(e["test_encounter_id"])["test_patient_id"] == e["test_patient_id"] for e in encs)
    c.add("lookup", "every admission ID resolves to its own patient", enc_lookup == len(encs), correct=enc_lookup)

    # ---------------------------------------------------------------- 2/6. admission mapping
    adm = {r["hadm_id"]: dict(r) for r in q("SELECT * FROM hosp_admissions")}
    bad_rel = bad_fields = bad_child = 0
    child_tot = Counter()
    missing = Counter()
    for e in encs:
        tp, te = e["test_patient_id"], e["test_encounter_id"]
        enc = s.encounter(tp, te)
        src = adm.get(e["hadm_id"])
        if src is None or not (enc["source_subject_id"] == src["subject_id"] == subj[tp] == e["subject_id"]):
            bad_rel += 1
            continue
        if any(enc[k] != src[k] for k in ("admittime", "dischtime", "deathtime", "admission_type", "admission_location",
                                          "discharge_location", "edregtime", "edouttime", "hospital_expire_flag")) \
                or enc["source_row"] != src["_src_row"]:
            bad_fields += 1
        for k in ("admittime", "dischtime", "admission_location", "discharge_location", "edregtime", "edouttime", "deathtime"):
            missing[k] += src[k] is None
        for fn, table in ((s.transfers, "hosp_transfers"), (s.services, "hosp_services"), (s.icu_stays, "icu_icustays")):
            got = len(fn(tp, te))
            child_tot[table] += got
            if got != q(f'SELECT COUNT(*) FROM "{table}" WHERE hadm_id=?', (e["hadm_id"],))[0][0]:
                bad_child += 1
    c.add("admissions", "every admission belongs to the mapped patient (map, admission row and patient agree)", bad_rel == 0,
          admissions=len(encs), mismatches=bad_rel)
    c.add("admissions", "admission fields equal the source row", bad_fields == 0, mismatches=bad_fields)
    c.add("admissions", "per-admission transfer/service/ICU counts equal the source", bad_child == 0, mismatches=bad_child,
          **{f"{k}_linked": v for k, v in child_tot.items()})
    for table in ("hosp_transfers", "hosp_services", "icu_icustays"):
        linked = q(f'SELECT COUNT(*) FROM "{table}" x WHERE x.hadm_id IS NOT NULL AND EXISTS '
                   f'(SELECT 1 FROM hosp_admissions a WHERE a.hadm_id = x.hadm_id)')[0][0]
        c.add("admissions", f"{table}: every row with a valid hadm_id is reachable from its admission",
              linked == child_tot[table], source=linked, reachable=child_tot[table])
    c.add("admissions", "missing admission values (reported, kept missing)", True, **{f"null_{k}": v for k, v in missing.items()})
    map_bad = q("""SELECT COUNT(*) FROM map_encounter me JOIN map_patient mp USING (test_patient_id)
                   LEFT JOIN hosp_admissions a ON a.hadm_id = me.hadm_id
                   WHERE a.hadm_id IS NULL OR a.subject_id <> mp.subject_id OR me.subject_id <> mp.subject_id""")[0][0]
    c.add("mapping", "map_encounter -> map_patient -> hosp_admissions subject agreement", map_bad == 0, mismatches=map_bad)
    c.add("mapping", "every admission has exactly one test encounter ID",
          q("SELECT COUNT(*) FROM hosp_admissions a WHERE (SELECT COUNT(*) FROM map_encounter m WHERE m.hadm_id=a.hadm_id) <> 1")[0][0] == 0)

    # ---------------------------------------------------------------- 3/4. history
    order_bad = trace_bad = 0
    ev_by_source, ev_status = Counter(), Counter()
    time_col = {"hosp_transfers": ("intime",), "hosp_services": ("transfertime",), "icu_icustays": ("intime", "outtime")}
    for e in encs:
        j = s.journey(e["test_patient_id"], e["test_encounter_id"])
        rec = [x for x in j if x["time_status"] == "recorded"]
        if j[:len(rec)] != rec or [parse_time(x["time"])[1] for x in rec] != sorted(parse_time(x["time"])[1] for x in rec):
            order_bad += 1
        for x in j:
            ev_by_source[x["source_table"]] += 1
            ev_status[x["time_status"]] += 1
            row = q(f'SELECT * FROM "{x["source_table"]}" WHERE _src_row=?', (x["source_row"],))
            if len(row) != 1:
                trace_bad += 1
                continue
            row = dict(row[0])
            cols = (x["source_key"],) if x["source_table"] == "hosp_admissions" else time_col[x["source_table"]]
            if x["time"] not in [row[k] for k in cols] or (row.get("hadm_id") not in (None, e["hadm_id"])):
                trace_bad += 1
    c.add("history", "every admission's history is in source-timestamp order, missing times last", order_bad == 0,
          admissions=len(encs), out_of_order=order_bad, **{f"events_{k}": v for k, v in ev_status.items()})
    c.add("history", "every linked transfer row (including discharge markers) appears in the history",
          ev_by_source["hosp_transfers"] == child_tot["hosp_transfers"], history=ev_by_source["hosp_transfers"],
          source=child_tot["hosp_transfers"])
    gaps = q("""SELECT COUNT(*), SUM(strftime('%s', t.intime) - strftime('%s', a.dischtime) <= 60),
                      SUM(t.intime < a.dischtime) FROM hosp_transfers t JOIN hosp_admissions a USING (hadm_id)
               WHERE t.eventtype = 'discharge'""")[0]
    c.add("history", "discharge: admissions.dischtime and the transfers discharge marker are both shown (they differ)", True,
          markers=gaps[0], within_60s=gaps[1], marker_before_dischtime=gaps[2])
    c.add("history", "every history event traces to its source row, time and admission", trace_bad == 0,
          events=sum(ev_by_source.values()), untraceable=trace_bad, **{f"from_{k}": v for k, v in ev_by_source.items()})
    unparse = Counter()
    for table, cols in (("hosp_admissions", ("admittime", "dischtime", "edregtime", "edouttime", "deathtime")),
                        ("hosp_transfers", ("intime", "outtime")), ("hosp_services", ("transfertime",)),
                        ("icu_icustays", ("intime", "outtime")), ("hosp_labevents", ("charttime", "storetime"))):
        for col in cols:
            for (v,) in q(f'SELECT DISTINCT "{col}" FROM "{table}" WHERE "{col}" IS NOT NULL'):
                unparse[f"{table}.{col}"] += parse_time(v)[0] == "unparseable"
    c.add("history", "every recorded timestamp in the history and lab tables is parseable", sum(unparse.values()) == 0,
          unparseable=sum(unparse.values()))
    ed_only = q("SELECT COUNT(*) FROM hosp_transfers WHERE hadm_id IS NULL")[0][0]
    ed_seen = sum(len(s.transfers_without_admission(p)) for p in patients)
    c.add("history", "transfers without an admission (e.g. ED-only) are shown at patient level, not as errors",
          ed_only == ed_seen, source=ed_only, shown=ed_seen)

    # ---------------------------------------------------------------- 5. lab records
    lab_cols = ", ".join(LAB_FIELDS)
    lab_bad = lab_total = lab_order_bad = 0
    for e in encs:
        raw = {r["_src_row"]: dict(r) for r in q(f"SELECT _src_row, labevent_id, {lab_cols} FROM hosp_labevents WHERE hadm_id=?",
                                                 (e["hadm_id"],))}
        got, off = [], 0
        while True:
            page = s.lab_records(e["test_patient_id"], e["test_encounter_id"], limit=LAB_PAGE_MAX, offset=off)
            got += page["rows"]
            off += LAB_PAGE_MAX
            if off >= page["total"]:
                break
        lab_total += len(got)
        if len(got) != len(raw) or len({g["source_row"] for g in got}) != len(raw):
            lab_bad += 1
            continue
        if any(g["source_labevent_id"] != raw[g["source_row"]]["labevent_id"] or
               any(g[k] != raw[g["source_row"]][k] for k in LAB_FIELDS) for g in got):
            lab_bad += 1
        ts = [parse_time(g["charttime"])[1] for g in got if g["charttime"]]
        if ts != sorted(ts):
            lab_order_bad += 1
    src_linked = q("SELECT COUNT(*) FROM hosp_labevents WHERE hadm_id IS NOT NULL")[0][0]
    c.add("labs", "every admission's lab records equal their source rows (value, unit, range, flag, comment verbatim)",
          lab_bad == 0 and lab_total == src_linked, retrieved=lab_total, source=src_linked, admissions_with_mismatch=lab_bad)
    c.add("labs", "lab records are in time order", lab_order_bad == 0, admissions_out_of_order=lab_order_bad)
    unlinked_src = q("SELECT COUNT(*) FROM hosp_labevents l WHERE hadm_id IS NULL AND EXISTS "
                     "(SELECT 1 FROM map_patient m WHERE m.subject_id = l.subject_id)")[0][0]
    unlinked = sum(s.labs_without_admission(p, limit=1)["total"] for p in patients)
    c.add("labs", "lab records without an admission (e.g. outpatient) retrievable at patient level, not errors",
          unlinked == unlinked_src, source=unlinked_src, retrievable=unlinked)
    m = q("""SELECT COUNT(*) total, SUM(value IS NULL) no_value, SUM(value IS NULL AND comments IS NOT NULL) no_value_with_comment,
                    SUM(valuenum IS NULL) no_valuenum, SUM(valueuom IS NULL) no_unit, SUM(flag IS NULL) no_flag,
                    SUM(flag IS NOT NULL) flagged, SUM(ref_range_lower IS NULL AND ref_range_upper IS NULL) no_range,
                    SUM((ref_range_lower IS NULL) <> (ref_range_upper IS NULL)) half_range, SUM(charttime IS NULL) no_time,
                    SUM(NOT EXISTS (SELECT 1 FROM hosp_d_labitems d WHERE d.itemid = l.itemid)) no_dictionary_label
             FROM hosp_labevents l""")[0]
    c.add("labs", "missing lab values (reported, kept missing)", True, **dict(m))
    rep = q("SELECT COUNT(*) FROM (SELECT hadm_id, itemid FROM hosp_labevents WHERE hadm_id IS NOT NULL "
            "GROUP BY 1,2 HAVING COUNT(*) > 1)")[0][0]
    big = q("SELECT MAX(n) FROM (SELECT COUNT(*) n FROM hosp_labevents WHERE hadm_id IS NOT NULL GROUP BY hadm_id)")[0][0]
    c.add("labs", "repeated tests and large admissions retrieved in full (paginated)", lab_bad == 0,
          admission_test_pairs_with_repeats=rep, max_records_one_admission=big)

    # ---------------------------------------------------------------- orphans
    checks = importer.validate(con)
    bad = {k: v["count"] for k, v in checks.items() if not v["ok"]}
    info = {k: v["count"] for k, v in checks.items() if v["note"] == "informational"}
    c.add("orphans", "importer relationship checks", not bad, failed_checks=len(bad), checks=len(checks))
    c.add("orphans", "rows without hadm_id (allowed)", True, total=sum(info.values()))

    # ---------------------------------------------------------------- 7. authorization and isolation
    a_encs = {e["test_encounter_id"] for e in encs if e["test_patient_id"] == a_pat}
    b_encs = {e["test_encounter_id"] for e in encs if e["test_patient_id"] == b_pat}
    c.add("auth", "A can access A's patient and admissions",
          [p["test_patient_id"] for p in A.list_patients()] == [a_pat] and all(A.journey(a_pat, x) for x in a_encs),
          admissions=len(a_encs))
    c.add("auth", "B can access B's patient and admissions",
          [p["test_patient_id"] for p in B.list_patients()] == [b_pat] and all(B.journey(b_pat, x) for x in b_encs))
    others = [p for p in patients if p != a_pat]
    pd_ok = sum(denied(A.patient, p) and denied(A.encounters, p) and denied(A.labs_without_admission, p) for p in others)
    c.add("auth", "A is denied every other patient", pd_ok == len(others), patients=len(others), denied=pd_ok)
    other_encs = [e for e in encs if e["test_patient_id"] != a_pat]
    ed_ok = sum(denied(A.journey, e["test_patient_id"], e["test_encounter_id"]) and
                denied(A.lab_records, e["test_patient_id"], e["test_encounter_id"]) and
                denied(A.lab_records, a_pat, e["test_encounter_id"]) and           # own patient ID + foreign admission
                denied(A.encounter, a_pat, e["test_encounter_id"]) for e in other_encs)
    c.add("auth", "A is denied every other admission, also with A's own patient ID substituted", ed_ok == len(other_encs),
          admissions=len(other_encs), denied=ed_ok)
    c.add("auth", "A's own admissions under another patient's ID are denied",
          all(denied(A.journey, b_pat, x) for x in a_encs))
    c.add("auth", "B is denied A's patient and admissions",
          denied(B.patient, a_pat) and all(denied(B.lab_records, a_pat, x) for x in a_encs))
    sib = [e["test_encounter_id"] for e in encs if e["test_patient_id"] == multi and e["test_encounter_id"] != c_enc]
    c.add("auth", "encounter-only grant: one admission visible, siblings and patient-level records denied",
          [x["test_encounter_id"] for x in C.encounters(multi)] == [c_enc] and all(denied(C.journey, multi, x) for x in sib)
          and denied(C.labs_without_admission, multi) and denied(C.transfers_without_admission, multi),
          siblings=len(sib))
    lookups = Counter(A.find(p)["status"] for p in others)
    c.add("auth", "A's exact lookups of other patients return the same 'no match' as unknown IDs",
          lookups == Counter({"no_match": len(others)}), **dict(lookups))
    bad_ident = sum(denied(ScopedMimicReader, reader, policy, x) for x in (None, "", "unknown", "STAFF-A"))
    c.add("auth", "unknown or missing identities are denied", bad_ident == 4 and denied(ScopedMimicReader, reader, None, "staff-a"))
    a_hadm = {A.encounter(a_pat, x)["source_hadm_id"] for x in a_encs}
    b_hadm = {B.encounter(b_pat, x)["source_hadm_id"] for x in b_encs}
    a_labs = {r["source_row"] for x in a_encs for r in A.lab_records(a_pat, x, limit=LAB_PAGE_MAX)["rows"]}
    b_lab_rows = {r[0] for r in q("SELECT l._src_row FROM hosp_labevents l JOIN map_patient m ON m.subject_id = l.subject_id "
                                  "WHERE m.test_patient_id = ?", (b_pat,))}
    c.add("isolation", "A's records never include B's admissions or lab rows",
          not (a_hadm & b_hadm) and not (a_labs & b_lab_rows), a_admissions=len(a_hadm), b_admissions=len(b_hadm))
    leaked = [x for x in audit if any(k not in ("action", "outcome", "staff_id", "actor", "test_patient_id",
                                                "test_encounter_id") for k in x)]
    c.add("isolation", "audit events carry opaque IDs and outcomes only", not leaked,
          audit_events=len(audit), denied=sum(x["outcome"] == "denied" for x in audit))
    con.close()

    # ---------------------------------------------------------------- mapping stability on re-import (scratch copies only)
    if source:
        mq = ("SELECT 'P', test_patient_id, subject_id FROM map_patient UNION ALL "
              "SELECT 'E', test_encounter_id, hadm_id || '|' || test_patient_id FROM map_encounter")
        with closing(ro(db)) as live:
            before = sorted(map(tuple, live.execute(mq).fetchall()))
        with tempfile.TemporaryDirectory() as t:
            copy = Path(t) / "copy.sqlite"
            shutil.copy(db, copy)
            r1 = importer.run(source, copy)
            with closing(sqlite3.connect(copy)) as cc:
                after = sorted(map(tuple, cc.execute(mq).fetchall()))
            c.add("mapping", "re-import into a copy keeps every test ID mapping", after == before and r1["status"] == "ok",
                  unchanged_tables=r1["summary"]["unchanged"], mappings=len(before))
            fresh = Path(t) / "fresh.sqlite"
            r2 = importer.run(source, fresh)
            with closing(sqlite3.connect(fresh)) as fc:
                fresh_map = sorted(map(tuple, fc.execute(mq).fetchall()))
            c.add("mapping", "a fresh import from the source files produces the identical mapping",
                  fresh_map == before and r2["status"] == "ok", imported_tables=r2["summary"]["imported"],
                  rows=r2["summary"]["rows_stored"])

    digest_after = sha256(db)
    c.add("safety", "validated database unchanged (SHA256 before == after)", digest_before == digest_after)
    return c, round(time.monotonic() - t0, 1)


def main():
    from asknone_hospital import mimic as _mimic
    if _mimic.QUARANTINED:                                       # ADR-015: refuse before reading any file
        print("REFUSED: " + _mimic.QUARANTINE_REASON)
        return 3
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "data" / "mimic_iv_demo.sqlite"))
    ap.add_argument("--source")
    ap.add_argument("--report", default=str(ROOT / "data" / "mimic_validation_report.json"))
    args = ap.parse_args()
    try:
        checks, secs = run(Path(args.db), Path(args.source) if args.source else None)
    except Exception as exc:              # never print the traceback text: values could appear in it
        tb = traceback.extract_tb(exc.__traceback__)
        line = next((f.lineno for f in reversed(tb) if f.filename.endswith("validate_mimic.py")), "?")
        print(f"VALIDATION ERROR at validate_mimic.py line {line}: {type(exc).__name__}")
        return 2
    Path(args.report).write_text(json.dumps({"seconds": secs, "checks": checks.items}, indent=1), encoding="utf-8")
    print(f"\n{len(checks.items) - len(checks.failed)}/{len(checks.items)} checks passed in {secs} s"
          f"{'' if not checks.failed else ' - FAILED: ' + '; '.join(f['check'] for f in checks.failed)}")
    return 1 if checks.failed else 0


if __name__ == "__main__":
    sys.exit(main())
