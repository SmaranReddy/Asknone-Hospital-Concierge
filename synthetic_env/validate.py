"""Data-quality validation of the synthetic environment (ADR-015). Counts and identifiers only; no clinical value is printed.

    validate_synthea(fhir_dir)                    structural and clinical-record consistency of the raw Synthea output
    validate_source(hospital_id, source_path)     the built hospital source against its manifest and the port contract
    validate_staffing(hospital_id, directory, shifts)   directory, roster coverage, primary/backup and shift transitions

Each returns [Check]. A failed check is a defect in the generated data or the pipeline, not in a hospital. Expected edge cases
(stale rows, uncovered nights) are checked as PRESENT, because the environment must contain them.
"""
import json
import math
import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from asknone_hospital import hospital_config, public_demo
from asknone_hospital.ports import DOMAIN_FIELDS, fhir_r4_mapping as fm, synthetic_source as ss
from asknone_hospital.staff import directory as staff_directory

from . import build, curate, fhir_import, manifests, operational

UCUM = "http://unitsofmeasure.org"
MONEY_WORDS = ("₹", "INR", "USD", "$", "Rs.", "rupee")


@dataclass
class Check:
    category: str
    name: str
    ok: bool
    detail: str = ""


def _c(out, category, name, ok, detail=""):
    out.append(Check(category, name, bool(ok), str(detail)[:400]))


# ---------------------------------------------------------------------------------------------------------------- Synthea
def validate_synthea(fhir_dir, as_of=operational.AS_OF) -> list:
    out = []
    records, problems, stats = fhir_import.load(fhir_dir)
    _c(out, "structure", "every bundle parsed with exactly one Patient", not problems, problems[:5])
    _c(out, "structure", "at least one patient", len(records) > 0, f"{len(records)} patients")
    _c(out, "provenance", "every bundle carries Synthea identifiers", all(
        any((i.get("system") or "").startswith("https://github.com/synthetichealth/synthea") for e in r.resources.get("Encounter", [])
            for i in e.get("identifier", [])) for r in records if r.resources.get("Encounter")), "Encounter.identifier.system")
    dangling, before_birth, bad_period, enc_ref = [], [], [], []
    bad_units, non_finite, no_value = 0, 0, 0
    currencies, payer_status_words = set(), 0
    for rec in records:
        enc_ids = {e.get("id") for e in rec.resources.get("Encounter", [])}
        for rtype, items in rec.resources.items():
            for r in items:
                ref = fm._ref_patient(r)
                if rtype not in ("Claim", "ExplanationOfBenefit", "Coverage") and not fm.same_patient(ref, rec.patient_id):
                    dangling.append(f"{rtype}/{r.get('id')}")
                e = (r.get("encounter") or {}).get("reference", "")
                if e and e.split(":")[-1].split("/")[-1] not in enc_ids:
                    enc_ref.append(f"{rtype}/{r.get('id')}")
        for e in rec.resources.get("Encounter", []):
            start, end = fm.parse_time((e.get("period") or {}).get("start")), fm.parse_time((e.get("period") or {}).get("end"))
            if start is None or (end is not None and end < start):
                bad_period.append(e.get("id"))
            elif start.date() < rec.birth_date:
                before_birth.append(e.get("id"))
        for o in rec.resources.get("Observation", []):
            q = o.get("valueQuantity")
            if q is None:
                no_value += 1
                continue
            v = q.get("value")
            if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
                non_finite += 1
            if q.get("system") != UCUM or not q.get("code"):
                bad_units += 1
        for c in rec.resources.get("Claim", []):
            cur = ((c.get("total") or {}).get("currency"))
            if cur:
                currencies.add(cur)
    _c(out, "referential", "every resource references its own bundle's Patient", not dangling, dangling[:5])
    _c(out, "referential", "every encounter reference resolves within the bundle", not enc_ref, enc_ref[:5])
    _c(out, "consistency", "encounter periods are well formed (start present, end >= start)", not bad_period, bad_period[:5])
    _c(out, "consistency", "no encounter before the patient's birth", not before_birth, before_birth[:5])
    _c(out, "units", "Observation quantities use UCUM units", bad_units == 0, f"{bad_units} non-UCUM")
    _c(out, "values", "Observation quantity values are finite numbers", non_finite == 0, f"{non_finite} invalid")
    _c(out, "currency", "Synthea claims are in USD (never mapped to an INR field)", currencies <= {"USD"}, sorted(currencies))
    _c(out, "duplicates", "no duplicate resource ids across bundles", not any("duplicate" in p for p in problems))
    out_stats = {"patients": len(records), "observations_without_quantity": no_value, **stats}
    return out, out_stats


