# Provenance: composed for DI-OPERATE-01 (M8, F07). Validation status: these are the unit tests.
"""Placement: contract-review reaches only eligible pools; unsafe routing is rejected."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
import yaml

from govtools import REPO_ROOT, placement

POLICY = REPO_ROOT / "governance" / "placement" / "policy.yaml"
ROUTING = REPO_ROOT / "governance" / "placement" / "routing.yaml"
FIX = Path(__file__).resolve().parent / "fixtures" / "placement"


@pytest.fixture
def policy():
    return yaml.safe_load(POLICY.read_text())


@pytest.fixture
def routing():
    return yaml.safe_load(ROUTING.read_text())


def fixture_pool(policy, pool_id, manifest):
    p = copy.deepcopy(policy)
    for pool in p["pools"]:
        if pool["id"] == pool_id:
            pool["manifest"] = str((FIX / manifest).relative_to(REPO_ROOT))
    return p


def test_committed_policy_and_routing_pass(policy, routing):
    result = placement.check(policy, routing)
    assert result["status"] == "PASS", result["findings"]
    assert result["pools"]["contract-review-volatile"]["tiers"] == ["gpu"]
    assert result["pools"]["support-assistant"]["tiers"] == ["cpu-host-memory", "gpu"]
    assert result["pools"]["support-assistant"]["plaintext_kv_transfer"] is True


def test_contract_review_to_shared_pool_rejected(policy, routing):
    r = copy.deepcopy(routing)
    r["routes"].append({"tenant": "contract-review", "pool": "support-assistant", "isolation_mechanism": "pool"})
    findings = placement.check(policy, r)["findings"]
    assert any("dedicated pool" in f for f in findings)
    assert any("plaintext" in f for f in findings)
    assert any("does not admit" in f for f in findings)


def test_request_flag_isolation_rejected(policy, routing):
    r = copy.deepcopy(routing)
    r["routes"][2]["isolation_mechanism"] = "request-flag"
    assert any("per-request flag" in f for f in placement.check(policy, r)["findings"])


def test_other_tenant_on_dedicated_pool_rejected(policy, routing):
    r = copy.deepcopy(routing)
    r["routes"].append({"tenant": "helpdesk", "pool": "contract-review-volatile", "isolation_mechanism": "pool"})
    findings = placement.check(policy, r)["findings"]
    assert any("dedicated to contract-review" in f for f in findings)


def test_unrouted_tenant_rejected(policy, routing):
    r = copy.deepcopy(routing)
    r["routes"] = [x for x in r["routes"] if x["tenant"] != "contract-review"]
    assert any("no route" in f for f in placement.check(policy, r)["findings"])


def test_unknown_tenant_rejected(policy, routing):
    r = copy.deepcopy(routing)
    r["routes"].append({"tenant": "quality-eval", "pool": "support-assistant", "isolation_mechanism": "pool"})
    assert any("unknown tenant" in f for f in placement.check(policy, r)["findings"])


@pytest.mark.parametrize("manifest,expected", [
    ("pool-filesystem-tier.yaml", "not allowed"),
    ("pool-lmcache.yaml", "not allowed"),
    ("pool-kv-events.yaml", "KV events"),
    ("pool-request-logging.yaml", "logging is on"),
    ("pool-debug-logging.yaml", "logging is on"),
    ("pool-dev-mode.yaml", "development endpoints"),
    ("pool-args-from-secret.yaml", "not fully readable"),
])
def test_unsafe_pool_configurations_rejected(policy, routing, manifest, expected):
    p = fixture_pool(policy, "contract-review-volatile", manifest)
    findings = placement.check(p, routing)["findings"]
    assert any(expected in f for f in findings), findings


def test_declared_volatile_but_persistent_rejected(policy, routing):
    p = fixture_pool(policy, "contract-review-volatile", "pool-filesystem-tier.yaml")
    assert any("declared volatile" in f for f in placement.check(p, routing)["findings"])


def test_httproutes_are_read_and_checked(policy):
    result = placement.check(policy, None, FIX / "httproutes-unsafe.yaml")
    findings = result["findings"]
    assert any("contract-review -> pool support-assistant" in f for f in findings)
    assert any("no governance.dik8s.io/tenant label" in f for f in findings)


def test_httproutes_safe(policy):
    assert placement.check(policy, None, FIX / "httproutes-safe.yaml")["status"] == "PASS"


def test_schema_error_is_error(policy, routing):
    p = copy.deepcopy(policy)
    p["tenants"][0]["requires"]["kv_events"] = "sometimes"
    assert placement.check(p, routing)["status"] == "ERROR"


def test_result_states_preset_residual(policy, routing):
    assert "presets" in placement.check(policy, routing)["limitations"][0]
