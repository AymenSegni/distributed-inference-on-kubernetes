"""release-gate command line.

Exit codes and their mapping to the common result schema (the --record file):
  0  PROMOTE_ELIGIBLE  status PASS          (no action is taken)
  1  REJECT            status FAIL
  2  HOLD              status INCONCLUSIVE
  3  ERROR             status ERROR         (bad input; never promotes)
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

from . import __version__
from .gate import InputError, evaluate, load_evidence, load_policy, parse_time, sha256_file

EXIT = {"PROMOTE_ELIGIBLE": 0, "REJECT": 1, "HOLD": 2}
RECORD_STATUS = {"PROMOTE_ELIGIBLE": "PASS", "REJECT": "FAIL", "HOLD": "INCONCLUSIVE"}
ASSERTION_STATUS = {"SATISFIED": "PASS", "OPTIONAL_ABSENT": "PASS", "FAILED": "FAIL", "HELD": "INCONCLUSIVE"}


def default_root() -> Path:
    return Path(__file__).resolve().parents[4]


def gate_record(decision: dict | None, *, composition_id: str, lock_sha: str | None, started: str, env_kind: str, inputs: list[Path], error: str | None, root: Path) -> dict:
    finished = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    assertions = []
    if decision:
        for r in decision["requirements"]:
            assertions.append({"id": r["check"], "requirement": "operations/release-policy.yaml", "status": ASSERTION_STATUS[r["outcome"]], "expected": "SATISFIED", "observed": f"{r['outcome']}: {r['reason']}"})
        for issue in decision["issues"]:
            if issue["code"] in ("composition-not-promotable", "class-not-promotable"):
                assertions.append({"id": issue["code"], "requirement": "operations/release-policy.yaml", "status": "FAIL", "expected": "promotable", "observed": issue["detail"]})
        if not assertions:
            assertions.append({"id": "policy-evaluated", "requirement": "operations/release-policy.yaml", "status": "PASS", "expected": "evaluated", "observed": "no requirement applies"})
    status = "ERROR" if error else RECORD_STATUS[decision["decision"]]
    rec = {
        "schema_version": 1,
        "run_id": f"release-gate-{uuid.uuid4().hex[:16]}",
        "check_kind": "release",
        "check_id": "release-gate",
        "composition_id": composition_id if composition_id in ("B0", "B1", "B2", "B3") else "B1",
        "composition_sha256": lock_sha or ("0" * 64),
        "source_commit": None,
        "validation_scope": "static-validated",
        "status": status,
        "started_at": started,
        "finished_at": finished,
        "environment": {"name": "release-gate", "kind": env_kind, "tool_versions": {"release-gate": __version__}},
        "events": [],
        "assertions": [] if error else assertions,
        "cleanup": {"status": "NOT_NEEDED"},
        "artifacts": [{"path": str(p.resolve().relative_to(root)) if p.resolve().is_relative_to(root) else str(p), "sha256": sha256_file(p)} for p in inputs if p.is_file()],
        "limitations": ["The gate judges the evidence it is given; it measures nothing and deploys nothing.", "PROMOTE_ELIGIBLE needs the listed human approvals in production."],
    }
    if status != "PASS":
        rec["status_reason"] = error or f"decision {decision['decision']}"
    return rec


def cmd_evaluate(args) -> int:
    started = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    root = Path(args.repo_root).resolve()
    schemas = root / "schemas"
    decision, error, lock_sha = None, None, None
    try:
        now = parse_time(args.now) if args.now else datetime.now(UTC)
        policy = load_policy(Path(args.policy), Path(args.change_classes), schemas)
        registry = Path(args.registry) if args.registry else root / policy.raw["registry"]
        lock_sha = sha256_file(Path(args.lock)) if Path(args.lock).is_file() else None
        evidence, issues = load_evidence([Path(d) for d in args.evidence], schemas / "evidence-result.schema.json", now)
        decision = evaluate(
            policy,
            composition_id=args.composition,
            lock_path=Path(args.lock),
            registry_path=registry,
            environment=args.environment,
            change_classes=args.change_class,
            evidence=evidence,
            evidence_issues=issues,
            now=now,
            repo_root=root,
        )
    except (InputError, ValueError) as exc:
        error = str(exc)
    if args.record:
        inputs = [Path(args.policy), Path(args.change_classes), Path(args.lock)]
        rec = gate_record(decision, composition_id=args.composition, lock_sha=lock_sha, started=started, env_kind=args.record_environment_kind, inputs=inputs, error=error, root=root)
        Path(args.record).write_text(json.dumps(rec, indent=2, sort_keys=True) + "\n")
    if error:
        print(json.dumps({"decision": "ERROR", "error": error}), file=sys.stderr)
        return 3
    text = json.dumps(decision, indent=2, sort_keys=True)
    if args.output:
        Path(args.output).write_text(text + "\n")
    print(text)
    return EXIT[decision["decision"]]


def cmd_check_policy(args) -> int:
    root = Path(args.repo_root).resolve()
    try:
        policy = load_policy(Path(args.policy), Path(args.change_classes), root / "schemas")
    except InputError as exc:
        print(f"policy invalid: {exc}", file=sys.stderr)
        return 3
    print(f"policy {policy.id} {policy.raw['policy_version']}: {len(policy.catalog)} checks, {len(policy.classes)} change classes")
    return 0


def parser() -> argparse.ArgumentParser:
    root = default_root()
    p = argparse.ArgumentParser(prog="release-gate", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo-root", default=str(root))
    sub = p.add_subparsers(dest="command", required=True)
    e = sub.add_parser("evaluate", help="decide for one change")
    e.add_argument("--policy", default=str(root / "operations/release-policy.yaml"))
    e.add_argument("--change-classes", default=str(root / "operations/change-classes.yaml"))
    e.add_argument("--registry")
    e.add_argument("--composition", required=True)
    e.add_argument("--lock", required=True, help="the composition lock file; its SHA-256 is the identity records must carry")
    e.add_argument("--environment", required=True, choices=["staging", "production"])
    e.add_argument("--change-class", action="append", required=True, help="repeat for every class the change has")
    e.add_argument("--evidence", action="append", required=True, help="directory of evidence records (*.json, recursive)")
    e.add_argument("--now", help="evaluation time (ISO 8601 with zone); default: now")
    e.add_argument("--output")
    e.add_argument("--record", help="write the gate's own evidence record here")
    e.add_argument("--record-environment-kind", default="local-unit", choices=["local-unit", "ci-unit"])
    e.set_defaults(func=cmd_evaluate)
    c = sub.add_parser("check-policy", help="validate the policy and the change classes")
    c.add_argument("--policy", default=str(root / "operations/release-policy.yaml"))
    c.add_argument("--change-classes", default=str(root / "operations/change-classes.yaml"))
    c.set_defaults(func=cmd_check_policy)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
