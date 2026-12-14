# Provenance: composed for DI-OPERATE-01 (M8, F07 and F22). Form: new artifact.
# Validation status: static-validated (governance/tests/test_inventory.py).
"""Checks for governance/data-inventory.yaml beyond its JSON schema.

Rules (each has a test):

1. schema-valid against schemas/data-inventory.schema.json;
2. Part 14's fifteen original rows are all present, once each;
3. the stores F22 requires are present: Cloud Storage live objects, noncurrent
   versions, soft-deleted objects, locks and holds, disk snapshots, backups,
   Redis AOF and RDB, OpenRL rollouts and checkpoints;
4. unique ids; every operation applies only to known categories;
5. no category or operation claims physical erasure, and the wording avoids
   unconditional deletion language ("only purge", "guaranteed deletion",
   "permanently erased", "securely erased", "is erased");
6. every category that may hold prompt content has a named owner role and a
   verification step, and an effective retention value that is either null
   (not yet recorded) or recorded with its source;
7. logical-only categories are never described with a reference-deletion or
   provider-expiry operation alone (in-memory stores have no deletion API);
8. the soft-delete row states Google's documented default (7 days) and the
   configurable range (3 to 90 days, 0 disables), read 14 December 2026.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import jsonschema
import yaml

from govtools import REPO_ROOT, SCHEMA_DIR

INVENTORY = REPO_ROOT / "governance" / "data-inventory.yaml"
REQUIRED_F22 = {
    "gcs-live-objects", "gcs-noncurrent-versions", "gcs-soft-deleted-objects", "gcs-locks-and-holds",
    "disk-snapshots", "backup-for-gke", "redis-aof-and-rdb", "openrl-rollouts", "openrl-checkpoints",
}
FORBIDDEN_WORDING = re.compile(
    r"only purge|guaranteed deletion|guarantees? deletion|permanently erased|securely erased|is erased|are erased",
    re.IGNORECASE,
)


def load(path: Path = INVENTORY) -> dict:
    with path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def check(doc: dict) -> list[str]:
    errors: list[str] = []
    schema = json.loads((SCHEMA_DIR / "data-inventory.schema.json").read_text())
    for err in jsonschema.Draft202012Validator(schema).iter_errors(doc):
        errors.append(f"schema: {'/'.join(map(str, err.absolute_path))}: {err.message}")
    if errors:
        return errors
    cats = doc["categories"]
    ids = [c["id"] for c in cats]
    if len(ids) != len(set(ids)):
        errors.append("duplicate category ids")
    rows = sorted(c["original_row"] for c in cats if c["original_row"] is not None)
    if rows != list(range(1, 16)):
        errors.append(f"Part 14's fifteen rows must each appear once; found {rows}")
    missing = REQUIRED_F22 - set(ids)
    if missing:
        errors.append(f"F22 stores missing: {sorted(missing)}")
    by_id = {c["id"]: c for c in cats}
    op_ids = [o["id"] for o in doc["operations"]]
    if len(op_ids) != len(set(op_ids)):
        errors.append("duplicate operation ids")
    for op in doc["operations"]:
        for target in op["applies_to"]:
            if target not in by_id:
                errors.append(f"operation {op['id']}: unknown category {target}")
        if op["kind"] == "physical-erasure" and (op["assurance"] != "none" or op.get("available_in_production")):
            errors.append(f"operation {op['id']}: physical erasure cannot be claimed or offered")
    for item in cats + doc["operations"]:
        text = yaml.safe_dump(item)
        if FORBIDDEN_WORDING.search(text):
            errors.append(f"{item['id']}: unconditional deletion wording: {FORBIDDEN_WORDING.search(text).group(0)!r}")
    for c in cats:
        if c["prompt_content"] in ("possible", "yes", "derived"):
            if not c["verification"].strip():
                errors.append(f"{c['id']}: prompt-bearing store without a verification step")
        if c["retention"]["effective_value"] is not None and not c["evidence"]["ref"]:
            errors.append(f"{c['id']}: effective retention recorded without evidence")
        if c["assurance"] == "logical-only":
            ops = [o for o in doc["operations"] if c["id"] in o["applies_to"]]
            if any(o["kind"] in ("reference-deletion", "provider-expiry") for o in ops):
                errors.append(f"{c['id']}: an in-memory store cannot be deleted through a storage API")
    soft = by_id.get("gcs-soft-deleted-objects")
    if soft:
        text = soft["default_state"]
        if not ("7-day" in text and "3 to 90 days" in text and "0 disables" in text):
            errors.append("gcs-soft-deleted-objects: must state the documented default and range")
    return errors
