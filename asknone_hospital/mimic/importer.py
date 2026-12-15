"""Repeatable importer: MIMIC-IV Demo v2.2 CSV(.gz) files -> a separate local SQLite database.

* Every source table becomes `<module>_<name>` (hosp_admissions, icu_icustays, ...) with ALL source columns kept, as TEXT,
  exactly as written in the file. Empty fields become NULL; nothing is invented, parsed or re-based.
* Provenance: every row keeps `_src_row` (its 1-based data-row number in the source file), and `_source_files` records the
  file path, SHA256, size, header and row count per table. (table, _src_row) + the row's own source IDs trace any record.
* Checksums are verified against SHA256SUMS.txt when it is present. A mismatch, a malformed row or a row-count difference
  fails that table, which keeps its previous contents (each table loads in one transaction).
* Re-runs are safe: a table whose file is byte-identical to the last successful import is skipped ("unchanged"); a changed
  file replaces the table atomically. `_src_row` is the primary key, so a row can never be stored twice.
* Opaque test IDs (MIMIC-P-001, MIMIC-E-0001) are assigned sequentially and kept stable across re-runs. They are not derived
  from subject_id / hadm_id digits.
* The report holds counts only, never record values.

Run:  .venv\\Scripts\\python scripts\\import_mimic.py --source data\\external\\src\\mimic-iv-clinical-database-demo-2.2
"""
import csv
import gzip
import hashlib
import io
import json
import re
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import DATASET, DEFAULT_DB, VERSION

csv.field_size_limit(10 ** 8)
IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")
BATCH = 5000

# Indexes for the columns the read-only service queries by.
INDEX_COLS = ("subject_id", "hadm_id", "stay_id", "itemid")


def _utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def discover(source: Path):
    """[(table_name, relative_path, absolute_path)] for every CSV / CSV.GZ in the dataset (root, hosp/, icu/)."""
    out = []
    for p in sorted(source.rglob("*")):
        if not p.is_file():
            continue
        name = p.name
        if name.endswith(".csv.gz"):
            stem = name[:-7]
        elif name.endswith(".csv"):
            stem = name[:-4]
        else:
            continue
        rel = p.relative_to(source).as_posix()
        parts = rel.split("/")
        table = stem if len(parts) == 1 else f"{parts[-2]}_{stem}"
        table = table.lower()
        if not IDENT.match(table):
            raise ValueError(f"unsupported file name: {rel}")
        out.append((table, rel, p))
    return out


def read_checksums(source: Path):
    f = source / "SHA256SUMS.txt"
    if not f.is_file():
        return None
    sums = {}
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            digest, name = line.split(maxsplit=1)
            sums[name.lstrip("*").strip()] = digest.lower()
    return sums


def _open_text(path: Path):
    raw = gzip.open(path, "rb") if path.name.endswith(".gz") else open(path, "rb")
    return io.TextIOWrapper(raw, encoding="utf-8", newline="")


def connect(db: Path):
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db), isolation_level=None)
    con.execute("PRAGMA journal_mode=DELETE")
    con.executescript("""
    CREATE TABLE IF NOT EXISTS _source_files (
        table_name TEXT PRIMARY KEY, rel_path TEXT NOT NULL, sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL,
        columns_json TEXT NOT NULL, row_count INTEGER NOT NULL, checksum_status TEXT NOT NULL,
        imported_at TEXT NOT NULL, run_id TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS _import_runs (
        run_id TEXT PRIMARY KEY, dataset TEXT NOT NULL, version TEXT NOT NULL, source_dir TEXT NOT NULL,
        started_at TEXT NOT NULL, finished_at TEXT, status TEXT, report_json TEXT
    );
    CREATE TABLE IF NOT EXISTS map_patient (
        test_patient_id TEXT PRIMARY KEY, subject_id TEXT NOT NULL UNIQUE, assigned_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS map_encounter (
        test_encounter_id TEXT PRIMARY KEY, hadm_id TEXT NOT NULL UNIQUE, subject_id TEXT NOT NULL,
        test_patient_id TEXT NOT NULL REFERENCES map_patient(test_patient_id), assigned_at TEXT NOT NULL
    );
    """)
    return con


def _q(name):
    if not IDENT.match(name):
        raise ValueError(f"unsafe identifier {name!r}")
    return f'"{name}"'


