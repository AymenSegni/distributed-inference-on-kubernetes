"""Exercise prometheus-unavailable: Prometheus is scaled to 0 replicas.

Provenance
  Form: composed for DI-OPERATE-01 (M5). Replaces Part 11's
    exercises/prometheus-down.sh.
  Source: operations/failure-contract.yaml#prometheus-unavailable. KEDA's
    condition type "Fallback" from kedacore/keda v2.20.2
    apis/keda/v1alpha1/condition_types.go; ScaledObject names from KServe
    v0.21.0 pkg/controller/v1alpha2/llmisvc/scaling.go. The injection follows
    KServe v0.21.0 test/e2e/llmisvc/test_llm_autoscaling_fallback.py, which
    scales the Prometheus resource to 0.
  Validation: static-validated (offline lifecycle tests with a fake cluster).
    Not run on a cluster.

Observation goes through the Kubernetes API, which does not depend on
Prometheus. The proof uses the Prometheus API itself through the runner's
typed client: a transport or HTTP error is the expected outcome while the
fault holds, and nothing is ever read as zero.

Prometheus Pods are found with the label operator.prometheus.io/name=<CR
name>, which prometheus-operator sets on the Pods it manages. That label is
an assumption checked at preflight: if no Pod carries it, the exercise is
NOT_RUN rather than guessing.
"""

from __future__ import annotations

from typing import Any

from failure_runner.adapter import Adapter, ExerciseContext, condition, pod_ready
from failure_runner.analysis import in_bound
from failure_runner.model import AssertionResult, AssertionStatus, PreconditionUnmet, Proof, RunnerError
from failure_runner.prometheus import ERROR_STATUSES
from failure_runner.workload import deployment_counts

SCALEDOBJECT = "scaledobject.keda.sh"
PROMETHEUS = "prometheus.monitoring.coreos.com"


