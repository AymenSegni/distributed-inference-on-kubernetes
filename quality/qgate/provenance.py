# Provenance: composed for DI-OPERATE-01 (M9, spec 12.4; F03, F04). Form: new artifact.
# Validation status: static-validated (quality/tests/test_provenance.py) on a
# synthetic adapter directory. No real adapter, signature or registry is used.
"""Adapter provenance: bind file digests to lineage, evidence and the promotion decision.

Checks: the record matches schemas/adapter-provenance.schema.json; the manifest
digest is recomputed from the file list; with --adapter-dir, every file on disk
matches its digest and no file was added or removed after the record was made
(post-verification mutation); with --lock, the base model revision equals the
composition lock's model revision; and promotion rules: research-only output
never becomes promoted without a gate decision, both verification runs,
approved datasets, an approver role, a paired evaluation on the served
precision, and a qualified rollout path. The InferenceModelRewrite path stays
unqualified until its qualification_ref names integration evidence.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import yaml

from qgate import schemas


def manifest_digest(files: list[dict]) -> str:
    lines = "".join(f"{f['sha256']}  {f['path']}\n" for f in sorted(files, key=lambda f: f["path"]))
    return hashlib.sha256(lines.encode()).hexdigest()


def directory_files(root: Path) -> list[dict]:
    out = []
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out.append({"path": p.relative_to(root).as_posix(), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()})
    return out


def lock_model_revision(lock: Path) -> str | None:
    doc = yaml.safe_load(lock.read_text(encoding="utf-8"))
    uri = ((doc or {}).get("model") or {}).get("uri", "")
    m = re.search(r":([0-9a-f]{40})$", uri)
    return m.group(1) if m else None


def check(record_path: Path, adapter_dir: Path | None = None, lock: Path | None = None) -> list[str]:
    rec = yaml.safe_load(record_path.read_text(encoding="utf-8"))
    errors = schemas.errors(rec, "adapter-provenance.schema.json")
    if errors:
        return errors
    files = rec["adapter"]["files"]
    if len({f["path"] for f in files}) != len(files):
        errors.append("duplicate file path in the adapter manifest")
    if manifest_digest(files) != rec["adapter"]["manifest_sha256"]:
        errors.append("manifest_sha256 does not match the listed files")
    if adapter_dir is not None:
        on_disk = {f["path"]: f["sha256"] for f in directory_files(adapter_dir)}
        listed = {f["path"]: f["sha256"] for f in files}
        for p in sorted(set(listed) | set(on_disk)):
            if p not in on_disk:
                errors.append(f"{p}: listed but missing on disk")
            elif p not in listed:
                errors.append(f"{p}: on disk but not in the signed manifest")
            elif on_disk[p] != listed[p]:
                errors.append(f"{p}: digest changed after the record was made")
    if lock is not None:
        rev = lock_model_revision(lock)
        if rev is None:
            errors.append(f"{lock.name}: model URI carries no 40-character revision")
        elif rev != rec["base_model"]["revision"]:
            errors.append(f"base model revision {rec['base_model']['revision']} differs from the lock's {rev}")
    status = rec["promotion"]["status"]
    sig, ev, ro = rec["signing"], rec["evaluation"], rec["rollout"]
    if status in ("release-candidate", "promoted") and sig["verified_at_publication"] is None:
        errors.append(f"{status}: no verification evidence at publication")
    if status == "promoted":
        if ev["decision"] != "PROMOTE_ELIGIBLE" or not ev["gate_run_id"]:
            errors.append("promoted without a PROMOTE_ELIGIBLE gate decision")
        if sig["verified_before_load"] is None:
            errors.append("promoted without verification before load")
        if rec["promotion"]["approved_by_role"] is None:
            errors.append("promoted without an approver role")
        if any(d["privacy_review"] == "pending" for d in rec["datasets"]):
            errors.append("promoted with a dataset whose privacy review is pending")
        if ro["path"] == "inference-model-rewrite" and not ro["qualification_ref"]:
            errors.append("InferenceModelRewrite rollout is unqualified: no integration evidence")
    if status != "research-only" and rec["base_model"]["precision_trained"] != rec["base_model"]["precision_served"] \
            and not ev["paired_record_run_ids"]:
        errors.append("trained and served precision differ, and no paired evaluation on the served precision is referenced")
    return errors
