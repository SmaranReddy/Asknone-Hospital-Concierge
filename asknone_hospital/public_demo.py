"""The hosted demonstration environment (ADR-019): a synthetic hospital on a public HTTPS address.

It is NOT production. Production refuses every synthetic adapter, demo account and simulated clock, and a public demo is made of
exactly those, so it runs with ASKNONE_ENV=development. Development has none of production's guards, so this module adds the ones
an internet-facing demo needs and refuses to serve while any of them is missing (`problems`, called by auth.settings).

The simulation clock and the reset
- Synthetic facts go stale 78+ minutes after the source's reference time and the roster ends two days after it, as designed
  (ADR-015, ADR-016). A server that is up for a week must therefore start a NEW simulation, not only restore old rows.
- The clock specification lives in the database (`deployment_meta.simulated_time`), not in the container environment. The app loads it
  on every run and the worker on every tick, so app, worker, backups and restores can never disagree about the time.
- `reset` copies the prepared baseline, stamps a fresh clock into the COPY, and then replaces the live content through SQLite's
  backup API (one transaction). The baseline's records are never re-stamped: they stay where they were on the simulated timeline.
- The scheduler and a reset share one lock (`exclusive`). Without it a tick holding the old clock could escalate the whole new baseline.

Every destructive function refuses a database without the demo marker, so it cannot touch another AskNone database.
"""
import json
import os
import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import clock

FLAG = "ASKNONE_PUBLIC_DEMO"
MARKER_KEY, MARKER = "demo_environment", "public-demo-v2"      # v2: Synthea-backed patients (ADR-021); a v1 database is refused
CLOCK_KEY, RESET_KEY = "simulated_time", "demo_reset_at"
PATIENTS_KEY, DIGEST_KEY = "patient_source", "source_digest"  # which dataset the patients come from, and which build of it
GATE_SECRET = "ASKNONE_DEMO_GATE_SECRET"
GOLDEN = "ASKNONE_DEMO_GOLDEN_DB"
HEARTBEAT = "ASKNONE_WORKER_HEARTBEAT"
MIN_SECRET = 32
PROVISION = "ASKNONE_DEMO_SOURCE_FILE"                    # the prepared source as supplied; `init` checks it and installs a copy at SOURCE
# Content that must never be in the served source: vocabularies we hold no licence to show, identifiers, addresses, providers, costs (ADR-021).
NOT_SHOWN = ("snomed", "icd-10", "ada.org", "ssn", "telecom", "\"address\"", "serviceprovider", "practitioner", "\"location\"", "\"claim", "presentedform")
SOURCE = "ASKNONE_SYNTHETIC_SOURCE_DB"
SITE_PATIENT, SITE_PATIENT_NAME = "PT-2001", "Imroze"     # who the front page's chat is signed in as (ADR-023): fabricated, no record in the hospital source
SITE_VISIT = {"doctor": "Dr. Sameer Joshi (demo)", "department": "ENT", "date": date(2022, 3, 14), "problem": "a sinus problem",
              "medicines": "a nasal spray for 8 weeks"}       # the simulated old record the chat starts from (ADR-025): fictional, not in any database
REPO_DB = Path(__file__).resolve().parent.parent / "data" / "asknone_demo.db"


class DemoEnvironmentError(RuntimeError):
    """The demo environment is missing, not marked as a demo, or busy."""


def _env(env):
    return env if env is not None else os.environ


def _get(env, key) -> str:
    return (_env(env).get(key) or "").strip()


def requested(env=None) -> bool:
    return _get(env, FLAG) == "1"


