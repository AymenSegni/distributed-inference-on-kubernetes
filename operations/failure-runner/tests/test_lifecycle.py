"""Whole-exercise lifecycle tests in simulated time, using picker-unavailable.

Each test names the regression fixture of mission specification 7.5 it
covers. The matching reproduction of Part 11's published defect is in
test_legacy.py.
"""

from __future__ import annotations

import json
import os
import stat

import jsonschema

from fakes import CLUSTER_ID, PICKER, NAMESPACE, picker_responder, standard_cluster
from failure_runner.clock import FakeClock
from failure_runner.model import EXIT_CODES, RunnerError, Verdict


def statuses(outcome) -> dict[str, str]:
    return {a["id"]: a["status"] for a in outcome.record["assertions"]}


def event_types(outcome) -> list[str]:
    return [e["type"] for e in outcome.record["events"]]


def test_normal_path_passes_with_full_event_sequence(harness, result_schema):
    outcome, run = harness(exercise="picker-unavailable").run()
    assert outcome.verdict is Verdict.PASS, outcome.reason
    jsonschema.validate(outcome.record, result_schema)
    order = ["environment_verified", "state_captured", "load_ready", "baseline_qualified", "injection_started",
             "fault_confirmed", "observation_started", "observation_finished", "restore_started", "fault_cleared",
             "service_recovered", "load_finished", "cleanup_verified"]
    assert [t for t in event_types(outcome) if t in order] == order
    assert set(statuses(outcome)) == {"A1", "A2", "A3", "A4", "A5", "A6", "A7"}
    assert all(a["requirement"].startswith("operations/failure-contract.yaml#picker-unavailable/tiers/cpu/assertions/")
               for a in outcome.record["assertions"])
    assert outcome.record["cleanup"]["status"] == "VERIFIED"
    assert EXIT_CODES[outcome.verdict] == 0


def test_evidence_directory_is_complete_immutable_and_hashed(harness):
    outcome, run = harness(exercise="picker-unavailable").run()
    folder = run.evidence.path
    names = {p.name for p in folder.iterdir()}
    for required in ("result.json", "MANIFEST.sha256", "events.jsonl", "requests.jsonl", "baseline.json", "injection-proof.json",
                     "restoration-proof.json", "observations.jsonl", "populations.json", "timings.json", "budget.json",
                     "cleanup.json", "compensations.jsonl", "environment.json", "original-state.json", "load-config.json"):
        assert required in names, required
    assert str(folder).endswith(os.path.join("20261214T120000Z-abc123", "B1", "picker-unavailable"))
    for path in folder.iterdir():
        assert not path.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH), path
    listed = {a["path"].rsplit("/", 1)[-1] for a in outcome.record["artifacts"]}
    assert listed == names - {"result.json", "MANIFEST.sha256"}
    for line in (folder / "requests.jsonl").read_text().splitlines():
        row = json.loads(line)
        assert "messages" not in row and "content" not in json.dumps(row.get("outcome", {})).replace("content_chars", "")


def test_timings_separate_target_restoration_and_recovery(harness):
    outcome, run = harness(exercise="picker-unavailable").run()
    timings = json.loads((run.evidence.path / "timings.json").read_text())
    for key in ("injection_to_confirmation_s", "fault_held_s", "restoration_s", "recovery_from_reference_s", "rto_target_s"):
        assert key in timings
    assert timings["recovery_reference"] == "restore_started"
    assert timings["restoration_s"] > 0  # the fake picker needs 3 s to become Ready
    assert timings["rto_target_s"] == 120
    budget = json.loads((run.evidence.path / "budget.json").read_text())
    assert budget["budget_spent"] >= budget["failed"] > 0
    assert "latency-inclusive" in budget["scope"]


def test_failing_assertion_is_fail_with_nonzero_exit(harness):
    """Fixture: failing assertion exited 0 (Part 11 wrote 'differs' and exited 0)."""
    outcome, _ = harness(exercise="picker-unavailable", responder=picker_responder(fail_open=True)).run()
    assert outcome.verdict is Verdict.FAIL
    assert statuses(outcome)["A2"] == "FAIL"
    assert EXIT_CODES[outcome.verdict] == 1
    observed = next(a for a in outcome.record["assertions"] if a["id"] == "A2")["observed"]
    assert observed["served_during_fault"] > 0 and "drain window" in observed["note"]
    assert observed["served_seconds_after_confirmation"][0] >= 0


