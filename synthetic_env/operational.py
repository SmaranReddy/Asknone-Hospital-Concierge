"""AskNone-generated SYNTHETIC operational data (ADR-015): what clinical datasets do not contain.

Everything here is invented, seeded and reproducible: staff directories, rosters (shifts, primary/backup, uncovered nights),
and per-patient operational facts as a hospital's desks and systems would hold them (TPA/pre-authorisation desk, billing
system in INR, ADT/bed management, OPD scheduling). None of it represents a real hospital, person or record; every person is
labelled "(demo)" and every value is marked synthetic by the adapters that serve it.

Deliberate separations (each one a validator check):
- insurance_* facts are an Indian cashless pre-authorisation WORKFLOW status from the TPA desk. They are never derived from
  Synthea payer categories or claims.
- *_inr amounts are generated in INR by this module. Synthea costs (USD) are never converted or copied.
- inpatient facts come from the stage of the AskNone journey, not from any diagnosis or lab result.
"""
import random
from datetime import datetime, timedelta, timezone

from . import curate

IST = timezone(timedelta(hours=5, minutes=30))
AS_OF = datetime(2026, 12, 15, 10, 0, tzinfo=IST)          # the environment's "now"; scenarios and tests use it, never the wall clock
SEED = 20261216
DEMO_PATIENTS = ("PT-1001", "PT-1002", "PT-1003", "PT-1004", "PT-1005", "PT-1006", "PT-1007", "PT-1008")

FIRST = ["Aarav", "Ananya", "Bhavna", "Chetan", "Deepa", "Farhan", "Gauri", "Harish", "Isha", "Jatin", "Kavya", "Lalit", "Mansi",
         "Nikhil", "Pooja", "Qasim", "Rekha", "Sameer", "Tanvi", "Uday", "Varsha", "Wasim", "Yamini", "Zubin", "Asha", "Bharat",
         "Charu", "Dinesh", "Esha", "Gopal", "Hema", "Irfan", "Jaya", "Kunal"]
LAST = ["Agarwal", "Bose", "Chandra", "Das", "Fernandes", "Ghosh", "Hegde", "Iyengar", "Joshi", "Kapoor", "Lobo", "Mishra",
        "Nair", "Pillai", "Qureshi", "Rao", "Saxena", "Thakur", "Upadhyay", "Verghese", "Wadia", "Yadav"]


# ---------------------------------------------------------------------------------------------------------------- staff
# Per hospital: team -> (members, roles, shift pattern). Patterns: office (09-17 or 08-20), 24x7 (three or two shifts), none.
STAFFING = {
    "hospital-a-low-maturity": {
        "Front office": (2, "coordinator", "office_9_17"),
        "OPD nursing": (2, "coordinator", "office_9_17"),
        "Insurance & billing desk": (2, "coordinator", "office_9_17"),
        "Ward nursing station": (3, "coordinator", "two_shift_ward"),
        "Duty doctor": (2, "doctor", "two_shift"),
        "Casualty (emergency)": (2, "doctor", "two_shift"),
        "Medical superintendent": (1, "supervisor", "office_9_17"),
        "Hospital administrator": (1, "supervisor", "office_9_17"),
    },
    "hospital-b-advanced": {
        "Patient relations": (2, "coordinator", "office_8_20"),
        "Department coordination": (2, "coordinator", "office_8_20"),
        "OPD nursing": (3, "coordinator", "office_8_20"),
        "Financial counselling": (2, "coordinator", "office_8_20"),
        "Billing": (2, "coordinator", "office_8_20"),
        "TPA & pre-authorisation desk": (3, "coordinator", "office_8_20"),
        "Ward nursing": (6, "coordinator", "three_shift"),
        "Discharge coordination": (2, "coordinator", "office_8_20"),
        "Care navigation": (2, "coordinator", "office_8_20"),
        "Treating consultant": (3, "doctor", "three_shift_primary_only"),
        "Rapid response team": (3, "doctor", "three_shift_primary_only"),
        "Duty manager": (3, "supervisor", "three_shift_primary_only"),
        "Chief operating officer": (1, "supervisor", "office_9_17"),
        "Language services": (1, "coordinator", "office_9_17"),
    },
}
STAFFING["hospital-cloud-demo"] = STAFFING["hospital-b-advanced"]        # the hosted demo (ADR-020): same invented teams, its own people
# Oversight accounts that hold no team (directory roles only; never assigned work).
OVERSIGHT = (("auditor",), ("config_editor",), ("config_approver",))


