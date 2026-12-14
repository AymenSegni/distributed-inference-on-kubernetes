# Provenance: composed for DI-OPERATE-01 (M7). Validation status: these are the unit tests.
"""Unit tests for the cost calculator. Every number is a synthetic test input in
XTS (the ISO 4217 code reserved for testing). None is a price or a measurement."""

from __future__ import annotations

import copy
import json
import random
from decimal import Decimal
from pathlib import Path

import pytest

from finops_calc.calculator import REPORT_SCHEMA, run, schema_errors

HERE = Path(__file__).resolve().parent
EXAMPLES = HERE.parent / "examples"


def load_example(name: str) -> dict:
    return json.loads((EXAMPLES / f"{name}.input.json").read_text())


def calc(data: dict) -> dict:
    report = run(json.dumps(data))
    assert schema_errors(report, REPORT_SCHEMA) == [], "report must always match its schema"
    return report


@pytest.fixture
def complete() -> dict:
    return load_example("synthetic-complete")


@pytest.fixture
def mixed() -> dict:
    return load_example("synthetic-fleet-day")


# Worked examples: the committed reports are reproduced byte for byte.
@pytest.mark.parametrize("name", ["synthetic-complete", "synthetic-fleet-day"])
def test_worked_examples_match_committed_reports(name):
    report = calc(load_example(name))
    expected = json.loads((EXAMPLES / f"{name}.report.json").read_text())
    assert report == expected


def test_complete_example_is_complete_and_conserved(complete):
    r = calc(complete)
    assert r["status"] == "COMPLETE"
    assert r["ledger"]["status"] == "CONSERVED"
    assert r["ledger"]["conservation_residual"] == "0.00"


def ledger_sum(r: dict) -> Decimal:
    tenants = sum(Decimal(t["allocated_total"]) for t in r["ledger"]["tenants"])
    return tenants + Decimal(r["ledger"]["shared_unallocated"]["total"])


def test_conservation_identity_holds_exactly(mixed):
    r = calc(mixed)
    assert ledger_sum(r) == Decimal(r["ledger"]["fleet_total"]) == Decimal(r["billed_total"])


def test_conservation_randomised_ledgers(complete):
    rng = random.Random(20261214)
    for _ in range(200):
        d = copy.deepcopy(complete)
        d.pop("interruption")
        d["billed_lines"][0]["amount"] = rng.randint(100, 10**7) / 100
        d["billed_lines"][2]["amount"] = rng.randint(0, 10**6) / 100
        d["capacity_estimate"]["gpu_hours_idle"] = rng.randint(0, 96)
        for t in d["allocation"]["tenants"]:
            t["tokens"] = {k: rng.randint(0, 10**7) for k in ("uncached_input", "cached_input", "output")}
        r = calc(d)
        assert r["ledger"]["status"] == "CONSERVED", r["errors"]
        assert ledger_sum(r) == Decimal(r["billed_total"])


def test_allocation_rounding_largest_remainder(complete):
    d = copy.deepcopy(complete)
    d.pop("interruption")
    d.pop("capacity_estimate")
    d["billed_lines"] = [d["billed_lines"][0]]
    d["billed_lines"][0]["amount"] = 100.00
    for t in d["allocation"]["tenants"]:
        t["tokens"] = {"uncached_input": 1, "cached_input": 0, "output": 0}
    r = calc(d)
    shares = sorted(t["allocated_shared"] for t in r["ledger"]["tenants"])
    assert shares == ["33.33", "33.33", "33.34"]
    assert ledger_sum(r) == Decimal("100.00")


def test_too_many_decimals_rejected(complete):
    d = copy.deepcopy(complete)
    d["billed_lines"][0]["amount"] = 960.001
    r = calc(d)
    assert r["status"] == "INVALID" and "minor units" in r["errors"][0]


# Accounting scope: currency, window, sign, finiteness.
def test_mismatched_line_currency_rejected(complete):
    d = copy.deepcopy(complete)
    d["billed_lines"][1]["currency"] = "XXX"
    r = calc(d)
    assert r["status"] == "INVALID" and "currency" in r["errors"][0]


def test_mismatched_line_window_rejected(complete):
    d = copy.deepcopy(complete)
    d["billed_lines"][0]["window"] = {"start": "2026-12-01T00:00:00Z", "end": "2026-12-01T12:00:00Z"}
    assert calc(d)["status"] == "INVALID"


