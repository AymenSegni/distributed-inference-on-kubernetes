# Provenance: composed for DI-OPERATE-01 (M9, F25). Form: new artifact.
# Validation status: static-validated (quality/tests/test_stats.py: closed-form
# boundary cases, an independent numerical check of the restricted MLE, symmetry,
# and a seeded coverage simulation). Pure Python; no numerical library.
"""Paired non-inferiority statistics for the promotion gate.

Two predeclared methods; the policy names one and the gate refuses data that
does not fit it.

``tango-paired-binary``
    One binary outcome per task for each arm (exact match, schema-valid output,
    tool call succeeded). Interval for the difference of paired proportions
    Delta = p_candidate - p_baseline by inverting Tango's score test
    (Tango 1998, Statistics in Medicine 17:891-908; the form implemented in
    R PropCIs::scoreci.mp). Chosen because it stays inside [-1, 1], behaves with
    few or zero discordant pairs, and never collapses to a zero-width interval
    when every pair agrees: with b = c = 0 its bounds are +-z^2 / (n + z^2).
    A Wald interval on the paired differences (Part 15's gate.py) has zero width
    in that case and would promote on a tiny identical sample.

``task-cluster-bootstrap``
    Continuous scores (rubric fractions) or several attempts per task. Each
    task's difference is the mean candidate score minus the mean baseline score
    over its attempts; tasks are resampled with replacement (percentile
    interval, recorded seed and resample count). Tasks, not attempts, are the
    independent units. Safeguards: a minimum number of tasks set by the policy,
    and zero observed variance is reported as inconclusive, never as
    equivalence.

Decision for a margin m > 0 on the difference: lower bound > -m is
non-inferior (PASS); upper bound < -m is inferior (FAIL); anything else, too few
tasks or a degenerate sample is inconclusive (HOLD).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from statistics import NormalDist


def z_for(confidence: float) -> float:
    return NormalDist().inv_cdf(1 - (1 - confidence) / 2)


@dataclass
class Interval:
    method: str
    n_units: int
    estimate: float | None
    lower: float | None
    upper: float | None
    confidence: float
    detail: dict = field(default_factory=dict)
    inconclusive_reason: str | None = None


def tango_restricted_mle(b: int, c: int, n: int, delta: float) -> float:
    """Restricted MLE of the (candidate fail, baseline pass) cell probability under Delta."""
    a_ = 2.0 * n
    b_ = -b - c + (2.0 * n - b + c) * delta
    c_ = -c * delta * (1.0 - delta)
    disc = max(0.0, b_ * b_ - 4.0 * a_ * c_)
    return (math.sqrt(disc) - b_) / (2.0 * a_)


def tango_z(b: int, c: int, n: int, delta: float) -> float:
    q = tango_restricted_mle(b, c, n, delta)
    var = n * (2.0 * q + delta * (1.0 - delta))
    num = b - c - n * delta
    if var <= 0:
        return math.copysign(math.inf, num) if num else 0.0
    return num / math.sqrt(var)


def _bisect(f, lo: float, hi: float, iters: int = 200) -> float:
    """Root of a decreasing function f on [lo, hi]."""
    for _ in range(iters):
        mid = (lo + hi) / 2
        if f(mid) > 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def tango_interval(b: int, c: int, n: int, confidence: float) -> Interval:
    """b: candidate pass & baseline fail; c: candidate fail & baseline pass; n: pairs."""
    if n <= 0 or b < 0 or c < 0 or b + c > n:
        raise ValueError("invalid paired counts")
    z = z_for(confidence)
    est = (b - c) / n
    eps = 1e-12
    lower = -1.0 if tango_z(b, c, n, -1 + eps) <= z else _bisect(lambda d: tango_z(b, c, n, d) - z, -1 + eps, est)
    upper = 1.0 if tango_z(b, c, n, 1 - eps) >= -z else _bisect(lambda d: tango_z(b, c, n, d) + z, est, 1 - eps)
    return Interval("tango-paired-binary", n, est, lower, upper, confidence,
                    {"discordant_candidate_better": b, "discordant_baseline_better": c, "pairs": n})


def cluster_bootstrap(task_diffs: list[float], confidence: float, resamples: int, seed: int) -> Interval:
    k = len(task_diffs)
    if k == 0:
        raise ValueError("no tasks")
    est = sum(task_diffs) / k
    detail = {"tasks": k, "resamples": resamples, "seed": seed}
    if max(task_diffs) == min(task_diffs):
        return Interval("task-cluster-bootstrap", k, est, None, None, confidence, detail,
                        "every task has the same difference: zero observed variance is not evidence of equivalence")
    rng = random.Random(seed)
    means = sorted(sum(rng.choices(task_diffs, k=k)) / k for _ in range(resamples))
    alpha = 1 - confidence
    lo_idx = max(0, math.floor(alpha / 2 * resamples))
    hi_idx = min(resamples - 1, math.ceil((1 - alpha / 2) * resamples) - 1)
    return Interval("task-cluster-bootstrap", k, est, means[lo_idx], means[hi_idx], confidence, detail)


def non_inferiority(interval: Interval, margin: float, min_units: int) -> tuple[str, str]:
    if margin <= 0:
        raise ValueError("margin must be positive")
    if interval.n_units < min_units:
        return "HOLD", f"{interval.n_units} independent tasks, policy requires {min_units}"
    if interval.inconclusive_reason:
        return "HOLD", interval.inconclusive_reason
    if interval.lower is None or interval.upper is None:
        return "HOLD", "no interval"
    if interval.lower > -margin:
        return "PASS", f"lower bound {interval.lower:.6f} > -{margin}"
    if interval.upper < -margin:
        return "FAIL", f"upper bound {interval.upper:.6f} < -{margin}: candidate is worse by more than the margin"
    return "HOLD", f"interval [{interval.lower:.6f}, {interval.upper:.6f}] straddles -{margin}"


def wilson_lower(k: int, n: int, confidence: float) -> float:
    if n == 0:
        return 0.0
    z = z_for(confidence)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half)
