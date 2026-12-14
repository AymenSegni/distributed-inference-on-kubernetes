"""Read-only helpers for the KServe-managed objects the adapters touch.

Names follow KServe v0.21.0 (re-read 2026-12-14):

- workload Deployment   <name>-kserve                  (workload_single_node.go, as cited in Part 11)
- picker Deployment     <name>-kserve-router-scheduler (scheduler.go, schedulerDeploymentName)
- InferencePool         <name>-inference-pool          (scheduler.go)
- picker Service        spec.endpointPickerRef.name of the pool; the preset
                        renders it as <name>-epp-service (config-llm-scheduler.yaml)
- picker Pod labels     app.kubernetes.io/component=llminferenceservice-router-scheduler,
                        app.kubernetes.io/name=<name>, app.kubernetes.io/part-of=llminferenceservice
                        (scheduler.go SchedulerLabels)
- ScaledObjects         <name>-kserve-keda, <name>-kserve-prefill-keda (scaling.go)
- picker leader lease   epp-<pool namespace>-<pool name>.llm-d.ai
                        (llm-d-router v0.10.0 pkg/epp/server/controller_manager.go)

KServe derives child names with kmeta.ChildName, which shortens names longer
than 63 characters; every adapter reads the objects back and fails with a
clear error if a derived name does not exist, instead of guessing.
"""

from __future__ import annotations

from typing import Any

from .adapter import ExerciseContext, label_selector, pod_ready
from .model import Inconclusive, PreconditionUnmet, Proof, RunnerError

LLMISVC = "llminferenceservice.serving.kserve.io"
INFERENCEPOOL = "inferencepool.inference.networking.k8s.io"
ENDPOINTSLICE = "endpointslice.discovery.k8s.io"
LEASE = "lease.coordination.k8s.io"


def scheduler_labels(name: str) -> dict[str, str]:
    return {
        "app.kubernetes.io/component": "llminferenceservice-router-scheduler",
        "app.kubernetes.io/name": name,
        "app.kubernetes.io/part-of": "llminferenceservice",
    }


def picker_deployment_name(name: str) -> str:
    return f"{name}-kserve-router-scheduler"


def workload_deployment_name(name: str) -> str:
    return f"{name}-kserve"


def pool_name(name: str) -> str:
    return f"{name}-inference-pool"


def lease_name(namespace: str, pool: str) -> str:
    return f"epp-{namespace}-{pool}.llm-d.ai"


def require(ctx: ExerciseContext, resource: str, name: str, namespace: str | None) -> dict[str, Any]:
    obj = ctx.kube.get(resource, name, namespace)
    if obj is None:
        raise RunnerError(f"{resource} {namespace}/{name} not found")
    return obj


def deployment_counts(deployment: dict[str, Any] | None) -> dict[str, int | None]:
    if deployment is None:
        return {"spec": None, "ready": None, "available": None, "updated": None}
    status = deployment.get("status") or {}
    return {
        "spec": (deployment.get("spec") or {}).get("replicas"),
        "ready": status.get("readyReplicas", 0),
        "available": status.get("availableReplicas", 0),
        "updated": status.get("updatedReplicas", 0),
    }


def deployment_pods(ctx: ExerciseContext, deployment: dict[str, Any]) -> list[dict[str, Any]]:
    labels = ((deployment.get("spec") or {}).get("selector") or {}).get("matchLabels") or {}
    if not labels:
        raise RunnerError(f"deployment {deployment['metadata']['name']} has no matchLabels selector")
    return ctx.kube.list("pod", ctx.env.namespace, label_selector(labels))


def ready_endpoints(ctx: ExerciseContext, service: str) -> int:
    slices = ctx.kube.list(ENDPOINTSLICE, ctx.env.namespace, f"kubernetes.io/service-name={service}")
    count = 0
    for item in slices:
        for endpoint in item.get("endpoints") or []:
            if ((endpoint.get("conditions") or {}).get("ready")) is True:
                count += len(endpoint.get("addresses") or [])
    return count


def picker_service(ctx: ExerciseContext) -> str:
    """The picker Service named by the InferencePool; refuses a different PICKER_SERVICE."""
    pool = require(ctx, INFERENCEPOOL, pool_name(ctx.env.llmisvc_name), ctx.env.namespace)
    ref = ((pool.get("spec") or {}).get("endpointPickerRef") or {})
    name = ref.get("name")
    if not name:
        raise RunnerError("the InferencePool has no spec.endpointPickerRef.name")
    if ctx.env.picker_service and ctx.env.picker_service != name:
        raise RunnerError(f"PICKER_SERVICE={ctx.env.picker_service} but the InferencePool names {name}; fix the lab environment file")
    return name