# ---------------------------------------------------------------------------------------------------------------- startup guard
def problems(env=None) -> list:
    """Every reason this configuration must not be served on a public address. Empty list = may start."""
    from . import hospital_config
    from .auth import settings
    p = []
    if settings.is_production(env):
        return [f"production refuses {FLAG}: the hosted demonstration is synthetic and is never a production deployment"]
    for key, want in (("ASKNONE_APP_SURFACE", "all"), ("ASKNONE_STAFF_AUTH", "demo"), ("ASKNONE_DEMO_OTP_CONSOLE", "0"), ("ASKNONE_DEMO", "0"),
                      ("ASKNONE_HANDOFF", "on_request"), ("ASKNONE_RELATIVE_ID_CHECK", "off")):
        if _get(env, key) != want:
            p.append(f"the public demo needs {key}={want}")
    if settings.otp_mode_or_none(env) != "demo" or settings.identity_mode(env) != "demo":
        p.append("the public demo serves only the fabricated demo identities")
    for key, why in (("ASKNONE_DEV_OTP_OUTBOX", "codes must not be written to a file"),
                     ("ASKNONE_DEMO_PICKER", "it signs in without a code"), ("ASKNONE_CHAT_FIRST", "it is a different pilot layout"),
                     ("ASKNONE_MIMIC_DB_PATH", "MIMIC is quarantined (ADR-015)"),
                     ("ASKNONE_DEMO_IDENTITY_FILE", "only the built-in fabricated accounts are allowed")):
        if _get(env, key) not in ("", "0"):
            p.append(f"the public demo refuses {key}: {why}")
    for key in (GATE_SECRET, "ASKNONE_AUTH_SECRET"):
        if len(_get(env, key)) < MIN_SECRET:
            p.append(f"the public demo needs {key} with at least {MIN_SECRET} characters")
    if _get(env, GATE_SECRET) and _get(env, GATE_SECRET) == _get(env, "ASKNONE_AUTH_SECRET"):
        p.append(f"{GATE_SECRET} and ASKNONE_AUTH_SECRET must be different")
    if _get(env, "ASKNONE_USE_LLM") == "1" and not (_limit(env, "ASKNONE_LLM_DAILY_CALLS") and _limit(env, "ASKNONE_LLM_MAX_PER_MINUTE")):
        p.append("the public demo needs ASKNONE_LLM_DAILY_CALLS and ASKNONE_LLM_MAX_PER_MINUTE when Claude is on")
    try:
        h = hospital_config.load(hospital_config.configured_path(_env(env)))
        if h.approval.get("status") != "demo" or h.domain("diagnostics").adapter != "synthea_fhir_r4":
            p.append(f"the public demo serves only the fictional hospital with Synthea-backed patients, not {h.hospital_id!r}")
    except hospital_config.ConfigError:
        pass                                              # already reported by settings._manifest
    p += source_problems(_get(env, SOURCE))
    try:
        meta = _marked(_live(env))
        if not p and meta.get(PATIENTS_KEY) != patient_source(_get(env, SOURCE)):
            p.append("the demo database and the hospital source hold different patients (run scripts/demo_env.py init)")
    except DemoEnvironmentError as exc:
        p.append(str(exc))
    return p


HOW_TO_PROVIDE = ("Build it with: python scripts/build_synthetic_env.py build --hospital hospital-cloud-demo (DEPLOYMENT.md, "
                  "'The patient dataset'). The demo never replaces missing patients with invented ones")


def _query(path, *queries):
    con = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, timeout=10)
    try:
        return [con.execute(q).fetchone()[0] for q in queries]
    finally:
        con.close()


def patient_source(path) -> str:
    return "synthea:" + str(_query(path, "SELECT value FROM source_meta WHERE key='synthea_dataset_id'")[0])


def source_problems(path) -> list:
    """Why this hospital source cannot carry the demo: it must be there, be synthetic, and hold a Synthea record for every one of its patients.
    Cheap enough for every page load; `demo_env.py init` runs the full validator."""
    if not path or not Path(path).is_file():
        return [f"the Synthea patient dataset is missing ({SOURCE}). {HOW_TO_PROVIDE}"]
    try:
        synthetic, dataset, expected, linked, people, visits = _query(
            path, "SELECT COUNT(*) FROM source_meta WHERE key='synthetic' AND value='true'",
            "SELECT COUNT(*) FROM source_meta WHERE key='synthea_dataset_id' AND value<>''",
            "SELECT COALESCE(MAX(CAST(value AS INTEGER)), 0) FROM source_meta WHERE key='patients'", "SELECT COUNT(*) FROM patient_links",
            "SELECT COUNT(*) FROM patient_links l JOIN fhir_resources f ON f.patient_ref=l.source_patient_ref AND f.resource_type='Patient' AND f.origin='synthea'",
            "SELECT COUNT(DISTINCT patient_ref) FROM fhir_resources WHERE resource_type='Encounter' AND origin='synthea'")
    except sqlite3.Error:
        return [f"{SOURCE} is not a readable hospital source. {HOW_TO_PROVIDE}"]
    if not (synthetic and dataset and expected and expected == linked == people == visits):
        return [f"the hospital source is incomplete: {people} of {expected or 'an unknown number of'} Synthea patients. {HOW_TO_PROVIDE}"]
    return []


def _limit(env, key) -> int:
    return int(_get(env, key)) if _get(env, key).isdigit() else 0


def _live(env=None) -> Path:
    path = _get(env, "ASKNONE_DB_PATH")
    if not path or Path(path).resolve() == REPO_DB.resolve():
        raise DemoEnvironmentError("the public demo needs its own ASKNONE_DB_PATH (never data/asknone_demo.db)")
    return Path(path)


