"""Exercise pod-drain: a serving Pod is deleted with its grace period under load.

Provenance
  Form: composed for DI-OPERATE-01 (M5). Replaces Part 11's "Draining" steps
    (pod deletion half; the rollout half is rolling-drain).
  Source: operations/failure-contract.yaml#pod-drain. Preset drain chain
    (preStop sleep 15 s, terminationGracePeriodSeconds 60) from KServe v0.21.0
    config/llmisvcconfig/config-llm-template.yaml, re-read 2026-12-14; the
    effective grace period is read from the victim Pod at run time.
  Validation: static-validated (offline lifecycle tests with a fake cluster).
    Not run on a cluster.

The lifecycle is captured from actual times: deletion (deletionTimestamp seen),
readiness lost, last request assigned to the victim, last completion on the
victim, and the Pod gone. The simulator does not implement vLLM's
--shutdown-timeout drain; this exercise observes what the CPU stack does and
claims nothing about vLLM.
"""

from __future__ import annotations

from typing import Any

from failure_runner.adapter import Adapter, ExerciseContext, pod_ready
from failure_runner.model import AssertionResult, AssertionStatus, Proof
from failure_runner.workload import (
    choose_victim,
    deployment_counts,
    deployment_pods,
    deployment_restored,
    long_stream_baseline,
    pod_gone_or_terminating,
    require,
    workload_preflight,
)


