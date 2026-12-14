"""failure-runner: plan, run, summarize, aggregate, restore, validate-contract.

    failure-runner plan --composition B1 --tier cpu [--exercise ID ...] [--output plan.json]
    failure-runner run --composition B1 --tier cpu --environment NAME --env-file lab.env \\
        --allowlist sandbox-allowlist.yaml (--exercise ID ... | --all-planned) [--results-dir results]
    failure-runner summarize --run-dir results/<run-id>
    failure-runner aggregate --composition B1 --tier cpu --run-dir results/<run-id> [--plan plan.json]
    failure-runner restore --evidence-dir results/<run-id>/<composition>/<exercise> --environment NAME --allowlist FILE
    failure-runner validate-contract

`plan`, `summarize`, `aggregate` and `validate-contract` never contact a
cluster. `run` and `restore` refuse to mutate anything unless the sandbox
guard authorizes the live cluster (sandbox.py).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import signal
import sys
from pathlib import Path
from typing import Any

import jsonschema
import yaml

from . import __version__
from .adapter import load_adapter
from .aggregate import aggregate
from .clock import SystemClock, iso
from .contract import ALLOWLIST_SCHEMA, PLAN_SCHEMA, RESULT_SCHEMA, ContractError, find_repo_root, load_contract
from .envfile import load_lab_environment
from .environment import composition_lock, conformance, effective_images, lock_sha256, source_commit, tool_versions
from .evidence import new_run_id, sha256_file
from .kube import KubectlClient, validate_operation
from .lifecycle import ExerciseRun, RunInputs
from .load import HttpLoadGenerator, LoadProfile, Target
from .model import EXIT_CODES, AuthorizationError, RunnerError, Verdict
from .prometheus import PrometheusClient
from .report import write_summary
from .sandbox import SandboxGuard, load_allowlist

TIER_ENVIRONMENTS = {"cpu": "kind-cpu"}


def _root(args: argparse.Namespace) -> Path:
    return find_repo_root(Path(args.repo_root).resolve() if args.repo_root else Path.cwd().resolve())


def make_plan(root: Path, composition_id: str, tier: str, only: list[str] | None) -> dict[str, Any]:
    contract = load_contract(root)
    lock_path, registry_item = composition_lock(root, composition_id)
    exercises = contract.planned(composition_id, tier, only)
    for row in exercises:
        row["adapter_sha256"] = sha256_file(root / row["adapter"]) if row.get("adapter") else None
        row["executable"] = row["status"] == "implemented" and bool(row["adapter"])
        row["expected_record"] = "executed" if row["executable"] else ("NOT_RUN" if row["required"] else "SKIPPED")
    plan = {
        "schema_version": 1,
        "composition_id": composition_id,
        "composition_status": registry_item.get("status"),
        "composition_sha256": lock_sha256(lock_path),
        "contract_version": contract.version,
        "contract_sha256": contract.sha256,
        "tier": tier,
        "exercises": exercises,
        "required_total": sum(1 for r in exercises if r["required"]),
        "required_executable": sum(1 for r in exercises if r["required"] and r["executable"]),
        "note": "A plan is read-only. Required exercises without an adapter produce NOT_RUN and hold promotion.",
    }
    schema = json.loads((root / PLAN_SCHEMA).read_text(encoding="utf-8"))
    jsonschema.validate(plan, schema)
    return plan


def cmd_plan(args: argparse.Namespace) -> int:
    root = _root(args)
    plan = make_plan(root, args.composition, args.tier, args.exercise)
    text = json.dumps(plan, indent=2, sort_keys=True) + "\n"
    if args.output:
        with open(args.output, "x", encoding="utf-8") as handle:
            handle.write(text)
    else:
        sys.stdout.write(text)
    return 0


def cmd_validate_contract(args: argparse.Namespace) -> int:
    root = _root(args)
    contract = load_contract(root)
    counts: dict[str, int] = {}
    for exercise in contract.exercises():
        for tier, spec in exercise["tiers"].items():
            key = f"{tier}:{spec['status']}"
            counts[key] = counts.get(key, 0) + 1
    print(json.dumps({"contract_version": contract.version, "sha256": contract.sha256,
                      "exercises": len(contract.exercises()), "tiers": counts}, indent=2, sort_keys=True))
    return 0


def _guarded_kube(root: Path, allowlist: Path, environment: str, clock: SystemClock) -> tuple[KubectlClient, SandboxGuard]:
    entries = load_allowlist(allowlist, root / ALLOWLIST_SCHEMA)
    entry = SandboxGuard.select(entries, environment)
    kube = KubectlClient(entry.context)
    guard = SandboxGuard(entry, reader=lambda kind, name, ns: kube.get(kind, name, ns), now=clock.utc_now)
    kube.guard = guard
    return kube, guard


def _install_signals(clock: SystemClock) -> None:
    def handler(signum, _frame):  # noqa: ANN001
        if clock.cancel_event.is_set():
            print(f"failure-runner: signal {signum} again; cleanup continues within its bounded timeouts", file=sys.stderr)
        clock.cancel_event.set()

    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)


def _worst(verdicts: list[Verdict]) -> int:
    for verdict in (Verdict.ERROR, Verdict.FAIL, Verdict.NOT_RUN, Verdict.INCONCLUSIVE):
        if verdict in verdicts:
            return EXIT_CODES[verdict]
    if verdicts and all(v is Verdict.SKIPPED for v in verdicts):
        return EXIT_CODES[Verdict.SKIPPED]
    return 0 if verdicts else EXIT_CODES[Verdict.ERROR]


def cmd_run(args: argparse.Namespace) -> int:
    root = _root(args)
    if args.tier not in TIER_ENVIRONMENTS:
        print("failure-runner: only the cpu tier runs here; GPU exercises are owner-approved procedures in operations/gpu-qualification/", file=sys.stderr)
        return EXIT_CODES[Verdict.ERROR]
    clock = SystemClock()
    _install_signals(clock)
    contract = load_contract(root)
    lock_path, _ = composition_lock(root, args.composition)
    composition_sha = lock_sha256(lock_path)
    lock = yaml.safe_load(lock_path.read_text(encoding="utf-8"))
    kube, guard = _guarded_kube(root, Path(args.allowlist), args.environment, clock)
    if guard.entry.environment_kind != TIER_ENVIRONMENTS[args.tier]:
        raise AuthorizationError(f"environment {args.environment!r} is {guard.entry.environment_kind}, tier {args.tier} needs {TIER_ENVIRONMENTS[args.tier]}")
    env = load_lab_environment(Path(args.env_file), environment_kind=guard.entry.environment_kind)
    if env.kube_context != guard.entry.context:
        raise AuthorizationError(f"env file context {env.kube_context!r} differs from the allowlisted context {guard.entry.context!r}")
    prom = PrometheusClient(env.prometheus_url) if env.prometheus_url else None
    token = env.read_token()
    target = Target(env.gateway_url, env.inference_path, env.model_name, token)
    commit, dirty = source_commit(root)
    run_id = args.run_id or new_run_id(clock.utc_now())
    results = Path(args.results_dir).resolve()
    only = None if args.all_planned else args.exercise
    planned = contract.planned(args.composition, args.tier, only)
    verdicts: list[Verdict] = []
    for row in planned:
        adapter, adapter_sha = None, None
        load_error = None
        if row["status"] == "implemented" and row["adapter"]:
            try:
                loaded = load_adapter(root, row["adapter"], row["exercise_id"])
                adapter, adapter_sha = loaded.adapter, loaded.sha256
            except RunnerError as exc:
                load_error = str(exc)

        def capture(adapter_sha=adapter_sha) -> dict[str, Any]:
            version = kube.server_version()
            images, placement, absent = effective_images(kube, env.capture_namespaces)
            conf = conformance(images, lock)
            tools = tool_versions(version, contract.sha256, contract.version, adapter_sha, composition_sha)
            server = str((version.get("serverVersion") or {}).get("gitVersion", "unknown"))
            return {
                "record": {"kubernetes_version": server, "effective_images": images, "tool_versions": tools},
                "conformance": conf,
                "full": {"captured_at": iso(clock.utc_now()), "kubernetes_server": version.get("serverVersion"),
                         "lab": env.describe(), "placement": placement, "absent_namespaces": absent,
                         "conformance": conf, "tool_versions": tools, "source_commit": commit, "source_dirty": dirty},
            }

        inputs = RunInputs(
            root=root, contract=contract, composition_id=args.composition, composition_sha256=composition_sha,
            source_commit=commit, source_dirty=dirty, tier=args.tier, run_id=run_id,
            environment_name=args.environment, environment_kind=guard.entry.environment_kind, env=env, kube=kube,
            guard=guard, prom=prom, clock=clock,
            load_factory=lambda profile: HttpLoadGenerator(target, profile, clock),
            results_root=results, capture=capture, allow_composition_drift=args.allow_composition_drift,
        )
        run = ExerciseRun(inputs, row["exercise_id"], adapter, adapter_sha, required=row["required"])
        if load_error:
            run.errors.append(f"adapter could not be loaded: {load_error}")
        outcome = run.execute() if not load_error else _emit_load_error(run)
        verdicts.append(outcome.verdict)
        print(f"{row['exercise_id']}: {outcome.verdict.value} - {outcome.reason} ({outcome.result_path})")
        if clock.cancel_event.is_set():
            print("failure-runner: interrupted; remaining exercises not started", file=sys.stderr)
            break
    print(f"run {run_id}: results in {results / run_id}")
    return _worst(verdicts)


def _emit_load_error(run: ExerciseRun):
    run._teardown()
    return run._emit()


def cmd_summarize(args: argparse.Namespace) -> int:
    root = _root(args)
    schema = json.loads((root / RESULT_SCHEMA).read_text(encoding="utf-8"))
    run_dir = Path(args.run_dir)
    target, problems, count = write_summary(run_dir, schema)
    print(target.read_text(encoding="utf-8") if target.exists() else "")
    for problem in problems:
        print(f"problem: {problem}", file=sys.stderr)
    if count == 0:
        print("no result records found", file=sys.stderr)
        return 2
    return 2 if problems else 0


def cmd_aggregate(args: argparse.Namespace) -> int:
    root = _root(args)
    contract = load_contract(root)
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8")) if args.plan else None
    report, code = aggregate(contract=contract, composition_id=args.composition, tier=args.tier,
                             run_dirs=[Path(p) for p in args.run_dir], now=dt.datetime.now(dt.timezone.utc),
                             max_age_hours=args.max_age_hours, plan=plan, source_commit=args.source_commit)
    text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        with open(args.output, "x", encoding="utf-8") as handle:
            handle.write(text)
    print(text)
    return code


def cmd_restore(args: argparse.Namespace) -> int:
    """Replay compensations a run registered but did not verify (out-of-band recovery)."""
    root = _root(args)
    clock = SystemClock()
    kube, guard = _guarded_kube(root, Path(args.allowlist), args.environment, clock)
    ledger = Path(args.evidence_dir) / "compensations.jsonl"
    if not ledger.is_file():
        print(f"no compensation ledger at {ledger}: nothing was registered", file=sys.stderr)
        return 0
    registered: dict[str, dict[str, Any]] = {}
    verified: set[str] = set()
    for line in ledger.read_text(encoding="utf-8").splitlines():
        entry = json.loads(line)
        if entry.get("event") == "registered":
            registered[entry["id"]] = entry
        elif entry.get("event") == "verified":
            verified.add(entry["id"])
    status = 0
    guard.verify()
    for comp_id in reversed(list(registered)):
        if comp_id in verified:
            print(f"{comp_id}: verified by the run; skipped")
            continue
        op = registered[comp_id].get("operation")
        if op is None:
            print(f"{comp_id}: verify-only; check by hand: {registered[comp_id].get('description')}")
            continue
        try:
            validate_operation(op)
            kube.operate(op)
            print(f"{comp_id}: replayed {op['op']}; verify the postcondition: {registered[comp_id].get('description')}")
        except (RunnerError, AuthorizationError) as exc:
            print(f"{comp_id}: FAILED: {exc}", file=sys.stderr)
            status = 2
    return status


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="failure-runner", description=__doc__.split("\n\n")[0])
    parser.add_argument("--version", action="version", version=f"failure-runner {__version__}")
    parser.add_argument("--repo-root", help="repository root (default: found from the working directory)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("plan", help="list the exercises a composition and tier require (read-only)")
    p.add_argument("--composition", required=True)
    p.add_argument("--tier", required=True, choices=["cpu", "gpu"])
    p.add_argument("--exercise", action="append")
    p.add_argument("--output")
    p.set_defaults(func=cmd_plan)

    r = sub.add_parser("run", help="run exercises against an allowlisted disposable cluster")
    r.add_argument("--composition", required=True)
    r.add_argument("--tier", required=True, choices=["cpu", "gpu"])
    r.add_argument("--environment", required=True, help="allowlist entry name")
    r.add_argument("--env-file", required=True)
    r.add_argument("--allowlist", required=True)
    group = r.add_mutually_exclusive_group(required=True)
    group.add_argument("--exercise", action="append")
    group.add_argument("--all-planned", action="store_true")
    r.add_argument("--results-dir", default="results")
    r.add_argument("--run-id")
    r.add_argument("--allow-composition-drift", action="store_true",
                   help="record image digests that differ from the lock as a limitation instead of an error")
    r.set_defaults(func=cmd_run)

    s = sub.add_parser("summarize", help="write summary.csv for one run directory")
    s.add_argument("--run-dir", required=True)
    s.set_defaults(func=cmd_summarize)

    a = sub.add_parser("aggregate", help="gate: exactly one valid, fresh PASS per required exercise")
    a.add_argument("--composition", required=True)
    a.add_argument("--tier", required=True, choices=["cpu", "gpu"])
    a.add_argument("--run-dir", action="append", required=True)
    a.add_argument("--plan")
    a.add_argument("--max-age-hours", type=float, default=168.0)
    a.add_argument("--source-commit")
    a.add_argument("--output")
    a.set_defaults(func=cmd_aggregate)

    rs = sub.add_parser("restore", help="replay unverified compensations of an interrupted run")
    rs.add_argument("--evidence-dir", required=True)
    rs.add_argument("--environment", required=True)
    rs.add_argument("--allowlist", required=True)
    rs.set_defaults(func=cmd_restore)

    v = sub.add_parser("validate-contract", help="validate operations/failure-contract.yaml")
    v.set_defaults(func=cmd_validate_contract)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except AuthorizationError as exc:
        print(f"failure-runner: refused: {exc}", file=sys.stderr)
        return EXIT_CODES[Verdict.ERROR]
    except (ContractError, RunnerError, jsonschema.ValidationError, FileExistsError) as exc:
        print(f"failure-runner: error: {exc}", file=sys.stderr)
        return EXIT_CODES[Verdict.ERROR]


if __name__ == "__main__":
    sys.exit(main())