# ---------------------------------------------------------------------------------------------------------------- source
def validate_source(hospital_id: str, source_path, as_of=operational.AS_OF) -> list:
    out, stage = [], operational.stages(hospital_id)
    cfg = build.manifest_for(hospital_id)
    con = sqlite3.connect(f"{Path(source_path).resolve().as_uri()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        meta = {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM source_meta")}
        _c(out, "provenance", "source is marked synthetic, schema 1, for this hospital",
           meta.get("synthetic") == "true" and meta.get("schema_version") == ss.SCHEMA_VERSION and meta.get("hospital_id") == hospital_id, meta)
        links = {r["asknone_patient_id"]: r["source_patient_ref"] for r in con.execute("SELECT * FROM patient_links")}
        _c(out, "referential", "every demo patient is linked exactly once", set(links) == set(stage)
           and len(set(links.values())) == len(links), sorted(links))
        fhir_domains = [d for d, p in cfg.data_domains.items() if p.adapter == "synthea_fhir_r4"]
        if fhir_domains:
            pats = {r[0] for r in con.execute("SELECT DISTINCT patient_ref FROM fhir_resources")}
            _c(out, "referential", "every FHIR-linked patient has resources in the source", all(v in pats for v in links.values()))
            mismatched = []
            for r in con.execute("SELECT resource_type, resource_id, patient_ref, json FROM fhir_resources"):
                body = json.loads(r["json"])
                owner = f"Patient/{body['id']}" if r["resource_type"] == "Patient" else fm._ref_patient(body)
                if not fm.same_patient(owner, r["patient_ref"].split("/", 1)[1]):
                    mismatched.append(f"{r['resource_type']}/{r['resource_id']}")
            _c(out, "isolation", "every FHIR resource's subject matches the patient it is filed under", not mismatched, mismatched[:5])
            if hospital_id in manifests.HOSTED:
                _curated(out, con, meta, links, as_of)
            else:
                ages = build.demo_ages()
                gaps = {}
                births = {}
                for r in con.execute("SELECT resource_id, json FROM fhir_resources WHERE resource_type='Patient'"):
                    births[r[0]] = json.loads(r[1]).get("birthDate")
                report = json.loads(Path(source_path).with_suffix(".report.json").read_text(encoding="utf-8")) \
                    if Path(source_path).with_suffix(".report.json").is_file() else {}
                for pid, info in (report.get("links") or {}).items():
                    gaps[pid] = abs(info["synthea_age"] - ages[pid])
                _c(out, "consistency", f"linked ages agree within {build.TOLERANCE_YEARS} years", gaps and max(gaps.values()) <= build.TOLERANCE_YEARS, gaps)
            origins = dict(con.execute("SELECT origin, COUNT(*) FROM fhir_resources GROUP BY origin").fetchall())
            _c(out, "provenance", "FHIR resources are labelled by origin (synthea | asknone_ops)", set(origins) <= {"synthea", "asknone_ops"}, origins)
            tagged = all("asknone_ops" in r[0] for r in con.execute("SELECT json FROM fhir_resources WHERE origin='asknone_ops'"))
            _c(out, "provenance", "AskNone-generated FHIR resources carry the asknone_ops tag", tagged)
            inprog = [r[0] for r in con.execute("""SELECT f.patient_ref FROM fhir_resources f WHERE resource_type='Encounter'
                AND json LIKE '%"status":"in-progress"%'""")]
            inv = {v: k for k, v in links.items()}
            stages = [stage.get(inv.get(ref)) for ref in inprog]
            _c(out, "admission", "a current (in-progress) admission exists only for stages 6-7", all(s in (6, 7) for s in stages), stages)
        # ops facts
        rows = con.execute("SELECT * FROM ops_facts").fetchall()
        bad, money_units, conflicts, seen = [], [], [], {}
        for r in rows:
            try:
                ss.check_value(r["field"], json.loads(r["value_json"]), r["unit"])
            except (ValueError, TypeError, KeyError) as exc:
                bad.append(f"{r['asknone_patient_id']}/{r['field']}: {exc}")
            if r["field"].endswith("_inr") and r["unit"] != "INR":
                money_units.append(r["field"])
            spec = DOMAIN_FIELDS.get(r["domain"], {"columns": (), "facts": ()})
            if r["field"] not in (*spec["columns"], *spec["facts"]):
                bad.append(f"{r['field']} filed under {r['domain']}")
            key = (r["asknone_patient_id"], r["domain"], r["field"])
            if key in seen and seen[key] != r["value_json"]:
                conflicts.append(key)
            seen[key] = r["value_json"]
        _c(out, "values", "every operational fact passes the port's type and range rules", not bad, bad[:5])
        _c(out, "units", "every money field is in INR", not money_units, money_units[:5])
        _c(out, "duplicates", "no conflicting duplicate facts", not conflicts, conflicts[:5])
        served = {d: p.adapter for d, p in cfg.data_domains.items() if p.adapter in build.SYNTHETIC_ADAPTERS}
        feeds = {(r["domain"], r["adapter"]) for r in con.execute("SELECT domain, adapter FROM feeds")}
        _c(out, "referential", "a feed exists for every domain the manifest serves from a synthetic source",
           feeds == set(served.items()), sorted(feeds ^ set(served.items())))
        stray = {r["domain"] for r in rows} - {d for d, a in served.items() if a == "synthetic_ops"}
        _c(out, "referential", "no operational facts for domains this hospital does not serve from synthetic_ops", not stray, stray)
        ins = [json.loads(r["value_json"]) for r in rows if r["domain"] == "insurance" and r["field"] in ("insurance_status", "insurance_detail")]
        _c(out, "insurance_vs_billing", "insurance facts carry no money figures (status is not a bill)",
           not any(w in str(v) for v in ins for w in MONEY_WORDS), len(ins))
        payer = [v for v in ins if any(w in str(v).lower() for w in ("medicare", "medicaid", "government", "private", "self-pay"))]
        _c(out, "insurance_vs_billing", "insurance status is a workflow status, never a payer category", not payer, payer[:3])
        bed_stage = [(r["asknone_patient_id"], stage[r["asknone_patient_id"]]) for r in rows if r["field"] == "bed_note"]
        _c(out, "admission", "bed facts exist only for stages 5-7", all(s in (5, 6, 7) for _, s in bed_stage), bed_stage)
        final = [r["asknone_patient_id"] for r in rows if r["field"] == "bill_note" and "Final bill issued" in r["value_json"]]
        _c(out, "admission", "a final bill exists only after discharge (stage 8)", all(stage[p] == 8 for p in final), final)
        # freshness at as_of under the manifest's limits
        fresh, stale = [], []
        for (pid, domain), times in _times_by(rows).items():
            limit = cfg.domain(domain).max_age_minutes
            oldest = min(fm.parse_time(t) for t in times)
            (stale if limit and as_of - oldest > timedelta(minutes=limit) else fresh).append(f"{pid}/{domain}")
        future = [r["field"] for r in rows if fm.parse_time(r["observed_at"]) > as_of]
        _c(out, "freshness", "no observation time is in the future of the environment's clock", not future, future[:5])
        _c(out, "freshness", "freshness classified for every (patient, domain)", True, f"fresh={len(fresh)} stale={sorted(stale)}")
        if hospital_id.startswith("hospital-a"):
            _c(out, "freshness", "the planned stale edge case is present (PT-1003 billing)", "PT-1003/billing" in stale, stale)
    finally:
        con.close()
    return out


