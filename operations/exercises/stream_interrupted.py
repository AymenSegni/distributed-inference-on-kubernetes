"""Exercise stream-interrupted: a serving Pod is killed while it carries streams.

Provenance
  Form: composed for DI-OPERATE-01 (M5). Replaces Part 11's stream_outcomes.py
    and its "Interrupted streams" steps.
  Source: operations/failure-contract.yaml#stream-interrupted. Stream framing
    from vLLM v0.35.0 (failure_runner/sse.py); x-inference-pod from
    llm-d-inference-sim v1.1.0 docs/configuration.md (needs POD_NAME).
  Validation: static-validated (offline lifecycle tests with a fake cluster).
    Not run on a cluster.

Part 11 killed "one decode pod" and asserted that non-complete streams were
no more than the streams in flight on it, which passes vacuously when the
victim carried nothing. Here the victim is chosen from the streams actually
in flight, by their x-inference-pod header, and the requests in flight on it
at the kill are recorded by ID before the mutation.
"""

from __future__ import annotations

from typing import Any

from failure_runner.adapter import Adapter, ExerciseContext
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


class StreamInterrupted(Adapter):
    exercise_id = "stream-interrupted"
    rto_reference = "injection_started"

    def preflight(self, ctx: ExerciseContext) -> None:
        workload_preflight(ctx)

    def baseline_metrics(self, ctx: ExerciseContext) -> list[str]:
        return long_stream_baseline(ctx)

    def capture_state(self, ctx: ExerciseContext) -> dict[str, Any]:
        deployment = require(ctx, "deployment.apps", ctx.state["workload"], ctx.env.namespace)
        return {"workload": ctx.state["workload"], "counts": deployment_counts(deployment),
                "pods": [p["metadata"]["name"] for p in deployment_pods(ctx, deployment)]}

    def inject(self, ctx: ExerciseContext) -> None:
        params = ctx.tier_spec.get("parameters") or {}
        victim, uid, ids = choose_victim(ctx)
        ctx.state.update(victim=victim, victim_uid=uid, victim_inflight=ids)
        ctx.observe("victim", {"pod": victim, "in_flight": len(ids), "request_ids": ids})
        ctx.compensations.register(
            "workload-replicas", f"verify-only: deployment/{ctx.state['workload']} replaces the killed pod",
            None, verify=lambda: deployment_restored(ctx, ctx.state["workload"], ctx.state["original_replicas"], ctx.state["original_replicas"]),
            timeout_s=float(ctx.timing["restore_timeout_s"]),
        )
        ctx.kube.operate({"op": "delete", "resource": "pod", "namespace": ctx.env.namespace, "name": victim,
                          "grace_period_s": int(params.get("grace_period_s", 1))})

    def prove(self, ctx: ExerciseContext) -> Proof:
        return pod_gone_or_terminating(ctx, ctx.state["victim"], ctx.state["victim_uid"])

    def observe(self, ctx: ExerciseContext) -> None:
        proof = pod_gone_or_terminating(ctx, ctx.state["victim"], ctx.state["victim_uid"])
        ctx.observe("victim_state", proof.evidence)

    def prove_cleared(self, ctx: ExerciseContext) -> Proof:
        return deployment_restored(ctx, ctx.state["workload"], ctx.state["original_replicas"], ctx.state["original_replicas"])

    def evaluate(self, ctx: ExerciseContext) -> list[AssertionResult]:
        params = ctx.tier_spec.get("parameters") or {}
        allowance = float(params.get("convergence_allowance_s", 10))
        records = ctx.requests()
        by_id = {r.request_id: r for r in records}
        victim_ids = ctx.state.get("victim_inflight", [])
        kill = ctx.marks["injection_started"]
        out: list[AssertionResult] = []

        out.append(ctx.assertion("A1", AssertionStatus.PASS if victim_ids else AssertionStatus.INCONCLUSIVE,
                                 {"min_streams_on_victim": 1}, {"victim": ctx.state.get("victim"), "streams_on_victim": len(victim_ids)},
                                 "observations.jsonl"))

        bad = []
        for r in records:
            if r.success:
                o = r.outcome
                if o.get("done_markers") != 1 or len(o.get("finish_reasons") or {}) != ctx.profile.expected_choices or not o.get("content_chars"):
                    bad.append(r.request_id)
        out.append(ctx.assertion("A2", AssertionStatus.PASS if not bad else AssertionStatus.FAIL,
                                 "success only with one [DONE], every finish_reason and non-empty output",
                                 {"inconsistent_successes": bad[:20], "count": len(bad)}, "requests.jsonl"))

        victims = [by_id[i] for i in victim_ids if i in by_id]
        censored = [r.request_id for r in victims if not r.finished]
        classes: dict[str, int] = {}
        for r in victims:
            classes[r.terminal or "censored"] = classes.get(r.terminal or "censored", 0) + 1
        # streams on other pods that were in flight at the kill: the fault must not touch them
        others = [r for r in records if r.submitted_s < kill and r.finished and r.finished_s >= kill
                  and r.served_by and r.served_by != ctx.state.get("victim")]
        others_failed = [r.request_id for r in others if not r.success]
        if censored:
            status = AssertionStatus.INCONCLUSIVE
        else:
            status = AssertionStatus.PASS if not others_failed else AssertionStatus.FAIL
        out.append(ctx.assertion("A3", status, {"victim_streams_classified": True, "other_pod_failures": 0},
                                 {"victim_terminal_classes": classes, "victim_censored": censored,
                                  "other_pod_streams": len(others), "other_pod_failures": others_failed[:20]}, "requests.jsonl"))

        confirmed = ctx.marks.get("fault_confirmed", kill)
        later = [r for r in records if r.submitted_s >= confirmed + allowance and r.finished]
        later_failed = [r.request_id for r in later if not r.success]
        if not later:
            out.append(ctx.assertion("A4", AssertionStatus.INCONCLUSIVE, {"failures_after_convergence": 0}, "no request after convergence"))
        else:
            out.append(ctx.assertion("A4", AssertionStatus.PASS if not later_failed else AssertionStatus.FAIL,
                                     {"failures_after_convergence": 0, "convergence_allowance_s": allowance},
                                     {"failures_after_convergence": len(later_failed), "requests": len(later)}, "requests.jsonl"))
        return out


ADAPTER = StreamInterrupted
