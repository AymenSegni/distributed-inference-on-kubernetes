"""F50, F51: security cases emit records the common schema accepts, and the
lab cases are collected (and skipped) without a lab."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest

from di_security import evidence

SCHEMA = json.loads(evidence.SCHEMA.read_text())


def validate(record):
    jsonschema.Draft202012Validator(SCHEMA, format_checker=jsonschema.FormatChecker()).validate(record)


def test_pass_fail_and_hold_records_validate(tmp_path):
    rec = evidence.Record("security-route-allowlist", artifacts=[evidence.ROOT / "manifests/09-security/40-inference-route.yaml"])
    rec.check("a", "5.1", 404, 404, True)
    passed = rec.finish()
    assert passed["status"] == "PASS"
    validate(passed)
    path = evidence.write(passed, tmp_path)
    assert json.loads(path.read_text())["composition_sha256"] == evidence.sha256_file(evidence.LOCKS["B1"])

    rec.check("b", "5.1", 404, 200, False)
    failed = rec.finish()
    assert failed["status"] == "FAIL"
    validate(failed)

    for status in ("SKIPPED", "ERROR", "INCONCLUSIVE"):
        validate(evidence.Record("security-quota-per-tenant").finish(status, "lab input missing"))
    not_run = evidence.Record("security-quota-per-tenant").finish("NOT_RUN", "not executed")
    validate(not_run)
    assert not_run["composition_sha256"] is None


def test_a_pass_without_assertions_is_impossible():
    rec = evidence.Record("security-route-allowlist")
    assert rec.finish()["status"] == "FAIL"
    forged = rec.finish("PASS")
    with pytest.raises(jsonschema.ValidationError):
        validate(forged)


def test_lab_cases_skip_without_a_lab():
    here = Path(__file__).parent
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(here / "cases")],
        capture_output=True, text=True, cwd=here, env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(here)},
    )
    assert out.returncode == 0, out.stdout + out.stderr
    assert "skipped" in out.stdout and "passed" not in out.stdout and "failed" not in out.stdout
