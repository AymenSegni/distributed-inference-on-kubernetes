# Provenance: composed for DI-OPERATE-01 (M9). Validation status: these are the unit tests.
"""CLI exit codes, the registry lock check and the evidence record."""

from __future__ import annotations

import hashlib
import json

from gate_fixtures import cases
from qgate import REPO_ROOT, schemas
from qgate.cli import main

REGISTRY = REPO_ROOT / "compositions" / "registry.yaml"
CASES = cases()


def write(tmp_path, name, text):
    p = tmp_path / f"{name}.json"
    p.write_text(text)
    return p


def test_exit_codes(tmp_path):
    expected = {"passing-candidate": 0, "new-canary-failure": 1, "missing-request-goodput": 2, "malformed-json": 3,
                "nonfinite-values": 3, "unknown-schema-version": 3}
    for name, code in expected.items():
        out = tmp_path / f"{name}.decision.json"
        assert main(["gate", str(write(tmp_path, name, CASES[name]["text"])), "--out", str(out)]) == code, name
        assert schemas.errors(json.loads(out.read_text()), "quality-gate-decision.schema.json") == []


def test_evidence_record_is_valid(tmp_path):
    for name in ("passing-candidate", "new-canary-failure", "missing-request-goodput", "malformed-json"):
        ev = tmp_path / f"{name}.ev.json"
        main(["gate", str(write(tmp_path, name, CASES[name]["text"])), "--out", str(tmp_path / "d.json"),
              "--evidence-out", str(ev), "--run-id", f"unit-{name}"])
        rec = json.loads(ev.read_text())
        assert schemas.errors(rec, "evidence-result.schema.json") == []
        assert rec["check_kind"] == "release" and rec["check_id"] == "promotion-gate"


def test_registry_rejects_fixture_lock_hashes(tmp_path):
    p = write(tmp_path, "pass", CASES["passing-candidate"]["text"])
    assert main(["gate", str(p), "--out", str(tmp_path / "d.json"), "--registry", str(REGISTRY)]) == 3


def test_registry_accepts_the_real_lock_hash(tmp_path):
    lock_sha = hashlib.sha256((REPO_ROOT / "compositions" / "b1-operating-target.lock.yaml").read_bytes()).hexdigest()
    doc = json.loads(CASES["passing-candidate"]["text"])
    old = doc["candidate"]["composition_sha256"]
    text = json.dumps(doc).replace(old, lock_sha)
    doc = json.loads(text)
    doc["baseline"]["composition_sha256"] = lock_sha
    p = write(tmp_path, "pass-real-lock", json.dumps(doc))
    assert main(["gate", str(p), "--out", str(tmp_path / "d.json"), "--registry", str(REGISTRY)]) == 0


def test_validation_commands():
    ex = REPO_ROOT / "quality" / "examples"
    assert main(["dataset", str(ex / "datasets" / "support-golden.manifest.yaml")]) == 0
    assert main(["record", str(ex / "eval-record.yaml")]) == 0
    assert main(["judge", str(ex / "judge-calibration.example.yaml")]) == 0
    assert main(["provenance", str(ex / "adapter-provenance.example.yaml"), "--adapter-dir", str(ex / "synthetic-adapter"),
                 "--lock", str(REPO_ROOT / "compositions" / "b1-operating-target.lock.yaml")]) == 0
    assert main(["record", str(REPO_ROOT / "quality" / "tests" / "regression" / "part15-record-as-published.yaml.txt")]) == 1


def test_unknown_lock_hash_is_null_not_a_placeholder(tmp_path):
    ev = tmp_path / "ev.json"
    code = main(["gate", str(write(tmp_path, "malformed", CASES["malformed-json"]["text"])), "--out", str(tmp_path / "d.json"),
                 "--evidence-out", str(ev), "--run-id", "unit-unknown-hash"])
    rec = json.loads(ev.read_text())
    assert code == 3
    assert rec["composition_sha256"] is None and rec["status"] == "NOT_RUN"
    assert "0" * 64 not in ev.read_text()
    assert schemas.errors(rec, "evidence-result.schema.json") == []


def test_all_zero_lock_hash_holds(tmp_path):
    doc = json.loads(CASES["passing-candidate"]["text"])
    doc["candidate"]["composition_sha256"] = "0" * 64
    out, ev = tmp_path / "d.json", tmp_path / "ev.json"
    code = main(["gate", str(write(tmp_path, "zero-hash", json.dumps(doc))), "--out", str(out),
                 "--evidence-out", str(ev), "--run-id", "unit-zero-hash"])
    decision = json.loads(out.read_text())
    assert code == 3 and decision["decision"] == "HOLD" and "placeholder" in decision["input_errors"][0]
    assert json.loads(ev.read_text())["composition_sha256"] is None
