"""Consistency checks for the AskNone API contract (Phase 1 draft).

Checks the OpenAPI file against itself and against API_REFERENCE.md:
operation metadata, auth/error coverage, idempotency and If-Match wiring,
transition IDs, the endpoint catalogue, the SSE catalogue, the requirements
trace, and validates every example against its schema.

This is contract tooling, not application code. It is not run by the
prototype test suite and needs packages that are not prototype dependencies.
Run it from a separate virtual environment:

    python -m venv <scratch>/oasvenv
    <scratch>/oasvenv/Scripts/python -m pip install openapi-spec-validator pyyaml jsonschema
    <scratch>/oasvenv/Scripts/python openapi/check_contract.py

Exit code 0 means every check passed.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator
from openapi_spec_validator import validate as validate_spec

ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = ROOT / "openapi" / "asknone-api-v1.yaml"
DOC_PATH = ROOT / "API_REFERENCE.md"

METHODS = {"get", "post", "put", "patch", "delete"}
IDEMPOTENCY = {"key-required", "natural", "not-applicable"}
CONCURRENCY = {"if-match", "state-checked", "none"}
PERMISSION_BASES = {
    "anonymous", "patient", "attendant", "enquirer", "staff", "team_lead", "supervisor",
    "doctor", "care_navigator", "patient_relations", "ward_nurse",
}
PERMISSION_SUFFIXES = {
    "own", "view_status", "view_billing", "view_clinical_updates", "message", "view_conversations", "manage_followups",
    "team_queue", "owner", "offered", "collaborator", "escalation_contact", "via_issue",
    "non_clinical_kinds", "self", "break_glass",
}
AUTH_OPS = {"startOtp", "verifyOtp", "logout"}
TIMESTAMP_NAME_EXCEPTIONS = {"since", "until", "valid_until", "as_of", "at"}  # API_REFERENCE.md §2
NON_PERSON_NAMES = {"AskNone assistant", "AskNone"}

failures: list[str] = []


def fail(msg: str) -> None:
    failures.append(msg)


def resolve(doc: dict, node):
    while isinstance(node, dict) and "$ref" in node:
        ref = node["$ref"]
        if not ref.startswith("#/"):
            fail(f"non-local $ref {ref}")
            return {}
        cur = doc
        for part in ref[2:].split("/"):
            if part not in cur:
                fail(f"unresolved $ref {ref}")
                return {}
            cur = cur[part]
        node = cur
    return node


def all_refs(node, out: list[str]) -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "$ref" and isinstance(v, str):
                out.append(v)
            else:
                all_refs(v, out)
    elif isinstance(node, list):
        for v in node:
            all_refs(v, out)


def md_table_rows(text: str, heading: str) -> list[list[str]]:
    """Return the cells of every table row under a markdown heading (until the next heading)."""
    start = text.index(heading)
    nxt = re.search(r"\n#{2,3} ", text[start + len(heading):])
    section = text[start: start + len(heading) + (nxt.start() if nxt else len(text))]
    rows = []
    for line in section.splitlines():
        if line.startswith("|") and not re.match(r"^\|[\s\-|]+\|$", line):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
    return rows[1:]  # drop header


def main() -> int:
    raw = SPEC_PATH.read_text(encoding="utf-8")
    doc = yaml.safe_load(raw)
    md = DOC_PATH.read_text(encoding="utf-8")

    # 1. Structural validation against the OpenAPI 3.1 meta-schema.
    try:
        validate_spec(doc)
    except Exception as exc:  # noqa: BLE001
        fail(f"openapi-spec-validator: {exc}")

    # 2. Every $ref resolves.
    refs: list[str] = []
    all_refs(doc, refs)
    for r in set(refs):
        resolve(doc, {"$ref": r})

    components = doc["components"]
    ops = {}
    for path, item in doc["paths"].items():
        path_params = [resolve(doc, p) for p in item.get("parameters", [])]
        for method, op in item.items():
            if method not in METHODS:
                continue
            oid = op.get("operationId")
            if not oid:
                fail(f"{method.upper()} {path}: missing operationId")
                continue
            if oid in ops:
                fail(f"duplicate operationId {oid}")
            params = path_params + [resolve(doc, p) for p in op.get("parameters", [])]
            ops[oid] = {"method": method, "path": path, "op": op, "params": params}

    # 3. Per-operation metadata and response coverage.
    for oid, info in ops.items():
        op, method, path, params = info["op"], info["method"], info["path"], info["params"]
        where = f"{oid} ({method.upper()} {path})"
        perms = op.get("x-permissions")
        if not perms:
            fail(f"{where}: missing x-permissions")
            perms = []
        for token in perms:
            parts = token.split(":")
            if parts[0] not in PERMISSION_BASES or any(p not in PERMISSION_SUFFIXES for p in parts[1:]):
                fail(f"{where}: undocumented permission token {token!r}")
        idem = op.get("x-idempotency")
        conc = op.get("x-concurrency")
        if idem not in IDEMPOTENCY:
            fail(f"{where}: bad x-idempotency {idem!r}")
        if conc not in CONCURRENCY:
            fail(f"{where}: bad x-concurrency {conc!r}")

        security = op.get("security", doc.get("security"))
        anonymous = security == []
        if anonymous != (perms == ["anonymous"]):
            fail(f"{where}: security [] must match x-permissions [anonymous]")

        responses = {str(k): v for k, v in op["responses"].items()}
        names = {p["name"] for p in params}
        has_body = "requestBody" in op
        has_query = any(p["in"] == "query" for p in params)
        has_path = any(p["in"] == "path" for p in params)

        if "429" not in responses:
            fail(f"{where}: missing 429")
        if not anonymous and "401" not in responses:
            fail(f"{where}: missing 401")
        if has_path and "404" not in responses:
            fail(f"{where}: has path parameters but no 404")
        if (has_body or has_query) and "422" not in responses:
            fail(f"{where}: has body/query but no 422")
        if not any(c.startswith(("2", "3")) for c in responses):
            fail(f"{where}: no success response")
        # Decision D2: the staff dashboard authenticates only with the staff session cookie.
        if path.startswith("/staff/") and not anonymous and security != [{"staffSession": []}]:
            fail(f"{where}: staff operation must use only staffSession, found {security}")
        if not path.startswith("/staff/") and security and any("staffSession" in s for s in security):
            fail(f"{where}: patient-side operation accepts the staff session")
        for code, resp in responses.items():
            if code.startswith(("4", "5")):
                r = resolve(doc, resp)
                if "application/problem+json" not in r.get("content", {}):
                    fail(f"{where}: {code} is not application/problem+json")

        if idem == "key-required":
            if method != "post":
                fail(f"{where}: key-required on non-POST")
            if "Idempotency-Key" not in names:
                fail(f"{where}: key-required but no Idempotency-Key parameter")
            if "400" not in responses:
                fail(f"{where}: key-required but no 400 (missing key)")
        else:
            if "Idempotency-Key" in names:
                fail(f"{where}: Idempotency-Key parameter without key-required")
        if method == "post" and oid not in AUTH_OPS and idem == "not-applicable":
            fail(f"{where}: POST mutation must be key-required or natural")
        if method == "get" and idem != "not-applicable":
            fail(f"{where}: GET must be not-applicable")

        if conc == "if-match":
            for need in ("412", "428"):
                if need not in responses:
                    fail(f"{where}: if-match but no {need}")
            if "If-Match" not in names:
                fail(f"{where}: if-match but no If-Match parameter")
        elif "If-Match" in names:
            fail(f"{where}: If-Match parameter but x-concurrency is {conc}")
        if conc in ("if-match", "state-checked") and "409" not in responses:
            fail(f"{where}: {conc} but no 409")

        if method != "get" and not anonymous and "X-CSRF-Token" not in names:
            fail(f"{where}: unsafe method without X-CSRF-Token parameter")

    # 4. Transition IDs: YAML x-transitions <-> API_REFERENCE.md §6.4.
    t_rows = md_table_rows(md, "### 6.4 Transition table")
    md_trans = {}
    for row in t_rows:
        tid, endpoint = row[0], row[4]
        md_trans[tid] = endpoint
    expected_ids = {f"T{i}" for i in range(1, 21)}
    if set(md_trans) != expected_ids:
        fail(f"§6.4 transition IDs {sorted(md_trans)} != T1..T20")
    yaml_trans: dict[str, list[str]] = {}
    for oid, info in ops.items():
        for tid in info["op"].get("x-transitions", []):
            yaml_trans.setdefault(tid, []).append(oid)
            if tid not in md_trans:
                fail(f"{oid}: x-transitions {tid} not in §6.4")
                continue
            norm_path = re.sub(r"\{[^}]+\}", "{}", info["path"])
            md_paths = [re.sub(r"\{[^}]+\}", "{}", p) for p in re.findall(r"`(?:POST|DELETE|POST/DELETE) ([^`]+)`", md_trans[tid])]
            md_paths = [p.replace("…", "") for p in md_paths]
            if not any(norm_path.startswith(p.rstrip("/")) for p in md_paths):
                fail(f"{oid}: path {info['path']} not listed for {tid} in §6.4 ({md_trans[tid]})")
    for tid, endpoint in md_trans.items():
        if "`" in endpoint and tid not in yaml_trans:
            fail(f"§6.4 {tid} names an endpoint but no operation declares it")
        if "none (worker)" in endpoint and tid in yaml_trans:
            fail(f"§6.4 {tid} is worker-only but operations declare it: {yaml_trans[tid]}")
    f_rows = md_table_rows(md, "### 6.5 Forbidden transitions and actions")
    f_ids = [r[0] for r in f_rows]
    if f_ids != [f"F{i}" for i in range(1, len(f_ids) + 1)] or len(f_ids) < 10:
        fail(f"§6.5 forbidden list malformed: {f_ids}")

    # 5. Endpoint catalogue §10 <-> YAML.
    cat_rows = md_table_rows(md, "## 10. Endpoint catalogue")
    cat = {}
    for row in cat_rows:
        method, path, oid = row[0].strip("`"), row[1].strip("`"), row[2].strip("`")
        cat[oid] = (method.lower(), path)
    for oid, info in ops.items():
        if oid not in cat:
            fail(f"§10 catalogue missing {oid}")
        elif cat[oid] != (info["method"], info["path"]):
            fail(f"§10 catalogue {oid} says {cat[oid]}, YAML has {(info['method'], info['path'])}")
        else:
            row = next(r for r in cat_rows if r[2].strip("`") == oid)
            idem_md, conc_md = row[4], row[5]
            idem = info["op"]["x-idempotency"]
            if (idem == "key-required") != idem_md.startswith("Key"):
                fail(f"§10 {oid}: idempotency column {idem_md!r} vs {idem}")
            if (info["op"]["x-concurrency"] == "if-match") != conc_md.startswith("If-Match"):
                fail(f"§10 {oid}: concurrency column {conc_md!r} vs {info['op']['x-concurrency']}")
    for oid in cat:
        if oid not in ops:
            fail(f"§10 catalogue lists unknown operation {oid}")

    # 6. SSE catalogue §7 <-> x-sse-events, and event schemas.
    sse_rows = md_table_rows(md, "**Event catalogue**")
    md_events = {}
    for row in sse_rows:
        name = row[0].strip("`")
        md_events[name] = {s.strip() for s in row[1].split(",")}
    for oid, stream in (("streamPatientEvents", "patient"), ("streamStaffEvents", "staff")):
        declared = ops[oid]["op"].get("x-sse-events", {})
        documented = {n for n, s in md_events.items() if stream in s}
        if set(declared) != documented:
            fail(f"{oid}: x-sse-events {sorted(declared)} != §7 {sorted(documented)}")
        for name, ref in declared.items():
            schema = resolve(doc, {"$ref": ref})
            consts = [
                part.get("properties", {}).get("type", {}).get("const")
                for part in schema.get("allOf", [])
            ]
            if name not in consts:
                fail(f"{ref}: type const does not equal event name {name}")

    # 7. Requirements trace §13: every PP and stage maps to something real.
    trace = md_table_rows(md, "## 13. Requirements trace")
    keys = [r[0].split()[0] for r in trace]
    for want in [f"PP{i}" for i in range(1, 11)] + [f"S{i}" for i in range(1, 9)]:
        if want not in keys:
            fail(f"§13 trace missing {want}")
    for row in trace:
        cited = set(re.findall(r"`([A-Za-z]+)`", row[1])) & set(ops)
        tids = re.findall(r"\bT\d+\b|§6\.\d", row[1])
        if not cited and not tids:
            fail(f"§13 {row[0]}: no operation or transition cited")

    # 8. Every example validates against its schema.
    def check_example(where: str, schema: dict, value) -> None:
        root = dict(schema)
        root["components"] = components
        validator = Draft202012Validator(root)
        errs = sorted(validator.iter_errors(value), key=lambda e: list(e.path))
        for e in errs[:3]:
            fail(f"example {where}: {'/'.join(map(str, e.path))}: {e.message}")

    validations = 0
    distinct: set[str] = set()  # one entry per example definition, however often it is reused
    sse_seen: set[str] = set()
    for oid, info in ops.items():
        op = info["op"]
        bodies = []
        if "requestBody" in op:
            bodies.append(("request", op["requestBody"]))
        for code, resp in op["responses"].items():
            bodies.append((str(code), resp))
        for label, body_ref in bodies:
            body = resolve(doc, body_ref)
            body_key = body_ref["$ref"] if "$ref" in body_ref else f"{oid}:{label}"
            for mtype, media in body.get("content", {}).items():
                exs = media.get("examples", {})
                if label.startswith("2") and not exs:
                    fail(f"{oid} {label} {mtype}: success response has no example")
                if mtype == "text/event-stream":
                    declared = op.get("x-sse-events", {})
                    for ename, ex in exs.items():
                        distinct.add(f"{oid}:sse:{ename}")
                        conv_seq: dict[str, int] = {}
                        for block in resolve(doc, ex).get("value", "").split("\n\n"):
                            fields = {}
                            for line in block.strip().splitlines():
                                if line.startswith(":"):
                                    continue
                                k, _, v = line.partition(": ")
                                fields[k] = v
                            if not fields:
                                continue
                            name = fields.get("event")
                            if name not in declared:
                                fail(f"{oid} SSE example: undeclared event {name!r}")
                                continue
                            data = json.loads(fields.get("data", "null"))
                            if data.get("event_id") != fields.get("id") or data.get("type") != name:
                                fail(f"{oid} SSE example {name}: id/event do not match data")
                            validations += 1
                            sse_seen.add(name)
                            cid, cseq = data.get("conversation_id"), data.get("conversation_event_seq")
                            if (cid is None) != (cseq is None):
                                fail(f"{oid} SSE {name}: conversation_id and conversation_event_seq must both be set or both null")
                            elif cid is not None:
                                # Gap-free only on the patient stream; staff streams do not carry turn.updated/issue.updated.
                                if cid in conv_seq and (cseq <= conv_seq[cid] or (oid == "streamPatientEvents" and cseq != conv_seq[cid] + 1)):
                                    fail(f"{oid} SSE example: conversation_event_seq not increasing (or not gap-free on the patient stream) for {cid}")
                                conv_seq[cid] = cseq
                            check_example(f"{oid} SSE {name}", {"$ref": declared[name]}, data)
                    continue
                if "json" not in mtype:
                    continue
                schema = media.get("schema", {})
                for ename, ex in exs.items():
                    distinct.add(ex["$ref"] if "$ref" in ex else f"{body_key}:{mtype}:{ename}")
                    ex = resolve(doc, ex)
                    validations += 1
                    check_example(f"{oid} {label} {ename}", schema, ex.get("value"))
        for p in info["params"]:
            if "example" in p:
                distinct.add(f"param:{p['in']}:{p['name']}")
                validations += 1
                check_example(f"{oid} param {p['name']}", p["schema"], p["example"])
    all_events = set()
    for oid in ("streamPatientEvents", "streamStaffEvents"):
        all_events |= set(ops[oid]["op"].get("x-sse-events", {}))
    for name in sorted(all_events - sse_seen):
        fail(f"SSE event {name} has no example")

    # 8b. Timestamp naming rule (API_REFERENCE.md §2).
    def walk_props(node, where):
        if isinstance(node, dict):
            for pname, pschema in (node.get("properties") or {}).items():
                r = resolve(doc, pschema) if isinstance(pschema, dict) else {}
                is_ts = r.get("format") == "date-time" or pschema.get("$ref", "").endswith("/Timestamp")
                if is_ts and not pname.endswith("_at") and pname not in TIMESTAMP_NAME_EXCEPTIONS:
                    fail(f"{where}.{pname}: timestamp field not named *_at or a listed exception")
            for k, v in node.items():
                if k != "$ref":
                    walk_props(v, f"{where}.{k}" if k != "properties" else where)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk_props(v, where)
    walk_props(components["schemas"], "schemas")

    # 9. Synthetic-data hygiene in examples.
    if re.search(r"\+91[6-9][0-9]{9}", raw):
        fail("spec contains a number shaped like a real Indian mobile number")
    for m in re.finditer(r"(display_name|staff_display_name|person_display_name|owner_display_name|patient_name): ['\"]?([^,'\"}\n]+)", raw):
        val = m.group(2).strip()
        if val in ("null", "{ type: string }") or val.startswith(("{", "[")) or "type:" in val:
            continue
        if val not in NON_PERSON_NAMES and "(demo)" not in val and "(synthetic)" not in val:
            fail(f"example name not labelled synthetic: {val!r}")

    # 10. Withheld messages carry no text (decision D11).
    def walk_messages(node):
        if isinstance(node, dict):
            if node.get("withheld") is True and node.get("text") is not None:
                fail(f"withheld message {node.get('id')} still has text")
            for v in node.values():
                walk_messages(v)
        elif isinstance(node, list):
            for v in node:
                walk_messages(v)
    walk_messages(doc)

    print(f"operations: {len(ops)}; distinct examples: {len(distinct)}; example validations: {validations}; SSE event types with examples: {len(sse_seen)}/{len(all_events)}; refs: {len(set(refs))}")
    if failures:
        print(f"FAILED: {len(failures)} problem(s)")
        for f in failures:
            print(" -", f)
        return 1
    print("All contract checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
