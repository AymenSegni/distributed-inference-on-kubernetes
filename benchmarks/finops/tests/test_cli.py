# Provenance: composed for DI-OPERATE-01 (M7). Validation status: these are the unit tests.
"""CLI exit codes and the common evidence record."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from finops_calc.calculator import SCHEMA_DIR, schema_errors
from finops_calc.cli import main

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
SHA = "0" * 64


def write(tmp_path: Path, data: dict, name="in.json") -> str:
    path = tmp_path / name
    path.write_text(json.dumps(data))
    return str(path)


def run_cli(tmp_path, data):
    inp = write(tmp_path, data)
    out, ev = tmp_path / "out.json", tmp_path / "ev.json"
    code = main(["calculate", inp, "--out", str(out), "--evidence-out", str(ev),
                 "--run-id", "unit-test-run", "--composition-sha256", SHA])
    return code, json.loads(out.read_text()), json.loads(ev.read_text())


def example(name):
    return json.loads((EXAMPLES / f"{name}.input.json").read_text())


def test_complete_exits_zero_and_passes(tmp_path):
    code, report, record = run_cli(tmp_path, example("synthetic-complete"))
    assert code == 0 and report["status"] == "COMPLETE" and record["status"] == "PASS"
    assert schema_errors(record, SCHEMA_DIR / "evidence-result.schema.json") == []
    assert record["check_kind"] == "cost"


def test_incomplete_exits_three_and_is_inconclusive(tmp_path):
    code, report, record = run_cli(tmp_path, example("synthetic-fleet-day"))
    assert code == 3 and record["status"] == "INCONCLUSIVE" and record["status_reason"]
    assert schema_errors(record, SCHEMA_DIR / "evidence-result.schema.json") == []


def test_invalid_exits_one_and_is_error(tmp_path):
    d = copy.deepcopy(example("synthetic-complete"))
    d["billed_lines"][0]["currency"] = "XXX"
    code, report, record = run_cli(tmp_path, d)
    assert code == 1 and report["status"] == "INVALID" and record["status"] == "ERROR"
    assert schema_errors(record, SCHEMA_DIR / "evidence-result.schema.json") == []


def test_evidence_needs_run_id(tmp_path):
    inp = write(tmp_path, example("synthetic-complete"))
    assert main(["calculate", inp, "--out", str(tmp_path / "o.json"), "--evidence-out", str(tmp_path / "e.json")]) == 2


def test_capacity_command(tmp_path, capsys):
    p = EXAMPLES / "prometheus"
    code = main(["capacity", "--capacity", str(p / "capacity.json"), "--idle", str(p / "idle.json"),
                 "--not-serving", str(p / "not-serving.json"), "--coverage", str(p / "coverage.json"),
                 "--disclosures", str(p / "disclosures.json")])
    block = json.loads(capsys.readouterr().out)
    assert code == 0 and block["telemetry_state"] == "ok" and block["gpu_hours_capacity"] == 120.5


def test_capacity_command_unknown_on_missing_file(tmp_path, capsys):
    p = EXAMPLES / "prometheus"
    (tmp_path / "empty.json").write_text("not json")
    code = main(["capacity", "--capacity", str(tmp_path / "empty.json"), "--idle", str(p / "idle.json"),
                 "--not-serving", str(p / "not-serving.json"), "--coverage", str(p / "coverage.json"),
                 "--disclosures", str(p / "disclosures.json")])
    assert code == 3 and json.loads(capsys.readouterr().out)["telemetry_state"] == "unknown"


@pytest.mark.parametrize("name", ["synthetic-complete", "synthetic-fleet-day"])
def test_examples_are_marked_synthetic(name):
    d = example(name)
    assert d["data_origin"] == "synthetic" and d["accounting"]["currency"] == "XTS"
    assert all(line["source"] == "synthetic" for line in d["billed_lines"])