def test_request_window_mismatch_rejected(complete):
    d = copy.deepcopy(complete)
    d["requests"]["window"] = {"start": "2026-12-02T00:00:00Z", "end": "2026-12-03T00:00:00Z"}
    r = calc(d)
    assert r["status"] == "INVALID" and "window" in r["errors"][0]


def test_inverted_window_rejected(complete):
    d = copy.deepcopy(complete)
    d["accounting"]["window"] = {"start": "2026-12-02T00:00:00Z", "end": "2026-12-01T00:00:00Z"}
    assert calc(d)["status"] == "INVALID"


def test_negative_compute_rejected_but_credit_allowed(complete):
    d = copy.deepcopy(complete)
    d["billed_lines"][0]["amount"] = -1.00
    assert calc(d)["status"] == "INVALID"
    assert calc(complete)["billed_by_category"]["commitments_credits"] == "-24.00"


def test_line_outside_declared_scope_rejected(complete):
    d = copy.deepcopy(complete)
    d["accounting"]["policy"]["scope"] = ["gpu_compute", "cpu_ram", "commitments_credits"]
    r = calc(d)
    assert r["status"] == "INVALID" and "scope" in r["errors"][0]


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
def test_nonfinite_numbers_rejected(complete, token):
    text = json.dumps(complete).replace('"amount": 48.0', f'"amount": {token}', 1)
    assert token in text
    r = run(text)
    assert r["status"] == "INVALID" and "non-finite" in r["errors"][0]


def test_malformed_json_rejected():
    r = run("{not json")
    assert r["status"] == "INVALID" and schema_errors(r, REPORT_SCHEMA) == []


def test_unknown_schema_version_rejected(complete):
    d = copy.deepcopy(complete)
    d["schema_version"] = 2
    assert calc(d)["status"] == "INVALID"


def test_b2_cannot_be_claimed(complete):
    d = copy.deepcopy(complete)
    d["composition_id"] = "B2"
    r = calc(d)
    assert r["status"] == "INVALID" and "B2" in r["errors"][0]


def test_synthetic_worksheet_cannot_mix_real_lines(complete):
    d = copy.deepcopy(complete)
    d["billed_lines"][0]["source"] = "billing-export"
    assert calc(d)["status"] == "INVALID"


def test_counts_exceeding_submitted_rejected(complete):
    d = copy.deepcopy(complete)
    d["requests"]["tenants"]["helpdesk"]["completed"] = 70001
    assert calc(d)["status"] == "INVALID"


def test_tenant_counts_exceeding_fleet_rejected(complete):
    d = copy.deepcopy(complete)
    d["requests"]["tenants"]["helpdesk"]["submitted"] = 70001
    d["requests"]["tenants"]["helpdesk"]["success_evidence"]["records"] = 70001
    assert calc(d)["status"] == "INVALID"


def test_census_must_cover_every_submitted_request(complete):
    d = copy.deepcopy(complete)
    d["requests"]["fleet"]["success_evidence"]["records"] = 99999
    assert calc(d)["status"] == "INVALID"


# Undefined is never zero.
def test_zero_good_requests_is_undefined_not_zero(complete):
    d = copy.deepcopy(complete)
    d["requests"]["fleet"]["success_evidence"]["jointly_good"] = 0
    r = calc(d)
    block = r["cost_per_good_request"]["fleet_fully_loaded"]
    assert block["status"] == "undefined" and block["value"] is None
    assert r["status"] == "INCOMPLETE"


def test_zero_submitted_is_undefined(complete):
    d = copy.deepcopy(complete)
    d["requests"]["tenants"]["support-ops"] = {"submitted": 0, "completed": 0, "errored": 0, "aborted": 0,
                                                "success_evidence": {"method": "paired-census", "records": 0, "jointly_good": 0}}
    d["requests"]["fleet"]["submitted"] = 75000
    d["requests"]["fleet"]["completed"] = 73900
    d["requests"]["fleet"]["errored"] = 780
    d["requests"]["fleet"]["aborted"] = 220
    d["requests"]["fleet"]["success_evidence"] = {"method": "paired-census", "records": 75000, "jointly_good": 68600}
    r = calc(d)
    assert r["cost_per_good_request"]["tenants_active_allocated"]["support-ops"]["status"] == "undefined"


