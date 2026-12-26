"""Build and check the AskNone synthetic hospital environment (ADR-015, SYNTHETIC_ENVIRONMENT.md). Synthetic data only.

    .venv\\Scripts\\python scripts\\build_synthetic_env.py all            fetch + generate + build + validate + scenarios
    .venv\\Scripts\\python scripts\\build_synthetic_env.py fetch          download the pinned Synthea jar (checksum-verified)
    .venv\\Scripts\\python scripts\\build_synthetic_env.py generate [--compare]   run Synthea; --compare re-runs and reports drift
    .venv\\Scripts\\python scripts\\build_synthetic_env.py manifests      rewrite the two hospital manifests and staff directories
    .venv\\Scripts\\python scripts\\build_synthetic_env.py build [--hospital H]   build data/synthetic/sources/<hospital>.sqlite
    .venv\\Scripts\\python scripts\\build_synthetic_env.py validate       data-quality checks (counts only)
    .venv\\Scripts\\python scripts\\build_synthetic_env.py scenarios      run the end-to-end journey scenarios
    .venv\\Scripts\\python scripts\\build_synthetic_env.py prepare-db --hospital hospital-b-advanced --db scratch_b.db
                                    a scratch app database for `streamlit run app.py` (prints the environment to set);
                                    on simulation time from the environment's AS_OF by default (--clock real to opt out, ADR-016)

Needs Java 17+ for fetch/generate only. Writes only under data/synthetic/ and tools/synthea/ (both git-ignored), except
`manifests`, which rewrites committed config files. Exit code 1 if any check or scenario fails.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from synthetic_env import build, environment, manifests, operational, scenarios, synthea, validate  # noqa: E402

HOSPITALS = tuple(manifests.HOSPITALS)
ALL = (*HOSPITALS, *manifests.HOSTED)                     # with the hosted demo's hospital (ADR-021)
REPORT = ROOT / "data" / "synthetic" / "validation_report.json"


def fhir_dir(pin):
    return synthea.OUT_ROOT / pin["dataset_id"] / "fhir"


def cmd_generate(pin, compare):
    out = synthea.generate(pin)
    print(f"Synthea {pin['synthea']['version']} -> {out}")
    if compare:
        again = synthea.generate(pin, out_root=ROOT / "data" / "synthetic" / "synthea_rerun")
        r = synthea.compare_runs(out, again)
        print(json.dumps({k: (len(v) if k != "different" else v) for k, v in r.items() if k != "excluded"}, indent=1))
        return r
    return None


def cmd_build(pin, hospitals):
    reports = {}
    for h in hospitals:
        r = build.build_source(h, fhir_dir=fhir_dir(pin), synthea_pin=pin)
        reports[h] = r
        print(f"{h}: {r['counts']} digest {r['content_digest'][:16]} unmatched={r['unmatched']}")
        if "curation" in r:
            print("   kept:", json.dumps(r["curation"]["kept"]), "\n   left out:", json.dumps(r["curation"]["left_out"]))
    return reports


def _print_checks(title, checks):
    bad = [c for c in checks if not c.ok]
    print(f"{title}: {len(checks) - len(bad)}/{len(checks)} checks passed")
    for c in bad:
        print(f"   FAILED [{c.category}] {c.name}: {c.detail}")
    return bad


def cmd_validate(pin, hospitals):
    results, failed = {}, 0
    syn, stats = validate.validate_synthea(fhir_dir(pin))
    failed += len(_print_checks("synthea", syn))
    results["synthea"] = {"stats": stats, "checks": [c.__dict__ for c in syn]}
    for h in hospitals:
        for name, checks in (("source", validate.validate_source(h, build.OUT_DIR / f"{h}.sqlite")), ("staffing", validate.validate_staffing(h))):
            failed += len(_print_checks(f"{h} {name}", checks))
            results[f"{h}/{name}"] = [c.__dict__ for c in checks]
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    return failed


def cmd_scenarios():
    res = scenarios.run_all({h: build.OUT_DIR / f"{h}.sqlite" for h in HOSPITALS})
    failed = 0
    for name, steps in res.items():
        bad = [s for s in steps if not s.ok]
        failed += len(bad)
        print(f"{name}: {len(steps) - len(bad)}/{len(steps)} steps passed")
        for s in bad:
            print(f"   FAILED {s.name}: {s.detail}")
    return failed


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["all", "fetch", "generate", "manifests", "build", "validate", "scenarios", "prepare-db"])
    ap.add_argument("--compare", action="store_true", help="generate: run Synthea twice and report differences")
    ap.add_argument("--hospital", choices=ALL, help="prepare-db: the hospital; build, validate: only this one (default: all)")
    ap.add_argument("--db", help="prepare-db: scratch database path (never data/asknone_demo.db)")
    ap.add_argument("--clock", choices=["simulated", "real"], default="simulated",
                    help="prepare-db: run the demo on simulation time starting at --sim-start (default), or on the real clock, "
                         "where the snapshot goes stale as real time passes (ADR-016)")
    ap.add_argument("--sim-start", help="prepare-db: simulation start, ISO 8601 with offset (default: the environment's AS_OF, "
                                        f"{operational.AS_OF.isoformat()})")
    ap.add_argument("--workload-days", type=int, default=0,
                    help="prepare-db: also write N days of SYNTHETIC request history before the environment's now, through the real "
                         "workflow (Insights demonstration; default 0 = none)")
    ap.add_argument("--source", help="prepare-db: the synthetic source to serve (default: the built source; pass a private copy "
                                     "if the run will simulate feed changes)")
    a = ap.parse_args(argv)
    pin = synthea.load_pin()
    chosen, failed = (a.hospital,) if a.hospital else ALL, 0
    if a.command in ("fetch", "all"):
        print("jar:", synthea.fetch(pin))
    if a.command in ("generate", "all"):
        cmd_generate(pin, a.compare or a.command == "all")
    if a.command == "manifests":
        for p in manifests.write_all():
            print("wrote", p)
        for h in ALL:
            p = manifests.path_for(h).with_name("staff_directory.json")
            p.write_text(json.dumps(operational.staff_directory(h), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print("wrote", p)
    if a.command in ("build", "all"):
        cmd_build(pin, chosen)
    if a.command in ("validate", "all"):
        failed += cmd_validate(pin, chosen)
    if a.command in ("scenarios", "all"):
        failed += cmd_scenarios()
    if a.command == "prepare-db":
        if not (a.hospital and a.db):
            ap.error("prepare-db needs --hospital and --db")
        import os
        from datetime import datetime
        from asknone_hospital import clock
        src = Path(a.source).resolve() if a.source else build.OUT_DIR / f"{a.hospital}.sqlite"
        spec = None
        if a.clock == "simulated":
            start = datetime.fromisoformat(a.sim_start) if a.sim_start else operational.AS_OF
            spec = clock.simulation_spec(start)
            os.environ[clock.ENV] = spec            # the scratch database is bound to the simulated timeline (Store.bind_timeline)
        else:
            os.environ.pop(clock.ENV, None)
        env = environment.prepare(a.hospital, a.db, src)
        if a.workload_days:
            from synthetic_env import workload
            print("Synthetic workload:", workload.generate(env, a.workload_days))
        print("Prepared. Run the app with:")
        print(f'  $env:ASKNONE_DB_PATH = "{Path(a.db).resolve()}"')
        print(f'  $env:ASKNONE_HOSPITAL_CONFIG = "{manifests.path_for(a.hospital)}"')
        print(f'  $env:ASKNONE_SYNTHETIC_SOURCE_DB = "{src}"')
        if spec:
            print(f'  $env:{clock.ENV} = "{spec}"      # simulation time; keep the same value for every process on this database')
        # Set explicitly so the repository .env (loaded at start-up, never overriding a set variable) cannot change them: Claude ON with
        # the credential from .env or `ant auth login`; invented hospital mock answers OFF (they are not this hospital's data).
        print('  $env:ASKNONE_USE_LLM = "1"      # Claude on (synthetic data only); credentials: ANTHROPIC_API_KEY in .env, or `ant auth login`')
        print('  $env:ASKNONE_DEMO = "0"         # no invented hospital answers: missing information is stated as missing')
        print("  .venv\\Scripts\\python -m streamlit run app.py")
        if spec:
            print(f"Note: the source's facts were observed around {operational.AS_OF.isoformat()}. On simulation time they go stale when the "
                  "SIMULATION clock passes each domain's freshness limit (stated as 'not available' and routed to staff), so start the demo "
                  "soon after preparing. That is the designed behaviour.")
        else:
            print(f"Note: the source's clock is {operational.AS_OF.isoformat()}; domains with a freshness limit read as stale once the real "
                  "clock is past it (stated as 'not available' and routed to staff). That is the designed behaviour.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
