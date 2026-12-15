"""Kubernetes access through kubectl, with reads open and mutations closed.

Every call passes `--context` explicitly and a bounded `--request-timeout`,
and runs under a subprocess timeout. Arguments are passed as a list, never
through a shell.

Adapters cannot run arbitrary commands. They mutate only through `operate()`,
which accepts a small set of typed operations (scale, merge patch, delete,
create from a snapshot) on an allowlisted set of resource types, and calls the
sandbox guard first. The same typed operations are what the compensation
ledger stores, so an out-of-band `failure-runner restore` replays exactly
what the run registered and nothing else.
"""

from __future__ import annotations

import json
import subprocess
from typing import Any, Callable, Protocol

from .model import AuthorizationError, RunnerError
from .sandbox import SandboxGuard

MUTABLE_RESOURCES = {
    "deployment": "deployment.apps",
    "statefulset": "statefulset.apps",
    "pod": "pod",
    "prometheus": "prometheus.monitoring.coreos.com",
    "servicemonitor": "servicemonitor.monitoring.coreos.com",
    "podmonitor": "podmonitor.monitoring.coreos.com",
}
OPERATIONS = {"scale", "patch_merge", "delete", "create"}
SCALABLE = {"deployment", "statefulset", "prometheus"}

# Fields the API server owns; stripped from a snapshot before re-creating it.
SERVER_FIELDS = ("resourceVersion", "uid", "creationTimestamp", "generation", "managedFields", "selfLink", "deletionTimestamp", "deletionGracePeriodSeconds")


def validate_operation(op: dict[str, Any]) -> None:
    kind = op.get("op")
    if kind not in OPERATIONS:
        raise AuthorizationError(f"operation {kind!r} is not one of {sorted(OPERATIONS)}")
    if kind == "create":
        manifest = op.get("manifest")
        if not isinstance(manifest, dict):
            raise AuthorizationError("create needs a manifest object")
        resource = str(manifest.get("kind", "")).lower()
        if resource not in MUTABLE_RESOURCES:
            raise AuthorizationError(f"create of kind {manifest.get('kind')!r} is not allowed")
        return
    resource = op.get("resource")
    if resource not in MUTABLE_RESOURCES:
        raise AuthorizationError(f"resource {resource!r} is not mutable by the runner")
    if not isinstance(op.get("name"), str) or not op["name"]:
        raise AuthorizationError("operation needs a resource name")
    if kind == "scale":
        if resource not in SCALABLE or not isinstance(op.get("replicas"), int) or op["replicas"] < 0:
            raise AuthorizationError("scale needs a scalable resource and a non-negative integer replicas")
    if kind == "patch_merge" and not isinstance(op.get("patch"), dict):
        raise AuthorizationError("patch_merge needs a patch object")


def operation_namespace(op: dict[str, Any]) -> str | None:
    if op.get("op") == "create":
        return ((op.get("manifest") or {}).get("metadata") or {}).get("namespace")
    return op.get("namespace")


def strip_server_fields(manifest: dict[str, Any]) -> dict[str, Any]:
    clean = json.loads(json.dumps(manifest))
    clean.pop("status", None)
    meta = clean.get("metadata") or {}
    for key in SERVER_FIELDS:
        meta.pop(key, None)
    annotations = meta.get("annotations") or {}
    annotations.pop("kubectl.kubernetes.io/last-applied-configuration", None)
    if not annotations:
        meta.pop("annotations", None)
    return clean


class Kube(Protocol):
    context: str

    def get(self, resource: str, name: str, namespace: str | None) -> dict[str, Any] | None: ...

    def list(self, resource: str, namespace: str | None, selector: str | None = None) -> list[dict[str, Any]]: ...

    def server_version(self) -> dict[str, Any]: ...

    def operate(self, op: dict[str, Any]) -> None: ...


Runner = Callable[..., subprocess.CompletedProcess]


