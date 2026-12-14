# Provenance: composed for DI-OPERATE-01 (M9, F27). Validation status: these are the unit tests.
"""The corrected evaluation record parses and validates; the published one does not parse."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from qgate import REPO_ROOT, dataset, schemas

RECORD = REPO_ROOT / "quality" / "examples" / "eval-record.yaml"
PUBLISHED = Path(__file__).resolve().parent / "regression" / "part15-record-as-published.yaml.txt"


def test_corrected_record_is_valid():
    assert dataset.check_record(RECORD) == []


def test_corrected_record_has_nested_paired_comparison():
    rec = yaml.safe_load(RECORD.read_text())
    assert isinstance(rec["paired_comparison"], dict) and "interval" in rec["paired_comparison"]
    assert rec["thinking"] == "on"   # a string, not YAML 1.1's boolean


def test_published_record_is_not_valid_yaml():
    with pytest.raises(yaml.YAMLError) as exc:
        yaml.safe_load(PUBLISHED.read_text())
    assert "mapping values are not allowed" in str(exc.value)
    assert dataset.check_record(PUBLISHED)[0].startswith("not valid YAML")


def test_published_thinking_on_is_a_boolean_under_yaml_1_1():
    assert yaml.safe_load("thinking: on") == {"thinking": True}


def mutate(tmp_path, **changes):
    rec = yaml.safe_load(RECORD.read_text())
    for k, v in changes.items():
        cur = rec
        parts = k.split(".")
        for p in parts[:-1]:
            cur = cur[p]
        cur[parts[-1]] = v
    path = tmp_path / "r.yaml"
    path.write_text(yaml.safe_dump(rec))
    return path


def test_interval_must_contain_the_estimate(tmp_path):
    path = mutate(tmp_path, **{"paired_comparison.mean_difference": 0.2, "paired_comparison.interval": {"lower": -0.1, "upper": 0.1}})
    assert any("outside its interval" in e for e in dataset.check_record(path))


def test_placeholder_rejected(tmp_path):
    path = mutate(tmp_path, **{"image.reference": "vllm/vllm-openai:<patched release>"})
    assert any("placeholder" in e for e in dataset.check_record(path))


def test_evaluation_type_is_required(tmp_path):
    rec = yaml.safe_load(RECORD.read_text())
    del rec["evaluation_type"]
    assert schemas.errors(rec, "quality-eval-record.schema.json")


def test_non_synthetic_record_needs_digest(tmp_path):
    path = mutate(tmp_path, **{"image.digest": None, "synthetic": False})
    assert any("digest" in e for e in dataset.check_record(path))