def test_unhealthy_service_before_the_fault_is_not_run(harness):
    """A picker that is already down cannot be faulted: the precondition holds the exercise."""
    clock = FakeClock()
    cluster = standard_cluster(clock)
    cluster.deployments[(NAMESPACE, PICKER)].replicas = 0  # the service is already broken
    h = harness(exercise="picker-unavailable", clock=clock, cluster=cluster)
    h.cluster.static[("llmisvc", NAMESPACE, "support-assistant")]["spec"]["router"]["scheduler"] = {}
    outcome, run = h.run()
    # the picker is unhealthy before the fault: the precondition holds the exercise
    assert outcome.verdict is Verdict.NOT_RUN
    assert cluster.operations == []


def test_baseline_with_too_few_successes_is_inconclusive(harness):
    """Fixture: missing baseline gave 'match'. A failed baseline is not a resilience pass, and nothing is injected."""
    clock = FakeClock()

    def flaky(cluster, seq, now):
        from fakes import Planned
        if seq % 3 == 0:
            return Planned(served_by=None, http_status=503, ttft=0.0, duration=0.05, terminal="http_error")
        return picker_responder()(cluster, seq, now)

    outcome, run = harness(exercise="picker-unavailable", clock=clock, responder=flaky).run()
    assert outcome.verdict is Verdict.INCONCLUSIVE
    assert "baseline not qualified" in outcome.reason
    assert "injection_started" not in event_types(outcome)
    assert EXIT_CODES[outcome.verdict] == 3


def test_partial_proof_is_not_masked_by_a_later_success(harness):
    """Fixture: intermediate proof failure masked by later success.

    Part 11's prove() ran `kubectl wait` and then an endpoints check; only the
    last command's status counted. Here the Deployment reports 0 replicas but
    the Service still has a ready endpoint, so the fault is not confirmed.
    """
    h = harness(exercise="picker-unavailable")
    # a second Service-selected Deployment keeps an endpoint ready: replicas 0 alone is not proof
    from fakes import FakeDeployment, PICKER_IMAGE
    h.cluster.add_deployment(FakeDeployment("stray-picker", NAMESPACE, 1, dict(h.cluster.services[(NAMESPACE, "support-assistant-epp-service")]),
                                            PICKER_IMAGE))
    outcome, _ = h.run()
    assert outcome.verdict is Verdict.INCONCLUSIVE
    assert "fault not proven" in outcome.reason
    assert "fault_confirmed" not in event_types(outcome)
    assert outcome.record["cleanup"]["status"] == "VERIFIED"


def test_proof_error_is_error_not_success(harness):
    h = harness(exercise="picker-unavailable")
    original = h.cluster.list
    calls = {"n": 0}

    def failing_list(resource, namespace, selector=None):
        if resource.startswith("endpointslice") and h.clock.monotonic() > 61:
            calls["n"] += 1
            raise RunnerError("kubectl get endpointslice failed: connection refused")
        return original(resource, namespace, selector)

    h.cluster.list = failing_list
    outcome, _ = h.run()
    assert outcome.verdict is Verdict.ERROR
    assert "endpointslice" in outcome.reason
    assert outcome.record["cleanup"]["status"] in ("VERIFIED", "FAILED")


def test_failure_during_observation_still_writes_the_record(harness, result_schema):
    """Fixture: 'during' failure lost the row (set -e ended Part 11's script before the CSV line)."""
    h = harness(exercise="picker-unavailable")
    original_get = h.cluster.get

    def broken(resource, name, namespace):
        if resource == "deployment.apps" and name.endswith("-kserve") and h.clock.monotonic() > 70:
            raise RunnerError("kubectl get deployment timed out after 25s")
        return original_get(resource, name, namespace)

    h.cluster.get = broken
    outcome, run = h.run()
    assert outcome.verdict is Verdict.ERROR
    assert outcome.result_path.is_file()
    jsonschema.validate(outcome.record, result_schema)
    assert outcome.record["cleanup"]["status"] == "VERIFIED"  # restored despite the error
    assert h.cluster.deployments[(NAMESPACE, PICKER)].replicas == 1


