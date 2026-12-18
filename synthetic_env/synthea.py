"""Synthea fetch + generate (ADR-015). Dataset tooling only: the AskNone app never imports this package.

    fetch(pin)     download the pinned jar into tools/synthea/ and verify its SHA-256 against the pin (refuse on mismatch)
    generate(pin)  run the jar with the pinned seed, clinician seed, reference date, population, state and config into
                   data/synthetic/synthea/<dataset_id>/ and write run_manifest.json (inputs, Java version, output checksums)

Synthea documents no determinism guarantee. We record SHA-256 checksums of every output file so a re-run can be compared and
drift is REPORTED (compare_runs), never assumed away.
"""
import hashlib
import json
import shutil
import subprocess
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PIN_PATH = Path(__file__).resolve().parent / "synthea_pin.json"
JAR_DIR = ROOT / "tools" / "synthea"
OUT_ROOT = ROOT / "data" / "synthetic" / "synthea"


def load_pin(path=PIN_PATH) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def jar_path(pin) -> Path:
    return JAR_DIR / "synthea-with-dependencies.jar"


def fetch(pin, force=False) -> Path:
    jar = jar_path(pin)
    want = pin["synthea"]["jar_sha256"]
    if jar.is_file() and not force:
        got = sha256_file(jar)
        if got != want:
            raise RuntimeError(f"existing jar has SHA-256 {got}, pin says {want}: delete it and fetch again")
        return jar
    JAR_DIR.mkdir(parents=True, exist_ok=True)
    part = jar.with_suffix(".jar.part")
    with urllib.request.urlopen(pin["synthea"]["jar_url"], timeout=60) as r, open(part, "wb") as f:   # noqa: S310 (pinned https URL)
        shutil.copyfileobj(r, f)
    got = sha256_file(part)
    if got != want:
        part.unlink()
        raise RuntimeError(f"downloaded jar SHA-256 {got} does not match the pin {want}; nothing was kept")
    part.replace(jar)
    return jar


def command(pin, out_dir: Path) -> list:
    run = pin["run"]
    cmd = ["java", f"-Duser.timezone={run['java_timezone']}", "-jar", str(jar_path(pin)), "-s", str(run["seed"]), "-cs", str(run["clinician_seed"]),
           "-r", run["reference_date"], "-p", str(run["population"]), f"--exporter.baseDirectory={out_dir.as_posix()}/"]
    cmd += [f"--{k}={v}" for k, v in sorted(run["config"].items())]
    cmd.append(run["state"])
    return cmd


def output_checksums(out_dir: Path) -> dict:
    return {p.relative_to(out_dir).as_posix(): sha256_file(p)
            for p in sorted(out_dir.rglob("*")) if p.is_file() and p.name != "run_manifest.json"}


def generate(pin, out_root=OUT_ROOT) -> Path:
    jar = jar_path(pin)
    if not jar.is_file() or sha256_file(jar) != pin["synthea"]["jar_sha256"]:
        raise RuntimeError("the pinned Synthea jar is missing or does not match its checksum: run fetch first")
    out_dir = (Path(out_root) / pin["dataset_id"]).resolve()
    if out_dir.exists():
        shutil.rmtree(out_dir)                         # generated output only; never a source file
    out_dir.mkdir(parents=True)
    java = subprocess.run(["java", "-version"], capture_output=True, text=True).stderr.splitlines()[0:1]
    proc = subprocess.run(command(pin, out_dir), capture_output=True, text=True, cwd=str(out_dir))
    (out_dir / "synthea_stdout.log").write_text(proc.stdout[-200_000:], encoding="utf-8")
    if proc.returncode != 0:
        raise RuntimeError(f"Synthea exited with {proc.returncode}; see {out_dir / 'synthea_stdout.log'}\n{proc.stderr[-2000:]}")
    manifest = {"dataset_id": pin["dataset_id"], "synthea": pin["synthea"]["version"], "jar_sha256": pin["synthea"]["jar_sha256"],
                "run": pin["run"], "java": java, "command": command(pin, Path("<out>"))[4:], "outputs": output_checksums(out_dir)}
    (out_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return out_dir


def _content_digest(path: Path) -> str:
    """CSV: digest of the SORTED rows (Synthea writes CSV rows in thread order, which varies run to run); else the file bytes."""
    if path.suffix == ".csv":
        lines = path.read_text(encoding="utf-8").splitlines()
        return hashlib.sha256("\n".join(lines[:1] + sorted(lines[1:])).encode("utf-8")).hexdigest()
    return sha256_file(path)


def compare_runs(a: Path, b: Path) -> dict:
    """Reproducibility report for two runs of the same pin. Files are compared by content (CSV order-insensitively); the
    metadata/ file (named with a wall-clock timestamp) and logs are excluded and listed as such."""
    def files(root):
        root = Path(root)
        return {p.relative_to(root).as_posix(): p for p in root.rglob("*")
                if p.is_file() and p.name != "run_manifest.json" and not p.name.endswith(".log") and p.parent.name != "metadata"}
    fa, fb = files(a), files(b)
    same = sorted(k for k in set(fa) & set(fb) if _content_digest(fa[k]) == _content_digest(fb[k]))
    return {"identical": same, "different": sorted(k for k in set(fa) & set(fb) if k not in same),
            "only_in_first": sorted(set(fa) - set(fb)), "only_in_second": sorted(set(fb) - set(fa)),
            "excluded": ["metadata/* (wall-clock timestamp in the file name)", "*.log"]}