def import_table(con, table, rel, path, expected_sha, force, run_id):
    """Load one file. Returns a per-table result dict (counts and status only)."""
    digest = sha256(path)
    res = {"table": table, "file": rel, "sha256": digest, "size_bytes": path.stat().st_size}
    if expected_sha is None:
        res["checksum"] = "not_listed"
    elif expected_sha == digest:
        res["checksum"] = "ok"
    else:
        res.update(status="failed", checksum="MISMATCH", error="SHA256 does not match SHA256SUMS.txt; table left unchanged")
        return res

    prev = con.execute("SELECT sha256, row_count FROM _source_files WHERE table_name=?", (table,)).fetchone()
    exists = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    if prev and exists and prev[0] == digest and not force:
        stored = con.execute(f"SELECT COUNT(*) FROM {_q(table)}").fetchone()[0]
        if stored == prev[1]:
            res.update(status="unchanged", rows_in_file=prev[1], rows_stored=stored)
            return res

    with _open_text(path) as fh:
        reader = csv.reader(fh)
        try:
            header = next(reader)
        except StopIteration:
            res.update(status="failed", error="empty file (no header)")
            return res
        header = [h.strip().lower() for h in header]
        if len(set(header)) != len(header) or not all(IDENT.match(h) for h in header) or any(h.startswith("_") for h in header):
            res.update(status="failed", error="unexpected header")
            return res
        cols = ", ".join(f"{_q(h)} TEXT" for h in header)
        tmp = f"_load_{table}"
        con.execute("BEGIN IMMEDIATE")
        try:
            con.execute(f"DROP TABLE IF EXISTS {_q(tmp)}")
            con.execute(f"CREATE TABLE {_q(tmp)} (_src_row INTEGER PRIMARY KEY, {cols})")
            sql = f"INSERT INTO {_q(tmp)} VALUES ({', '.join('?' * (len(header) + 1))})"
            n, bad, batch = 0, 0, []
            for row in reader:
                n += 1
                if len(row) != len(header):
                    bad += 1
                    continue
                batch.append([n] + [v if v != "" else None for v in row])
                if len(batch) >= BATCH:
                    con.executemany(sql, batch)
                    batch.clear()
            if batch:
                con.executemany(sql, batch)
            if bad:
                raise ValueError(f"{bad} malformed row(s) (wrong number of fields)")
            stored = con.execute(f"SELECT COUNT(*) FROM {_q(tmp)}").fetchone()[0]
            if stored != n:
                raise ValueError(f"row count mismatch: file has {n} data rows, {stored} stored")
            con.execute(f"DROP TABLE IF EXISTS {_q(table)}")
            con.execute(f"ALTER TABLE {_q(tmp)} RENAME TO {_q(table)}")
            for c in INDEX_COLS:
                if c in header:
                    con.execute(f"CREATE INDEX IF NOT EXISTS {_q('ix_' + table + '_' + c)} ON {_q(table)}({_q(c)})")
            con.execute("INSERT OR REPLACE INTO _source_files VALUES (?,?,?,?,?,?,?,?,?)",
                        (table, rel, digest, res["size_bytes"], json.dumps(header), n, res["checksum"], _utc(), run_id))
            con.execute("COMMIT")
        except Exception as exc:
            con.execute("ROLLBACK")
            res.update(status="failed", error=str(exc))
            return res
    res.update(status="imported", rows_in_file=n, rows_stored=stored, columns=len(header))
    return res


def _has(con, table):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def assign_test_ids(con):
    """Stable, sequential opaque IDs. Existing assignments are never changed; new source IDs get the next number."""
    if not (_has(con, "hosp_patients") and _has(con, "hosp_admissions")):
        return {"patients": 0, "encounters": 0}
    now = _utc()
    con.execute("BEGIN IMMEDIATE")
    try:
        known = {r[0] for r in con.execute("SELECT subject_id FROM map_patient")}
        n = con.execute("SELECT COUNT(*) FROM map_patient").fetchone()[0]
        for (sid,) in con.execute("SELECT DISTINCT subject_id FROM hosp_patients WHERE subject_id IS NOT NULL "
                                  "ORDER BY CAST(subject_id AS INTEGER)").fetchall():
            if sid not in known:
                n += 1
                con.execute("INSERT INTO map_patient VALUES (?,?,?)", (f"MIMIC-P-{n:03d}", sid, now))
        known = {r[0] for r in con.execute("SELECT hadm_id FROM map_encounter")}
        m = con.execute("SELECT COUNT(*) FROM map_encounter").fetchone()[0]
        rows = con.execute("""SELECT a.hadm_id, a.subject_id, mp.test_patient_id FROM hosp_admissions a
                              JOIN map_patient mp ON mp.subject_id = a.subject_id
                              WHERE a.hadm_id IS NOT NULL
                              ORDER BY CAST(a.subject_id AS INTEGER), a.admittime, CAST(a.hadm_id AS INTEGER)""").fetchall()
        for hadm, sid, tpid in rows:
            if hadm not in known:
                known.add(hadm)
                m += 1
                con.execute("INSERT INTO map_encounter VALUES (?,?,?,?,?)", (f"MIMIC-E-{m:04d}", hadm, sid, tpid, now))
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    return {"patients": con.execute("SELECT COUNT(*) FROM map_patient").fetchone()[0],
            "encounters": con.execute("SELECT COUNT(*) FROM map_encounter").fetchone()[0]}


