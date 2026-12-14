# Provenance: composed for DI-OPERATE-01 (M9). Form: new artifact.
# Validation status: static-validated (quality/tests/test_cli.py).
"""Quality command line.

    python -m qgate gate INPUT.json [--out DECISION.json]
        [--evidence-out RESULT.json --run-id ID] [--registry compositions/registry.yaml]
    python -m qgate dataset MANIFEST.yaml
    python -m qgate record RECORD.yaml
    python -m qgate provenance RECORD.yaml [--adapter-dir DIR] [--lock LOCK.yaml]
    python -m qgate judge CALIBRATION.yaml

Exit codes for gate: 0 PROMOTE_ELIGIBLE, 1 REJECT, 2 HOLD, 3 HOLD caused by an
input or runner error. Part 15's script used 0, 1 and 2 only, and any crash
exited 1, which it called "roll back"; here a crash is caught and reported as 3.
Argo's Job provider treats every nonzero exit as failure, so read the decision
file, not the exit code, to tell a hold from a reject. For the other commands:
0 valid, 1 invalid, 2 usage error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

import yaml

from qgate import REPO_ROOT, __version__, dataset, gate, provenance, schemas


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _reject_constant(name):
    raise ValueError(f"non-finite number {name}")


def load_gate_input(text: str):
    return json.loads(text, parse_constant=_reject_constant)


def _registry_check(decision_input: dict, registry_path: Path) -> list[str]:
    reg = yaml.safe_load(registry_path.read_text(encoding="utf-8"))
    status = {c["id"]: c for c in reg["compositions"]}
    problems = []
    for arm in ("candidate", "baseline"):
        a = decision_input.get(arm) or {}
        entry = status.get(a.get("composition_id"))
        if entry is None or entry.get("lock") is None:
            problems.append(f"{arm}: composition {a.get('composition_id')} has no lock file in the registry")
            continue
        lock = registry_path.parent / entry["lock"]
        actual = hashlib.sha256(lock.read_bytes()).hexdigest()
        if a.get("composition_sha256") != actual:
            problems.append(f"{arm}: composition_sha256 does not match {lock.name} ({actual})")
    return problems


def known_lock_hash(value) -> str | None:
    """A real lock hash, or None. All-zero and malformed values are placeholders, never evidence."""
    if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) and value != "0" * 64:
        return value
    return None


def evidence_record(decision: dict, input_bytes: bytes, input_path: str, run_id: str, started: str) -> dict:
    """Common evidence record for a gate run.

    When the candidate's lock hash is unknown (unreadable input, missing or
    placeholder hash), the record carries composition_sha256 null. The common
    schema allows null only with status NOT_RUN, which is what such a record is:
    the gate held without evaluating any identifiable composition.
    """
    cand = decision.get("candidate") or {}
    sha = known_lock_hash(cand.get("composition_sha256"))
    comp = cand.get("composition_id") if cand.get("composition_id") in ("B0", "B1", "B3") else None
    assertions = []
    for name, g in (decision.get("groups") or {}).items():
        assertions.append({"id": f"group-{name}", "requirement": f"Part 15 promotion matrix, group {name}",
                           "status": {"PASS": "PASS", "FAIL": "FAIL"}.get(g["status"], "INCONCLUSIVE"),
                           "expected": "PASS", "observed": g["status"]})
    limitations = ["the gate evaluates the evidence it is given; it does not measure anything",
                   "PROMOTE_ELIGIBLE triggers no action; approval roles: " + ", ".join(decision["requires_approval"] or ["n/a"])]
    record = {"schema_version": 1, "run_id": run_id, "check_kind": "release", "check_id": "promotion-gate",
              "composition_id": comp or "B1",
              "composition_sha256": sha, "source_commit": None,
              "validation_scope": "static-validated", "status": decision["status"],
              "started_at": started, "finished_at": _now(),
              "environment": {"name": "promotion-gate", "kind": "local-unit", "tool_versions": {"qgate": __version__}},
              "events": [], "assertions": assertions, "cleanup": {"status": "NOT_NEEDED"},
              "artifacts": [{"path": input_path, "sha256": hashlib.sha256(input_bytes).hexdigest()}],
              "limitations": limitations}
    if decision["status"] != "PASS":
        record["status_reason"] = "; ".join(decision["input_errors"]) or f"decision {decision['decision']}"
    if sha is None:
        record.update(status="NOT_RUN", started_at=None, finished_at=None, assertions=[],
                      status_reason="candidate lock hash unknown; the gate held without evaluating a composition. "
                                    + record.get("status_reason", ""))
        if comp is None:
            limitations.append("candidate composition unknown; composition_id B1 is the schema's required value, not evidence")
    return record


def cmd_gate(args) -> int:
    started = _now()
    try:
        raw = Path(args.input).read_bytes()
        try:
            doc = load_gate_input(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            doc = None
            decision = gate._decision({}, "ERROR", {}, {}, [f"unreadable input: {exc}"])
        else:
            decision = gate.evaluate(doc)
            if args.registry and decision["status"] != "ERROR":
                problems = _registry_check(doc, Path(args.registry))
                if problems:
                    decision = gate._decision(doc, "ERROR", {}, {}, problems)
        errs = schemas.errors(decision, "quality-gate-decision.schema.json")
        if errs:
            raise RuntimeError("decision failed its own schema: " + "; ".join(errs))
    except Exception as exc:  # noqa: BLE001 - a runner error must hold, never promote or reject
        traceback.print_exc()
        decision = gate._decision({}, "ERROR", {}, {}, [f"runner error: {exc}"])
        raw = b""
    text = json.dumps(decision, indent=2) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    if args.evidence_out:
        record = evidence_record(decision, raw, args.input, args.run_id or "promotion-gate-run", started)
        errs = schemas.errors(record, "evidence-result.schema.json")
        if errs:
            print("evidence record invalid: " + "; ".join(errs), file=sys.stderr)
            return 3
        Path(args.evidence_out).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return decision["exit_code"]


def _report(errors: list[str]) -> int:
    for e in errors:
        print(f"FAIL: {e}")
    print("PASS" if not errors else f"{len(errors)} problem(s)")
    return 0 if not errors else 1


def cmd_dataset(args) -> int:
    return _report(dataset.check_manifest(Path(args.manifest)))


def cmd_record(args) -> int:
    return _report(dataset.check_record(Path(args.record)))


def cmd_provenance(args) -> int:
    return _report(provenance.check(Path(args.record), Path(args.adapter_dir) if args.adapter_dir else None,
                                    Path(args.lock) if args.lock else None))


def cmd_judge(args) -> int:
    doc = yaml.safe_load(Path(args.calibration).read_text(encoding="utf-8"))
    return _report(schemas.errors(doc, "judge-calibration.schema.json"))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="qgate", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    g = sub.add_parser("gate")
    g.add_argument("input")
    g.add_argument("--out")
    g.add_argument("--evidence-out")
    g.add_argument("--run-id")
    g.add_argument("--registry", help=f"e.g. {REPO_ROOT / 'compositions' / 'registry.yaml'}")
    g.set_defaults(func=cmd_gate)
    d = sub.add_parser("dataset")
    d.add_argument("manifest")
    d.set_defaults(func=cmd_dataset)
    r = sub.add_parser("record")
    r.add_argument("record")
    r.set_defaults(func=cmd_record)
    pv = sub.add_parser("provenance")
    pv.add_argument("record")
    pv.add_argument("--adapter-dir")
    pv.add_argument("--lock")
    pv.set_defaults(func=cmd_provenance)
    j = sub.add_parser("judge")
    j.add_argument("calibration")
    j.set_defaults(func=cmd_judge)
    args = p.parse_args(argv)
    return args.func(args)
