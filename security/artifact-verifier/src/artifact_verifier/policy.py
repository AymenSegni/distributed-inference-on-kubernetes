"""Artifact policy and provenance records.

A policy says which artifact a workload may load: its upstream ID and full
commit, its base model for an adapter, where it is mirrored, which signer keys
are trusted (pinned by SPKI SHA-256) and which files it must and must not hold.

The signed tree carries ``provenance.json``. Because the file is covered by the
signature, binding its fields to the policy binds the bytes to the upstream
revision and the base model. This is the documented equivalent for revision
binding: model-signing 1.1.1 itself names only the directory in its statement.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

COMMIT = re.compile(r"^[0-9a-f]{40}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
REPO_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
PROVENANCE_FILE = "provenance.json"

DEFAULT_FORBIDDEN_SUFFIXES = (".bin", ".pt", ".pth", ".pkl", ".pickle", ".ckpt", ".py", ".so", ".sh")


class PolicyError(ValueError):
    """The policy or a provenance record is malformed."""


@dataclass(frozen=True)
class BaseModel:
    id: str
    revision: str


@dataclass(frozen=True)
class Artifact:
    kind: str  # "model" or "adapter"
    id: str
    revision: str
    source_uri: str
    base_model: BaseModel | None


@dataclass(frozen=True)
class Signer:
    name: str
    public_key_sha256: str


@dataclass(frozen=True)
class Policy:
    artifact: Artifact
    trusted_signers: tuple[Signer, ...]
    required_files: tuple[str, ...]
    required_suffixes: tuple[str, ...]
    forbidden_suffixes: tuple[str, ...]
    max_files: int
    max_total_bytes: int


def _require(obj: dict[str, Any], key: str, kind: type, where: str) -> Any:
    if key not in obj:
        raise PolicyError(f"{where}: missing {key}")
    value = obj[key]
    if not isinstance(value, kind) or isinstance(value, bool) and kind is not bool:
        raise PolicyError(f"{where}: {key} must be {kind.__name__}")
    return value


def _no_extra(obj: dict[str, Any], allowed: set[str], where: str) -> None:
    extra = set(obj) - allowed
    if extra:
        raise PolicyError(f"{where}: unknown fields {sorted(extra)}")


def _artifact(obj: Any, where: str) -> Artifact:
    if not isinstance(obj, dict):
        raise PolicyError(f"{where} must be an object")
    _no_extra(obj, {"kind", "id", "revision", "source_uri", "base_model"}, where)
    kind = _require(obj, "kind", str, where)
    if kind not in ("model", "adapter"):
        raise PolicyError(f"{where}: kind must be model or adapter")
    ident = _require(obj, "id", str, where)
    if not REPO_ID.match(ident):
        raise PolicyError(f"{where}: id must be owner/name")
    revision = _require(obj, "revision", str, where)
    if not COMMIT.match(revision):
        raise PolicyError(f"{where}: revision must be a full 40-character commit")
    source = _require(obj, "source_uri", str, where)
    if not source.startswith(("gs://", "file://")):
        raise PolicyError(f"{where}: source_uri must be gs:// or file://")
    base = obj.get("base_model")
    if kind == "adapter":
        if not isinstance(base, dict):
            raise PolicyError(f"{where}: an adapter needs base_model")
        _no_extra(base, {"id", "revision"}, f"{where}.base_model")
        base_id = _require(base, "id", str, f"{where}.base_model")
        base_rev = _require(base, "revision", str, f"{where}.base_model")
        if not REPO_ID.match(base_id) or not COMMIT.match(base_rev):
            raise PolicyError(f"{where}.base_model: id owner/name and a full commit required")
        base_model: BaseModel | None = BaseModel(base_id, base_rev)
    else:
        if base is not None:
            raise PolicyError(f"{where}: a model has no base_model")
        base_model = None
    return Artifact(kind, ident, revision, source, base_model)


def load_policy(path: Path) -> Policy:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PolicyError(f"policy unreadable: {exc}") from exc
    return parse_policy(raw)


def parse_policy(raw: Any) -> Policy:
    if not isinstance(raw, dict):
        raise PolicyError("policy must be an object")
    _no_extra(
        raw,
        {
            "schema_version",
            "artifact",
            "trusted_signers",
            "required_files",
            "required_suffixes",
            "forbidden_suffixes",
            "max_files",
            "max_total_bytes",
        },
        "policy",
    )
    if raw.get("schema_version") != 1:
        raise PolicyError("policy: schema_version must be 1")
    artifact = _artifact(raw.get("artifact"), "policy.artifact")
    signers_raw = _require(raw, "trusted_signers", list, "policy")
    if not signers_raw:
        raise PolicyError("policy: at least one trusted signer is required")
    signers = []
    for i, s in enumerate(signers_raw):
        where = f"policy.trusted_signers[{i}]"
        if not isinstance(s, dict):
            raise PolicyError(f"{where} must be an object")
        _no_extra(s, {"name", "public_key_sha256"}, where)
        name = _require(s, "name", str, where)
        fp = _require(s, "public_key_sha256", str, where)
        if not SHA256.match(fp):
            raise PolicyError(f"{where}: public_key_sha256 must be 64 lowercase hex characters")
        signers.append(Signer(name, fp))
    required = tuple(_require(raw, "required_files", list, "policy"))
    suffixes = tuple(raw.get("required_suffixes", [".safetensors"]))
    forbidden = tuple(raw.get("forbidden_suffixes", list(DEFAULT_FORBIDDEN_SUFFIXES)))
    for name in required:
        if not isinstance(name, str) or not name or name.startswith("/") or ".." in name.split("/"):
            raise PolicyError(f"policy: bad required file {name!r}")
    if PROVENANCE_FILE in required:
        raise PolicyError(f"policy: {PROVENANCE_FILE} is always required; do not list it")
    max_files = _require(raw, "max_files", int, "policy")
    max_bytes = _require(raw, "max_total_bytes", int, "policy")
    if max_files <= 0 or max_bytes <= 0:
        raise PolicyError("policy: limits must be positive")
    return Policy(artifact, tuple(signers), required, suffixes, forbidden, max_files, max_bytes)


def provenance_for(artifact: Artifact) -> dict[str, Any]:
    """The provenance record a signer writes into the tree before signing."""
    record: dict[str, Any] = {
        "schema_version": 1,
        "kind": artifact.kind,
        "id": artifact.id,
        "revision": artifact.revision,
        "source_uri": artifact.source_uri,
        "base_model": None,
    }
    if artifact.base_model is not None:
        record["base_model"] = {"id": artifact.base_model.id, "revision": artifact.base_model.revision}
    return record


def check_provenance(record: Any, expected: Artifact) -> list[str]:
    """Return every mismatch between a signed provenance record and the policy."""
    if not isinstance(record, dict) or record.get("schema_version") != 1:
        return ["provenance.json: not a schema_version 1 record"]
    want = provenance_for(expected)
    problems = []
    if set(record) != set(want):
        problems.append(f"provenance.json: fields {sorted(record)} differ from {sorted(want)}")
    for key in ("kind", "id", "revision", "source_uri", "base_model"):
        if record.get(key) != want[key]:
            problems.append(f"provenance.json: {key} does not match the policy")
    return problems
