# Provenance: composed for DI-OPERATE-01 (M9, F06, F20, F25, F26). Validation status: these are the unit tests.
"""Promotion gate: every regression fixture, boundaries and malformed input.

Every score, latency, rate and cost here is a synthetic test input, not a measurement."""

from __future__ import annotations

import copy
import json

import pytest

from gate_fixtures import cases
from qgate import gate, schemas
from qgate.cli import load_gate_input

CASES = cases()


def decide(text_or_doc):
    if isinstance(text_or_doc, str):
        try:
            doc = load_gate_input(text_or_doc)
        except ValueError as exc:
            return gate._decision({}, "ERROR", {}, {}, [str(exc)])
        return gate.evaluate(doc)
    return gate.evaluate(text_or_doc)


@pytest.fixture
def base():
    return json.loads(CASES["passing-candidate"]["text"])


def test_every_listed_fixture_exists():
    required = {"missing-request-goodput", "missing-attainment-and-finish-reasons", "zero-goodput-both-arms",
                "negative-cost", "one-paired-item", "identical-tiny-sample", "missing-baseline",
                "missing-critical-slice", "regression-hidden-by-aggregate", "duplicate-pairs", "nonfinite-values",
                "mismatched-composition", "passing-candidate", "malformed-json", "unknown-schema-version",
                "all-failures", "new-canary-failure"}
    assert required <= set(CASES)


@pytest.mark.parametrize("name", sorted(CASES))
def test_fixture_decision(name):
    case = CASES[name]
    d = decide(case["text"])
    assert schemas.errors(d, "quality-gate-decision.schema.json") == []
    expected = case["expected_decision"]
    if expected == "ERROR":
        assert d["status"] == "ERROR" and d["decision"] == "HOLD" and d["exit_code"] == 3 and d["input_errors"]
    else:
        assert d["decision"] == expected, json.dumps(d["groups"], indent=1)[:3000]
    if case["expected_check"]:
        group, check = case["expected_check"].split("/", 1)
        statuses = {c["id"]: c["status"] for c in d["groups"][group]["checks"]}
        assert check in statuses, statuses
        assert statuses[check] == {"REJECT": "FAIL", "HOLD": "HOLD"}[expected]


@pytest.mark.parametrize("name", sorted(CASES))
def test_nothing_but_the_complete_fixture_promotes(name):
    d = decide(CASES[name]["text"])
    if name != "passing-candidate":
        assert d["decision"] != "PROMOTE_ELIGIBLE"


def test_promote_eligible_requires_approval_and_takes_no_action(base):
    d = decide(base)
    assert d["decision"] == "PROMOTE_ELIGIBLE" and d["exit_code"] == 0
    assert d["automatic_action"] == "none" and d["requires_approval"]


def test_hidden_regression_reports_slice_and_overall(base):
    d = decide(CASES["regression-hidden-by-aggregate"]["text"])
    assert d["statistics"]["overall"]["status"] == "PASS"
    assert d["statistics"]["slice:contract-review"]["status"] == "FAIL"


def test_all_failures_reports_every_group(base):
    d = decide(CASES["all-failures"]["text"])
    for group in ("quality", "latency", "goodput", "errors", "cost"):
        assert d["groups"][group]["status"] == "FAIL", group


# Boundaries
def _set_latency(doc, name, cand, base_v=None):
    doc["latency"]["candidate"]["metrics_s"][name] = cand
    if base_v is not None:
        doc["latency"]["baseline"]["metrics_s"][name] = base_v


def test_latency_exactly_at_slo_passes(base):
    _set_latency(base, "ttft_p95_s", 1.0, 0.95)
    assert decide(base)["decision"] == "PROMOTE_ELIGIBLE"


def test_latency_just_above_slo_fails_even_if_baseline_is_worse(base):
    _set_latency(base, "ttft_p95_s", 1.0001, 2.0)
    d = decide(base)
    assert d["decision"] == "REJECT"
    assert any("absolute SLO" in c["detail"] for c in d["groups"]["latency"]["checks"])


