# Provenance: composed for DI-OPERATE-01 (M9, spec 12.4). Validation status: these are the unit tests.
"""Adapter provenance: digests, mutation after verification, lineage and promotion rules."""

from __future__ import annotations

import shutil

import pytest
import yaml

from qgate import REPO_ROOT, provenance

EX = REPO_ROOT / "quality" / "examples"
RECORD = EX / "adapter-provenance.example.yaml"
LOCK = REPO_ROOT / "compositions" / "b1-operating-target.lock.yaml"


@pytest.fixture
def adapter(tmp_path):
    d = tmp_path / "adapter"
    shutil.copytree(EX / "synthetic-adapter", d)
    return d


def write(tmp_path, rec):
    p = tmp_path / "rec.yaml"
    p.write_text(yaml.safe_dump(rec))
    return p


def rec():
    return yaml.safe_load(RECORD.read_text())


def test_example_record_is_consistent(adapter):
    assert provenance.check(RECORD, adapter, LOCK) == []


def test_mutated_file_detected(adapter):
    (adapter / "weights.synthetic.txt").write_text("changed after verification\n")
    assert any("digest changed" in e for e in provenance.check(RECORD, adapter))


def test_added_file_detected(adapter):
    (adapter / "extra.bin").write_text("x")
    assert any("not in the signed manifest" in e for e in provenance.check(RECORD, adapter))


def test_removed_file_detected(adapter):
    (adapter / "adapter_config.json").unlink()
    assert any("missing on disk" in e for e in provenance.check(RECORD, adapter))


def test_manifest_digest_recomputed(tmp_path):
    r = rec()
    r["adapter"]["manifest_sha256"] = "0" * 64
    assert any("manifest_sha256" in e for e in provenance.check(write(tmp_path, r)))


def test_base_revision_must_match_lock(tmp_path):
    r = rec()
    r["base_model"]["revision"] = "f" * 40
    assert any("differs from the lock" in e for e in provenance.check(write(tmp_path, r), lock=LOCK))


def promoted(r):
    r["promotion"] = {"status": "promoted", "approved_by_role": "ROLE:release-owner"}
    r["signing"].update(verified_at_publication="verify-pub-1", verified_before_load="verify-load-1")
    r["evaluation"] = {"gate_run_id": "gate-1", "decision": "PROMOTE_ELIGIBLE", "paired_record_run_ids": ["fp8-paired-1"]}
    return r


def test_fully_evidenced_promotion_passes(tmp_path):
    assert provenance.check(write(tmp_path, promoted(rec()))) == []


@pytest.mark.parametrize("change,expected", [
    (lambda r: r["evaluation"].update(decision="HOLD"), "PROMOTE_ELIGIBLE"),
    (lambda r: r["signing"].update(verified_before_load=None), "before load"),
    (lambda r: r["signing"].update(verified_at_publication=None), "publication"),
    (lambda r: r["promotion"].update(approved_by_role=None), "approver"),
    (lambda r: r["datasets"][0].update(privacy_review="pending"), "privacy review"),
    (lambda r: r["rollout"].update(path="inference-model-rewrite"), "InferenceModelRewrite"),
    (lambda r: r["evaluation"].update(paired_record_run_ids=[]), "served precision"),
])
def test_promotion_without_evidence_rejected(tmp_path, change, expected):
    r = promoted(rec())
    change(r)
    assert any(expected in e for e in provenance.check(write(tmp_path, r)))


def test_rewrite_rollout_with_qualification_evidence_allowed(tmp_path):
    r = promoted(rec())
    r["rollout"] = {"path": "inference-model-rewrite", "qualification_ref": "integration-run-1"}
    assert provenance.check(write(tmp_path, r)) == []
