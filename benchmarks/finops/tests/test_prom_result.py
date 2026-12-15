# Provenance: composed for DI-OPERATE-01 (M7, cost side of F36). Validation status: these are the unit tests.
"""Typed Prometheus result handling: missing, error, non-finite and zero are distinct."""

from __future__ import annotations

from decimal import Decimal

import pytest

from finops_calc.prom_result import capacity_estimate, read_instant

DISCLOSURES = {"unregistered_capacity": "x", "reservations_commitments": "x", "shared_overhead": "x"}


def vec(*values):
    return {"status": "success", "data": {"resultType": "vector",
                                          "result": [{"metric": {"i": str(i)}, "value": [1, v]} for i, v in enumerate(values)]}}


def test_zero_is_a_value():
    r = read_instant(vec("0"))
    assert r.state == "value" and r.value == Decimal(0)


def test_empty_vector_is_missing_not_zero():
    r = read_instant(vec())
    assert r.state == "missing" and r.value is None


def test_api_error_is_error():
    assert read_instant({"status": "error", "errorType": "bad_data", "error": "parse error"}).state == "error"


@pytest.mark.parametrize("raw", [None, [], "text", {"data": {}}])
def test_non_response_is_error(raw):
    assert read_instant(raw).state == "error"


@pytest.mark.parametrize("v", ["NaN", "+Inf", "-Inf"])
def test_nonfinite_is_invalid(v):
    assert read_instant(vec(v)).state == "invalid"


def test_negative_is_invalid():
    assert read_instant(vec("-1")).state == "invalid"


def test_duplicate_series_is_invalid():
    assert read_instant(vec("1", "1")).state == "invalid"


def test_matrix_is_invalid():
    assert read_instant({"status": "success", "data": {"resultType": "matrix", "result": []}}).state == "invalid"


def test_garbage_value_is_invalid():
    assert read_instant(vec("twelve")).state == "invalid"


def ok_responses():
    return {"capacity": vec("96"), "idle": vec("0"), "not_serving": vec("2"), "coverage": vec("1")}


def test_capacity_ok_keeps_zero_idle():
    block = capacity_estimate(ok_responses(), Decimal("0.99"), DISCLOSURES)
    assert block["telemetry_state"] == "ok" and block["gpu_hours_idle"] == 0.0


@pytest.mark.parametrize("key", ["capacity", "idle", "not_serving", "coverage"])
def test_any_missing_reading_makes_everything_unknown(key):
    responses = ok_responses()
    responses[key] = vec()
    block = capacity_estimate(responses, Decimal("0.99"), DISCLOSURES)
    assert block["telemetry_state"] == "unknown"
    assert block["gpu_hours_capacity"] is None and block["gpu_hours_idle"] is None


def test_low_coverage_is_unknown():
    responses = ok_responses()
    responses["coverage"] = vec("0.9")
    assert capacity_estimate(responses, Decimal("0.99"), DISCLOSURES)["telemetry_state"] == "unknown"


def test_coverage_above_one_is_unknown():
    responses = ok_responses()
    responses["coverage"] = vec("1.5")
    assert capacity_estimate(responses, Decimal("0.99"), DISCLOSURES)["telemetry_state"] == "unknown"
