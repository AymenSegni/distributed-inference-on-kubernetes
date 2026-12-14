"""Exercise picker-unavailable: the Endpoint Picker has no ready endpoint.

Provenance
  Form: composed for DI-OPERATE-01 (M5). Replaces Part 11's
    exercises/picker-unavailable.sh.
  Source: operations/failure-contract.yaml#picker-unavailable; object names
    and labels from KServe v0.21.0 (see failure_runner/workload.py).
  Validation: static-validated (offline lifecycle tests with a fake cluster in
    operations/failure-runner/tests/test_adapters.py). Not run on a cluster.

What changed from Part 11's script
  - The picker Service comes from the InferencePool's endpointPickerRef, not a
    hard-coded name (Part 11 used support-assistant-epp-service, which is what
    the v0.21.0 preset renders; a lab that differs is detected, not assumed).
  - A set scheduler.replicas makes KServe restore the replicas, so the fault
    cannot be held: the exercise reports NOT_RUN instead of a meaningless pass.
  - The fault is checked in every sample of the window, not once.
  - Assertions read request-level outcomes by actual time, not stage counters.
"""

from __future__ import annotations

from typing import Any

from failure_runner.adapter import Adapter, ExerciseContext, FaultNotHeld, label_selector, pod_ready
from failure_runner.model import AssertionResult, AssertionStatus, PreconditionUnmet, Proof
from failure_runner.workload import (
    LLMISVC,
    deployment_counts,
    picker_deployment_name,
    picker_service,
    ready_endpoints,
    require,
    scheduler_labels,
    workload_deployment_name,
)


