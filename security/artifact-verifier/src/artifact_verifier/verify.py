"""Verify a model or adapter tree against a policy and a detached signature.

Order of checks, all of which must pass:

1. The signature file is a regular file outside the model tree.
2. The tree holds only regular files with safe, visible relative paths (no
   symlinks, no special files, no dot-files), within the policy's limits, with
   every required file, at least one weight file with a required suffix, no
   forbidden suffix (pickle formats, code), and provenance.json.
3. Every public key file offered is one of the policy's trusted signers, by
   SPKI SHA-256. An unknown key is refused before it is tried.
4. model-signing 1.1.1 verifies the bundle with one trusted key, and the hash
   of every file matches the signed statement.
5. The set of files on disk equals the set the statement names. This closes
   the gap that model-signing leaves for the ignore_paths that the *signer*
   chose, which it reads from the signature itself.
6. The signed provenance.json matches the policy's artifact: ID, full commit,
   source URI and, for an adapter, the base model and its commit.

Provenance: composed for DI-OPERATE-01. model-signing behavior relied on was
observed with version 1.1.1 in this project's tests (verifying.py reads
ignore_paths from the signed manifest).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import stat
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization

from . import __version__
from .policy import PROVENANCE_FILE, Policy, check_provenance

SAFE_COMPONENT_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-+")


class VerificationError(Exception):
    """The artifact must not be loaded. ``problems`` lists every reason found."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass
class Receipt:
    artifact: dict[str, Any]
    signer: str
    signer_public_key_sha256: str
    signature_sha256: str
    files: dict[str, str]
    verified_at: str
    tool: dict[str, str] = field(default_factory=dict)

    @property
    def manifest_sha256(self) -> str:
        lines = "".join(f"{p}\t{d}\n" for p, d in sorted(self.files.items()))
        return hashlib.sha256(lines.encode()).hexdigest()

    def to_json(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "artifact": self.artifact,
            "signer": self.signer,
            "signer_public_key_sha256": self.signer_public_key_sha256,
            "signature_sha256": self.signature_sha256,
            "manifest_sha256": self.manifest_sha256,
            "files": dict(sorted(self.files.items())),
            "verified_at": self.verified_at,
            "tool": self.tool,
        }


def public_key_sha256(pem: bytes) -> str:
    """SHA-256 of the DER SubjectPublicKeyInfo, the fingerprint policies pin."""
    key = serialization.load_pem_public_key(pem)
    der = key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha256(der).hexdigest()


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_relative(rel: str) -> bool:
    if not rel or rel.startswith("/") or "\\" in rel:
        return False
    for part in rel.split("/"):
        if part in ("", ".", "..") or part.startswith("."):
            return False
        if not set(part) <= SAFE_COMPONENT_CHARS:
            return False
    return True


def walk_tree(root: Path) -> tuple[dict[str, int], list[str]]:
    """Map every file under root to its size; report anything unsafe."""
    problems: list[str] = []
    files: dict[str, int] = {}
    root_st = os.lstat(root)
    if not stat.S_ISDIR(root_st.st_mode):
        return {}, [f"{root} is not a directory"]
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in list(dirnames) + filenames:
            full = Path(dirpath) / name
            rel = full.relative_to(root).as_posix()
            st = os.lstat(full)
            if stat.S_ISLNK(st.st_mode):
                problems.append(f"symlink not allowed: {rel}")
            elif not safe_relative(rel):
                problems.append(f"unsafe path: {rel!r}")
            elif stat.S_ISDIR(st.st_mode):
                continue
            elif not stat.S_ISREG(st.st_mode):
                problems.append(f"not a regular file: {rel}")
            else:
                files[rel] = st.st_size
        # never descend into symlinked directories (os.walk does not either)
        dirnames[:] = [d for d in dirnames if not (Path(dirpath) / d).is_symlink()]
    return files, problems


def _signed_payload(signature: Path) -> dict[str, Any]:
    bundle = json.loads(signature.read_text(encoding="utf-8"))
    return json.loads(base64.b64decode(bundle["dsseEnvelope"]["payload"]))