def test_early_load_exit_is_inconclusive(harness):
    """Fixture: early load exit. Part 11 waited on inference-perf and counted an empty stage as zero failures."""
    outcome, _ = harness(exercise="picker-unavailable", die_at=80.0).run()
    assert outcome.verdict is Verdict.INCONCLUSIVE
    assert "load generator" in outcome.reason


def test_failed_restoration_is_recorded_and_not_masked(harness):
    """Fixture: failed restoration. A passing contract cannot hide a cleanup failure."""
    h = harness(exercise="picker-unavailable")
    h.cluster.fail_operations = lambda op: "admission webhook denied the request" if op["op"] == "scale" and op["replicas"] > 0 else None
    outcome, run = h.run()
    assert outcome.verdict is Verdict.ERROR
    assert outcome.record["cleanup"]["status"] == "FAILED"
    assert "cleanup failed" in outcome.reason
    assert "cleanup_failed" in event_types(outcome)
    ledger = [json.loads(line) for line in (run.evidence.path / "compensations.jsonl").read_text().splitlines()]
    assert ledger[0]["event"] == "registered"
    assert any(entry["event"] == "failed" for entry in ledger)


def test_restoration_that_never_verifies_is_bounded(harness):
    """Fixture: timeout. Part 11's `until recovered; do sleep 5; done` had no bound."""
    clock = FakeClock()
    h = harness(exercise="picker-unavailable", clock=clock)
    h.cluster.deployments[(NAMESPACE, PICKER)].ready_delay = 3.0

    def never_ready(now):
        if now > 70:
            h.cluster.deployments[(NAMESPACE, PICKER)].ready_delay = 1e9

    h.cluster.hooks.append(never_ready)
    outcome, run = h.run()
    assert outcome.verdict is Verdict.ERROR
    assert "restoration not verified" in outcome.reason
    # bounded: baseline, fault window, one restore wait and one final cleanup wait, plus slack
    assert clock.monotonic() <= 61.5 + 60 + 300 + 300 + 5


def test_mismatched_sandbox_refuses_before_any_mutation(harness):
    """Fixture: mismatched sandbox. The right context name on the wrong cluster is refused."""
    h = harness(exercise="picker-unavailable")
    h.cluster.cluster_id = "11111111-2222-4333-8444-555555555555"
    outcome, _ = h.run()
    assert outcome.verdict is Verdict.ERROR
    assert "cluster-id mismatch" in outcome.reason
    assert h.cluster.operations == []
    assert h.loads == []


def test_non_disposable_and_wrong_namespace_are_refused(harness):
    h = harness(exercise="picker-unavailable")
    h.cluster.disposable = "false"
    outcome, _ = h.run()
    assert outcome.verdict is Verdict.ERROR and h.cluster.operations == []

    from conftest import sandbox_entry
    h2 = harness(exercise="picker-unavailable", entry=sandbox_entry(permitted_namespaces=("monitoring",)))
    outcome2, _ = h2.run(run_id="20261214T120000Z-def456")
    assert outcome2.verdict is Verdict.ERROR
    assert "not permitted" in outcome2.reason
    assert h2.cluster.operations == []


def test_no_guard_is_default_deny(harness):
    outcome, _ = harness(exercise="picker-unavailable", guard=False).run()
    assert outcome.verdict is Verdict.ERROR
    assert "authorization" in outcome.reason


def test_interrupted_run_restores_and_records_error(harness, result_schema):
    """Fixture: interrupted run. SIGINT/SIGTERM set the cancel event; cleanup still runs."""
    clock = FakeClock()
    clock.cancel_at = 90.0  # inside the fault window
    h = harness(exercise="picker-unavailable", clock=clock)
    outcome, _ = h.run()
    assert outcome.verdict is Verdict.ERROR
    assert "interrupted" in outcome.reason
    assert outcome.record["cleanup"]["status"] == "VERIFIED"
    assert h.cluster.deployments[(NAMESPACE, PICKER)].replicas == 1
    jsonschema.validate(outcome.record, result_schema)


