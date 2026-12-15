"""Exercise picker-leader-loss: the Pod holding the picker's leader lease is lost.

Provenance
  Form: composed for DI-OPERATE-01 (M5). Replaces the commented HA variant
    of Part 11's exercises/picker-unavailable.sh.
  Source: operations/failure-contract.yaml#picker-leader-loss. Lease name
    epp-<namespace>-<pool>.llm-d.ai from llm-d-router v0.10.0
    pkg/epp/server/controller_manager.go (LeaderElectionID); leader-only
    readiness from pkg/epp/server/options.go; --ha-enable-leader-election
    added by KServe v0.21.0 scheduler.go when scheduler.replicas > 1.
  Validation: static-validated (offline lifecycle tests with a fake cluster).
    Not run on a cluster.

The holder identity is mapped to a live picker Pod at run time; if it does
not map (an identity format other than "<pod>_<suffix>" or "<pod>"), the
exercise errors instead of guessing which Pod leads.
"""

from __future__ import annotations

from typing import Any

from failure_runner.adapter import Adapter, ExerciseContext, label_selector, pod_ready
from failure_runner.model import AssertionResult, AssertionStatus, PreconditionUnmet, Proof, RunnerError
from failure_runner.workload import (
    LEASE,
    deployment_counts,
    lease_name,
    picker_deployment_name,
    picker_service,
    pod_gone_or_terminating,
    pool_name,
    ready_endpoints,
    require,
    scheduler_labels,
)


