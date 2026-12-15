"""Spec 9.4 / F51: release-gate decisions for missing, mismatched, stale,
duplicate, failed, held and qualified evidence (tests/fixtures/scenarios)."""

from __future__ import annotations

import json

import jsonschema
import pytest
from conftest import CLASSES, LOCKS, NOW, POLICY, ROOT, SCHEMAS, materialize, scenarios

from release_gate.gate import evaluate, load_evidence, load_policy

DECISION_SCHEMA = json.loads((SCHEMAS / "release-decision.schema.json").read_text())


def decide(scenario: dict, tmp_path):
    evdir = tmp_path / "evidence"
    materialize(scenario, evdir)
    policy = load_policy(POLICY, CLASSES, SCHEMAS)
    evidence, issues = load_evidence([evdir], SCHEMAS / "evidence-result.schema.json", NOW)
    return evaluate(
        policy,
        composition_id=scenario["composition"],
        lock_path=LOCKS[scenario["composition"]],
        registry_path=ROOT / "compositions" / "registry.yaml",
        environment=scenario["environment"],
        change_classes=scenario["classes"],
        evidence=evidence,
        evidence_issues=issues,
        now=NOW,
        repo_root=ROOT,
    )


@pytest.mark.parametrize("name,scenario", scenarios(), ids=[n for n, _ in scenarios()])
def test_scenario(name, scenario, tmp_path):
    d = decide(scenario, tmp_path)
    jsonschema.Draft202012Validator(DECISION_SCHEMA, format_checker=jsonschema.FormatChecker()).validate(d)
    exp = scenario["expect"]
    by_check = {r["check"]: r for r in d["requirements"]}
    assert d["decision"] == exp["decision"], json.dumps(d["requirements"], indent=1)
    for check, reason in exp.get("held", {}).items():
        assert by_check[check]["outcome"] == "HELD", by_check[check]
        assert reason in by_check[check]["reason"], by_check[check]
    for check in exp.get("failed", []):
        assert by_check[check]["outcome"] == "FAILED"
    for code in exp.get("issues", []):
        assert code in {i["code"] for i in d["issues"]}
    if "human_approval" in exp:
        assert d["requires_human_approval"] is exp["human_approval"]
    if "approvers" in exp:
        assert d["approvers"] == exp["approvers"]
    if exp.get("all_held"):
        assert d["requirements"] and all(r["outcome"] == "HELD" and r["reason"] == "missing" for r in d["requirements"])
    if d["decision"] == "PROMOTE_ELIGIBLE":
        assert all(r["outcome"] in ("SATISFIED", "OPTIONAL_ABSENT") for r in d["requirements"])


def test_every_gpu_requirement_rejects_a_cpu_pass(tmp_path):
    """For each GPU check the policy can require, a CPU pass alone holds."""
    policy = load_policy(POLICY, CLASSES, SCHEMAS)
    gpu = [c for c in policy.catalog.values() if c["min_scope"] == "gpu-validated"]
    assert gpu
    for check in gpu:
        scenario = {
            "composition": "B1",
            "environment": "production",
            "classes": ["stop-apply-start", "route-only", "in-place"],
            "mutations": [
                {"op": "set", "check": check["id"], "field": "validation_scope", "value": "integration-validated"},
                {"op": "set", "check": check["id"], "field": "integration_subtype", "value": "cpu-simulator"},
                {"op": "set", "check": check["id"], "field": "environment.kind", "value": "kind-cpu"},
            ],
        }
        d = decide(scenario, tmp_path / check["id"])
        r = next(r for r in d["requirements"] if r["check"].endswith(":" + check["id"]))
        assert r["outcome"] == "HELD" and "insufficient-scope" in r["reason"], (check["id"], r)
        assert d["decision"] == "HOLD"


def test_scenarios_cover_the_required_cases():
    names = " ".join(n for n, _ in scenarios())
    for case in ("missing", "mismatched", "stale", "duplicate", "qualified", "held", "failed", "cpu-pass-for-gpu"):
        assert case in names, case
