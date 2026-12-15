"""Offline fakes: a time-driven fake cluster, a fake load generator and a fake
Prometheus transport, all driven by FakeClock.

The fake cluster is a small model, not a Kubernetes emulator. It covers what
the adapters read and the typed operations they perform: Deployments that
converge their Pods after a readiness delay, Pods that terminate after their
grace period, Services' EndpointSlices, a leader lease, ScaledObjects whose
Fallback condition follows Prometheus availability, and the sandbox markers.
Every state is computed from the simulated time, so a test can run a whole
exercise lifecycle in milliseconds.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
from dataclasses import dataclass, field
from typing import Any, Callable

from failure_runner.clock import FakeClock, iso
from failure_runner.kube import operation_namespace, validate_operation
from failure_runner.load import LoadProfile, RequestRecord
from failure_runner.model import AuthorizationError, RunnerError
from failure_runner.prometheus import TransportFailure
from failure_runner.sandbox import SandboxGuard

CLUSTER_ID = "6f1c2d3e-4a5b-4c6d-8e9f-0a1b2c3d4e5f"
KUBE_SYSTEM_UID = "0b1c2d3e-4f5a-4b6c-8d7e-9f0a1b2c3d4e"
NAMESPACE = "support"
NAME = "support-assistant"
PICKER = f"{NAME}-kserve-router-scheduler"
WORKLOAD = f"{NAME}-kserve"
POOL = f"{NAME}-inference-pool"
EPP_SERVICE = f"{NAME}-epp-service"
SIM_IMAGE = "ghcr.io/llm-d/llm-d-inference-sim:v1.1.0@sha256:d7d53cae99338eee030d79dd511ad1874916e0700d14b9860c39c7dfe7c7f617"
PICKER_IMAGE = "ghcr.io/llm-d/llm-d-router-endpoint-picker:v0.10.0@sha256:2e516fa1310da7be59b82beb1445362139597d6d553ef04d546716abe3aaaa70"

ALIASES = {
    "deployment.apps": "deployment", "deployment": "deployment", "pod": "pod",
    "llminferenceservice.serving.kserve.io": "llmisvc", "inferencepool.inference.networking.k8s.io": "inferencepool",
    "endpointslice.discovery.k8s.io": "endpointslice", "lease.coordination.k8s.io": "lease",
    "scaledobject.keda.sh": "scaledobject", "prometheus.monitoring.coreos.com": "prometheus",
    "configmap": "configmap", "namespace": "namespace", "node": "node",
}


@dataclass
class FakePod:
    name: str
    uid: str
    created: float
    ready_delay: float
    grace: float
    deleting_at: float | None = None
    gone_at: float | None = None


@dataclass
class FakeDeployment:
    name: str
    namespace: str
    replicas: int
    labels: dict[str, str]
    image: str
    ready_delay: float = 3.0
    grace: float = 30.0
    leader_election: bool = False
    pod_name_env: bool = False
    pods: list[FakePod] = field(default_factory=list)
    counter: int = 0


class FakeCluster:
    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.deployments: dict[tuple[str, str], FakeDeployment] = {}
        self.services: dict[tuple[str, str], dict[str, str]] = {}
        self.static: dict[tuple[str, str | None, str], dict[str, Any]] = {}
        self.guard: SandboxGuard | None = None
        self.context = "kind-di-operate-cpu"
        self.operations: list[dict[str, Any]] = []
        self.fail_operations: Callable[[dict[str, Any]], str | None] = lambda op: None
        self.prometheus: dict[str, Any] | None = None
        self.scaledobjects: dict[str, dict[str, Any]] = {}
        self.lease_holder: str | None = None
        self.lease_vacant_since: float | None = None
        self.lease_takeover_s = 8.0
        self.prom_down_since: float | None = None
        self.prom_up_since: float | None = 0.0
        self.so_scale_down_on_outage = False
        self.scheduler_replicas: int | None = None
        self.hooks: list[Callable[[float], None]] = []
        self.cut_times: dict[str, float] = {}
        self.cluster_id = CLUSTER_ID
        self.kube_system_uid = KUBE_SYSTEM_UID
        self.disposable = "true"
        self.static[("configmap", "kube-system", "di-operate-sandbox")] = {"data": {"disposable": "true", "cluster-id": CLUSTER_ID}}
        self.static[("namespace", None, "kube-system")] = {"metadata": {"name": "kube-system", "uid": KUBE_SYSTEM_UID}}
        self.static[("node", None, "kind-control-plane")] = {"metadata": {"name": "kind-control-plane", "labels": {}}}

    # -- model -------------------------------------------------------------

    def add_deployment(self, dep: FakeDeployment) -> FakeDeployment:
        self.deployments[(dep.namespace, dep.name)] = dep
        for _ in range(dep.replicas):
            self._new_pod(dep, -100.0)
        return dep

    def _new_pod(self, dep: FakeDeployment, now: float) -> None:
        dep.counter += 1
        name = f"{dep.name}-{dep.counter:05d}"
        dep.pods.append(FakePod(name=name, uid=f"uid-{name}", created=now, ready_delay=dep.ready_delay, grace=dep.grace))

    def now(self) -> float:
        return self.clock.monotonic()

    def sync(self) -> None:
        now = self.now()
        for hook in list(self.hooks):
            hook(now)
        for dep in self.deployments.values():
            dep.pods = [p for p in dep.pods if p.gone_at is None or p.gone_at > now]
            active = [p for p in dep.pods if p.deleting_at is None]
            while len(active) < dep.replicas:
                self._new_pod(dep, now)
                active = [p for p in dep.pods if p.deleting_at is None]
            for extra in active[dep.replicas:]:
                extra.deleting_at, extra.gone_at = now, now + min(extra.grace, 1.0)
                self.cut_times[extra.name] = extra.gone_at
        self._sync_lease(now)
        self._sync_prometheus(now)

    def _started(self, pod: FakePod, now: float) -> bool:
        return pod.deleting_at is None and now >= pod.created + pod.ready_delay

    def pod_ready(self, dep: FakeDeployment, pod: FakePod, now: float) -> bool:
        if not self._started(pod, now):
            return False
        if dep.leader_election:
            return self.lease_holder is not None and self.lease_holder.split("_")[0] == pod.name
        return True

    def _sync_lease(self, now: float) -> None:
        picker = self.deployments.get((NAMESPACE, PICKER))
        if picker is None or not picker.leader_election:
            return
        holder_pod = next((p for p in picker.pods if self.lease_holder and p.name == self.lease_holder.split("_")[0]), None)
        if holder_pod is None or holder_pod.deleting_at is not None:
            if self.lease_holder is not None:
                self.lease_holder = None
                self.lease_vacant_since = now
            vacant = self.lease_vacant_since if self.lease_vacant_since is not None else -1000.0
            if now - vacant >= self.lease_takeover_s:
                candidates = [p for p in picker.pods if self._started(p, now)]
                if candidates:
                    self.lease_holder = f"{candidates[0].name}_0f3a"
                    self.lease_vacant_since = None

    def prometheus_available(self, now: float | None = None) -> bool:
        if self.prometheus is None:
            return False
        dep = self.deployments[(self.prometheus["namespace"], f"prometheus-{self.prometheus['name']}")]
        now = self.now() if now is None else now
        return any(self._started(p, now) for p in dep.pods)

    def _sync_prometheus(self, now: float) -> None:
        if self.prometheus is None:
            return
        up = self.prometheus_available(now)
        if up:
            self.prom_down_since = None
            if self.prom_up_since is None:
                self.prom_up_since = now
        else:
            self.prom_up_since = None
            if self.prom_down_since is None:
                self.prom_down_since = now
        for so in self.scaledobjects.values():
            allowance = so["fallback"]["failureThreshold"] * so["pollingInterval"] if so.get("fallback") else None
            if not up and allowance is not None and self.prom_down_since is not None and now - self.prom_down_since >= allowance:
                so["condition"] = "True"
                if self.so_scale_down_on_outage:
                    self.deployments[(NAMESPACE, so["target"])].replicas = 1
            elif up and self.prom_up_since is not None and now - self.prom_up_since >= so["pollingInterval"]:
                so["condition"] = "False"

    # -- rendering -----------------------------------------------------------

    def _render_pod(self, dep: FakeDeployment, pod: FakePod, now: float) -> dict[str, Any]:
        meta: dict[str, Any] = {"name": pod.name, "namespace": dep.namespace, "uid": pod.uid, "labels": dict(dep.labels),
                                "ownerReferences": [{"kind": "ReplicaSet", "name": f"{dep.name}-rs"}]}
        if pod.deleting_at is not None:
            meta["deletionTimestamp"] = iso(self.clock.utc_now())
        ready = self.pod_ready(dep, pod, now)
        return {
            "metadata": meta,
            "spec": {"nodeName": "kind-control-plane", "terminationGracePeriodSeconds": int(dep.grace),
                     "containers": [{"name": "main", "image": dep.image}]},
            "status": {"phase": "Running", "conditions": [{"type": "Ready", "status": "True" if ready else "False"}],
                       "containerStatuses": [{"name": "main", "imageID": dep.image if "@" in dep.image else None}]},
        }

    def _render_deployment(self, dep: FakeDeployment, now: float) -> dict[str, Any]:
        ready = sum(1 for p in dep.pods if self.pod_ready(dep, p, now))
        env = [{"name": "POD_NAME", "valueFrom": {"fieldRef": {"fieldPath": "metadata.name"}}}] if dep.pod_name_env else []
        args = ["--ha-enable-leader-election"] if dep.leader_election else []
        return {
            "metadata": {"name": dep.name, "namespace": dep.namespace},
            "spec": {"replicas": dep.replicas, "selector": {"matchLabels": dict(dep.labels)}, "strategy": {"type": "Recreate"},
                     "template": {"spec": {"containers": [{"name": "main", "image": dep.image, "env": env, "args": args}]}}},
            "status": {"readyReplicas": ready, "availableReplicas": ready, "updatedReplicas": len(dep.pods)},
        }

    def _pods(self, namespace: str | None) -> list[tuple[FakeDeployment, FakePod]]:
        return [(d, p) for d in self.deployments.values() if namespace in (None, d.namespace) for p in d.pods]

    def _endpointslice(self, namespace: str, service: str, now: float) -> dict[str, Any]:
        selector = self.services[(namespace, service)]
        endpoints = []
        for dep, pod in self._pods(namespace):
            if all(dep.labels.get(k) == v for k, v in selector.items()):
                endpoints.append({"addresses": [f"10.0.0.{len(endpoints) + 2}"], "conditions": {"ready": self.pod_ready(dep, pod, now)}})
        return {"metadata": {"name": f"{service}-abc", "labels": {"kubernetes.io/service-name": service}}, "endpoints": endpoints}

    def _render(self, kind: str, namespace: str | None, now: float) -> list[dict[str, Any]]:
        if kind == "deployment":
            return [self._render_deployment(d, now) for d in self.deployments.values() if namespace in (None, d.namespace)]
        if kind == "pod":
            return [self._render_pod(d, p, now) for d, p in self._pods(namespace)]
        if kind == "endpointslice":
            return [self._endpointslice(ns, svc, now) for (ns, svc) in self.services if namespace in (None, ns)]
        if kind == "lease":
            picker = self.deployments.get((NAMESPACE, PICKER))
            if picker is None or not picker.leader_election:
                return []
            return [{"metadata": {"name": f"epp-{NAMESPACE}-{POOL}.llm-d.ai", "namespace": NAMESPACE},
                     "spec": {"holderIdentity": self.lease_holder, "leaseDurationSeconds": 15}}]
        if kind == "scaledobject":
            if not self.scaledobjects:
                raise RunnerError('error: the server doesn\'t have a resource type "scaledobject"')
            return [{"metadata": {"name": n, "namespace": NAMESPACE},
                     "spec": {"scaleTargetRef": {"name": so["target"]}, "pollingInterval": so["pollingInterval"], "fallback": so.get("fallback"),
                              "triggers": [{"type": "prometheus", "metadata": {"ignoreNullValues": "false"}}]},
                     "status": {"conditions": [{"type": "Fallback", "status": so["condition"]}]}} for n, so in self.scaledobjects.items()]
        if kind == "prometheus":
            if self.prometheus is None:
                raise RunnerError("error: the server doesn't have a resource type \"prometheus\"")
            return [{"metadata": {"name": self.prometheus["name"], "namespace": self.prometheus["namespace"]},
                     "spec": {"replicas": self.deployments[(self.prometheus["namespace"], f"prometheus-{self.prometheus['name']}")].replicas}}]
        items = []
        for (k, ns, name), obj in self.static.items():
            if k == kind and (namespace is None or ns == namespace):
                item = copy.deepcopy(obj)
                item.setdefault("metadata", {}).setdefault("name", name)
                items.append(item)
        return items

    # -- Kube interface -------------------------------------------------------

    def get(self, resource: str, name: str, namespace: str | None) -> dict[str, Any] | None:
        self.sync()
        kind = ALIASES[resource]
        if kind == "configmap" and name == "di-operate-sandbox":
            return {"data": {"disposable": self.disposable, "cluster-id": self.cluster_id}}
        if kind == "namespace" and name == "kube-system":
            return {"metadata": {"name": "kube-system", "uid": self.kube_system_uid}}
        for item in self._render(kind, namespace, self.now()):
            if item["metadata"]["name"] == name:
                return item
        return None

    def list(self, resource: str, namespace: str | None, selector: str | None = None) -> list[dict[str, Any]]:
        self.sync()
        items = self._render(ALIASES[resource], namespace, self.now())
        if selector:
            wanted = dict(part.split("=", 1) for part in selector.split(","))
            items = [i for i in items if all(((i.get("metadata") or {}).get("labels") or {}).get(k) == v for k, v in wanted.items())]
        return items

    def server_version(self) -> dict[str, Any]:
        return {"clientVersion": {"gitVersion": "v1.37.2"}, "serverVersion": {"gitVersion": "v1.35.0"}}

    def operate(self, op: dict[str, Any]) -> None:
        validate_operation(op)
        if self.guard is None:
            raise AuthorizationError("no sandbox guard: mutations are denied")
        self.guard.authorize_mutation(operation_namespace(op))
        self.sync()
        self.operations.append(copy.deepcopy(op))
        failure = self.fail_operations(op)
        if failure:
            raise RunnerError(failure)
        now = self.now()
        if op["op"] == "scale":
            if op["resource"] == "prometheus":
                self.deployments[(op["namespace"], f"prometheus-{op['name']}")].replicas = op["replicas"]
            else:
                self.deployments[(op["namespace"], op["name"])].replicas = op["replicas"]
        elif op["op"] == "delete" and op["resource"] == "pod":
            for dep in self.deployments.values():
                for pod in dep.pods:
                    if pod.name == op["name"] and pod.deleting_at is None:
                        grace = op.get("grace_period_s")
                        pod.deleting_at = now
                        pod.gone_at = now + (float(grace) if grace is not None else pod.grace)
                        self.cut_times[pod.name] = pod.gone_at
        self.sync()

    # -- request routing helpers for the fake load --------------------------

    def serving_pods(self, deployment: str = WORKLOAD) -> list[FakePod]:
        self.sync()
        dep = self.deployments[(NAMESPACE, deployment)]
        return [p for p in dep.pods if self.pod_ready(dep, p, self.now())]

    def picker_ready(self) -> bool:
        self.sync()
        dep = self.deployments.get((NAMESPACE, PICKER))
        return dep is not None and any(self.pod_ready(dep, p, self.now()) for p in dep.pods)

    def pod_cut_time(self, name: str) -> float | None:
        return self.cut_times.get(name)


def standard_cluster(clock: FakeClock, *, picker_replicas: int = 1, leader_election: bool = False,
                     workload_replicas: int = 2, pod_name_env: bool = True, keda: bool = False,
                     workload_grace: float = 30.0, scheduler_replicas: int | None = None) -> FakeCluster:
    cluster = FakeCluster(clock)
    cluster.scheduler_replicas = scheduler_replicas
    picker_labels = {"app.kubernetes.io/component": "llminferenceservice-router-scheduler", "app.kubernetes.io/name": NAME,
                     "app.kubernetes.io/part-of": "llminferenceservice"}
    cluster.add_deployment(FakeDeployment(PICKER, NAMESPACE, picker_replicas, picker_labels, PICKER_IMAGE, ready_delay=3.0,
                                          grace=1.0, leader_election=leader_election))
    cluster.add_deployment(FakeDeployment(WORKLOAD, NAMESPACE, workload_replicas,
                                          {"app.kubernetes.io/name": NAME, "kserve.io/component": "workload"}, SIM_IMAGE,
                                          ready_delay=5.0, grace=workload_grace, pod_name_env=pod_name_env))
    cluster.services[(NAMESPACE, EPP_SERVICE)] = picker_labels
    scheduler: dict[str, Any] = {}
    if cluster.scheduler_replicas is not None:
        scheduler["replicas"] = cluster.scheduler_replicas
    cluster.static[("llmisvc", NAMESPACE, NAME)] = {"metadata": {"name": NAME}, "spec": {"router": {"scheduler": scheduler}}}
    cluster.static[("inferencepool", NAMESPACE, POOL)] = {"metadata": {"name": POOL}, "spec": {"endpointPickerRef": {"name": EPP_SERVICE, "failureMode": "FailOpen"}}}
    if leader_election:
        cluster.sync()
        dep = cluster.deployments[(NAMESPACE, PICKER)]
        cluster.lease_holder = f"{dep.pods[0].name}_0f3a"
    if keda:
        cluster.prometheus = {"name": "kube-prometheus", "namespace": "monitoring"}
        cluster.add_deployment(FakeDeployment("prometheus-kube-prometheus", "monitoring", 1,
                                              {"operator.prometheus.io/name": "kube-prometheus", "app.kubernetes.io/name": "prometheus"},
                                              "quay.io/prometheus/prometheus:v3.0.0", ready_delay=10.0, grace=1.0))
        cluster.scaledobjects[f"{NAME}-kserve-keda"] = {"target": WORKLOAD, "pollingInterval": 15,
                                                        "fallback": {"failureThreshold": 3, "replicas": 2, "behavior": "currentReplicasIfHigher"},
                                                        "condition": "False"}
    return cluster


# -- load ---------------------------------------------------------------------

@dataclass
class Planned:
    served_by: str | None
    http_status: int | None
    ttft: float
    duration: float
    terminal: str           # terminal if the stream completes as planned
    headers_after: float = 0.05


Responder = Callable[[FakeCluster, int, float], Planned]

SUCCESS_OUTCOME = {"done_markers": 1, "finish_reasons": {"0": "length"}, "content_chars": 42}


class FakeLoad:
    """Requests issued at the profile's rate in simulated time; outcomes from a responder."""

    def __init__(self, cluster: FakeCluster, clock: FakeClock, profile: LoadProfile, responder: Responder,
                 die_at: float | None = None) -> None:
        self.cluster = cluster
        self.clock = clock
        self.profile = profile
        self.responder = responder
        self.die_at = die_at
        self.planned: list[tuple[RequestRecord, Planned]] = []
        self.running = False
        self.dead = False
        self.started_at: float | None = None

    def describe(self) -> dict[str, Any]:
        return {"generator": "tests.fakes.FakeLoad", "profile": self.profile.id}

    def start(self) -> None:
        self.running = True
        self.started_at = self.clock.monotonic()
        self._schedule(0)

    def _schedule(self, seq: int) -> None:
        when = self.started_at + seq / self.profile.rate_rps
        self.clock.at(when, lambda: self._issue(seq))

    def _issue(self, seq: int) -> None:
        if not self.running:
            return
        now = self.clock.monotonic()
        if self.die_at is not None and now >= self.die_at:
            self.running, self.dead = False, True
            return
        plan = self.responder(self.cluster, seq, now)
        record = RequestRecord(seq=seq, request_id=f"fr-{seq:06d}", profile=self.profile.id,
                               submitted_utc=iso(self.clock.utc_now()), submitted_s=now)
        self.planned.append((record, plan))
        self._schedule(seq + 1)

    def alive(self) -> bool:
        return self.running and not self.dead

    def issued(self) -> int:
        return len(self.planned)

    def skipped_at_capacity(self) -> int:
        return 0

    def stop(self, timeout_s: float) -> bool:
        self.running = False
        return all(self._materialize(r, p).finished for r, p in self.planned)

    def _materialize(self, record: RequestRecord, plan: Planned) -> RequestRecord:
        now = self.clock.monotonic()
        r = RequestRecord(**{k: getattr(record, k) for k in record.__dataclass_fields__})
        start = r.submitted_s
        r.served_by = plan.served_by
        if plan.http_status != 200:
            if now >= start + plan.duration:
                r.headers_s = start + plan.headers_after if plan.http_status is not None else None
                r.http_status = plan.http_status
                r.finished_s = start + plan.duration
                r.terminal, r.category = plan.terminal, "failed_before_stream"
                r.outcome = {"terminal": plan.terminal, "done_markers": 0, "finish_reasons": {}, "content_chars": 0}
            return r
        r.http_status = 200
        r.headers_s = start + plan.headers_after
        if now < r.headers_s:
            r.headers_s = None
            return r
        cut = self.cluster.pod_cut_time(plan.served_by) if plan.served_by else None
        planned_end = start + plan.duration
        if cut is not None and cut < planned_end:
            if now >= cut:
                r.first_data_s = start + plan.ttft if cut > start + plan.ttft else None
                r.finished_s = cut
                r.terminal, r.category = "truncated", "failed_in_stream"
                r.outcome = {"terminal": "truncated", "done_markers": 0, "finish_reasons": {}, "content_chars": 7}
            else:
                r.first_data_s = start + plan.ttft if now >= start + plan.ttft else None
            return r
        if now >= start + plan.ttft:
            r.first_data_s = start + plan.ttft
        if now >= planned_end:
            r.finished_s = planned_end
            r.terminal = plan.terminal
            r.category = "success" if plan.terminal.startswith("complete") else "failed_in_stream"
            r.outcome = dict(SUCCESS_OUTCOME) if r.category == "success" else {"terminal": plan.terminal, "done_markers": 1, "finish_reasons": {"0": "abort"}, "content_chars": 3}
        return r

    def snapshot(self) -> list[RequestRecord]:
        return [self._materialize(r, p) for r, p in self.planned]


