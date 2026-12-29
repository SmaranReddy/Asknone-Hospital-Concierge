"""The two representative FICTIONAL hospitals of the synthetic environment (ADR-015), derived reproducibly from the demo manifest.

Both run on the same coordination core. What differs is only what a manifest may express: teams, routing targets, SLAs,
escalation, stage owners, and the adapter per data domain. The routing TABLE (which handoff types exist, their priority,
reason and next step) is inherited from the demo manifest so the comparison isolates digital maturity; team names and SLAs are
each hospital's own. Values are invented for testing: approval status 'demo', never hospital policy.

    Hospital A (low digital maturity): staff-entered insurance, visit, inpatient and discharge; diagnostics unavailable; billing
        from a nightly synthetic billing export with a 24 h freshness limit (so stale data is exercised). Few, combined desks;
        longer non-urgent SLAs; nights covered only by casualty and the ward.
    Hospital B (advanced): visit and diagnostics from synthetic FHIR R4 (Synthea + generated Appointments); insurance, billing
        and inpatient from synthetic operational exports with freshness limits; discharge stays a manual, staff-entered workflow.

`python scripts/build_synthetic_env.py manifests` rewrites the files; a test proves the committed files equal this output.
"""
import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "config" / "hospitals" / "demo-hospital" / "manifest.json"
SAFETY_CRITICAL = {"urgent_safety_escalation", "patient_deterioration", "critical_result"}

