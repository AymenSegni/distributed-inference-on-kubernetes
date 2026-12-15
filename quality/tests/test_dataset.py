# Provenance: composed for DI-OPERATE-01 (M9, F26, F28). Validation status: these are the unit tests.
"""Dataset manifests and items: explicit evaluation types, no leakage, independent release test."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest
import yaml

from qgate import REPO_ROOT, dataset

EX = REPO_ROOT / "quality" / "examples" / "datasets"
MANIFEST = EX / "support-golden.manifest.yaml"


def items():
    return [json.loads(line) for line in (EX / "support-golden.synthetic.jsonl").read_text().splitlines()]


def write_set(tmp_path: Path, its: list[dict], **manifest_changes) -> Path:
    text = "".join(json.dumps(i) + "\n" for i in its)
    (tmp_path / "items.jsonl").write_text(text)
    m = yaml.safe_load(MANIFEST.read_text())
    m.update(items_file="items.jsonl", items_sha256=hashlib.sha256(text.encode()).hexdigest(), **manifest_changes)
    path = tmp_path / "manifest.yaml"
    path.write_text(yaml.safe_dump(m))
    return path


def test_example_manifest_is_valid():
    assert dataset.check_manifest(MANIFEST) == []


def test_every_evaluation_type_is_exercised():
    assert {i["evaluation_type"] for i in items()} == {"exact_match", "rubric", "structured_output", "tool_execution", "refusal"}


def test_string_target_without_type_is_rejected():
    it = {k: v for k, v in items()[0].items() if k != "evaluation_type"}
    assert dataset.check_items([it])


def test_rubric_given_as_bare_string_is_rejected():
    it = copy.deepcopy(items()[3])
    it["expected"] = {"target": "Answers yes or no, quotes the clause"}
    assert dataset.check_items([it])


def test_exact_match_needs_its_own_fields():
    it = copy.deepcopy(items()[0])
    it["expected"] = {"rubric_id": "x", "criteria": ["y"], "pass_threshold": 1}
    assert dataset.check_items([it])


def test_task_in_two_splits_is_leakage():
    its = items()
    leaked = copy.deepcopy(its[0])
    leaked.update(id="hd-0001-train", split="train")
    errs = dataset.check_items(its + [leaked])
    assert any("leakage" in e for e in errs)


def test_session_in_two_splits_is_leakage():
    its = items()
    other = copy.deepcopy(its[5])
    other.update(id="so-0009", task_id="so-other", split="dev-validation")
    assert any("session_id" in e for e in dataset.check_items(its + [other]))


def test_duplicate_ids_rejected():
    its = items()
    assert any("duplicate" in e for e in dataset.check_items(its + [copy.deepcopy(its[0])]))


def test_release_test_used_for_selection_is_rejected(tmp_path):
    path = write_set(tmp_path, items(), selection_log=[{"split": "release-test", "purpose": "checkpoint-selection", "run_id": "r1"}])
    assert any("development validation" in e for e in dataset.check_manifest(path))


def test_items_hash_mismatch_rejected(tmp_path):
    path = write_set(tmp_path, items())
    (tmp_path / "items.jsonl").write_text((tmp_path / "items.jsonl").read_text() + "\n")
    assert any("items_sha256" in e for e in dataset.check_manifest(path))


def test_slice_without_owner_rejected(tmp_path):
    m = yaml.safe_load(MANIFEST.read_text())
    owners = dict(m["owners_by_slice"])
    del owners["support-ops"]
    path = write_set(tmp_path, items(), owners_by_slice=owners)
    assert any("no owner" in e for e in dataset.check_manifest(path))


@pytest.mark.parametrize("sensitivity", ["redacted", "internal", "confidential"])
def test_non_synthetic_items_rejected_inside_repository(sensitivity):
    its = items()
    its[3]["sensitivity"] = sensitivity
    assert any("only synthetic" in e for e in dataset.check_items(its, in_repo=True))


def test_examples_are_synthetic():
    assert all(i["sensitivity"] == "synthetic" and "SYNTHETIC" in i["provenance"] for i in items())
