"""Default-deny authorization for fault injection (F38).

Part 11's harness compared `kubectl config current-context` with a string the
caller supplied. A context name is a local alias: any cluster can carry the
name `kind-failure-tests`. This guard trusts no caller-supplied string alone.
Before the first action and again before every mutation it reads, from the
cluster itself:

- the ConfigMap `di-operate-sandbox` in `kube-system`, which must say
  `disposable: "true"` and carry a `cluster-id`, and
- the UID of the `kube-system` Namespace, which the API server assigns and
  which does not survive a cluster re-creation,

and compares both with an allowlist file that is kept outside the repository
and written only for an approved disposable cluster. The allowlist also
names the kubeconfig context, the environment kind, the namespaces a fault
may touch and an optional expiry. Anything missing, unreadable, expired or
different is a refusal, and a refusal happens before any mutation.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import jsonschema
import yaml

from .model import AuthorizationError

SANDBOX_CONFIGMAP = "di-operate-sandbox"
SANDBOX_NAMESPACE = "kube-system"


@dataclass(frozen=True)
class SandboxEntry:
    name: str
    cluster_id: str
    kube_system_uid: str
    context: str
    environment_kind: str
    permitted_namespaces: tuple[str, ...]
    expires_at: dt.datetime | None


@dataclass(frozen=True)
class ClusterIdentity:
    context: str
    cluster_id: str | None
    disposable: str | None
    kube_system_uid: str | None

    def describe(self) -> str:
        return f"context={self.context} cluster-id={self.cluster_id} kube-system-uid={self.kube_system_uid}"


def load_allowlist(path: Path, schema_path: Path) -> list[SandboxEntry]:
    if not path.is_file():
        raise AuthorizationError(f"no sandbox allowlist at {path}: fault injection is denied by default")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    try:
        jsonschema.validate(data, schema)
    except jsonschema.ValidationError as exc:
        raise AuthorizationError(f"sandbox allowlist {path} is invalid: {exc.message}") from exc
    entries = []
    for item in data["sandboxes"]:
        expires = item.get("expires_at")
        entries.append(SandboxEntry(
            name=item["name"],
            cluster_id=item["cluster_id"],
            kube_system_uid=item["kube_system_uid"],
            context=item["context"],
            environment_kind=item["environment_kind"],
            permitted_namespaces=tuple(item["permitted_namespaces"]),
            expires_at=dt.datetime.fromisoformat(expires.replace("Z", "+00:00")) if isinstance(expires, str) else None,
        ))
    return entries


# Reads one object as JSON; returns None if it does not exist. Read-only.
IdentityReader = Callable[[str, str, str | None], dict[str, Any] | None]


class SandboxGuard:
    def __init__(self, entry: SandboxEntry, reader: IdentityReader, now: Callable[[], dt.datetime]) -> None:
        self.entry = entry
        self.reader = reader
        self.now = now
        self.checks = 0

    @staticmethod
    def select(entries: list[SandboxEntry], environment: str) -> SandboxEntry:
        matches = [e for e in entries if e.name == environment]
        if len(matches) != 1:
            raise AuthorizationError(f"environment {environment!r} is not in the sandbox allowlist exactly once")
        return matches[0]

    def read_identity(self) -> ClusterIdentity:
        cm = self.reader("configmap", SANDBOX_CONFIGMAP, SANDBOX_NAMESPACE)
        ns = self.reader("namespace", SANDBOX_NAMESPACE, None)
        data = (cm or {}).get("data") or {}
        return ClusterIdentity(
            context=self.entry.context,
            cluster_id=data.get("cluster-id"),
            disposable=data.get("disposable"),
            kube_system_uid=((ns or {}).get("metadata") or {}).get("uid"),
        )

    def verify(self) -> ClusterIdentity:
        """Raise AuthorizationError unless the live cluster is the approved sandbox."""
        self.checks += 1
        entry = self.entry
        if entry.expires_at is not None and self.now() >= entry.expires_at:
            raise AuthorizationError(f"sandbox approval for {entry.name!r} expired at {entry.expires_at.isoformat()}")
        identity = self.read_identity()
        if identity.disposable != "true":
            raise AuthorizationError(f"{SANDBOX_NAMESPACE}/{SANDBOX_CONFIGMAP} does not mark the cluster disposable ({identity.describe()})")
        if not identity.cluster_id or identity.cluster_id != entry.cluster_id:
            raise AuthorizationError(f"cluster-id mismatch: allowlist {entry.cluster_id}, cluster {identity.cluster_id}")
        if not identity.kube_system_uid or identity.kube_system_uid != entry.kube_system_uid:
            raise AuthorizationError(f"kube-system UID mismatch: allowlist {entry.kube_system_uid}, cluster {identity.kube_system_uid}")
        return identity

    def authorize_mutation(self, namespace: str | None) -> ClusterIdentity:
        if namespace is None:
            raise AuthorizationError("cluster-scoped mutations are never authorized")
        if namespace not in self.entry.permitted_namespaces:
            raise AuthorizationError(f"namespace {namespace!r} is not permitted for {self.entry.name!r}")
        return self.verify()