HOSPITALS = {
    "hospital-a-low-maturity": {
        "name": "Hospital A, low digital maturity (fictional, synthetic test environment)",
        "languages": ["English", "Hindi"],
        "note": ("Fictional hospital for the AskNone synthetic environment (ADR-015). Invented teams, SLAs and escalation; not a real "
                 "hospital or policy. Production refuses this manifest."),
        "nonurgent_sla_factor": 1.5,
        "escalation": {"chain": ["Medical superintendent", "Hospital administrator"], "escalated_sla_minutes": 90},
        "thresholds": {"wait_escalation_minutes": 60, "bill_overrun_percent": 15},
        "followup_days": [3, 7, 30],
        "team_map": {
            "Patient-relations executive": "Front office",
            "Department coordinator / insurance desk": "Front office",
            "Department coordinator": "Front office",
            "Patient-relations executive / department coordinator": "Front office",
            "OPD nurse / consulting doctor": "OPD nursing",
            "Financial counsellor / treating doctor": "Insurance & billing desk",
            "Financial counsellor / treating billing team": "Insurance & billing desk",
            "Financial counsellor + treating doctor": "Insurance & billing desk",
            "Insurance desk / admission desk": "Insurance & billing desk",
            "Ward nurse-in-charge / treating doctor / billing": "Ward nursing station",
            "Ward nurse-in-charge / treating doctor": "Ward nursing station",
            "Discharge coordinator / ward nurse": "Ward nursing station",
            "Care navigator / specialist nurse": "OPD nursing",
            "Treating doctor": "Duty doctor",
            "Treating doctor / specialist": "Duty doctor",
            "Emergency response team": "Casualty (emergency)",
            "Consulting doctor": "Duty doctor",
            "Duty manager (patient experience)": "Medical superintendent",
            "Hospital operations head": "Hospital administrator",
            "Language / interpreter support": "Front office",
        },
        "contacts": {"Front office": "Front-office executive on duty (demo)", "OPD nursing": "OPD staff nurse on duty (demo)",
                     "Insurance & billing desk": "Insurance & billing clerk (demo)",
                     "Ward nursing station": "Ward sister on duty (demo)", "Duty doctor": "Duty medical officer (demo)",
                     "Casualty (emergency)": "Casualty medical officer on duty (demo)",
                     "Medical superintendent": "Medical superintendent (demo)",
                     "Hospital administrator": "Hospital administrator (demo)"},
        "stage_owners": {"1": "Front office", "2": "Front office", "3": "OPD nursing", "4": "Insurance & billing desk",
                         "5": "Insurance & billing desk", "6": "Ward nursing station", "7": "Ward nursing station", "8": "OPD nursing"},
        "data_domains": {
            "insurance": {"adapter": "staff_entered", "owner_team": "Insurance & billing desk"},
            "billing": {"adapter": "synthetic_ops", "owner_team": "Insurance & billing desk", "max_age_minutes": 1440},
            "visit": {"adapter": "staff_entered", "owner_team": "Front office"},
            "diagnostics": {"adapter": "unavailable", "owner_team": "OPD nursing"},
            "inpatient": {"adapter": "staff_entered", "owner_team": "Ward nursing station"},
            "discharge": {"adapter": "staff_entered", "owner_team": "Ward nursing station"},
        },
        "hospital_info": {"directions": "(Synthetic test information) Hospital A: single building; registration at the main gate. "
                                        "Not a real address.", "accommodation": None, "visiting_rules": None, "food": None},
    },
    "hospital-b-advanced": {
        "name": "Hospital B, advanced digital maturity (fictional, synthetic test environment)",
        "languages": ["English", "Hindi"],
        "note": ("Fictional hospital for the AskNone synthetic environment (ADR-015). Invented teams, SLAs and escalation; data "
                 "domains read synthetic sources only. Not a real hospital or policy. Production refuses this manifest."),
        "nonurgent_sla_factor": 1.0,
        "escalation": {"chain": ["Duty manager", "Chief operating officer"], "escalated_sla_minutes": 45},
        "thresholds": {"wait_escalation_minutes": 30, "bill_overrun_percent": 10},
        "followup_days": [1, 3, 7, 30],
        "team_map": {
            "Patient-relations executive": "Patient relations",
            "Department coordinator / insurance desk": "Department coordination",
            "Department coordinator": "Department coordination",
            "Patient-relations executive / department coordinator": "Patient relations",
            "OPD nurse / consulting doctor": "OPD nursing",
            "Financial counsellor / treating doctor": "Financial counselling",
            "Financial counsellor / treating billing team": "Billing",
            "Financial counsellor + treating doctor": "Financial counselling",
            "Insurance desk / admission desk": "TPA & pre-authorisation desk",
            "Ward nurse-in-charge / treating doctor / billing": "Ward nursing",
            "Ward nurse-in-charge / treating doctor": "Ward nursing",
            "Discharge coordinator / ward nurse": "Discharge coordination",
            "Care navigator / specialist nurse": "Care navigation",
            "Treating doctor": "Treating consultant",
            "Treating doctor / specialist": "Treating consultant",
            "Emergency response team": "Rapid response team",
            "Consulting doctor": "Treating consultant",
            "Duty manager (patient experience)": "Duty manager",
            "Hospital operations head": "Chief operating officer",
            "Language / interpreter support": "Language services",
        },
        "contacts": {t: None for t in ()},           # every B team is rostered; contacts below are only the pre-roster fallback
        "stage_owners": {"1": "Patient relations", "2": "Department coordination", "3": "OPD nursing", "4": "Financial counselling",
                         "5": "TPA & pre-authorisation desk", "6": "Ward nursing", "7": "Discharge coordination", "8": "Care navigation"},
        "data_domains": {
            "insurance": {"adapter": "synthetic_ops", "owner_team": "TPA & pre-authorisation desk", "max_age_minutes": 240},
            "billing": {"adapter": "synthetic_ops", "owner_team": "Billing", "max_age_minutes": 240},
            "visit": {"adapter": "synthea_fhir_r4", "owner_team": "OPD nursing"},
            "diagnostics": {"adapter": "synthea_fhir_r4", "owner_team": "OPD nursing"},
            "inpatient": {"adapter": "synthetic_ops", "owner_team": "Ward nursing", "max_age_minutes": 120},
            "discharge": {"adapter": "staff_entered", "owner_team": "Discharge coordination"},
        },
        "hospital_info": {"directions": "(Synthetic test information) Hospital B: OPD tower Level 1; emergency entrance on the east "
                                        "side. Not a real address.", "accommodation": None, "visiting_rules": None, "food": None},
    },
}
B_CONTACTS = {"Patient relations": "Patient-relations executive on duty (demo)", "Department coordination": "Department coordinator (demo)",
              "OPD nursing": "OPD nurse on duty (demo)", "Financial counselling": "Financial counsellor (demo)", "Billing": "Billing executive (demo)",
              "TPA & pre-authorisation desk": "TPA desk executive (demo)", "Ward nursing": "Ward nurse-in-charge (demo)",
              "Discharge coordination": "Discharge coordinator (demo)", "Care navigation": "Care navigator (demo)",
              "Treating consultant": "Consultant on call (demo)", "Rapid response team": "Rapid response team on duty (demo)",
              "Duty manager": "Duty manager (demo)", "Chief operating officer": "Chief operating officer (demo)",
              "Language services": "Interpreter on call (demo)"}