def staff_directory(hospital_id: str) -> dict:
    """Deterministic fabricated directory. Unique "(demo)" names; ids ST-A01.. / ST-B01..; four-eyes: editor != approver."""
    rng = random.Random(f"{SEED}:{hospital_id}:staff")
    names = [f"{f} {l}" for f in FIRST for l in LAST]
    rng.shuffle(names)
    prefix = {"hospital-a": "A", "hospital-b": "B"}.get(hospital_id[:10], "C")
    staff, n = [], 0
    for team, (count, role, _pattern) in STAFFING[hospital_id].items():
        for _ in range(count):
            n += 1
            staff.append({"staff_id": f"ST-{prefix}{n:02d}", "display_name": f"{names.pop()} (demo)", "roles": [role], "teams": [team]})
    for roles in OVERSIGHT:
        n += 1
        staff.append({"staff_id": f"ST-{prefix}{n:02d}", "display_name": f"{names.pop()} (demo)", "roles": list(roles), "teams": []})
    return {"hospital_id": hospital_id, "demo": True, "staff": staff}


PATTERNS = {   # list of (start hour IST, length hours, roles to fill in member order)
    "office_9_17": [(9, 8, ("primary", "backup"))],
    "office_8_20": [(8, 12, ("primary", "backup"))],
    "two_shift": [(8, 12, ("primary",)), (20, 12, ("primary",))],
    "two_shift_ward": [(8, 12, ("primary", "backup")), (20, 12, ("primary",))],
    "three_shift": [(7, 8, ("primary", "backup")), (15, 8, ("primary", "backup")), (23, 8, ("primary",))],
    "three_shift_primary_only": [(7, 8, ("primary",)), (15, 8, ("primary",)), (23, 8, ("primary",))],
}


def roster(hospital_id: str, directory: dict, days=(-1, 0, 1)) -> list:
    """Shifts (UTC ISO) for the days around AS_OF. Members rotate by day so the same person is not on every shift; a
    two-person office team has primary + backup; nights are covered only where the pattern says so."""
    members = {}
    for s in directory["staff"]:
        for t in s["teams"]:
            members.setdefault(t, []).append(s["staff_id"])
    shifts = []
    base = AS_OF.replace(hour=0, minute=0)
    for team, (_count, _role, pattern) in STAFFING[hospital_id].items():
        people = members.get(team, [])
        for d in days:
            day = base + timedelta(days=d)
            rot = (d + 1) % max(1, len(people))
            order = people[rot:] + people[:rot]
            k = 0
            for start_h, hours, roles in PATTERNS[pattern]:
                start = day.replace(hour=start_h)
                for role in roles:
                    if not order:
                        break
                    sid = order[k % len(order)]
                    k += 1
                    shifts.append({"staff_id": sid, "team": team, "role": role,
                                   "starts_at": start.astimezone(timezone.utc).isoformat(timespec="seconds"),
                                   "ends_at": (start + timedelta(hours=hours)).astimezone(timezone.utc).isoformat(timespec="seconds")})
    shifts.sort(key=lambda s: (s["team"], s["starts_at"], s["role"], s["staff_id"]))
    return shifts


