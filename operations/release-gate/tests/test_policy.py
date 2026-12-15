"""Policy and change-class files: schema, cross references, and the rules the
gate relies on (unknown checks are errors, GPU checks admit only GPU labs)."""

from __future__ import annotations

import copy

import pytest
import yaml
from conftest import CLASSES, POLICY, SCHEMAS

from release_gate.gate import InputError, load_policy


def test_shipped_policy_and_classes_load():
    p = load_policy(POLICY, CLASSES, SCHEMAS)
    assert set(p.classes) == {"in-place", "picker-recreate", "route-only", "webhook-rejected", "stop-apply-start"}
    assert p.raw["promotable"]["production"] == ["B1"]
    assert "B2" not in p.raw["requirements"]


def test_generation_changing_fields_are_never_in_place():
    classes = {c["id"]: c for c in yaml.safe_load(CLASSES.read_text())["classes"]}
    forbidden = " ".join(classes["in-place"]["forbidden_triggers"])
    for field in ("engine image", "model.uri", "tokenizer", "adapters", "--kv-transfer-config"):
        assert field in forbidden


def test_weighted_pool_canary_is_listed_unsupported():
    raw = yaml.safe_load(POLICY.read_text())
    unsupported = {u["id"]: u for u in raw["release_strategy"]["unsupported"]}
    assert "weighted-inferencepool-canary" in unsupported and "weight-zero-rollback" in unsupported
    assert "v1.10.1" in unsupported["weighted-inferencepool-canary"]["reason"]


def mutated(tmp_path, fn):
    raw = yaml.safe_load(POLICY.read_text())
    raw = copy.deepcopy(raw)
    fn(raw)
    path = tmp_path / "policy.yaml"
    path.write_text(yaml.safe_dump(raw))
    return path


@pytest.mark.parametrize(
    "name,fn,message",
    [
        ("unknown check", lambda r: r["requirements"]["B1"]["always"]["staging"].append("not-a-check"), "unknown check"),
        ("unknown class", lambda r: r["requirements"]["B1"].update({"blue-green": {"staging": []}}), "unknown change class"),
        ("gpu check on cpu", lambda r: next(c for c in r["checks"] if c["id"] == "kv-lease-expiry")["environment_kinds"].append("kind-cpu"), "GPU check"),
        ("missing env", lambda r: r["requirements"]["B1"]["in-place"].pop("production"), "is missing"),
        ("B2 requirements", lambda r: r["requirements"].update({"B2": {"always": {}}}), "B2"),
        ("duplicate check", lambda r: r["checks"].append(dict(r["checks"][0])), "listed twice"),
        ("unknown optional", lambda r: r["optional"].append({"id": "nope", "environments": ["staging"], "reason": "a long enough reason"}), "optional"),
    ],
)
def test_policy_errors(tmp_path, name, fn, message):
    with pytest.raises(InputError, match=message):
        load_policy(mutated(tmp_path, fn), CLASSES, SCHEMAS)
