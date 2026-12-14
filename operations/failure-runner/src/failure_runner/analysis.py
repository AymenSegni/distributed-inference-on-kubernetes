"""Request-level analysis: populations, baseline, recovery and error budget.

Definitions (these are the runner's rules; the README repeats them):

Window membership
    A request belongs to the window in which it was *submitted* (monotonic
    time). A request that finishes in a later window keeps its submission
    window and carries the boundaries it crossed in `crossed`.

Censored requests
    A request with no finish time when the window is evaluated is censored.
    The runner evaluates a window only after its end plus the profile's
    request timeout, so a censored request at evaluation is a client defect
    and makes the window INCONCLUSIVE rather than being silently dropped.

In bound
    A request is in bound when its stream terminated successfully (see
    sse.SUCCESS), its time to first data is at most the profile's functional
    ttft bound, and, if the profile has one, its total time is at most the
    total bound. These bounds are functional, aligned to the simulator's
    configured delays; they are not the production SLO.

Success ratio
    in-bound requests / finished requests in the window. A window with fewer
    finished requests than `min_samples` is insufficient, not passing.

p99
    Nearest-rank on the time to first data of successful requests:
    sorted[ceil(0.99 n) - 1]. Reported with n; it decides nothing unless n is
    at least `p99_min_samples`.

Goodput
    in-bound requests per second of window.

Recovery
    The first run of `windows_required` consecutive, non-overlapping windows of
    `window_s` seconds, starting at `fault_cleared`, in which every window has
    at least `min_samples` finished requests, a success ratio of at least
    `min_success_ratio`, and goodput of at least `min_relative_goodput` times
    the baseline goodput. Recovery time is measured to the start of that run.
    No recovery relative to a zero or unqualified baseline is computed.

Error budget (latency-inclusive)
    Requests submitted from injection_started until service_recovered (or the
    end of observation if the service did not recover) that failed or
    succeeded out of bound. Lab budget only; it is not production contractual
    budget and says nothing about behavioral quality.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from .load import LoadProfile, RequestRecord


def in_bound(record: RequestRecord, profile: LoadProfile) -> bool:
    if not record.success:
        return False
    ttft = record.ttft_s()
    if ttft is None or ttft > profile.ttft_bound_s:
        return False
    if profile.total_bound_s is not None:
        total = record.total_s()
        if total is None or total > profile.total_bound_s:
            return False
    return True


def nearest_rank(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(quantile * len(ordered)))
    return ordered[rank - 1]


@dataclass
class WindowStats:
    start_s: float
    end_s: float
    submitted: int
    finished: int
    censored: int
    successes: int
    in_bound: int
    failures_by_terminal: dict[str, int]
    success_ratio: float | None
    goodput_rps: float
    ttft_p99_s: float | None
    ttft_samples: int

    def to_json(self) -> dict[str, Any]:
        return dict(self.__dict__)


def window_stats(records: list[RequestRecord], profile: LoadProfile, start_s: float, end_s: float) -> WindowStats:
    if end_s <= start_s:
        raise ValueError("empty window")
    members = [r for r in records if start_s <= r.submitted_s < end_s]
    finished = [r for r in members if r.finished]
    successes = [r for r in finished if r.success]
    bound = [r for r in finished if in_bound(r, profile)]
    failures: dict[str, int] = {}
    for r in finished:
        if not r.success:
            key = r.terminal or "unknown"
            failures[key] = failures.get(key, 0) + 1
    ttfts = [t for t in (r.ttft_s() for r in successes) if t is not None]
    return WindowStats(
        start_s=start_s,
        end_s=end_s,
        submitted=len(members),
        finished=len(finished),
        censored=len(members) - len(finished),
        successes=len(successes),
        in_bound=len(bound),
        failures_by_terminal=failures,
        success_ratio=(len(bound) / len(finished)) if finished else None,
        goodput_rps=len(bound) / (end_s - start_s),
        ttft_p99_s=nearest_rank(ttfts, 0.99),
        ttft_samples=len(ttfts),
    )


@dataclass(frozen=True)
class BaselineCriteria:
    duration_s: float
    min_samples: int
    min_success_ratio: float
    p99_min_samples: int

    @staticmethod
    def from_contract(data: dict[str, Any]) -> "BaselineCriteria":
        return BaselineCriteria(
            duration_s=float(data["duration_s"]),
            min_samples=int(data["min_samples"]),
            min_success_ratio=float(data["min_success_ratio"]),
            p99_min_samples=int(data.get("p99_min_samples", 100)),
        )


@dataclass
class BaselineResult:
    qualified: bool
    reasons: list[str]
    stats: WindowStats
    criteria: dict[str, Any]

    def to_json(self) -> dict[str, Any]:
        return {"qualified": self.qualified, "reasons": self.reasons, "stats": self.stats.to_json(), "criteria": self.criteria}


def qualify_baseline(records: list[RequestRecord], profile: LoadProfile, criteria: BaselineCriteria,
                     start_s: float, end_s: float, metric_failures: list[str] | None = None) -> BaselineResult:
    stats = window_stats(records, profile, start_s, end_s)
    reasons: list[str] = []
    if stats.finished < criteria.min_samples:
        reasons.append(f"only {stats.finished} finished requests, minimum {criteria.min_samples}")
    if stats.censored:
        reasons.append(f"{stats.censored} baseline requests unfinished at evaluation")
    if stats.success_ratio is None or stats.success_ratio < criteria.min_success_ratio:
        reasons.append(f"in-bound ratio {stats.success_ratio} below {criteria.min_success_ratio}")
    if stats.goodput_rps <= 0:
        reasons.append("baseline goodput is zero: no relative recovery can be computed")
    for failure in metric_failures or []:
        reasons.append(f"required metric unhealthy: {failure}")
    return BaselineResult(
        qualified=not reasons,
        reasons=reasons,
        stats=stats,
        criteria={
            "duration_s": criteria.duration_s,
            "min_samples": criteria.min_samples,
            "min_success_ratio": criteria.min_success_ratio,
            "p99_min_samples": criteria.p99_min_samples,
        },
    )


@dataclass(frozen=True)
class RecoveryCriteria:
    window_s: float
    windows_required: int
    min_samples: int
    min_success_ratio: float
    min_relative_goodput: float
    deadline_s: float          # bounded: from fault_cleared
    rto_target_s: float        # policy target, from injection_started

    @staticmethod
    def from_contract(data: dict[str, Any]) -> "RecoveryCriteria":
        return RecoveryCriteria(
            window_s=float(data["window_s"]),
            windows_required=int(data["windows_required"]),
            min_samples=int(data["min_samples_per_window"]),
            min_success_ratio=float(data["min_success_ratio"]),
            min_relative_goodput=float(data["min_relative_goodput"]),
            deadline_s=float(data["deadline_s"]),
            rto_target_s=float(data["rto_target_s"]),
        )


@dataclass
class RecoveryResult:
    status: str                       # RECOVERED | NOT_RECOVERED | INSUFFICIENT
    recovered_at_s: float | None
    windows: list[dict[str, Any]] = field(default_factory=list)
    reason: str = ""

    def to_json(self) -> dict[str, Any]:
        return {"status": self.status, "recovered_at_s": self.recovered_at_s, "windows": self.windows, "reason": self.reason}


def evaluate_window(stats: WindowStats, criteria: RecoveryCriteria, baseline_goodput: float) -> tuple[str, str]:
    """PASS, FAIL or INSUFFICIENT for one recovery window."""
    if stats.censored:
        return "INSUFFICIENT", f"{stats.censored} requests unfinished"
    if stats.finished < criteria.min_samples:
        return "INSUFFICIENT", f"{stats.finished} finished, minimum {criteria.min_samples}"
    if stats.success_ratio is None or stats.success_ratio < criteria.min_success_ratio:
        return "FAIL", f"in-bound ratio {stats.success_ratio:.3f} below {criteria.min_success_ratio}"
    if stats.goodput_rps < criteria.min_relative_goodput * baseline_goodput:
        return "FAIL", f"goodput {stats.goodput_rps:.3f} below {criteria.min_relative_goodput} x baseline {baseline_goodput:.3f}"
    return "PASS", "meets criteria"


def find_recovery(records: list[RequestRecord], profile: LoadProfile, criteria: RecoveryCriteria,
                  baseline_goodput: float, fault_cleared_s: float, evaluable_until_s: float) -> RecoveryResult:
    """Scan consecutive windows from fault_cleared.

    A qualifying run must start no later than fault_cleared + deadline_s.
    Only windows that end by evaluable_until_s are evaluated.
    """
    if baseline_goodput <= 0:
        return RecoveryResult(status="INSUFFICIENT", recovered_at_s=None, reason="baseline goodput is zero")
    windows: list[dict[str, Any]] = []
    run_start: float | None = None
    run_length = 0
    insufficient = 0
    limit = fault_cleared_s + criteria.deadline_s
    start = fault_cleared_s
    while start + criteria.window_s <= evaluable_until_s:
        if run_start is None and start > limit:
            break
        stats = window_stats(records, profile, start, start + criteria.window_s)
        verdict, why = evaluate_window(stats, criteria, baseline_goodput)
        windows.append({"start_s": start, "end_s": start + criteria.window_s, "verdict": verdict, "why": why, "stats": stats.to_json()})
        if verdict == "PASS":
            run_start = start if run_start is None else run_start
            run_length += 1
            if run_length >= criteria.windows_required:
                return RecoveryResult(status="RECOVERED", recovered_at_s=run_start, windows=windows)
        else:
            insufficient += verdict == "INSUFFICIENT"
            run_start, run_length = None, 0
        start += criteria.window_s
    covered = start > limit or evaluable_until_s >= limit + criteria.window_s * criteria.windows_required
    if insufficient:
        return RecoveryResult(status="INSUFFICIENT", recovered_at_s=None, windows=windows,
                              reason=f"not recovered and {insufficient} windows lacked evidence")
    if not covered:
        return RecoveryResult(status="INSUFFICIENT", recovered_at_s=None, windows=windows,
                              reason="observation ended before the recovery deadline was covered")
    return RecoveryResult(status="NOT_RECOVERED", recovered_at_s=None, windows=windows,
                          reason=f"no {criteria.windows_required} consecutive passing windows starting within {criteria.deadline_s}s of fault_cleared")


POPULATIONS = (
    "pre_fault",            # submitted and finished before injection_started
    "crossing_injection",   # submitted before injection_started, finished after it
    "unconfirmed_gap",      # submitted from injection_started up to and including fault_confirmed
    "during_fault",         # submitted after fault_confirmed and before restore_started
    "restoration",          # submitted between restore_started and fault_cleared
    "post_restore",         # submitted after fault_cleared
)


def assign_populations(records: list[RequestRecord], marks: dict[str, float]) -> dict[str, list[RequestRecord]]:
    """Assign each request to one population from actual times.

    `marks` holds monotonic times of injection_started, fault_confirmed,
    restore_started and fault_cleared (absent marks mean the phase never
    happened, and the later populations stay empty).
    """
    inj = marks.get("injection_started", math.inf)
    conf = marks.get("fault_confirmed", inj if math.isfinite(inj) else math.inf)
    rest = marks.get("restore_started", math.inf)
    clear = marks.get("fault_cleared", rest if math.isfinite(rest) else math.inf)
    out: dict[str, list[RequestRecord]] = {name: [] for name in POPULATIONS}
    for r in records:
        t = r.submitted_s
        if t < inj:
            if r.finished_s is not None and r.finished_s < inj:
                out["pre_fault"].append(r)
            else:
                out["crossing_injection"].append(r)
        elif t <= conf:  # a request at the confirmation instant cannot be attributed to the fault
            out["unconfirmed_gap"].append(r)
        elif t < rest:
            out["during_fault"].append(r)
        elif t < clear:
            out["restoration"].append(r)
        else:
            out["post_restore"].append(r)
    return out


def crossed_boundaries(record: RequestRecord, marks: dict[str, float]) -> list[str]:
    end = record.finished_s if record.finished_s is not None else math.inf
    return [name for name, t in sorted(marks.items(), key=lambda kv: kv[1]) if record.submitted_s < t <= end]


def population_summary(populations: dict[str, list[RequestRecord]], profile: LoadProfile) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for name, members in populations.items():
        finished = [r for r in members if r.finished]
        by_terminal: dict[str, int] = {}
        for r in finished:
            by_terminal[r.terminal or "unknown"] = by_terminal.get(r.terminal or "unknown", 0) + 1
        statuses: dict[str, int] = {}
        for r in finished:
            key = str(r.http_status)
            statuses[key] = statuses.get(key, 0) + 1
        summary[name] = {
            "submitted": len(members),
            "finished": len(finished),
            "censored": len(members) - len(finished),
            "in_bound": sum(1 for r in finished if in_bound(r, profile)),
            "by_terminal": by_terminal,
            "by_http_status": statuses,
        }
    return summary


def error_budget(records: list[RequestRecord], profile: LoadProfile, start_s: float, end_s: float) -> dict[str, Any]:
    members = [r for r in records if start_s <= r.submitted_s < end_s]
    failed = sum(1 for r in members if r.finished and not r.success)
    out_of_bound = sum(1 for r in members if r.finished and r.success and not in_bound(r, profile))
    censored = sum(1 for r in members if not r.finished)
    return {
        "scope": "lab error budget; latency-inclusive; not production contractual budget; excludes behavioral quality",
        "interval_s": [start_s, end_s],
        "requests": len(members),
        "failed": failed,
        "succeeded_out_of_bound": out_of_bound,
        "censored": censored,
        "budget_spent": failed + out_of_bound + censored,
    }
