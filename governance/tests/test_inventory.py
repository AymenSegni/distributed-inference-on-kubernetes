# Provenance: composed for DI-OPERATE-01 (M8, F07, F22). Validation status: these are the unit tests.
"""The data inventory: schema, coverage, and no unsupported erasure claims."""

from __future__ import annotations

import copy

import pytest

from govtools import inventory


@pytest.fixture
def doc():
    return inventory.load()


def test_committed_inventory_passes(doc):
    assert inventory.check(doc) == []


def test_all_fifteen_original_rows_required(doc):
    d = copy.deepcopy(doc)
    d["categories"] = [c for c in d["categories"] if c["original_row"] != 7]
    assert any("fifteen rows" in e for e in inventory.check(d))


@pytest.mark.parametrize("cid", sorted(inventory.REQUIRED_F22))
def test_f22_stores_required(doc, cid):
    d = copy.deepcopy(doc)
    d["categories"] = [c for c in d["categories"] if c["id"] != cid]
    d["operations"] = [dict(o, applies_to=[a for a in o["applies_to"] if a != cid] or ["gcs-live-objects"])
                       for o in d["operations"]]
    assert any("F22 stores missing" in e for e in inventory.check(d))


def test_physical_erasure_cannot_be_offered(doc):
    d = copy.deepcopy(doc)
    op = next(o for o in d["operations"] if o["kind"] == "physical-erasure")
    op["available_in_production"] = True
    assert any("physical erasure" in e for e in inventory.check(d))


def test_no_assurance_level_claims_erasure(doc):
    d = copy.deepcopy(doc)
    d["categories"][0]["assurance"] = "physically-erased"
    assert any(e.startswith("schema:") for e in inventory.check(d))


@pytest.mark.parametrize("phrase", ["A rolling restart is the only purge", "deletion is guaranteed deletion",
                                    "data is erased on restart"])
def test_unconditional_wording_rejected(doc, phrase):
    d = copy.deepcopy(doc)
    d["categories"][5]["deletion"] = phrase
    assert any("wording" in e for e in inventory.check(d))


def test_in_memory_store_cannot_have_storage_deletion(doc):
    d = copy.deepcopy(doc)
    op = next(o for o in d["operations"] if o["id"] == "object-deletion")
    op["applies_to"].append("gpu-kv-cache")
    assert any("in-memory store" in e for e in inventory.check(d))


def test_effective_retention_needs_evidence(doc):
    d = copy.deepcopy(doc)
    d["categories"][1]["retention"]["effective_value"] = "30 days"
    assert any("without evidence" in e for e in inventory.check(d))


def test_soft_delete_defaults_stated(doc):
    d = copy.deepcopy(doc)
    soft = next(c for c in d["categories"] if c["id"] == "gcs-soft-deleted-objects")
    soft["default_state"] = "Objects are deleted immediately"
    assert any("documented default" in e for e in inventory.check(d))


def test_unknown_operation_target_rejected(doc):
    d = copy.deepcopy(doc)
    d["operations"][0]["applies_to"].append("no-such-store")
    assert any("unknown category" in e for e in inventory.check(d))


def test_pod_replacement_is_logical_only(doc):
    op = next(o for o in doc["operations"] if o["id"] == "pod-replacement")
    assert op["assurance"] == "logical-only" and "sanitization" in op["does_not_establish"]


def test_owners_are_roles_not_people(doc):
    d = copy.deepcopy(doc)
    d["categories"][0]["owner"] = "Jane Example"
    assert any(e.startswith("schema:") for e in inventory.check(d))
