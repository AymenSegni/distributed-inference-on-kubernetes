"""A small functional load generator with one record per request.

This is not a benchmark. It exists so that every failure exercise can say,
for each request, when it was submitted, when headers and the first data
arrived, when it finished, with what HTTP status, which backend served it, and
how its stream ended. Population assignment and recovery windows are computed
from these actual times, never from nominal stage boundaries (F32, F45).

Performance and GPU SLO work stays with inference-perf (benchmarks/). The
profiles here are functional: their latency bounds are aligned to the
simulator's configured delays, not to the production SLO (F39).

Request bodies are synthetic and short. No generated text is stored: a record
keeps counts and the terminal classification only.
"""

from __future__ import annotations

import http.client
import json
import socket
import threading
import urllib.parse
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from .clock import Clock, iso
from .sse import (
    SseParser,
    StreamClassifier,
    StreamOutcome,
    before_stream_outcome,
    outcome_category,
)


@dataclass(frozen=True)
class LoadProfile:
    id: str
    kind: str                  # functional-fast | long-stream
    rate_rps: float
    max_tokens: int
    request_timeout_s: float
    max_concurrency: int
    ttft_bound_s: float        # functional bound, aligned to the simulator; not an SLO
    total_bound_s: float | None
    min_stream_duration_s: float | None = None
    expected_choices: int = 1

    @staticmethod
    def from_contract(data: dict[str, Any]) -> "LoadProfile":
        return LoadProfile(
            id=data["id"],
            kind=data["kind"],
            rate_rps=float(data["rate_rps"]),
            max_tokens=int(data["max_tokens"]),
            request_timeout_s=float(data["request_timeout_s"]),
            max_concurrency=int(data["max_concurrency"]),
            ttft_bound_s=float(data["functional_bounds"]["ttft_s"]),
            total_bound_s=(float(data["functional_bounds"]["total_s"]) if data["functional_bounds"].get("total_s") is not None else None),
            min_stream_duration_s=(float(data["min_stream_duration_s"]) if data.get("min_stream_duration_s") is not None else None),
            expected_choices=int(data.get("expected_choices", 1)),
        )


@dataclass
class RequestRecord:
    seq: int
    request_id: str
    profile: str
    submitted_utc: str
    submitted_s: float
    headers_s: float | None = None
    first_data_s: float | None = None
    finished_s: float | None = None
    http_status: int | None = None
    served_by: str | None = None
    terminal: str | None = None        # None while in flight
    category: str | None = None
    outcome: dict[str, Any] = field(default_factory=dict)

    @property
    def finished(self) -> bool:
        return self.finished_s is not None

    @property
    def success(self) -> bool:
        return self.category == "success"

    def ttft_s(self) -> float | None:
        if self.first_data_s is None:
            return None
        return self.first_data_s - self.submitted_s

    def total_s(self) -> float | None:
        if self.finished_s is None:
            return None
        return self.finished_s - self.submitted_s

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


class LoadGenerator(Protocol):
    profile: LoadProfile

    def start(self) -> None: ...

    def stop(self, timeout_s: float) -> bool: ...

    def alive(self) -> bool: ...

    def issued(self) -> int: ...

    def skipped_at_capacity(self) -> int: ...

    def snapshot(self) -> list[RequestRecord]: ...

    def describe(self) -> dict[str, Any]: ...


@dataclass(frozen=True)
class Target:
    gateway_url: str
    inference_path: str
    model_name: str
    bearer_token: str | None = None  # read at run time from a file; never stored

    def describe(self) -> dict[str, Any]:
        parts = urllib.parse.urlsplit(self.gateway_url)
        return {
            "gateway": f"{parts.scheme}://{parts.hostname}:{parts.port}" if parts.port else f"{parts.scheme}://{parts.hostname}",
            "inference_path": self.inference_path,
            "model_name": self.model_name,
            "authenticated": self.bearer_token is not None,
        }