def test_repeated_cleanup_is_idempotent(harness):
    """Fixture: repeated cleanup. The restore pass and the final cleanup pass both run; the second is a no-op."""
    h = harness(exercise="picker-unavailable")
    outcome, run = h.run()
    scale_ups = [op for op in h.cluster.operations if op["op"] == "scale" and op["replicas"] == 1]
    assert len(scale_ups) == 1
    comp = run.compensations.items[0]
    assert comp.attempts == 2 and comp.state == "verified"
    run.compensations._ledger = lambda entry: None  # the evidence is finalized and read-only
    run.compensations.run_all()
    assert len([op for op in h.cluster.operations if op["op"] == "scale" and op["replicas"] == 1]) == 1


def test_controller_reverting_the_fault_is_inconclusive(harness):
    h = harness(exercise="picker-unavailable")

    def controller(now):
        if now > 80 and h.cluster.deployments[(NAMESPACE, PICKER)].replicas == 0:
            h.cluster.deployments[(NAMESPACE, PICKER)].replicas = 1

    h.cluster.hooks.append(controller)
    outcome, _ = h.run()
    assert outcome.verdict is Verdict.INCONCLUSIVE
    assert "did not hold" in outcome.reason


def test_scheduler_replicas_set_is_not_run(harness):
    clock = FakeClock()
    cluster = standard_cluster(clock, scheduler_replicas=1)
    outcome, _ = harness(exercise="picker-unavailable", clock=clock, cluster=cluster).run()
    assert outcome.verdict is Verdict.NOT_RUN
    assert "scheduler.replicas" in outcome.reason
    assert outcome.record["started_at"] is None and outcome.record["assertions"] == []
    assert cluster.operations == []


def test_required_exercise_without_adapter_is_not_run(harness, result_schema):
    outcome, _ = harness(exercise="storage-invalid-revision").run()
    assert outcome.verdict is Verdict.NOT_RUN
    assert EXIT_CODES[outcome.verdict] != 0
    jsonschema.validate(outcome.record, result_schema)


def test_optional_exercise_without_adapter_is_skipped(harness, result_schema):
    outcome, _ = harness(exercise="gateway-tls-failure").run(required=False)
    assert outcome.verdict is Verdict.SKIPPED
    jsonschema.validate(outcome.record, result_schema)


def test_missing_assertion_mapping_is_an_error(harness):
    """F43: every declared assertion must be evaluated; an undeclared one is an error."""

    def add_assertion(data):
        for exercise in data["exercises"]:
            if exercise["id"] == "picker-unavailable":
                exercise["tiers"]["cpu"]["assertions"].append({"id": "A9", "kind": "during-fault", "requirement": "a requirement the adapter does not evaluate"})

    outcome, _ = harness(exercise="picker-unavailable", contract_override=add_assertion).run()
    assert outcome.verdict is Verdict.ERROR
    assert statuses(outcome)["A9"] == "ERROR"


def test_composition_drift_is_an_error_unless_allowed(harness):
    drift = {"record": {"effective_images": []}, "full": {},
             "conformance": {"mismatches": [{"repository": "ghcr.io/llm-d/llm-d-inference-sim", "lock_digest": "sha256:aa", "observed": ["sha256:bb"]}],
                             "unverifiable": []}}
    outcome, _ = harness(exercise="picker-unavailable").run(capture=lambda: drift)
    assert outcome.verdict is Verdict.ERROR
    assert "differ from composition B1" in outcome.reason


def test_sandbox_identity_in_record(harness):
    outcome, _ = harness(exercise="picker-unavailable").run()
    assert outcome.record["environment"]["cluster_identity"] == f"cluster-id={CLUSTER_ID}"
    assert outcome.record["validation_scope"] == "integration-validated"
    assert outcome.record["integration_subtype"] == "cpu-gateway"
