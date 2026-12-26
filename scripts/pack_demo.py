r"""Pack the hosted demo for upload (ADR-020): an allowlist of files, checked, into one .tgz.

    python scripts/pack_demo.py ../asknone-demo.tgz

Only what the image needs is packed: application code, the hosted demo's fictional hospital, and the deployment files. The patient dataset is provided separately (DEPLOYMENT.md). Datasets, databases,
Synthea tooling and output, other hospitals, tests, documents and settings never enter the archive. The checks look at every packed file
again and refuse the whole archive if one looks like data or a secret.
"""
import re
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TREES = ("asknone_hospital", "ui", "static", "prompts", "deploy", "config/hospitals/demo-hospital", "config/hospitals/hospital-cloud-demo")
FILES = ("app.py", "requirements.txt", "Dockerfile", ".dockerignore", ".streamlit/config.toml", "scripts/demo_env.py", "scripts/demo_gate.py", "scripts/demo_loading_page.py",
         "scripts/worker.py", *(f"synthetic_env/{m}.py" for m in ("__init__", "build", "curate", "environment", "fhir_import", "manifests", "operational",
                                                                 "validate", "workload")), "synthetic_env/cohort.json", "synthetic_env/clinical_labels.json")
SKIP = re.compile(r"(^|/)(__pycache__/|\.env$|secrets\.toml$)|\.py[co]$")
DATA = re.compile(r"\.(db|sqlite3?|csv|ndjson|parquet|jar|zip|gz|tgz|pem|key|log)$|\.report\.json$|(^|/)\.env$|hospital-[ab]-", re.I)
SECRET = re.compile(rb"sk-ant-[A-Za-z0-9_-]{16}|BEGIN [A-Z ]*PRIVATE KEY")
RECORDS = re.compile(rb'"resourceType"\s*:|https?://(?:loinc\.org|snomed\.info|www\.nlm\.nih\.gov/research/umls)', re.I)     # in anything but code


def files() -> list:
    out = [ROOT / f for f in FILES]
    for t in TREES:
        out += [p for p in sorted((ROOT / t).rglob("*")) if p.is_file()]
    return sorted({p.relative_to(ROOT).as_posix() for p in out if not SKIP.search(p.relative_to(ROOT).as_posix())})


def problems(names, root=ROOT) -> list:
    bad = [f"{n}: looks like data or a secret" for n in names if DATA.search(n)]
    for n in names:
        body = (root / n).read_bytes()
        if SECRET.search(body) or (not n.endswith(".py") and RECORDS.search(body)):
            bad.append(f"{n}: contains clinical records or a secret")
    return bad


def pack(target) -> list:
    names = files()
    bad = problems(names)
    if bad:
        raise SystemExit("refused:\n  " + "\n  ".join(bad))
    with tarfile.open(target, "w:gz") as tar:
        for n in names:
            info = tar.gettarinfo(str(ROOT / n), arcname=n)
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mode = 0o644
            with open(ROOT / n, "rb") as f:
                tar.addfile(info, f)
    return names


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    packed = pack(sys.argv[1])
    print(f"{len(packed)} files, {Path(sys.argv[1]).stat().st_size / 1e6:.1f} MB: {sys.argv[1]}")