def test_latency_ratio_boundary(base):
    _set_latency(base, "tpot_p95_s", 0.0429, 0.039)   # 0.039 x 1.1 = 0.0429
    assert decide(base)["groups"]["latency"]["status"] == "PASS"
    _set_latency(base, "tpot_p95_s", 0.04291, 0.039)
    assert decide(base)["groups"]["latency"]["status"] == "FAIL"


def test_optional_p99_skipped_with_predeclared_reason(base):
    m = base["policy"]["latency"]["metrics"][2]
    m["required"] = False
    m["optional_reason"] = "replay too short for p99 at this workload"
    del base["latency"]["candidate"]["metrics_s"]["ttft_p99_s"]
    d = decide(base)
    assert d["decision"] == "PROMOTE_ELIGIBLE"
    assert {c["id"]: c["status"] for c in d["groups"]["latency"]["checks"]}["ttft_p99_s"] == "SKIPPED"


def test_optional_metric_without_reason_is_input_error(base):
    base["policy"]["latency"]["metrics"][2]["required"] = False
    assert decide(base)["status"] == "ERROR"


def test_p99_with_too_few_requests_holds(base):
    base["latency"]["candidate"]["requests"] = 8000
    d = decide(base)
    assert {c["id"]: c["status"] for c in d["groups"]["latency"]["checks"]}["ttft_p99_s"] == "HOLD"


def test_goodput_equal_to_baseline_passes_and_below_fails(base):
    base["goodput"]["candidate"]["request_goodput"] = 40.0
    assert decide(base)["groups"]["goodput"]["status"] == "PASS"
    base["goodput"]["candidate"]["request_goodput"] = 39.99
    assert decide(base)["groups"]["goodput"]["status"] == "FAIL"


def test_replay_below_production_rate_holds(base):
    base["goodput"]["candidate"]["replay_rate_ratio"] = 0.5
    assert decide(base)["groups"]["goodput"]["status"] == "HOLD"


def test_zero_baseline_error_rate_uses_absolute_margin(base):
    base["errors"]["baseline"]["errored"] = 0
    base["errors"]["candidate"]["errored"] = 20       # 0.001 increase: at the limit
    assert decide(base)["groups"]["errors"]["status"] == "PASS"
    base["errors"]["candidate"]["errored"] = 21
    assert decide(base)["groups"]["errors"]["status"] == "FAIL"


def test_absolute_error_limit_applies_even_if_baseline_is_worse(base):
    base["errors"]["baseline"]["errored"] = 400
    base["errors"]["candidate"]["errored"] = 201       # 1.005% > 1%
    assert decide(base)["groups"]["errors"]["status"] == "FAIL"


def test_sse_unknown_holds_and_false_fails(base):
    base["errors"]["candidate"]["sse_terminal_ok"] = None
    assert decide(base)["groups"]["errors"]["status"] == "HOLD"
    base["errors"]["candidate"]["sse_terminal_ok"] = False
    assert decide(base)["groups"]["errors"]["status"] == "FAIL"


def test_cost_margin_boundary(base):
    from decimal import ROUND_DOWN, Decimal
    b = Decimal(base["cost"]["baseline"]["cost_per_good_request"]["fleet_fully_loaded"]["value"])
    c = base["cost"]["candidate"]["cost_per_good_request"]["fleet_fully_loaded"]
    at_limit = (b * Decimal("1.05")).quantize(Decimal("0.000001"), rounding=ROUND_DOWN)
    c["value"] = c["lower"] = c["upper"] = str(at_limit)
    assert decide(base)["groups"]["cost"]["status"] == "PASS"
    c["value"] = c["lower"] = c["upper"] = str((b * Decimal("1.06")).quantize(Decimal("0.000001")))
    assert decide(base)["groups"]["cost"]["status"] == "FAIL"


def test_cost_currency_mismatch_holds(base):
    base["cost"]["candidate"]["currency"] = "XXX"
    assert decide(base)["groups"]["cost"]["status"] == "HOLD"


def test_cost_undefined_holds(base):
    c = base["cost"]["candidate"]["cost_per_good_request"]["fleet_fully_loaded"]
    c.update(status="undefined", value=None, lower=None, upper=None)
    assert decide(base)["groups"]["cost"]["status"] == "HOLD"


