# Provenance: composed for DI-OPERATE-01 (M9, F25). Validation status: these are the unit tests.
"""Statistics: closed-form cases, an independent MLE check, symmetry and coverage."""

from __future__ import annotations

import math
import random

import pytest

from qgate import stats

Z95 = stats.z_for(0.95)


@pytest.mark.parametrize("n", [1, 5, 20, 100, 1000])
def test_all_concordant_has_closed_form_bounds(n):
    iv = stats.tango_interval(0, 0, n, 0.95)
    expected = Z95**2 / (n + Z95**2)
    assert iv.estimate == 0
    assert iv.upper == pytest.approx(expected, abs=1e-9)
    assert iv.lower == pytest.approx(-expected, abs=1e-9)


def test_identical_tiny_sample_is_not_equivalence():
    iv = stats.tango_interval(0, 0, 10, 0.95)
    status, why = stats.non_inferiority(iv, margin=0.05, min_units=1)
    assert status == "HOLD" and "straddles" in why


def _numerical_restricted_mle(b, c, n, delta):
    """Independent check: maximise the restricted likelihood by golden-section search."""
    lo, hi = max(0.0, -delta) + 1e-12, (1 - delta) / 2 - 1e-12

    def ll(x):
        pb, pc = x + delta, x
        rest = 1 - pb - pc
        out = 0.0
        for k, p in ((b, pb), (c, pc), (n - b - c, rest)):
            if k:
                if p <= 0:
                    return -math.inf
                out += k * math.log(p)
        return out

    g = (math.sqrt(5) - 1) / 2
    a, d = lo, hi
    for _ in range(300):
        x1, x2 = d - g * (d - a), a + g * (d - a)
        if ll(x1) < ll(x2):
            a = x1
        else:
            d = x2
    return (a + d) / 2


@pytest.mark.parametrize("b,c,n,delta", [(5, 3, 100, 0.0), (5, 3, 100, -0.05), (12, 1, 80, 0.1), (0, 7, 50, -0.2), (3, 0, 40, 0.05)])
def test_restricted_mle_matches_numerical_maximum(b, c, n, delta):
    assert stats.tango_restricted_mle(b, c, n, delta) == pytest.approx(_numerical_restricted_mle(b, c, n, delta), abs=1e-6)


@pytest.mark.parametrize("b,c,n", [(5, 3, 100), (0, 9, 60), (20, 2, 300)])
def test_swapping_arms_negates_the_interval(b, c, n):
    a = stats.tango_interval(b, c, n, 0.95)
    r = stats.tango_interval(c, b, n, 0.95)
    assert a.lower == pytest.approx(-r.upper, abs=1e-9) and a.upper == pytest.approx(-r.lower, abs=1e-9)


def test_score_at_bounds_equals_critical_value():
    iv = stats.tango_interval(9, 4, 120, 0.95)
    assert stats.tango_z(9, 4, 120, iv.lower) == pytest.approx(Z95, abs=1e-6)
    assert stats.tango_z(9, 4, 120, iv.upper) == pytest.approx(-Z95, abs=1e-6)
    assert iv.lower < iv.estimate < iv.upper


def test_bounds_stay_inside_minus_one_one():
    iv = stats.tango_interval(0, 30, 30, 0.95)
    assert -1 <= iv.lower <= iv.upper <= 1


def test_coverage_simulation_is_near_nominal():
    """Seeded simulation: true Delta = -0.02, n = 200 pairs, 1,500 replications."""
    rng = random.Random(1214)
    p_b, p_c = 0.03, 0.05  # cell probabilities of the two discordant outcomes
    true = p_b - p_c
    covered = 0
    reps = 1500
    for _ in range(reps):
        b = c = 0
        for _ in range(200):
            u = rng.random()
            if u < p_b:
                b += 1
            elif u < p_b + p_c:
                c += 1
        iv = stats.tango_interval(b, c, 200, 0.95)
        covered += iv.lower <= true <= iv.upper
    assert 0.93 <= covered / reps <= 0.975


def test_invalid_counts_rejected():
    for args in ((1, 1, 1), (-1, 0, 5), (0, 0, 0)):
        with pytest.raises(ValueError):
            stats.tango_interval(*args, 0.95)


def test_bootstrap_zero_variance_is_inconclusive():
    iv = stats.cluster_bootstrap([0.0] * 100, 0.95, 2000, 1)
    assert stats.non_inferiority(iv, 0.05, 30)[0] == "HOLD"
    assert "zero observed variance" in iv.inconclusive_reason


def test_bootstrap_is_seeded_and_reproducible():
    diffs = [((i * 37) % 11 - 5) / 50 for i in range(80)]
    a = stats.cluster_bootstrap(diffs, 0.95, 2000, 7)
    b = stats.cluster_bootstrap(diffs, 0.95, 2000, 7)
    assert (a.lower, a.upper) == (b.lower, b.upper)
    assert a.lower < a.estimate < a.upper


def test_bootstrap_counts_tasks_not_attempts():
    iv = stats.cluster_bootstrap([0.1, -0.1, 0.0], 0.95, 1000, 1)
    assert iv.n_units == 3
    assert stats.non_inferiority(iv, 0.05, 30)[0] == "HOLD"


@pytest.mark.parametrize("lower,upper,expected", [(-0.049, 0.01, "PASS"), (-0.05, 0.01, "HOLD"), (-0.2, -0.051, "FAIL"),
                                                  (-0.2, -0.05, "HOLD"), (-0.06, 0.02, "HOLD")])
def test_non_inferiority_boundaries(lower, upper, expected):
    iv = stats.Interval("x", 100, (lower + upper) / 2, lower, upper, 0.95)
    assert stats.non_inferiority(iv, 0.05, 50)[0] == expected


def test_too_few_tasks_holds_even_with_a_good_interval():
    iv = stats.Interval("x", 10, 0.0, -0.001, 0.001, 0.95)
    assert stats.non_inferiority(iv, 0.05, 50)[0] == "HOLD"


def test_margin_must_be_positive():
    with pytest.raises(ValueError):
        stats.non_inferiority(stats.Interval("x", 100, 0, -0.01, 0.01, 0.95), 0, 10)


def test_wilson_lower_bound():
    assert stats.wilson_lower(0, 0, 0.95) == 0.0
    assert 0.8 < stats.wilson_lower(95, 100, 0.95) < 0.95
