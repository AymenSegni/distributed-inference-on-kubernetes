# Provenance: composed for DI-OPERATE-01 (M9, F26, F27, F28). Form: new artifact.
# Validation status: static-validated (quality/tests/test_dataset.py, test_eval_record.py).
"""Dataset manifests, items and evaluation records.

Checks beyond the schemas:

* the items file's SHA-256 equals the manifest's (an immutable revision);
* item ids are unique, and no task or session appears in two splits (leakage
  between training, development validation, release test and canary);
* every slice has an owner role;
* a release-test split that appears in the selection log was used to choose a
  checkpoint, prompt, threshold or stopping point: it is development
  validation now, and the manifest is rejected until a fresh release test exists;
* data stored inside this repository must be synthetic;
* evaluation type is explicit on every item: a string target with no
  evaluation_type is rejected, never routed by guessing.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import yaml

from qgate import REPO_ROOT, schemas


def load_items(path: Path) -> tuple[list[dict], list[str]]:
    items, errors = [], []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError as exc:
            errors.append(f"{path.name}:{n}: not JSON: {exc.msg}")
    return items, errors


def check_items(items: list[dict], owners: dict | None = None, in_repo: bool = False) -> list[str]:
    errors = []
    for i, item in enumerate(items):
        for e in schemas.def_errors(item, "quality-dataset.schema.json", "item"):
            errors.append(f"item {item.get('id', i)}: {e}")
    if errors:
        return errors
    ids = [it["id"] for it in items]
    if len(ids) != len(set(ids)):
        errors.append("duplicate item ids")
    for key in ("task_id", "session_id"):
        seen: dict[str, str] = {}
        for it in items:
            v = it.get(key)
            if v is None:
                continue
            if v in seen and seen[v] != it["split"]:
                errors.append(f"{key} {v} appears in splits {seen[v]} and {it['split']}: leakage")
            seen.setdefault(v, it["split"])
    if owners is not None:
        for sl in sorted({it["slice"] for it in items} - set(owners)):
            errors.append(f"slice {sl} has no owner")
    if in_repo:
        for it in items:
            if it["sensitivity"] != "synthetic":
                errors.append(f"item {it['id']}: only synthetic items may be stored in this repository")
    return errors


def check_manifest(path: Path) -> list[str]:
    manifest = yaml.safe_load(path.read_text(encoding="utf-8"))
    errors = schemas.def_errors(manifest, "quality-dataset.schema.json", "manifest")
    if errors:
        return errors
    items_path = path.parent / manifest["items_file"]
    if not items_path.is_file():
        return [f"items file {manifest['items_file']} not found"]
    actual = hashlib.sha256(items_path.read_bytes()).hexdigest()
    if actual != manifest["items_sha256"]:
        errors.append(f"items_sha256 mismatch: manifest {manifest['items_sha256']}, file {actual}")
    for entry in manifest["selection_log"]:
        if entry["split"] == "release-test":
            errors.append(f"release-test used for {entry['purpose']} in run {entry['run_id']}: it is development "
                          "validation now; create a fresh release test")
    in_repo = REPO_ROOT in items_path.resolve().parents
    if in_repo and manifest["sensitivity"] != "synthetic":
        errors.append("datasets stored in this repository must be synthetic")
    items, parse_errors = load_items(items_path)
    errors += parse_errors
    errors += check_items(items, manifest["owners_by_slice"], in_repo)
    return errors


def check_record(path: Path) -> list[str]:
    try:
        record = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        return [f"not valid YAML: {str(exc).splitlines()[0]}"]
    errors = schemas.errors(record, "quality-eval-record.schema.json")
    if errors:
        return errors
    pc = record["paired_comparison"]
    if pc is not None:
        lo, hi, d = pc["interval"]["lower"], pc["interval"]["upper"], pc["mean_difference"]
        for v in (lo, hi, d):
            if v is not None and not math.isfinite(v):
                errors.append("paired_comparison holds a non-finite number")
        if None not in (lo, hi, d) and not lo <= d <= hi:
            errors.append("paired_comparison mean_difference lies outside its interval")
        if (lo is None) != (hi is None):
            errors.append("paired_comparison interval has one bound only")
    if record["image"]["digest"] is None and not record["synthetic"]:
        errors.append("a non-synthetic record needs the image digest")
    if "<" in record["image"]["reference"] or "<" in record["model"]["uri"]:
        errors.append("placeholder left in image or model reference")
    return errors