def _curated(out, con, meta, links, as_of):
    """The hosted demo's Synthea-backed records (ADR-021): complete, linked, in the past, and free of content that may not be shown."""
    cohort = curate.load_cohort()
    _c(out, "provenance", "built from the dataset the patients were chosen from", meta.get("synthea_dataset_id") == cohort["dataset_id"], meta.get("synthea_dataset_id"))
    rows = [(r["patient_ref"], json.loads(r["json"])) for r in con.execute("SELECT patient_ref, json FROM fhir_resources WHERE origin='synthea'")]
    people = {ref for ref, b in rows if b["resourceType"] == "Patient"}
    _c(out, "referential", "every patient has one Synthea patient record and at least one encounter",
       people == set(links.values()) == {ref for ref, b in rows if b["resourceType"] == "Encounter"}, len(people))
    have = {(ref, f"{b['resourceType']}/{b['id']}") for ref, b in rows}
    lost = [b["id"] for ref, b in rows for x in [b.get("encounter"), *(b.get("result") or [])] if x and (ref, x["reference"]) not in have]
    _c(out, "referential", "every encounter and result link stays inside the same patient's record", not lost, lost[:5])
    births = {ref: b["birthDate"] for ref, b in rows if b["resourceType"] == "Patient"}
    dated = [(ref, b["id"], fm.parse_time(t)) for ref, b in rows for t in ((b.get("period") or {}).get("start"), b.get("onsetDateTime"), b.get("authoredOn"),
             b.get("effectiveDateTime"), b.get("occurrenceDateTime"), (b.get("performedPeriod") or {}).get("start")) if t]
    odd = [i for ref, i, t in dated if t is None or t > as_of or t.date().isoformat() < births.get(ref, "")]
    _c(out, "consistency", "no clinical record is dated in the future or before birth", not odd, odd[:5])
    text = "\n".join(json.dumps(b) for _ref, b in rows).lower()
    found = [w for w in public_demo.NOT_SHOWN if w in text]
    _c(out, "licence", "no SNOMED CT, ICD-10 or ADA content, identifiers, addresses, providers or costs", not found, found)