def deployment_restored(ctx: ExerciseContext, name: str, replicas: int, min_ready: int) -> Proof:
    deployment = ctx.kube.get("deployment.apps", name, ctx.env.namespace)
    counts = deployment_counts(deployment)
    ok = counts["spec"] == replicas and (counts["ready"] or 0) >= min_ready
    return Proof(confirmed=ok, detail=f"deployment {name}: {counts}, want spec={replicas} ready>={min_ready}", evidence={"counts": counts})


def in_flight_by_pod(ctx: ExerciseContext) -> dict[str, list[str]]:
    """Request IDs that have response headers, a known serving pod and no finish yet."""
    out: dict[str, list[str]] = {}
    for record in ctx.requests():
        if record.headers_s is not None and record.finished_s is None and record.served_by:
            out.setdefault(record.served_by, []).append(record.request_id)
    return out


def has_pod_name_env(deployment: dict[str, Any], container: str = "main") -> bool:
    containers = ((((deployment.get("spec") or {}).get("template") or {}).get("spec") or {}).get("containers")) or []
    for item in containers:
        if item.get("name") != container:
            continue
        for env in item.get("env") or []:
            ref = ((env.get("valueFrom") or {}).get("fieldRef") or {})
            if env.get("name") == "POD_NAME" and ref.get("fieldPath") == "metadata.name":
                return True
    return False


def pod_gone_or_terminating(ctx: ExerciseContext, name: str, uid: str) -> Proof:
    pod = ctx.kube.get("pod", name, ctx.env.namespace)
    if pod is None:
        return Proof(True, f"pod {name} is gone", {"pod": name, "state": "gone"})
    meta = pod.get("metadata") or {}
    if meta.get("uid") != uid:
        return Proof(True, f"pod {name} was replaced (uid changed)", {"pod": name, "state": "replaced"})
    if meta.get("deletionTimestamp"):
        return Proof(True, f"pod {name} is terminating since {meta['deletionTimestamp']}", {"pod": name, "state": "terminating", "deletionTimestamp": meta["deletionTimestamp"]})
    return Proof(False, f"pod {name} is still running", {"pod": name, "state": "running", "ready": pod_ready(pod)})


def workload_preflight(ctx: ExerciseContext) -> None:
    deployment = require(ctx, "deployment.apps", workload_deployment_name(ctx.env.llmisvc_name), ctx.env.namespace)
    counts = deployment_counts(deployment)
    if (counts["spec"] or 0) < 2 or (counts["ready"] or 0) < 2:
        raise PreconditionUnmet(f"the workload needs at least 2 ready replicas so the service survives one loss: {counts}")
    if not has_pod_name_env(deployment):
        raise PreconditionUnmet("the main container has no POD_NAME from the downward API, so responses carry no x-inference-pod and streams cannot be tied to a pod")
    ctx.state["workload"] = deployment["metadata"]["name"]
    ctx.state["original_replicas"] = counts["spec"]


def long_stream_baseline(ctx: ExerciseContext) -> list[str]:
    problems = []
    base_start = ctx.marks["load_ready"]
    records = [r for r in ctx.requests() if r.submitted_s >= base_start and r.finished and r.success]
    durations = sorted(r.total_s() for r in records if r.total_s() is not None)
    minimum = ctx.profile.min_stream_duration_s or 0
    if not durations:
        return ["no successful baseline stream"]
    median = durations[len(durations) // 2]
    if median < minimum:
        problems.append(f"median stream duration {median:.2f}s is below {minimum}s; streams end before a kill can land mid-stream")
    tagged = sum(1 for r in records if r.served_by)
    if tagged < 0.9 * len(records):
        problems.append(f"only {tagged}/{len(records)} responses carried x-inference-pod")
    ctx.observe("long_stream_baseline", {"median_duration_s": round(median, 3), "tagged": tagged, "successes": len(records)})
    return problems


def choose_victim(ctx: ExerciseContext) -> tuple[str, str, list[str]]:
    deployment = require(ctx, "deployment.apps", ctx.state["workload"], ctx.env.namespace)
    pods = {p["metadata"]["name"]: p for p in deployment_pods(ctx, deployment) if pod_ready(p)}
    inflight = {pod: ids for pod, ids in in_flight_by_pod(ctx).items() if pod in pods}
    if not inflight:
        raise Inconclusive("no stream was in flight on any ready serving pod at injection: no victim with active traffic")
    victim = max(sorted(inflight), key=lambda pod: len(inflight[pod]))
    return victim, pods[victim]["metadata"]["uid"], sorted(inflight[victim])
