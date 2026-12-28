"""SQLite persistence and the human-handoff state machine.

Conversation ownership rules (see ARCHITECTURE.md):
  * conversations.owner_mode is 'AI' or 'HUMAN'.
  * It becomes 'HUMAN' ONLY when a staff member accepts a handoff (PENDING -> HUMAN_ACTIVE).
  * It returns to 'AI' only when the staff member resolves the handoff or explicitly returns control,
    and only if no other handoff on the same conversation is still HUMAN_ACTIVE.
  * Creating, routing or approving something never changes ownership by itself.
Every state change is a single conditional UPDATE inside a BEGIN IMMEDIATE transaction, so two staff members
acting at once cannot both succeed.
"""
import json
import re
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from .constants import JOURNEY_STAGES, OPEN_STATUSES
from . import clock as clock_mod, hospital_config, observability, roster
from .replies import say, team_name
from . import memory as mem
from . import scheduling
from .seed import DEMO_PATIENTS, PATIENT_FACTS, SEED_CONTENT, SEED_FOLLOWUPS, PREP_ITEMS, SEED_PREP, SEED_ANCHOR, SEED_PRESCRIPTIONS, shift_dates

PROFILE_KEYS = ("insurance_type", "out_of_state", "documents", "documents_pending", "language_pref", "insurance_provider", "employer_name",
                "travel_origin", "accommodation_needed", "attendant_required", "attendant_name", "preferred_contact_method",
                "appointment_type_preference")
PATIENT_COLUMNS = {"name", "age", "language", "hospital", "specialty", "stage", "owner", "family_contact", "visit_date",
                   "appointment_status", "insurance_status", "insurance_detail", "estimate_inr", "running_bill_inr",
                   "bill_note", "next_update", "last_doctor_update", "journey_note"}


def _iso(now: Optional[datetime] = None) -> str:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc).isoformat(timespec="seconds")


def utcnow() -> str:
    return _iso()


def default_db_path() -> str:
    return os.environ.get("ASKNONE_DB_PATH", str(Path(__file__).resolve().parent.parent / "data" / "asknone_demo.db"))


def profile_for(handoff_type: str, hospital=None):
    """Routing profile of a handoff type. Pass the Store's hospital (store.hospital); the default is the active manifest."""
    return (hospital or hospital_config.active()).profile(handoff_type)


class TenantMismatch(RuntimeError):
    """The database belongs to a different hospital than the manifest this process serves."""


class TimelineMismatch(RuntimeError):
    """The database was written on the other coordination clock (real time vs simulation time, ADR-016)."""