class KubectlClient:
    def __init__(self, context: str, *, kubectl: str = "kubectl", timeout_s: float = 20.0,
                 run: Runner = subprocess.run) -> None:
        if not context:
            raise RunnerError("a kubeconfig context is required")
        self.context = context
        self.kubectl = kubectl
        self.timeout_s = timeout_s
        self._run = run
        self.guard: SandboxGuard | None = None
        self.mutations: list[dict[str, Any]] = []

    def _invoke(self, args: list[str], *, stdin: str | None = None) -> subprocess.CompletedProcess:
        cmd = [self.kubectl, "--context", self.context, f"--request-timeout={int(self.timeout_s)}s", *args]
        try:
            return self._run(cmd, input=stdin, capture_output=True, text=True, timeout=self.timeout_s + 5, check=False)
        except subprocess.TimeoutExpired as exc:
            raise RunnerError(f"kubectl {' '.join(args[:3])} timed out after {self.timeout_s + 5}s") from exc
        except OSError as exc:
            raise RunnerError(f"cannot run kubectl: {exc}") from exc

    def get(self, resource: str, name: str, namespace: str | None) -> dict[str, Any] | None:
        args = ["get", resource, name, "-o", "json"]
        if namespace:
            args += ["-n", namespace]
        proc = self._invoke(args)
        if proc.returncode != 0:
            if "NotFound" in proc.stderr or "not found" in proc.stderr:
                return None
            raise RunnerError(f"kubectl get {resource}/{name} failed: {proc.stderr.strip()[:300]}")
        return self._json(proc.stdout, f"{resource}/{name}")

    def list(self, resource: str, namespace: str | None, selector: str | None = None) -> list[dict[str, Any]]:
        args = ["get", resource, "-o", "json"]
        args += ["-n", namespace] if namespace else ["--all-namespaces"]
        if selector:
            args += ["-l", selector]
        proc = self._invoke(args)
        if proc.returncode != 0:
            raise RunnerError(f"kubectl get {resource} failed: {proc.stderr.strip()[:300]}")
        data = self._json(proc.stdout, resource)
        items = data.get("items")
        if not isinstance(items, list):
            raise RunnerError(f"kubectl get {resource}: no items list")
        return items

    def server_version(self) -> dict[str, Any]:
        proc = self._invoke(["version", "-o", "json"])
        if proc.returncode != 0:
            raise RunnerError(f"kubectl version failed: {proc.stderr.strip()[:300]}")
        return self._json(proc.stdout, "version")

    @staticmethod
    def _json(text: str, what: str) -> dict[str, Any]:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise RunnerError(f"kubectl output for {what} is not JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise RunnerError(f"kubectl output for {what} is not an object")
        return data

    def operate(self, op: dict[str, Any]) -> None:
        validate_operation(op)
        if self.guard is None:
            raise AuthorizationError("no sandbox guard: mutations are denied")
        namespace = operation_namespace(op)
        self.guard.authorize_mutation(namespace)
        kind = op["op"]
        if kind == "create":
            manifest = strip_server_fields(op["manifest"])
            proc = self._invoke(["create", "-f", "-"], stdin=json.dumps(manifest))
        else:
            target = f"{MUTABLE_RESOURCES[op['resource']]}/{op['name']}"
            if kind == "scale":
                if op["resource"] == "prometheus":
                    args = ["patch", target, "--type", "merge", "-p", json.dumps({"spec": {"replicas": op["replicas"]}})]
                else:
                    args = ["scale", target, f"--replicas={op['replicas']}"]
            elif kind == "patch_merge":
                args = ["patch", target, "--type", "merge", "-p", json.dumps(op["patch"])]
            else:  # delete
                args = ["delete", target, "--wait=false", "--ignore-not-found=true"]
                if op.get("grace_period_s") is not None:
                    args.append(f"--grace-period={int(op['grace_period_s'])}")
            proc = self._invoke([*args, "-n", namespace])
        self.mutations.append({"op": op, "returncode": proc.returncode})
        if proc.returncode != 0:
            raise RunnerError(f"{kind} failed: {proc.stderr.strip()[:300]}")
