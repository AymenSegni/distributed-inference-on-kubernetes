"""Aggregator, summary, contract checks and CLI (F34, F46, F47, F53; fixtures: missing/duplicate result, stale composition)."""

from __future__ import annotations

import copy
import datetime as dt
import json
import os
from pathlib import Path

import pytest

from conftest import ROOT
from failure_runner.aggregate import aggregate
from failure_runner.cli import main, make_plan
from failure_runner.contract import Contract, check_contract
from failure_runner.report import COLUMNS, SUMMARY_SCHEMA_VERSION, write_summary

NOW = dt.datetime(2026, 12, 14, 12, 30, tzinfo=dt.timezone.utc)


@pytest.fixture(scope="module")
def pass_record(tmp_path_factory, contract):
    from conftest import Harness
    outcome, _ = Harness(tmp_path_factory.mktemp("seed"), contract, exercise="picker-unavailable").run()
    assert outcome.verdict.value == "PASS"
    return outcome.record


def write(run_dir: Path, record: dict, suffix: str = "") -> Path:
    folder = run_dir / record["composition_id"] / (record["check_id"] + suffix)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "result.json"
    path.write_text(json.dumps(record))
    return path


def full_pass_set(run_dir: Path, contract, pass_record: dict) -> list[str]:
    required = [p["exercise_id"] for p in contract.planned("B1", "cpu") if p["required"]]
    for eid in required:
        record = copy.deepcopy(pass_record)
        record["check_id"] = eid
        write(run_dir, record)
    return required


def run_aggregate(contract, run_dir, **kwargs):
    return aggregate(contract=contract, composition_id="B1", tier="cpu", run_dirs=[run_dir], now=NOW, max_age_hours=168, **kwargs)


def test_all_required_pass(tmp_path, contract, pass_record):
    full_pass_set(tmp_path, contract, pass_record)
    report, code = run_aggregate(contract, tmp_path)
    assert (report["decision"], code) == ("PASS", 0)


def test_missing_result_holds(tmp_path, contract, pass_record):
    """Fixture: missing result. Part 11's 'fail if any row says differs' passed with no row."""
    required = full_pass_set(tmp_path, contract, pass_record)
    os.remove(tmp_path / "B1" / required[3] / "result.json")
    report, code = run_aggregate(contract, tmp_path)
    assert (report["decision"], code) == ("HOLD", 3)
    row = next(r for r in report["required"] if r["exercise_id"] == required[3])
    assert row["issues"] == ["missing"] and row["status"] == "NOT_RUN"


def test_duplicate_result_is_an_error(tmp_path, contract, pass_record):
    """Fixture: duplicate result. Part 11 appended rows without detecting repeats."""
    full_pass_set(tmp_path, contract, pass_record)
    write(tmp_path, pass_record, suffix="-copy")
    report, code = run_aggregate(contract, tmp_path)
    assert (report["decision"], code) == ("ERROR", 2)


def test_stale_composition_holds(tmp_path, contract, pass_record):
    """Fixture: stale composition. Part 11 hard-coded the stack string; here the lock hash must match."""
    full_pass_set(tmp_path, contract, pass_record)
    path = tmp_path / "B1" / "picker-unavailable" / "result.json"
    record = json.loads(path.read_text())
    record["composition_sha256"] = "a" * 64
    path.write_text(json.dumps(record))
    report, code = run_aggregate(contract, tmp_path)
    assert code == 3 and "stale-composition" in next(r for r in report["required"] if r["exercise_id"] == "picker-unavailable")["issues"]


def test_stale_contract_and_old_results_hold(tmp_path, contract, pass_record):
    full_pass_set(tmp_path, contract, pass_record)
    report, code = aggregate(contract=contract, composition_id="B1", tier="cpu", run_dirs=[tmp_path],
                             now=NOW + dt.timedelta(days=30), max_age_hours=168)
    assert code == 3 and all("stale" in r["issues"] for r in report["required"])
    path = tmp_path / "B1" / "pod-drain" / "result.json"
    record = json.loads(path.read_text())
    record["environment"]["tool_versions"]["failure_contract_sha256"] = "b" * 64
    path.write_text(json.dumps(record))
    report, code = run_aggregate(contract, tmp_path)
    assert code == 3