class PickerUnavailable(Adapter):
    exercise_id = "picker-unavailable"
    rto_reference = "restore_started"

    def _picker_pods_ready(self, ctx: ExerciseContext) -> int:
        pods = ctx.kube.list("pod", ctx.env.namespace, label_selector(scheduler_labels(ctx.env.llmisvc_name)))
        return sum(1 for p in pods if pod_ready(p))

    def preflight(self, ctx: ExerciseContext) -> None:
        ns, name = ctx.env.namespace, ctx.env.llmisvc_name
        llmisvc = require(ctx, LLMISVC, name, ns)
        scheduler = (((llmisvc.get("spec") or {}).get("router") or {}).get("scheduler"))
        if scheduler is None:
            raise PreconditionUnmet("the LLMInferenceService has no router.scheduler: there is no picker to remove")
        if scheduler.get("replicas") is not None:
            raise PreconditionUnmet(
                f"spec.router.scheduler.replicas is set ({scheduler['replicas']}); KServe enforces it, so a scale to 0 cannot be held")
        deployment = require(ctx, "deployment.apps", picker_deployment_name(name), ns)
        counts = deployment_counts(deployment)
        if not counts["spec"] or not counts["ready"]:
            raise PreconditionUnmet(f"the picker is not healthy before the fault: {counts}")
        service = picker_service(ctx)
        if ready_endpoints(ctx, service) < 1:
            raise PreconditionUnmet(f"picker Service {service} has no ready endpoint before the fault")
        ctx.state["service"] = service

    def capture_state(self, ctx: ExerciseContext) -> dict[str, Any]:
        ns, name = ctx.env.namespace, ctx.env.llmisvc_name
        picker = require(ctx, "deployment.apps", picker_deployment_name(name), ns)
        workload = ctx.kube.get("deployment.apps", workload_deployment_name(name), ns)
        ctx.state["original_replicas"] = deployment_counts(picker)["spec"]
        ctx.state["workload_ready"] = deployment_counts(workload)["ready"] if workload else None
        return {
            "picker_deployment": {"name": picker_deployment_name(name), "counts": deployment_counts(picker),
                                  "strategy": (picker.get("spec") or {}).get("strategy")},
            "picker_service": ctx.state["service"],
            "workload_deployment": {"name": workload_deployment_name(name), "counts": deployment_counts(workload)},
        }

    def _restored(self, ctx: ExerciseContext) -> Proof:
        picker = ctx.kube.get("deployment.apps", picker_deployment_name(ctx.env.llmisvc_name), ctx.env.namespace)
        counts = deployment_counts(picker)
        endpoints = ready_endpoints(ctx, ctx.state["service"])
        ok = counts["spec"] == ctx.state["original_replicas"] and (counts["ready"] or 0) >= 1 and endpoints >= 1
        return Proof(ok, f"picker {counts}, ready Service endpoints {endpoints}", {"counts": counts, "ready_endpoints": endpoints})

    def inject(self, ctx: ExerciseContext) -> None:
        name = picker_deployment_name(ctx.env.llmisvc_name)
        ctx.compensations.register(
            "picker-replicas",
            f"scale deployment/{name} back to {ctx.state['original_replicas']} replicas and wait for a ready Service endpoint",
            {"op": "scale", "resource": "deployment", "namespace": ctx.env.namespace, "name": name,
             "replicas": ctx.state["original_replicas"]},
            verify=lambda: self._restored(ctx),
            timeout_s=float(ctx.timing["restore_timeout_s"]),
        )
        ctx.kube.operate({"op": "scale", "resource": "deployment", "namespace": ctx.env.namespace, "name": name, "replicas": 0})

    def prove(self, ctx: ExerciseContext) -> Proof:
        picker = ctx.kube.get("deployment.apps", picker_deployment_name(ctx.env.llmisvc_name), ctx.env.namespace)
        counts = deployment_counts(picker)
        ready = self._picker_pods_ready(ctx)
        endpoints = ready_endpoints(ctx, ctx.state["service"])
        ok = counts["spec"] == 0 and ready == 0 and endpoints == 0
        return Proof(ok, f"spec replicas {counts['spec']}, ready picker pods {ready}, ready Service endpoints {endpoints}",
                     {"counts": counts, "ready_pods": ready, "ready_endpoints": endpoints})

    def observe(self, ctx: ExerciseContext) -> None:
        proof = self.prove(ctx)
        workload = ctx.kube.get("deployment.apps", workload_deployment_name(ctx.env.llmisvc_name), ctx.env.namespace)
        workload_ready = deployment_counts(workload)["ready"]
        ctx.observe("picker", {**proof.evidence, "fault_in_effect": proof.confirmed, "workload_ready": workload_ready})
        samples = ctx.state.setdefault("samples", [])
        samples.append(proof.confirmed)
        if ctx.state.get("workload_ready") is not None and workload_ready is not None and workload_ready < ctx.state["workload_ready"]:
            ctx.flag_compound_fault(f"workload ready replicas fell from {ctx.state['workload_ready']} to {workload_ready} during the picker fault")
        if not proof.confirmed:
            raise FaultNotHeld(proof.detail)

    def prove_cleared(self, ctx: ExerciseContext) -> Proof:
        return self._restored(ctx)

    def evaluate(self, ctx: ExerciseContext) -> list[AssertionResult]:
        params = ctx.tier_spec.get("parameters") or {}
        bound = float(params.get("rejection_bound_s", 5))
        minimum = int(params.get("min_during_fault_samples", 30))
        during = [r for r in ctx.state["populations"]["during_fault"] if r.finished]
        confirmed = ctx.marks["fault_confirmed"]
        out: list[AssertionResult] = []

        samples = ctx.state.get("samples", [])
        if not samples:
            out.append(ctx.assertion("A1", AssertionStatus.INCONCLUSIVE, "fault in effect in every sample", "no sample taken"))
        else:
            ok = all(samples)  # a fault that did not hold makes the run inconclusive, not a contract failure
            out.append(ctx.assertion("A1", AssertionStatus.PASS if ok else AssertionStatus.INCONCLUSIVE, "fault in effect in every sample",
                                     {"samples": len(samples), "in_effect": sum(samples)}, "observations.jsonl"))

        served = [r for r in during if r.success]
        out.append(ctx.assertion(
            "A2", AssertionStatus.PASS if not served else AssertionStatus.FAIL,
            {"served_during_fault": 0, "expected_behavior": "fail-closed (source-derived, E1)"},
            {"served_during_fault": len(served), "finished_during_fault": len(during),
             "served_seconds_after_confirmation": [round(min(r.submitted_s for r in served) - confirmed, 3),
                                                   round(max(r.submitted_s for r in served) - confirmed, 3)] if served else None,
             "note": "requests served while the fault was confirmed; compare their times with the picker's drain window "
                     "before reading them as fail-open" if served else None},
            "requests.jsonl"))

        failed = [r for r in during if not r.success]
        statuses: dict[str, int] = {}
        for r in failed:
            statuses[str(r.http_status)] = statuses.get(str(r.http_status), 0) + 1
        not_http = [r.terminal for r in failed if r.terminal != "http_error"]
        if not failed:
            out.append(ctx.assertion("A3", AssertionStatus.INCONCLUSIVE, "HTTP error responses", "no failed request to classify"))
        else:
            out.append(ctx.assertion("A3", AssertionStatus.PASS if not not_http else AssertionStatus.FAIL,
                                     "every rejection is an HTTP error response",
                                     {"http_statuses": statuses, "non_http_terminals": sorted(set(not_http)), "count": len(failed)},
                                     "requests.jsonl"))

        header_times = [r.headers_s - r.submitted_s for r in failed if r.headers_s is not None]
        if not header_times:
            out.append(ctx.assertion("A4", AssertionStatus.INCONCLUSIVE, {"max_time_to_headers_s": bound}, "no rejection with response headers"))
        else:
            worst = max(header_times)
            out.append(ctx.assertion("A4", AssertionStatus.PASS if worst <= bound else AssertionStatus.FAIL,
                                     {"max_time_to_headers_s": bound}, {"max_time_to_headers_s": round(worst, 3), "n": len(header_times)},
                                     "requests.jsonl"))

        out.append(ctx.assertion("A5", AssertionStatus.PASS if len(during) >= minimum else AssertionStatus.INCONCLUSIVE,
                                 {"min_finished_during_fault": minimum}, {"finished_during_fault": len(during)}, "populations.json"))
        return out


ADAPTER = PickerUnavailable