# ---------------------------------------------------------------------------------------------------------------- the front page's patient
def site_patient(store) -> str:
    """The front page's patient, added to the live demo database if it is not there (a reset removes it). Everything the hospital does not
    know about this patient stays empty, so the assistant says it cannot see it."""
    if not requested():
        raise DemoEnvironmentError("the front page's patient exists only in the hosted demo")
    if store.get_patient(SITE_PATIENT) is None:
        h = store.hospital
        with store.connect() as con:
            con.execute("INSERT OR IGNORE INTO patients(id,name,language,hospital,specialty,stage,owner,journey_note,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                        (SITE_PATIENT, SITE_PATIENT_NAME, "English", h.hospital_name, "", 1, h.stage_owners[1], "New enquiry; no appointment has been booked yet.",
                         store.now().isoformat(timespec="seconds")))
    return SITE_PATIENT


def last_visit(patient_id):
    """The simulated earlier visit of the front page's patient; None for everybody else and outside the hosted demo."""
    return SITE_VISIT if requested() and patient_id == SITE_PATIENT else None


# ---------------------------------------------------------------------------------------------------------------- database facts
def read_meta(path) -> dict:
    """deployment_meta of a database, read-only ({} if it is absent, empty or not an AskNone database)."""
    path = Path(path)
    if not path.is_file():
        return {}
    try:
        con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=10)
        try:
            return dict(con.execute("SELECT key, value FROM deployment_meta").fetchall())
        finally:
            con.close()
    except sqlite3.Error:
        return {}


def _marked(path) -> dict:
    meta = read_meta(path)
    if meta.get(MARKER_KEY) != MARKER:
        raise DemoEnvironmentError(f"{Path(path).name} is not an initialised demo database (run scripts/demo_env.py init)")
    return meta


def load_clock(env=None):
    """Put the live database's own simulation clock into the process environment, where clock.from_env reads it."""
    target = _env(env)
    try:
        spec = _marked(_live(env)).get(CLOCK_KEY)
    except DemoEnvironmentError:
        spec = None                                       # `problems` reports it; nothing is served
    if spec:
        target[clock.ENV] = spec
    else:
        target.pop(clock.ENV, None)
    return spec


# ---------------------------------------------------------------------------------------------------------------- locks
@contextmanager
def exclusive(name: str, timeout: float = 30, env=None):
    """A lock between processes and containers that share the data volume. SQLite holds it, so a crash releases it."""
    path = _live(env).with_name(f"{name}.lock")
    con = sqlite3.connect(path, timeout=timeout, isolation_level=None)
    try:
        try:
            con.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            raise DemoEnvironmentError(f"busy: another process holds the {name} lock") from None
        yield
    finally:
        con.close()


def escalate_overdue(store, env=None):
    """The page render's SLA check, never on a clock that a reset has just replaced. Skipped while busy: the worker does it anyway."""
    try:
        with exclusive("schedule", 1, env):
            if store.clock.simulated and read_meta(store.db_path).get(CLOCK_KEY) == store.clock.spec():
                store.escalate_overdue()
    except DemoEnvironmentError:
        pass


# ---------------------------------------------------------------------------------------------------------------- reset, backup, restore
def _copy(src: Path, dst: Path):
    s = sqlite3.connect(f"{Path(src).resolve().as_uri()}?mode=ro", uri=True, timeout=30)
    d = sqlite3.connect(dst, timeout=30)
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()


def _check(path: Path):
    con = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    try:
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise DemoEnvironmentError(f"{Path(path).name} failed SQLite's integrity check")
    except sqlite3.DatabaseError:
        raise DemoEnvironmentError(f"{Path(path).name} is not a readable SQLite database") from None
    finally:
        con.close()


def _set_meta(path, **values):
    con = sqlite3.connect(path, timeout=30)
    try:
        with con:
            for k, v in values.items():
                con.execute("INSERT INTO deployment_meta(key,value,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET "
                            "value=excluded.value, updated_at=excluded.updated_at", (k, v, datetime.now(timezone.utc).isoformat(timespec="seconds")))
    finally:
        con.close()


def mark(path, start: datetime, digest: str):
    """Mark a freshly PREPARED database as this demo's baseline. `start` is where its simulated timeline continues; `digest` names the source build."""
    _set_meta(path, **{MARKER_KEY: MARKER, CLOCK_KEY: clock.simulation_spec(start), DIGEST_KEY: digest})