def test_record_for_another_composition_is_an_error(tmp_path, contract, pass_record):
    full_pass_set(tmp_path, contract, pass_record)
    other = copy.deepcopy(pass_record)
    other["composition_id"] = "B3"
    write(tmp_path, other)
    _, code = run_aggregate(contract, tmp_path)
    assert code == 2


def test_failed_and_not_run_records(tmp_path, contract, pass_record):
    full_pass_set(tmp_path, contract, pass_record)
    path = tmp_path / "B1" / "pod-drain" / "result.json"
    record = json.loads(path.read_text())
    record["status"] = "FAIL"
    record["status_reason"] = "contract violated: A2"
    record["assertions"][1]["status"] = "FAIL"
    path.write_text(json.dumps(record))
    report, code = run_aggregate(contract, tmp_path)
    assert (report["decision"], code) == ("FAIL", 1)


def test_invalid_record_is_an_error(tmp_path, contract, pass_record):
    full_pass_set(tmp_path, contract, pass_record)
    path = tmp_path / "B1" / "pod-drain" / "result.json"
    record = json.loads(path.read_text())
    record["assertions"] = []  # a PASS with no assertion violates the result schema
    path.write_text(json.dumps(record))
    _, code = run_aggregate(contract, tmp_path)
    assert code == 2


def test_empty_plan_cannot_pass(tmp_path, contract):
    plan = make_plan(ROOT, "B1", "cpu", ["candidate-stop-inferencepool"])
    report, code = run_aggregate(contract, tmp_path, plan=plan)
    assert (report["decision"], code) == ("ERROR", 2)


def test_plan_from_another_contract_is_an_error(tmp_path, contract, pass_record):
    full_pass_set(tmp_path, contract, pass_record)
    plan = make_plan(ROOT, "B1", "cpu", None)
    plan["contract_sha256"] = "c" * 64
    _, code = run_aggregate(contract, tmp_path, plan=plan)
    assert code == 2


def test_the_real_plan_holds_until_every_required_exercise_has_an_adapter(tmp_path, contract):
    plan = make_plan(ROOT, "B1", "cpu", None)
    assert plan["required_total"] > plan["required_executable"] == 5
    report, code = run_aggregate(contract, tmp_path, plan=plan)
    assert code == 3 and all(r["status"] == "NOT_RUN" for r in report["required"])


def test_summary_csv_is_versioned_and_write_once(tmp_path, contract, pass_record, result_schema):
    run_dir = tmp_path / pass_record["run_id"]
    write(run_dir, pass_record)
    target, problems, count = write_summary(run_dir, result_schema)
    assert count == 1 and not problems
    header, row = target.read_text().splitlines()[:2]
    assert header.split(",") == list(COLUMNS)
    assert row.startswith(f"{SUMMARY_SCHEMA_VERSION},{pass_record['run_id']},B1,")
    target.write_text(target.read_text() + "tampered\n")
    _, problems, _ = write_summary(run_dir, result_schema)
    assert problems and "immutable" in problems[0]


def test_contract_cross_reference_checks(contract):
    broken = copy.deepcopy(contract.data)
    picker = next(e for e in broken["exercises"] if e["id"] == "picker-unavailable")
    picker["tiers"]["cpu"]["assertions"] = [a for a in picker["tiers"]["cpu"]["assertions"] if a["kind"] != "runner-rto"]
    picker["tiers"]["cpu"]["profile"] = "no-such-profile"
    storage = next(e for e in broken["exercises"] if e["id"] == "storage-unavailable")
    storage["tiers"]["cpu"].pop("reason")
    problems = check_contract(Contract(root=ROOT, data=broken, sha256="x"))
    joined = " ".join(problems)
    assert "runner-recovery and runner-rto" in joined and "unknown profile" in joined and "needs a reason" in joined


