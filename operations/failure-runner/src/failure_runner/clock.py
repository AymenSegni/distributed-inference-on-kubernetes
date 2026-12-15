"""Time sources for the runner.

Every event carries a UTC timestamp, for correlation with logs and Prometheus,
and a monotonic elapsed time, for durations. Durations are never computed from
wall-clock time, which can jump.

Sleeps go through the clock so that a cancellation (SIGINT or SIGTERM) wakes
them at once, and so that tests can run a whole exercise lifecycle in
simulated time without a cluster.
"""

from __future__ import annotations

import datetime as dt
import threading
import time
from typing import Protocol


class Cancelled(Exception):
    """Raised by Clock.sleep when the run was cancelled by a signal."""


class Clock(Protocol):
    def utc_now(self) -> dt.datetime: ...

    def monotonic(self) -> float: ...

    def sleep(self, seconds: float) -> None: ...

    @property
    def cancel_event(self) -> threading.Event: ...


def iso(ts: dt.datetime) -> str:
    """RFC 3339 UTC timestamp with millisecond precision and a Z suffix."""
    if ts.tzinfo is None:
        raise ValueError("naive datetime: every timestamp must be timezone-aware UTC")
    return ts.astimezone(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class SystemClock:
    """Real time. Monotonic values are relative to the clock's creation."""

    def __init__(self) -> None:
        self._origin = time.monotonic()
        self._cancel = threading.Event()

    @property
    def cancel_event(self) -> threading.Event:
        return self._cancel

    def utc_now(self) -> dt.datetime:
        return dt.datetime.now(dt.timezone.utc)

    def monotonic(self) -> float:
        return time.monotonic() - self._origin

    def sleep(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("negative sleep")
        if self._cancel.wait(seconds):
            raise Cancelled("run cancelled")


class FakeClock:
    """Simulated time for tests. sleep() advances time instead of waiting.

    Callbacks registered with at() run when simulated time reaches their
    instant, which lets a test schedule a fault-side effect (for example, the
    controller restoring replicas) at a precise moment.
    """

    def __init__(self, start: dt.datetime | None = None) -> None:
        self._start = start or dt.datetime(2026, 12, 14, 12, 0, 0, tzinfo=dt.timezone.utc)
        self._now = 0.0
        self._cancel = threading.Event()
        self._callbacks: list[tuple[float, object]] = []
        self.cancel_at: float | None = None

    @property
    def cancel_event(self) -> threading.Event:
        return self._cancel

    def utc_now(self) -> dt.datetime:
        return self._start + dt.timedelta(seconds=self._now)

    def monotonic(self) -> float:
        return self._now

    def at(self, when: float, callback) -> None:
        self._callbacks.append((when, callback))
        self._callbacks.sort(key=lambda item: item[0])

    def advance(self, seconds: float) -> None:
        target = self._now + seconds
        while self._callbacks and self._callbacks[0][0] <= target:
            when, callback = self._callbacks.pop(0)
            self._now = max(self._now, when)
            callback()  # type: ignore[operator]
        self._now = target

    def sleep(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("negative sleep")
        if self._cancel.is_set():
            raise Cancelled("run cancelled")
        if self.cancel_at is not None and self._now + seconds >= self.cancel_at:
            self.advance(max(0.0, self.cancel_at - self._now))
            self.cancel_at = None  # one signal
            self._cancel.set()
            raise Cancelled("run cancelled")
        self.advance(seconds)