def verify_tree(policy: Policy, model_dir: Path, signature: Path, public_keys: list[Path]) -> Receipt:
    model_dir = Path(model_dir).resolve()
    signature = Path(signature)
    problems: list[str] = []

    # 1. signature location
    if not signature.is_file() or signature.is_symlink():
        raise VerificationError([f"signature missing or not a regular file: {signature}"])
    if signature.resolve().is_relative_to(model_dir):
        raise VerificationError(["signature must live outside the model tree"])

    # 2. tree shape
    files, tree_problems = walk_tree(model_dir)
    problems += tree_problems
    if len(files) > policy.max_files:
        problems.append(f"{len(files)} files exceed the limit of {policy.max_files}")
    if sum(files.values()) > policy.max_total_bytes:
        problems.append("artifact exceeds max_total_bytes")
    for name in (*policy.required_files, PROVENANCE_FILE):
        if name not in files:
            problems.append(f"required file missing: {name}")
    if policy.required_suffixes and not any(f.endswith(policy.required_suffixes) for f in files):
        problems.append(f"no weight file with suffix {list(policy.required_suffixes)}")
    for f in files:
        if f.lower().endswith(policy.forbidden_suffixes):
            problems.append(f"forbidden file type: {f}")
    if problems:
        raise VerificationError(problems)

    # 3. trusted keys only
    trusted = {s.public_key_sha256: s.name for s in policy.trusted_signers}
    candidates: list[tuple[Path, str]] = []
    for key in public_keys:
        try:
            fp = public_key_sha256(Path(key).read_bytes())
        except (OSError, ValueError) as exc:
            raise VerificationError([f"public key unreadable: {key}: {type(exc).__name__}"]) from exc
        if fp not in trusted:
            raise VerificationError([f"public key {key} is not a trusted signer of this policy"])
        candidates.append((Path(key), fp))
    if not candidates:
        raise VerificationError(["no trusted public key offered"])

    # 4. signature and file hashes (model-signing)
    import model_signing  # imported late: it is slow to import

    signer_fp = None
    failures = []
    for key, fp in candidates:
        try:
            model_signing.verifying.Config().use_elliptic_key_verifier(public_key=key).verify(model_dir, signature)
        except Exception as exc:  # noqa: BLE001 - model-signing raises several types
            failures.append(f"{trusted[fp]}: {type(exc).__name__}: {str(exc)[:300]}")
            continue
        signer_fp = fp
        break
    if signer_fp is None:
        raise VerificationError(["signature not valid for any trusted signer", *failures])

    # 5. exact file set
    payload = _signed_payload(signature)
    serialization_cfg = payload.get("predicate", {}).get("serialization", {})
    if serialization_cfg.get("method") != "files" or serialization_cfg.get("hash_type") != "sha256":
        raise VerificationError(["signature must use per-file sha256 serialization"])
    resources = {r["name"]: r["digest"] for r in payload["predicate"]["resources"]}
    if set(resources) != set(files):
        missing = sorted(set(resources) - set(files))
        unsigned = sorted(set(files) - set(resources))
        raise VerificationError([f"file set differs from the signature: missing {missing}, unsigned {unsigned}"])

    # 6. provenance binding
    try:
        record = json.loads((model_dir / PROVENANCE_FILE).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise VerificationError(["provenance.json unreadable"]) from None
    prov_problems = check_provenance(record, policy.artifact)
    if prov_problems:
        raise VerificationError(prov_problems)

    import importlib.metadata as md

    return Receipt(
        artifact=record,
        signer=trusted[signer_fp],
        signer_public_key_sha256=signer_fp,
        signature_sha256=file_sha256(signature),
        files=resources,
        verified_at=datetime.now(UTC).isoformat(timespec="seconds"),
        tool={"di-artifact-verifier": __version__, "model-signing": md.version("model-signing")},
    )


def check_receipt(receipt: dict[str, Any], model_dir: Path) -> None:
    """Re-hash the tree and compare it with a receipt: detects any change after verification."""
    files, problems = walk_tree(Path(model_dir))
    expected = receipt.get("files", {})
    if set(files) != set(expected):
        problems.append(
            f"file set changed: missing {sorted(set(expected) - set(files))}, added {sorted(set(files) - set(expected))}"
        )
    for rel in sorted(set(files) & set(expected)):
        if file_sha256(Path(model_dir) / rel) != expected[rel]:
            problems.append(f"changed after verification: {rel}")
    if problems:
        raise VerificationError(problems)


def seal(model_dir: Path) -> None:
    """Remove write permission from the verified tree, bottom up."""
    for dirpath, dirnames, filenames in os.walk(model_dir, topdown=False):
        for name in filenames:
            os.chmod(Path(dirpath) / name, 0o444, follow_symlinks=False)
        os.chmod(dirpath, 0o555)


def write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".receipt-")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)
