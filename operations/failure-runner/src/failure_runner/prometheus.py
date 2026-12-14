"""A typed Prometheus HTTP API client that never substitutes zero for missing data.

Part 11's harness read a query with `jq -r '.data.result[0].value[1] // "0"'`.
That turns an empty result, an HTTP error, an API error and a malformed body
into the string "0", which is indistinguishable from a real zero (F36, F19).

This client returns a Reading whose `status` says what happened:

    OK                       one or more finite samples, as expected
    EMPTY                    the query matched no series (missing, not zero)
    HTTP_ERROR               non-2xx HTTP status
    API_ERROR                {"status": "error"} from Prometheus
    TRANSPORT_ERROR          connection refused, reset, DNS failure
    TIMEOUT                  the bounded timeout expired
    MALFORMED                not JSON, or not the documented response shape
    NONFINITE                NaN or +/-Inf where a finite number is needed
    STALE                    the newest sample is older than the freshness bound
    UNEXPECTED_CARDINALITY   more (or fewer) series than the caller declared
    WRONG_RESULT_TYPE        e.g. a matrix where a vector was expected

A value is present only when status is OK. Callers turn a Reading into an
assertion with `reading_to_assertion_status`, and must state what an absent
series means for them: "inconclusive", "unsupported" or "failure". There is no
default.

Response format: Prometheus HTTP API, /api/v1/query and /api/v1/query_range
(https://prometheus.io/docs/prometheus/latest/querying/api/). The client sends
GET requests with the query in the URL's query string; it does not follow
redirects to other hosts and stores only a sanitized form of the URL.
"""

from __future__ import annotations

import enum
import json
import math
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from .model import AssertionStatus


class ReadingStatus(str, enum.Enum):
    OK = "OK"
    EMPTY = "EMPTY"
    HTTP_ERROR = "HTTP_ERROR"
    API_ERROR = "API_ERROR"
    TRANSPORT_ERROR = "TRANSPORT_ERROR"
    TIMEOUT = "TIMEOUT"
    MALFORMED = "MALFORMED"
    NONFINITE = "NONFINITE"
    STALE = "STALE"
    UNEXPECTED_CARDINALITY = "UNEXPECTED_CARDINALITY"
    WRONG_RESULT_TYPE = "WRONG_RESULT_TYPE"


ERROR_STATUSES = {
    ReadingStatus.HTTP_ERROR,
    ReadingStatus.API_ERROR,
    ReadingStatus.TRANSPORT_ERROR,
    ReadingStatus.TIMEOUT,
    ReadingStatus.MALFORMED,
}


@dataclass
class Series:
    labels: dict[str, str]
    samples: list[tuple[float, float]]  # (unix timestamp, value)


@dataclass
class Reading:
    status: ReadingStatus
    query: str
    series: list[Series] = field(default_factory=list)
    value: float | None = None
    detail: str = ""
    http_status: int | None = None
    api_status: str | None = None
    result_type: str | None = None
    evaluation_time: float | None = None

    @property
    def ok(self) -> bool:
        return self.status is ReadingStatus.OK

    def evidence(self) -> dict[str, Any]:
        """Sanitized evidence: the query and the typed outcome, no raw body."""
        return {
            "query": self.query,
            "status": self.status.value,
            "value": self.value,
            "series_count": len(self.series),
            "series_labels": [s.labels for s in self.series][:20],
            "http_status": self.http_status,
            "api_status": self.api_status,
            "result_type": self.result_type,
            "evaluation_time": self.evaluation_time,
            "detail": self.detail,
        }


class TransportFailure(Exception):
    def __init__(self, kind: Literal["transport", "timeout"], detail: str) -> None:
        super().__init__(detail)
        self.kind = kind


# (url, timeout_s) -> (http_status, body). Raises TransportFailure.
Transport = Callable[[str, float], tuple[int, bytes]]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


def urllib_transport(url: str, timeout_s: float) -> tuple[int, bytes]:
    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    try:
        with opener.open(request, timeout=timeout_s) as response:
            return response.status, response.read(4 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        body = exc.read(64 * 1024) if exc.fp else b""
        return exc.code, body
    except (socket.timeout, TimeoutError) as exc:
        raise TransportFailure("timeout", f"timed out after {timeout_s}s") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (socket.timeout, TimeoutError)):
            raise TransportFailure("timeout", f"timed out after {timeout_s}s") from exc
        raise TransportFailure("transport", f"{type(exc.reason).__name__}: {exc.reason}") from exc
    except OSError as exc:
        raise TransportFailure("transport", f"{type(exc).__name__}: {exc}") from exc


