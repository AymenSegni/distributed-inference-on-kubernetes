"""Compensations: registered before each mutation, replayed idempotently.

Part 11 relied on `trap restore EXIT` and called that a guarantee. An EXIT
trap does not run on SIGKILL or host loss, it ran `restore` without checking
that the state came back, and a restore that failed left no record (F37).

Here an adapter registers the inverse operation *before* it mutates. The
registration is written to `compensations.jsonl` in the evidence directory at
once, so a run killed after the mutation still leaves the exact operation
needed to undo it, which `failure-runner restore --evidence-dir ...` replays
under the same sandbox authorization. Running the compensations:

- goes in reverse registration order,
- checks the postcondition first and skips the operation if it already holds,
  so running twice is safe,
- applies the typed operation, then polls the postcondition with a bounded
  timeout, and
- records VERIFIED or FAILED per compensation. A failure of one never stops
  the next.

Residual risk, stated in the README: SIGKILL or loss of the runner host leaves
the fault in place until someone runs `restore` or deletes the disposable
cluster. Faults that would outlive the runner on their own (a suspended
process, a cloud interruption) are not offered by any CPU adapter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .clock import Cancelled, Clock, iso
from .model import Proof, RunnerError

Verify = Callable[[], Proof]


@dataclass
class Compensation:
    id: str
    description: str
    operation: dict[str, Any] | None   # None: verify-only (the system restores itself)
    verify: Verify
    timeout_s: float
    state: str = "registered"          # registered | verified | failed
    attempts: int = 0
    detail: str = ""
    history: list[dict[str, Any]] = field(default_factory=list)


class CompensationRegistry:
    def __init__(self, operate: Callable[[dict[str, Any]], None], clock: Clock,
                 ledger: Callable[[dict[str, Any]], None], poll_s: float = 2.0) -> None:
        self._operate = operate
        self._clock = clock
        self._ledger = ledger
        self._poll_s = poll_s
        self.items: list[Compensation] = []

    def register(self, comp_id: str, description: str, operation: dict[str, Any] | None, verify: Verify, timeout_s: float) -> Compensation:
        if any(c.id == comp_id for c in self.items):
            raise RunnerError(f"compensation {comp_id!r} registered twice")
        comp = Compensation(comp_id, description, operation, verify, timeout_s)
        self.items.append(comp)
        self._ledger({"event": "registered", "id": comp_id, "description": description, "operation": operation,
                      "utc": iso(self._clock.utc_now())})
        return comp

    @property
    def pending(self) -> bool:
        return any(c.state != "verified" for c in self.items)

    def _wait_verified(self, comp: Compensation) -> Proof:
        deadline = self._clock.monotonic() + comp.timeout_s
        last = Proof(confirmed=False, detail="not checked")
        while True:
            try:
                last = comp.verify()
            except RunnerError as exc:
                last = Proof(confirmed=False, detail=f"verify error: {exc}")
            if last.confirmed or self._clock.monotonic() >= deadline:
                return last
            self._clock.sleep(min(self._poll_s, max(0.0, deadline - self._clock.monotonic())))

    def run_all(self) -> list[Compensation]:
        """Run every compensation once more. Never raises for a single failure.

        Sleeps during verification ignore cancellation: cleanup continues after
        a signal, bounded by each compensation's timeout.
        """
        cancel = self._clock.cancel_event
        was_cancelled = cancel.is_set()
        cancel.clear()
        try:
            for comp in reversed(self.items):
                comp.attempts += 1
                try:
                    before = comp.verify()
                except RunnerError as exc:
                    before = Proof(confirmed=False, detail=f"verify error: {exc}")
                if before.confirmed:
                    comp.state, comp.detail = "verified", f"postcondition already held: {before.detail}"
                else:
                    try:
                        if comp.operation is not None:
                            self._operate(comp.operation)
                        proof = self._wait_verified(comp)
                        comp.state = "verified" if proof.confirmed else "failed"
                        comp.detail = proof.detail
                    except (RunnerError, Cancelled) as exc:
                        comp.state, comp.detail = "failed", f"{type(exc).__name__}: {exc}"
                entry = {"event": comp.state, "id": comp.id, "attempt": comp.attempts, "detail": comp.detail,
                         "utc": iso(self._clock.utc_now())}
                comp.history.append(entry)
                self._ledger(entry)
        finally:
            if was_cancelled:
                cancel.set()
        return self.items

    def summary(self) -> dict[str, Any]:
        return {
            "compensations": [
                {"id": c.id, "description": c.description, "operation": c.operation, "state": c.state,
                 "attempts": c.attempts, "detail": c.detail, "history": c.history}
                for c in self.items
            ]
        }