def _times_by(rows):
    out = {}
    for r in rows:
        out.setdefault((r["asknone_patient_id"], r["domain"]), []).append(r["observed_at"])
    return out


# ---------------------------------------------------------------------------------------------------------------- staffing
def validate_staffing(hospital_id: str, directory=None, shifts=None) -> list:
    out = []
    cfg = build.manifest_for(hospital_id)
    directory = directory or json.loads(manifests.path_for(hospital_id).with_name("staff_directory.json").read_text(encoding="utf-8"))
    shifts = operational.roster(hospital_id, directory) if shifts is None else shifts
    _c(out, "staff", "directory validates against the manifest", not staff_directory.validate(directory, cfg),
       staff_directory.validate(directory, cfg)[:3])
    _c(out, "staff", "the committed directory equals the generator's output", directory == operational.staff_directory(hospital_id))
    teams = {t for s in directory["staff"] for t in s["teams"]}
    _c(out, "staff", "every manifest team has at least one member", set(cfg.teams) <= teams, sorted(set(cfg.teams) - teams))
    eds = {s["staff_id"] for s in directory["staff"] if "config_editor" in s["roles"]}
    aps = {s["staff_id"] for s in directory["staff"] if "config_approver" in s["roles"]}
    _c(out, "staff", "config editor and approver are different people (four eyes)", eds and aps and not eds & aps)
    members = {}
    for s in directory["staff"]:
        for t in s["teams"]:
            members.setdefault(t, set()).add(s["staff_id"])
    wrong = [x for x in shifts if x["staff_id"] not in members.get(x["team"], set())]
    _c(out, "roster", "every shift is held by a member of its team", not wrong, wrong[:3])
    long_ = [x for x in shifts if not (fm.parse_time(x["starts_at"]) < fm.parse_time(x["ends_at"]) <= fm.parse_time(x["starts_at"]) + timedelta(hours=24))]
    _c(out, "roster", "every shift lasts more than 0 and at most 24 hours", not long_, long_[:3])
    dup = {}
    for x in shifts:
        k = (x["team"], x["starts_at"], x["role"])
        dup[k] = dup.get(k, 0) + 1
    _c(out, "roster", "one person per (team, shift, role)", all(v == 1 for v in dup.values()))
    # coverage across the middle day, hour by hour (IST)
    day = operational.AS_OF.replace(hour=0, minute=0)
    gaps = {}
    for team in cfg.teams:
        for h in range(24):
            t = day + timedelta(hours=h, minutes=30)
            on = [x for x in shifts if x["team"] == team and fm.parse_time(x["starts_at"]) <= t < fm.parse_time(x["ends_at"])]
            if not any(x["role"] == "primary" for x in on):
                gaps.setdefault(team, []).append(h)
    pattern = {t: operational.STAFFING[hospital_id][t][2] for t in operational.STAFFING[hospital_id]}
    round_clock = [t for t, p in pattern.items() if p.startswith(("two_shift", "three_shift"))]
    _c(out, "roster", "24x7 teams have a primary on duty every hour (shift transitions leave no gap)",
       not any(t in gaps for t in round_clock), {t: gaps[t] for t in round_clock if t in gaps})
    _c(out, "roster", "office-hours teams are uncovered at night, as designed (unstaffed path exercised)",
       all(t in gaps for t, p in pattern.items() if p.startswith("office")), sorted(t for t in gaps))
    backups = {x["team"] for x in shifts if x["role"] == "backup"}
    _c(out, "roster", "teams with two or more members have a backup on day shifts",
       all(t in backups for t, (n, _r, p) in operational.STAFFING[hospital_id].items() if n >= 2 and "primary_only" not in p
           and p != "two_shift"), sorted(backups))
    return out