class PickerLeaderLoss(Adapter):
    exercise_id = "picker-leader-loss"
    rto_reference = "injection_started"

    def _pods(self, ctx: ExerciseContext) -> list[dict[str, Any]]:
        return ctx.kube.list("pod", ctx.env.namespace, label_selector(scheduler_labels(ctx.env.llmisvc_name)))

    def _holder(self, ctx: ExerciseContext) -> tuple[str | None, dict[str, Any] | None]:
        lease = ctx.kube.get(LEASE, ctx.state["lease"], ctx.env.namespace)
        if lease is None:
            return None, None
        identity = (lease.get("spec") or {}).get("holderIdentity")
        if not identity:
            return None, None
        pods = {p["metadata"]["name"]: p for p in self._pods(ctx)}
        for candidate in (identity, identity.split("_", 1)[0]):
            if candidate in pods:
                return candidate, pods[candidate]
        return identity, None

    def preflight(self, ctx: ExerciseContext) -> None:
        ns, name = ctx.env.namespace, ctx.env.llmisvc_name
        deployment = require(ctx, "deployment.apps", picker_deployment_name(name), ns)
        counts = deployment_counts(deployment)
        if (counts["spec"] or 0) < 2:
            raise PreconditionUnmet(f"picker has {counts['spec']} replicas; leader loss needs scheduler.replicas >= 2")
        containers = ((((deployment.get("spec") or {}).get("template") or {}).get("spec") or {}).get("containers")) or []
        args = [a for c in containers for a in (c.get("args") or []) + (c.get("command") or [])]
        if not any(a.lstrip("-") == "ha-enable-leader-election" for a in args):
            raise PreconditionUnmet("the picker does not run with --ha-enable-leader-election")
        params = ctx.tier_spec.get("parameters") or {}
        if float(ctx.timing["fault_window_s"]) < float(params.get("ha_target_s", 30)):
            raise RunnerError("contract error: the fault window is shorter than the HA target it must observe")
        ctx.state["service"] = picker_service(ctx)
        ctx.state["lease"] = lease_name(ns, pool_name(name))
        holder, pod = self._holder(ctx)
        if holder is None:
            raise PreconditionUnmet(f"lease {ctx.state['lease']} not found or has no holder")
        if pod is None:
            raise RunnerError(f"lease holder {holder!r} does not map to a picker Pod")

    def capture_state(self, ctx: ExerciseContext) -> dict[str, Any]:
        deployment = require(ctx, "deployment.apps", picker_deployment_name(ctx.env.llmisvc_name), ctx.env.namespace)
        ctx.state["original_replicas"] = deployment_counts(deployment)["spec"]
        lease = ctx.kube.get(LEASE, ctx.state["lease"], ctx.env.namespace) or {}
        return {"picker_counts": deployment_counts(deployment), "lease": ctx.state["lease"],
                "lease_spec": {k: v for k, v in (lease.get("spec") or {}).items() if k in ("holderIdentity", "leaseDurationSeconds", "leaseTransitions")},
                "pods": [p["metadata"]["name"] for p in self._pods(ctx)]}

    def _healthy(self, ctx: ExerciseContext) -> Proof:
        deployment = ctx.kube.get("deployment.apps", picker_deployment_name(ctx.env.llmisvc_name), ctx.env.namespace)
        counts = deployment_counts(deployment)
        pods = [p for p in self._pods(ctx) if not (p.get("metadata") or {}).get("deletionTimestamp")]
        holder, pod = self._holder(ctx)
        endpoints = ready_endpoints(ctx, ctx.state["service"])
        ok = (counts["spec"] == ctx.state["original_replicas"] and len(pods) == ctx.state["original_replicas"]
              and pod is not None and pod_ready(pod) and endpoints >= 1)
        return Proof(ok, f"picker {counts}, pods {len(pods)}, holder {holder}, ready endpoints {endpoints}",
                     {"counts": counts, "pods": len(pods), "holder": holder, "ready_endpoints": endpoints})

    def inject(self, ctx: ExerciseContext) -> None:
        holder, pod = self._holder(ctx)
        if pod is None:
            raise RunnerError(f"lease holder {holder!r} does not map to a picker Pod at injection")
        ctx.state["victim"] = holder
        ctx.state["victim_uid"] = pod["metadata"]["uid"]
        ctx.compensations.register(
            "picker-ha-restored",
            "verify-only: the Deployment replaces the deleted leader; wait for all replicas and a Ready lease holder",
            None, verify=lambda: self._healthy(ctx), timeout_s=float(ctx.timing["restore_timeout_s"]),
        )
        ctx.kube.operate({"op": "delete", "resource": "pod", "namespace": ctx.env.namespace, "name": holder})

    def prove(self, ctx: ExerciseContext) -> Proof:
        return pod_gone_or_terminating(ctx, ctx.state["victim"], ctx.state["victim_uid"])

    def observe(self, ctx: ExerciseContext) -> None:
        holder, pod = self._holder(ctx)
        ready = pod is not None and pod_ready(pod) and holder != ctx.state["victim"]
        ctx.observe("lease", {"holder": holder, "holder_pod_ready": bool(pod and pod_ready(pod)), "new_leader_ready": ready})
        if ready and "new_leader_ready_s" not in ctx.state:
            ctx.state["new_leader_ready_s"] = ctx.clock.monotonic()
            ctx.state["new_holder"] = holder

    def prove_cleared(self, ctx: ExerciseContext) -> Proof:
        return self._healthy(ctx)

    def evaluate(self, ctx: ExerciseContext) -> list[AssertionResult]:
        params = ctx.tier_spec.get("parameters") or {}
        target = float(params.get("ha_target_s", 30))
        allowance = float(params.get("convergence_allowance_s", 5))
        resolution = float(ctx.timing["poll_interval_s"])
        ready_at = ctx.state.get("new_leader_ready_s")
        out: list[AssertionResult] = []
        new = ctx.state.get("new_holder")
        out.append(ctx.assertion("A1", AssertionStatus.PASS if new and new != ctx.state["victim"] else AssertionStatus.FAIL,
                                 "a different live picker Pod holds the lease", {"old": ctx.state["victim"], "new": new}, "observations.jsonl"))
        if ready_at is None:
            out.append(ctx.assertion("A2", AssertionStatus.FAIL, {"ha_target_s": target, "basis": "declared target, not an upstream bound"},
                                     f"no Ready new leader within the {ctx.timing['fault_window_s']}s window"))
            out.append(ctx.assertion("A3", AssertionStatus.INCONCLUSIVE, "no failures after the new leader converged", "no new leader observed"))
            return out
        interval = ready_at - ctx.marks["injection_started"]
        out.append(ctx.assertion("A2", AssertionStatus.PASS if interval <= target else AssertionStatus.FAIL,
                                 {"ha_target_s": target, "basis": "declared target, not an upstream bound"},
                                 {"switchover_s": round(interval, 3), "sampling_resolution_s": resolution}, "observations.jsonl"))
        cutoff = ready_at + allowance
        later = [r for r in ctx.requests() if r.submitted_s >= cutoff and r.finished]
        failed = [r.request_id for r in later if not r.success]
        if not later:
            out.append(ctx.assertion("A3", AssertionStatus.INCONCLUSIVE, "no failures after convergence", "no request after convergence"))
        else:
            out.append(ctx.assertion("A3", AssertionStatus.PASS if not failed else AssertionStatus.FAIL,
                                     {"failures_after_convergence": 0, "convergence_allowance_s": allowance},
                                     {"failures_after_convergence": len(failed), "requests_after_convergence": len(later)}, "requests.jsonl"))
        return out


ADAPTER = PickerLeaderLoss
