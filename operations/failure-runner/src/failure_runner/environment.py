"""Capture the effective composition at run time (F47).

Part 11 wrote a hard-coded "kserve=v0.21.0 router=v0.10.0 aigw=v1.1.0" plus
one image tag into each row. That records what the author expected, not what
ran. This module reads, at run time and read-only:

- the API server version,
- every container and init container of every Pod in the capture namespaces,
  with the desired reference (spec) and the effective image ID (status),
- the node and zone of each Pod, as placement evidence (F13),
- the SHA-256 of the composition lock, the failure contract, the adapter and
  the runner's own source, and the repository commit,

and compares image digests with the composition lock. A digest that differs
from the lock for the same repository is a mismatch: the run is then not a
run of that composition. An image ID without a registry digest (for example a
`kind load`ed image) cannot be compared and is reported as unverifiable.
"""

from __future__ import annotations

import platform
import re
import subprocess
from pathlib import Path
from typing import Any

import yaml

from . import __version__
from .evidence import sha256_file, sha256_paths
from .kube import Kube
from .model import RunnerError

DIGEST = re.compile(r"^(?P<repo>[^@\s]+?)(?::[^@/\s]+)?@(?P<digest>sha256:[0-9a-f]{64})$")
ZONE_LABEL = "topology.kubernetes.io/zone"


def split_digest(reference: str | None) -> tuple[str, str] | None:
    if not reference:
        return None
    ref = reference.split("://", 1)[-1]  # containerd prefixes image IDs with docker-pullable:// etc.
    match = DIGEST.match(ref)
    if not match:
        return None
    repo = match.group("repo")
    if repo.startswith("docker.io/library/"):
        repo = repo[len("docker.io/library/"):]
    elif repo.startswith("docker.io/"):
        repo = repo[len("docker.io/"):]
    return repo, match.group("digest")


def lock_digests(lock: Any) -> dict[str, str]:
    """Every repo@digest string anywhere in a lock file."""
    found: dict[str, str] = {}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
        elif isinstance(node, str):
            pair = split_digest(node.strip())
            if pair:
                found[pair[0]] = pair[1]

    walk(lock)
    return found


def composition_lock(root: Path, composition_id: str) -> tuple[Path, dict[str, Any]]:
    registry = yaml.safe_load((root / "compositions/registry.yaml").read_text(encoding="utf-8"))
    for item in registry["compositions"]:
        if item["id"] == composition_id:
            if item.get("lock") is None:
                raise RunnerError(f"composition {composition_id} has no lock file (status {item.get('status')}); it cannot be run")
            path = root / "compositions" / item["lock"]
            return path, item
    raise RunnerError(f"composition {composition_id} is not in compositions/registry.yaml")


def effective_images(kube: Kube, namespaces: tuple[str, ...]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    images: list[dict[str, Any]] = []
    placement: list[dict[str, Any]] = []
    absent: list[str] = []
    nodes = {n["metadata"]["name"]: n for n in kube.list("node", None)}
    for namespace in namespaces:
        try:
            pods = kube.list("pod", namespace)
        except RunnerError:
            absent.append(namespace)
            continue
        for pod in pods:
            meta = pod.get("metadata") or {}
            spec = pod.get("spec") or {}
            status = pod.get("status") or {}
            owner = ",".join(f"{o.get('kind')}/{o.get('name')}" for o in meta.get("ownerReferences") or [])
            workload = f"{namespace}/{meta.get('name')}" + (f" ({owner})" if owner else "")
            statuses = {s.get("name"): s for s in (status.get("containerStatuses") or []) + (status.get("initContainerStatuses") or [])}
            for container in (spec.get("initContainers") or []) + (spec.get("containers") or []):
                cstatus = statuses.get(container.get("name")) or {}
                images.append({
                    "workload": workload,
                    "container": container.get("name", ""),
                    "reference": container.get("image", ""),
                    "image_id": cstatus.get("imageID") or None,
                })
            node_name = spec.get("nodeName")
            node = nodes.get(node_name or "", {})
            placement.append({
                "pod": f"{namespace}/{meta.get('name')}",
                "node": node_name,
                "zone": ((node.get("metadata") or {}).get("labels") or {}).get(ZONE_LABEL),
                "labels": {k: v for k, v in (meta.get("labels") or {}).items() if k.startswith(("app.kubernetes.io/", "llm-d.ai/", "kserve.io/"))},
            })
    return images, placement, absent


def conformance(images: list[dict[str, Any]], lock: dict[str, Any]) -> dict[str, Any]:
    """Compare effective images with the lock's repo@digest pins.

    Rules (a multi-platform index digest and the platform manifest digest
    legitimately differ, so a differing image ID alone is not a mismatch):

    - reference pinned by a digest other than the lock's: mismatch
    - reference pinned by the lock's digest: match if the image ID has the
      same digest, otherwise unverifiable (platform digest or a locally
      loaded image)
    - reference by tag only: match if the image ID has the lock's digest,
      otherwise mismatch (pin the reference by digest to avoid it)
    """
    pinned = lock_digests(lock)
    matches, mismatches, unverifiable = [], [], []
    for image in images:
        ref = split_digest(image["reference"])
        eff = split_digest(image["image_id"])
        repo = ref[0] if ref else (eff[0] if eff else image["reference"].split("@", 1)[0].rsplit(":", 1)[0].removeprefix("docker.io/"))
        if repo not in pinned:
            continue
        lock_digest = pinned[repo]
        entry = {"repository": repo, "lock_digest": lock_digest, "reference_digest": ref[1] if ref else None,
                 "image_id_digest": eff[1] if eff else None, "workload": image["workload"], "container": image["container"]}
        if ref is not None and ref[1] != lock_digest:
            mismatches.append(entry)
        elif ref is not None:
            if eff is not None and eff[1] == lock_digest:
                matches.append(entry)
            else:
                entry["note"] = "reference digest matches the lock; the image ID is not comparable (platform digest or local load)"
                unverifiable.append(entry)
        elif eff is not None and eff[1] == lock_digest:
            matches.append(entry)
        else:
            entry["note"] = "tag-only reference resolved to another digest; pin the reference by digest"
            mismatches.append(entry)
    return {"matches": matches, "mismatches": mismatches, "unverifiable": unverifiable}


def source_commit(root: Path) -> tuple[str | None, bool]:
    try:
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10, check=False)
        dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain"], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None, True
    commit = head.stdout.strip() if head.returncode == 0 else None
    return commit, bool(dirty.stdout.strip()) if dirty.returncode == 0 else True


def harness_sha256() -> str:
    package = Path(__file__).resolve().parent
    return sha256_paths([p for p in package.rglob("*.py")], package)


def tool_versions(kube_version: dict[str, Any], contract_sha: str, contract_version: str, adapter_sha: str | None,
                  lock_sha: str) -> dict[str, str]:
    versions = {
        "failure_runner": __version__,
        "failure_runner_source_sha256": harness_sha256(),
        "python": platform.python_version(),
        "failure_contract_version": contract_version,
        "failure_contract_sha256": contract_sha,
        "composition_lock_sha256": lock_sha,
        "kubectl_client": str((kube_version.get("clientVersion") or {}).get("gitVersion", "unknown")),
    }
    if adapter_sha:
        versions["adapter_sha256"] = adapter_sha
    return versions


def lock_sha256(path: Path) -> str:
    return sha256_file(path)
