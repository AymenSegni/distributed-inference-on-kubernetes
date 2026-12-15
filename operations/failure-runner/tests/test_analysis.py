"""Populations, baseline, recovery windows, percentiles and budget (F32, F33, F45, F52)."""

from __future__ import annotations

from failure_runner.analysis import (
    BaselineCriteria,
    RecoveryCriteria,
    assign_populations,
    crossed_boundaries,
    error_budget,
    find_recovery,
    nearest_rank,
    qualify_baseline,
    window_stats,
)
from failure_runner.load import LoadProfile, RequestRecord

PROFILE = LoadProfile(id="p", kind="functional-fast", rate_rps=2, max_tokens=16, request_timeout_s=30, max_concurrency=8,
                      ttft_bound_s=5, total_bound_s=15)
CRITERIA = RecoveryCriteria(window_s=10, windows_required=2, min_samples=5, min_success_ratio=0.99, min_relative_goodput=0.9,
                            deadline_s=60, rto_target_s=60)


def req(seq: int, t: float, ok: bool = True, ttft: float = 0.2, dur: float = 1.0, finished: bool = True) -> RequestRecord:
    r = RequestRecord(seq=seq, request_id=f"r{seq}", profile="p", submitted_utc="2026-12-14T12:00:00Z", submitted_s=t)
    r.headers_s = t + 0.05
    if finished:
        r.finished_s = t + dur
        r.first_data_s = t + ttft if ok else None
        r.terminal = "complete_stop" if ok else "http_error"
        r.category = "success" if ok else "failed_before_stream"
    return r


def series(start: float, end: float, ok=lambda t: True, rate: float = 2.0) -> list[RequestRecord]:
    out, t, i = [], start, 0
    while t < end:
        out.append(req(i, t, ok(t)))
        t += 1 / rate
        i += 1
    return out


def test_nearest_rank_percentile():
    assert nearest_rank([], 0.99) is None
    assert nearest_rank([3, 1, 2], 0.99) == 3
    assert nearest_rank(list(range(1, 101)), 0.99) == 99


def test_window_membership_is_by_submission_time_and_censoring_counts():
    records = [req(0, 1.0), req(1, 9.5, dur=5.0), req(2, 5.0, finished=False)]
    stats = window_stats(records, PROFILE, 0, 10)
    assert stats.submitted == 3 and stats.finished == 2 and stats.censored == 1


def test_out_of_bound_success_is_not_in_bound():
    records = [req(0, 0, ttft=6.0), req(1, 1)]
    stats = window_stats(records, PROFILE, 0, 10)
    assert stats.successes == 2 and stats.in_bound == 1


def test_baseline_with_no_samples_is_not_qualified():
    """Part 11 never looked at stage 0; an empty or failed baseline must hold the exercise."""
    result = qualify_baseline([], PROFILE, BaselineCriteria(60, 60, 0.99, 100), 0, 60)
    assert not result.qualified
    assert any("goodput is zero" in r for r in result.reasons)


def test_baseline_with_failures_is_not_qualified():
    records = series(0, 60, ok=lambda t: int(t) % 2 == 0)
    result = qualify_baseline(records, PROFILE, BaselineCriteria(60, 60, 0.99, 100), 0, 60)
    assert not result.qualified


def test_healthy_baseline_qualifies():
    result = qualify_baseline(series(0, 60), PROFILE, BaselineCriteria(60, 60, 0.99, 100), 0, 60)
    assert result.qualified and result.stats.goodput_rps == 2.0


def test_unhealthy_metric_disqualifies_baseline():
    result = qualify_baseline(series(0, 60), PROFILE, BaselineCriteria(60, 60, 0.99, 100), 0, 60, ["up EMPTY"])
    assert not result.qualified


def test_recovery_found_at_first_qualifying_run():
    records = series(0, 100, ok=lambda t: t >= 30)
    result = find_recovery(records, PROFILE, CRITERIA, baseline_goodput=2.0, fault_cleared_s=10, evaluable_until_s=100)
    assert result.status == "RECOVERED" and result.recovered_at_s == 30


def test_recovery_relative_to_zero_baseline_is_refused():
    result = find_recovery(series(0, 100), PROFILE, CRITERIA, baseline_goodput=0.0, fault_cleared_s=10, evaluable_until_s=100)
    assert result.status == "INSUFFICIENT"


def test_not_recovered_within_deadline():
    records = series(0, 200, ok=lambda t: False)
    result = find_recovery(records, PROFILE, CRITERIA, baseline_goodput=2.0, fault_cleared_s=10, evaluable_until_s=200)
    assert result.status == "NOT_RECOVERED"


def test_recovery_starting_after_the_deadline_does_not_count():
    records = series(0, 200, ok=lambda t: t >= 100)
    result = find_recovery(records, PROFILE, CRITERIA, baseline_goodput=2.0, fault_cleared_s=10, evaluable_until_s=200)
    assert result.status == "NOT_RECOVERED"


def test_windows_without_samples_are_insufficient_not_passing():
    result = find_recovery([], PROFILE, CRITERIA, baseline_goodput=2.0, fault_cleared_s=10, evaluable_until_s=200)
    assert result.status == "INSUFFICIENT"


def test_observation_shorter_than_deadline_is_insufficient():
    records = series(0, 40, ok=lambda t: False)
    result = find_recovery(records, PROFILE, CRITERIA, baseline_goodput=2.0, fault_cleared_s=10, evaluable_until_s=40)
    assert result.status == "INSUFFICIENT"


def test_populations_use_actual_times_and_streams_crossing_boundaries():
    marks = {"injection_started": 10.0, "fault_confirmed": 12.0, "restore_started": 30.0, "fault_cleared": 35.0}
    records = [req(0, 1.0), req(1, 9.0, dur=5.0), req(2, 11.0), req(3, 12.0), req(4, 20.0), req(5, 31.0), req(6, 40.0)]
    pops = assign_populations(records, marks)
    assert [r.seq for r in pops["pre_fault"]] == [0]
    assert [r.seq for r in pops["crossing_injection"]] == [1]
    assert [r.seq for r in pops["unconfirmed_gap"]] == [2, 3]
    assert [r.seq for r in pops["during_fault"]] == [4]
    assert [r.seq for r in pops["restoration"]] == [5]
    assert [r.seq for r in pops["post_restore"]] == [6]
    assert crossed_boundaries(records[1], marks) == ["injection_started", "fault_confirmed"]


def test_populations_without_injection_are_all_pre_fault_or_crossing():
    pops = assign_populations([req(0, 1.0), req(1, 2.0, finished=False)], {})
    assert len(pops["pre_fault"]) == 1 and len(pops["crossing_injection"]) == 1


def test_budget_counts_latency_failures():
    records = [req(0, 10, ok=False), req(1, 11, ttft=9.0), req(2, 12), req(3, 13, finished=False)]
    budget = error_budget(records, PROFILE, 10, 20)
    assert budget["failed"] == 1 and budget["succeeded_out_of_bound"] == 1 and budget["censored"] == 1
    assert budget["budget_spent"] == 3
