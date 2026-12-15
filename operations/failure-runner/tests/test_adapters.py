"""Adapters other than picker-unavailable, each on its normal path and its key negative case.

Fixture covered here: no requests assigned to the victim (Part 11's stream
assertion passed vacuously when the killed pod carried nothing).
"""

from __future__ import annotations

import jsonschema

from fakes import NAMESPACE, PICKER, WORKLOAD, Planned, stream_responder, standard_cluster
from failure_runner.clock import FakeClock
from failure_runner.model import Verdict


def statuses(outcome) -> dict[str, str]:
    return {a["id"]: a["status"] for a in outcome.record["assertions"]}


# -- picker-leader-loss --------------------------------------------------------

def test_leader_loss_passes_when_a_follower_takes_over(harness, result_schema):
    clock = FakeClock()
    cluster = standard_cluster(clock, picker_replicas=2, leader_election=True)
    h = harness(exercise="picker-leader-loss", clock=clock, cluster=cluster)
    outcome, run = h.run()
    assert outcome.verdict is Verdict.PASS, (outcome.reason, statuses(outcome))
    jsonschema.validate(outcome.record, result_schema)
    a2 = next(a for a in outcome.record["assertions"] if a["id"] == "A2")
    assert a2["observed"]["switchover_s"] <= 30
    assert a2["expected"]["basis"].startswith("declared target")
    deletes = [op for op in cluster.operations if op["op"] == "delete"]
    assert len(deletes) == 1 and deletes[0]["name"] == run.ctx.state["victim"]


def test_leader_loss_slower_than_target_fails(harness):
    clock = FakeClock()
    cluster = standard_cluster(clock, picker_replicas=2, leader_election=True)
    cluster.lease_takeover_s = 45.0
    outcome, _ = harness(exercise="picker-leader-loss", clock=clock, cluster=cluster).run()
    assert outcome.verdict is Verdict.FAIL
    assert statuses(outcome)["A2"] == "FAIL"


def test_leader_loss_needs_two_replicas(harness):
    outcome, _ = harness(exercise="picker-leader-loss").run()
    assert outcome.verdict is Verdict.NOT_RUN
    assert ">= 2" in outcome.reason


# -- prometheus-unavailable ------------------------------------------------------

def test_prometheus_unavailable_passes_with_fallback_held(harness, result_schema):
    clock = FakeClock()
    cluster = standard_cluster(clock, keda=True)
    h = harness(exercise="prometheus-unavailable", clock=clock, cluster=cluster, prometheus=True)
    outcome, run = h.run()
    assert outcome.verdict is Verdict.PASS, (outcome.reason, statuses(outcome))
    jsonschema.validate(outcome.record, result_schema)
    a2 = next(a for a in outcome.record["assertions"] if a["id"] == "A2")
    onset = a2["observed"]["support-assistant-kserve-keda"]
    assert onset["configured_allowance_s"] == 45 and onset["allowance_is_a_deadline"] is False
    assert onset["onset_s"] is not None


def test_prometheus_outage_that_scales_down_fails(harness):
    clock = FakeClock()
    cluster = standard_cluster(clock, keda=True, workload_replicas=2)
    cluster.so_scale_down_on_outage = True
    outcome, _ = harness(exercise="prometheus-unavailable", clock=clock, cluster=cluster, prometheus=True).run()
    assert outcome.verdict in (Verdict.FAIL, Verdict.ERROR)
    assert statuses(outcome)["A3"] == "FAIL"


def test_prometheus_unavailable_without_keda_is_not_run(harness):
    outcome, _ = harness(exercise="prometheus-unavailable", prometheus=True).run()
    assert outcome.verdict is Verdict.NOT_RUN
    assert "KEDA" in outcome.reason


def test_prometheus_unavailable_without_prometheus_url_is_not_run(harness):
    clock = FakeClock()
    cluster = standard_cluster(clock, keda=True)
    outcome, _ = harness(exercise="prometheus-unavailable", clock=clock, cluster=cluster).run()
    assert outcome.verdict is Verdict.NOT_RUN
    assert "PROMETHEUS_URL" in outcome.reason


# -- stream-interrupted ---------------------------------------------------------

def test_stream_interrupted_passes_and_classifies_victim_streams(harness, result_schema):
    clock = FakeClock()
    cluster = standard_cluster(clock, workload_replicas=2)
    h = harness(exercise="stream-interrupted", clock=clock, cluster=cluster, responder=stream_responder())
    outcome, run = h.run()
    assert outcome.verdict is Verdict.PASS, (outcome.reason, statuses(outcome))
    jsonschema.validate(outcome.record, result_schema)
    a3 = next(a for a in outcome.record["assertions"] if a["id"] == "A3")
    assert a3["observed"]["victim_terminal_classes"].get("truncated", 0) >= 1
    assert run.ctx.state["victim_inflight"]