class PrometheusUnavailable(Adapter):
    exercise_id = "prometheus-unavailable"
    needs_prometheus = True
    rto_reference = "restore_started"

    def _prom_pods(self, ctx: ExerciseContext) -> list[dict[str, Any]]:
        return ctx.kube.list("pod", ctx.state["prom_ns"], f"operator.prometheus.io/name={ctx.state['prom_name']}")

    def preflight(self, ctx: ExerciseContext) -> None:
        ns, name = ctx.env.namespace, ctx.env.llmisvc_name
        try:
            objects = ctx.kube.list(SCALEDOBJECT, ns)
        except RunnerError as exc:
            raise PreconditionUnmet(f"KEDA ScaledObjects cannot be listed (KEDA not installed?): {exc}") from exc
        wanted = {f"{name}-kserve-keda", f"{name}-kserve-prefill-keda"}
        scaled = [o for o in objects if o["metadata"]["name"] in wanted]
        if not scaled:
            raise PreconditionUnmet(f"no ScaledObject named {sorted(wanted)}: the service does not autoscale with KEDA")
        try:
            crs = ctx.kube.list(PROMETHEUS, None)
        except RunnerError as exc:
            raise PreconditionUnmet(f"no Prometheus custom resources (prometheus-operator not installed?): {exc}") from exc
        if len(crs) != 1:
            raise PreconditionUnmet(f"expected exactly one Prometheus custom resource, found {len(crs)}")
        cr = crs[0]
        ctx.state["prom_name"] = cr["metadata"]["name"]
        ctx.state["prom_ns"] = cr["metadata"]["namespace"]
        replicas = (cr.get("spec") or {}).get("replicas")
        ctx.state["prom_replicas"] = 1 if replicas is None else int(replicas)
        if ctx.state["prom_replicas"] < 1:
            raise PreconditionUnmet("Prometheus already has 0 replicas")
        if not any(pod_ready(p) for p in self._prom_pods(ctx)):
            raise PreconditionUnmet("no Ready Pod carries operator.prometheus.io/name for the Prometheus resource")
        ctx.state["scaled"] = [o["metadata"]["name"] for o in scaled]

    def baseline_metrics(self, ctx: ExerciseContext) -> list[str]:
        reading = ctx.prom.ready()
        ctx.observe("prometheus_probe", reading.evidence())
        return [] if reading.ok else [f"Prometheus does not answer before the fault: {reading.status.value}"]

    def capture_state(self, ctx: ExerciseContext) -> dict[str, Any]:
        state: dict[str, Any] = {"prometheus": {"name": ctx.state["prom_name"], "namespace": ctx.state["prom_ns"], "replicas": ctx.state["prom_replicas"]},
                                 "scaledobjects": {}}
        targets: dict[str, int] = {}
        for so_name in ctx.state["scaled"]:
            so = ctx.kube.get(SCALEDOBJECT, so_name, ctx.env.namespace) or {}
            spec = so.get("spec") or {}
            target = ((spec.get("scaleTargetRef") or {}).get("name"))
            deployment = ctx.kube.get("deployment.apps", target, ctx.env.namespace) if target else None
            counts = deployment_counts(deployment)
            targets[so_name] = counts["spec"] or 0
            state["scaledobjects"][so_name] = {
                "fallback": spec.get("fallback"), "pollingInterval": spec.get("pollingInterval"),
                "target": target, "target_counts": counts,
                "triggers": [{"type": t.get("type"), "ignoreNullValues": (t.get("metadata") or {}).get("ignoreNullValues")} for t in spec.get("triggers") or []],
                "fallback_condition": condition(so, "Fallback"),
            }
        ctx.state["so_state"] = state["scaledobjects"]
        ctx.state["pre_fault_replicas"] = targets
        ctx.state["min_seen"] = {k: v for k, v in targets.items()}
        ctx.state["fallback_true_at"] = {}
        ctx.state["fallback_false_after_restore"] = {}
        return state

    def _restored(self, ctx: ExerciseContext) -> Proof:
        ready = sum(1 for p in self._prom_pods(ctx) if pod_ready(p))
        reading = ctx.prom.ready()
        ok = ready >= ctx.state["prom_replicas"] and reading.ok
        return Proof(ok, f"Prometheus ready pods {ready}/{ctx.state['prom_replicas']}, API {reading.status.value}",
                     {"ready_pods": ready, "api": reading.evidence()})

    def inject(self, ctx: ExerciseContext) -> None:
        op = {"op": "scale", "resource": "prometheus", "namespace": ctx.state["prom_ns"], "name": ctx.state["prom_name"]}
        ctx.compensations.register(
            "prometheus-replicas", f"restore prometheus/{ctx.state['prom_name']} to {ctx.state['prom_replicas']} replicas; wait for Ready pods and an answering API",
            {**op, "replicas": ctx.state["prom_replicas"]}, verify=lambda: self._restored(ctx),
            timeout_s=float(ctx.timing["restore_timeout_s"]),
        )
        ctx.kube.operate({**op, "replicas": 0})

    def prove(self, ctx: ExerciseContext) -> Proof:
        pods = self._prom_pods(ctx)
        reading = ctx.prom.ready()
        ok = not pods and reading.status in ERROR_STATUSES
        return Proof(ok, f"{len(pods)} Prometheus pods; API {reading.status.value}", {"pods": len(pods), "api": reading.evidence()})

    def _sample(self, ctx: ExerciseContext, phase: str) -> None:
        now = ctx.clock.monotonic()
        for so_name, info in ctx.state["so_state"].items():
            so = ctx.kube.get(SCALEDOBJECT, so_name, ctx.env.namespace)
            fallback = condition(so, "Fallback")
            deployment = ctx.kube.get("deployment.apps", info["target"], ctx.env.namespace) if info["target"] else None
            counts = deployment_counts(deployment)
            ctx.observe("autoscaling", {"phase": phase, "scaledobject": so_name, "fallback": fallback, "target_counts": counts})
            if phase == "fault":
                if fallback == "True":
                    ctx.state["fallback_true_at"].setdefault(so_name, now)
                for key in ("spec", "ready"):
                    value = counts[key]
                    if value is not None:
                        ctx.state["min_seen"][so_name] = min(ctx.state["min_seen"][so_name], value)
            elif fallback == "False":
                ctx.state["fallback_false_after_restore"].setdefault(so_name, now)

    def observe(self, ctx: ExerciseContext) -> None:
        self._sample(ctx, "fault")

    def observe_recovery(self, ctx: ExerciseContext) -> None:
        self._sample(ctx, "recovery")

    def prove_cleared(self, ctx: ExerciseContext) -> Proof:
        return self._restored(ctx)

    def evaluate(self, ctx: ExerciseContext) -> list[AssertionResult]:
        out: list[AssertionResult] = []
        so_state = ctx.state["so_state"]
        missing = [n for n, i in so_state.items() if not (i["fallback"] or {}).get("failureThreshold") or (i["fallback"] or {}).get("replicas") is None]
        out.append(ctx.assertion("A1", AssertionStatus.PASS if not missing else AssertionStatus.FAIL,
                                 "fallback.failureThreshold and fallback.replicas on every ScaledObject",
                                 {"without_fallback": missing, "fallback": {n: i["fallback"] for n, i in so_state.items()}}, "original-state.json"))

        window = float(ctx.timing["fault_window_s"])
        onset: dict[str, Any] = {}
        status = AssertionStatus.PASS
        for name, info in so_state.items():
            fb = info["fallback"] or {}
            polling = info["pollingInterval"]
            allowance = (fb.get("failureThreshold") or 0) * polling if polling else None
            seen = ctx.state["fallback_true_at"].get(name)
            onset[name] = {"onset_s": round(seen - ctx.marks["fault_confirmed"], 3) if seen is not None else None,
                           "configured_allowance_s": allowance, "allowance_is_a_deadline": False}
            if seen is None:
                if allowance is None or allowance + 2 * (polling or 30) > window:
                    status = AssertionStatus.INCONCLUSIVE if status is AssertionStatus.PASS else status
                    onset[name]["note"] = "window too short for the configured allowance"
                else:
                    status = AssertionStatus.FAIL
        out.append(ctx.assertion("A2", status, "Fallback=True on every ScaledObject during the fault window", onset, "observations.jsonl"))

        drops = {n: {"pre_fault": ctx.state["pre_fault_replicas"][n], "minimum_seen": ctx.state["min_seen"][n]}
                 for n in so_state if ctx.state["min_seen"][n] < ctx.state["pre_fault_replicas"][n]}
        out.append(ctx.assertion("A3", AssertionStatus.PASS if not drops else AssertionStatus.FAIL,
                                 "replicas never below the pre-fault count", {"drops": drops, "pre_fault": ctx.state["pre_fault_replicas"],
                                                                              "minimum_seen": ctx.state["min_seen"]}, "observations.jsonl"))

        cleared = ctx.state["fallback_false_after_restore"]
        not_cleared = [n for n in so_state if n not in cleared]
        out.append(ctx.assertion("A4", AssertionStatus.PASS if not not_cleared else AssertionStatus.FAIL,
                                 "Fallback=False on every ScaledObject after restoration",
                                 {"not_cleared": not_cleared, "cleared_at_s_after_fault_cleared": {
                                     n: round(t - ctx.marks.get("fault_cleared", t), 3) for n, t in cleared.items()}}, "observations.jsonl"))

        during = [r for r in ctx.state["populations"]["during_fault"] if r.finished]
        baseline = ctx.state["baseline"]
        minimum = baseline.criteria["min_success_ratio"]
        if len(during) < 10:
            out.append(ctx.assertion("A5", AssertionStatus.INCONCLUSIVE, {"min_in_bound_ratio": minimum}, {"finished": len(during)}))
        else:
            ratio = sum(1 for r in during if in_bound(r, ctx.profile)) / len(during)
            out.append(ctx.assertion("A5", AssertionStatus.PASS if ratio >= minimum else AssertionStatus.FAIL,
                                     {"min_in_bound_ratio": minimum}, {"in_bound_ratio": round(ratio, 4), "finished": len(during)}, "requests.jsonl"))
        return out


ADAPTER = PrometheusUnavailable