def test_missing_pairs_above_policy_hold(base):
    for p in base["quality"]["pairs"][:10]:
        p["candidate"] = None          # 10 of 240 = 4.2% > 2%
    assert {c["id"]: c["status"] for c in decide(base)["groups"]["quality"]["checks"]}["missing-pairs"] == "HOLD"


def test_failed_judgments_are_not_imputed(base):
    for p in base["quality"]["pairs"][:4]:
        p["baseline"] = None           # 1.7%: allowed, excluded from the interval
    d = decide(base)
    assert d["statistics"]["overall"]["units"] == 236


def test_score_out_of_range_is_input_error(base):
    base["quality"]["pairs"][0]["candidate"] = 2
    assert decide(base)["status"] == "ERROR"


def test_repeated_attempts_need_cluster_method(base):
    extra = copy.deepcopy(base["quality"]["pairs"][0])
    extra.update(pair_id="extra", attempt=1)
    base["quality"]["pairs"].append(extra)
    assert decide(base)["status"] == "ERROR"


def test_cluster_bootstrap_method_on_rubric_scores(base):
    q = base["policy"]["quality"]
    q["method"] = "task-cluster-bootstrap"
    q["bootstrap"] = {"resamples": 2000, "seed": 20261214}
    pairs = []
    for i, p in enumerate(base["quality"]["pairs"]):
        for attempt in range(2):
            v = 0.8 + ((i * 7 + attempt) % 5) / 50
            pairs.append({"pair_id": f"{p['pair_id']}-{attempt}", "task_id": p["task_id"], "attempt": attempt,
                          "slice": p["slice"], "candidate": v, "baseline": 0.8 + ((i * 3 + attempt) % 5) / 50})
    base["quality"]["pairs"] = pairs
    d = decide(base)
    assert d["statistics"]["overall"]["method"] == "task-cluster-bootstrap"
    assert d["statistics"]["overall"]["units"] == 240


def test_judge_calibration_missing_holds(base):
    base["quality"]["judge_calibration"] = None
    assert {c["id"]: c["status"] for c in decide(base)["groups"]["quality"]["checks"]}["judge"] == "HOLD"


def test_judge_low_agreement_holds(base):
    base["quality"]["judge_calibration"]["by_slice"]["contract-review"] = {"agree": 60, "disagree": 40, "grader_errors": 0, "inconclusive": 0}
    assert {c["id"]: c["status"] for c in decide(base)["groups"]["quality"]["checks"]}["judge"] == "HOLD"


def test_judge_not_approved_for_data_holds(base):
    base["quality"]["judge_calibration"]["data_sensitivity"] = "confidential"
    assert {c["id"]: c["status"] for c in decide(base)["groups"]["quality"]["checks"]}["judge"] == "HOLD"


def test_canary_too_small_holds(base):
    base["quality"]["canary"]["cases_run"] = 3
    assert {c["id"]: c["status"] for c in decide(base)["groups"]["quality"]["checks"]}["canary"] == "HOLD"


def test_baseline_failures_fixed_by_candidate_are_not_new_failures(base):
    base["quality"]["canary"]["candidate_failures"] = []
    assert decide(base)["decision"] == "PROMOTE_ELIGIBLE"


def test_different_workloads_rejected_as_input(base):
    base["baseline"]["workload_id"] = "other-replay"
    assert decide(base)["status"] == "ERROR"


def test_cost_report_for_other_composition_is_input_error(base):
    base["cost"]["candidate"]["composition_id"] = "B0"
    assert decide(base)["status"] == "ERROR"


def test_prerequisite_inconclusive_holds(base):
    rec = base["prerequisites"][3]
    rec["status"], rec["status_reason"] = "INCONCLUSIVE", "required sink missing"
    rec["assertions"][0]["status"] = "INCONCLUSIVE"
    assert decide(base)["groups"]["prerequisites"]["status"] == "HOLD"


def test_non_object_input_is_error():
    assert decide("[1, 2]")["status"] == "ERROR"