HOSPITALS["hospital-b-advanced"]["contacts"] = B_CONTACTS

# The hosted demo's hospital (ADR-021): Hospital B's invented teams, targets and escalation, with Synthea-backed patients. Test status is read
# from their FHIR records; insurance, billing, beds and visits are AskNone's own operational data. Kept out of HOSPITALS so A and B are unchanged.
CLOUD_DEMO = "hospital-cloud-demo"
HOSTED = {CLOUD_DEMO: copy.deepcopy(HOSPITALS["hospital-b-advanced"])}
HOSTED[CLOUD_DEMO].update(
    name="AskNone Demo Hospital (fictional, synthetic data)",
    note=("Fictional hospital for the hosted AskNone demonstration (ADR-021). Invented teams, SLAs and escalation. Patients and clinical "
          "histories are synthetic Synthea records; operational data is generated by AskNone. Not a real hospital or policy. Production refuses this manifest."))
HOSTED[CLOUD_DEMO]["hospital_info"]["directions"] = ("(Synthetic test information) Demo hospital: OPD on Level 1; emergency entrance on the east "
                                                     "side. Not a real address.")
HOSTED[CLOUD_DEMO]["data_domains"]["visit"]["adapter"] = "synthetic_ops"           # admissions, queue and bookings are operational


def _sla(minutes, factor, kind):
    return max(1, int(round(minutes * factor))) if kind != "safety" else minutes


def build(hospital_id: str) -> dict:
    spec = HOSTED.get(hospital_id) or HOSPITALS[hospital_id]
    demo = json.loads(DEMO.read_text(encoding="utf-8"))
    tmap = spec["team_map"]
    routes = {}
    for htype, r in demo["routing"]["handoff_types"].items():
        r = copy.deepcopy(r)
        safety = htype in SAFETY_CRITICAL or r["priority"] == "URGENT"
        if r["team"] is not None:
            r["team"] = tmap[r["team"]]
        if "team_by_stage" in r:
            r["team_by_stage"] = {s: tmap[t] for s, t in r["team_by_stage"].items()}
        f = 1.0 if safety else spec["nonurgent_sla_factor"]
        r["accept_sla_minutes"] = _sla(r["accept_sla_minutes"], f, "safety" if safety else "normal")
        r["resolve_sla_minutes"] = _sla(r["resolve_sla_minutes"], f, "safety" if safety else "normal")
        routes[htype] = r
    fb = copy.deepcopy(demo["routing"]["fallback"])
    fb["team"] = tmap[fb["team"]]
    teams = sorted(set(tmap.values()) | set(spec["escalation"]["chain"]))
    return {
        "schema_version": 1,
        "hospital": {"id": hospital_id, "name": spec["name"]},
        "config_version": "2026-12-16.synthetic-1",
        "approval": {"status": "demo", "approved_by": None, "approved_at": None, "note": spec["note"]},
        "languages": spec["languages"],
        "journey": {"stage_owners": spec["stage_owners"]},
        "teams": {t: {"contact": spec["contacts"].get(t)} for t in teams},
        "routing": {"fallback": fb, "handoff_types": dict(sorted(routes.items()))},
        "escalation": spec["escalation"],
        "thresholds": spec["thresholds"],
        "followup_days": spec["followup_days"],
        "hospital_info": spec["hospital_info"],
        "data_domains": spec["data_domains"],
    }


def path_for(hospital_id: str) -> Path:
    return ROOT / "config" / "hospitals" / hospital_id / "manifest.json"


def render(hospital_id: str) -> str:
    return json.dumps(build(hospital_id), indent=2, ensure_ascii=False) + "\n"


def write_all() -> list:
    out = []
    for hid in (*HOSPITALS, *HOSTED):
        p = path_for(hid)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render(hid), encoding="utf-8")
        out.append(p)
    return out