# ---------------------------------------------------------------------------------------------------------------- facts
def _iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _rupees(rng, lo, hi, step=500):
    return rng.randrange(lo // step, hi // step + 1) * step


def _scaled(value, scale):
    return int(round(value * scale, -2))                           # whole hundreds of rupees


def _fmt_inr(v):
    s = str(v)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return ",".join(([head] if head else []) + parts) + "," + tail


# Stage (from the AskNone seed) of each demo patient: facts must agree with it (validator: admission/discharge consistency).
STAGES = {"PT-1001": 5, "PT-1002": 3, "PT-1003": 6, "PT-1004": 8, "PT-1005": 1, "PT-1006": 2, "PT-1007": 4, "PT-1008": 7}
INSURANCE_VOCAB = {   # stage -> (status, detail, missing docs). A workflow status; never a payer category.
    1: None,
    2: ("Cover reported by the family; not yet verified by the TPA desk",
        "The TPA desk verifies the policy before any pre-authorisation can be filed.", ["Policy or TPA card copy", "Photo ID"]),
    3: ("Not applicable at the OPD stage", "Insurance is reviewed if an admission or covered procedure is planned.", []),
    4: ("Pre-authorisation not yet filed", "The TPA desk files it after the treatment plan is confirmed with the doctor.",
        ["Treating doctor's plan letter"]),
    5: ("Pre-authorisation submitted to the TPA; awaiting the insurer's decision",
        "The insurer has acknowledged the request. The TPA desk follows up; AskNone cannot decide coverage.", []),
    6: ("Initial approval received (provisional)", "Any higher amount needs an enhancement request through the TPA desk.",
        ["Updated treating-doctor letter for the enhancement"]),
    7: ("Final claim not yet submitted", "The claim is submitted after the discharge summary is approved and the final bill is ready.", []),
    8: ("Final claim submitted", "Any insurer query goes to the TPA desk.", []),
}


def _when(days, hour, minute=0):
    return (AS_OF + timedelta(days=days)).replace(hour=hour, minute=minute).strftime("%d %b %Y, %H:%M")


def stages(hospital_id: str) -> dict:
    """{patient id: journey stage}. The hosted demo has its own, larger population (cohort.json)."""
    if hospital_id.startswith("hospital-cloud"):
        return {pid: x["stage"] for pid, x in sorted(curate.load_cohort()["patients"].items())}
    return STAGES


# Visit facts for a hospital that serves this domain from `synthetic_ops` (only the hosted demo). They are operational events invented by
# AskNone, never a Synthea encounter. PT-1001 to PT-1008 are written by hand; the rest of the register follows its stage.
VISITS = {   # patient -> (visit_date, appointment_status, queue_note)
    "PT-1001": (_when(2, 8), "Planned admission booked; the admission desk confirms the time", None),
    "PT-1002": (_when(0, 11, 15), "Checked in at the OPD; waiting for the consultation", "Checked in for the 11:15 clinic (synthetic OPD system)."),
    "PT-1003": (_when(-2, 8), "Currently admitted", None),
    "PT-1004": (_when(3, 9, 30), "Follow-up visit booked", None),
    "PT-1006": (_when(2, 10), "OPD appointment booked", None),
    "PT-1007": (_when(1, 11), "Counselling appointment booked", None),
    "PT-1008": (_when(-4, 8), "Currently admitted; discharge is being planned", None),
}
_VISIT_BY_STAGE = {2: (3, "OPD appointment booked"), 3: (0, "Checked in at the OPD; waiting for the consultation"), 4: (2, "Counselling appointment booked"),
                   5: (4, "Planned admission booked; the admission desk confirms the time"), 6: (-1, "Currently admitted"),
                   7: (-3, "Currently admitted; discharge is being planned"), 8: (6, "Follow-up visit booked")}


def _visit(pid, stage):
    if pid in VISITS or stage not in _VISIT_BY_STAGE:
        return VISITS.get(pid)
    days, status = _VISIT_BY_STAGE[stage]
    return _when(days, 9 + int(pid[-2:]) % 3, 30), status, None


def ops_facts(hospital_id: str, manifest: dict) -> list:
    """Operational facts for the domains this hospital serves from `synthetic_ops`. Rows:
    (patient, domain, field, value, unit, source_system, observed_at_iso, record_ref)."""
    domains = {d for d, p in manifest["data_domains"].items() if p["adapter"] == "synthetic_ops"}
    rng = random.Random(f"{SEED}:{hospital_id}:facts")
    cheap = hospital_id.startswith("hospital-a")
    rows = []
    nightly = AS_OF.replace(hour=2, minute=0)                      # billing export run, 02:00 IST
    for pid, st in sorted(stages(hospital_id).items()):

        def add(domain, field, value, unit=None, system=None, seen=None):
            rows.append((pid, domain, field, value, unit, system, _iso(seen), f"{system}:{pid}:{field}"))

        if "billing" in domains and st >= 3:
            sys_b = "synthetic_billing_export" if cheap else "synthetic_billing_system"
            seen = nightly if cheap else AS_OF - timedelta(minutes=rng.randrange(5, 90))
            if cheap and pid == "PT-1003":
                seen = nightly - timedelta(days=2)                 # this patient's row was not refreshed: STALE at AS_OF
            scale = 0.55 if cheap else 1.0
            if st == 3:
                consult = _rupees(rng, 500, 900) if cheap else _rupees(rng, 1200, 1800, 100)
                add("billing", "estimate_inr", consult + _scaled(_rupees(rng, 6000, 9000), scale), "INR", sys_b, seen)
                add("billing", "running_bill_inr", consult, "INR", sys_b, seen)
                add("billing", "bill_note", "Consultation billed at registration; scans are added once done (synthetic).", None, sys_b, seen)
            else:
                est = _scaled(_rupees(rng, 150000, 450000, 5000), scale)
                add("billing", "estimate_inr", est, "INR", sys_b, seen)
                if st in (4, 5):
                    add("billing", "deposit_inr", _scaled(_rupees(rng, 30000, 100000, 5000), scale), "INR", sys_b, seen)
                    add("billing", "package_inclusions", ["Room and nursing for the planned stay", "Procedure and OT charges"], None, sys_b, seen)
                    add("billing", "package_exclusions", ["Implants priced separately", "Unplanned ICU days"], None, sys_b, seen)
                if st >= 6:
                    over = st == 6                                   # PT-1003: running bill above the estimate (bill-overrun path)
                    running = _scaled(est * (100 + (rng.randrange(12, 18) if over else -rng.randrange(2, 8))) / 100, 1.0)
                    add("billing", "running_bill_inr", running, "INR", sys_b, seen)
                    note = {6: "Running bill is provisional; itemised charges are being verified (synthetic).",
                            7: "Final bill is being prepared (synthetic).", 8: "Final bill issued (synthetic)."}[st]
                    add("billing", "bill_note", note, None, sys_b, seen)
        if "insurance" in domains and INSURANCE_VOCAB.get(st):
            status, detail, docs = INSURANCE_VOCAB[st]
            seen = AS_OF - timedelta(minutes=rng.randrange(10, 120))
            add("insurance", "insurance_status", status, None, "synthetic_tpa_desk_export", seen)
            add("insurance", "insurance_detail", detail, None, "synthetic_tpa_desk_export", seen)
            add("insurance", "insurance_missing_docs", docs, None, "synthetic_tpa_desk_export", seen)
        if "inpatient" in domains and st in (5, 6, 7):
            age = rng.randrange(5, 60)
            seen = AS_OF - timedelta(minutes=min(age, 35) if hospital_id.startswith("hospital-cloud") else age)     # hosted demo: 85 minutes before this feed goes stale
            ward = rng.choice(["3A", "4B", "5C", "6A"])
            bed = {5: f"Bed reserved in Ward {ward}; admission desk confirms on arrival (synthetic ADT).",
                   6: f"Admitted to Ward {ward}, bed {rng.randrange(1, 30)} (synthetic ADT).",
                   7: f"Ward {ward}; discharge planned, bed release pending (synthetic ADT)."}[st]
            add("inpatient", "bed_note", bed, None, "synthetic_adt", seen)
            if st == 5:
                add("inpatient", "surgery_note", "Procedure slot requested; the OT schedule is confirmed by the surgical team (synthetic).",
                    None, "synthetic_ot_schedule", seen)
        seen = AS_OF - timedelta(minutes=15)
        if "visit" in domains:
            for field, value in zip(("visit_date", "appointment_status", "queue_note"), _visit(pid, st) or ()):
                if value:
                    add("visit", field, value, None, "synthetic_opd_system", seen)
    return rows


def generated_fhir(hospital_id: str, links: dict) -> list:
    """AskNone-generated FHIR R4 resources (origin 'asknone_ops') for Hospital B: today's appointments, current admissions and
    a pending test. `links` maps AskNone patient id -> Synthea patient id. Tagged so they are never mistaken for Synthea output."""
    cloud = hospital_id.startswith("hospital-cloud")                # its admissions and bookings are operational facts: only the pending test
    if not (cloud or hospital_id.startswith("hospital-b")):
        return []
    tag = {"system": "https://asknone.invalid/synthetic-origin", "code": "asknone_ops", "display": "AskNone-generated synthetic resource"}
    out = []
    seen = _iso(AS_OF - timedelta(minutes=15))

    def res(rtype, rid, pid, body):
        r = {"resourceType": rtype, "id": rid, "meta": {"lastUpdated": seen, "tag": [tag]}, **body}
        out.append((rtype, rid, f"Patient/{links[pid]}", "asknone_ops", r))

    appts = {"PT-1002": ("arrived", AS_OF.replace(hour=11, minute=15)), "PT-1006": ("booked", AS_OF + timedelta(days=2)),
             "PT-1007": ("booked", (AS_OF + timedelta(days=1)).replace(hour=11, minute=0)),
             "PT-1004": ("booked", (AS_OF + timedelta(days=3)).replace(hour=9, minute=30))}
    for pid, (status, start) in appts.items():
        if pid in links and not cloud:
            res("Appointment", f"asknone-appt-{pid}", pid, {"status": status, "start": start.isoformat(),
                "end": (start + timedelta(minutes=20)).isoformat(),
                "participant": [{"actor": {"reference": f"Patient/{links[pid]}"}, "status": "accepted"}]})
    admits = {"PT-1003": 2, "PT-1008": 4}                         # days since admission: stages 6 and 7 only (stage 5 is not yet admitted)
    for pid, days in admits.items():
        if pid in links and not cloud:
            res("Encounter", f"asknone-adm-{pid}", pid, {"status": "in-progress",
                "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "IMP"},
                "subject": {"reference": f"Patient/{links[pid]}"},
                "period": {"start": (AS_OF - timedelta(days=days, hours=2)).isoformat()}})
    if "PT-1002" in links:
        res("DiagnosticReport", "asknone-dr-PT-1002", "PT-1002", {"status": "registered",
            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v2-0074", "code": "RAD"}]}],
            "code": {"text": "Imaging study (synthetic)"}, "subject": {"reference": f"Patient/{links['PT-1002']}"},
            "effectiveDateTime": AS_OF.replace(hour=12, minute=30).isoformat()})
    return out
