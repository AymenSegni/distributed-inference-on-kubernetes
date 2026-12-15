# Provenance: composed for DI-OPERATE-01 (M7, Part 13; cost side of F36). Form: new artifact.
# Validation status: static-validated (benchmarks/finops/tests/test_prom_result.py) against
# hand-written response fixtures in the shape documented by the Prometheus HTTP API
# (https://prometheus.io/docs/prometheus/latest/querying/api/, read 14 December 2026).
# Not run against a live Prometheus.
"""Typed reading of Prometheus instant-query responses for the cost worksheet.

A response is one of:

* ``value``   - success, a vector with exactly one finite sample (zero is a value);
* ``missing`` - success, an empty vector: the series does not exist, which is
  unknown, never zero;
* ``error``   - the API returned status "error" or the document is not a response;
* ``invalid`` - success but unusable: several series, a non-vector result, a
  non-finite or negative sample.

Only ``value`` responses feed the worksheet. Anything else makes the capacity
estimate's telemetry state ``unknown``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


@dataclass(frozen=True)
class Reading:
    state: str
    value: Decimal | None
    reason: str


def read_instant(response: object) -> Reading:
    if not isinstance(response, dict) or "status" not in response:
        return Reading("error", None, "not a Prometheus API response")
    if response["status"] != "success":
        return Reading("error", None, f"API error: {response.get('errorType', '?')}: {response.get('error', '?')}")
    data = response.get("data")
    if not isinstance(data, dict) or data.get("resultType") != "vector":
        return Reading("invalid", None, f"expected resultType vector, got {data.get('resultType') if isinstance(data, dict) else None}")
    result = data.get("result")
    if not isinstance(result, list):
        return Reading("invalid", None, "result is not a list")
    if not result:
        return Reading("missing", None, "empty vector: series absent (unknown, not zero)")
    if len(result) > 1:
        return Reading("invalid", None, f"expected one series, got {len(result)}; aggregate or fix duplicate scrapes")
    sample = result[0].get("value") if isinstance(result[0], dict) else None
    if not (isinstance(sample, list) and len(sample) == 2 and isinstance(sample[1], str)):
        return Reading("invalid", None, "sample is not [timestamp, \"value\"]")
    try:
        value = Decimal(sample[1])
    except InvalidOperation:
        return Reading("invalid", None, f"sample value {sample[1]!r} is not a number")
    if not value.is_finite():
        return Reading("invalid", None, f"non-finite sample {sample[1]}")
    if value < 0:
        return Reading("invalid", None, f"negative sample {sample[1]} for a count of GPU-hours or a ratio")
    return Reading("value", value, "ok")


def capacity_estimate(responses: dict[str, object], min_coverage: Decimal, disclosures: dict[str, str]) -> dict:
    """Build the worksheet's capacity_estimate block from four saved responses.

    responses keys: capacity, idle, not_serving, coverage. coverage is the share of
    rule evaluations in the window whose telemetry state was ok, from
    avg_over_time(support:finops_telemetry_ok[24h]).
    """
    readings = {k: read_instant(responses.get(k)) for k in ("capacity", "idle", "not_serving", "coverage")}
    notes = [f"{k}: {r.state} ({r.reason})" for k, r in readings.items() if r.state != "value"]
    cov = readings["coverage"]
    ok = all(r.state == "value" for r in readings.values())
    if ok and cov.value is not None and cov.value > 1:
        ok, notes = False, notes + ["coverage above 1 is not a ratio"]
    if ok and cov.value is not None and cov.value < min_coverage:
        ok, notes = False, notes + [f"coverage {cov.value} below the required {min_coverage}"]

    def num(key: str):
        r = readings[key]
        return float(r.value) if (ok and r.state == "value") else None

    return {
        "source": "prometheus-recording-rules (benchmarks/queries/finops-rules.yaml); " + ("; ".join(notes) if notes else "all readings ok"),
        "telemetry_state": "ok" if ok else "unknown",
        "gpu_hours_capacity": num("capacity"),
        "gpu_hours_idle": num("idle"),
        "gpu_hours_not_serving": num("not_serving"),
        "disclosures": disclosures,
    }


def load(path: str) -> object:
    with open(path, encoding="utf-8") as handle:
        try:
            return json.load(handle)
        except json.JSONDecodeError:
            return None
