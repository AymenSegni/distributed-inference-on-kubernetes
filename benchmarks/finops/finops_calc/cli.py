# Provenance: composed for DI-OPERATE-01 (M7, Part 13). Form: new artifact.
# Validation status: static-validated (benchmarks/finops/tests/test_cli.py).
"""Command line for the cost worksheet calculator.

    python -m finops_calc calculate INPUT.json [--out REPORT.json]
        [--evidence-out RESULT.json --run-id ID --composition-sha256 HEX [--source-commit SHA]]
    python -m finops_calc capacity --capacity C.json --idle I.json --not-serving N.json
        --coverage V.json --disclosures D.json [--min-coverage 0.99]

Exit codes for calculate: 0 COMPLETE, 3 INCOMPLETE (valid input, some value
undefined, unreconciled or provisional), 1 INVALID (input rejected or ledger not
conserved), 2 usage error (argparse). The evidence record maps COMPLETE to PASS,
INCOMPLETE to INCONCLUSIVE, an unconserved ledger to FAIL and rejected input to
ERROR, following schemas/evidence-result.schema.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from finops_calc import __version__
from finops_calc.calculator import REPORT_SCHEMA, SCHEMA_DIR, run, schema_errors
from finops_calc.prom_result import capacity_estimate, load

EXIT = {"COMPLETE": 0, "INVALID": 1, "INCOMPLETE": 3}


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def evidence_record(report: dict, input_bytes: bytes, input_path: str, run_id: str,
                    composition_sha256: str, source_commit: str | None, started: str) -> dict:
    status = report["status"]
    conserved = report.get("ledger", {}).get("status") == "CONSERVED"
    if status == "COMPLETE":
        result, reason = "PASS", None
    elif status == "INCOMPLETE":
        result, reason = "INCONCLUSIVE", "; ".join(w for w in report["warnings"] if w.startswith("incomplete:"))
    elif "ledger" in report and not conserved:
        result, reason = "FAIL", "ledger not conserved"
    else:
        result, reason = "ERROR", "; ".join(report["errors"])[:2000] or "input rejected"
    assertions = []
    if status != "INVALID" or "ledger" in report:
        assertions.append({"id": "ledger-conserved",
                           "requirement": "spec 10.3: fleet_total = sum(tenant_allocated) + shared_unallocated",
                           "status": "PASS" if conserved else "FAIL",
                           "expected": "0", "observed": report["ledger"]["conservation_residual"]})
        recon = report["reconciliation"]["status"]
        assertions.append({"id": "capacity-reconciled",
                           "requirement": "spec 10.1: operational capacity estimate reconciled with billed GPU-hours",
                           "status": {"RECONCILED": "PASS", "NOT_RECONCILED": "FAIL"}.get(recon, "INCONCLUSIVE"),
                           "expected": "RECONCILED", "observed": recon})
        cpg = report["cost_per_good_request"]["fleet_fully_loaded"]["status"]
        assertions.append({"id": "fleet-cost-per-good-request-defined",
                           "requirement": "spec 10.3: cost per good request defined only with a nonzero, evidenced denominator",
                           "status": "PASS" if cpg == "exact" or cpg == "estimate" else "INCONCLUSIVE",
                           "expected": "exact or estimate", "observed": cpg})
    record = {
        "schema_version": 1, "run_id": run_id, "check_kind": "cost", "check_id": "cost-ledger",
        "composition_id": report.get("composition_id") or "B1",
        "composition_sha256": composition_sha256, "source_commit": source_commit,
        "validation_scope": "static-validated", "status": result,
        "started_at": started, "finished_at": _now(),
        "environment": {"name": "finops-calculator", "kind": "local-unit",
                        "tool_versions": {"finops_calc": __version__, "python": sys.version.split()[0]}},
        "events": [], "assertions": assertions,
        "cleanup": {"status": "NOT_NEEDED"},
        "artifacts": [{"path": input_path, "sha256": hashlib.sha256(input_bytes).hexdigest()}],
        "limitations": ["arithmetic over the supplied worksheet only; says nothing about whether the inputs match a real bill",
                        f"data_origin: {report.get('data_origin')}"],
    }
    if reason:
        record["status_reason"] = reason
    if result == "PASS" and not assertions:
        record["status"], record["status_reason"] = "INCONCLUSIVE", "no assertions"
    return record


def cmd_calculate(args: argparse.Namespace) -> int:
    started = _now()
    raw = Path(args.input).read_bytes()
    report = run(raw.decode("utf-8", errors="replace"))
    problems = schema_errors(report, REPORT_SCHEMA)
    if problems:  # an internal defect; never emit an unvalidated report
        print("internal error: report does not match its schema:\n" + "\n".join(problems), file=sys.stderr)
        return 1
    text = json.dumps(report, indent=2, sort_keys=False) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    if args.evidence_out:
        if not (args.run_id and args.composition_sha256):
            print("--evidence-out needs --run-id and --composition-sha256", file=sys.stderr)
            return 2
        record = evidence_record(report, raw, args.input, args.run_id, args.composition_sha256,
                                 args.source_commit, started)
        errs = schema_errors(record, SCHEMA_DIR / "evidence-result.schema.json")
        if errs:
            print("internal error: evidence record invalid:\n" + "\n".join(errs), file=sys.stderr)
            return 1
        Path(args.evidence_out).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    for err in report["errors"]:
        print(f"error: {err}", file=sys.stderr)
    return EXIT[report["status"]]


def cmd_capacity(args: argparse.Namespace) -> int:
    responses = {"capacity": load(args.capacity), "idle": load(args.idle),
                 "not_serving": load(args.not_serving), "coverage": load(args.coverage)}
    with open(args.disclosures, encoding="utf-8") as handle:
        disclosures = json.load(handle)
    block = capacity_estimate(responses, Decimal(args.min_coverage), disclosures)
    sys.stdout.write(json.dumps(block, indent=2) + "\n")
    return 0 if block["telemetry_state"] == "ok" else 3


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="finops_calc", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    calc = sub.add_parser("calculate", help="compute a cost report from a worksheet input")
    calc.add_argument("input")
    calc.add_argument("--out")
    calc.add_argument("--evidence-out")
    calc.add_argument("--run-id")
    calc.add_argument("--composition-sha256")
    calc.add_argument("--source-commit")
    calc.set_defaults(func=cmd_calculate)
    cap = sub.add_parser("capacity", help="build capacity_estimate from saved Prometheus responses")
    for name in ("capacity", "idle", "not-serving", "coverage", "disclosures"):
        cap.add_argument(f"--{name}", required=True)
    cap.add_argument("--min-coverage", default="0.99")
    cap.set_defaults(func=cmd_capacity)
    args = parser.parse_args(argv)
    return args.func(args)