class PodDrain(Adapter):
    exercise_id = "pod-drain"
    rto_reference = "injection_started"

    def preflight(self, ctx: ExerciseContext) -> None:
        workload_preflight(ctx)

    def baseline_metrics(self, ctx: ExerciseContext) -> list[str]:
        return long_stream_baseline(ctx)

    def capture_state(self, ctx: ExerciseContext) -> dict[str, Any]:
        deployment = require(ctx, "deployment.apps", ctx.state["workload"], ctx.env.namespace)
        pods = deployment_pods(ctx, deployment)
        return {"workload": ctx.state["workload"], "counts": deployment_counts(deployment),
                "pods": [{"name": p["metadata"]["name"], "grace_s": (p.get("spec") or {}).get("terminationGracePeriodSeconds")} for p in pods]}

    def inject(self, ctx: ExerciseContext) -> None:
        victim, uid, ids = choose_victim(ctx)
        pod = require(ctx, "pod", victim, ctx.env.namespace)
        grace = (pod.get("spec") or {}).get("terminationGracePeriodSeconds")
        ctx.state.update(victim=victim, victim_uid=uid, victim_inflight=ids,
                         grace_s=float(grace) if grace is not None else 30.0, grace_source="pod spec" if grace is not None else "Kubernetes default 30 s",
                         lifecycle={})
        ctx.observe("victim", {"pod": victim, "in_flight": len(ids), "request_ids": ids, "grace_s": ctx.state["grace_s"]})
        ctx.compensations.register(
            "workload-replicas", f"verify-only: deployment/{ctx.state['workload']} replaces the drained pod",
            None, verify=lambda: deployment_restored(ctx, ctx.state["workload"], ctx.state["original_replicas"], ctx.state["original_replicas"]),
            timeout_s=float(ctx.timing["restore_timeout_s"]),
        )
        ctx.kube.operate({"op": "delete", "resource": "pod", "namespace": ctx.env.namespace, "name": victim})

    def prove(self, ctx: ExerciseContext) -> Proof:
        return pod_gone_or_terminating(ctx, ctx.state["victim"], ctx.state["victim_uid"])

    def observe(self, ctx: ExerciseContext) -> None:
        now = ctx.clock.monotonic()
        life = ctx.state["lifecycle"]
        pod = ctx.kube.get("pod", ctx.state["victim"], ctx.env.namespace)
        if pod is None or (pod.get("metadata") or {}).get("uid") != ctx.state["victim_uid"]:
            life.setdefault("gone_s", now)
            ctx.observe("victim_state", {"state": "gone"})
            return
        if (pod.get("metadata") or {}).get("deletionTimestamp"):
            life.setdefault("terminating_seen_s", now)
        if not pod_ready(pod):
            life.setdefault("not_ready_s", now)
        ctx.observe("victim_state", {"state": "terminating" if (pod.get("metadata") or {}).get("deletionTimestamp") else "running",
                                     "ready": pod_ready(pod), "phase": (pod.get("status") or {}).get("phase")})

    def prove_cleared(self, ctx: ExerciseContext) -> Proof:
        return deployment_restored(ctx, ctx.state["workload"], ctx.state["original_replicas"], ctx.state["original_replicas"])

    def evaluate(self, ctx: ExerciseContext) -> list[AssertionResult]:
        params = ctx.tier_spec.get("parameters") or {}
        allowance = float(params.get("convergence_allowance_s", 20))
        victim = ctx.state.get("victim")
        deletion = ctx.marks["injection_started"]
        grace_deadline = deletion + ctx.state["grace_s"]
        records = ctx.requests()
        on_victim = [r for r in records if r.served_by == victim]
        out: list[AssertionResult] = []

        life = dict(ctx.state.get("lifecycle", {}))
        life["last_assignment_s"] = max((r.submitted_s for r in on_victim), default=None)
        life["last_completion_s"] = max((r.finished_s for r in on_victim if r.finished_s is not None), default=None)
        relative = {k: (round(v - deletion, 3) if v is not None else None) for k, v in life.items()}

        ids = ctx.state.get("victim_inflight", [])
        out.append(ctx.assertion("A1", AssertionStatus.PASS if ids else AssertionStatus.INCONCLUSIVE,
                                 {"min_streams_on_victim": 1}, {"victim": victim, "streams_on_victim": len(ids)}, "observations.jsonl"))

        early_failures = [r.request_id for r in on_victim if r.finished and not r.success and r.finished_s < grace_deadline]
        outlived = [r.request_id for r in on_victim if r.finished and not r.success and r.finished_s >= grace_deadline]
        censored = [r.request_id for r in on_victim if not r.finished]
        status = AssertionStatus.FAIL if early_failures else (AssertionStatus.INCONCLUSIVE if censored else AssertionStatus.PASS)
        out.append(ctx.assertion("A2", status, {"victim_failures_before_grace_deadline": 0, "grace_s": ctx.state["grace_s"],
                                                "grace_source": ctx.state["grace_source"]},
                                 {"victim_failures_before_grace_deadline": early_failures[:20], "failures_after_deadline": outlived[:20],
                                  "censored": censored[:20], "lifecycle_s_after_deletion": relative}, "requests.jsonl"))

        late_assigned = [r.request_id for r in on_victim if r.submitted_s > deletion + allowance]
        out.append(ctx.assertion("A3", AssertionStatus.PASS if not late_assigned else AssertionStatus.FAIL,
                                 {"assignments_after_convergence": 0, "convergence_allowance_s": allowance},
                                 {"assignments_after_convergence": late_assigned[:20], "count": len(late_assigned)}, "requests.jsonl"))

        others = [r for r in records if r.finished and r.served_by and r.served_by != victim and r.submitted_s >= deletion]
        later = [r for r in records if r.finished and r.submitted_s > deletion + allowance]
        failed = sorted({r.request_id for r in others + later if not r.success})
        if not later:
            out.append(ctx.assertion("A4", AssertionStatus.INCONCLUSIVE, {"failures": 0}, "no request after convergence"))
        else:
            out.append(ctx.assertion("A4", AssertionStatus.PASS if not failed else AssertionStatus.FAIL,
                                     {"failures_on_other_pods_or_after_convergence": 0},
                                     {"failures": failed[:20], "count": len(failed), "other_pod_requests": len(others), "later_requests": len(later)},
                                     "requests.jsonl"))
        ctx.observe("drain_lifecycle", {"seconds_after_deletion": relative})
        return out


ADAPTER = PodDrain