def test_missing_success_evidence_is_undefined(complete):
    d = copy.deepcopy(complete)
    del d["requests"]["fleet"]["success_evidence"]
    r = calc(d)
    assert r["success"]["fleet"]["good"]["status"] == "undefined"
    assert r["cost_per_good_request"]["fleet_fully_loaded"]["value"] is None
    assert r["status"] == "INCOMPLETE"


def test_empty_paired_sample_is_undefined(complete):
    d = copy.deepcopy(complete)
    d["requests"]["fleet"]["success_evidence"] = {"method": "paired-sample", "sampled": 0, "jointly_good": 0,
                                                  "sampling": "simple-random-of-submitted", "confidence_level": 0.95}
    assert calc(d)["success"]["fleet"]["good"]["status"] == "undefined"


# Joint success: no product of independent rates presented as exact.
def test_marginal_rates_give_bounds_not_product(mixed):
    r = calc(mixed)
    good = r["success"]["tenants"]["support-ops"]["good"]
    assert good["status"] == "bounds" and good["value"] is None
    # a = 0.97, b = 0.94, 25,000 submitted: [0.91, 0.94] x 25,000
    assert (good["lower"], good["upper"]) == ("22750.0000", "23500.0000")
    assert any("assumes independence" in n for n in good["notes"])
    cpg = r["cost_per_good_request"]["tenants_active_allocated"]["support-ops"]
    assert cpg["status"] == "bounds" and cpg["value"] is None


def test_conditional_estimator_uses_p_l_times_p_q_given_l(mixed):
    good = calc(mixed)["success"]["tenants"]["contract-review"]["good"]
    # P(L) census 4,700 latency-good; P(Q|L) = 372 / 400 -> 4,700 x 0.93 = 4,371
    assert good["status"] == "estimate" and good["value"] == "4371.0000"
    assert Decimal(good["lower"]) < Decimal("4371") < Decimal(good["upper"])


def test_marginal_bounds_with_zero_lower_bound_leave_cost_unbounded(complete):
    d = copy.deepcopy(complete)
    d["requests"]["fleet"]["success_evidence"] = {"method": "marginal-only", "latency_good_rate": 0.5, "quality_pass_rate": 0.4}
    cpg = calc(d)["cost_per_good_request"]["fleet_fully_loaded"]
    assert cpg["status"] == "bounds" and cpg["upper"] is None and cpg["lower"] is not None


# Reconciliation: Kubernetes capacity is an estimate, not the bill.
def test_unreconciled_capacity_is_incomplete(complete):
    d = copy.deepcopy(complete)
    d["capacity_estimate"]["gpu_hours_capacity"] = 100
    r = calc(d)
    assert r["reconciliation"]["status"] == "NOT_RECONCILED" and r["status"] == "INCOMPLETE"


def test_unknown_telemetry_cannot_reconcile_and_idle_is_undefined(complete):
    d = copy.deepcopy(complete)
    d["capacity_estimate"].update(telemetry_state="unknown", gpu_hours_capacity=None, gpu_hours_idle=None)
    r = calc(d)
    assert r["reconciliation"]["status"] == "UNKNOWN"
    assert r["idle_line"]["status"] == "undefined"
    assert r["ledger"]["shared_unallocated"]["idle"] == "0.00"  # not separated, so it stays inside tenant cost
    assert r["status"] == "INCOMPLETE"
    assert r["ledger"]["status"] == "CONSERVED"


def test_idle_hours_above_billed_rejected(complete):
    d = copy.deepcopy(complete)
    d["capacity_estimate"]["gpu_hours_idle"] = 121
    assert calc(d)["status"] == "INVALID"


def test_billed_total_does_not_use_capacity_estimate(complete):
    d = copy.deepcopy(complete)
    d["capacity_estimate"]["gpu_hours_capacity"] = 120.1
    assert calc(d)["billed_total"] == calc(complete)["billed_total"] == "1230.00"


# Interruption: no double counting, lost work separate.
def test_overhead_is_billed_minus_counterfactual(complete):
    r = calc(complete)
    assert r["interruption"]["overhead"]["value"] == "50.00"