def picker_responder(fail_open: bool = False) -> Responder:
    """Fast profile: success via the picker; HTTP 500 rejection when no picker is ready."""

    def respond(cluster: FakeCluster, seq: int, now: float) -> Planned:
        pods = cluster.serving_pods()
        if cluster.picker_ready() or fail_open:
            pod = pods[seq % len(pods)].name if pods else None
            return Planned(served_by=pod, http_status=200, ttft=0.2, duration=1.0, terminal="complete_length")
        return Planned(served_by=None, http_status=500, ttft=0.0, duration=0.06, terminal="http_error")

    return respond


def stream_responder(duration: float = 20.0) -> Responder:
    """Long streams spread over the ready serving pods."""

    def respond(cluster: FakeCluster, seq: int, now: float) -> Planned:
        pods = cluster.serving_pods()
        if not pods or not cluster.picker_ready():
            return Planned(served_by=None, http_status=503, ttft=0.0, duration=0.05, terminal="http_error")
        pod = pods[seq % len(pods)].name
        return Planned(served_by=pod, http_status=200, ttft=0.3, duration=duration, terminal="complete_length")

    return respond


def prom_transport(cluster: FakeCluster):
    def transport(url: str, timeout_s: float) -> tuple[int, bytes]:
        if not cluster.prometheus_available():
            raise TransportFailure("transport", "ConnectionRefusedError: [Errno 61] Connection refused")
        body = {"status": "success", "data": {"resultType": "vector", "result": [{"metric": {}, "value": [cluster.now(), "1"]}]}}
        return 200, json.dumps(body).encode()

    return transport


def utc(seconds: float = 0.0) -> dt.datetime:
    return dt.datetime(2026, 12, 14, 12, 0, 0, tzinfo=dt.timezone.utc) + dt.timedelta(seconds=seconds)
