"""Connect a historical MIMIC test encounter to AskNone's existing coordination workflow - without copying MIMIC data.

`link_encounter` creates (once per encounter) an AskNone *test case*: a normal row in `patients` whose fields hold NO MIMIC
data. Every record field (appointment, insurance, bill, doctor update, age) is left empty, so the concierge states that the
information is missing and routes to a person instead of presenting historical data as current status. The journey stage is
chosen by staff, never derived from the historical record. The only connection is a row in `external_record_links` holding the
two opaque test IDs. The concierge and Claude therefore never see a MIMIC value; staff open the MIMIC view to see the record.
"""
from . import DATASET, VERSION
from ..constants import STAGE_OWNERS
from ..storage import utcnow

TEST_FAMILY_CONTACT = "Sam Test"   # fabricated contact so family-verification can be exercised; not from MIMIC


def case_id(test_encounter_id: str) -> str:
    """MIMIC-E-0003 -> PT-ME0003 (opaque; derived from the sequential test ID, never from a source ID)."""
    return "PT-ME" + test_encounter_id.rsplit("-", 1)[-1]


def get_link(store, patient_id):
    with store.connect(False) as con:
        row = con.execute("SELECT * FROM external_record_links WHERE patient_id=?", (patient_id,)).fetchone()
        return dict(row) if row else None


def link_for_encounter(store, test_encounter_id):
    with store.connect(False) as con:
        row = con.execute("SELECT * FROM external_record_links WHERE source=? AND test_encounter_id=?",
                          (DATASET, test_encounter_id)).fetchone()
        return dict(row) if row else None


def list_links(store):
    with store.connect(False) as con:
        return [dict(r) for r in con.execute("SELECT * FROM external_record_links ORDER BY created_at, patient_id").fetchall()]


def link_encounter(store, reader, test_patient_id, test_encounter_id, stage: int, staff_name: str):
    """Create (or return) the AskNone test case for one MIMIC test encounter. Returns (patient_id, created)."""
    if not isinstance(stage, int) or not 1 <= stage <= 8:
        raise ValueError("Choose the journey stage (1-8) for this test case.")
    staff_name = (staff_name or "").strip()
    if not staff_name:
        raise PermissionError("Enter your staff name before creating a test case.")
    reader.encounter(test_patient_id, test_encounter_id)          # raises unless the encounter exists AND belongs to this patient
    existing = link_for_encounter(store, test_encounter_id)
    if existing:
        return existing["patient_id"], False
    pid, now = case_id(test_encounter_id), utcnow()
    with store.connect() as con:
        con.execute("""INSERT INTO patients (id,name,age,language,hospital,specialty,stage,owner,family_contact,visit_date,
                       appointment_status,insurance_status,insurance_detail,estimate_inr,running_bill_inr,bill_note,next_update,
                       last_doctor_update,journey_note,updated_at)
                       VALUES (?,?,NULL,'English','AskNone test environment',?,?,?,?,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,?,?)""",
                    (pid, f"Test case {test_encounter_id.split('-', 1)[1]} (MIMIC-IV demo)", "Not recorded (test case)", stage,
                     STAGE_OWNERS[stage], TEST_FAMILY_CONTACT,
                     "Internal test case. No live appointment, clinical, insurance or billing information exists for it.", now))
        con.execute("""INSERT INTO external_record_links (patient_id,source,source_version,test_patient_id,test_encounter_id,
                       created_by,created_at) VALUES (?,?,?,?,?,?,?)""",
                    (pid, DATASET, VERSION, test_patient_id, test_encounter_id, staff_name, now))
        store._audit(con, pid, None, None, staff_name, "test_case.linked_external_encounter",
                     {"source": DATASET, "test_patient_id": test_patient_id, "test_encounter_id": test_encounter_id, "stage": stage})
    return pid, True
