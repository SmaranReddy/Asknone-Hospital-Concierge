"""Release gate for a hospital manifest (ADR-008; architecture plan §7, build stage A).

    .venv\\Scripts\\python scripts\\release_gate.py                                    # the bundled demo manifest, development target
    .venv\\Scripts\\python scripts\\release_gate.py --manifest path\\to\\manifest.json --target production --json report.json

Steps:
1. Validate the manifest (schema, cross-references, safety floor).
2. Run the port contract suite against every adapter.
3. Run the conformance scenarios on a throwaway database. The real core runs with synthetic patients only, and the model is off.
4. For --target production only: the manifest must be approved, and no domain may use a synthetic adapter (prototype_record, synthetic_ops, synthea_fhir_r4; ADR-015).

Exit code 0 = every step passed for the target, 1 = blocked, 2 = usage error. Never touches data/asknone_demo.db. Never calls a
model or a network. The report holds no patient data, only check names and short reasons.

This gate checks configuration against the core's invariants. It does NOT do any of these:
- evaluate LLM modes;
- compare against shadow traffic;
- record human approvals (the approval block is self-declared in the manifest);
- validate anything clinically.
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["ASKNONE_USE_LLM"] = "0"          # deterministic: the gate never calls a model
os.environ.pop("ASKNONE_DEMO", None)         # judge the real coordination paths, not demo-mode invented answers
os.environ["ASKNONE_NO_DOTENV"] = "1"

from asknone_hospital import hospital_config, conformance  # noqa: E402


def gate(manifest_path, target="development") -> dict:
    report = {"manifest": str(manifest_path), "target": target, "steps": [], "passed": False}
    try:
        cfg = hospital_config.load(manifest_path)
    except hospital_config.ConfigError as exc:
        report["steps"].append({"step": "manifest_validation", "passed": False, "problems": exc.problems})
        return report
    report.update(hospital_id=cfg.hospital_id, config_version=cfg.config_version, fingerprint=cfg.fingerprint,
                  approval=dict(cfg.approval))
    report["steps"].append({"step": "manifest_validation", "passed": True})
    checks = conformance.run(cfg)
    report["steps"].append({"step": "conformance", "passed": all(c.passed for c in checks),
                            "checks": [{"name": c.name, "passed": c.passed, "detail": c.detail} for c in checks]})
    if target == "production":
        blockers = hospital_config.production_blockers(cfg)
        # Eligibility only: a file cannot authorise itself. Production serves a version only after an authenticated approver signs
        # its fingerprint in the registry (ADR-010); this step says whether the content could be approved for production.
        report["steps"].append({"step": "production_readiness", "passed": not blockers, "problems": blockers,
                                "note": "eligibility for registry approval; the file's approval block is not authorisation"})
    report["passed"] = all(s["passed"] for s in report["steps"])
    return report


def render(report) -> str:
    lines = [f"Release gate: {report['manifest']}  (target: {report['target']})"]
    if "hospital_id" in report:
        lines.append(f"  hospital {report['hospital_id']}  version {report['config_version']}  "
                     f"approval {report['approval'].get('status')}  fingerprint {report['fingerprint'][:16]}")
    for step in report["steps"]:
        lines.append(f"  [{'PASS' if step['passed'] else 'FAIL'}] {step['step']}")
        for p in step.get("problems", []):
            lines.append(f"         - {p}")
        for c in step.get("checks", []):
            lines.append(f"         {'ok  ' if c['passed'] else 'FAIL'} {c['name']}: {c['detail']}")
    lines.append(f"RESULT: {'PASSED' if report['passed'] else 'BLOCKED'}")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--manifest", default=str(hospital_config.DEFAULT_MANIFEST))
    ap.add_argument("--target", choices=("development", "production"), default="development")
    ap.add_argument("--json", help="also write the report as JSON to this path")
    args = ap.parse_args(argv)
    report = gate(args.manifest, args.target)
    print(render(report))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2, ensure_ascii=False)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
