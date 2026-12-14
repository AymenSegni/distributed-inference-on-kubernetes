"""Typed Prometheus client fixtures (F36, F19): valid zero is not missing data."""

from __future__ import annotations

import json

import pytest

from failure_runner.model import AssertionStatus
from failure_runner.prometheus import (
    PrometheusClient,
    ReadingStatus,
    Series,
    TransportFailure,
    counter_increase,
    reading_to_assertion_status,
    sanitize_url,
)


def client(status: int = 200, body: object | bytes | None = None, raise_kind: str | None = None) -> PrometheusClient:
    def transport(url: str, timeout_s: float):
        assert url.startswith("http://127.0.0.1:19090/api/v1/")
        if raise_kind:
            raise TransportFailure(raise_kind, "boom")
        payload = body if isinstance(body, bytes) else json.dumps(body).encode()
        return status, payload

    return PrometheusClient("http://127.0.0.1:19090", transport=transport)


def vector(*samples: tuple[dict, str]) -> dict:
    return {"status": "success", "data": {"resultType": "vector", "result": [{"metric": m, "value": [1765713600.0, v]} for m, v in samples]}}


def test_valid_zero_is_ok_with_value_zero():
    reading = client(body=vector(({"pod": "a"}, "0"))).query("sum(x)")
    assert reading.status is ReadingStatus.OK and reading.value == 0.0


def test_empty_result_is_missing_not_zero():
    """Fixture: valid zero vs missing metric. Part 11's `// "0"` made these identical."""
    reading = client(body=vector()).query("sum(x)")
    assert reading.status is ReadingStatus.EMPTY and reading.value is None


@pytest.mark.parametrize("meaning,expected", [("inconclusive", AssertionStatus.INCONCLUSIVE),
                                              ("unsupported", AssertionStatus.INCONCLUSIVE),
                                              ("failure", AssertionStatus.FAIL)])
def test_callers_state_what_absence_means(meaning, expected):
    reading = client(body=vector()).query("sum(x)")
    assert reading_to_assertion_status(reading, absent_means=meaning) is expected


def test_ok_reading_maps_to_none():
    assert reading_to_assertion_status(client(body=vector(({}, "3"))).query("x"), absent_means="failure") is None


@pytest.mark.parametrize("value", ["NaN", "+Inf", "-Inf"])
def test_nonfinite_values(value):
    reading = client(body=vector(({}, value))).query("x")
    assert reading.status is ReadingStatus.NONFINITE and reading.value is None
    assert reading_to_assertion_status(reading, absent_means="failure") is AssertionStatus.INCONCLUSIVE


def test_api_error():
    reading = client(status=400, body={"status": "error", "errorType": "bad_data", "error": "parse error"}).query("x(")
    assert reading.status is ReadingStatus.API_ERROR and "bad_data" in reading.detail
    assert reading_to_assertion_status(reading, absent_means="inconclusive") is AssertionStatus.ERROR


def test_http_error_without_json():
    assert client(status=503, body=b"Service Unavailable").query("x").status is ReadingStatus.HTTP_ERROR


def test_transport_error_and_timeout():
    assert client(raise_kind="transport").query("x").status is ReadingStatus.TRANSPORT_ERROR
    assert client(raise_kind="timeout").query("x").status is ReadingStatus.TIMEOUT


def test_malformed_bodies():
    assert client(body=b"{not json").query("x").status is ReadingStatus.MALFORMED
    assert client(body={"data": {}}).query("x").status is ReadingStatus.MALFORMED
    assert client(body={"status": "success", "data": {"resultType": "vector", "result": [{"metric": {}, "value": ["t"]}]}}).query("x").status is ReadingStatus.MALFORMED


def test_wrong_result_type():
    body = {"status": "success", "data": {"resultType": "matrix", "result": []}}
    assert client(body=body).query("x").status is ReadingStatus.WRONG_RESULT_TYPE


def test_unexpected_cardinality():
    reading = client(body=vector(({"pod": "a"}, "1"), ({"pod": "b"}, "2"))).query("x")
    assert reading.status is ReadingStatus.UNEXPECTED_CARDINALITY
    summed = client(body=vector(({"pod": "a"}, "1"), ({"pod": "b"}, "2"))).query("x", expect_series=(1, 5), reduce="sum")
    assert summed.ok and summed.value == 3.0


def test_label_selection():
    reading = client(body=vector(({"role": "decode"}, "4"), ({"role": "prefill"}, "1"))).query("x", required_labels={"role": "prefill"})
    assert reading.ok and reading.value == 1.0


def test_stale_samples():
    reading = client(body=vector(({}, "120"))).sample_age("up", max_age_s=60)
    assert reading.status is ReadingStatus.STALE
    assert client(body=vector(({}, "5"))).sample_age("up", max_age_s=60).ok


def test_counter_reset_is_handled():
    series = [Series(labels={"pod": "a"}, samples=[(0, 10), (15, 14), (30, 2), (45, 5)])]
    result = counter_increase(series)
    assert result.resets == 1 and result.increase == 4 + 2 + 3


def test_range_query():
    body = {"status": "success", "data": {"resultType": "matrix", "result": [{"metric": {"pod": "a"}, "values": [[0, "1"], [15, "2"]]}]}}
    reading = client(body=body).query_range("x", start=0, end=15, step_s=15)
    assert reading.ok and reading.series[0].samples == [(0.0, 1.0), (15.0, 2.0)]
    assert client(body={"status": "success", "data": {"resultType": "matrix", "result": []}}).query_range("x", start=0, end=1, step_s=1).status is ReadingStatus.EMPTY


def test_sanitized_evidence_has_no_credentials():
    assert sanitize_url("http://user:secret@prom.example:9090/api?token=x") == "http://prom.example:9090/api"
    reading = client(body=vector(({}, "1"))).query("up")
    assert set(reading.evidence()) >= {"query", "status", "value", "series_count"}


def test_url_must_be_http():
    with pytest.raises(ValueError):
        PrometheusClient("file:///etc/passwd")