def test_no_request_on_the_victim_is_inconclusive(harness):
    """Fixture: no requests assigned to victim."""
    clock = FakeClock()
    cluster = standard_cluster(clock, workload_replicas=2)

    def short(cluster, seq, now):  # streams finish instantly: nothing is ever in flight
        pods = cluster.serving_pods()
        return Planned(served_by=pods[seq % len(pods)].name, http_status=200, ttft=0.001, duration=0.002, terminal="complete_length")

    def override(data):
        for exercise in data["exercises"]:
            if exercise["id"] == "stream-interrupted":
                exercise["tiers"]["cpu"]["profile"] = "cpu-functional-fast"

    outcome, _ = harness(exercise="stream-interrupted", clock=clock, cluster=cluster, responder=short, contract_override=override).run()
    assert outcome.verdict is Verdict.INCONCLUSIVE
    assert "no stream was in flight" in outcome.reason or "median stream duration" in outcome.reason
    assert [op for op in cluster.operations if op["op"] == "delete"] == []


def test_short_streams_fail_the_long_stream_baseline(harness):
    clock = FakeClock()
    cluster = standard_cluster(clock, workload_replicas=2)
    outcome, _ = harness(exercise="stream-interrupted", clock=clock, cluster=cluster, responder=stream_responder(duration=2.0)).run()
    assert outcome.verdict is Verdict.INCONCLUSIVE
    assert "median stream duration" in outcome.reason


def test_stream_interrupted_needs_pod_name(harness):
    clock = FakeClock()
    cluster = standard_cluster(clock, pod_name_env=False)
    outcome, _ = harness(exercise="stream-interrupted", clock=clock, cluster=cluster, responder=stream_responder()).run()
    assert outcome.verdict is Verdict.NOT_RUN
    assert "POD_NAME" in outcome.reason


def test_stream_interrupted_needs_two_replicas(harness):
    clock = FakeClock()
    cluster = standard_cluster(clock, workload_replicas=1)
    outcome, _ = harness(exercise="stream-interrupted", clock=clock, cluster=cluster, responder=stream_responder()).run()
    assert outcome.verdict is Verdict.NOT_RUN


# -- pod-drain -------------------------------------------------------------------

def test_pod_drain_with_long_grace_passes(harness, result_schema):
    clock = FakeClock()
    cluster = standard_cluster(clock, workload_replicas=2, workload_grace=60.0)
    h = harness(exercise="pod-drain", clock=clock, cluster=cluster, responder=stream_responder())
    outcome, run = h.run()
    assert outcome.verdict is Verdict.PASS, (outcome.reason, statuses(outcome))
    jsonschema.validate(outcome.record, result_schema)
    a2 = next(a for a in outcome.record["assertions"] if a["id"] == "A2")
    assert a2["expected"]["grace_s"] == 60 and a2["expected"]["grace_source"] == "pod spec"


def test_pod_drain_cut_before_the_grace_deadline_fails(harness):
    clock = FakeClock()
    cluster = standard_cluster(clock, workload_replicas=2, workload_grace=60.0)
    original = cluster.operate

    def cut_early(op):
        original(op)
        if op["op"] == "delete":  # the process dies after 2 s although the pod claims 60 s
            for dep in cluster.deployments.values():
                for pod in dep.pods:
                    if pod.name == op["name"]:
                        cluster.cut_times[pod.name] = cluster.now() + 2.0

    cluster.operate = cut_early
    outcome, _ = harness(exercise="pod-drain", clock=clock, cluster=cluster, responder=stream_responder()).run()
    assert outcome.verdict is Verdict.FAIL
    assert statuses(outcome)["A2"] == "FAIL"


def test_new_traffic_to_a_draining_pod_fails(harness):
    clock = FakeClock()
    cluster = standard_cluster(clock, workload_replicas=2, workload_grace=60.0)
    state: dict[str, str] = {}

    def sticky(cluster, seq, now):  # keeps routing to the first pod even while it drains
        dep = cluster.deployments[(NAMESPACE, WORKLOAD)]
        target = state.setdefault("pod", dep.pods[0].name)
        if not cluster.picker_ready():
            return Planned(served_by=None, http_status=503, ttft=0.0, duration=0.05, terminal="http_error")
        alive = [p.name for p in dep.pods if p.gone_at is None or p.gone_at > now]
        pod = target if target in alive and seq % 2 == 0 else alive[-1]
        return Planned(served_by=pod, http_status=200, ttft=0.3, duration=20.0, terminal="complete_length")

    outcome, _ = harness(exercise="pod-drain", clock=clock, cluster=cluster, responder=sticky).run()
    assert statuses(outcome)["A3"] == "FAIL"
    assert outcome.verdict is Verdict.FAIL
    assert (NAMESPACE, PICKER) in cluster.deployments