def set_aside(path) -> Path:
    """Move a database that no longer fits (older demo, other source build) out of the way. Nothing is deleted."""
    path = Path(path)
    kept = path.with_name(f"{path.stem}.superseded-{datetime.now(timezone.utc):%Y%m%dT%H%M%S-%fZ}{path.suffix}")
    os.replace(path, kept)
    return kept


def reset(env=None, actor: str = "demo-operator") -> str:
    """Return the live demo database to the prepared baseline on a fresh simulation clock. Returns the new clock specification."""
    golden, live = Path(_get(env, GOLDEN) or "/nonexistent"), _live(env)
    base = _marked(golden)
    if golden.resolve() == live.resolve():
        raise DemoEnvironmentError("the baseline and the live database must be different files")
    if live.exists():
        if _marked(live).get("hospital_id") != base.get("hospital_id"):
            raise DemoEnvironmentError("the live database belongs to another hospital: reset refused")
    now = datetime.now(timezone.utc)
    spec = clock.simulation_spec(datetime.fromisoformat(base[CLOCK_KEY].split("@", 1)[0]), now)
    with exclusive("schedule", 60, env), tempfile.TemporaryDirectory(dir=live.parent, prefix="reset-") as tmp:
        fresh = Path(tmp) / "fresh.db"
        _copy(golden, fresh)
        _set_meta(fresh, **{CLOCK_KEY: spec, RESET_KEY: now.isoformat(timespec="seconds")})
        con = sqlite3.connect(fresh)
        with con:
            con.execute("INSERT INTO audit_events(actor,event_type,details,created_at) VALUES(?,?,?,?)",
                        (actor, "demo.reset", json.dumps({"clock": spec}), spec.split("@", 1)[0]))
        con.close()
        _copy(fresh, live)
    load_clock(env)
    return spec


def backup(target_dir, env=None) -> Path:
    live = _live(env)
    _marked(live)
    target = Path(target_dir)
    target.mkdir(parents=True, exist_ok=True)
    out = target / f"asknone-demo-{datetime.now(timezone.utc):%Y%m%dT%H%M%S-%fZ}.db"
    if out.exists():
        raise DemoEnvironmentError(f"{out.name} already exists")
    _copy(live, out)
    _check(out)
    return out


def restore(path, env=None) -> Path:
    """Replace the live demo database with a backup of the SAME demo hospital. The state before the restore is backed up first."""
    path, live = Path(path), _live(env)
    if not path.is_file():
        raise DemoEnvironmentError(f"no such backup: {path.name}")
    _check(path)
    meta = _marked(path)
    if live.exists() and _marked(live).get("hospital_id") != meta.get("hospital_id"):
        raise DemoEnvironmentError("the backup belongs to another hospital: restore refused")
    if live.exists() and _marked(live).get(DIGEST_KEY) != meta.get(DIGEST_KEY):
        raise DemoEnvironmentError("the backup was made with another build of the patient dataset: restore refused")
    with exclusive("schedule", 60, env):
        before = backup(path.parent, env) if live.exists() else None
        _copy(path, live)
    load_clock(env)
    return before


# ---------------------------------------------------------------------------------------------------------------- status
def freshness(store) -> list:
    """[(domain, minutes left)] until each time-limited synthetic feed reads as stale, judged on the oldest fact served."""
    src = _get(None, SOURCE)
    con = sqlite3.connect(f"{Path(src).resolve().as_uri()}?mode=ro", uri=True)
    try:
        oldest = dict(con.execute("SELECT domain, MIN(observed_at) FROM ops_facts GROUP BY domain").fetchall())
    finally:
        con.close()
    now, out = store.now(), []
    for name, pol in store.hospital.data_domains.items():
        if pol.max_age_minutes and oldest.get(name):
            left = datetime.fromisoformat(oldest[name]) + timedelta(minutes=pol.max_age_minutes) - now
            out.append((name, int(left.total_seconds() // 60)))
    return sorted(out, key=lambda x: x[1])


def beat(result: dict, env=None):
    """The worker's real-time heartbeat (counts only), read by the container health check and the control panel."""
    path = _get(env, HEARTBEAT)
    if path:
        tmp = Path(path).with_suffix(".tmp")
        tmp.write_text(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **result}), encoding="utf-8")
        os.replace(tmp, path)


def heartbeat_age(env=None):
    """Seconds since the worker's last good tick, or None if it never ran."""
    try:
        at = json.loads(Path(_get(env, HEARTBEAT)).read_text(encoding="utf-8"))["at"]
        return (datetime.now(timezone.utc) - datetime.fromisoformat(at)).total_seconds()
    except (OSError, ValueError, KeyError):
        return None