def _count(con, sql):
    return con.execute(sql).fetchone()[0]


def validate(con):
    """Relationship and sanity checks. Returns {check: {"count": n, "ok": bool, "note": str}} - counts only."""
    checks = {}

    def add(name, n, ok_when_zero=True, note=""):
        checks[name] = {"count": n, "ok": (n == 0) if ok_when_zero else True, "note": note}

    if _has(con, "hosp_patients"):
        add("patients: duplicate subject_id", _count(con, "SELECT COUNT(*) - COUNT(DISTINCT subject_id) FROM hosp_patients"))
        add("patients: missing subject_id", _count(con, "SELECT COUNT(*) FROM hosp_patients WHERE subject_id IS NULL"))
    if _has(con, "hosp_admissions"):
        add("admissions: duplicate hadm_id", _count(con, "SELECT COUNT(*) - COUNT(DISTINCT hadm_id) FROM hosp_admissions"))
        add("admissions: missing hadm_id or subject_id",
            _count(con, "SELECT COUNT(*) FROM hosp_admissions WHERE hadm_id IS NULL OR subject_id IS NULL"))
        if _has(con, "hosp_patients"):
            add("admissions: subject_id not in patients (orphan)", _count(con, """SELECT COUNT(*) FROM hosp_admissions a
                WHERE NOT EXISTS (SELECT 1 FROM hosp_patients p WHERE p.subject_id = a.subject_id)"""))
        add("admissions: dischtime before admittime",
            _count(con, "SELECT COUNT(*) FROM hosp_admissions WHERE dischtime IS NOT NULL AND dischtime < admittime"))
    if _has(con, "demo_subject_id") and _has(con, "hosp_patients"):
        add("demo_subject_id vs patients: IDs in one list but not the other", _count(con, """SELECT
            (SELECT COUNT(*) FROM demo_subject_id d WHERE NOT EXISTS (SELECT 1 FROM hosp_patients p WHERE p.subject_id=d.subject_id))
          + (SELECT COUNT(*) FROM hosp_patients p WHERE NOT EXISTS (SELECT 1 FROM demo_subject_id d WHERE d.subject_id=p.subject_id))"""))

    for t in ("hosp_transfers", "hosp_services", "icu_icustays", "hosp_labevents", "hosp_microbiologyevents", "hosp_emar",
              "hosp_prescriptions", "hosp_diagnoses_icd", "hosp_procedures_icd"):
        if not _has(con, t):
            continue
        cols = {r[1] for r in con.execute(f"PRAGMA table_info({_q(t)})")}
        if "subject_id" in cols and _has(con, "hosp_patients"):
            add(f"{t}: subject_id not in patients (orphan)", _count(con, f"""SELECT COUNT(*) FROM {_q(t)} x
                WHERE NOT EXISTS (SELECT 1 FROM hosp_patients p WHERE p.subject_id = x.subject_id)"""))
        if "hadm_id" in cols and _has(con, "hosp_admissions"):
            add(f"{t}: hadm_id not in admissions (orphan)", _count(con, f"""SELECT COUNT(*) FROM {_q(t)} x
                WHERE x.hadm_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM hosp_admissions a WHERE a.hadm_id = x.hadm_id)"""))
            add(f"{t}: hadm_id belongs to a different subject", _count(con, f"""SELECT COUNT(*) FROM {_q(t)} x
                JOIN hosp_admissions a ON a.hadm_id = x.hadm_id WHERE a.subject_id <> x.subject_id"""))
            add(f"{t}: rows without hadm_id (allowed: e.g. ED-only visits, outpatient tests)",
                _count(con, f"SELECT COUNT(*) FROM {_q(t)} WHERE hadm_id IS NULL"), ok_when_zero=False,
                note="informational")
        if {"intime", "outtime"} <= cols:
            add(f"{t}: outtime before intime",
                _count(con, f"SELECT COUNT(*) FROM {_q(t)} WHERE outtime IS NOT NULL AND intime IS NOT NULL AND outtime < intime"))
    if _has(con, "map_encounter") and _has(con, "hosp_admissions"):
        add("mapping: admissions without a test encounter ID", _count(con, """SELECT COUNT(*) FROM hosp_admissions a
            WHERE NOT EXISTS (SELECT 1 FROM map_encounter m WHERE m.hadm_id = a.hadm_id)"""))
    return checks