def sanitize_url(url: str) -> str:
    """Drop credentials, query string and fragment from a URL before storing it."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return urllib.parse.urlunsplit((parts.scheme, host, parts.path, "", ""))


def _parse_number(text: Any) -> float:
    if not isinstance(text, str):
        raise ValueError(f"sample value is not a string: {text!r}")
    return float(text)  # accepts "NaN", "+Inf", "-Inf" as Prometheus sends them


class PrometheusClient:
    def __init__(
        self,
        base_url: str,
        *,
        timeout_s: float = 10.0,
        transport: Transport = urllib_transport,
    ) -> None:
        parts = urllib.parse.urlsplit(base_url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError(f"PROMETHEUS_URL must be an http(s) URL, got {sanitize_url(base_url)!r}")
        if not 0 < timeout_s <= 120:
            raise ValueError("timeout_s must be in (0, 120]")
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.transport = transport

    @property
    def sanitized_base_url(self) -> str:
        return sanitize_url(self.base_url)

    def _get(self, path: str, params: dict[str, str], query: str) -> tuple[Reading | None, Any]:
        url = f"{self.base_url}{path}?{urllib.parse.urlencode(params)}"
        try:
            http_status, body = self.transport(url, self.timeout_s)
        except TransportFailure as exc:
            status = ReadingStatus.TIMEOUT if exc.kind == "timeout" else ReadingStatus.TRANSPORT_ERROR
            return Reading(status=status, query=query, detail=str(exc)), None
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            status = ReadingStatus.HTTP_ERROR if not 200 <= http_status < 300 else ReadingStatus.MALFORMED
            return Reading(status=status, query=query, http_status=http_status, detail=f"body is not JSON: {exc}"), None
        if not isinstance(payload, dict) or "status" not in payload:
            return Reading(status=ReadingStatus.MALFORMED, query=query, http_status=http_status, detail="no 'status' field"), None
        api_status = payload.get("status")
        if api_status == "error":
            detail = f"{payload.get('errorType', '?')}: {payload.get('error', '')}"[:500]
            return Reading(status=ReadingStatus.API_ERROR, query=query, http_status=http_status, api_status="error", detail=detail), None
        if not 200 <= http_status < 300:
            return Reading(status=ReadingStatus.HTTP_ERROR, query=query, http_status=http_status, api_status=str(api_status)), None
        if api_status != "success":
            return Reading(status=ReadingStatus.MALFORMED, query=query, http_status=http_status, detail=f"unknown status {api_status!r}"), None
        data = payload.get("data")
        if not isinstance(data, dict) or "resultType" not in data or "result" not in data:
            return Reading(status=ReadingStatus.MALFORMED, query=query, http_status=http_status, api_status="success", detail="no data.resultType/result"), None
        return None, (http_status, data)

    def query(
        self,
        query: str,
        *,
        at: float | None = None,
        expect_series: int | tuple[int, int] = (1, 1),
        required_labels: dict[str, str] | None = None,
        max_sample_age_s: float | None = None,
        reduce: Literal["single", "sum"] = "single",
    ) -> Reading:
        """Instant query. `expect_series` is an exact count or an inclusive range.

        With reduce="single" the value is the only series' value; with "sum"
        it is the sum over the matched series. A Prometheus instant vector
        carries the evaluation time, not the scrape time, so freshness needs
        `max_sample_age_s` together with a `timestamp()` query; see
        `sample_age`.
        """
        params = {"query": query}
        if at is not None:
            params["time"] = f"{at:.3f}"
        early, parsed = self._get("/api/v1/query", params, query)
        if early is not None:
            return early
        http_status, data = parsed
        result_type = data.get("resultType")
        base = dict(query=query, http_status=http_status, api_status="success", result_type=result_type)
        if result_type == "scalar":
            sample = data.get("result")
            try:
                ts, value = float(sample[0]), _parse_number(sample[1])
            except (TypeError, ValueError, IndexError) as exc:
                return Reading(status=ReadingStatus.MALFORMED, detail=f"bad scalar: {exc}", **base)
            series = [Series(labels={}, samples=[(ts, value)])]
        elif result_type == "vector":
            series = []
            if not isinstance(data["result"], list):
                return Reading(status=ReadingStatus.MALFORMED, detail="vector result is not a list", **base)
            for item in data["result"]:
                try:
                    labels = item["metric"]
                    ts, value = float(item["value"][0]), _parse_number(item["value"][1])
                except (KeyError, TypeError, ValueError, IndexError) as exc:
                    return Reading(status=ReadingStatus.MALFORMED, detail=f"bad vector sample: {exc}", **base)
                if not isinstance(labels, dict):
                    return Reading(status=ReadingStatus.MALFORMED, detail="metric is not an object", **base)
                series.append(Series(labels={str(k): str(v) for k, v in labels.items()}, samples=[(ts, value)]))
        else:
            return Reading(status=ReadingStatus.WRONG_RESULT_TYPE, detail=f"expected vector or scalar, got {result_type!r}", **base)

        if required_labels:
            series = [s for s in series if all(s.labels.get(k) == v for k, v in required_labels.items())]
        evaluation_time = series[0].samples[0][0] if series else None
        base["evaluation_time"] = evaluation_time
        if not series:
            return Reading(status=ReadingStatus.EMPTY, series=[], detail="no series matched", **base)
        low, high = (expect_series, expect_series) if isinstance(expect_series, int) else expect_series
        if not low <= len(series) <= high:
            return Reading(
                status=ReadingStatus.UNEXPECTED_CARDINALITY,
                series=series,
                detail=f"expected {low}..{high} series, got {len(series)}",
                **base,
            )
        values = [s.samples[0][1] for s in series]
        if any(not math.isfinite(v) for v in values):
            return Reading(status=ReadingStatus.NONFINITE, series=series, detail="NaN or Inf sample", **base)
        value = values[0] if reduce == "single" else math.fsum(values)
        if reduce == "single" and len(values) != 1:
            return Reading(status=ReadingStatus.UNEXPECTED_CARDINALITY, series=series, detail="reduce='single' needs exactly one series", **base)
        if max_sample_age_s is not None:
            # The caller passed a query of the form  time() - timestamp(selector)
            # or asks us to compare the sample timestamps with `at`.
            ages = [s.samples[0][1] for s in series]
            if any(age > max_sample_age_s or age < 0 for age in ages):
                return Reading(status=ReadingStatus.STALE, series=series, value=value, detail=f"sample age {max(ages):.1f}s exceeds {max_sample_age_s}s", **base)
        return Reading(status=ReadingStatus.OK, series=series, value=value, **base)

    def sample_age(self, selector: str, *, max_age_s: float, expect_series: int | tuple[int, int] = (1, 1000)) -> Reading:
        """Age in seconds of the newest sample of each series of a plain selector.

        Returns STALE if any series is older than max_age_s, EMPTY if no series
        exists. Uses the PromQL functions time() and timestamp().
        """
        if any(ch in selector for ch in "()"):
            raise ValueError("sample_age takes a plain vector selector")
        return self.query(f"time() - timestamp({selector})", expect_series=expect_series, max_sample_age_s=max_age_s, reduce="sum")

    def query_range(self, query: str, *, start: float, end: float, step_s: float) -> Reading:
        if end <= start or step_s <= 0:
            raise ValueError("query_range needs end > start and step > 0")
        params = {"query": query, "start": f"{start:.3f}", "end": f"{end:.3f}", "step": f"{step_s:g}"}
        early, parsed = self._get("/api/v1/query_range", params, query)
        if early is not None:
            return early
        http_status, data = parsed
        result_type = data.get("resultType")
        base = dict(query=query, http_status=http_status, api_status="success", result_type=result_type)
        if result_type != "matrix":
            return Reading(status=ReadingStatus.WRONG_RESULT_TYPE, detail=f"expected matrix, got {result_type!r}", **base)
        series = []
        for item in data["result"] if isinstance(data["result"], list) else []:
            try:
                samples = [(float(ts), _parse_number(v)) for ts, v in item["values"]]
                series.append(Series(labels=dict(item["metric"]), samples=samples))
            except (KeyError, TypeError, ValueError) as exc:
                return Reading(status=ReadingStatus.MALFORMED, detail=f"bad matrix sample: {exc}", **base)
        if not series:
            return Reading(status=ReadingStatus.EMPTY, detail="no series matched", **base)
        if any(not math.isfinite(v) for s in series for _, v in s.samples):
            return Reading(status=ReadingStatus.NONFINITE, series=series, detail="NaN or Inf sample", **base)
        return Reading(status=ReadingStatus.OK, series=series, **base)

    def ready(self) -> Reading:
        """Probe Prometheus itself: a trivial query that must return the scalar 1."""
        return self.query("vector(1)", expect_series=1)


@dataclass
class CounterIncrease:
    increase: float
    resets: int
    series_changed: bool
    samples: int


def counter_increase(series: list[Series]) -> CounterIncrease:
    """Increase of a counter over the given range samples, per series, summed.

    A drop in value is a counter reset (a restarted pod): the post-reset value
    counts as the increase since the reset, as PromQL's increase() does,
    without its extrapolation. Fewer than two samples in a series gives no
    increase for it; the caller decides whether that is enough coverage.
    """
    total = 0.0
    resets = 0
    count = 0
    for s in series:
        values = [v for _, v in s.samples]
        count += len(values)
        for previous, current in zip(values, values[1:]):
            if current < previous:
                resets += 1
                total += current
            else:
                total += current - previous
    return CounterIncrease(increase=total, resets=resets, series_changed=False, samples=count)


AbsentMeaning = Literal["inconclusive", "unsupported", "failure"]


def reading_to_assertion_status(reading: Reading, *, absent_means: AbsentMeaning) -> AssertionStatus | None:
    """Map a non-OK reading to an assertion status. Returns None for OK readings.

    There is deliberately no mapping from EMPTY to a value: the caller states
    what absence means, and absence never becomes zero.
    """
    if reading.ok:
        return None
    if reading.status in ERROR_STATUSES:
        return AssertionStatus.ERROR
    if reading.status is ReadingStatus.EMPTY:
        return {
            "inconclusive": AssertionStatus.INCONCLUSIVE,
            "unsupported": AssertionStatus.INCONCLUSIVE,
            "failure": AssertionStatus.FAIL,
        }[absent_means]
    # NONFINITE, STALE, UNEXPECTED_CARDINALITY, WRONG_RESULT_TYPE: the data
    # exists but cannot support a verdict.
    return AssertionStatus.INCONCLUSIVE