def test_contract_keeps_policy_expected_and_observed_apart(contract):
    for exercise in contract.exercises():
        observed = exercise["observed_behavior"]
        assert exercise["policy_target"] and exercise["expected_behavior"]
        if observed["status"] == "not-observed":
            assert not observed.get("runs") and not observed["evidence"]
        else:  # an observation must name its run, scope and evidence
            assert observed["runs"] and all(r["run_id"] and r["evidence"] and r["validation_scope"] for r in observed["runs"])
            assert all((ROOT / e).exists() for e in observed["evidence"])
    observed_ids = [e["id"] for e in contract.exercises() if e["observed_behavior"]["status"] != "not-observed"]
    assert observed_ids == ["picker-unavailable"]
    pending = contract.exercise("picker-unavailable")["pending_decisions"][0]
    assert pending["status"] == "pending-owner-review"
    picker = contract.exercise("picker-unavailable")
    assert {d["id"]: d["status"] for d in picker["discrepancies"]} == {
        "D-picker-failopen": "confirmed-by-test", "D-picker-drain-window": "observed-pending-owner-decision"}
    for exercise in contract.exercises():
        for timing in exercise.get("configured_timings", []):
            assert timing["kind"] != "deadline"


def test_cli_plan_is_read_only_and_valid(tmp_path, capsys):
    assert main(["--repo-root", str(ROOT), "plan", "--composition", "B1", "--tier", "cpu", "--exercise", "picker-unavailable"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["exercises"][0]["expected_record"] == "executed"
    out = tmp_path / "plan.json"
    assert main(["--repo-root", str(ROOT), "plan", "--composition", "B1", "--tier", "cpu", "--output", str(out)]) == 0
    assert main(["--repo-root", str(ROOT), "plan", "--composition", "B1", "--tier", "cpu", "--output", str(out)]) == 2  # never overwritten


def test_cli_refuses_b2_and_gpu_runs(tmp_path, capsys):
    assert main(["--repo-root", str(ROOT), "plan", "--composition", "B2", "--tier", "cpu"]) == 2
    assert "no lock file" in capsys.readouterr().err
    args = ["--repo-root", str(ROOT), "run", "--composition", "B1", "--tier", "gpu", "--environment", "x", "--env-file", "x",
            "--allowlist", "x", "--exercise", "picker-unavailable"]
    assert main(args) == 2


def test_cli_run_without_allowlist_is_refused_before_any_cluster_call(tmp_path, monkeypatch, capsys):
    def no_kubectl(*args, **kwargs):
        raise AssertionError("kubectl must not run")

    monkeypatch.setattr("subprocess.run", no_kubectl)
    args = ["--repo-root", str(ROOT), "run", "--composition", "B1", "--tier", "cpu", "--environment", "approved-local",
            "--env-file", str(tmp_path / "lab.env"), "--allowlist", str(tmp_path / "absent.yaml"), "--exercise", "picker-unavailable",
            "--results-dir", str(tmp_path / "results")]
    assert main(args) == 2
    assert "denied by default" in capsys.readouterr().err


def test_cli_summarize_and_aggregate(tmp_path, contract, pass_record, capsys):
    run_dir = tmp_path / pass_record["run_id"]
    write(run_dir, pass_record)
    assert main(["--repo-root", str(ROOT), "summarize", "--run-dir", str(run_dir)]) == 0
    assert main(["--repo-root", str(ROOT), "aggregate", "--composition", "B1", "--tier", "cpu", "--run-dir", str(run_dir),
                 "--max-age-hours", "100000"]) == 3
    assert main(["--repo-root", str(ROOT), "validate-contract"]) == 0
