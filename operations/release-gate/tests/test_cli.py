"""CLI exit codes and the gate's own evidence record."""

from __future__ import annotations

import json

import jsonschema
from conftest import LOCKS, NOW, SCHEMAS, iso, materialize

from release_gate.cli import main

EVIDENCE_SCHEMA = json.loads((SCHEMAS / "evidence-result.schema.json").read_text())


def valid_record(path):
    rec = json.loads(path.read_text())
    jsonschema.Draft202012Validator(EVIDENCE_SCHEMA, format_checker=jsonschema.FormatChecker()).validate(rec)
    return rec


def run(tmp_path, scenario, extra=()):
    ev = tmp_path / "ev"
    materialize(scenario, ev)
    args = ["evaluate", "--composition", scenario["composition"], "--lock", str(LOCKS.get(scenario["composition"], LOCKS["B1"])),
            "--environment", scenario["environment"], "--evidence", str(ev), "--now", iso(NOW),
            "--output", str(tmp_path / "decision.json"), "--record", str(tmp_path / "record.json"), *extra]
    for c in scenario["classes"]:
        args += ["--change-class", c]
    return main(args)


def test_exit_codes_and_records(tmp_path):
    rc = run(tmp_path / "a", {"composition": "B1", "environment": "staging", "classes": ["in-place"]})
    assert rc == 0
    rec = valid_record(tmp_path / "a" / "record.json")
    assert rec["status"] == "PASS" and rec["check_kind"] == "release" and rec["check_id"] == "release-gate"

    rc = run(tmp_path / "h", {"composition": "B1", "environment": "production", "classes": ["in-place"], "start": "none"})
    assert rc == 2
    assert valid_record(tmp_path / "h" / "record.json")["status"] == "INCONCLUSIVE"

    rc = run(tmp_path / "r", {"composition": "B1", "environment": "staging", "classes": ["webhook-rejected"]})
    assert rc == 1
    assert valid_record(tmp_path / "r" / "record.json")["status"] == "FAIL"


def test_errors_never_promote(tmp_path):
    (tmp_path / "e").mkdir()
    rc = run(tmp_path / "e", {"composition": "B1", "environment": "staging", "classes": ["canary"], "start": "none"})
    assert rc == 3
    rec = valid_record(tmp_path / "e" / "record.json")
    assert rec["status"] == "ERROR" and "unknown change class" in rec["status_reason"]
    assert not (tmp_path / "e" / "decision.json").exists()


def test_wrong_lock_for_composition_is_an_error(tmp_path):
    rc = run(tmp_path / "l", {"composition": "B3", "environment": "staging", "classes": ["in-place"], "start": "none"}, extra=())
    assert rc == 2  # B3 with its own lock and no evidence holds
    ev = tmp_path / "l2"
    ev.mkdir()
    rc = main(["evaluate", "--composition", "B3", "--lock", str(LOCKS["B1"]), "--environment", "staging",
               "--change-class", "in-place", "--evidence", str(ev), "--now", iso(NOW)])
    assert rc == 3


def test_check_policy_command():
    assert main(["check-policy"]) == 0