def stream_request(target: Target, profile: LoadProfile, record: RequestRecord, clock: Clock) -> None:
    """Send one streaming chat request and fill `record` in place. Never raises."""
    parts = urllib.parse.urlsplit(target.gateway_url)
    body = json.dumps({
        "model": target.model_name,
        "stream": True,
        "max_tokens": profile.max_tokens,
        "messages": [{"role": "user", "content": f"Synthetic failure-runner probe {record.seq}."}],
    }).encode()
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream", "X-Request-Id": record.request_id}
    if target.bearer_token:
        headers["Authorization"] = f"Bearer {target.bearer_token}"
    conn_cls = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    deadline = record.submitted_s + profile.request_timeout_s
    outcome: StreamOutcome | None = None
    conn = conn_cls(parts.hostname, parts.port, timeout=profile.request_timeout_s)
    try:
        try:
            conn.request("POST", target.inference_path, body=body, headers=headers)
            response = conn.getresponse()
        except (socket.timeout, TimeoutError):
            outcome = before_stream_outcome(http_status=None, kind="timeout")
            return
        except OSError:
            outcome = before_stream_outcome(http_status=None, kind="connection")
            return
        record.headers_s = clock.monotonic()
        record.http_status = response.status
        record.served_by = response.getheader("x-inference-pod")
        if response.status != 200:
            response.read(64 * 1024)
            outcome = before_stream_outcome(http_status=response.status, kind="http")
            return
        parser = SseParser()
        classifier = StreamClassifier(expected_choices=profile.expected_choices)
        try:
            while True:
                remaining = deadline - clock.monotonic()
                if remaining <= 0:
                    outcome = classifier.on_timeout()
                    return
                if conn.sock is not None:
                    conn.sock.settimeout(min(remaining, profile.request_timeout_s))
                chunk = response.read1(65536)
                if not chunk:
                    outcome = classifier.on_eof(incomplete_frame=parser.finish())
                    return
                events = parser.feed(chunk)
                if events and record.first_data_s is None:
                    record.first_data_s = clock.monotonic()
                for event in events:
                    classifier.on_event(event)
        except (socket.timeout, TimeoutError):
            outcome = classifier.on_timeout()
        except (OSError, http.client.HTTPException):
            outcome = classifier.on_transport_error()
    except Exception as exc:  # an unexpected client error must still produce a record
        outcome = before_stream_outcome(http_status=record.http_status, kind="connection")
        outcome.secondary.append(f"client exception {type(exc).__name__}")
    finally:
        conn.close()
        record.finished_s = clock.monotonic()
        if outcome is None:
            outcome = before_stream_outcome(http_status=record.http_status, kind="connection")
            outcome.secondary.append("request ended without an outcome")
        record.terminal = outcome.terminal.value
        record.category = outcome_category(outcome.terminal)
        record.outcome = outcome.to_record()


class HttpLoadGenerator:
    """Open-loop load at a fixed rate with a concurrency cap.

    If the cap is reached, the slot is skipped and counted, so a saturated
    generator is visible in the evidence instead of silently lowering the rate.
    """

    def __init__(self, target: Target, profile: LoadProfile, clock: Clock) -> None:
        if profile.rate_rps <= 0 or profile.rate_rps > 50:
            raise ValueError("rate_rps must be in (0, 50]")
        self.target = target
        self.profile = profile
        self.clock = clock
        self._records: list[RequestRecord] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._in_flight = 0
        self._skipped = 0
        self._executor = ThreadPoolExecutor(max_workers=profile.max_concurrency, thread_name_prefix="load")
        self._dispatcher = threading.Thread(target=self._run, name="load-dispatcher", daemon=True)
        self._dispatcher_error: str | None = None

    def describe(self) -> dict[str, Any]:
        return {"profile": asdict(self.profile), "target": self.target.describe(), "generator": "failure_runner.load.HttpLoadGenerator"}

    def start(self) -> None:
        self._dispatcher.start()

    def _one(self, record: RequestRecord) -> None:
        try:
            stream_request(self.target, self.profile, record, self.clock)
        finally:
            with self._lock:
                self._in_flight -= 1

    def _run(self) -> None:
        interval = 1.0 / self.profile.rate_rps
        seq = 0
        next_at = self.clock.monotonic()
        try:
            while not self._stop.is_set():
                now = self.clock.monotonic()
                if now < next_at:
                    if self._stop.wait(next_at - now):
                        break
                    continue
                next_at += interval
                with self._lock:
                    if self._in_flight >= self.profile.max_concurrency:
                        self._skipped += 1
                        continue
                    self._in_flight += 1
                    record = RequestRecord(
                        seq=seq,
                        request_id=f"fr-{uuid.uuid4()}",
                        profile=self.profile.id,
                        submitted_utc=iso(self.clock.utc_now()),
                        submitted_s=self.clock.monotonic(),
                    )
                    self._records.append(record)
                seq += 1
                self._executor.submit(self._one, record)
        except Exception as exc:  # pragma: no cover - surfaced through alive()
            self._dispatcher_error = f"{type(exc).__name__}: {exc}"

    def alive(self) -> bool:
        return self._dispatcher.is_alive() and self._dispatcher_error is None

    def issued(self) -> int:
        with self._lock:
            return len(self._records)

    def skipped_at_capacity(self) -> int:
        with self._lock:
            return self._skipped

    def stop(self, timeout_s: float) -> bool:
        """Stop issuing, wait up to timeout_s for in-flight requests. True if all finished."""
        self._stop.set()
        self._dispatcher.join(timeout=max(1.0, timeout_s))
        self._executor.shutdown(wait=False, cancel_futures=True)
        waited = 0.0
        while waited < timeout_s:
            with self._lock:
                if self._in_flight == 0:
                    return True
            threading.Event().wait(0.2)
            waited += 0.2
        with self._lock:
            return self._in_flight == 0

    def snapshot(self) -> list[RequestRecord]:
        with self._lock:
            return [RequestRecord(**asdict(r)) for r in self._records]