class Store:
    def __init__(self, db_path: Optional[str] = None, hospital=None, clock=None):
        self.db_path = db_path or default_db_path()
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.last_error = ""
        # The hospital this store serves (ADR-008): routing, roster, escalation, thresholds and data-domain adapters.
        self.hospital = hospital or hospital_config.active()
        # The coordination clock (ADR-016): real time unless ASKNONE_SIMULATED_TIME configures a simulation. Sessions, codes and
        # OIDC never use it; they keep the real clock.
        self.clock = clock or clock_mod.from_env()
        self.init_db()
        self.bind_timeline()
        self.bind_hospital()
        self.seed_patients()
        self.ensure_schedule()

    # ------------------------------------------------------------------ connection
    @contextmanager
    def connect(self, write: bool = True):
        con = sqlite3.connect(self.db_path, timeout=20, isolation_level=None)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        try:
            if write:
                con.execute("BEGIN IMMEDIATE")
            yield con
            if write:
                con.execute("COMMIT")
        except Exception:
            if write:
                try:
                    con.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
            raise
        finally:
            con.close()

    # ------------------------------------------------------------------ schema
    def init_db(self):
        with self.connect(False) as con:
            con.executescript("""
            CREATE TABLE IF NOT EXISTS patients (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, age INTEGER, language TEXT, hospital TEXT, specialty TEXT,
                stage INTEGER NOT NULL, owner TEXT, family_contact TEXT, visit_date TEXT, appointment_status TEXT,
                insurance_status TEXT, insurance_detail TEXT, estimate_inr INTEGER, running_bill_inr INTEGER,
                bill_note TEXT, next_update TEXT, last_doctor_update TEXT, journey_note TEXT, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS patient_facts (
                patient_id TEXT NOT NULL REFERENCES patients(id), key TEXT NOT NULL, value TEXT,
                PRIMARY KEY (patient_id, key)
            );
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES patients(id),
                owner_mode TEXT NOT NULL DEFAULT 'AI', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id TEXT NOT NULL REFERENCES conversations(id),
                sender TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS handoffs (
                id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES patients(id),
                conversation_id TEXT NOT NULL REFERENCES conversations(id),
                handoff_type TEXT NOT NULL, priority TEXT NOT NULL DEFAULT 'NORMAL', status TEXT NOT NULL DEFAULT 'PENDING',
                assigned_to TEXT NOT NULL, requested_by TEXT NOT NULL DEFAULT 'AI assistant', summary TEXT NOT NULL,
                transcript_json TEXT NOT NULL, latest_request TEXT NOT NULL, reviewer_note TEXT, accepted_by TEXT,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL, resolved_at TEXT
            );
            CREATE TABLE IF NOT EXISTS audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id TEXT, conversation_id TEXT, handoff_id TEXT,
                actor TEXT NOT NULL, event_type TEXT NOT NULL, details TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS clinical_content (
                id INTEGER PRIMARY KEY AUTOINCREMENT, seed_key TEXT UNIQUE, patient_id TEXT NOT NULL REFERENCES patients(id),
                kind TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'DRAFT', source TEXT NOT NULL,
                author TEXT, reviewed_by TEXT, reviewed_at TEXT, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS followups (
                id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id TEXT NOT NULL REFERENCES patients(id),
                day INTEGER NOT NULL, due_date TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'SCHEDULED',
                reported_text TEXT, updated_at TEXT, UNIQUE(patient_id, day)
            );
            CREATE TABLE IF NOT EXISTS prep_items (
                patient_id TEXT NOT NULL REFERENCES patients(id), item TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'PENDING',
                updated_by TEXT, updated_at TEXT, PRIMARY KEY (patient_id, item)
            );
            -- Internal test cases linked to an external de-identified dataset (MIMIC-IV demo). Holds opaque test IDs only:
            -- no source row, value or source identifier is ever copied into this database.
            CREATE TABLE IF NOT EXISTS external_record_links (
                patient_id TEXT PRIMARY KEY REFERENCES patients(id), source TEXT NOT NULL, source_version TEXT NOT NULL,
                test_patient_id TEXT NOT NULL, test_encounter_id TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
                UNIQUE(source, test_encounter_id)
            );
            -- Doctor-recorded prescriptions (MOCK in this prototype). Written only through StaffScope.prescribe by a doctor
            -- (prescriptions.write); patients read their own through PatientScope. Instructions are stored exactly as typed.
            CREATE TABLE IF NOT EXISTS prescriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT, seed_key TEXT UNIQUE, patient_id TEXT NOT NULL REFERENCES patients(id),
                medicine TEXT NOT NULL, instructions TEXT NOT NULL, prescribed_by TEXT NOT NULL, prescribed_by_name TEXT NOT NULL,
                prescribed_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','STOPPED')),
                stopped_at TEXT, stopped_by TEXT, source TEXT NOT NULL, source_ref TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_prescriptions_patient ON prescriptions(patient_id, status);
            CREATE TABLE IF NOT EXISTS doctors (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, specialty TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS slots (
                id INTEGER PRIMARY KEY AUTOINCREMENT, doctor_id TEXT NOT NULL REFERENCES doctors(id), start_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'free', patient_id TEXT REFERENCES patients(id), appointment_type TEXT,
                booked_at TEXT, UNIQUE(doctor_id, start_at)
            );
            -- Patient authentication (asknone_hospital/auth, PATIENT_AUTHENTICATION.md). No raw code, token or (in challenges)
            -- phone number is stored: codes and phones are HMAC-SHA256 under ASKNONE_AUTH_SECRET, tokens are SHA-256.
            CREATE TABLE IF NOT EXISTS otp_challenges (
                id TEXT PRIMARY KEY, phone_hmac TEXT NOT NULL, code_hmac TEXT, has_account INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'ACTIVE', attempts INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL, closed_at TEXT, delivery_ref TEXT
            );
            CREATE TABLE IF NOT EXISTS auth_sessions (
                token_hash TEXT PRIMARY KEY, session_ref TEXT NOT NULL UNIQUE, kind TEXT NOT NULL,
                patient_id TEXT NOT NULL REFERENCES patients(id), delegation_id INTEGER REFERENCES patient_delegations(id),
                created_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, idle_expires_at TEXT NOT NULL,
                absolute_expires_at TEXT NOT NULL, ended_at TEXT, end_reason TEXT
            );
            -- Verified attendant access. Created only through auth/delegations.create_delegation after the hospital verifies the
            -- relationship (in this prototype: tests and the synthetic scenario runner, fabricated data); never from anything a
            -- family member types.
            CREATE TABLE IF NOT EXISTS patient_delegations (
                id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id TEXT NOT NULL REFERENCES patients(id),
                attendant_phone TEXT NOT NULL, attendant_name TEXT NOT NULL, relationship TEXT, permissions TEXT NOT NULL,
                verified_by TEXT NOT NULL, verification_note TEXT, created_at TEXT NOT NULL, expires_at TEXT,
                revoked_at TEXT, revoked_by TEXT, revoke_reason TEXT
            );
            -- Which hospital this database belongs to, and which manifest it last ran with (ADR-008). One database = one hospital.
            CREATE TABLE IF NOT EXISTS deployment_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL);
            -- Staff identity (asknone_hospital/staff, ADR-009). Codes and tokens are stored only as HMACs / hashes.
            CREATE TABLE IF NOT EXISTS staff_accounts (
                staff_id TEXT PRIMARY KEY, hospital_id TEXT NOT NULL, display_name TEXT NOT NULL, roles_json TEXT NOT NULL,
                teams_json TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, source TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS staff_challenges (
                id TEXT PRIMARY KEY, staff_key TEXT NOT NULL, code_hmac TEXT, attempts INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL, closed_at TEXT);
            CREATE TABLE IF NOT EXISTS staff_sessions (
                token_hash TEXT PRIMARY KEY, session_ref TEXT NOT NULL UNIQUE, staff_id TEXT NOT NULL REFERENCES staff_accounts(staff_id),
                provider TEXT NOT NULL, created_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, idle_expires_at TEXT NOT NULL,
                absolute_expires_at TEXT NOT NULL, ended_at TEXT, end_reason TEXT);
            -- OIDC identity bindings (ADR-009): the provider's (issuer, subject) -> exactly one staff account, synced from the directory.
            CREATE TABLE IF NOT EXISTS staff_identities (
                issuer TEXT NOT NULL, subject TEXT NOT NULL, staff_id TEXT NOT NULL REFERENCES staff_accounts(staff_id),
                hospital_id TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL, PRIMARY KEY (issuer, subject));
            CREATE INDEX IF NOT EXISTS idx_staff_challenges ON staff_challenges(staff_key, created_at);
            CREATE INDEX IF NOT EXISTS idx_otp_phone ON otp_challenges(phone_hmac, created_at);
            CREATE INDEX IF NOT EXISTS idx_delegations_phone ON patient_delegations(attendant_phone);
            CREATE INDEX IF NOT EXISTS idx_slots_lookup ON slots(status, start_at);
            CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, id);
            CREATE INDEX IF NOT EXISTS idx_handoffs_status ON handoffs(status, priority, created_at);
            CREATE INDEX IF NOT EXISTS idx_audit_patient ON audit_events(patient_id, id);
            """)
        with self.connect() as con:
            # Migrations for databases created by earlier versions of the prototype.
            self._ensure_columns(con, "conversations", {"context_json": "TEXT", "role": "TEXT", "speaker_name": "TEXT"})
            self._ensure_columns(con, "messages", {"sender_role": "TEXT"})
            # Identity check in the chat (ADR-018), kept per SESSION: a reopened conversation must never carry it to the next person.
            self._ensure_columns(con, "auth_sessions", {"identity_confirmed_at": "TEXT", "identity_failures": "INTEGER NOT NULL DEFAULT 0",
                                                        "identity_failed_at": "TEXT", "identity_part": "TEXT", "after_message": "INTEGER NOT NULL DEFAULT 0"})
            # OIDC sessions (ADR-009): which provider login created the session (one session per login), and an opaque identity ref.
            self._ensure_columns(con, "staff_sessions", {"login_key": "TEXT", "idp_ref": "TEXT"})
            con.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_staff_sessions_login ON staff_sessions(login_key) WHERE login_key IS NOT NULL")
            self._ensure_columns(con, "handoffs", {
                "stage": "INTEGER", "reason": "TEXT", "next_step": "TEXT", "due_at": "TEXT", "due_kind": "TEXT",
                "escalation_level": "INTEGER DEFAULT 0", "assigned_person": "TEXT", "resolved_by": "TEXT",
                "confirmed_at": "TEXT", "reopened_count": "INTEGER DEFAULT 0", "context_json": "TEXT",
                "records_json": "TEXT", "original_assigned_to": "TEXT", "accepted_at": "TEXT",
                "first_response_at": "TEXT", "sla_breached": "INTEGER DEFAULT 0",
                "accepted_by_id": "TEXT",          # authenticated staff id of the owner (ADR-009); NULL for legacy/name-only accepts
                # Roster assignment (ADR-012): the person chosen, why, and who was already tried for this request.
                "assigned_staff_id": "TEXT", "assignment_basis": "TEXT", "tried_staff_json": "TEXT",
            })
            roster.ensure_schema(con)
            self._normalise_legacy(con)
            self._migrate_reported(con)

    # ------------------------------------------------------------------ coordination clock (ADR-016)
    def now(self) -> datetime:
        """Coordination time: SLA due times, escalation, roster, freshness, scheduling and coordination-record timestamps."""
        return self.clock.now()

    def _ts(self) -> str:
        return _iso(self.now())

    def bind_timeline(self):
        """Record which clock this database is written on, and refuse the other one afterwards.

        Simulated records read on the real clock would look days old (or be judged against the wrong roster); real-time records read
        on a simulated clock could make stale data look current. A database without the key ran on the real clock (all databases
        before ADR-016), unless it is still empty."""
        mode = self.clock.mode
        with self.connect() as con:
            row = con.execute("SELECT value FROM deployment_meta WHERE key='timeline'").fetchone()
            bound = row["value"] if row else None
            if bound is None:
                used = any(con.execute(f"SELECT 1 FROM {t} LIMIT 1").fetchone() for t in ("messages", "handoffs", "audit_events"))
                if used and mode != clock_mod.SYSTEM:
                    raise TimelineMismatch("This database already holds records written on the real clock; a simulation needs its own "
                                           "scratch database (ASKNONE_DB_PATH).")
                con.execute("INSERT INTO deployment_meta(key,value,updated_at) VALUES('timeline',?,?)", (mode, _iso()))
                if mode != clock_mod.SYSTEM:
                    self._audit(con, None, None, None, "system", "clock.simulated", {"clock": self.clock.describe()})
            elif bound != mode:
                raise TimelineMismatch(f"This database was written on {bound} time, but this process runs on {mode} time. "
                                       + ("Unset ASKNONE_SIMULATED_TIME or use a different ASKNONE_DB_PATH." if mode != clock_mod.SYSTEM
                                          else "Set the simulation's ASKNONE_SIMULATED_TIME, or use a different ASKNONE_DB_PATH."))

    def bind_hospital(self):
        """Bind this database to the manifest's hospital on first open; refuse another hospital's manifest afterwards.

        A changed manifest for the SAME hospital is allowed and audited as config.activated (old and new fingerprint), so every
        configuration a database has run with is on record.
        """
        h = self.hospital
        with self.connect() as con:
            meta = {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM deployment_meta").fetchall()}
            bound = meta.get("hospital_id")
            if bound is not None and bound != h.hospital_id:
                raise TenantMismatch(f"This database belongs to hospital {bound!r}, but the manifest is for {h.hospital_id!r}. "
                                     "Use that hospital's manifest, or a different ASKNONE_DB_PATH.")
            if meta.get("config_fingerprint") == h.fingerprint:
                return
            now = self._ts()
            for key, value in (("hospital_id", h.hospital_id), ("config_fingerprint", h.fingerprint), ("config_version", h.config_version)):
                con.execute("INSERT INTO deployment_meta(key,value,updated_at) VALUES(?,?,?) "
                            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at", (key, value, now))
            self._audit(con, None, None, None, "system", "config.activated",
                        {"hospital_id": h.hospital_id, "config_version": h.config_version, "fingerprint": h.fingerprint,
                         "previous_fingerprint": meta.get("config_fingerprint"), "approval": h.approval.get("status"),
                         "source": Path(h.source).name if h.source else None})

    def deployment_meta(self) -> dict:
        with self.connect(False) as con:
            return {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM deployment_meta").fetchall()}

    @staticmethod
    def _migrate_reported(con):
        """Import the first version's flat patient_facts['reported'] blob into structured, provenance-tagged memory (idempotent)."""
        for row in con.execute("SELECT patient_id, value FROM patient_facts WHERE key='reported'").fetchall():
            try:
                old = json.loads(row["value"]) or {}
            except ValueError:
                old = {}
            memory = Store._memory(con, row["patient_id"])
            conv = {"insurance_type": old.get("insurance_type"), "out_of_state": old.get("out_of_state") or None,
                    "preferred_language": old.get("language_pref"),
                    "documents": {d: "provided" for d in (old.get("documents") or [])} or None}
            for k, v in conv.items():
                nv = mem.validate_fact(k, v) if v is not None else None
                if nv is not None and k not in memory:
                    memory[k] = {"value": nv, "source": "patient_reported", "status": "unverified", "updated_at": utcnow(), "conversation_id": None}
            con.execute("INSERT OR REPLACE INTO patient_facts(patient_id,key,value) VALUES(?,?,?)",
                        (row["patient_id"], "memory", json.dumps(memory, ensure_ascii=False)))
            con.execute("DELETE FROM patient_facts WHERE patient_id=? AND key='reported'", (row["patient_id"],))

    @staticmethod
    def _normalise_legacy(con):
        """Idempotent clean-up of databases written by the first prototype version.

        * Old code put a conversation into HUMAN mode as soon as a handoff was *created*. Under the current rules a conversation is
          HUMAN only while some handoff is HUMAN_ACTIVE, so release any conversation that nobody actually owns.
        * Old code treated 'return to AI' as a CLOSURE (it set resolved_at). The current code keeps such an issue open and never sets
          resolved_at on return, so RETURNED_TO_AI + resolved_at marks a legacy closure. It is labelled CLOSED_LEGACY, not RESOLVED,
          because no patient confirmation was ever collected.
        """
        con.execute("UPDATE conversations SET owner_mode='AI' WHERE owner_mode='HUMAN' AND NOT EXISTS "
                    "(SELECT 1 FROM handoffs h WHERE h.conversation_id=conversations.id AND h.status='HUMAN_ACTIVE')")
        con.execute("UPDATE handoffs SET status='CLOSED_LEGACY', due_at=NULL WHERE status='RETURNED_TO_AI' AND resolved_at IS NOT NULL")

    @staticmethod
    def _ensure_columns(con, table, columns):
        existing = {r["name"] for r in con.execute(f"PRAGMA table_info({table})").fetchall()}
        for col, decl in columns.items():
            if col not in existing:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")

    def seed_patients(self):
        if self.deployment_meta().get("patient_source"):                # this database's patients come from a dataset (ADR-021): never mix in
            return                                                      # the prototype's own sample patients
        now = self._ts()
        seeds = (DEMO_PATIENTS, PATIENT_FACTS, SEED_CONTENT, SEED_FOLLOWUPS, SEED_PRESCRIPTIONS)
        if os.environ.get("ASKNONE_SEED_DATES_TODAY") == "1":           # a pilot: the story's "today" is the day of seeding (seed.py)
            days = (scheduling.to_local(self.now()).date() - SEED_ANCHOR).days
            seeds = tuple(shift_dates(x, days) for x in seeds)
        demo_patients, patient_facts, seed_content, seed_followups, seed_rx = seeds
        with self.connect() as con:
            for p in demo_patients:
                con.execute("""INSERT OR IGNORE INTO patients
                (id,name,age,language,hospital,specialty,stage,owner,family_contact,visit_date,appointment_status,
                 insurance_status,insurance_detail,estimate_inr,running_bill_inr,bill_note,next_update,last_doctor_update,
                 journey_note,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (p["id"], p["name"], p["age"], p["language"], p["hospital"], p["specialty"], p["stage"], p["owner"],
                     p["family_contact"], p["visit_date"], p["appointment_status"], p["insurance_status"], p["insurance_detail"],
                     p["estimate_inr"], p["running_bill_inr"], p["bill_note"], p["next_update"], p["last_doctor_update"],
                     p["journey_note"], now))
            for pid, facts in patient_facts.items():
                for k, v in facts.items():
                    con.execute("INSERT OR IGNORE INTO patient_facts(patient_id,key,value) VALUES(?,?,?)",
                                (pid, k, json.dumps(v, ensure_ascii=False)))
            for c in seed_content:
                con.execute("""INSERT OR IGNORE INTO clinical_content(seed_key,patient_id,kind,body,status,source,author,reviewed_by,reviewed_at,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?)""",
                            (f"{c['patient_id']}:{c['kind']}", c["patient_id"], c["kind"], c["body"], c["status"], c["source"],
                             c["author"], c["reviewed_by"], now if c["reviewed_by"] else None, now))
            for pid, day, due, status, text in seed_followups:
                con.execute("INSERT OR IGNORE INTO followups(patient_id,day,due_date,status,reported_text,updated_at) VALUES(?,?,?,?,?,?)",
                            (pid, day, due, status, text, now))
            for i, r in enumerate(seed_rx):          # seed_key = position: reruns and upgraded databases never duplicate
                stopped = r["status"] == "STOPPED"
                con.execute("""INSERT OR IGNORE INTO prescriptions(seed_key,patient_id,medicine,instructions,prescribed_by,prescribed_by_name,
                    prescribed_at,status,stopped_at,stopped_by,source,source_ref) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (f"rx:{i}", r["patient_id"], r["medicine"], r["instructions"], r["prescribed_by"], r["prescribed_by_name"],
                             r["prescribed_at"], r["status"], r["prescribed_at"] if stopped else None, r["prescribed_by"] if stopped else None,
                             "seed_demo", r["source_ref"]))
            for pid, items in SEED_PREP.items():
                for item in PREP_ITEMS:
                    con.execute("INSERT OR IGNORE INTO prep_items(patient_id,item,status,updated_at) VALUES(?,?,?,?)",
                                (pid, item, items.get(item, "PENDING"), now))

    # ------------------------------------------------------------------ patients
    def list_patients(self):
        with self.connect(False) as con:
            rows = con.execute("SELECT * FROM patients ORDER BY id").fetchall()
            return [self._patient_dict(con, r) for r in rows]

    def get_patient(self, patient_id: str):
        with self.connect(False) as con:
            row = con.execute("SELECT * FROM patients WHERE id=?", (patient_id,)).fetchone()
            return self._patient_dict(con, row) if row else None

    def _patient_dict(self, con, row):
        d = dict(row)
        d["stage_name"] = JOURNEY_STAGES[d["stage"] - 1]
        d["stage_owner"] = self.hospital.stage_owners[d["stage"]]
        facts = {}
        for r in con.execute("SELECT key,value FROM patient_facts WHERE patient_id=?", (d["id"],)).fetchall():
            try:
                facts[r["key"]] = json.loads(r["value"])
            except (TypeError, ValueError):
                facts[r["key"]] = r["value"]
        d["reported"] = facts.pop("reported", {}) or {}
        d["facts"] = facts
        # Upcoming mock-timetable bookings are reflected in what every reader of the patient record sees (waiting replies, staff handoff
        # summaries, the identity strip) without rewriting the stored stage fields, so an admitted patient's status is never clobbered.
        booked = con.execute("""SELECT s.start_at, dr.name, dr.specialty FROM slots s JOIN doctors dr ON dr.id=s.doctor_id
                                WHERE s.patient_id=? AND s.status='booked' AND s.start_at>=? ORDER BY s.start_at""",
                             (d["id"], scheduling.to_local(self.now()).isoformat(timespec="minutes"))).fetchall()
        d["booked_appointments"] = [f"{r['name'].replace(' (demo)', '')} ({r['specialty']}), {scheduling.fmt_when({'start_at': r['start_at']})}" for r in booked]
        if booked:
            base = d.get("appointment_status") or ""
            if re.search(r"no appointment", base, re.I):
                base = ""
            d["appointment_status"] = (base + "; " if base else "") + "Booked: " + "; ".join(d["booked_appointments"])
        return d

    def update_patient(self, patient_id: str, **fields):
        bad = set(fields) - PATIENT_COLUMNS
        if bad:
            raise ValueError(f"Unknown patient field(s): {sorted(bad)}")
        if not fields:
            return
        sets = ",".join(f"{k}=?" for k in fields)
        with self.connect() as con:
            con.execute(f"UPDATE patients SET {sets}, updated_at=? WHERE id=?", (*fields.values(), self._ts(), patient_id))
            self._audit(con, patient_id, None, None, "system", "patient.record_updated", {"fields": sorted(fields)})

    def set_fact(self, patient_id: str, key: str, value):
        with self.connect() as con:
            con.execute("INSERT OR REPLACE INTO patient_facts(patient_id,key,value) VALUES(?,?,?)",
                        (patient_id, key, json.dumps(value, ensure_ascii=False)))

    # ------------------------------------------------------------------ conversations
    def create_conversation(self, patient_id: str, role: str = "patient", speaker_name: Optional[str] = None) -> str:
        cid = "CONV-" + uuid.uuid4().hex[:10].upper()
        now = self._ts()
        with self.connect() as con:
            con.execute("INSERT INTO conversations(id,patient_id,owner_mode,created_at,updated_at,context_json,role,speaker_name) VALUES(?,?,?,?,?,?,?,?)",
                        (cid, patient_id, "AI", now, now, "{}", role, speaker_name))
            self._audit(con, patient_id, cid, None, "system", "conversation.created", {"conversation_id": cid})
        return cid

    def get_conversation(self, conversation_id: str):
        with self.connect(False) as con:
            row = con.execute("SELECT * FROM conversations WHERE id=?", (conversation_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["context"] = json.loads(d.pop("context_json") or "{}")
        return d

    def get_latest_conversation(self, patient_id: str):
        with self.connect(False) as con:
            row = con.execute("SELECT id FROM conversations WHERE patient_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                              (patient_id,)).fetchone()
        return self.get_conversation(row["id"]) if row else None

    # Conversation-level context that should survive into a new conversation so the assistant keeps the thread of what the
    # patient was doing. Transient flags (awaiting_confirmation, repeat_offer, answer_fp, unknown_streak ...) are deliberately NOT carried.
    CARRY_CONTEXT_KEYS = ("topic", "specialty", "appointment_type", "date_phrase", "role_hint")

    def new_conversation_with_context(self, patient_id: str, role: str = "patient", speaker_name: Optional[str] = None) -> str:
        """Start a new (empty) conversation that remembers the topic/slots of the patient's previous one. Messages are not copied."""
        prev = self.previous_conversation(patient_id, exclude_id="")
        cid = self.create_conversation(patient_id, role, speaker_name)
        if prev:
            carry = {k: v for k, v in (prev.get("context") or {}).items() if k in self.CARRY_CONTEXT_KEYS and v}
            if carry:
                self.update_context(cid, **carry)
                self.audit(patient_id, cid, None, "system", "conversation.context_carried", {"from": prev["id"], "keys": sorted(carry)})
        return cid

    def conversation_to_open(self, patient_id: str, role: str = "patient", speaker_name: Optional[str] = None, reuse_empty: bool = True) -> str:
        """Conversation to show when a patient (re)opens the chat: a FRESH, empty one, so earlier messages are not displayed.

        Earlier conversations stay stored (staff handoff transcripts, audit, the "continue previous conversation" option and the
        "pick up where you left off" suggestions) but are only shown if the patient chooses to continue. The new conversation inherits the
        previous one's topic and slots, and persistent patient memory applies as always.
        """
        # Every session starts fresh (owner, 23 Dec 2026), except while a staff member is in the chat: then that thread is reopened,
        # or the AI would answer in a new thread while a person owns the issue (CLAUDE.md §5). Open requests stay owned and tracked;
        # their thread is reachable through "continue previous conversation".
        with self.connect(False) as con:
            row = con.execute("SELECT c.id FROM conversations c WHERE c.patient_id=? AND c.owner_mode='HUMAN' "
                              "ORDER BY c.updated_at DESC, c.rowid DESC LIMIT 1", (patient_id,)).fetchone()
        if row:
            return row["id"]
        latest = self.get_latest_conversation(patient_id)
        if reuse_empty and latest and not self.list_messages(latest["id"]):    # reuse an empty one, so reloads do not pile up empty rows
            return latest["id"]
        return self.new_conversation_with_context(patient_id, role, speaker_name)

    def previous_conversation(self, patient_id: str, exclude_id: str):
        """Most recent OTHER conversation of this patient that has at least one message (read-only)."""
        with self.connect(False) as con:
            row = con.execute("SELECT c.id FROM conversations c WHERE c.patient_id=? AND c.id<>? "
                              "AND EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id=c.id) "
                              "ORDER BY c.updated_at DESC, c.rowid DESC LIMIT 1", (patient_id, exclude_id)).fetchone()
        return self.get_conversation(row["id"]) if row else None

    def recent_intents(self, conversation_id: str, limit: int = 8) -> list:
        """Intents the assistant answered in this conversation, newest first (read-only; from the audit log)."""
        with self.connect(False) as con:
            rows = con.execute("SELECT details FROM audit_events WHERE conversation_id=? AND event_type='assistant.responded' "
                               "ORDER BY id DESC LIMIT ?", (conversation_id, limit)).fetchall()
        out = []
        for r in rows:
            try:
                out.append(json.loads(r["details"]).get("intent"))
            except (ValueError, AttributeError):
                pass
        return [i for i in out if i]

    def get_context(self, conversation_id: str) -> dict:
        """Conversation context, with persistent patient memory as defaults (conversation values win)."""
        conv = self.get_conversation(conversation_id)
        if not conv:
            return {}
        with self.connect(False) as con:
            ctx = self.memory_to_context(self._memory(con, conv["patient_id"]))
        ctx.update(conv["context"])
        return ctx

    def update_context(self, conversation_id: str, **updates):
        """Update CONVERSATION context only (topic, requested speciality ...). Patient-level facts go through remember()."""
        with self.connect() as con:
            row = con.execute("SELECT context_json FROM conversations WHERE id=?", (conversation_id,)).fetchone()
            if not row:
                raise KeyError("Unknown conversation")
            ctx = json.loads(row["context_json"] or "{}")
            for k, v in updates.items():
                if k in PROFILE_KEYS:
                    continue            # persistent patient memory is never stored per conversation
                if v is None:
                    ctx.pop(k, None)
                else:
                    ctx[k] = v
            con.execute("UPDATE conversations SET context_json=?, updated_at=? WHERE id=?",
                        (json.dumps(ctx, ensure_ascii=False), self._ts(), conversation_id))

    # ------------------------------------------------------------------ persistent patient memory
    def get_memory(self, patient_id: str) -> dict:
        """{key: {value, source, status, updated_at, conversation_id}} for this patient only."""
        with self.connect(False) as con:
            return self._memory(con, patient_id)

    @staticmethod
    def _memory(con, patient_id):
        row = con.execute("SELECT value FROM patient_facts WHERE patient_id=? AND key='memory'", (patient_id,)).fetchone()
        try:
            data = json.loads(row["value"]) if row and row["value"] else {}
        except ValueError:
            data = {}
        return data if isinstance(data, dict) else {}

    def remember(self, patient_id: str, key: str, value, source: str = "patient_reported", conversation_id: Optional[str] = None,
                 actor: str = "patient", only_if_absent: bool = False, now: Optional[datetime] = None) -> str:
        """Validate and store one administrative fact. Returns recorded | updated | unchanged | blocked | invalid.

        * the value must pass memory.validate_fact (no clinical content, no free text beyond short names)
        * a lower-trust source never overwrites a higher-trust one (patient < staff < hospital record); LLM candidates never overwrite anything
        """
        if source not in mem.SOURCE_RANK:
            raise ValueError("Unknown memory source")
        norm = mem.validate_fact(key, value)
        if norm is None:
            return "invalid"
        now_s = _iso(now or self.now())
        with self.connect() as con:
            if not con.execute("SELECT 1 FROM patients WHERE id=?", (patient_id,)).fetchone():
                raise KeyError(patient_id)
            memory = self._memory(con, patient_id)
            old = memory.get(key)
            if old is not None and (only_if_absent or source == "patient_reported_llm"):
                return "unchanged"
            if old is not None and mem.SOURCE_RANK[source] < mem.SOURCE_RANK.get(old.get("source"), 1):
                self._audit(con, patient_id, conversation_id, None, actor, "memory.conflict_blocked",
                            {"key": key, "kept_source": old.get("source"), "attempted_source": source}, now)
                return "blocked"
            if key == "documents":
                norm = mem.merge_documents(old["value"] if old else None, norm)
            if old is not None and old.get("value") == norm and old.get("source") == source:
                return "unchanged"
            memory[key] = {"value": norm, "source": source, "status": mem.STATUS_FOR[source], "updated_at": now_s,
                           "conversation_id": conversation_id}
            con.execute("INSERT OR REPLACE INTO patient_facts(patient_id,key,value) VALUES(?,?,?)",
                        (patient_id, "memory", json.dumps(memory, ensure_ascii=False)))
            self._audit(con, patient_id, conversation_id, None, actor, "memory.recorded" if old is None else "memory.updated",
                        {"key": key, "from": (old or {}).get("value"), "to": norm, "source": source}, now)
            return "recorded" if old is None else "updated"

    def correct_memory(self, patient_id: str, key: str, value, by: str) -> str:
        """Authorised staff correction (source staff_entered; outranks anything the patient reported)."""
        if not (by or "").strip():
            raise ValueError("Staff name required")
        return self.remember(patient_id, key, value, source="staff_entered", actor=by.strip())

    def forget_memory(self, patient_id: str, key: str, by: str) -> bool:
        with self.connect() as con:
            memory = self._memory(con, patient_id)
            if key not in memory:
                return False
            old = memory.pop(key)
            con.execute("INSERT OR REPLACE INTO patient_facts(patient_id,key,value) VALUES(?,?,?)",
                        (patient_id, "memory", json.dumps(memory, ensure_ascii=False)))
            self._audit(con, patient_id, None, None, by, "memory.removed", {"key": key, "was": old.get("value")})
            return True

    @staticmethod
    def memory_to_context(memory: dict) -> dict:
        """Flat view used by the agent's handlers (kept compatible with the older context key names)."""
        flat = {}
        for k, f in memory.items():
            v = f.get("value")
            if k == "documents":
                flat["documents"] = [d for d, st in v.items() if st in ("provided", "verified")]
                flat["documents_pending"] = [d for d, st in v.items() if st == "pending"]
            elif k == "preferred_language":
                if f.get("source") != "patient_reported_llm":      # a model-inferred preference must never override the language the person is writing in
                    flat["language_pref"] = v
            else:
                flat[k] = v
        return flat

    def set_speaker(self, conversation_id: str, role: str, speaker_name: Optional[str]):
        if role not in {"patient", "family"}:
            raise ValueError("role must be 'patient' or 'family'")
        with self.connect() as con:
            con.execute("UPDATE conversations SET role=?, speaker_name=?, updated_at=? WHERE id=?",
                        (role, (speaker_name or "").strip() or None, self._ts(), conversation_id))

    # ------------------------------------------------------------------ messages
    def append_message(self, conversation_id: str, sender: str, body: str, role: Optional[str] = None, only_first: bool = False) -> bool:
        """Append a message. An 'assistant' (AI) message is refused while a human owns the conversation. only_first: refused when the chat already has one."""
        if sender not in {"patient", "assistant", "human", "system"}:
            raise ValueError("Invalid sender")
        with self.connect() as con:
            if only_first and con.execute("SELECT 1 FROM messages WHERE conversation_id=? LIMIT 1", (conversation_id,)).fetchone():
                return False
            return self._append(con, conversation_id, sender, body, role)

    def _append(self, con, conversation_id, sender, body, role=None) -> bool:
        conv = con.execute("SELECT owner_mode, patient_id FROM conversations WHERE id=?", (conversation_id,)).fetchone()
        if not conv:
            raise KeyError("Unknown conversation")
        if sender == "assistant" and conv["owner_mode"] == "HUMAN":
            self._audit(con, conv["patient_id"], conversation_id, None, "system", "assistant.blocked_human_active", {})
            return False
        now = self._ts()
        con.execute("INSERT INTO messages(conversation_id,sender,body,created_at,sender_role) VALUES(?,?,?,?,?)",
                    (conversation_id, sender, body, now, role))
        con.execute("UPDATE conversations SET updated_at=? WHERE id=?", (now, conversation_id))
        return True

    def list_messages(self, conversation_id: str):
        with self.connect(False) as con:
            return self._messages(con, conversation_id)

    @staticmethod
    def _messages(con, conversation_id):
        rows = con.execute("SELECT * FROM messages WHERE conversation_id=? ORDER BY id", (conversation_id,)).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ handoffs
    def create_handoff(self, patient: dict, conversation_id: str, handoff_type: str, priority: str,
                       assigned_to: str, summary: str, latest_request: str, *, reason: str = "", next_step: str = "",
                       sla_minutes: Optional[int] = None, context: Optional[dict] = None, records: Optional[dict] = None,
                       now: Optional[datetime] = None):
        """Create a handoff. Does NOT change conversation ownership. Returns (handoff, created)."""
        with self.connect() as con:
            conv = con.execute("SELECT patient_id FROM conversations WHERE id=?", (conversation_id,)).fetchone()
            if not conv or conv["patient_id"] != patient["id"]:
                raise PermissionError("Conversation does not belong to this patient")
            placeholders = ",".join("?" for _ in OPEN_STATUSES)
            existing = con.execute(f"""SELECT * FROM handoffs WHERE conversation_id=? AND handoff_type=?
                AND status IN ({placeholders}) ORDER BY created_at DESC, rowid DESC LIMIT 1""",
                                   (conversation_id, handoff_type, *OPEN_STATUSES)).fetchone()
            if existing:
                self._audit(con, patient["id"], conversation_id, existing["id"], "system", "handoff.duplicate_suppressed",
                            {"type": handoff_type}, now)
                return self._handoff_dict(con, existing), False
            hid = "HN-" + uuid.uuid4().hex[:8].upper()
            now_s = _iso(now or self.now())
            sla = sla_minutes if sla_minutes is not None else self.hospital.profile(handoff_type)[2]
            at = now or self.now()
            due = _iso(at + timedelta(minutes=sla)) if sla else None
            a = roster.assign(con, self.hospital, assigned_to, at)
            person = a.person
            if a.basis == "nobody_on_duty" and priority == "URGENT":
                due = _iso(at)              # nobody on duty for an urgent request: due now, so the escalation chain is reached at once
            transcript = self._messages(con, conversation_id)
            con.execute("""INSERT INTO handoffs
                (id,patient_id,conversation_id,handoff_type,priority,status,assigned_to,summary,transcript_json,latest_request,
                 created_at,updated_at,stage,reason,next_step,due_at,due_kind,escalation_level,assigned_person,context_json,
                 records_json,original_assigned_to,assigned_staff_id,assignment_basis,tried_staff_json)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (hid, patient["id"], conversation_id, handoff_type, priority, "PENDING", assigned_to, summary,
                         json.dumps(transcript, ensure_ascii=False), latest_request, now_s, now_s, patient["stage"], reason,
                         next_step, due, "ACCEPT", 0, person, json.dumps(context or {}, ensure_ascii=False),
                         json.dumps(records or {}, ensure_ascii=False), assigned_to, a.staff_id, a.basis,
                         json.dumps([a.staff_id] if a.staff_id else [])))
            self._audit(con, patient["id"], conversation_id, hid, "AI assistant", "handoff.created",
                        {"type": handoff_type, "priority": priority, "assigned_to": assigned_to, "accountable_person": person,
                         "due_at": due, "reason": reason, "hospital_id": self.hospital.hospital_id,
                         "assignment_basis": a.basis, "assigned_staff_id": a.staff_id,
                         "config_version": self.hospital.config_version, "config_fingerprint": self.hospital.fingerprint[:16]}, now)
            if a.basis == "nobody_on_duty":
                self._audit(con, patient["id"], conversation_id, hid, "system", "handoff.unstaffed",
                            {"team": assigned_to, "priority": priority, "due_at": due}, now)
            return self._handoff_dict(con, con.execute("SELECT * FROM handoffs WHERE id=?", (hid,)).fetchone()), True

    def refresh_handoff(self, handoff_id: str, summary: Optional[str] = None):
        """Re-snapshot the transcript (and optionally summary) of an OPEN handoff so staff always see the full thread."""
        with self.connect() as con:
            row = con.execute("SELECT conversation_id,status FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
            if not row or row["status"] not in OPEN_STATUSES:
                return
            transcript = json.dumps(self._messages(con, row["conversation_id"]), ensure_ascii=False)
            if summary is None:
                con.execute("UPDATE handoffs SET transcript_json=?, updated_at=? WHERE id=?", (transcript, self._ts(), handoff_id))
            else:
                con.execute("UPDATE handoffs SET transcript_json=?, summary=?, updated_at=? WHERE id=?",
                            (transcript, summary, self._ts(), handoff_id))

    def update_handoff_transcript(self, handoff_id: str, transcript):
        with self.connect() as con:
            con.execute("UPDATE handoffs SET transcript_json=?, updated_at=? WHERE id=?",
                        (json.dumps(transcript, ensure_ascii=False), self._ts(), handoff_id))

    def _handoff_dict(self, con, row):
        d = dict(row)
        d["transcript"] = json.loads(d.pop("transcript_json") or "[]")
        d["context"] = json.loads(d.pop("context_json") or "{}")
        d["records"] = json.loads(d.pop("records_json") or "{}")
        p = con.execute("SELECT * FROM patients WHERE id=?", (d["patient_id"],)).fetchone()
        d["patient"] = self._patient_dict(con, p) if p else None
        return d

    def list_handoffs(self, statuses=None, patient_id: Optional[str] = None):
        q, args = "SELECT * FROM handoffs", []
        where = []
        if statuses:
            where.append("status IN (%s)" % ",".join("?" for _ in statuses))
            args += list(statuses)
        if patient_id:
            where.append("patient_id=?")
            args.append(patient_id)
        if where:
            q += " WHERE " + " AND ".join(where)
        q += " ORDER BY CASE priority WHEN 'URGENT' THEN 0 WHEN 'HIGH' THEN 1 ELSE 2 END, created_at DESC, rowid DESC"
        with self.connect(False) as con:
            return [self._handoff_dict(con, r) for r in con.execute(q, args).fetchall()]

    def get_active_handoff_for_conversation(self, conversation_id: str):
        with self.connect(False) as con:
            row = con.execute("""SELECT * FROM handoffs WHERE conversation_id=? AND status IN ('PENDING','HUMAN_ACTIVE')
                ORDER BY created_at DESC, rowid DESC LIMIT 1""", (conversation_id,)).fetchone()
            return self._handoff_dict(con, row) if row else None

    def open_handoffs_for_conversation(self, conversation_id: str):
        ph = ",".join("?" for _ in OPEN_STATUSES)
        with self.connect(False) as con:
            rows = con.execute(f"SELECT * FROM handoffs WHERE conversation_id=? AND status IN ({ph}) ORDER BY created_at, rowid",
                               (conversation_id, *OPEN_STATUSES)).fetchall()
            return [self._handoff_dict(con, r) for r in rows]

    def get_handoff(self, handoff_id: str):
        with self.connect(False) as con:
            row = con.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
            return self._handoff_dict(con, row) if row else None

    def _restore_ai_if_free(self, con, conversation_id, now_s):
        busy = con.execute("SELECT 1 FROM handoffs WHERE conversation_id=? AND status='HUMAN_ACTIVE' LIMIT 1", (conversation_id,)).fetchone()
        if not busy:
            con.execute("UPDATE conversations SET owner_mode='AI', updated_at=? WHERE id=?", (now_s, conversation_id))
        return not busy

    def _ctx_lang(self, con, conversation_id):
        row = con.execute("SELECT context_json FROM conversations WHERE id=?", (conversation_id,)).fetchone()
        ctx = json.loads(row["context_json"] or "{}") if row else {}
        return ctx.get("language", "English")

    def _owner_label(self, row):
        person = row["accepted_by"] or row["assigned_person"]
        return f"{row['assigned_to']} ({person})" if person and person != row["assigned_to"] else row["assigned_to"]

    def accept_handoff(self, handoff_id: str, reviewer: str, now: Optional[datetime] = None, *, reviewer_id: Optional[str] = None) -> bool:
        """Atomic accept. `reviewer_id` is the authenticated staff id (StaffScope); it makes ownership checks id-based."""
        reviewer = (reviewer or "").strip()
        if not reviewer:
            self.last_error = "A reviewer name is required."
            return False
        now_s = _iso(now or self.now())
        with self.connect() as con:
            row = con.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
            if not row:
                self.last_error = "Unknown handoff."
                return False
            res_sla = self.hospital.profile(row["handoff_type"])[3]
            due = _iso((now or self.now()) + timedelta(minutes=res_sla)) if res_sla else None
            cur = con.execute("""UPDATE handoffs SET status='HUMAN_ACTIVE', accepted_by=?, accepted_by_id=?, accepted_at=?, due_at=?,
                due_kind='RESOLVE', updated_at=? WHERE id=? AND status IN ('PENDING','RETURNED_TO_AI')""",
                              (reviewer, reviewer_id, now_s, due, now_s, handoff_id))
            if cur.rowcount != 1:
                self.last_error = f"Handoff is {row['status']}; only PENDING (or RETURNED_TO_AI) handoffs can be accepted."
                return False
            con.execute("UPDATE conversations SET owner_mode='HUMAN', updated_at=? WHERE id=?", (now_s, row["conversation_id"]))
            self._audit(con, row["patient_id"], row["conversation_id"], handoff_id, reviewer,
                        "handoff.accepted" if row["status"] == "PENDING" else "handoff.retaken",
                        {"previous_status": row["status"], "resolve_due_at": due}, now)
            lang = self._ctx_lang(con, row["conversation_id"])
            self._append(con, row["conversation_id"], "system",
                         say(lang, "joined", name=reviewer, team=team_name(lang, row["assigned_to"]), ref=handoff_id))
            self._snapshot(con, handoff_id, row["conversation_id"])
            return True

    def _snapshot(self, con, handoff_id, conversation_id):
        con.execute("UPDATE handoffs SET transcript_json=?, updated_at=? WHERE id=?",
                    (json.dumps(self._messages(con, conversation_id), ensure_ascii=False), self._ts(), handoff_id))

    @staticmethod
    def _not_owner(row, reviewer, reviewer_id) -> bool:
        """Ownership: by staff id when the caller is authenticated (or the handoff was accepted by one), else by name (legacy)."""
        if reviewer_id is not None or row["accepted_by_id"] is not None:
            return row["accepted_by_id"] != reviewer_id
        return row["accepted_by"] != reviewer

    def human_reply(self, handoff_id: str, reviewer: str, body: str, now: Optional[datetime] = None, *,
                    reviewer_id: Optional[str] = None) -> bool:
        body = (body or "").strip()
        if not body:
            self.last_error = "Reply is empty."
            return False
        with self.connect() as con:
            row = con.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
            if not row or row["status"] != "HUMAN_ACTIVE":
                self.last_error = "Handoff is not HUMAN_ACTIVE; accept it first."
                return False
            if self._not_owner(row, reviewer, reviewer_id):
                self.last_error = f"This handoff is owned by {row['accepted_by']}; reassign it before replying."
                return False
            last = con.execute("SELECT sender, body FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT 1",
                               (row["conversation_id"],)).fetchone()
            if last and last["sender"] == "human" and last["body"] == body:
                self.last_error = "Duplicate reply ignored."
                return False
            self._append(con, row["conversation_id"], "human", body)
            now_s = _iso(now or self.now())
            con.execute("UPDATE handoffs SET first_response_at=COALESCE(first_response_at, ?), updated_at=? WHERE id=?",
                        (now_s, now_s, handoff_id))
            self._audit(con, row["patient_id"], row["conversation_id"], handoff_id, reviewer, "human.replied", {"message": body}, now)
            self._snapshot(con, handoff_id, row["conversation_id"])
            return True

    def return_to_ai(self, handoff_id: str, reviewer: str, note: str = "", now: Optional[datetime] = None, *,
                     reviewer_id: Optional[str] = None) -> bool:
        """Staff explicitly hands the conversation back to the AI. The issue stays OPEN (RETURNED_TO_AI) and owned."""
        now_s = _iso(now or self.now())
        with self.connect() as con:
            row = con.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
            if not row or row["status"] != "HUMAN_ACTIVE" or self._not_owner(row, reviewer, reviewer_id):
                self.last_error = "Only the owning staff member can return an active handoff to the AI."
                return False
            cur = con.execute("UPDATE handoffs SET status='RETURNED_TO_AI', reviewer_note=?, updated_at=? WHERE id=? AND status='HUMAN_ACTIVE'",
                              (note, now_s, handoff_id))
            if cur.rowcount != 1:
                return False
            self._restore_ai_if_free(con, row["conversation_id"], now_s)
            lang = self._ctx_lang(con, row["conversation_id"])
            self._append(con, row["conversation_id"], "system", say(lang, "returned", name=reviewer, ref=handoff_id))
            self._audit(con, row["patient_id"], row["conversation_id"], handoff_id, reviewer, "handoff.returned_to_ai",
                        {"note": note, "issue_still_open": True}, now)
            self._snapshot(con, handoff_id, row["conversation_id"])
            return True

    def resolve_handoff(self, handoff_id: str, reviewer: str, note: str = "", now: Optional[datetime] = None, *,
                        reviewer_id: Optional[str] = None) -> bool:
        now_s = _iso(now or self.now())
        with self.connect() as con:
            row = con.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
            if not row or row["status"] not in ("HUMAN_ACTIVE", "RETURNED_TO_AI") or self._not_owner(row, reviewer, reviewer_id):
                self.last_error = "Only the owning staff member can resolve an accepted handoff."
                return False
            cur = con.execute("""UPDATE handoffs SET status='RESOLVED', reviewer_note=?, resolved_at=?, resolved_by=?, due_at=NULL,
                updated_at=? WHERE id=? AND status IN ('HUMAN_ACTIVE','RETURNED_TO_AI')""", (note, now_s, reviewer, now_s, handoff_id))
            if cur.rowcount != 1:
                return False
            self._restore_ai_if_free(con, row["conversation_id"], now_s)
            lang = self._ctx_lang(con, row["conversation_id"])
            self._append(con, row["conversation_id"], "system",
                         say(lang, "resolved", name=reviewer, ref=handoff_id,
                             note=((" टिप्पणी: " if lang == "Hindi" else " Note: ") + note) if note else ""))
            ctxrow = con.execute("SELECT context_json FROM conversations WHERE id=?", (row["conversation_id"],)).fetchone()
            ctx = json.loads(ctxrow["context_json"] or "{}")
            ctx["awaiting_confirmation"] = handoff_id
            con.execute("UPDATE conversations SET context_json=? WHERE id=?", (json.dumps(ctx, ensure_ascii=False), row["conversation_id"]))
            self._audit(con, row["patient_id"], row["conversation_id"], handoff_id, reviewer, "handoff.resolved",
                        {"note": note, "awaiting_patient_confirmation": True}, now)
            self._snapshot(con, handoff_id, row["conversation_id"])
            return True

    def close_handoff(self, handoff_id: str, reviewer: str, outcome: str, note: str = "") -> bool:
        if outcome not in {"RESOLVED", "RETURNED_TO_AI"}:
            raise ValueError("Invalid handoff outcome")
        if outcome == "RESOLVED":
            return self.resolve_handoff(handoff_id, reviewer, note)
        return self.return_to_ai(handoff_id, reviewer, note)

    def confirm_resolution(self, handoff_id: str, now: Optional[datetime] = None) -> bool:
        """Patient/family confirmed the issue is resolved: the loop is closed and logged."""
        now_s = _iso(now or self.now())
        with self.connect() as con:
            row = con.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
            if not row or row["status"] != "RESOLVED" or row["confirmed_at"]:
                return False
            con.execute("UPDATE handoffs SET confirmed_at=?, updated_at=? WHERE id=?", (now_s, now_s, handoff_id))
            self._clear_awaiting(con, row["conversation_id"], handoff_id)
            self._audit(con, row["patient_id"], row["conversation_id"], handoff_id, "patient", "handoff.confirmed_by_patient", {}, now)
            return True

    def reopen_handoff(self, handoff_id: str, by: str = "patient", reason: str = "", now: Optional[datetime] = None) -> bool:
        now_s = _iso(now or self.now())
        with self.connect() as con:
            row = con.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
            if not row or row["status"] != "RESOLVED":
                return False
            sla = self.hospital.profile(row["handoff_type"])[2] or 60
            due = _iso((now or self.now()) + timedelta(minutes=sla))
            con.execute("""UPDATE handoffs SET status='PENDING', accepted_by=NULL, accepted_by_id=NULL, resolved_at=NULL, resolved_by=NULL, confirmed_at=NULL,
                priority='HIGH', due_at=?, due_kind='ACCEPT', reopened_count=COALESCE(reopened_count,0)+1, updated_at=? WHERE id=?""",
                        (due, now_s, handoff_id))
            self._clear_awaiting(con, row["conversation_id"], handoff_id)
            lang = self._ctx_lang(con, row["conversation_id"])
            self._append(con, row["conversation_id"], "system", say(lang, "reopened", ref=handoff_id, team=team_name(lang, row["assigned_to"])))
            self._audit(con, row["patient_id"], row["conversation_id"], handoff_id, by, "handoff.reopened", {"reason": reason}, now)
            self._snapshot(con, handoff_id, row["conversation_id"])
            return True

    def _clear_awaiting(self, con, conversation_id, handoff_id):
        r = con.execute("SELECT context_json FROM conversations WHERE id=?", (conversation_id,)).fetchone()
        ctx = json.loads(r["context_json"] or "{}")
        if ctx.get("awaiting_confirmation") == handoff_id:
            ctx.pop("awaiting_confirmation")
            con.execute("UPDATE conversations SET context_json=? WHERE id=?", (json.dumps(ctx, ensure_ascii=False), conversation_id))

    def reassign_handoff(self, handoff_id: str, new_assignee: str, by: str, note: str = "", now: Optional[datetime] = None) -> bool:
        new_assignee = (new_assignee or "").strip()
        if not new_assignee:
            self.last_error = "New assignee is required."
            return False
        if new_assignee not in self.hospital.teams:       # an undefined team has no contact, no roster and no one accountable
            self.last_error = f"{new_assignee!r} is not a team of {self.hospital.hospital_id}."
            return False
        now_s = _iso(now or self.now())
        with self.connect() as con:
            row = con.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
            if not row or row["status"] not in OPEN_STATUSES:
                self.last_error = "Only open handoffs can be reassigned."
                return False
            sla = self.hospital.profile(row["handoff_type"])[2]
            due = _iso((now or self.now()) + timedelta(minutes=sla)) if sla else None
            a = roster.assign(con, self.hospital, new_assignee, now or self.now())
            con.execute("""UPDATE handoffs SET assigned_to=?, assigned_person=?, assigned_staff_id=?, assignment_basis=?, tried_staff_json=?,
                status='PENDING', accepted_by=NULL, accepted_by_id=NULL, due_at=?, due_kind='ACCEPT', updated_at=? WHERE id=?""",
                        (new_assignee, a.person, a.staff_id, a.basis, json.dumps([a.staff_id] if a.staff_id else []), due, now_s, handoff_id))
            self._restore_ai_if_free(con, row["conversation_id"], now_s)
            lang = self._ctx_lang(con, row["conversation_id"])
            self._append(con, row["conversation_id"], "system", say(lang, "reassigned", ref=handoff_id, team=team_name(lang, new_assignee)))
            self._audit(con, row["patient_id"], row["conversation_id"], handoff_id, by, "handoff.reassigned",
                        {"from": row["assigned_to"], "from_owner": row["accepted_by"], "to": new_assignee, "note": note}, now)
            self._snapshot(con, handoff_id, row["conversation_id"])
            return True

    def escalate_overdue(self, now: Optional[datetime] = None):
        """Escalate every open handoff whose due time has passed to the next person in the chain. Returns handoff ids."""
        now_s = _iso(now or self.now())
        ph = ",".join("?" for _ in OPEN_STATUSES)
        done = []
        with self.connect() as con:
            rows = con.execute(f"SELECT * FROM handoffs WHERE status IN ({ph}) AND due_at IS NOT NULL AND due_at < ?",
                               (*OPEN_STATUSES, now_s)).fetchall()
            for row in rows:
                level = row["escalation_level"] or 0
                due = _iso((now or self.now()) + timedelta(minutes=self.hospital.escalated_sla_minutes))
                self._audit(con, row["patient_id"], row["conversation_id"], row["id"], "system", "handoff.sla_breached",
                            {"due_at": row["due_at"], "due_kind": row["due_kind"], "status": row["status"],
                             "owner": row["accepted_by"] or row["assigned_to"]}, now)
                at = now or self.now()
                tried = json.loads(row["tried_staff_json"] or "[]")
                if row["status"] == "PENDING" and row["assignment_basis"] == "roster" and row["priority"] != "URGENT":
                    # A missed accept goes to the next on-duty member of the SAME team first (backup), then up the chain.
                    # URGENT skips the backup and goes straight up the chain (the pre-roster behaviour): a backup would get the
                    # escalated SLA window, which may exceed the safety floor's accept limit. Hospital to confirm (ADR-012).
                    nxt = roster.assign(con, self.hospital, row["assigned_to"], at, exclude=tried)
                    if nxt.basis == "roster":
                        con.execute("""UPDATE handoffs SET assigned_person=?, assigned_staff_id=?, tried_staff_json=?, sla_breached=1,
                            due_at=?, updated_at=? WHERE id=?""", (nxt.person, nxt.staff_id, json.dumps(tried + [nxt.staff_id]), due,
                                                                    now_s, row["id"]))
                        self._audit(con, row["patient_id"], row["conversation_id"], row["id"], "system", "handoff.reassigned_within_team",
                                    {"team": row["assigned_to"], "from_staff_id": row["assigned_staff_id"], "to_staff_id": nxt.staff_id}, now)
                        done.append(row["id"])
                        continue
                chain = self.hospital.escalation_chain
                if level < len(chain):
                    target = chain[level]
                    a = roster.assign(con, self.hospital, target, at)
                    con.execute("""UPDATE handoffs SET assigned_to=?, assigned_person=?, assigned_staff_id=?, assignment_basis=?,
                        tried_staff_json=?, escalation_level=?, sla_breached=1, due_at=?,
                        priority=CASE WHEN priority='NORMAL' THEN 'HIGH' ELSE priority END, updated_at=? WHERE id=?""",
                                (target, a.person, a.staff_id, a.basis, json.dumps([a.staff_id] if a.staff_id else []), level + 1, due,
                                 now_s, row["id"]))
                    lang = self._ctx_lang(con, row["conversation_id"])
                    self._append(con, row["conversation_id"], "system", say(lang, "escalated", ref=row["id"], team=team_name(lang, target)))
                    self._audit(con, row["patient_id"], row["conversation_id"], row["id"], "system", "handoff.escalated",
                                {"from": row["assigned_to"], "to": target, "level": level + 1, "assignment_basis": a.basis,
                                 "assigned_staff_id": a.staff_id}, now)
                    self._snapshot(con, row["id"], row["conversation_id"])
                else:
                    con.execute("UPDATE handoffs SET sla_breached=1, due_at=?, updated_at=? WHERE id=?", (due, now_s, row["id"]))
                done.append(row["id"])
        return done

    # ------------------------------------------------------------------ audit
    def _audit(self, con, patient_id, conversation_id, handoff_id, actor, event_type, details, now=None):
        con.execute("INSERT INTO audit_events(patient_id,conversation_id,handoff_id,actor,event_type,details,created_at) VALUES(?,?,?,?,?,?,?)",
                    (patient_id, conversation_id, handoff_id, actor, event_type,
                     json.dumps(details, ensure_ascii=False) if not isinstance(details, str) else details, _iso(now or self.now())))
        # Structured operational event: ids, event type and a few allow-listed scalars only, never the details text (ADR-013).
        d = details if isinstance(details, dict) else {}
        observability.event(event_type, hospital_id=self.hospital.hospital_id, handoff_id=handoff_id,
                            **{k: d[k] for k in ("team", "priority", "level", "assignment_basis", "status") if k in d})

    def audit(self, patient_id, conversation_id, handoff_id, actor, event_type, details):
        with self.connect() as con:
            self._audit(con, patient_id, conversation_id, handoff_id, actor, event_type, details)

    def conversation_audit(self, conversation_id: str) -> list:
        """Audit events of one conversation, oldest first (read-only; feeds the Service Journey panel)."""
        with self.connect(False) as con:
            return [dict(r) for r in con.execute("SELECT * FROM audit_events WHERE conversation_id=? ORDER BY id ASC", (conversation_id,)).fetchall()]

    def list_audit(self, limit=100, handoff_id: Optional[str] = None, patient_id: Optional[str] = None):
        q, args, where = "SELECT * FROM audit_events", [], []
        if handoff_id:
            where.append("handoff_id=?"); args.append(handoff_id)
        if patient_id:
            where.append("patient_id=?"); args.append(patient_id)
        if where:
            q += " WHERE " + " AND ".join(where)
        q += " ORDER BY id DESC LIMIT ?"
        with self.connect(False) as con:
            return [dict(r) for r in con.execute(q, (*args, limit)).fetchall()]

    # ------------------------------------------------------------------ clinical content (doctor-approved only)
    def add_content(self, patient_id: str, kind: str, body: str, status: str = "DRAFT", source: str = "ai_draft",
                    author: str = "AskNone draft") -> int:
        if status not in {"DRAFT", "APPROVED"}:
            raise ValueError("status must be DRAFT or APPROVED")
        with self.connect() as con:
            cur = con.execute("""INSERT INTO clinical_content(patient_id,kind,body,status,source,author,created_at)
                VALUES(?,?,?,?,?,?,?)""", (patient_id, kind, body, status, source, author, self._ts()))
            self._audit(con, patient_id, None, None, author, "content.created", {"kind": kind, "status": status, "id": cur.lastrowid})
            return cur.lastrowid

    def upsert_draft(self, patient_id: str, kind: str, body: str, author: str = "AskNone draft") -> int:
        """Create the AI draft for (patient, kind), or refresh the existing DRAFT. Approved/rejected rows are never touched."""
        with self.connect() as con:
            row = con.execute("SELECT id FROM clinical_content WHERE patient_id=? AND kind=? AND status='DRAFT' AND source='ai_draft' ORDER BY id DESC LIMIT 1",
                              (patient_id, kind)).fetchone()
            if row:
                con.execute("UPDATE clinical_content SET body=? WHERE id=?", (body, row["id"]))
                return row["id"]
            cur = con.execute("INSERT INTO clinical_content(patient_id,kind,body,status,source,author,created_at) VALUES(?,?,?,?,?,?,?)",
                              (patient_id, kind, body, "DRAFT", "ai_draft", author, self._ts()))
            self._audit(con, patient_id, None, None, author, "content.created", {"kind": kind, "status": "DRAFT", "id": cur.lastrowid})
            return cur.lastrowid

    def list_content(self, patient_id: Optional[str] = None, kind: Optional[str] = None, status: Optional[str] = None):
        q, args, where = "SELECT * FROM clinical_content", [], []
        for col, val in (("patient_id", patient_id), ("kind", kind), ("status", status)):
            if val:
                where.append(f"{col}=?"); args.append(val)
        if where:
            q += " WHERE " + " AND ".join(where)
        with self.connect(False) as con:
            return [dict(r) for r in con.execute(q + " ORDER BY id DESC", args).fetchall()]

    def get_approved_content(self, patient_id: str, kind: str):
        rows = self.list_content(patient_id, kind, "APPROVED")
        return rows[0] if rows else None

    def review_content(self, content_id: int, reviewer: str, action: str, edited_body: Optional[str] = None) -> bool:
        """Doctor review of a draft. Approving content never changes who owns the conversation."""
        if action not in {"approve", "edit", "reject"}:
            raise ValueError("action must be approve, edit or reject")
        if not (reviewer or "").strip():
            self.last_error = "Reviewer required."
            return False
        if action == "edit" and not (edited_body or "").strip():
            self.last_error = "Edited text required."
            return False
        status = "REJECTED" if action == "reject" else "APPROVED"
        now = self._ts()
        with self.connect() as con:
            row = con.execute("SELECT * FROM clinical_content WHERE id=?", (content_id,)).fetchone()
            if not row:
                self.last_error = "Unknown content."
                return False
            cur = con.execute("""UPDATE clinical_content SET status=?, reviewed_by=?, reviewed_at=?, body=COALESCE(?,body)
                WHERE id=? AND status='DRAFT'""", (status, reviewer, now, edited_body.strip() if action == "edit" else None, content_id))
            if cur.rowcount != 1:
                self.last_error = f"Content is already {row['status']}."
                return False
            self._audit(con, row["patient_id"], None, None, reviewer, {"approve": "content.approved", "edit": "content.edited", "reject": "content.rejected"}[action],
                        {"kind": row["kind"], "id": content_id})
            return True

    # ------------------------------------------------------------------ prescriptions (doctor-recorded; the chat only reads them back)
    RX_MEDICINE_MAX, RX_INSTRUCTIONS_MAX = 120, 500

    def add_prescription(self, patient_id: str, medicine: str, instructions: str, by_id: str, by_name: str,
                         source: str = "staff_console", source_ref: Optional[str] = None) -> int:
        """Record a doctor's prescription exactly as typed. Callers are StaffScope.prescribe (doctor only) and tests."""
        medicine, instructions = " ".join((medicine or "").split()), (instructions or "").strip()
        if not medicine or not instructions or not (by_id or "").strip() or not (by_name or "").strip():
            raise ValueError("Medicine, instructions and the prescribing doctor are required.")
        if len(medicine) > self.RX_MEDICINE_MAX or len(instructions) > self.RX_INSTRUCTIONS_MAX:
            raise ValueError(f"Medicine is limited to {self.RX_MEDICINE_MAX} characters and instructions to {self.RX_INSTRUCTIONS_MAX}.")
        with self.connect() as con:
            if not con.execute("SELECT 1 FROM patients WHERE id=?", (patient_id,)).fetchone():
                raise ValueError("Unknown patient.")
            cur = con.execute("""INSERT INTO prescriptions(patient_id,medicine,instructions,prescribed_by,prescribed_by_name,prescribed_at,
                status,source,source_ref) VALUES(?,?,?,?,?,?,'ACTIVE',?,?)""",
                              (patient_id, medicine, instructions, by_id, by_name, self._ts(), source, source_ref))
            self._audit(con, patient_id, None, None, by_name, "prescription.recorded", {"id": cur.lastrowid, "prescribed_by": by_id})
            return cur.lastrowid

    def get_prescription(self, rx_id: int):
        with self.connect(False) as con:
            row = con.execute("SELECT * FROM prescriptions WHERE id=?", (rx_id,)).fetchone()
        return dict(row) if row else None

    def stop_prescription(self, rx_id: int, by_id: str) -> bool:
        """Mark an ACTIVE prescription stopped (atomic: only the first stop wins). Rows are never deleted."""
        with self.connect() as con:
            row = con.execute("SELECT patient_id FROM prescriptions WHERE id=?", (rx_id,)).fetchone()
            cur = con.execute("UPDATE prescriptions SET status='STOPPED', stopped_at=?, stopped_by=? WHERE id=? AND status='ACTIVE'",
                              (self._ts(), by_id, rx_id))
            if cur.rowcount != 1:
                self.last_error = "No active prescription with that number."
                return False
            self._audit(con, row["patient_id"], None, None, by_id, "prescription.stopped", {"id": rx_id, "stopped_by": by_id})
            return True

    def list_prescriptions(self, patient_id: str) -> list:
        """One patient's prescriptions, ACTIVE first, newest first within each status."""
        with self.connect(False) as con:
            return [dict(r) for r in con.execute(
                "SELECT * FROM prescriptions WHERE patient_id=? ORDER BY status='STOPPED', prescribed_at DESC, id", (patient_id,)).fetchall()]

    # ------------------------------------------------------------------ follow-ups and prep
    def list_followups(self, patient_id: str):
        with self.connect(False) as con:
            return [dict(r) for r in con.execute("SELECT * FROM followups WHERE patient_id=? ORDER BY day", (patient_id,)).fetchall()]

    def schedule_followups(self, patient_id: str, discharge_date, days=None) -> int:
        """Create the check-in schedule (the manifest's follow-up days; demo: 1/3/7/30) from a discharge date (idempotent)."""
        days = self.hospital.followup_days if days is None else days
        n = 0
        now = self._ts()
        with self.connect() as con:
            for d in days:
                cur = con.execute("INSERT OR IGNORE INTO followups(patient_id,day,due_date,status,updated_at) VALUES(?,?,?,?,?)",
                                  (patient_id, d, (discharge_date + timedelta(days=d)).isoformat(), "SCHEDULED", now))
                n += cur.rowcount
            if n:
                self._audit(con, patient_id, None, None, "system", "followups.scheduled", {"days": list(days)})
        return n

    def set_followup(self, patient_id: str, day: int, status: str, text: Optional[str] = None,
                     now: Optional[datetime] = None) -> bool:
        """`now`: the coordination time of the change (a scheduler tick passes its own), default the store's clock."""
        if status not in {"SCHEDULED", "PROMPTED", "COMPLETED", "MISSED", "ESCALATED"}:
            raise ValueError("Invalid follow-up status")
        with self.connect() as con:
            cur = con.execute("UPDATE followups SET status=?, reported_text=COALESCE(?,reported_text), updated_at=? WHERE patient_id=? AND day=?",
                              (status, text, _iso(now) if now else self._ts(), patient_id, day))
            if cur.rowcount:
                self._audit(con, patient_id, None, None, "system", "followup.status", {"day": day, "status": status})
            return bool(cur.rowcount)

    def get_prep(self, patient_id: str):
        with self.connect(False) as con:
            rows = {r["item"]: dict(r) for r in con.execute("SELECT * FROM prep_items WHERE patient_id=?", (patient_id,)).fetchall()}
        return [rows.get(i, {"patient_id": patient_id, "item": i, "status": "PENDING"}) for i in PREP_ITEMS]

    def set_prep(self, patient_id: str, item: str, status: str, by: str = "patient") -> bool:
        if status not in {"PENDING", "PATIENT_REPORTED", "VERIFIED"} or item not in PREP_ITEMS:
            raise ValueError("Invalid prep item/status")
        with self.connect() as con:
            con.execute("""INSERT INTO prep_items(patient_id,item,status,updated_by,updated_at) VALUES(?,?,?,?,?)
                ON CONFLICT(patient_id,item) DO UPDATE SET status=excluded.status, updated_by=excluded.updated_by, updated_at=excluded.updated_at""",
                        (patient_id, item, status, by, self._ts()))
            self._audit(con, patient_id, None, None, by, "prep.updated", {"item": item, "status": status})
        return True

    # ------------------------------------------------------------------ reset
    # ------------------------------------------------------------------ scheduling (mock timetable, see scheduling.py)
    def ensure_schedule(self, now: Optional[datetime] = None) -> int:
        """Create the doctors and fill the rolling 7-day timetable around `now` (idempotent). Returns the number of new slots."""
        now = now or self.now()          # the coordination clock (ADR-016)
        added = 0
        with self.connect() as con:
            for did, name, spec in scheduling.DOCTORS:
                con.execute("INSERT OR IGNORE INTO doctors(id,name,specialty) VALUES(?,?,?)", (did, name, spec))
            for day in scheduling.window(now):
                for did, _name, _spec in scheduling.DOCTORS:
                    for sl in scheduling.day_slots(did, day):
                        cur = con.execute("INSERT OR IGNORE INTO slots(doctor_id,start_at,status) VALUES(?,?,?)",
                                          (did, sl["start_at"], "booked" if sl["pre_booked"] else "free"))
                        added += cur.rowcount
        return added

    def find_free_slots(self, specialty: str, now: Optional[datetime] = None) -> list:
        """Free slots for a specialty inside the 7-day window (rows include doctor name)."""
        now = now or self.now()          # the coordination clock (ADR-016)
        self.ensure_schedule(now)
        days = scheduling.window(now)
        lo, hi = f"{days[0].isoformat()}T00:00", f"{(days[-1] + timedelta(days=1)).isoformat()}T00:00"
        with self.connect(False) as con:
            rows = con.execute("""SELECT s.id, s.doctor_id, s.start_at, d.name AS doctor, d.specialty FROM slots s JOIN doctors d ON d.id=s.doctor_id
                                  WHERE s.status='free' AND d.specialty=? AND s.start_at>=? AND s.start_at<? ORDER BY s.start_at""",
                               (specialty, lo, hi)).fetchall()
        return [dict(r) for r in rows]

    def get_slot(self, slot_id: int):
        with self.connect(False) as con:
            r = con.execute("""SELECT s.*, d.name AS doctor, d.specialty FROM slots s JOIN doctors d ON d.id=s.doctor_id WHERE s.id=?""", (slot_id,)).fetchone()
        return dict(r) if r else None

    def book_slot(self, slot_id: int, patient_id: str, appointment_type: str = "opd", now: Optional[datetime] = None) -> bool:
        """Atomically take a free slot for a patient. False if it was taken meanwhile (another patient won the race)."""
        with self.connect() as con:
            cur = con.execute("UPDATE slots SET status='booked', patient_id=?, appointment_type=?, booked_at=? WHERE id=? AND status='free'",
                              (patient_id, appointment_type, _iso(now or self.now()), slot_id))
            if cur.rowcount != 1:
                return False
            row = con.execute("""SELECT s.start_at, d.name, d.specialty FROM slots s JOIN doctors d ON d.id=s.doctor_id WHERE s.id=?""", (slot_id,)).fetchone()
            self._audit(con, patient_id, None, None, "AI assistant", "appointment.booked",
                        {"slot_id": slot_id, "doctor": row["name"], "specialty": row["specialty"], "start_at": row["start_at"], "type": appointment_type}, now)
            return True

    def cancel_booking(self, slot_id: int, patient_id: str, now: Optional[datetime] = None) -> bool:
        """Free a slot, but only if THIS patient holds it."""
        with self.connect() as con:
            cur = con.execute("UPDATE slots SET status='free', patient_id=NULL, appointment_type=NULL, booked_at=NULL WHERE id=? AND patient_id=? AND status='booked'",
                              (slot_id, patient_id))
            if cur.rowcount != 1:
                return False
            self._audit(con, patient_id, None, None, "AI assistant", "appointment.cancelled", {"slot_id": slot_id}, now)
            return True

    def patient_bookings(self, patient_id: str, now: Optional[datetime] = None, upcoming_only: bool = True) -> list:
        now = now or self.now()          # the coordination clock (ADR-016)
        local = scheduling.to_local(now).isoformat(timespec="minutes")
        q = """SELECT s.id, s.doctor_id, s.start_at, s.appointment_type, d.name AS doctor, d.specialty FROM slots s
               JOIN doctors d ON d.id=s.doctor_id WHERE s.patient_id=? AND s.status='booked'"""
        args = [patient_id]
        if upcoming_only:
            q += " AND s.start_at>=?"
            args.append(local)
        with self.connect(False) as con:
            return [dict(r) for r in con.execute(q + " ORDER BY s.start_at", args).fetchall()]

    def list_schedule(self, now: Optional[datetime] = None) -> list:
        """Whole 7-day timetable for the staff view: one row per slot with doctor and patient name."""
        now = now or self.now()          # the coordination clock (ADR-016)
        self.ensure_schedule(now)
        days = scheduling.window(now)
        lo, hi = f"{days[0].isoformat()}T00:00", f"{(days[-1] + timedelta(days=1)).isoformat()}T00:00"
        with self.connect(False) as con:
            rows = con.execute("""SELECT s.id, s.start_at, s.status, s.appointment_type, d.name AS doctor, d.specialty, p.name AS patient FROM slots s
                                  JOIN doctors d ON d.id=s.doctor_id LEFT JOIN patients p ON p.id=s.patient_id
                                  WHERE s.start_at>=? AND s.start_at<? ORDER BY s.start_at, d.name""", (lo, hi)).fetchall()
        return [dict(r) for r in rows]

    def reset_demo_data(self):
        if self.deployment_meta().get("patient_source"):
            raise RuntimeError("this database is reset from its baseline (scripts/demo_env.py reset), not from the sample patients")
        with self.connect() as con:
            for t in ("audit_events", "messages", "handoffs", "conversations", "clinical_content", "prescriptions", "followups",
                      "prep_items", "patient_facts", "slots", "patients"):
                con.execute(f"DELETE FROM {t}")
        self.seed_patients()
        self.ensure_schedule()
