# Provenance: composed for DI-OPERATE-01 (M9, F06, F25). Validation status: these are the unit tests.
"""Reproduce the defects of Part 15's quality/gate.py as published.

These tests PASS when the published script gives the unsafe answer. They are
evidence for findings F06 and F25, not a specification. All inputs are synthetic."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent / "regression" / "part15_gate_as_published.py"

CRITERIA = {"min_items": 5, "quality_margin": 0.02, "latency_ratio": 1.1, "error_margin": 0.1, "cost_margin": 0.05,
            "ttft_p95_slo": 1.0, "tpot_p95_slo": 0.05}
ARM = {"ttft_p95": 0.8, "tpot_p95": 0.04, "request_goodput": 40.0, "error_rate": 0.001, "cost_per_good_request": 0.01}


def run(tmp_path, **overrides):
    doc = {"criteria": dict(CRITERIA), "candidate": dict(ARM), "baseline": dict(ARM), "canary_new_failures": 0,
           "paired_scores": [[1, 1]] * 5}
    for k, v in overrides.items():
        doc[k] = v
    p = tmp_path / "in.json"
    p.write_text(json.dumps(doc))
    return subprocess.run([sys.executable, str(SCRIPT), str(p)], capture_output=True, text=True, timeout=60)


def test_identical_tiny_sample_promotes(tmp_path):
    # five identical pairs: standard deviation 0, half-width 0, lower bound 0 >= -margin
    assert run(tmp_path).returncode == 0


def test_zero_goodput_in_both_arms_promotes(tmp_path):
    cand, base = dict(ARM, request_goodput=0.0), dict(ARM, request_goodput=0.0)
    assert run(tmp_path, candidate=cand, baseline=base).returncode == 0


def test_negative_cost_promotes(tmp_path):
    assert run(tmp_path, candidate=dict(ARM, cost_per_good_request=-5.0)).returncode == 0


def test_hidden_slice_regression_promotes(tmp_path):
    # one tenant's five items all regress, the other 95 items all improve: only the aggregate is checked
    pairs = [[0, 1]] * 5 + [[1, 0]] * 95
    assert run(tmp_path, paired_scores=pairs).returncode == 0


def test_finish_reasons_and_attainment_are_ignored(tmp_path):
    cand = dict(ARM, finish_abort_share=0.5, submitted_attainment=0.1, ttft_p99=60.0)
    assert run(tmp_path, candidate=cand).returncode == 0


def test_one_pair_crashes_and_the_crash_means_roll_back(tmp_path):
    crit = dict(CRITERIA, min_items=1)
    r = run(tmp_path, criteria=crit, paired_scores=[[1, 1]])
    assert r.returncode == 1 and "ZeroDivisionError" in r.stderr


def test_missing_field_crashes_as_roll_back_not_hold(tmp_path):
    p = tmp_path / "in.json"
    p.write_text(json.dumps({"criteria": CRITERIA, "candidate": ARM, "baseline": ARM, "paired_scores": [[1, 1]] * 5}))
    r = subprocess.run([sys.executable, str(SCRIPT), str(p)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "KeyError" in r.stderr


def test_nan_goodput_rolls_back_instead_of_holding(tmp_path):
    # NaN comparisons are False, so the goodput check fails and the script exits 1 (roll back), not 2 (hold)
    r = run(tmp_path, candidate=dict(ARM, request_goodput=float("nan")))
    assert r.returncode == 1


@pytest.mark.parametrize("name", ["identical", "zero-goodput", "negative-cost"])
def test_replacement_gate_never_promotes_these(name):
    from gate_fixtures import cases
    from qgate import gate
    key = {"identical": "identical-tiny-sample", "zero-goodput": "zero-goodput-both-arms", "negative-cost": "negative-cost"}[name]
    doc = json.loads(cases()[key]["text"])
    assert gate.evaluate(doc)["decision"] != "PROMOTE_ELIGIBLE"