def test_replacement_time_is_not_added_again(complete):
    longer = copy.deepcopy(complete)
    longer["interruption"]["events"][0]["replacement_ready_at"] = "2026-12-01T11:00:00Z"
    longer["interruption"]["events"][0]["first_good_request_at"] = "2026-12-01T11:05:00Z"
    a, b = calc(complete), calc(longer)
    assert a["interruption"]["overhead"] == b["interruption"]["overhead"]
    assert a["billed_total"] == b["billed_total"]
    assert Decimal(b["interruption"]["replacement_unserved_gpu_hours"]["value"]) > Decimal(
        a["interruption"]["replacement_unserved_gpu_hours"]["value"])


def test_retry_cost_added_only_when_not_already_billed(complete):
    d = copy.deepcopy(complete)
    d["interruption"]["retry_cost"] = {"already_in_billed_total": False, "amount": 3.5}
    assert calc(d)["interruption"]["overhead"]["value"] == "53.50"


def test_lost_work_is_labeled_and_not_added(complete):
    with_intr = calc(complete)
    without = copy.deepcopy(complete)
    without.pop("interruption")
    r2 = calc(without)
    lost = with_intr["interruption"]["lost_work_approximation"]
    assert "not cash" in " ".join(lost["notes"])
    assert with_intr["billed_total"] == r2["billed_total"]
    assert with_intr["ledger"] == r2["ledger"]


def test_missing_counterfactual_leaves_overhead_undefined(complete):
    d = copy.deepcopy(complete)
    del d["interruption"]["counterfactual"]
    r = calc(d)
    assert r["interruption"]["overhead"]["status"] == "undefined" and r["status"] == "INCOMPLETE"


def test_counterfactual_currency_and_length_checked(complete):
    d = copy.deepcopy(complete)
    d["interruption"]["counterfactual"]["currency"] = "XXX"
    assert calc(d)["status"] == "INVALID"
    d = copy.deepcopy(complete)
    d["interruption"]["counterfactual"]["window"]["end"] = "2026-11-25T01:00:00Z"
    assert calc(d)["status"] == "INVALID"


def test_event_out_of_order_or_window_rejected(complete):
    d = copy.deepcopy(complete)
    d["interruption"]["events"][0]["replacement_ready_at"] = "2026-12-01T09:00:00Z"
    assert calc(d)["status"] == "INVALID"
    d = copy.deepcopy(complete)
    d["interruption"]["events"][0]["first_good_request_at"] = "2026-12-02T00:30:00Z"
    assert calc(d)["status"] == "INVALID"


# Attribution.
def test_unverified_attribution_is_provisional(complete):
    d = copy.deepcopy(complete)
    d["allocation"]["tenants"][2]["attribution_verified"] = False
    r = calc(d)
    assert r["ledger"]["provisional"] is True and r["status"] == "INCOMPLETE"


def test_zero_usage_goes_to_unattributed_and_conserves(complete):
    d = copy.deepcopy(complete)
    for t in d["allocation"]["tenants"]:
        t["tokens"] = {"uncached_input": 0, "cached_input": 0, "output": 0}
    r = calc(d)
    assert r["ledger"]["shared_unallocated"]["unattributed_usage"] == "864.00"
    assert r["ledger"]["status"] == "CONSERVED"
    assert all(t["weighted_share"] is None for t in r["ledger"]["tenants"])


def test_cached_weight_zero_warns(complete):
    d = copy.deepcopy(complete)
    d["allocation"]["weights"]["cached_input"] = 0
    assert any("cached_input weight is 0" in w for w in calc(d)["warnings"])


def test_tenant_without_allocation_entry_rejected(complete):
    d = copy.deepcopy(complete)
    d["allocation"]["tenants"].pop()
    assert calc(d)["status"] == "INVALID"


def test_active_and_fully_loaded_are_reported_separately(complete):
    r = calc(complete)
    fleet = Decimal(r["cost_per_good_request"]["fleet_fully_loaded"]["value"])
    helpdesk = Decimal(r["cost_per_good_request"]["tenants_active_allocated"]["helpdesk"]["value"])
    # idle and shared lines sit only in the fully loaded figure
    assert fleet != helpdesk
    assert "excludes idle" in r["cost_per_good_request"]["tenants_active_allocated"]["helpdesk"]["method"]
