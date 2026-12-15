# Provenance: composed for DI-OPERATE-01 (M8). Form: new artifact.
# Validation status: static-validated (governance/tests/test_cli.py).
"""Governance command line. Exit codes: 0 PASS, 1 FAIL, 2 usage or ERROR, 3 INCONCLUSIVE.

    python -m govtools inventory [--file governance/data-inventory.yaml]
    python -m govtools placement [--policy P] [--routing R | --httproutes FILE]
    python -m govtools markers generate --plan PLAN --out MARKERS.json
    python -m govtools markers scan --plan PLAN --markers MARKERS.json --root DIR
        [--evidence-out RESULT.json --composition-sha256 HEX]
    python -m govtools markers send --plan PLAN --markers MARKERS.json --endpoint URL
        --allowed-host HOST --lab-confirm [--model NAME] [--token-env VAR]

``send`` is the only command that touches a network. It refuses to run without
--lab-confirm and a host matched by an explicit --allowed-host pattern, and it
sends only synthetic markers.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import jsonschema
import yaml

from govtools import REPO_ROOT, SCHEMA_DIR, inventory, markers, placement

EXIT = {"PASS": 0, "FAIL": 1, "ERROR": 2, "INCONCLUSIVE": 3}


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _yaml(path: str) -> dict:
    with open(path, encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def cmd_inventory(args) -> int:
    errors = inventory.check(_yaml(args.file))
    for e in errors:
        print(f"FAIL: {e}")
    print("PASS" if not errors else f"{len(errors)} problem(s)")
    return 0 if not errors else 1


def cmd_placement(args) -> int:
    policy = _yaml(args.policy)
    routing = None if args.httproutes else _yaml(args.routing)
    result = placement.check(policy, routing, Path(args.httproutes) if args.httproutes else None)
    print(json.dumps(result, indent=2))
    return EXIT[result["status"]]


def cmd_markers(args) -> int:
    plan = _yaml(args.plan)
    errs = markers.validate_plan(plan)
    if errs:
        print("plan invalid: " + "; ".join(errs), file=sys.stderr)
        return 2
    if args.action == "generate":
        Path(args.out).write_text(json.dumps(markers.generate(plan), indent=2) + "\n", encoding="utf-8")
        return 0
    marks = json.loads(Path(args.markers).read_text(encoding="utf-8"))
    if args.action == "send":
        token = os.environ.get(args.token_env) if args.token_env else None
        try:
            marks = markers.send(plan, marks, args.endpoint, args.allowed_host or [], args.lab_confirm, args.model, token)
        except PermissionError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        Path(args.markers).write_text(json.dumps(marks, indent=2) + "\n", encoding="utf-8")
        return 0
    started = _now()
    result = markers.scan(plan, marks, Path(args.root))
    print(json.dumps(result, indent=2))
    if args.evidence_out:
        if not args.composition_sha256:
            print("--evidence-out needs --composition-sha256", file=sys.stderr)
            return 2
        plan_bytes = Path(args.plan).read_bytes()
        record = markers.evidence_record(plan, result, started, _now(), args.composition_sha256,
                                         [{"path": args.plan, "sha256": hashlib.sha256(plan_bytes).hexdigest()}])
        schema = json.loads((SCHEMA_DIR / "evidence-result.schema.json").read_text())
        jsonschema.validate(record, schema)
        Path(args.evidence_out).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return EXIT[result["status"]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="govtools", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    inv = sub.add_parser("inventory")
    inv.add_argument("--file", default=str(REPO_ROOT / "governance" / "data-inventory.yaml"))
    inv.set_defaults(func=cmd_inventory)
    pl = sub.add_parser("placement")
    pl.add_argument("--policy", default=str(REPO_ROOT / "governance" / "placement" / "policy.yaml"))
    pl.add_argument("--routing", default=str(REPO_ROOT / "governance" / "placement" / "routing.yaml"))
    pl.add_argument("--httproutes")
    pl.set_defaults(func=cmd_placement)
    mk = sub.add_parser("markers")
    mk.add_argument("action", choices=["generate", "scan", "send"])
    mk.add_argument("--plan", required=True)
    mk.add_argument("--markers")
    mk.add_argument("--out")
    mk.add_argument("--root", default=".")
    mk.add_argument("--evidence-out")
    mk.add_argument("--composition-sha256")
    mk.add_argument("--endpoint")
    mk.add_argument("--allowed-host", action="append")
    mk.add_argument("--lab-confirm", action="store_true")
    mk.add_argument("--model", default="support-assistant")
    mk.add_argument("--token-env")
    mk.set_defaults(func=cmd_markers)
    args = parser.parse_args(argv)
    if args.command == "markers":
        if args.action == "generate" and not args.out:
            parser.error("generate needs --out")
        if args.action in ("scan", "send") and not args.markers:
            parser.error(f"{args.action} needs --markers")
        if args.action == "send" and not args.endpoint:
            parser.error("send needs --endpoint")
    return args.func(args)