def run(source, db=DEFAULT_DB, force=False, only=None, verify=True):
    """Import every CSV under `source` into `db`. Returns the report dict (counts only)."""
    from . import require_not_quarantined
    require_not_quarantined()                                    # ADR-015: the importer is quarantined
    source, db = Path(source).resolve(), Path(db).resolve()
    if not source.is_dir():
        raise FileNotFoundError(f"source folder not found: {source}")
    if source in db.parents:
        raise ValueError("the database must not be written inside the source folder (source files stay unchanged)")
    files = discover(source)
    if not files:
        raise FileNotFoundError(f"no .csv or .csv.gz files under {source}")
    sums = read_checksums(source) if verify else None
    run_id = uuid.uuid4().hex[:12]
    started = time.monotonic()
    con = connect(db)
    try:
        con.execute("INSERT INTO _import_runs(run_id,dataset,version,source_dir,started_at) VALUES (?,?,?,?,?)",
                    (run_id, DATASET, VERSION, source.name, _utc()))
        tables = []
        for table, rel, path in files:
            if only and table not in only:
                continue
            expected = sums.get(rel) if sums is not None else None
            tables.append(import_table(con, table, rel, path, expected, force, run_id))
        ids = assign_test_ids(con)
        checks = validate(con)
        failed = [t["table"] for t in tables if t["status"] == "failed"]
        bad_checks = [k for k, v in checks.items() if not v["ok"]]
        report = {
            "dataset": DATASET, "version": VERSION, "run_id": run_id, "source_dir": source.name,
            "database": db.name, "checksums_file": "present" if sums is not None else ("skipped" if not verify else "absent"),
            "tables": tables, "test_ids": ids, "checks": checks,
            "summary": {
                "files": len(tables),
                "imported": sum(t["status"] == "imported" for t in tables),
                "unchanged": sum(t["status"] == "unchanged" for t in tables),
                "failed": failed,
                "rows_stored": sum(t.get("rows_stored", 0) for t in tables),
                "failed_checks": bad_checks,
                "seconds": round(time.monotonic() - started, 1),
            },
        }
        status = "ok" if not failed and not bad_checks else ("failed" if failed else "ok_with_warnings")
        report["status"] = status
        con.execute("UPDATE _import_runs SET finished_at=?, status=?, report_json=? WHERE run_id=?",
                    (_utc(), status, json.dumps(report), run_id))
        return report
    finally:
        con.close()


def report_markdown(report) -> str:
    s = report["summary"]
    lines = [f"# MIMIC-IV Demo import report", "",
             f"- Dataset: {report['dataset']} v{report['version']} (source folder `{report['source_dir']}`)",
             f"- Database: `{report['database']}` | run `{report['run_id']}` | status **{report['status']}**",
             f"- Checksum file: {report['checksums_file']}",
             f"- Files: {s['files']} | imported {s['imported']} | unchanged {s['unchanged']} | failed {len(s['failed'])}"
             f" | rows stored {s['rows_stored']:,} | {s['seconds']} s",
             f"- Test IDs: {report['test_ids']['patients']} patients, {report['test_ids']['encounters']} encounters", "",
             "| Table | File | Status | Checksum | Rows in file | Rows stored |", "|---|---|---|---|---:|---:|"]
    for t in report["tables"]:
        lines.append(f"| {t['table']} | {t['file']} | {t['status']} | {t.get('checksum', '')} | "
                     f"{t.get('rows_in_file', '')} | {t.get('rows_stored', '')} |" + (f" {t['error']}" if t.get("error") else ""))
    lines += ["", "| Check | Count | Result |", "|---|---:|---|"]
    for k, v in report["checks"].items():
        lines.append(f"| {k} | {v['count']} | {'info' if v['note'] == 'informational' else ('ok' if v['ok'] else 'FAIL')} |")
    return "\n".join(lines) + "\n"
